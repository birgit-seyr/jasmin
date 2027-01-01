import { useQueryClient } from "@tanstack/react-query";
import { Button, Card, Flex, Radio, Typography } from "antd";
import dayjs from "dayjs";
import type { Dispatch, Key, SetStateAction } from "react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningBulkDeleteDocumentsCreate,
  getCommissioningOrdersOverviewListQueryKey,
  useCommissioningInvoicesCreateStornoCreate,
  useCommissioningOrdersOverviewList,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CombinedOrderOverview,
  CommissioningOrdersOverviewListParams,
} from "@shared/api/generated/models";
import BulkSendDocumentsButton from "@features/commissioning/components/BulkSendDocumentsButton";
import { useResellerDocumentColumns } from "@features/commissioning/hooks/columns/useResellerDocumentColumns";
import { useInvoiceDocuments } from "@features/commissioning/hooks/useInvoiceDocuments";
import { InvoiceModal } from "@features/commissioning/modals";
import StornoInvoiceModal from "@features/commissioning/modals/StornoInvoiceModal";
import { InvoicePDFButton } from "@features/commissioning/pdfs";
import { generateAndUploadInvoicePDF } from "@features/commissioning/pdfs/forResellers/generateInvoicePDF";
import {
  GroupByMonthIcon,
  GroupByWeekIcon,
  TableViewIcon,
} from "@shared/icons";
import { ResellerSelector, YearSelector } from "@shared/selectors";
import { generatePdfFilename, notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import { EditableTable, READ_ONLY_PERMISSION } from "@shared/tables";
import type {
  EditableColumnConfig,
  EditableTableProps,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  BulkActionButton,
  ExplainerText,
  LoadFailedAlert,
  ToolTipIcon,
  ViewDetailsButton,
  PageHeader,
} from "@shared/ui";
import {
  useCurrency,
  useDateFormat,
  useInvalidateAfterTableMutation,
  useTableRowSelection,
  useTenant,
} from "@hooks/index";
import {
  loadTenantLanguageT,
  useTenantLanguageT,
} from "@hooks/configuration/useTenantLanguageT";

const { Text } = Typography;

const GROUPING_MODES = {
  NONE: "none",
  WEEK: "week",
  MONTH: "month",
} as const;

type GroupingMode = (typeof GROUPING_MODES)[keyof typeof GROUPING_MODES];

/** A table row: the generated overview shape + the EditableTable key. */
type InvoiceOverviewRow = CombinedOrderOverview & TableRecord;

interface GroupData {
  key: string;
  name: string;
  items: InvoiceOverviewRow[];
  totalAmount: number;
  canInvoice: boolean;
}

/**
 * The selection props of one group's table. A table drops the ticks it has no
 * row for, so it gets the page's ticks without the other groups' and gives back
 * only its own.
 */
function groupSelection(
  groups: Record<string, GroupData>,
  groupKey: string,
  selectedRowKeys: (string | number)[],
  setSelectedRowKeys: Dispatch<SetStateAction<(string | number)[]>>,
) {
  const inOtherGroup = (key: Key) =>
    Object.entries(groups).some(
      ([otherKey, group]) =>
        otherKey !== groupKey && group.items.some((item) => item.key === key),
    );
  return {
    selectedRowKeys: selectedRowKeys.filter((key) => !inOtherGroup(key)),
    onSelectedRowsChange: (keys: Key[]) =>
      setSelectedRowKeys((previous) => [
        ...previous.filter(inOtherGroup),
        ...(keys as (string | number)[]),
      ]),
  };
}

const deleteInvoices = (payload: { ids: string[] }) =>
  commissioningBulkDeleteDocumentsCreate({
    ids: payload.ids,
    model: "invoice" as const,
  });

export default function Invoices() {
  const [selectedReseller, setSelectedReseller] = useState<string | null>(null);
  const [groupingMode, setGroupingMode] = useState<GroupingMode>(
    GROUPING_MODES.NONE,
  );
  const {
    selectedRowKeys,
    setSelectedRowKeys,
    onSelectedRowsChange: handleRowSelectionChange,
    rowSelection: rowSelectionConfig,
  } = useTableRowSelection();
  // The overview filters by the order's ISO year, which the days around New
  // Year don't share with the calendar.
  const [selectedYear, setSelectedYear] = useState(() => dayjs().isoWeekYear());
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const { getSetting, tenant, logoUrl, bioLogoUrl } = useTenant();
  const { formatCurrency } = useCurrency();
  const queryClient = useQueryClient();

  const [modalVisible, setModalVisible] = useState(false);
  const [selectedInvoiceId, setSelectedInvoiceId] = useState<string | null>(
    null,
  );

  // Storno modal
  const [stornoModalVisible, setStornoModalVisible] = useState(false);
  const [stornoTargetInvoiceId, setStornoTargetInvoiceId] = useState<
    string | null
  >(null);
  const [stornoTargetLabel, setStornoTargetLabel] = useState("");
  const [creatingStorno, setCreatingStorno] = useState(false);
  const createStornoMutation = useCommissioningInvoicesCreateStornoCreate({
    mutation: { meta: { silent: true } },
  });

  const { monthFormat } = useDateFormat();
  const documentColumns = useResellerDocumentColumns({
    withDeliveryNoteDownload: true,
  });

  const listParams = useMemo<CommissioningOrdersOverviewListParams>(
    () => ({
      year: selectedYear,
      ...(selectedReseller ? { reseller: selectedReseller } : {}),
    }),
    [selectedYear, selectedReseller],
  );

  const { data: ordersData, isFetching: loading, isError } =
    useCommissioningOrdersOverviewList(listParams, {
      // Only fetch once a reseller is chosen — don't load the full
      // all-reseller overview on mount / before a selection.
      query: { enabled: Boolean(selectedReseller) },
    });

  const orders = useMemo(() => ordersData ?? [], [ordersData]);

  // Reset row selection when params change
  useEffect(() => {
    setSelectedRowKeys([]);
  }, [selectedYear, selectedReseller, setSelectedRowKeys]);

  const refreshRows = useCallback(
    () =>
      queryClient.invalidateQueries({
        queryKey: getCommissioningOrdersOverviewListQueryKey(listParams),
      }),
    [queryClient, listParams],
  );
  const invalidateData = useCallback(() => {
    void refreshRows();
  }, [refreshRows]);
  const { onSaveSuccess, onDeleteSuccess } =
    useInvalidateAfterTableMutation(invalidateData);

  const {
    createInvoices,
    createSummaryInvoice,
    finalizeInvoices,
    handleInvoicesCreated,
    handleSummaryInvoiceCreated,
    handleInvoicesFinalized,
    storingInvoiceIds,
  } = useInvoiceDocuments(orders, refreshRows);

  // Derive table rows directly from the query result. The table is
  // read-only (READ_ONLY_PERMISSION below), so there's no need to mirror
  // ordersData into local state — that would cost an extra render cycle and
  // create a stale-state timing trap in tests.
  const data = useMemo<InvoiceOverviewRow[]>(
    () =>
      orders.map((item) => ({
        ...item,
        // An invoice whose PDF is being made right now isn't missing one.
        ...(item.invoice_id !== null &&
        storingInvoiceIds.includes(item.invoice_id)
          ? { invoice_has_file: true }
          : {}),
        key: item.id,
      })),
    [orders, storingInvoiceIds],
  );

  const filteredData = useMemo(() => {
    return data.filter((item) => item.delivery_note_id !== null);
  }, [data]);

  const selectedRows = useMemo(
    () => data.filter((item) => selectedRowKeys.includes(item.id)),
    [data, selectedRowKeys],
  );
  const selectionHasFinalizedInvoice = selectedRows.some(
    (row) => row.has_finalized_invoice,
  );
  // A summary invoice spans several rows and counts once.
  const selectedDraftInvoiceCount = new Set(
    selectedRows.flatMap((row) =>
      row.has_invoice && !row.has_finalized_invoice && row.invoice_id
        ? [row.invoice_id]
        : [],
    ),
  ).size;

  // Invoice ids of the selected rows that carry a finalized invoice — the
  // only ones that can have an e-PDF to bundle into the bulk ZIP. A summary
  // invoice spans several rows and goes in once.
  const selectedFinalizedInvoiceIds = useMemo(
    () => [
      ...new Set(
        selectedRows.flatMap((item) =>
          item.has_finalized_invoice && item.invoice_id ? [item.invoice_id] : [],
        ),
      ),
    ],
    [selectedRows],
  );

  const handleDownloadBulkZip = useCallback(async () => {
    // Lazy-load the bulk-ZIP flow (and its fflate dependency) only
    // on click, keeping them out of the page's eager bundle.
    const { downloadSelectedInvoiceEpdfsZip } =
      await import("@features/commissioning/pdfs/forResellers/bulkInvoiceZip");
    await downloadSelectedInvoiceEpdfsZip(
      selectedFinalizedInvoiceIds,
      t,
      tenantT,
      `${generatePdfFilename([t("commissioning.invoices"), selectedYear])}.zip`,
    );
  }, [selectedFinalizedInvoiceIds, t, tenantT, selectedYear]);

  const groupedData = useMemo<Record<string, GroupData>>(() => {
    if (groupingMode === GROUPING_MODES.NONE) {
      return {
        ungrouped: {
          key: "ungrouped",
          name: "",
          items: data,
          totalAmount: 0,
          canInvoice: true,
        },
      };
    }

    const groups: Record<string, GroupData> = {};

    filteredData.forEach((item) => {
      if (!item.delivery_note_date) return;

      let groupKey: string;
      let groupName: string;

      switch (groupingMode) {
        case GROUPING_MODES.WEEK: {
          const weekDate = dayjs(item.delivery_note_date);
          groupKey = `${weekDate.isoWeekYear()}-W${String(weekDate.isoWeek()).padStart(2, "0")}`;
          groupName = `${t("commissioning.week")} ${weekDate.isoWeek()}, ${weekDate.isoWeekYear()}`;
          break;
        }
        case GROUPING_MODES.MONTH: {
          const monthDate = dayjs(item.delivery_note_date);
          groupKey = `${monthDate.year()}-${String(monthDate.month() + 1).padStart(2, "0")}`;
          groupName = monthDate.format(monthFormat);
          break;
        }
        default:
          groupKey = "default";
          groupName = t("commissioning.all_items");
      }

      const group = (groups[groupKey] ??= {
        key: groupKey,
        name: groupName,
        items: [],
        totalAmount: 0,
        canInvoice: true,
      });

      group.items.push(item);
      // A summary invoice's full amount stands at each of its deliveries;
      // the sum counts each delivery's own share of it.
      group.totalAmount += parseFloat(item.delivery_sum_netto || "0");

      if (item.has_invoice) {
        group.canInvoice = false;
      }
    });

    const sortedGroups: Record<string, GroupData> = {};
    Object.entries(groups)
      .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
      .reverse()
      .forEach(([key, group]) => {
        sortedGroups[key] = group;
      });

    return sortedGroups;
  }, [filteredData, groupingMode, t, data, monthFormat]);

  const handleOpenModal = useCallback((record: CombinedOrderOverview) => {
    setSelectedInvoiceId(record.invoice_id);
    setModalVisible(true);
  }, []);

  const handleCloseModal = useCallback(() => {
    setModalVisible(false);
    setTimeout(() => {
      setSelectedInvoiceId(null);
    }, 300);
    invalidateData();
  }, [invalidateData]);

  const handleOpenStornoModal = useCallback((record: CombinedOrderOverview) => {
    setStornoTargetInvoiceId(record.invoice_id);
    setStornoTargetLabel(record.invoice_number ?? "");
    setStornoModalVisible(true);
  }, []);

  const handleCreateStorno = useCallback(
    async (reason: string) => {
      if (!stornoTargetInvoiceId) return;
      setCreatingStorno(true);
      try {
        await loadTenantLanguageT(tenant);
        const storno = await createStornoMutation.mutateAsync({
          id: stornoTargetInvoiceId,
          data: { reason },
        });
        const stornoId = storno.id;
        setCreatingStorno(false);
        setStornoModalVisible(false);
        setStornoTargetInvoiceId(null);
        // Show the storno at once; building its PDF below takes seconds.
        invalidateData();

        if (stornoId) {
          try {
            await generateAndUploadInvoicePDF(
              stornoId,
              tenant,
              getSetting,
              logoUrl,
              bioLogoUrl,
            );
          } catch {
            // The storno itself was created + finalized (legal cancellation
            // is done) — only the PDF/e-invoice generation failed. Tell the
            // office so they can regenerate it rather than assume it's there.
            notify.warning(t("commissioning.storno_pdf_failed"));
          }
        }

        invalidateData();
      } catch (err) {
        setCreatingStorno(false);
        // Surface the backend's domain error (e.g. "invoice cannot be
        // cancelled") instead of failing silently with the modal still open.
        notify.error(getErrorMessage(err, t("commissioning.storno_failed")));
      }
    },
    [
      stornoTargetInvoiceId,
      createStornoMutation,
      invalidateData,
      t,
      tenant,
      getSetting,
      logoUrl,
      bioLogoUrl,
    ],
  );

  const normalColumns = useMemo<EditableColumnConfig<InvoiceOverviewRow>[]>(
    () => [
      documentColumns.deliveryNoteDate,
      documentColumns.deliveryNoteNumber,
      documentColumns.orderDate,
      documentColumns.orderNumber,
      documentColumns.invoiceDate,
      {
        ...documentColumns.sumNetto,
        // Only this page groups by week and month, which the hint explains.
        title: (
          <>
            {t("commissioning.invoice_total_amount_netto")}
            <ToolTipIcon title={t("tooltip.invoice_total_amount_netto")} />
          </>
        ),
      },
      documentColumns.invoiceNumber,
      {
        title: "",
        dataIndex: "actions",
        key: "actions",
        readOnly: true,
        disabled: true,
        width: "32em",
        render: (_: unknown, record) => (
          <div className="button-row">
            <>
              {record.has_invoice && (
                <ViewDetailsButton
                  onClick={() => handleOpenModal(record)}
                  label={t("commissioning.view_details_invoice")}
                />
              )}
              {!record.has_finalized_invoice && record.has_invoice && (
                <BulkActionButton
                  selectedIds={[record.id]}
                  apiFunction={finalizeInvoices}
                  buttonText={t("commissioning.finalize_invoice")}
                  buttonProps={{
                    type: "primary",
                    danger: false,
                    className: "bulk-action-button--flush",
                  }}
                  confirmMessage={t("commissioning.confirm_finalize_invoices", {
                    count: 1,
                  })}
                  onSuccess={handleInvoicesFinalized}
                />
              )}
              {!record.has_finalized_invoice && record.has_invoice && (
                <BulkActionButton
                  selectedIds={[record.id]}
                  apiFunction={deleteInvoices}
                  buttonText={t("commissioning.delete_invoice")}
                  buttonProps={{
                    type: "primary",
                    danger: true,
                    className: "bulk-action-button--flush",
                  }}
                  confirmMessage={t("commissioning.confirm_delete_invoices", {
                    count: 1,
                  })}
                  onSuccess={invalidateData}
                />
              )}
              {record.has_finalized_invoice && (
                <InvoicePDFButton invoiceId={record.invoice_id} buttonSize="small" />
              )}
              {record.has_finalized_invoice && !record.invoice_cancelled_by && (
                <Button
                  size="small"
                  danger
                  onClick={() => handleOpenStornoModal(record)}
                >
                  {t("commissioning.create_storno")}
                </Button>
              )}
              {record.invoice_storno_id && (
                <InvoicePDFButton
                  invoiceId={record.invoice_storno_id}
                  buttonText={`${t("commissioning.storno_e_pdf")} ${record.invoice_storno_number || ""}`}
                  buttonSize="small"
                />
              )}
              {!record.has_invoice && (
                <BulkActionButton
                  selectedIds={[record.id]}
                  apiFunction={createInvoices}
                  buttonText={t("commissioning.create_invoice")}
                  buttonProps={{
                    type: "primary",
                    className: "bulk-action-button--flush",
                  }}
                  onSuccess={handleInvoicesCreated}
                />
              )}
            </>
          </div>
        ),
      },
      documentColumns.invoiceSentToReseller,
      documentColumns.invoiceSentToAccounting,
    ],
    [
      t,
      documentColumns,
      handleOpenModal,
      handleOpenStornoModal,
      createInvoices,
      finalizeInvoices,
      handleInvoicesCreated,
      handleInvoicesFinalized,
      invalidateData,
    ],
  );

  useEffect(() => {
    setSelectedRowKeys([]);
  }, [groupingMode, setSelectedRowKeys]);

  // Single EditableTable render path for both the flat and grouped views —
  // they share every config except initialData (+ a few per-view overrides
  // passed through ``extra``; ``key`` is pulled out since React treats it
  // specially and it can't ride along in a prop spread).
  const renderInvoiceTable = (
    items: InvoiceOverviewRow[],
    {
      key,
      ...extra
    }: { key?: string } & Partial<EditableTableProps<InvoiceOverviewRow>> = {},
  ) => (
    <EditableTable
      key={key}
      columns={normalColumns}
      initialData={items}
      loading={loading}
      permissions={READ_ONLY_PERMISSION}
      // Paginate only the flat table view; when grouped by week/month each
      // group's table shows all its rows (per-group pagination reads oddly).
      pagination={groupingMode === GROUPING_MODES.NONE}
      rowSelection={rowSelectionConfig}
      onSelectedRowsChange={handleRowSelectionChange}
      selectedRowKeys={selectedRowKeys}
      showSearchBar
      {...extra}
    />
  );

  const renderGroupedView = () => (
    <div>
      {Object.entries(groupedData).map(([groupKey, group]) => (
        <Card
          key={groupKey}
          className="invoice-group-card mb-16"
          classNames={{ header: "invoice-group-card-header" }}
          title={
            <div className="flex-center-y invoice-group-card__title">
              <span>{group.name}</span>
              <Flex align="center" gap={16}>
                <Text>
                  {t("commissioning.sum")}
                  <ToolTipIcon title={t("tooltip.invoice_group_sum")} />
                </Text>
                <Text strong className="text-success">
                  {formatCurrency(group.totalAmount)}
                </Text>
              </Flex>
            </div>
          }
        >
          {renderInvoiceTable(group.items, {
            className: "w-max custom-jasmin-table invoice-group-table",
            ...groupSelection(groupedData, groupKey, selectedRowKeys, setSelectedRowKeys),
          })}
        </Card>
      ))}
    </div>
  );

  const renderTableView = () =>
    renderInvoiceTable(filteredData, {
      key: `${selectedYear}-${selectedReseller}`,
      onSaveSuccess,
      onDeleteSuccess,
    });

  return (
    <div>
      <PageHeader title={t("commissioning.orders_without_invoices")} />
      <YearSelector
        selectedYear={selectedYear}
        setSelectedYear={setSelectedYear}
      />

      <div className="mt-1em mb-1em">
        {/* Every active reseller stays selectable: this page is also where an
            already-invoiced reseller's invoice gets cancelled (storno),
            re-downloaded or re-sent, and the orders table below only loads
            once a reseller is picked. The dropdown marks the ones with open
            orders instead of hiding the rest. */}
        <ResellerSelector
          selectedReseller={selectedReseller}
          setSelectedReseller={setSelectedReseller}
        />
      </div>

      <div className="flex-between">
        <div>
          <Radio.Group
            value={groupingMode}
            onChange={(e) => setGroupingMode(e.target.value)}
          >
            <Radio.Button
              value={GROUPING_MODES.NONE}
              className={
                groupingMode === GROUPING_MODES.NONE
                  ? "invoice-grouping-active"
                  : undefined
              }
            >
              <TableViewIcon /> {t("commissioning.table_view")}
            </Radio.Button>
            <Radio.Button
              value={GROUPING_MODES.WEEK}
              className={
                groupingMode === GROUPING_MODES.WEEK
                  ? "invoice-grouping-active"
                  : undefined
              }
            >
              <GroupByWeekIcon /> {t("commissioning.group_by_week")}
            </Radio.Button>
            <Radio.Button
              value={GROUPING_MODES.MONTH}
              className={
                groupingMode === GROUPING_MODES.MONTH
                  ? "invoice-grouping-active"
                  : undefined
              }
            >
              <GroupByMonthIcon /> {t("commissioning.group_by_month")}
            </Radio.Button>
          </Radio.Group>
          <ToolTipIcon title={t("tooltip.grouping_mode_date")} />
        </div>
      </div>
      <div className="invoices__selection-label">
        <strong>{t("commissioning.for_selected")}</strong>
      </div>
      <div className="button-row">
        {" "}
        <BulkActionButton
          selectedIds={selectedRowKeys}
          apiFunction={createSummaryInvoice}
          buttonText={t("commissioning.create_summary_invoice_for_selected")}
          buttonProps={{ type: "primary" }}
          disabled={selectedRowKeys.length < 2 || selectionHasFinalizedInvoice}
          onSuccess={handleSummaryInvoiceCreated}
        />
        <ToolTipIcon title={t("tooltip.create_summary_invoice_for_selected")} />
        <BulkActionButton
          selectedIds={selectedRowKeys}
          apiFunction={createInvoices}
          buttonText={t("commissioning.create_invoice_for_selected")}
          buttonProps={{ type: "primary" }}
          disabled={
            selectedRowKeys.length === 0 || selectionHasFinalizedInvoice
          }
          onSuccess={handleInvoicesCreated}
        />
        <ToolTipIcon title={t("tooltip.create_invoice_for_selected")} />
      </div>
      <div className="invoices__button-row">
        <BulkActionButton
          selectedIds={selectedRowKeys}
          apiFunction={deleteInvoices}
          buttonText={t("commissioning.delete_invoices")}
          buttonProps={{ type: "primary", danger: true }}
          confirmMessage={t("commissioning.confirm_delete_invoices", {
            count: selectedDraftInvoiceCount,
          })}
          onSuccess={invalidateData}
          disabled={
            selectedRowKeys.length === 0 ||
            selectionHasFinalizedInvoice ||
            selectedRows.some((row) => !row.has_invoice)
          }
        />
        <ToolTipIcon title={t("tooltip.delete_invoices")} />

        <BulkActionButton
          selectedIds={selectedRowKeys}
          apiFunction={finalizeInvoices}
          buttonText={t("commissioning.finalize_invoices")}
          buttonProps={{ type: "primary" }}
          confirmMessage={t("commissioning.confirm_finalize_invoices", {
            count: selectedDraftInvoiceCount,
          })}
          disabled={
            selectedDraftInvoiceCount === 0 || selectionHasFinalizedInvoice
          }
          onSuccess={handleInvoicesFinalized}
        />
        <ToolTipIcon title={t("tooltip.finalize_invoices")} />
      </div>
      <div className="invoices__selection-label">
        <strong>{t("resellers.for_selected_finalized")}</strong>
      </div>
      <div className="invoices__button-row mb-16">
        <BulkSendDocumentsButton
          model="invoice"
          rows={data}
          selectedIds={selectedRowKeys}
          onClose={invalidateData}
        />
        {/* Download the selected invoices' finalized e-PDFs (ZUGFeRD) as a
              single ZIP, built client-side. Enabled whenever at least one
              selected row carries a finalized invoice; non-finalized rows are
              skipped and an empty result surfaces a subtle notice. */}
        <BulkActionButton
          selectedIds={selectedRowKeys}
          apiFunction={handleDownloadBulkZip}
          buttonText={t("download.selected_invoices_bulk_zip")}
          buttonProps={{ type: "primary" }}
          errorMessage={t("download.bulk_zip_failed")}
          disabled={selectedFinalizedInvoiceIds.length === 0}
        />
      </div>

      {isError && !loading && selectedReseller && <LoadFailedAlert onRetry={invalidateData} />}
      {groupingMode === GROUPING_MODES.NONE
        ? renderTableView()
        : renderGroupedView()}

      <ExplainerText>
        {t("explainers.invoices")}
      </ExplainerText>

      {modalVisible && selectedInvoiceId && (
        <InvoiceModal
          open={modalVisible}
          onClose={handleCloseModal}
          invoiceId={selectedInvoiceId}
        />
      )}

      <StornoInvoiceModal
        open={stornoModalVisible}
        invoiceLabel={stornoTargetLabel}
        loading={creatingStorno}
        onCancel={() => {
          setStornoModalVisible(false);
          setStornoTargetInvoiceId(null);
        }}
        onConfirm={handleCreateStorno}
      />
    </div>
  );
}
