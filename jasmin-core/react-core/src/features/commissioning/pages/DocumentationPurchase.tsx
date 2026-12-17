import type { FormInstance } from "antd";
import { Button } from "antd";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningPurchaseBulkSetAsExpectedCreate,
  commissioningPurchaseCreate,
  commissioningPurchaseDestroy,
  commissioningPurchasePartialUpdate,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  Purchase,
  PurchaseBulkSetAsExpectedItemRequest,
} from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { ExportCsvPurchase } from "@features/commissioning/modals";
import { DownloadIcon } from "@shared/icons";
import { WeekSelector } from "@shared/selectors";
import { StorageSelector } from "@features/commissioning/selectors";
import {
  EditableTable,
  gatedByPermission,
  wrapApiFunctions,
} from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  BulkActionButton,
  ExplainerText,
  MobileStack,
  PastWarningMessage,
  PageHeader,
  ToolTipIcon,
} from "@shared/ui";
import { AddShareArticleEntry } from "@features/commissioning/components";
import OpenOrganicCertificatesButton from "@features/commissioning/components/OpenOrganicCertificatesButton";
import { useNoteColumn, useTableRowSelection } from "@hooks/index";
import {
  useAmountUnitSizeColumns,
  useExpectedActualColumns,
  useLinePriceColumns,
  useOrganicStatusColumn,
  useSellerColumn,
  useSellers,
  useShareArticleColumn,
  useShareArticles,
  useStorageDocumentationPage,
} from "@features/commissioning/hooks";
import type { DocumentationSummaryRecord } from "@features/commissioning/hooks/useDocumentationSummaryPage";

const shareArticleFilters = {
  is_active: true,
  is_purchased: true,
};

/** Rows of the same item: article, unit and size. Suppliers each have a row of
 *  their own, and each planned amount shows on one of them. */
const isSameItem = (
  row: DocumentationSummaryRecord,
  other: DocumentationSummaryRecord,
) =>
  other.share_article === row.share_article &&
  other.unit === row.unit &&
  other.size === row.size;

const carriesPlan = (row: DocumentationSummaryRecord) =>
  !!row.theoretical_purchase_amount ||
  !!row.additional_theoretical_purchase_amount;

/** The amount the plan expects to be bought: the planned amount plus its
 *  manual correction. */
const expectedPurchase = (row: DocumentationSummaryRecord) =>
  (row.theoretical_purchase_amount ?? 0) +
  (row.additional_theoretical_purchase_amount ?? 0);

/** The list shows no expected purchase while the plan expects none. */
const expectedPurchaseOrNone = (row: TableRecord) => {
  const amount = expectedPurchase(row as DocumentationSummaryRecord);
  return amount > 0 ? amount : null;
};
const recordedPurchase = (row: TableRecord) => row.purchase_amount;

/** "Set as expected" books a row's expected amount as bought: only while
 *  nothing of the item is bought in this storage yet, or it would book the
 *  plan on top. */
const canTakeOver = (
  row: DocumentationSummaryRecord | undefined,
  rows: DocumentationSummaryRecord[],
) =>
  !!row &&
  expectedPurchase(row) > 0 &&
  !rows.some(
    (other) => isSameItem(row, other) && Number(other.purchase_amount) > 0,
  );

/** A row showing a plan can go while its item has another row, which then
 *  shows the plan. */
const canDelete = (
  row: DocumentationSummaryRecord,
  rows: DocumentationSummaryRecord[],
) =>
  !carriesPlan(row) ||
  rows.some((other) => other.id !== row.id && isSameItem(row, other));

export default function DocumentationPurchase() {
  const { isStaff } = useRoles();

  // A storage-matched purchase row is worth showing only if it carries a plan
  // or a documented purchase. One documented as 0 counts: hidden, it would
  // still refuse a second entry of the same article and supplier.
  const rowHasData = useCallback(
    (item: DocumentationSummaryRecord) =>
      carriesPlan(item) || item.purchase_amount != null,
    [],
  );

  // Shared week/is_past + summary query + storage selector/filter +
  // storage-stamped customSave + remount key. Purchase-specific bits (columns,
  // seller/organic, mutation endpoints, bulk action) stay below. Week-scoped
  // (no day_number).
  const {
    selectedYear,
    setSelectedYear,
    selectedWeek,
    setSelectedWeek,
    isPast,
    isFetching,
    invalidateData,
    onSaveSuccess,
    onDeleteSuccess,
    selectedStorage,
    setSelectedStorage,
    storages,
    data,
    tableKey,
    customSave,
  } = useStorageDocumentationPage({
    model: "purchase",
    withDay: false,
    rowHasData,
  });
  const [csvExportVisible, setCsvExportVisible] = useState(false);

  const permissions = useMemo(
    () => ({
      ...gatedByPermission(isStaff && !isPast),
      // A new row needs a storage to stamp on it.
      canAdd: isStaff && !isPast && selectedStorage !== null,
      canDeleteRecord: (record: TableRecord) =>
        record.key === -1 ||
        !record.id ||
        canDelete(record as DocumentationSummaryRecord, data),
    }),
    [isStaff, isPast, selectedStorage, data],
  );

  const { noteColumn } = useNoteColumn();
  const { sellers } = useSellers();
  const { shareArticleColumn, shareArticles } = useShareArticleColumn({
    filters: shareArticleFilters,
    showFruitsAndVegs: true,
    autofillContext: "purchase",
    sellers,
  });

  const { pricePerUnit } = useLinePriceColumns({ priceWithUnit: true });
  const { expectedColumn, actualColumn } = useExpectedActualColumns({
    expectedKey: "theoretical_purchase",
    expectedTitleKey: "commissioning.expected_purchase",
    expectedAmount: expectedPurchaseOrNone,
    actualTitleKey: "commissioning.actual_purchase",
    actualAmount: recordedPurchase,
  });

  const { amountUnitSizeColumns } = useAmountUnitSizeColumns({
    showAmount: false,
    overrides: {
      unit: {
        disabled: (record: Record<string, unknown>) => {
          if (record.key != -1) return true;
        },
      },
      size: {
        disabled: (record: Record<string, unknown>) => {
          if (record.key != -1) return true;
        },
      },
    },
  });

  const { t } = useTranslation();
  const organicStatusColumn = useOrganicStatusColumn();

  const { refetch: refetchShareArticles } =
    useShareArticles(shareArticleFilters);

  const sellerColumn = useSellerColumn({
    overrides: { align: "left", sortable: true, required: true },
  });

  const customEdit = useCallback(
    (record: TableRecord, form: FormInstance) => {
      if (record.key === -1) {
        const defaultValues: Record<string, unknown> = { size: "M" };
        form.setFieldsValue(defaultValues);
        return { ...record, ...defaultValues } as TableRecord;
      }

      const formValues: Record<string, unknown> = {};
      const recordUpdates: Record<string, unknown> = {};
      const r = record as Record<string, unknown>;

      if (r.purchase_amount !== null && r.purchase_amount !== undefined) {
        formValues.amount = r.purchase_amount;
        recordUpdates.amount = r.purchase_amount;
      }

      if (Object.keys(formValues).length > 0) {
        form.setFieldsValue(formValues);
      }

      return { ...record, ...recordUpdates } as TableRecord;
    },
    [],
  );

  const {
    selectedRowKeys,
    onSelectedRowsChange: handleRowSelectionChange,
    rowSelection: rowSelectionConfig,
  } = useTableRowSelection((record: TableRecord) => record.key === -1);

  const apiFunctions = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<Purchase & TableRecord>({
        create: (payload) => commissioningPurchaseCreate(payload),
        update: (id, payload) =>
          commissioningPurchasePartialUpdate(id, payload),
        delete: (id) => commissioningPurchaseDestroy(id),
      }),
    [],
  );

  const columns = useMemo<EditableColumnConfig<TableRecord>[]>(
    () => [
      {
        ...shareArticleColumn,
        disabled: (record: TableRecord) => record.key != -1,
      },
      ...amountUnitSizeColumns,
      expectedColumn,
      { ...actualColumn, required: true },
      sellerColumn,
      // The share article's organic status, shown only. Red when the article is
      // organic or in conversion but the seller holds no certificate valid in
      // the purchase's week.
      ...organicStatusColumn.map((column) => ({
        ...column,
        title: (
          <>
            {t("commissioning.organic_status")}
            <ToolTipIcon title={t("tooltip.purchase_organic_status")} />
          </>
        ),
        disabled: true,
        readOnly: true,
        render: (value: unknown, record: TableRecord, index: number) => {
          // A new row has no status of its own until it is saved.
          const status =
            value ??
            shareArticles.find((each) => each.value === record.share_article)
              ?.organic_status;
          const label = column.render?.(status, record, index);
          // In the row being edited, ``seller_name`` holds the picked id.
          const seller = sellers.find((each) => each.value === record.seller);
          return (
            <>
              {record.organic_certificate_missing ? (
                <span className="text-error">{label}</span>
              ) : (
                label
              )}
              <OpenOrganicCertificatesButton
                sellerId={record.seller as string | null | undefined}
                sellerName={seller?.label ?? String(record.seller_name ?? "")}
              />
            </>
          );
        },
      })),
      { ...pricePerUnit, title: t("commissioning.price_per_unit") },
      noteColumn,
    ],
    [
      shareArticleColumn,
      shareArticles,
      amountUnitSizeColumns,
      expectedColumn,
      actualColumn,
      t,
      sellerColumn,
      sellers,
      organicStatusColumn,
      pricePerUnit,
      noteColumn,
    ],
  );

  return (
    <div>
      <PageHeader title={t("commissioning.documentation_purchase")} />

      <MobileStack>
        <WeekSelector
          selectedYear={selectedYear}
          setSelectedYear={setSelectedYear}
          selectedWeek={selectedWeek}
          setSelectedWeek={setSelectedWeek}
        />
        <StorageSelector
          selectedStorage={selectedStorage}
          setSelectedStorage={setSelectedStorage}
        />
      </MobileStack>

      {isPast && (
        <PastWarningMessage>{t("table.past_week_readonly")}</PastWarningMessage>
      )}
      {!isPast && (
        <div className="bulk-actions-header">
          <strong>{t("commissioning.for_selected")}</strong>
        </div>
      )}
      {!isPast && selectedStorage && (
        <div className="button-row-spaced">
          <BulkActionButton
            selectedIds={selectedRowKeys}
            apiFunction={(payload) => {
              const selectedData: PurchaseBulkSetAsExpectedItemRequest[] = (
                payload.ids as string[]
              ).flatMap((id) => {
                // The button is enabled only for rows that can be taken over.
                const row = data.find((item) => item.id === id);
                if (!row?.share_article) return [];
                return [
                  {
                    id: row.share_article,
                    // The bought amount replaces the day's whole plan, its
                    // manual correction included: booking the plan alone
                    // would take the correction back out of stock.
                    theoretical_purchase_amount:
                      expectedPurchase(row).toFixed(2),
                    theoretical_purchase_unit: row.unit,
                    theoretical_purchase_size: row.size,
                    year: selectedYear,
                    delivery_week: selectedWeek,
                    storage: selectedStorage,
                    seller: row.seller,
                  },
                ];
              });
              return commissioningPurchaseBulkSetAsExpectedCreate({
                selectedData,
              });
            }}
            buttonText={t("commissioning.set_as_expected_purchase_for", {
              storage:
                storages.find((s) => s.id === selectedStorage)?.name ?? "",
            })}
            buttonProps={{ type: "primary" }}
            disabled={
              selectedRowKeys.length === 0 ||
              selectedRowKeys.some(
                (key) =>
                  !canTakeOver(
                    data.find((item) => item.id === key),
                    data,
                  ),
              )
            }
            refreshData={invalidateData}
            onSuccess={invalidateData}
          />
        </div>
      )}

      <EditableTable
        key={tableKey}
        columns={columns}
        apiFunctions={apiFunctions}
        focusIndex="share_article_name"
        initialData={data}
        onSaveSuccess={onSaveSuccess}
        onDeleteSuccess={onDeleteSuccess}
        loading={isFetching}
        customSave={customSave}
        customEdit={customEdit}
        permissions={permissions}
        rowSelection={!isPast ? rowSelectionConfig : undefined}
        onSelectedRowsChange={handleRowSelectionChange}
        selectedRowKeys={selectedRowKeys}
        uniqueCheck={["share_article", "unit", "size", "seller"]}
        uniqueCheckMessage={t("validation.unique.documentation_purchase")}
        keyboardAddShortcut={true}
      />
      <ExportCsvPurchase
        open={csvExportVisible}
        onClose={() => setCsvExportVisible(false)}
      />

      <AddShareArticleEntry
        disabled={isPast}
        defaultValues={{ is_purchased: true }}
        onSuccess={() => refetchShareArticles()}
      />
      <div>
        <Button
          onClick={() => setCsvExportVisible(true)}
          className="download-button"
          icon={<DownloadIcon />}
        >
          {t("commissioning.csv_export_purchase")}
        </Button>
      </div>
      <ExplainerText title={t("common.info")}>
        {t("explainers.purchase")}
      </ExplainerText>
    </div>
  );
}
