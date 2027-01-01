import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Modal } from "antd";
import { TransferIcon } from "@shared/icons";
import ModalCloseFooter from "@shared/modals/ModalCloseFooter";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningCoopSharesCreate,
  commissioningCoopSharesDestroy,
  commissioningCoopSharesPartialUpdate,
  getCommissioningCoopSharesListQueryKey,
  getCommissioningMemberDashboardStatisticsRetrieveQueryKey,
  getCommissioningMembersListQueryKey,
  useCommissioningCoopSharesConfirmCreate,
  useCommissioningCoopSharesList,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  AdminConfirmationRequest,
  CommissioningCoopSharesListParams,
  CoopShare,
  CoopShareTransfer,
} from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import {
  adminConfirmationColumn,
  EditableTable,
  gatedByPermission,
  wrapApiFunctions,
} from "@shared/tables";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { useTransferUndoColumn } from "@features/members/hooks/columns/useTransferUndoColumn";
import AdminConfirmationModalCoopShares from "./AdminConfirmationModalCoopShares";
import CoopShareTransferModal from "./CoopShareTransferModal";
import {
  useCurrency,
  useDateFormat,
  useInvalidateAfterTableMutation,
  useNoteColumn,
  useNumberFormat,
  useTenant,
} from "@hooks/index";
import {
  ExplainerText,
  LoadFailedAlert,
  LoadingState,
  ToolTipIcon,
} from "@shared/ui";

/**
 * A coop-share row as it flows through this modal's EditableTable: the full
 * generated ``CoopShare`` read shape (every field optional — the placeholder
 * ``key === -1`` add-row starts empty) plus the table-only ``key``.
 * ``admin_confirmed_by_name`` is narrowed from the generated ``string | null``
 * so rows stay assignable to the shared admin-confirmation modal record,
 * which declares it as optional ``string`` and only reads it truthily.
 */
type CoopShareRecord = TableRecord &
  Partial<CoopShare> & {
    admin_confirmed_by_name?: string;
  };

interface CoopSharesModalProps {
  open: boolean;
  onClose: () => void;
  memberId: string | null;
  memberName?: string;
  isTrial?: boolean;
  adminConfirmed?: boolean;
  /** The member's GenG exit date (``cancelled_effective_at``) when cancelled.
   *  Non-null ⇒ the member has left: no new shares may be subscribed and the
   *  min/max range banner is replaced with the exit-date notice. */
  memberCancelledEffectiveAt?: string | null;
  /** The member's entry date — the default confirmation date of a share
   *  confirmed in onboarding mode. */
  memberEntryDate?: string | null;
}

/**
 * Mirrors ``CoopShareService._bounds_apply_to``: the [min, max] window only
 * constrains admitted, non-trial members who haven't left. Trial and pending
 * members are exempt so the office can build up their position bit by bit,
 * and a departed member so the payback on their cancelled shares can still be
 * recorded.
 */
const boundsApplyTo = (member: {
  adminConfirmed: boolean;
  isTrial: boolean;
  departed: boolean;
}): boolean => member.adminConfirmed && !member.isTrial && !member.departed;

const sumOfShares = (rows: CoopShareRecord[]): number =>
  rows.reduce((sum, row) => sum + (Number(row.amount_of_coop_shares) || 0), 0);

/**
 * The member's live total once ``amount`` is saved on ``row``. Cancelled
 * shares count 0 — this row too — as in the backend's check.
 */
function liveTotalAfterSave(
  rows: CoopShareRecord[],
  row: CoopShareRecord,
  amount: unknown,
): number {
  const others = sumOfShares(
    rows.filter((other) => other.id !== row.id && !other.cancelled_at),
  );
  return others + (row.cancelled_at ? 0 : Number(amount) || 0);
}

function rangeAlertType(
  total: number,
  minShares: number | null,
  maxShares: number | null,
): "success" | "warning" | "error" {
  if (minShares != null && total < minShares) return "warning";
  return maxShares != null && total > maxShares ? "error" : "success";
}

/** The transfer button stays visible; when it can't be used, a short text
 *  beside it says why. */
function TransferAction({
  disabledReason,
  onOpen,
}: {
  disabledReason: string | null;
  onOpen: () => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="coop-shares-modal-actions">
      {disabledReason && (
        <span
          id="coop-share-transfer-disabled-reason"
          className="coop-shares-modal-actions-reason"
        >
          {disabledReason}
        </span>
      )}
      <span>
        <Button
          icon={<TransferIcon />}
          onClick={onOpen}
          disabled={disabledReason != null}
          aria-describedby={
            disabledReason ? "coop-share-transfer-disabled-reason" : undefined
          }
        >
          {t("members.transfer_coop_shares")}
        </Button>
        <ToolTipIcon title={t("members.transfer_button_help")} />
      </span>
    </div>
  );
}

export default function CoopSharesModal({
  open,
  onClose,
  memberId,
  memberName,
  isTrial = false,
  adminConfirmed = false,
  memberCancelledEffectiveAt = null,
  memberEntryDate = null,
}: CoopSharesModalProps) {
  const queryClient = useQueryClient();

  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const memberCancelled = !!memberCancelledEffectiveAt;
  const { getSetting } = useTenant();

  // Whole-unit tenant setting (number on the wire). Coerce defensively for
  // the arithmetic below and the numeric create payload. ``undefined`` = the
  // tenant hasn't configured a share value yet.
  const value_one_coop_share_raw = getSetting("value_one_coop_share");
  const value_one_coop_share =
    value_one_coop_share_raw == null
      ? undefined
      : Number(value_one_coop_share_raw);

  // Permissions:
  //  * No ADDING once the member is cancelled — they've left the co-op, so no
  //    new Geschäftsanteile (existing rows stay editable so the office can
  //    still stamp payback / paid-back over the wind-down).
  //  * No ADDING until the tenant has configured ``value_one_coop_share`` — a
  //    create without it hits the NOT NULL column with an opaque 400 (the
  //    self-service path raises CoopShareValueNotConfigured; mirror it here).
  //  * An admin-confirmed coop share is committed equity — it must be cancelled,
  //    not deleted, so hide the per-row delete on confirmed rows (pending /
  //    self-subscribed rows stay deletable).
  const permissions = useMemo(
    () => ({
      ...gatedByPermission(isOffice),
      canAdd:
        isOffice && !memberCancelled && value_one_coop_share !== undefined,
      canDeleteRecord: (record: CoopShareRecord) => !record.admin_confirmed,
    }),
    [isOffice, memberCancelled, value_one_coop_share],
  );
  const { currencySymbol } = useCurrency();
  const { format } = useNumberFormat();
  const { formatDate, formatDateWithColor } = useDateFormat();
  const { noteColumn } = useNoteColumn();
  // Undoing a transfer that reopened this member's exit leaves the exit props
  // of this modal stale, so it closes.
  const transferUndoColumn = useTransferUndoColumn({
    enabled: isOffice,
    onMemberReinstated: onClose,
  });

  const boundsApply = boundsApplyTo({
    adminConfirmed,
    isTrial,
    departed: memberCancelled,
  });
  const minShares = boundsApply
    ? (getSetting("min_number_coop_shares") ?? null)
    : null;
  const maxShares = boundsApply
    ? (getSetting("max_number_coop_shares") ?? null)
    : null;

  const listParams = useMemo<CommissioningCoopSharesListParams>(
    () => ({ member: memberId! }),
    [memberId],
  );

  const {
    data: rawData,
    isFetching,
    isLoading,
    isError,
    isLoadingError,
    refetch,
  } = useCommissioningCoopSharesList(listParams, {
    query: { enabled: open && memberId != null },
  });
  const retryLoad = () => void refetch();
  // ONE directional boundary cast: the generated ``CoopShare`` rows lack the
  // table-only ``key`` / index-signature surface EditableTable requires.
  const data = useMemo<CoopShareRecord[]>(
    () => (rawData ?? []) as unknown as CoopShareRecord[],
    [rawData],
  );

  // How many of this member's coop shares still await office confirmation —
  // surfaced as a banner so the member list's pending count is obviously
  // anchored here (the same rule as its `coop_shares_pending_count`:
  // unconfirmed, not rejected, not cancelled).
  const pendingConfirmationCount = useMemo(
    () =>
      data.filter(
        (share) =>
          !share.admin_confirmed &&
          !share.admin_rejected_at &&
          !share.cancelled_at,
      ).length,
    [data],
  );

  const invalidateData = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getCommissioningCoopSharesListQueryKey(listParams),
    });
    // Also refresh the parent Members list: it renders a server-computed
    // ``coop_shares_total`` per row, drives the ``total === 0`` min-equity
    // warning, and feeds the page total stat — none of which are keyed on the
    // coop-shares query, so they'd stay stale after an add / edit / delete here.
    void queryClient.invalidateQueries({
      queryKey: getCommissioningMembersListQueryKey(),
    });
    // The tiles above the members list count the cooperative shares.
    void queryClient.invalidateQueries({
      queryKey: getCommissioningMemberDashboardStatisticsRetrieveQueryKey(),
    });
  }, [queryClient, listParams]);
  const { onDeleteSuccess } = useInvalidateAfterTableMutation(invalidateData);

  // Adding / editing a coop-share row changes aggregates that live OUTSIDE the
  // table's local state: the header total banner + min/max range alert (both
  // computed from the list query ``data``, not the inserted row) and the
  // parent Members list's server-computed ``coop_shares_total``. The shared
  // hook only invalidates on delete, so saves refetch too.
  const onSaveSuccess = invalidateData;

  // Office admin-confirmation of a coop share goes through the same status
  // column + confirmation modal as members/abos. Confirming flips
  // admin_confirmed server-side (and admits the member if they weren't yet);
  // the body carries the confirmation date only in onboarding mode.
  const [confirmRecord, setConfirmRecord] = useState<CoopShareRecord | null>(
    null,
  );
  const { mutate: confirmShare, isPending: confirming } =
    useCommissioningCoopSharesConfirmCreate({
      mutation: {
        onSuccess: () => {
          invalidateData();
          setConfirmRecord(null);
        },
      },
    });
  const handleConfirm = useCallback(
    (body: AdminConfirmationRequest) => {
      if (!confirmRecord) return;
      confirmShare({ id: String(confirmRecord.id), data: body });
    },
    [confirmShare, confirmRecord],
  );

  const columns: EditableColumnConfig<CoopShareRecord>[] = useMemo(
    () => [
      adminConfirmationColumn<CoopShareRecord>({
        t,
        getAdminStatus: (record) =>
          record.admin_confirmed
            ? { variant: "adminConfirmed", key: "admin_confirmed" }
            : { variant: "adminPending", key: "admin_pending" },
        onOpen: setConfirmRecord,
      }),
      {
        title: t("members.amount"),
        dataIndex: "amount_of_coop_shares",
        key: "amount_of_coop_shares",
        inputType: "positive_integer",
        align: "center",
        width: "6em",
        required: true,
        sortable: true,
        // Once confirmed, the committed Geschäftsanteil size is immutable
        // (GenG — you cancel a share, you don't resize it). Lock it; only the
        // cancellation/payback lifecycle fields stay editable on confirmed rows.
        disabled: (record: CoopShareRecord) => !!record.admin_confirmed,
        render: (value: unknown) => (value ? format(Number(value), 0) : ""),
      },
      {
        title: t("members.value"),
        dataIndex: "value",
        key: "value",
        inputType: "date",
        align: "center",
        required: false,
        disabled: true,
        readOnly: true,
        width: "6em",
        render: (_value: unknown, record: CoopShareRecord) => {
          // A share is worth what one share was worth when it was subscribed;
          // only the new row being added takes the tenant's current value.
          const valueOne = record.value_one_coop_share ?? value_one_coop_share;
          if (!record.amount_of_coop_shares || !valueOne) return "";
          return (
            <div className="text-secondary text-center">
              {format(Number(record.amount_of_coop_shares) * valueOne, 0)}{" "}
              {currencySymbol}
            </div>
          );
        },
      },
      {
        title: t("members.due_date"),
        dataIndex: "due_date",
        key: "due_date",
        inputType: "date",
        align: "center",
        required: false,
        width: "8em",
        sortable: true,
        disabled: (record: CoopShareRecord) => !!record.admin_confirmed,
        render: (value: unknown, record: CoopShareRecord) =>
          record.paid_at
            ? formatDate(value as string | null)
            : formatDateWithColor(value as string | null),
      },
      {
        title: t("members.paid_at"),
        dataIndex: "paid_at",
        key: "paid_at",
        inputType: "date",
        align: "center",
        required: false,
        disabled: (record: CoopShareRecord) => !!record.transfer,
        sortable: true,
        render: (value: unknown) => formatDate(value as string | null),
      },
      {
        title: t("members.is_increase"),
        dataIndex: "is_increase",
        key: "is_increase",
        inputType: "checkbox",
        align: "center",
        required: false,
        sortable: true,
        disabled: (record: CoopShareRecord) => !!record.admin_confirmed,
      },
      {
        // Read-only — snapshotted server-side at member cancellation
        // (= exit date + retention months). Only on cancelled shares that were
        // paid.
        title: t("members.payback_due_date"),
        dataIndex: "payback_due_date",
        key: "payback_due_date",
        inputType: "date",
        align: "center",
        required: false,
        disabled: true,
        readOnly: true,
        sortable: true,
        render: (value: unknown) => formatDate(value as string | null),
      },
      {
        // Office stamps this when the cooperative equity is actually returned.
        title: t("members.paid_back_date"),
        dataIndex: "paid_back_date",
        key: "paid_back_date",
        inputType: "date",
        align: "center",
        required: false,
        sortable: true,
        render: (value: unknown) => formatDate(value as string | null),
      },

      noteColumn,
      transferUndoColumn,
    ],
    [
      t,
      format,
      formatDate,
      formatDateWithColor,
      currencySymbol,
      value_one_coop_share,
      noteColumn,
      transferUndoColumn,
    ],
  );

  // ``paid_at`` is a datetime on the wire, but its cell edits a calendar day:
  // seed it in the display format, which the save converts back to
  // ``YYYY-MM-DD``.
  const customEdit = useCallback(
    (record: CoopShareRecord): CoopShareRecord =>
      record.paid_at
        ? { ...record, paid_at: formatDate(record.paid_at) }
        : record,
    [formatDate],
  );

  // ``customSave`` runs once per save. We use it both for the payload shape
  // (the member id, and on a new row the tenant's current share value — a
  // saved row keeps the value it was subscribed at) AND as a client-side gate
  // against out-of-range totals: throwing surfaces the message in the table's
  // save-error banner BEFORE the round-trip, so the office gets immediate
  // feedback. Backend still re-validates — see
  // ``CoopShareService.assert_within_min_max``.
  const customSave = useCallback(
    (
      transformedData: Record<string, unknown>,
      currentRecord: CoopShareRecord,
    ) => {
      if (boundsApply && (minShares != null || maxShares != null)) {
        const newTotal = liveTotalAfterSave(
          data,
          currentRecord,
          transformedData.amount_of_coop_shares,
        );

        if (minShares != null && newTotal < minShares) {
          throw new Error(
            t("members.below_min_shares", { total: newTotal, min: minShares }),
          );
        }
        if (maxShares != null && newTotal > maxShares) {
          throw new Error(
            t("members.above_max_shares", { total: newTotal, max: maxShares }),
          );
        }
      }

      return {
        ...transformedData,
        member: memberId,
        ...(currentRecord.id == null ? { value_one_coop_share } : {}),
      };
    },
    [
      data,
      memberId,
      value_one_coop_share,
      boundsApply,
      minShares,
      maxShares,
      t,
    ],
  );

  // Per-member current sum (across all rows, paid + unpaid). Drives
  // both the header banner and the "remaining headroom" hint.
  const currentTotal = useMemo(
    () =>
      // Exclude cancelled (divested) shares so the banner total + range alert
      // match live equity (the enforced backend invariant).
      sumOfShares(data.filter((row) => !row.cancelled_at)),
    [data],
  );

  // Confirmed, paid, uncancelled shares (negative transfer rows included): the
  // most a transfer can give away. The backend also requires payment by the
  // transfer date.
  const transferableTotal = useMemo(
    () =>
      sumOfShares(
        data.filter(
          (row) => row.admin_confirmed && row.paid_at && !row.cancelled_at,
        ),
      ),
    [data],
  );
  // What the member keeps after a transfer is counted from confirmed rows only,
  // paid or not, as the backend does.
  const confirmedTotal = useMemo(
    () =>
      sumOfShares(
        data.filter((row) => row.admin_confirmed && !row.cancelled_at),
      ),
    [data],
  );
  const transferDisabledReason = !isOffice
    ? t("members.transfer_disabled_office_only")
    : memberCancelled
      ? t("members.transfer_disabled_cancelled")
      : !adminConfirmed || isTrial
        ? t("members.transfer_disabled_not_admitted")
        : transferableTotal === 0
          ? t("members.transfer_disabled_no_paid_shares")
          : null;
  const [transferOpen, setTransferOpen] = useState(false);
  // The lists refresh inside the transfer modal. A transfer that cancelled this
  // member makes the props of this modal (exit date, bounds) stale, so close it.
  const handleTransferred = useCallback(
    (transfer: CoopShareTransfer) => {
      if (transfer.from_member_cancelled) onClose();
    },
    [onClose],
  );

  return (
    <Modal
      title={
        memberName
          ? `${t("members.coop_shares")} — ${memberName}`
          : t("members.coop_shares")
      }
      open={open}
      onCancel={onClose}
      footer={[
        <ModalCloseFooter key="close" onClose={onClose} />,
      ]}
      width={1100}
      destroyOnHidden
    >
      {memberCancelled ? (
        // The member has left — the min/max equity window no longer applies;
        // show the exit date instead (their shares are winding down).
        <Alert
          className="mb-12"
          type="warning"
          showIcon
          title={t("members.member_cancelled_title", {
            date: formatDate(memberCancelledEffectiveAt),
          })}
        />
      ) : (
        // Without the rows the total would read 0.
        !isLoading &&
        !isLoadingError &&
        boundsApply &&
        (minShares != null || maxShares != null) && (
          <Alert
            className="mb-12"
            type={rangeAlertType(currentTotal, minShares, maxShares)}
            showIcon
            title={
              <span>
                {t("members.shares_range_label")}:{" "}
                <strong>
                  {minShares ?? "—"} – {maxShares ?? "∞"}
                </strong>{" "}
                · {t("members.shares_current_total")}:{" "}
                <strong>{format(currentTotal, 0)}</strong>
              </span>
            }
          />
        )
      )}

      {isLoading ? (
        <LoadingState />
      ) : isLoadingError ? (
        <LoadFailedAlert onRetry={retryLoad} />
      ) : (
        <>
          {pendingConfirmationCount > 0 && (
            <Alert
              className="mb-12"
              type="warning"
              showIcon
              title={t("members.coop_shares_awaiting_confirmation", {
                count: pendingConfirmationCount,
              })}
            />
          )}

          <TransferAction
            disabledReason={transferDisabledReason}
            onOpen={() => setTransferOpen(true)}
          />

          <EditableTable
            columns={columns}
            // Mutations refresh via the ``onSaveSuccess``/``onDeleteSuccess``
            // invalidation.
            apiFunctions={wrapApiFunctions<CoopShare & TableRecord>({
              create: (payload) => commissioningCoopSharesCreate(payload),
              update: (id, payload) =>
                commissioningCoopSharesPartialUpdate(id, payload),
              delete: (id) => commissioningCoopSharesDestroy(id),
            })}
            focusIndex="amount_of_coop_shares"
            initialData={data}
            onSaveSuccess={onSaveSuccess}
            onDeleteSuccess={onDeleteSuccess}
            loading={isFetching}
            loadError={isError}
            onRetry={retryLoad}
            customEdit={customEdit}
            customSave={customSave}
            permissions={permissions}
          />

          <ExplainerText>
            {t("explainers.coop_shares")}
          </ExplainerText>
        </>
      )}

      <AdminConfirmationModalCoopShares
        open={confirmRecord != null}
        coopShare={confirmRecord}
        onClose={() => setConfirmRecord(null)}
        onConfirm={handleConfirm}
        loading={confirming}
        memberEntryDate={memberEntryDate}
        memberExitDate={memberCancelledEffectiveAt}
      />

      {memberId != null && (
        <CoopShareTransferModal
          open={transferOpen}
          onClose={() => setTransferOpen(false)}
          memberId={memberId}
          memberName={memberName}
          availableShares={transferableTotal}
          confirmedTotal={confirmedTotal}
          minShares={minShares != null ? Number(minShares) : null}
          onTransferred={handleTransferred}
        />
      )}
    </Modal>
  );
}
