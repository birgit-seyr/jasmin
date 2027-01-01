import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningBulkSendInvoiceRemindersViaEmailCreate,
  commissioningBulkSendPaymentReceiptsViaEmailCreate,
  commissioningBulkSetToPaidDocumentsCreate,
  commissioningSetInvoiceNotePartialUpdate,
  getCommissioningOrdersOverviewListQueryKey,
  useCommissioningOrdersOverviewList,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  BulkDocumentRequest,
  CombinedOrderOverview,
  CommissioningOrdersOverviewListParams,
  PatchedSetInvoiceNoteRequest,
} from "@shared/api/generated/models";
import { JobProgressDrawer } from "@shared/ui/JobProgressDrawer";
import { ResellerSelector, WeekSelector } from "@shared/selectors";
import {
  EditableTable,
  gatedByPermissionOnlyEdit,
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
  LabeledSwitch,
  PageHeader,
} from "@shared/ui";
import {
  useInvalidateAfterTableMutation,
  useNoteColumn,
  useTableRowSelection,
  useYearWeekState,
} from "@hooks/index";
import { useResellerDocumentColumns } from "@features/commissioning/hooks/columns/useResellerDocumentColumns";
import { useBulkEmailSend } from "@features/commissioning/hooks/useBulkEmailSend";
import { notify } from "@shared/utils";

type CombinedOrderOverviewRow = CombinedOrderOverview & TableRecord;

const sendReceiptEmails = (ids: string[]) =>
  commissioningBulkSendPaymentReceiptsViaEmailCreate({ ids });

export default function PaymentsResellers() {
  const { selectedYear, setSelectedYear, selectedWeek, setSelectedWeek } =
    useYearWeekState({ allWeeks: true });
  const [selectedReseller, setSelectedReseller] = useState<string | null>(null);
  const [showOnlyNotPaid, setShowOnlyNotPaid] = useState(false);
  const queryClient = useQueryClient();

  const { t } = useTranslation();
  const { noteColumn } = useNoteColumn({
    tooltipTitle: t("tooltip.payment_resellers_note"),
  });
  const documentColumns = useResellerDocumentColumns({ withInvoiceDownload: true });

  const listParams = useMemo<CommissioningOrdersOverviewListParams>(
    () => ({
      year: selectedYear,
      delivery_week: selectedWeek ?? undefined,
      reseller: selectedReseller ?? undefined,
    }),
    [selectedYear, selectedWeek, selectedReseller],
  );

  const {
    data: rawData,
    isFetching,
    isError,
  } = useCommissioningOrdersOverviewList(listParams);
  const data = useMemo<CombinedOrderOverviewRow[]>(
    () => (rawData ?? []).map((item) => ({ ...item, key: item.id })),
    [rawData],
  );

  const invalidateData = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getCommissioningOrdersOverviewListQueryKey(listParams),
    });
  }, [queryClient, listParams]);
  const { onSaveSuccess, onDeleteSuccess } =
    useInvalidateAfterTableMutation(invalidateData);
  // No field on the rows changes with a reminder today; refreshing the table
  // keeps the cache honest if one ever shows the last reminder.
  const { send: sendReminders, drawer: reminderDrawer } = useBulkEmailSend(
    (ids) =>
      commissioningBulkSendInvoiceRemindersViaEmailCreate({
        ids,
        model: "invoice",
      }),
    invalidateData,
  );
  const { send: sendReceipts, drawer: receiptDrawer } = useBulkEmailSend(
    sendReceiptEmails,
    invalidateData,
  );

  // A backend without background jobs sends the receipts within the request and
  // names the invoices it had no time for. The send of those isn't awaited: the
  // payment is recorded, whatever becomes of its receipt.
  const setToPaid = useCallback(
    async (payload: BulkDocumentRequest) => {
      const answer = await commissioningBulkSetToPaidDocumentsCreate(payload);
      const receiptIds = answer.remaining_receipt_ids ?? [];
      if (receiptIds.length > 0) {
        void sendReceipts(receiptIds).catch(() =>
          notify.error(
            t("commissioning.payment_receipts_not_sent", {
              count: receiptIds.length,
            }),
          ),
        );
      }
      return answer;
    },
    [sendReceipts, t],
  );

  const {
    selectedRowKeys,
    onSelectedRowsChange: handleRowSelectionChange,
    rowSelection: rowSelectionConfig,
  } = useTableRowSelection();
  const selectedRows = data.filter((item) => selectedRowKeys.includes(item.id));

  const columns = useMemo<EditableColumnConfig<CombinedOrderOverviewRow>[]>(
    () =>
      [
        documentColumns.resellerName,
        documentColumns.invoiceDate,
        documentColumns.invoiceNumber,
        documentColumns.sumNetto,
        documentColumns.invoiceSentToReseller,
        documentColumns.invoiceSentToAccounting,
        {
          title: <>{t("resellers.has_been_paid")}</>,
          dataIndex: "has_been_paid",
          key: "has_been_paid",
          inputType: "checkbox",
          disabled: true,
          sortable: true,
        },
        {
          title: "",
          dataIndex: "actions",
          key: "actions",
          readOnly: true,
          disabled: true,
          width: "15em",
          render: (_: unknown, record) => (
            <div className="button-row">
              {!record.invoice_cancelled_by && !record.has_been_paid && (
                <BulkActionButton
                  selectedIds={[record.id]}
                  apiFunction={setToPaid}
                  buttonText={t("commissioning.set_to_paid")}
                  buttonProps={{
                    type: "primary",
                    className: "bulk-action-button--flush",
                  }}
                  onSuccess={invalidateData}
                  payload={{ model: "invoice" }}
                />
              )}
            </div>
          ),
        },
        noteColumn,
      ],
    [t, documentColumns, invalidateData, noteColumn, setToPaid],
  );

  const apiFunctions = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<PatchedSetInvoiceNoteRequest & TableRecord>({
        update: (id, updateData) =>
          commissioningSetInvoiceNotePartialUpdate(id, updateData),
      }),
    [],
  );

  const filteredData = useMemo(() => {
    let filtered = data.filter((item) => item.has_finalized_invoice);

    if (showOnlyNotPaid) {
      // A cancelled invoice is no longer owed.
      filtered = filtered.filter(
        (item) => !item.has_been_paid && !item.invoice_cancelled_by,
      );
    }

    return filtered;
  }, [data, showOnlyNotPaid]);

  // Reseller payments are edit-only (add/delete disabled).
  const permissions = useMemo(() => gatedByPermissionOnlyEdit(true), []);

  return (
    <div>
      <PageHeader title={t("commissioning.payments")} />
      <div className="flex-row items-start mb-1em">
        <WeekSelector
          selectedYear={selectedYear}
          setSelectedYear={setSelectedYear}
          selectedWeek={selectedWeek}
          setSelectedWeek={setSelectedWeek}
          include_null_option={true}
        />
      </div>
      <div className="mb-1em">
        <ResellerSelector
          selectedReseller={selectedReseller}
          setSelectedReseller={setSelectedReseller}
          year={selectedYear}
          delivery_week={selectedWeek}
          include_null_option={true}
        />
      </div>
      <div className="section-divider">
        <LabeledSwitch
          value={showOnlyNotPaid}
          onChange={setShowOnlyNotPaid}
          label={t("commissioning.show_only_not_paid")}
          withEyeIcons
        />
      </div>
      <div className="bulk-actions-header">
        <strong>{t("commissioning.for_selected")}</strong>
      </div>
      <div className="button-row">
        <BulkActionButton
          selectedIds={selectedRowKeys}
          apiFunction={setToPaid}
          buttonText={t("commissioning.set_to_paid_bulk")}
          buttonProps={{ type: "primary" }}
          disabled={
            selectedRows.length === 0 ||
            selectedRows.every((item) => item.has_been_paid)
          }
          onSuccess={invalidateData}
          payload={{ model: "invoice" }}
        />
        <BulkActionButton
          selectedIds={selectedRowKeys}
          apiFunction={(payload) =>
            commissioningBulkSetToPaidDocumentsCreate(
              payload,
              { undo: true },
            )
          }
          buttonText={t("commissioning.set_to_unpaid_bulk")}
          buttonProps={{ type: "primary" }}
          disabled={
            selectedRows.length === 0 ||
            selectedRows.every((item) => !item.has_been_paid)
          }
          onSuccess={invalidateData}
          payload={{ model: "invoice" }}
        />
        <BulkActionButton
          selectedIds={selectedRowKeys}
          apiFunction={(payload) => sendReminders(payload.ids)}
          buttonText={t("commissioning.send_reminders_bulk_via_email")}
          buttonProps={{ type: "primary" }}
          disabled={
            selectedRows.length === 0 ||
            selectedRows.some((item) => item.has_been_paid)
          }
        />
      </div>

      <EditableTable
        key={`${selectedYear}-${selectedWeek}-${selectedReseller}`}
        columns={columns}
        apiFunctions={apiFunctions}
        initialData={filteredData}
        loading={isFetching}
        loadError={isError}
        onRetry={invalidateData}
        permissions={permissions}
        onSaveSuccess={onSaveSuccess}
        onDeleteSuccess={onDeleteSuccess}
        rowSelection={rowSelectionConfig}
        onSelectedRowsChange={handleRowSelectionChange}
        selectedRowKeys={selectedRowKeys}
        showSearchBar
        pagination={true}
      />

      <ExplainerText>
        {t("explainers.payment_resellers")}
      </ExplainerText>

      <JobProgressDrawer
        {...reminderDrawer}
        title={t("commissioning.send_reminders_bulk_via_email")}
      />
      <JobProgressDrawer
        {...receiptDrawer}
        title={t("commissioning.send_payment_receipts")}
      />
    </div>
  );
}
