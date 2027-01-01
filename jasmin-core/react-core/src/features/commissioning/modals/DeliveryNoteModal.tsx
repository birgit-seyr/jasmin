import { useQueryClient } from "@tanstack/react-query";
import { Modal } from "antd";
import ModalCloseFooter from "@shared/modals/ModalCloseFooter";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningCrateContentsDeliveryNoteCreate,
  commissioningCrateContentsDeliveryNoteDestroy,
  commissioningCrateContentsDeliveryNotePartialUpdate,
  commissioningDeliveryNoteContentsCreate,
  commissioningDeliveryNoteContentsDestroy,
  commissioningDeliveryNoteContentsPartialUpdate,
  getCommissioningDeliveryNotesRetrieveQueryKey,
  useCommissioningDeliveryNotesRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import type { CommissioningCrateContentsDeliveryNoteDestroyParams } from "@shared/api/generated/models/commissioningCrateContentsDeliveryNoteDestroyParams";
import type { CrateDeliveryNoteContentWriteRequest } from "@shared/api/generated/models/crateDeliveryNoteContentWriteRequest";
import type { DeliveryNoteResellerContent } from "@shared/api/generated/models/deliveryNoteResellerContent";
import { useRoles } from "@shared/auth";
import { useDateFormat, useDefaultTaxRates, useNoteColumn, useNumberFormat, useTenant } from '@hooks/index';
import { formatAmountForUnit } from "@shared/utils";
import { makeContentCustomEdit, makeLineCustomSave } from "./resellerContentTableCallbacks";
import { withUpstreamDiffs } from "./upstreamDiffColumns";
import { useAmountUnitSizeColumns, useLinePriceColumns, useOfferTiers, useShareArticleColumn, useVarietyColumn } from '@features/commissioning/hooks';
import { useDocumentCrateTable } from "@features/commissioning/hooks/useDocumentCrateTable";
import { FinalizedNotice } from '@features/commissioning/components';
import { EditableTable, gatedByPermission, wrapApiFunctions, isNewRow } from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";

type DeliveryNoteContentRecord = DeliveryNoteResellerContent & TableRecord;

interface DeliveryNoteModalProps {
  open: boolean;
  onClose: () => void;
  deliveryNoteId: string | null;
}

export default function DeliveryNoteModal({
  open,
  onClose,
  deliveryNoteId,
}: DeliveryNoteModalProps) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { isOffice } = useRoles();
  const { getSetting } = useTenant();
  // The setting gates crate CREATION (backend). The table shows when the tenant
  // puts crates on documents OR the document already HAS crate rows (see the
  // ``|| crate_items?.length`` at the render site) — so existing crates,
  // incl. on finalized/immutable docs, still show and reconcile to the total.
  const showCratesOnDocuments = Boolean(
    getSetting("crates_should_be_on_documents", true),
  );
  const { format } = useNumberFormat();
  const { formatDate, formatDateWithFallback } = useDateFormat();
  // Fallback tax rate for new lines when the picked ShareArticle
  // doesn't carry an annotated rate. Matches the InvoiceModal.
  const { articles: defaultTaxRateArticles } = useDefaultTaxRates();

  // ``isFetching`` (not ``isLoading``): drives the EditableTable grid spinner.
  // With the global staleTime:0, reopening a previously-viewed note has
  // ``isLoading === false`` (cached), so only ``isFetching`` surfaces the
  // refresh while the retrieve refetches.
  const { data: deliveryNoteData, isFetching: loading } =
    useCommissioningDeliveryNotesRetrieve(deliveryNoteId!, {
      query: { enabled: open && !!deliveryNoteId },
    });

  const lineItems = useMemo(
    () => (deliveryNoteData?.line_items ?? []) as DeliveryNoteContentRecord[],
    [deliveryNoteData],
  );
  // The rows the table holds, its edits included: an update doesn't read the
  // delivery note again, and a new line is checked against them.
  const [liveLineItems, setLiveLineItems] =
    useState<DeliveryNoteContentRecord[]>(lineItems);
  const [seededLineItems, setSeededLineItems] = useState(lineItems);
  if (lineItems !== seededLineItems) {
    setSeededLineItems(lineItems);
    setLiveLineItems(lineItems);
  }
  const isFinalized = deliveryNoteData?.is_finalized ?? false;
  const permissions = useMemo(
    () => gatedByPermission(!isFinalized && isOffice),
    [isFinalized, isOffice],
  );

  // Delivery notes include both regular and extra share articles.
  // ``get_price_info=true`` makes the backend annotate each
  // ShareArticle option with its prices and ``tax_rate`` at the order's
  // delivery date, which the handlers fill into a new line. The invoice
  // takes the line's price over.
  const finalTiers = useOfferTiers();
  const { shareArticleColumn, handleUnitChange, handleAmountChange } =
    useShareArticleColumn({
      filters: {
        include_extra: true,
        get_price_info: true,
        price_date: deliveryNoteData?.order_date ?? undefined,
      },
      autofillContext: "reseller",
      finalTiers,
    });
  const { noteColumn } = useNoteColumn();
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
        title: t("commissioning.delivered_amount"),
        width: "7em",
        inputType: "positive_decimal3",
        onFieldChange: handleAmountChange,
        render: (value: unknown, record: DeliveryNoteContentRecord) => {
          const numValue = Number(value);
          if (isNaN(numValue) || numValue === 0) return "";
          return formatAmountForUnit(numValue, record.unit, format);
        },
      },
    },
  });

  // Invalidate the delivery-note retrieve query after every save AND
  // delete. Mirrors InvoiceModal — the local-state-only pattern of
  // ``useInvalidateAfterTableMutation`` lets stale rows linger when
  // the user deletes everything and re-adds a line (the new row
  // disappears) and occasionally keeps a just-deleted row visible.
  // Round-tripping through the cache is the reliable fix.
  const invalidateDeliveryNote = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getCommissioningDeliveryNotesRetrieveQueryKey(deliveryNoteId!),
    });
  }, [queryClient, deliveryNoteId]);

  // The line items' table: CREATE invalidates so the delivery-note's
  // tax-breakdown summary gets re-derived; UPDATE skips invalidation so
  // an edited row stays where the office put it. DELETE always
  // invalidates so the row vanishes and totals refresh.
  const handleSaveSuccess = useCallback(
    (_record: TableRecord, action: "create" | "update") => {
      if (action === "create") {
        invalidateDeliveryNote();
      }
    },
    [invalidateDeliveryNote],
  );

  const handleDeleteSuccess = useCallback(() => {
    invalidateDeliveryNote();
  }, [invalidateDeliveryNote]);

  const columns = useMemo<EditableColumnConfig<DeliveryNoteContentRecord>[]>(
    () => [
      {
        ...shareArticleColumn,
        disabled: (record) => !isNewRow(record),
        // The article's own VAT rate overwrites the default. One without a
        // rate gets the default instead of the rate of the article picked
        // before it, which nobody would see: there is no VAT column here.
        onFieldChange: (value, record, form, dataIndex) => {
          form.setFieldsValue({ tax_rate: defaultTaxRateArticles });
          return shareArticleColumn.onFieldChange?.(
            value,
            record,
            form,
            dataIndex,
          );
        },
      },
      varietyColumn,
      ...withUpstreamDiffs(amountUnitSizeColumns, format),
      linePriceColumns.pricePerUnit,
      noteColumn,
      // ``tax_rate`` is intentionally NOT shown as a column on the
      // delivery note — corrections happen on the InvoiceModal where
      // tax math actually matters. The value is still auto-filled
      // (from the picked share article, or the tenant default) and
      // persisted on the row so the OrderableItem NOT NULL
      // constraint is satisfied.
    ],
    [
      shareArticleColumn,
      defaultTaxRateArticles,
      varietyColumn,
      amountUnitSizeColumns,
      linePriceColumns,
      noteColumn,
      format,
    ],
  );

  const repeatedLineMessage = t(
    "validation.unique.share_article_unit_size_must_be_unique",
  );
  const customSave = useMemo(
    () =>
      makeLineCustomSave(
        "delivery_note",
        deliveryNoteId,
        liveLineItems,
        repeatedLineMessage,
      ),
    [deliveryNoteId, liveLineItems, repeatedLineMessage],
  );

  // ``tax_rate`` defaults to the tenant fallback so the model (``OrderableItem``)
  // NOT NULL constraint is satisfied even if the office never picks a
  // share_article (the on-change handler overrides it with the picked article's
  // own tax_rate when one is selected).
  const customEdit = useMemo(
    () => makeContentCustomEdit<DeliveryNoteContentRecord>(defaultTaxRateArticles),
    [defaultTaxRateArticles],
  );

  const apiFunctionsContents = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<DeliveryNoteContentRecord>({
        create: (data) => commissioningDeliveryNoteContentsCreate(data),
        update: (id, data) =>
          commissioningDeliveryNoteContentsPartialUpdate(id, data),
        delete: (id) => commissioningDeliveryNoteContentsDestroy(id),
      }),
    [],
  );

  const apiFunctionsCrates = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<
        CrateDeliveryNoteContentWriteRequest & TableRecord,
        CommissioningCrateContentsDeliveryNoteDestroyParams
      >({
        create: (data) => commissioningCrateContentsDeliveryNoteCreate(data),
        update: (id, data) =>
          commissioningCrateContentsDeliveryNotePartialUpdate(id, data),
        delete: (id, data) =>
          commissioningCrateContentsDeliveryNoteDestroy(id, data),
      }),
    [],
  );

  const { tableProps: crateTableProps } = useDocumentCrateTable({
    crateItems: deliveryNoteData?.crate_items,
    documentField: "delivery_note_id",
    documentId: deliveryNoteId,
    canWrite: !isFinalized && isOffice,
    apiFunctions: apiFunctionsCrates,
    refetchDocument: invalidateDeliveryNote,
    repeatedTypeMessage: t("validation.unique.delivery_note_modal_crate"),
    withoutPrice: true,
    priceDate: deliveryNoteData?.order_date,
  });

  return (
    <Modal
      title={
        deliveryNoteData
          ? `${t("commissioning.delivery_note_details")} ${deliveryNoteData.prefix}-${deliveryNoteData.delivery_note_number}`
          : ""
      }
      open={open}
      onCancel={onClose}
      width={1200}
      footer={[
        <ModalCloseFooter key="close" onClose={onClose} />,
      ]}
    >
      {deliveryNoteData && (
        <div>
          <div className="mb-1em">
            <p>
              <strong>{t("resellers.reseller")}</strong>{" "}
              {deliveryNoteData.reseller_name}
            </p>
            <p>
              <strong>{t("commissioning.delivery_note_date")}</strong>{" "}
              {formatDate(deliveryNoteData.delivery_note_date)}
            </p>
            <p>
              <strong>{t("commissioning.corresponding_order")}</strong>{" "}
              {deliveryNoteData.order_prefix}-{deliveryNoteData.order_number} (
              {formatDateWithFallback(deliveryNoteData.order_date, "")}
              )
            </p>
          </div>
          {isFinalized && (
            <FinalizedNotice
              label={t("commissioning.delivery_note_finalized_notice")}
              at={deliveryNoteData.finalized_at}
            />
          )}

          <EditableTable<DeliveryNoteContentRecord>
            key={deliveryNoteId!}
            columns={columns}
            apiFunctions={apiFunctionsContents}
            initialData={lineItems}
            onSaveSuccess={handleSaveSuccess}
            onDeleteSuccess={handleDeleteSuccess}
            permissions={permissions}
            loading={loading}
            customSave={customSave}
            customEdit={customEdit}
            onDataChange={setLiveLineItems}
          />
          {(showCratesOnDocuments || !!deliveryNoteData.crate_items?.length) && (
            <>
              <div className="document-crates-title">
                <h5>{t("commissioning.crates")}</h5>
              </div>
              <EditableTable
                key={`crates-${deliveryNoteId}`}
                {...crateTableProps}
                loading={loading}
              />
            </>
          )}
        </div>
      )}
    </Modal>
  );
}
