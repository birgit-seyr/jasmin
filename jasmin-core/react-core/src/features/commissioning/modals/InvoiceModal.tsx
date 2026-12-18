import { useQueryClient } from "@tanstack/react-query";
import { Button, Modal } from "antd";
import { lazy, Suspense, useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningCrateContentsInvoiceCreate,
  commissioningCrateContentsInvoiceDestroy,
  commissioningCrateContentsInvoicePartialUpdate,
  commissioningInvoiceContentsCreate,
  commissioningInvoiceContentsDestroy,
  commissioningInvoiceContentsPartialUpdate,
  getCommissioningInvoicesRetrieveQueryKey,
  useCommissioningInvoicesRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import type { CommissioningCrateContentsInvoiceDestroyParams } from "@shared/api/generated/models/commissioningCrateContentsInvoiceDestroyParams";
import type { CrateInvoiceContentWriteRequest } from "@shared/api/generated/models/crateInvoiceContentWriteRequest";
import type { InvoiceResellerContent } from "@shared/api/generated/models/invoiceResellerContent";
import { computeLineNetto, type LineNettoInput } from "@shared/utils/lineNetto";
import { formatAmountForUnit } from "@shared/utils";
import { makeContentCustomEdit, makeFkCustomSave } from "./resellerContentTableCallbacks";
import { withUpstreamDiffs } from "./upstreamDiffColumns";
import { useCurrency, useDateFormat, useDefaultTaxRates, useNumberFormat, useTenant } from '@hooks/index';
import { useAmountUnitSizeColumns, useLinePriceColumns, useOfferTiers, useShareArticleColumn, useVarietyColumn } from '@features/commissioning/hooks';
import { useDocumentCrateTable } from "@features/commissioning/hooks/useDocumentCrateTable";
import { FinalizedNotice, InvoiceSendStatus } from '@features/commissioning/components';
// InvoicePDFGenerator statically imports @react-pdf/renderer (it
// renders ``<PDFViewer>`` for inline preview). Lazy-loading it here
// means the modal-bearing pages (Invoices.tsx, Orders.tsx via
// OrderInfoPanel) don't pull the ~450 kB gzip PDF chunk into their
// eager bundles. Vite will emit InvoicePDFGenerator + its transitive
// deps as a separate chunk that only loads when this Suspense
// boundary first renders the component.
const InvoicePDFGenerator = lazy(
  () => import("../pdfs/forResellers/InvoicePDFGenerator"),
);
import {
  computeTaxBreakdown,
  taxBreakdownFromBackend,
  totalsFromBreakdown,
  type TaxBreakdownItem,
} from "../pdfs/forResellers/pdfBase";
import { EditableTable, gatedByPermission, wrapApiFunctions } from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { ToolTipIcon } from "@shared/ui";
import { useRoles } from "@shared/auth";

type InvoiceContentRecord = InvoiceResellerContent & TableRecord;

interface InvoiceModalProps {
  visible: boolean;
  onClose: () => void;
  invoiceId: string | null;
}

export default function InvoiceModal({
  visible,
  onClose,
  invoiceId,
}: InvoiceModalProps) {
  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const { getSetting } = useTenant();
  // The setting gates crate CREATION (backend). The table shows when the tenant
  // puts crates on documents OR the invoice already HAS crate rows (see the
  // ``|| crate_items?.length`` at the render site) — so existing crates,
  // incl. on finalized/immutable invoices, still show and reconcile to the total.
  const showCratesOnDocuments = Boolean(
    getSetting("crates_should_be_on_documents", true),
  );
  const queryClient = useQueryClient();
  const { formatDate } = useDateFormat();
  const { articles: defaultTaxRateArticles } = useDefaultTaxRates();

  // ``isFetching`` (not ``isLoading``): drives the EditableTable grid spinner.
  // With staleTime:0 a reopened (cached) invoice has ``isLoading === false``,
  // so only ``isFetching`` shows the refresh while the retrieve refetches.
  const { data: invoiceData, isFetching: loading } =
    useCommissioningInvoicesRetrieve(invoiceId!, {
      query: { enabled: visible && !!invoiceId },
    });

  const lineItems = useMemo(
    () => (invoiceData?.line_items ?? []) as InvoiceContentRecord[],
    [invoiceData],
  );
  const isFinalized = invoiceData?.is_finalized ?? false;

  // Mirror the line table's rows into local state so the invoice totals + tax
  // breakdown below can be derived LIVE from the current rows. An in-place
  // edit (update path) deliberately does NOT invalidate the retrieve query
  // (that would re-sort the edited row, since the backend has no stable
  // ordering on the items), so the cached invoice-level aggregates would
  // otherwise go stale. Re-seed whenever the server data changes (create /
  // delete DO invalidate); ``onDataChange`` keeps it current during edits.
  // The crate table's rows come from ``useDocumentCrateTable`` below.
  const [liveLineItems, setLiveLineItems] =
    useState<InvoiceContentRecord[]>(lineItems);
  const [seededLineItems, setSeededLineItems] = useState(lineItems);
  if (lineItems !== seededLineItems) {
    setSeededLineItems(lineItems);
    setLiveLineItems(lineItems);
  }
  const permissions = useMemo(
    () => gatedByPermission(!isFinalized && isOffice),
    [isFinalized, isOffice],
  );

  const invalidateInvoice = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getCommissioningInvoicesRetrieveQueryKey(invoiceId!),
    });
  }, [queryClient, invoiceId]);

  // The line items' table: invalidate the invoice query on CREATE so the new
  // row lands with its server id. UPDATE deliberately skips invalidation so an
  // edited row doesn't spring to a new sort position mid-flow — the office
  // sees the new values via local state, and the invoice totals /
  // tax-breakdown recompute LIVE from the table rows (see ``taxBreakdown``
  // below), so they stay current. DELETE invalidates so the row vanishes from
  // the table.
  const handleSaveSuccess = useCallback(
    (_record: TableRecord, action: "create" | "update") => {
      if (action === "create") {
        invalidateInvoice();
      }
    },
    [invalidateInvoice],
  );

  const handleDeleteSuccess = useCallback(() => {
    invalidateInvoice();
  }, [invalidateInvoice]);

  // Tier thresholds for live price-per-unit on amount entry. Single-tier
  // mode (``[1]``) when the tenant hasn't configured tiers — only
  // ``price_1`` is ever picked, no quantity-based escalation.
  const finalTiers = useOfferTiers();
  // Invoices include both regular and extra share articles.
  const { shareArticleColumn, handleUnitChange, handleAmountChange } =
    useShareArticleColumn({
      // The prices of the invoice's date: an invoice may bill several
      // weeks' deliveries.
      filters: {
        get_price_info: true,
        include_extra: true,
        price_date: invoiceData?.invoice_date ?? undefined,
      },
      autofillContext: "reseller",
      finalTiers,
    });
  const { formatCurrency } = useCurrency();
  const { format } = useNumberFormat();
  const varietyColumn = useVarietyColumn();
  // A credit line may carry a negative price.
  const linePriceColumns = useLinePriceColumns({
    withDiffs: true,
    priceWithUnit: true,
    allowNegativePrice: true,
  });

  const { amountUnitSizeColumns } = useAmountUnitSizeColumns({
    overrides: {
      unit: {
        onFieldChange: handleUnitChange,
      },
      amount: {
        title: t("commissioning.invoiced_amount"),
        width: "7em",
        inputType: "positive_decimal3",
        onFieldChange: handleAmountChange,
        render: (value: unknown, record: InvoiceContentRecord) => {
          const numValue = Number(value);
          if (isNaN(numValue) || numValue === 0) return "";
          return formatAmountForUnit(numValue, record.unit, format);
        },
      },
    },
  });

  const customSave = useMemo(
    () => makeFkCustomSave("invoice", invoiceId),
    [invoiceId],
  );

  const customEdit = useMemo(
    () => makeContentCustomEdit<InvoiceContentRecord>(defaultTaxRateArticles),
    [defaultTaxRateArticles],
  );

  const apiFunctionsContents = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<InvoiceContentRecord>({
        create: (data) => commissioningInvoiceContentsCreate(data),
        update: (id, data) => commissioningInvoiceContentsPartialUpdate(id, data),
        delete: (id) => commissioningInvoiceContentsDestroy(id),
      }),
    [],
  );

  const apiFunctionsCrates = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<
        CrateInvoiceContentWriteRequest & TableRecord,
        CommissioningCrateContentsInvoiceDestroyParams
      >({
        create: (data) => commissioningCrateContentsInvoiceCreate(data),
        update: (id, data) =>
          commissioningCrateContentsInvoicePartialUpdate(id, data),
        delete: (id, data) =>
          commissioningCrateContentsInvoiceDestroy(id, data),
      }),
    [],
  );

  const { rows: liveCrateItems, tableProps: crateTableProps } =
    useDocumentCrateTable({
      crateItems: invoiceData?.crate_items,
      documentField: "invoice_id",
      documentId: invoiceId,
      canWrite: !isFinalized && isOffice,
      apiFunctions: apiFunctionsCrates,
      refetchDocument: invalidateInvoice,
      repeatedTypeMessage: t("validation.unique.invoice_modal_crate"),
      priceDate: invoiceData?.invoice_date,
    });

  const columns = useMemo<EditableColumnConfig<InvoiceContentRecord>[]>(
    () => [
      {
        ...shareArticleColumn,
        disabled: (record) => record.key !== -1,
      },
      varietyColumn,
      ...withUpstreamDiffs(amountUnitSizeColumns, format),
      linePriceColumns.pricePerUnit,
      linePriceColumns.rabatt,
      linePriceColumns.lineNetto,
      linePriceColumns.taxRate,
    ],
    [
      shareArticleColumn,
      varietyColumn,
      amountUnitSizeColumns,
      format,
      linePriceColumns,
    ],
  );

  // Finalized invoices are read-only legal documents → show the backend's
  // authoritative netto/USt/brutto verbatim. Editable invoices derive the
  // summary from the LIVE rows, recomputing each line's net from its current
  // amount/price (the cached ``line_netto`` is stale right after an in-place
  // edit), so the totals stay in sync without invalidating + re-sorting.
  const taxBreakdown = useMemo<TaxBreakdownItem[]>(() => {
    if (isFinalized) {
      return taxBreakdownFromBackend(invoiceData?.tax_breakdown) ?? [];
    }
    const withFreshNetto = (rows: TableRecord[]) =>
      rows.map((row) => ({
        ...row,
        line_netto: computeLineNetto(row as LineNettoInput),
      }));
    return computeTaxBreakdown(
      withFreshNetto(liveLineItems),
      withFreshNetto(liveCrateItems),
    );
  }, [isFinalized, invoiceData?.tax_breakdown, liveLineItems, liveCrateItems]);
  const liveTotals = useMemo(
    () => totalsFromBreakdown(taxBreakdown),
    [taxBreakdown],
  );
  const totalNetto = isFinalized
    ? Number(invoiceData?.sum_netto ?? 0)
    : liveTotals.netto;
  const totalBrutto = isFinalized
    ? Number(invoiceData?.sum_brutto ?? 0)
    : liveTotals.brutto;

  return (
    <Modal
      title={
        invoiceData
          ? `${t("commissioning.invoice_details")} ${invoiceData.prefix}-${invoiceData.invoice_number}`
          : ""
      }
      open={visible}
      onCancel={onClose}
      width={1200}
      footer={
        <div className="flex-end gap-8">
          {isFinalized && (
            <Suspense
              fallback={<Button loading size="middle" type="primary" />}
            >
              <InvoicePDFGenerator
                invoiceId={invoiceId}
                buttonText={t("commissioning.pdf")}
                buttonSize="middle"
              />
            </Suspense>
          )}
          <Button onClick={onClose} size="middle">
            {t("common.close")}
          </Button>
        </div>
      }
    >
      {invoiceData && (
        <div>
          <div className="mb-1em">
            <p>
              <strong>{t("resellers.reseller")}</strong>{" "}
              {invoiceData.reseller_name}
            </p>
            <p>
              <strong>{t("commissioning.invoice_date")}</strong>{" "}
              {formatDate(invoiceData.invoice_date)}
            </p>
            <p>
              <strong>{t("commissioning.corresponding_delivery_notes")}</strong>{" "}
              {invoiceData.corresponding_delivery_notes}
            </p>
            <InvoiceSendStatus
              invoiceId={invoiceId!}
              invoice={invoiceData}
              canSend={isOffice}
            />
          </div>
          {isFinalized && (
            <FinalizedNotice
              label={t("commissioning.invoice_finalized_notice")}
              at={invoiceData.finalized_at}
            />
          )}

          <EditableTable<InvoiceContentRecord>
            key={invoiceId!}
            columns={columns}
            apiFunctions={apiFunctionsContents}
            initialData={lineItems}
            permissions={permissions}
            loading={loading}
            customSave={customSave}
            customEdit={customEdit}
            uniqueCheck={["share_article", "size", "unit"]}
            uniqueCheckMessage={t(
              "validation.unique.share_article_unit_size_must_be_unique",
            )}
            onDataChange={(d) => setLiveLineItems(d as InvoiceContentRecord[])}
            onSaveSuccess={handleSaveSuccess}
            onDeleteSuccess={handleDeleteSuccess}
          />
          {(showCratesOnDocuments || !!invoiceData.crate_items?.length) && (
            <>
              <div className="document-crates-title flex-center-y gap-0-5em">
                <h5 className="m-0">
                  {t("commissioning.crates_invoicemodal")}
                </h5>
                <ToolTipIcon title={t("tooltip.crates_used_in_invoice")} />
              </div>
              <EditableTable
                key={`crates-${invoiceId}`}
                {...crateTableProps}
                loading={loading}
              />
            </>
          )}

          <div className="invoice-modal__tax-breakdown">
            {taxBreakdown.map((item) => (
              <div key={item.rate} className="invoice-modal__tax-rate">
                <span className="font-normal">
                  {t("commissioning.netto")} ({item.rate}%):{" "}
                  {formatCurrency(item.netto)}
                </span>
                <span className="invoice-modal__tax-amount">
                  {t("commissioning.ust")} ({item.rate}%):{" "}
                  {formatCurrency(item.tax)}
                </span>
              </div>
            ))}
          </div>

          <div className="invoice-modal__total-net">
            {t("commissioning.total_sum_netto_invoice_details")}{" "}
            {formatCurrency(totalNetto)}
          </div>
          <div className="invoice-modal__total-tax">
            {t("commissioning.total_sum_ust_invoice_details")}{" "}
            {formatCurrency(totalBrutto - totalNetto)}
          </div>

          <div className="invoice-modal__total-gross">
            {t("commissioning.total_sum_brutto_invoice_details")}{" "}
            {formatCurrency(totalBrutto)}
          </div>
        </div>
      )}
    </Modal>
  );
}
