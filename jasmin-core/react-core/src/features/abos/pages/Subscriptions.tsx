/**
 * Subscriptions page. Deliberately thin: modal + row-selection
 * state and layout live here; the data sources are ``useSubscriptionListData``,
 * every column shape (incl. the valid_until auto-fill handlers) is
 * ``useSubscriptionListColumns``.
 */

import { AdminConfirmationModalSubscriptions } from "@features/abos/modals/AdminConfirmationModalSubscriptions";
import { CancelSubscriptionModal } from "@features/abos/modals/CancelSubscriptionModal";
import { RejectSubscriptionModal } from "@features/abos/modals/RejectSubscriptionModal";
import SepaSetupModal from "@features/members/modals/SepaSetupModal";
import { getPaymentsBillingProfilesMandateStatusListQueryKey } from "@shared/api/generated/payments/payments";
import { isSepaMandateActiveForTerm } from "@shared/utils";
import { useQueryClient } from "@tanstack/react-query";
import { PaymentCycleEnum } from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { LoggingModal, SepaMandateDetailsModal } from "@shared/modals";
import type { SepaMandateStatus } from "@shared/api/generated/models";
import { EditableTable, gatedByPermission, isNewRow } from "@shared/tables";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";
import { DateRangeStatusLegend, ExplainerText, PageHeader } from "@shared/ui";
import { Badge, Button } from "antd";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import ExistingSubscriptionImportModal from "@features/abos/modals/ExistingSubscriptionImportModal";
import {
  OnboardingModeBanner,
  OnboardingModeSwitch,
} from "@features/members/components/OnboardingMode";
import SubscriptionsBulkActions from "@features/abos/components/SubscriptionsBulkActions";
import { useSubscriptionListColumns } from "@features/abos/hooks/columns/useSubscriptionListColumns";
import { useAdminConfirmationModalSubscriptions } from "@features/abos/hooks/modals/useAdminConfirmationModalSubscriptions";
import { useRejectSubscriptionModal } from "@features/abos/hooks/modals/useRejectSubscriptionModal";
import { useSubscriptionListApiFunctions } from "@features/abos/hooks/useSubscriptionListApiFunctions";
import { useSubscriptionListData } from "@features/abos/hooks/useSubscriptionListData";
import { findRenewalOverlaps } from "@features/abos/utils/renewalOverlap";
import { stillRuns } from "@features/abos/utils/subscriptionTerm";
import SubscriptionStatsCards from "@features/abos/components/SubscriptionStatsCards";
import {
  useDateFormat,
  useSepaMandateStatus,
  useTableRowSelection,
  useTenant,
} from "@hooks/index";
import { notify } from "@shared/utils";
import type { SubscriptionRecord } from "./types";
import { validateCancelledDate } from "./validation";

// The page lists only subscriptions holding a place, so one a save put on the
// waiting list leaves it.
const isOnWaitingList = (record: TableRecord) =>
  Boolean((record as SubscriptionRecord).on_waiting_list);

// The term that ends with ``subscription`` when that one is cancelled. One
// handed over to another member stays.
const findRenewal = (
  rows: SubscriptionRecord[],
  subscription: SubscriptionRecord | null,
): SubscriptionRecord | null =>
  rows.find(
    (row) =>
      subscription !== null &&
      row.previous_subscription === subscription.id &&
      row.member === subscription.member &&
      stillRuns(row) &&
      !row.admin_rejected_at,
  ) ?? null;

export default function Subscriptions() {
  const { t } = useTranslation();
  const { dateFormat } = useDateFormat();
  const { isOffice } = useRoles();
  const { getSetting } = useTenant();
  const allowsWaitingList = Boolean(
    getSetting("allows_waiting_list_for_subscriptions", true),
  );
  const onboardingMode = getSetting("onboarding_mode", false) === true;
  const uploadAllowed =
    getSetting("allow_upload_for_data_lists", false) === true;
  const permissions = useMemo(
    () => ({
      ...gatedByPermission(isOffice),
      // Per-row: admin-confirmed subscriptions are immutable from this
      // page. The only legitimate way to end one is the per-row Cancel
      // button (which routes through ``commissioningAbosCancelCreate``
      // → ``SubscriptionService.cancel_subscription``). Hiding the
      // edit + delete buttons keeps the UI honest about what's
      // possible; the backend mirrors this in
      // ``SubscriptionViewSet.destroy`` (409) +
      // ``SubscriptionSerializer.validate`` (LockedAfterAdminConfirmation).
      canEditRecord: (record: TableRecord) =>
        isNewRow(record) ||
        // A REJECTED subscription's row is kept for statistics — not editable.
        (!(record as SubscriptionRecord).admin_confirmed &&
          !(record as SubscriptionRecord).admin_rejected_at),
      canDeleteRecord: (record: TableRecord) =>
        isNewRow(record) ||
        (!(record as SubscriptionRecord).admin_confirmed &&
          // A REJECTED subscription's row is kept for statistics — not deletable.
          !(record as SubscriptionRecord).admin_rejected_at &&
          (!record.id || record.can_be_deleted !== false)),
    }),
    [isOffice],
  );

  // row selection state and handler:
  const {
    selectedRowKeys,
    onSelectedRowsChange: handleRowSelectionChange,
    rowSelection: rowSelectionConfig,
    clearSelection,
  } = useTableRowSelection((record: TableRecord) => isNewRow(record));
  const [importModalOpen, setImportModalOpen] = useState(false);
  const [loggingModalOpen, setLoggingModalOpen] = useState(false);
  const [loggingRecord, setLoggingRecord] = useState<SubscriptionRecord | null>(null);
  const [cancelModalOpen, setCancelModalOpen] = useState(false);
  const [cancelRecord, setCancelRecord] = useState<SubscriptionRecord | null>(null);

  // SEPA mandate overview: one office-only fetch mapped by member. The status
  // square routes by state — a GREEN (active) mandate opens the read-only
  // details modal (with an Edit action); a RED (no/inactive) mandate opens the
  // editable office setup modal so the office can record it directly.
  const queryClient = useQueryClient();
  const { getMandateForMember } = useSepaMandateStatus();
  const [sepaModalOpen, setSepaModalOpen] = useState(false);
  const [sepaModalState, setSepaModalState] = useState<{
    status: SepaMandateStatus | undefined;
    memberName: string;
    validUntil: string | null;
    memberId: string | null;
  }>({ status: undefined, memberName: "", validUntil: null, memberId: null });
  // Member whose mandate the office is creating/editing (null = setup closed).
  const [sepaSetupMemberId, setSepaSetupMemberId] = useState<string | null>(
    null,
  );
  // The square reads the ``mandate_status`` query (not the billing-profiles
  // list the setup modal invalidates), so refresh it explicitly after a save.
  const refreshMandateStatus = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getPaymentsBillingProfilesMandateStatusListQueryKey(),
    });
  }, [queryClient]);
  const handleShowSepaDetails = useCallback(
    (status: SepaMandateStatus | undefined, record: SubscriptionRecord) => {
      const memberId = (record.member as string | undefined) ?? null;
      const active = isSepaMandateActiveForTerm(
        status,
        record.valid_until ?? null,
      );
      if (active) {
        setSepaModalState({
          status,
          memberName:
            record.member_string ??
            `${record.member_first_name ?? ""} ${record.member_last_name ?? ""}`.trim(),
          validUntil: record.valid_until ?? null,
          memberId,
        });
        setSepaModalOpen(true);
      } else {
        // Red square → create/record the mandate directly.
        setSepaSetupMemberId(memberId);
      }
    },
    [],
  );

  const {
    data,
    isFetching,
    isError,
    invalidateData,
    onSaveSuccess,
    onDeleteSuccess,
    recentlyAddedIds,
    members,
    paymentCycles,
    allShareTypeVariations,
    variationDeliveryCycleById,
    getDeliveryStationDaysForRow,
    getShareTypeVariationsForRow,
  } = useSubscriptionListData();

  // Thin i18n wrapper over the pure validation in ``./validation.ts``.
  const validateCancelledDateWithMessage = useCallback(
    (record: SubscriptionRecord) => {
      const result = validateCancelledDate(record, dateFormat);
      if (result.isValid) return { isValid: true };
      const message =
        result.messageKey ===
        "validation.cancelled_date_must_be_between_valid_dates"
          ? t(result.messageKey, {
              validFrom: result.validFrom,
              validUntil: result.validUntil,
            })
          : t(result.messageKey ?? "validation.date_validation_error");
      return { isValid: false, message };
    },
    [dateFormat, t],
  );

  const customEdit = useCallback(
    (
      record: TableRecord,
      form: { setFieldsValue: (values: Record<string, unknown>) => void },
    ) => {
      // If it's a new row (key === -1), set default values
      if (isNewRow(record)) {
        const defaultValues: Record<string, unknown> = {
          is_trial: false,
          quantity: 1,
        };

        // Default the payment cycle: when only one cycle is allowed there's
        // nothing to choose, so pre-fill it; otherwise fall back to MONTHLY
        // when that cycle exists. The FK select is bound to the display field
        // (``payment_cycle_name``) and matches options by their value (the
        // cycle id), so both keys carry the cycle's id — the same shape a
        // manual pick would produce.
        const defaultCycle =
          paymentCycles.length === 1
            ? paymentCycles[0]
            : paymentCycles.find(
                (cycle) => cycle.choice === PaymentCycleEnum.MONTHLY,
              );
        if (defaultCycle) {
          defaultValues.payment_cycle = defaultCycle.value;
          defaultValues.payment_cycle_name = defaultCycle.value;
        }

        // Set the form values with defaults
        form.setFieldsValue(defaultValues);

        // Return the record with defaults applied
        return { ...record, ...defaultValues };
      }

      // For existing rows, return as-is
      return record;
    },
    [paymentCycles],
  );

  const customSave = useCallback(
    (transformedData: Record<string, unknown>) => {
      const validation = validateCancelledDateWithMessage(transformedData as SubscriptionRecord);
      if (!validation.isValid) {
        // Show error message
        notify.validationError(
          validation.message ?? t("common.validation_error"),
        );

        // Throw error to prevent save
        throw new Error(validation.message ?? t("common.validation_error"));
      }

      return {
        ...transformedData,
        is_trial: (transformedData as SubscriptionRecord).is_trial ?? false,
      };
    },
    [validateCancelledDateWithMessage, t],
  );

  // Deleting a renewal also keeps the nightly renewal from creating it again.
  const deleteConfirmMessage = useCallback(
    (record: TableRecord) =>
      (record as SubscriptionRecord).previous_subscription
        ? t("abos.renewal_delete_confirm")
        : undefined,
    [t],
  );

  const {
    isAdminConfirmationModalOpen,
    selectedSubscriptionForConfirmation,
    loading: adminModalLoading,
    handleOpenAdminConfirmationModal,
    handleCloseAdminConfirmationModal,
    handleConfirmSubscription,
    getAdminStatus,
    getAdminStatusSorter,
  } = useAdminConfirmationModalSubscriptions();

  // The admin-status column is sortable on click only (the table doesn't
  // auto-sort — see useSubscriptionListColumns — so new rows pin to the top in natural
  // order). When the office DOES sort by it, wrap the base sorter so
  // freshly-added ids (tracked by ``useInvalidateAfterTableMutation``) stay
  // pinned at the top regardless of sort direction — same shape as the
  // ``key === -1`` placeholder pin already inside ``getAdminStatusSorter``.
  const getAdminStatusSorterPinned = useCallback(
    (a: TableRecord, b: TableRecord, sortOrder?: "ascend" | "descend") => {
      const aPinned = a.id != null && recentlyAddedIds.has(String(a.id));
      const bPinned = b.id != null && recentlyAddedIds.has(String(b.id));
      if (aPinned && !bPinned) return sortOrder === "descend" ? 1 : -1;
      if (!aPinned && bPinned) return sortOrder === "descend" ? -1 : 1;
      return getAdminStatusSorter(a, b, sortOrder);
    },
    [recentlyAddedIds, getAdminStatusSorter],
  );

  const {
    isRejectModalOpen,
    selectedSubscriptionForRejection,
    loading: rejectModalLoading,
    reason: rejectionReason,
    setReason: setRejectionReason,
    handleOpenRejectModal,
    handleCloseRejectModal,
    rejectSubscription,
  } = useRejectSubscriptionModal();

  const handleCancelRow = useCallback((record: SubscriptionRecord) => {
    setCancelRecord(record);
    setCancelModalOpen(true);
  }, []);

  const handleShowLog = useCallback((record: SubscriptionRecord) => {
    setLoggingRecord(record);
    setLoggingModalOpen(true);
  }, []);

  const renewalOverlaps = useMemo(() => findRenewalOverlaps(data), [data]);
  const { columns } = useSubscriptionListColumns({
    subscriptions: data,
    renewalOverlaps,
    members,
    paymentCycles,
    allShareTypeVariations,
    variationDeliveryCycleById,
    getDeliveryStationDaysForRow,
    getShareTypeVariationsForRow,
    getAdminStatus,
    onOpenAdminConfirmation: handleOpenAdminConfirmationModal,
    adminStatusSorter: getAdminStatusSorterPinned,
    recentlyAddedIds,
    onCancel: handleCancelRow,
    onShowLog: handleShowLog,
    getMandateForMember,
    onShowSepaDetails: handleShowSepaDetails,
  });

  // This page owns the data (``initialData``), so the api functions carry no
  // ``list``. Search filters client-side; mutations refresh through the
  // ``onSaveSuccess``/``onDeleteSuccess`` invalidation. An over-capacity save
  // is retried as a waiting-list entry unless the waiting list is off or the
  // tenant is in onboarding mode.
  const apiFunctions = useSubscriptionListApiFunctions({
    invalidateData,
    allowsWaitingList,
    onboardingMode,
  });

  // "Needs attention" quick filter toggled by the page badge below: the
  // subscriptions still awaiting admin confirmation (unconfirmed, not rejected,
  // not cancelled). Filters the loaded rows client-side.
  const [attentionActive, setAttentionActive] = useState(false);
  const pendingConfirmationCount = useMemo(
    () =>
      data.filter(
        (row) =>
          !(row as SubscriptionRecord).admin_confirmed &&
          !(row as SubscriptionRecord).admin_rejected_at &&
          !(row as SubscriptionRecord).cancelled_at,
      ).length,
    [data],
  );
  const attentionFilteredRows = useMemo(() => {
    if (!attentionActive) return data;
    return data.filter(
      (row) =>
        !(row as SubscriptionRecord).admin_confirmed &&
        !(row as SubscriptionRecord).admin_rejected_at &&
        !(row as SubscriptionRecord).cancelled_at,
    );
  }, [data, attentionActive]);

  return (
    <div>
      <PageHeader title={t("abos.abos")} />

      <OnboardingModeBanner />

      <SubscriptionStatsCards />

      {pendingConfirmationCount > 0 && (
        <Badge count={pendingConfirmationCount} size="small">
          <Button
            size="small"
            type={attentionActive ? "primary" : "default"}
            onClick={() => setAttentionActive((prev) => !prev)}
          >
            {t("abos.attention_chip")}
          </Button>
        </Badge>
      )}
      <div className="bulk-actions-header">
        <strong>{t("commissioning.for_selected")}</strong>
      </div>
      {isOffice && (
        <SubscriptionsBulkActions
          selectedRowKeys={selectedRowKeys}
          onClearSelection={clearSelection}
          onInvalidate={invalidateData}
        />
      )}

      <EditableTable
        columns={columns}
        apiFunctions={apiFunctions}
        focusIndex="member_string"
        initialData={attentionFilteredRows}
        loading={isFetching}
        loadError={isError}
        onRetry={invalidateData}
        onSaveSuccess={onSaveSuccess}
        onDeleteSuccess={onDeleteSuccess}
        savedRowLeavesList={isOnWaitingList}
        deleteConfirmMessage={deleteConfirmMessage}
        customSave={customSave}
        customEdit={customEdit}
        permissions={permissions}
        pagination={true}
        showSearchBar={true}
        rowSelection={rowSelectionConfig}
        onSelectedRowsChange={handleRowSelectionChange}
        selectedRowKeys={selectedRowKeys}
        rowClassName={(record) =>
          (record as SubscriptionRecord).member_cancelled_at ? "abo-row--cancelled" : ""
        }
      />
      <DateRangeStatusLegend />

      <ExplainerText>
        {t("explainers.abos")}
      </ExplainerText>

      <AdminConfirmationModalSubscriptions
        open={isAdminConfirmationModalOpen}
        onClose={handleCloseAdminConfirmationModal}
        subscription={selectedSubscriptionForConfirmation}
        overlapping={renewalOverlaps.get(
          String(selectedSubscriptionForConfirmation?.id),
        )}
        onConfirm={() => handleConfirmSubscription(invalidateData)}
        onReject={() => {
          const target = selectedSubscriptionForConfirmation;
          handleCloseAdminConfirmationModal();
          if (target) {
            handleOpenRejectModal(target);
          }
        }}
        loading={adminModalLoading}
      />

      <RejectSubscriptionModal
        open={isRejectModalOpen}
        onClose={handleCloseRejectModal}
        subscription={selectedSubscriptionForRejection}
        reason={rejectionReason}
        onReasonChange={setRejectionReason}
        loading={rejectModalLoading}
        onReject={async () => {
          await rejectSubscription();
          invalidateData();
        }}
      />

      <LoggingModal
        open={loggingModalOpen}
        onClose={() => {
          setLoggingModalOpen(false);
          setLoggingRecord(null);
        }}
        record={loggingRecord}
        title={`${t("logging.title")} - ${loggingRecord?.member_first_name || ""} ${loggingRecord?.member_last_name || ""}`}
      />

      <CancelSubscriptionModal
        open={cancelModalOpen}
        onClose={() => {
          setCancelModalOpen(false);
          setCancelRecord(null);
        }}
        subscription={cancelRecord}
        renewal={findRenewal(data, cancelRecord)}
        onCancelled={invalidateData}
      />

      <SepaMandateDetailsModal
        open={sepaModalOpen}
        onClose={() => setSepaModalOpen(false)}
        status={sepaModalState.status}
        memberName={sepaModalState.memberName}
        validUntil={sepaModalState.validUntil}
        onEdit={
          sepaModalState.memberId
            ? () => {
                const memberId = sepaModalState.memberId;
                setSepaModalOpen(false);
                setSepaSetupMemberId(memberId);
              }
            : undefined
        }
      />

      <SepaSetupModal
        open={!!sepaSetupMemberId}
        memberId={sepaSetupMemberId ?? ""}
        officeMode
        onClose={() => setSepaSetupMemberId(null)}
        onSaved={refreshMandateStatus}
      />

      {isOffice && (
        <div className="onboarding-block">
          <Button size="small" onClick={() => setImportModalOpen(true)}>
            {t("onboarding.abos_link")}
          </Button>
          <OnboardingModeSwitch />
        </div>
      )}

      <ExistingSubscriptionImportModal
        open={importModalOpen}
        onClose={() => setImportModalOpen(false)}
        uploadAllowed={uploadAllowed}
        onUploadSuccess={invalidateData}
      />
    </div>
  );
}
