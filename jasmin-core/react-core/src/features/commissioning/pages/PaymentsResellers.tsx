import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";
import { isWeekInPast } from "@shared/utils";
import { useTranslation } from "react-i18next";
import {
  commissioningBulkSendInvoiceRemindersViaEmailCreate,
  commissioningBulkSetToPaidDocumentsCreate,
  commissioningSetInvoiceNotePartialUpdate,
  getCommissioningOrdersOverviewListQueryKey,
  useCommissioningOrdersOverviewList,
} from "@shared/api/generated/commissioning/commissioning";
import type {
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

type CombinedOrderOverviewRow = CombinedOrderOverview & TableRecord;

export default function PaymentsResellers() {
  const { selectedYear, setSelectedYear, selectedWeek, setSelectedWeek } =
    useYearWeekState({ allWeeks: true });
  const [selectedReseller, setSelectedReseller] = useState<string | null>(null);
  const isPast = useMemo(
    () => isWeekInPast(selectedYear, selectedWeek),
    [selectedYear, selectedWeek],
  );
  const [showOnlyNotPaid, setShowOnlyNotPaid] = useState(false);
  // Active Huey-backed reminder-send job, polled by the
  // JobProgressDrawer below. ``null`` when no send is in flight.
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const queryClient = useQueryClient();

  const { t } = useTranslation();
  const { noteColumn } = useNoteColumn({
    tooltipTitle: t("tooltip.payment_resellers_note"),
  });
  const documentColumns = useResellerDocumentColumns();

  const listParams = useMemo<CommissioningOrdersOverviewListParams>(
    () => ({
      year: selectedYear,
      delivery_week: selectedWeek ?? undefined,
      reseller: selectedReseller ?? undefined,
    }),
    [selectedYear, selectedWeek, selectedReseller],
  );

  const { data: rawData, isFetching } =
    useCommissioningOrdersOverviewList(listParams);
  const data = useMemo<CombinedOrderOverviewRow[]>(
    () => (rawData ?? []).map((item) => ({ ...item, key: item.id })),
    [rawData],
  );

  const invalidateData = useCallback(() => {
    queryClient.invalidateQueries({
      queryKey: getCommissioningOrdersOverviewListQueryKey(listParams),
    });
  }, [queryClient, listParams]);
  const { onSaveSuccess, onDeleteSuccess } =
    useInvalidateAfterTableMutation(invalidateData);

  const {
    selectedRowKeys,
    onSelectedRowsChange: handleRowSelectionChange,
    rowSelection: rowSelectionConfig,
  } = useTableRowSelection();

  const columns = useMemo<EditableColumnConfig<CombinedOrderOverviewRow>[]>(
    () =>
      [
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
                  apiFunction={(payload) =>
                    commissioningBulkSetToPaidDocumentsCreate(payload)
                  }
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
    [t, documentColumns, invalidateData, noteColumn],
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
      filtered = filtered.filter((item) => !item.has_been_paid);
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
      {!isPast && (
        <div className="bulk-actions-header">
          <strong>{t("commissioning.for_selected")}</strong>
        </div>
      )}
      {!isPast && (
        <div className="button-row">
          <BulkActionButton
            selectedIds={selectedRowKeys}
            apiFunction={(payload) =>
              commissioningBulkSetToPaidDocumentsCreate(payload)
            }
            buttonText={t("commissioning.set_to_paid_bulk")}
            buttonProps={{ type: "primary" }}
            disabled={
              selectedRowKeys.length === 0 ||
              data.every(
                (item) =>
                  selectedRowKeys.includes(item.id) && item.has_been_paid,
              )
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
              selectedRowKeys.length === 0 ||
              data.every(
                (item) =>
                  selectedRowKeys.includes(item.id) && !item.has_been_paid,
              )
            }
            onSuccess={invalidateData}
            payload={{ model: "invoice" }}
          />
          <BulkActionButton
            selectedIds={selectedRowKeys}
            apiFunction={(payload) =>
              commissioningBulkSendInvoiceRemindersViaEmailCreate(payload)
            }
            buttonText={t("commissioning.send_reminders_bulk_via_email")}
            buttonProps={{ type: "primary" }}
            disabled={
              selectedRowKeys.length === 0 ||
              data.some(
                (item) =>
                  selectedRowKeys.includes(item.id) && item.has_been_paid,
              )
            }
            onSuccess={(responseData) => {
              // The endpoint returns 202 + ``{job_id, kind,
              // status}``. Open the JobProgressDrawer to poll until
              // the Huey worker finishes the per-reseller dispatch.
              const jobId = responseData.job_id;
              if (jobId) setActiveJobId(jobId);
            }}
            payload={{ model: "invoice" }}
          />
        </div>
      )}

      <EditableTable
        key={`${selectedYear}-${selectedWeek}-${selectedReseller}`}
        columns={columns}
        apiFunctions={apiFunctions}
        focusIndex="share_article_name"
        initialData={filteredData}
        loading={isFetching}
        permissions={permissions}
        onSaveSuccess={onSaveSuccess}
        onDeleteSuccess={onDeleteSuccess}
        rowSelection={rowSelectionConfig}
        onSelectedRowsChange={handleRowSelectionChange}
        selectedRowKeys={selectedRowKeys}
        showSearchBar
        pagination={true}
      />

      <ExplainerText title={t("common.info")}>
        {t("explainers.payment_resellers")}
      </ExplainerText>

      <JobProgressDrawer
        jobId={activeJobId}
        onClose={() => {
          // Closing refreshes the payments table — the per-reseller
          // emails just went out; no field on the rows changes today,
          // but invalidating keeps the cache honest if a future
          // change stamps a ``last_reminder_sent_at``.
          invalidateData();
          setActiveJobId(null);
        }}
        title={t("commissioning.send_reminders_bulk_via_email")}
      />
    </div>
  );
}
