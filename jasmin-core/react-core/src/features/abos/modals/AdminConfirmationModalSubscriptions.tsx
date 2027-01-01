import { useMemo } from "react";
import type { FC } from "react";
import { Alert, Checkbox, Descriptions, Modal, Tag } from "antd";
import { usePaperReceivedToggle } from "@hooks/usePaperReceivedToggle";
import { StatusTag } from "@shared/ui";
import { useTranslation } from "react-i18next";
import { useQueryClient } from "@tanstack/react-query";
import { useDateFormat } from "@hooks/configuration/useDateFormat";
import { useTimeFormat } from "@hooks/configuration/useTimeFormat";
import { useCurrency } from "@hooks/configuration/useCurrency";
import { useTenant, useVariationLabel } from "@hooks/index";
import {
  getPaymentsBillingProfilesListQueryKey,
  usePaymentsBillingProfilesList,
  usePaymentsBillingProfilesPartialUpdate,
} from "@shared/api/generated/payments-—-billing-profiles/payments-—-billing-profiles";
import type { BillingProfile } from "@shared/api/generated/models";
import {
  adminConfirmationAuditItems,
  getAdminConfirmationStatus,
  ModalStatusBanner,
  adminConfirmationFooter,
} from "@shared/modals/shared";
import InactiveStationNotice from "@features/abos/components/InactiveStationNotice";
import type { SubscriptionRecord } from "@features/abos/pages/types";
import { renewalOverlapText } from "@features/abos/utils/renewalOverlap";
import { loadStateOf, type LoadState } from "@features/members/utils/loadState";

interface AdminConfirmationModalSubscriptionsProps {
  open: boolean;
  onClose: () => void;
  subscription: SubscriptionRecord | null;
  /** The subscription a renewal draft would run beside. */
  overlapping?: SubscriptionRecord;
  onConfirm?: () => void;
  /**
   * Optional handler that closes this modal and opens the
   * RejectSubscriptionModal for the same subscription. When provided, a
   * destructive "Reject" button appears between Cancel and Confirm
   * for pending rows.
   */
  onReject?: () => void;
  loading?: boolean;
}

/** A draft has no deliveries yet, so it shows the ones its term would bring. */
const deliveriesText = (subscription: SubscriptionRecord) => {
  const deliveries = subscription.admin_confirmed
    ? subscription.deliveries_count
    : subscription.expected_deliveries_count;
  return `${deliveries ?? "-"}x`;
};

/** Which email the confirm sends about the subscription. Onboarding mode holds
 * back every email to members. */
const emailNoteKey = (subscription: SubscriptionRecord, onboardingMode: boolean) =>
  subscription.is_trial && subscription.email && !onboardingMode
    ? "members.confirm_abo_trial_email"
    : "members.confirm_abo_no_email";

/** The state of the member's SEPA mandate, once their billing profile is known. */
function MandateStatus({
  loadState,
  hasActiveMandate,
  paperPending,
}: {
  loadState: LoadState;
  hasActiveMandate: boolean;
  paperPending: boolean;
}) {
  const { t } = useTranslation();
  if (loadState === "loading") return t("common.loading");
  if (loadState === "failed") return t("table.load_failed_title");
  if (!hasActiveMandate) {
    return <StatusTag state="failed">{t("sepa.mandate_missing")}</StatusTag>;
  }
  // Digitally ready, but the tenant requires the signed paper and it hasn't
  // been recorded yet — pending, not a contradictory success.
  if (paperPending) {
    return (
      <StatusTag state="pending">{t("sepa.mandate_paper_pending")}</StatusTag>
    );
  }
  return <StatusTag state="success">{t("sepa.mandate_active")}</StatusTag>;
}

/** What the office should know before it confirms; neither keeps it from it. */
function ConfirmWarnings({
  subscription,
  overlapping,
}: {
  subscription: SubscriptionRecord;
  overlapping: SubscriptionRecord | undefined;
}) {
  const { t } = useTranslation();
  const { formatDate } = useDateFormat();
  return (
    <>
      <InactiveStationNotice
        inactive={subscription.delivery_station_is_active === false}
      />
      {overlapping && (
        <Alert
          type="warning"
          showIcon
          className="mb-16"
          title={renewalOverlapText(overlapping, t, formatDate)}
        />
      )}
    </>
  );
}

export const AdminConfirmationModalSubscriptions: FC<
  AdminConfirmationModalSubscriptionsProps
> = ({
  open,
  onClose,
  subscription,
  overlapping,
  onConfirm,
  onReject,
  loading = false,
}) => {
  const { t } = useTranslation();
  const { formatDate, formatDateWithFallback } = useDateFormat();
  const variationLabel = useVariationLabel();
  const { formatDateTime } = useTimeFormat();
  const { formatCurrency } = useCurrency();
  const queryClient = useQueryClient();
  const { getSetting } = useTenant();
  const requiresSepaPaper = Boolean(
    getSetting("requires_paper_signature_for_sepa_mandate", false),
  );
  const onboardingMode = getSetting("onboarding_mode", false) === true;

  // SEPA mandate status for the subscription's member — confirming a
  // subscription for a member without a usable mandate is a red flag the
  // office should see right here.
  const profilesQuery = usePaymentsBillingProfilesList(
    { member: subscription?.member },
    { query: { enabled: open && !!subscription?.member } },
  );
  const profiles = profilesQuery.data;
  const billingProfile = useMemo<BillingProfile | undefined>(() => {
    // Server filters to this member (one profile per member), so take the first.
    return profiles?.[0];
  }, [profiles]);
  const hasActiveMandate = Boolean(billingProfile?.is_sepa_ready);

  const patchProfile = usePaymentsBillingProfilesPartialUpdate({
    mutation: { meta: { silent: true } },
  });
  const { paperReceived, handlePaperToggle } = usePaperReceivedToggle({
    initialValue: Boolean(billingProfile?.sepa_mandate_paper_received_at),
    id: billingProfile?.id,
    patch: (id, value) =>
      patchProfile.mutateAsync({
        id,
        data: { sepa_mandate_paper_received_at: value },
      }),
    onPatched: () =>
      void queryClient.invalidateQueries({
        queryKey: getPaymentsBillingProfilesListQueryKey(),
      }),
  });

  if (!subscription) {
    return null;
  }

  const subscriptionStatus = getAdminConfirmationStatus(subscription, t);
  const isRejected = !!subscription.admin_rejected_at;
  const isTerminal = subscription.admin_confirmed || isRejected;

  return (
    <Modal
      title={
        isRejected
          ? t("members.rejected_modal_title")
          : t("members.admin_confirmation_title")
      }
      open={open}
      onCancel={onClose}
      footer={adminConfirmationFooter({
        isTerminal,
        onClose,
        onConfirm,
        confirmLabel: t("members.confirm_abo"),
        cancelLabel: t("common.cancel"),
        loading,
        onReject,
        rejectLabel: t("members.reject_member"),
      })}
      width={600}
      destroyOnHidden
    >
      <div className="admin-confirmation-body">
        {isRejected && (
          <ModalStatusBanner
            kind="rejected"
            at={subscription.admin_rejected_at}
            reason={subscription.admin_rejection_reason}
          />
        )}
        {!isTerminal && (
          <p className="modal-intro">
            {t("members.confirm_abo_intro")}{" "}
            {t(emailNoteKey(subscription, onboardingMode))}
          </p>
        )}
        {/* The subscription confirm admits a not-yet-confirmed member with
            today's date; only the member confirm takes a manual date. */}
        {onboardingMode && !isTerminal && (
          <Alert
            type="info"
            showIcon
            className="onboarding-subscription-confirm-hint"
            title={t("onboarding.mode.subscription_confirm_hint")}
          />
        )}
        {!isTerminal && (
          <ConfirmWarnings
            subscription={subscription}
            overlapping={overlapping}
          />
        )}
        <Descriptions
          column={1}
          bordered
          size="small"
          className="mb-20"
        >
          <Descriptions.Item label={t("members.trial")}>
            {subscription.is_trial ? (
              <Tag color="orange">{t("common.yes")}</Tag>
            ) : (
              <Tag color="green">{t("common.no")}</Tag>
            )}
          </Descriptions.Item>

          <Descriptions.Item label={t("members.member")}>
            {subscription.member_first_name} {subscription.member_last_name}
          </Descriptions.Item>
          <Descriptions.Item label={t("members.email")}>
            {subscription.email}
          </Descriptions.Item>
          <Descriptions.Item label={t("sepa.mandate_status")}>
            <MandateStatus
              loadState={loadStateOf(profilesQuery)}
              hasActiveMandate={hasActiveMandate}
              paperPending={requiresSepaPaper && !paperReceived}
            />
          </Descriptions.Item>
          {billingProfile?.sepa_mandate_reference && (
            <Descriptions.Item label={t("sepa.mandate_reference")}>
              {billingProfile.sepa_mandate_reference}
            </Descriptions.Item>
          )}
          {billingProfile?.sepa_mandate_signed_at && (
            <Descriptions.Item label={t("sepa.signed_at")}>
              {formatDate(billingProfile.sepa_mandate_signed_at)}
            </Descriptions.Item>
          )}
          {requiresSepaPaper && billingProfile && (
            <Descriptions.Item label={t("sepa.paper_label")}>
              <Checkbox
                checked={paperReceived}
                disabled={patchProfile.isPending}
                onChange={(e) => handlePaperToggle(e.target.checked)}
              >
                {t("sepa.paper_received")}
              </Checkbox>
            </Descriptions.Item>
          )}
          <Descriptions.Item label={t("members.share_type_variation")}>
            {variationLabel(subscription.share_type_variation_string)}
          </Descriptions.Item>
          <Descriptions.Item label={t("members.valid_from")}>
            {formatDateWithFallback(subscription.valid_from, "-")}
          </Descriptions.Item>
          <Descriptions.Item label={t("members.deliveries")}>
            {deliveriesText(subscription)}
          </Descriptions.Item>
          <Descriptions.Item label={t("members.price_per_delivery")}>
            {formatCurrency(Number(subscription.price_per_delivery))}
          </Descriptions.Item>
          <Descriptions.Item label={t("members.valid_until")}>
            {formatDateWithFallback(subscription.valid_until, "-")}
          </Descriptions.Item>
          <Descriptions.Item label={t("members.current_status")}>
            {subscriptionStatus && (
              <StatusTag state={subscriptionStatus.state}>
                {subscriptionStatus.text}
              </StatusTag>
            )}
          </Descriptions.Item>
          {adminConfirmationAuditItems(subscription, t, formatDateTime)}
        </Descriptions>
      </div>
    </Modal>
  );
};

