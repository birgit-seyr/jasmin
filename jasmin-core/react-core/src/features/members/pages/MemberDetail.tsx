import NewSubscriptionModal from "@features/abos/modals/NewSubscriptionModal";
import {
  CancelMembershipModal,
  CoopSharesModal,
  MemberCoopSharesModal,
  MemberDeliveryEditModal,
} from "@features/members/modals";
import { FailedIcon, PendingIcon } from "@shared/icons";
import SuccessModal from "@shared/modals/SuccessModal";
import { LoadFailedAlert, LoadingState, TenantHeaderLogo } from "@shared/ui";
import { useLogoShape, useOnboardingMode, useTenant } from "@hooks/index";
import {
  getCommissioningAbosListQueryKey,
  getCommissioningMembersRetrieveQueryKey,
  getCommissioningMyMemberDataRetrieveQueryKey,
  getCommissioningShareDeliveryListQueryKey,
  useCommissioningAbosList,
  useCommissioningMembersRetrieve,
  useCommissioningShareDeliveryExceptionGapsList,
  useCommissioningShareDeliveryList,
  useCommissioningShareDeliveryToggleOptinCreate,
} from "@shared/api/generated/commissioning/commissioning";
import { getPaymentsChargeSchedulesListQueryKey } from "@shared/api/generated/payments-—-charge-schedule/payments-—-charge-schedule";
import i18n, { loadLanguageBundle } from "@shared/i18n";
import { notify } from "@shared/utils";
import { getErrorMessage, getErrorStatus } from "@shared/utils/apiError";
import type { ShareDelivery } from "@shared/api/generated/models";
import { useMemberSelfService } from "@shared/auth";
import { todayApiDate } from "@shared/utils/apiDate";
import { useQueryClient } from "@tanstack/react-query";
import { Button, Col, Result, Row, Typography } from "antd";
import dayjs from "dayjs";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { useParams } from "react-router";
import ActiveSubscriptionsCard from "../components/ActiveSubscriptionsCard";
import ConsentWithdrawalAlert from "../components/ConsentWithdrawalAlert";
import CoopSharesCard from "../components/CoopSharesCard";
import DeliveriesCard from "../components/DeliveriesCard";
import MemberAtAGlance from "../components/MemberAtAGlance";
import MemberContactCard from "../components/MemberContactCard";
import { MemberDataProtectionCard } from "../components/GdprSubjectActions";
import MemberFurtherDetails from "../components/MemberFurtherDetails";
import MemberOpenItems from "../components/MemberOpenItems";
import MemberProfileHeader from "../components/MemberProfileHeader";
import PaymentsCard from "../components/PaymentsCard";
import { useMemberDeliveryChangeRules } from "../hooks/useMemberDeliveryChangeRules";
import { loadStateOf } from "../utils/loadState";

const { Text } = Typography;

/** Only a 404 means there is no such member; any other failure is a load that
 *  can be tried again. */
const isFailedLoad = (error: unknown) =>
  error != null && getErrorStatus(error) !== 404;

const MemberDetail = () => {
  const { id } = useParams<{ id: string }>();
  const { t } = useTranslation();
  const { logoUrl, tenantName } = useTenant();
  // The member's own view — for a member on their page, whatever staff roles
  // they also hold; office users get the office view.
  const selfService = useMemberSelfService(id);
  const { canChange: memberCanChangeDelivery } = useMemberDeliveryChangeRules();
  // The office's approval email is not sent while onboarding mode is on, so the
  // pending page doesn't promise one then.
  const onboardingMode = useOnboardingMode();
  const queryClient = useQueryClient();
  const [deliveryModalVisible, setDeliveryModalVisible] = useState(false);
  const [newSubscriptionModalVisible, setNewSubscriptionModalVisible] =
    useState(false);
  const [coopSharesModalVisible, setCoopSharesModalVisible] = useState(false);
  const [cancelMembershipVisible, setCancelMembershipVisible] = useState(false);
  const [subscribeSuccessOpen, setSubscribeSuccessOpen] = useState(false);
  const [selectedDelivery, setSelectedDelivery] =
    useState<ShareDelivery | null>(null);
  const { logoShape, logoAspectRatio } = useLogoShape(logoUrl);

  // Read once, when the page mounts, so every render asks for the same week.
  const [{ currentWeek, currentYear }] = useState(() => {
    const now = dayjs();
    return { currentWeek: now.isoWeek(), currentYear: now.isoWeekYear() };
  });

  const {
    data: member,
    isLoading: memberLoading,
    error: memberError,
    refetch: refetchMember,
  } = useCommissioningMembersRetrieve(id!, {
    query: { enabled: !!id },
  });

  const deliveriesQuery = useCommissioningShareDeliveryList(
    { member: id, year: currentYear },
    { query: { enabled: !!id } },
  );
  const shareDeliveriesData = deliveriesQuery.data;

  // Also fetch NEXT year: a subscription that starts in the next calendar year
  // has its deliveries (and jokers) there, so a current-year-only query would
  // hide all of a not-yet-started membership's future deliveries.
  const nextYearDeliveriesQuery = useCommissioningShareDeliveryList(
    { member: id, year: currentYear + 1 },
    { query: { enabled: !!id } },
  );
  const nextYearDeliveriesData = nextYearDeliveriesQuery.data;

  // On-off opt-in toggle (folded into the deliveries card — no separate card).
  // The deadline / lock state lives on each ShareDelivery row; the dedicated
  // endpoint stamps the audit fields + re-plans the charges, so both delivery
  // years and the charges reload (no-arg keys → prefix match).
  const reloadDeliveriesAndCharges = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getCommissioningShareDeliveryListQueryKey(),
    });
    void queryClient.invalidateQueries({
      queryKey: getPaymentsChargeSchedulesListQueryKey(),
    });
  }, [queryClient]);
  const {
    mutate: toggleOptin,
    isPending: isTogglingOptin,
    variables: togglingOptinVariables,
  } = useCommissioningShareDeliveryToggleOptinCreate({
    mutation: {
      meta: { silent: true },
      onSuccess: reloadDeliveriesAndCharges,
      onError: (err) =>
        notify.error(getErrorMessage(err, t("members.optin_toggle_failed"))),
    },
  });
  const handleToggleOptin = useCallback(
    (delivery: ShareDelivery, optIn: boolean) =>
      toggleOptin({ id: String(delivery.id), data: { opt_in: optIn } }),
    [toggleOptin],
  );

  // A waiting-list offer the member declined or let expire leaves a draft
  // behind that is no longer on its way; the office deletes it on the waiting
  // list.
  const subscriptionListParams = useMemo(
    () => ({ member: id, waiting_list_offer_declined_or_expired: false }),
    [id],
  );
  const subscriptionsQuery = useCommissioningAbosList(
    subscriptionListParams,
    { query: { enabled: !!id } },
  );
  const subscriptionsData = subscriptionsQuery.data;
  const subscriptions = useMemo(
    () => subscriptionsData ?? [],
    [subscriptionsData],
  );

  const subscriptionsLoadState = loadStateOf(subscriptionsQuery);
  // The deliveries shown are those of confirmed subscriptions, so without the
  // subscriptions nothing is known about them either.
  const deliveriesLoadState = loadStateOf(
    subscriptionsQuery,
    deliveriesQuery,
    nextYearDeliveriesQuery,
  );
  const reloadSubscriptions = () => void subscriptionsQuery.refetch();
  const reloadDeliveries = () => {
    reloadSubscriptions();
    void deliveriesQuery.refetch();
    void nextYearDeliveriesQuery.refetch();
  };

  // Weeks the member's subscriptions WOULD deliver but don't, because a
  // delivery exception (Lieferpause) removed the ShareDelivery — there is no
  // ShareDelivery row for these, so the card can't derive them. One call covers
  // ``year`` + ``year+1`` (same window as the two delivery fetches above).
  const { data: exceptionGapsData } =
    useCommissioningShareDeliveryExceptionGapsList(
      { member: id ?? "", year: currentYear },
      { query: { enabled: !!id } },
    );
  const exceptionGaps = useMemo(
    () => exceptionGapsData ?? [],
    [exceptionGapsData],
  );

  // Memoize the empty-fallback so downstream memos depending on
  // `shareDeliveries` don't invalidate on every render until data lands.
  const shareDeliveries = useMemo(
    () => [...(shareDeliveriesData ?? []), ...(nextYearDeliveriesData ?? [])],
    [shareDeliveriesData, nextYearDeliveriesData],
  );

  // Confirmed subscriptions whose term hasn't ended — INCLUDING ones that
  // haven't started yet. Their FUTURE deliveries / payments / jokers must show
  // on the member's detail, so don't gate on `valid_from <= today`.
  // ActiveSubscriptionsCard recomputes its own "currently active" set.
  const confirmedSubscriptions = useMemo(() => {
    const today = todayApiDate();
    return subscriptions.filter(
      (sub) =>
        sub.admin_confirmed && (!sub.valid_until || sub.valid_until >= today),
    );
  }, [subscriptions]);

  const confirmedSubscriptionIds = useMemo(
    () => new Set(confirmedSubscriptions.map((sub) => sub.id)),
    [confirmedSubscriptions],
  );

  const confirmedDeliveries = useMemo(
    () =>
      shareDeliveries.filter(
        (d) => d.subscription && confirmedSubscriptionIds.has(d.subscription),
      ),
    [shareDeliveries, confirmedSubscriptionIds],
  );

  // The application gate shows its text in German and in English, but only the
  // reader's language and German are loaded up front, so the English line waits
  // for its bundle.
  const [englishLoaded, setEnglishLoaded] = useState(() =>
    i18n.hasResourceBundle("en", "translation"),
  );
  useEffect(() => {
    if (!selfService || englishLoaded) return;
    let cancelled = false;
    void loadLanguageBundle("en").then(() => {
      if (!cancelled) {
        setEnglishLoaded(i18n.hasResourceBundle("en", "translation"));
      }
    });
    return () => {
      cancelled = true;
    };
  }, [selfService, englishLoaded]);

  const handleDeliveryEdit = (delivery: ShareDelivery) => {
    setSelectedDelivery(delivery);
    setDeliveryModalVisible(true);
  };

  // A change may move the following weeks into next year and changes the
  // subscription's joker count and charges, so the deliveries, the charges and
  // the subscriptions reload.
  const handleDeliverySuccess = () => {
    setDeliveryModalVisible(false);
    setSelectedDelivery(null);
    reloadDeliveriesAndCharges();
    void queryClient.invalidateQueries({ queryKey: getCommissioningAbosListQueryKey() });
  };

  // With the app-wide staleTime:0 the first (uncached) navigation renders
  // while the retrieve is in flight; show a spinner until it settles so the
  // "not found" screen is reserved for a genuine 404 (not a loading flash).
  if (memberLoading) {
    return <LoadingState />;
  }

  if (!member) {
    if (isFailedLoad(memberError)) {
      return <LoadFailedAlert onRetry={() => void refetchMember()} />;
    }
    return (
      <div className="flex-center flex-col gap-16 member-detail-placeholder">
        <Text type="secondary" className="text-18">
          {t("members.member_not_found")}
        </Text>
        <Button type="primary" onClick={() => window.history.back()}>
          {t("common.go_back")}
        </Button>
      </div>
    );
  }

  // Pending / rejected gate — shown ONLY to members viewing their own
  // profile (``selfService``). Office viewers still see the full
  // profile because they're the ones reviewing the application.
  //
  // We don't actually leak any sensitive data by skipping this gate
  // for office viewers — every endpoint is own-data-scoped — but the
  // member-facing UX is the point: a half-rendered dashboard with empty
  // cards reads as broken; a clear "your application is being reviewed"
  // page reads as expected.
  //
  // Logo above the gate's icon — visual continuity with the rest of
  // the tenant's branding so the page doesn't look like a generic
  // error screen. Falls back gracefully when the tenant has no logo
  // configured (the <img> simply doesn't render).
  const gateLogo = logoUrl ? (
    <div className="flex-row justify-center mb-16">
      <img
        src={logoUrl}
        alt={tenantName ?? t("common.logo")}
        className="member-application-gate__logo"
      />
    </div>
  ) : null;

  // Bilingual helper for the gate copy: render the DE text as the
  // primary line and a muted EN line below. Since unconfirmed
  // applicants may be browsing in either language (and the gate is
  // their first impression), showing both removes the guesswork
  // without forcing them to change the app language first.
  //
  // ``t(key, { lng: 'en' })`` looks up a specific language for one
  // call without touching the global i18next state — so the rest of
  // the page (when it becomes visible after confirmation) still
  // honours whatever language they've picked.
  const bilingual = (key: string, options?: Record<string, string>) => (
    <>
      <div>{t(key, { ...options, lng: "de" })}</div>
      {englishLoaded && (
        <div className="mt-4 text-secondary text-italic">
          {t(key, { ...options, lng: "en" })}
        </div>
      )}
    </>
  );

  if (selfService && member.admin_rejected_at) {
    return (
      <div className="member-application-gate">
        {gateLogo}
        <Result
          status="error"
          icon={
            <FailedIcon className="member-application-gate__status-icon member-application-gate__status-icon--rejected" />
          }
          title={bilingual("members.application_rejected_title")}
          subTitle={
            member.admin_rejection_reason
              ? bilingual("members.application_rejected_reason", {
                  reason: member.admin_rejection_reason,
                })
              : bilingual("members.application_rejected_subtitle")
          }
        />
      </div>
    );
  }

  if (selfService && !member.admin_confirmed) {
    return (
      <div className="member-application-gate">
        {gateLogo}
        <Result
          status="info"
          icon={
            <PendingIcon className="member-application-gate__status-icon member-application-gate__status-icon--pending" />
          }
          title={bilingual("members.application_pending_title")}
          subTitle={bilingual(
            onboardingMode
              ? "members.application_pending_subtitle_no_email"
              : "members.application_pending_subtitle",
          )}
        />
      </div>
    );
  }

  return (
    <div className="member-detail-page">
      <MemberProfileHeader
        member={member}
        logo={
          <TenantHeaderLogo
            logoUrl={logoUrl}
            logoShape={logoShape}
            logoAspectRatio={logoAspectRatio}
          />
        }
      />

      <ConsentWithdrawalAlert member={member} />

      <MemberOpenItems
        subscriptions={subscriptions}
        deliveries={confirmedDeliveries}
      />

      <MemberAtAGlance
        memberId={id!}
        subscriptions={subscriptions}
        subscriptionsLoadState={subscriptionsLoadState}
        deliveries={confirmedDeliveries}
        deliveriesLoadState={deliveriesLoadState}
        currentYear={currentYear}
        currentWeek={currentWeek}
      />

      <Row gutter={[24, 24]}>
        {/* What the member gets: subscriptions and deliveries. */}
        <Col xs={24} lg={14}>
          <div className="member-detail-stack">
            <ActiveSubscriptionsCard
              subscriptions={subscriptions}
              loadState={subscriptionsLoadState}
              onRetry={reloadSubscriptions}
              onNewSubscription={() => setNewSubscriptionModalVisible(true)}
              canAdd={!member.cancelled_at}
            />
            <DeliveriesCard
              shareDeliveries={confirmedDeliveries}
              loadState={deliveriesLoadState}
              onRetry={reloadDeliveries}
              exceptionGaps={exceptionGaps}
              currentWeek={currentWeek}
              currentYear={currentYear}
              onEditDelivery={handleDeliveryEdit}
              canEditDelivery={selfService ? memberCanChangeDelivery : undefined}
              onToggleOptin={handleToggleOptin}
              togglingOptinId={
                isTogglingOptin ? togglingOptinVariables.id : null
              }
            />
          </div>
        </Col>
        {/* Money and membership: payments, cooperative shares, contact. */}
        <Col xs={24} lg={10}>
          <div className="member-detail-stack">
            <PaymentsCard memberId={id!} />
            <CoopSharesCard
              member={member}
              onManage={() => setCoopSharesModalVisible(true)}
            />
            <MemberContactCard member={member} selfService={selfService} />
          </div>
        </Col>
      </Row>

      {/* Membership cancellation is the member's own, for a confirmed, not yet
          cancelled membership. The endpoint refuses while active
          subscriptions remain (the office can force-cancel from the members
          table instead). */}
      <MemberFurtherDetails
        memberId={id!}
        canCancelMembership={
          selfService && member.admin_confirmed && !member.cancelled_at
        }
        onCancelMembership={() => setCancelMembershipVisible(true)}
      />
      <MemberDataProtectionCard memberId={id!} />

      {/* New Subscription Modal */}
      <NewSubscriptionModal
        open={newSubscriptionModalVisible}
        memberId={id!}
        subscriptions={subscriptions}
        onCancel={() => setNewSubscriptionModalVisible(false)}
        onSuccess={() => {
          setNewSubscriptionModalVisible(false);
          setSubscribeSuccessOpen(true);
          void queryClient.invalidateQueries({
            queryKey: getCommissioningAbosListQueryKey(subscriptionListParams),
          });
          void queryClient.invalidateQueries({
            queryKey: getCommissioningShareDeliveryListQueryKey({
              member: id,
              year: currentYear,
            }),
          });
          void queryClient.invalidateQueries({
            queryKey: getCommissioningShareDeliveryListQueryKey({
              member: id,
              year: currentYear + 1,
            }),
          });
        }}
      />

      {/* "Thank you" confirmation after a subscription is created. */}
      <SuccessModal
        open={subscribeSuccessOpen}
        onClose={() => setSubscribeSuccessOpen(false)}
        subtitle={t("members.subscription_created_success")}
      />

      {/* Delivery Edit Modal */}
      <MemberDeliveryEditModal
        open={deliveryModalVisible}
        onCancel={() => {
          setDeliveryModalVisible(false);
          setSelectedDelivery(null);
        }}
        onSuccess={handleDeliverySuccess}
        delivery={selectedDelivery}
        selfService={selfService}
        subscription={subscriptions.find(
          (sub) => sub.id === selectedDelivery?.subscription,
        )}
      />

      {/* Coop-shares ("Genossenschaftsanteile") view / subscribe modal.
          Members self-subscribe (pending office confirmation) via the slim
          MemberCoopSharesModal; office/staff get the full editable modal. */}
      {selfService ? (
        <MemberCoopSharesModal
          open={coopSharesModalVisible}
          memberId={id!}
          memberCancelledEffectiveAt={member.cancelled_effective_at ?? null}
          onClose={() => setCoopSharesModalVisible(false)}
        />
      ) : (
        <CoopSharesModal
          open={coopSharesModalVisible}
          memberId={id!}
          memberName={`${member.first_name ?? ""} ${member.last_name ?? ""}`.trim()}
          isTrial={member.is_trial ?? false}
          adminConfirmed={member.admin_confirmed ?? false}
          memberCancelledEffectiveAt={member.cancelled_effective_at ?? null}
          memberEntryDate={member.entry_date ?? null}
          onClose={() => {
            setCoopSharesModalVisible(false);
            // Refresh the member detail so the card's coop_shares_total reflects
            // any shares just subscribed/edited in the modal.
            void queryClient.invalidateQueries({
              queryKey: getCommissioningMembersRetrieveQueryKey(id!),
            });
          }}
        />
      )}

      <CancelMembershipModal
        open={cancelMembershipVisible}
        self
        onClose={() => setCancelMembershipVisible(false)}
        // The exit also cancels the member's cooperative shares, which the
        // card reads from their own data, and their draft subscriptions.
        onCancelled={() => {
          void queryClient.invalidateQueries({
            queryKey: getCommissioningMembersRetrieveQueryKey(id!),
          });
          void queryClient.invalidateQueries({
            queryKey: getCommissioningMyMemberDataRetrieveQueryKey(),
          });
          void queryClient.invalidateQueries({
            queryKey: getCommissioningAbosListQueryKey(),
          });
        }}
      />
    </div>
  );
};

export default MemberDetail;
