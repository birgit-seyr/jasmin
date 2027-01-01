import { Button, Card, Space, Typography } from "antd";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";
import { usePaymentsBillingProfilesList } from "@shared/api/generated/payments-—-billing-profiles/payments-—-billing-profiles";
import { usePaymentsChargeSchedulesList } from "@shared/api/generated/payments-—-charge-schedule/payments-—-charge-schedule";
import { PaymentMethodEnum } from "@shared/api/generated/models";
import { LoadFailedAlert, SepaMandateStatusTag, ToolTipIcon } from "@shared/ui";
import { useCurrency, useDateFormat } from "@hooks/index";
import { useMemberSelfService } from "@shared/auth";
import SepaSetupModal from "@features/members/modals/SepaSetupModal";
import PaymentPlan from "./PaymentPlan";
import { loadStateOf } from "../utils/loadState";
import {
  groupChargesByDueDate,
  nextPaymentGroup,
} from "../utils/paymentGroups";

const { Text } = Typography;

interface PaymentsCardProps {
  /** The member whose charges, mandate and SEPA setup the card shows. */
  memberId: string;
}

/**
 * What the member pays: the next payment, the SEPA mandate it is collected
 * under, the last payments made, and on request the whole payment plan. The
 * charge ledger is the source of truth; a client-side recompute from prices
 * would diverge from it.
 */
const PaymentsCard = ({ memberId }: PaymentsCardProps) => {
  const { t } = useTranslation();
  const { formatCurrency } = useCurrency();
  const { formatDate } = useDateFormat();
  // Office viewer → the SEPA modal opens in office mode (signed date, custom
  // reference, paper-received). A member viewing their own card — whatever
  // staff roles they also hold — gets the plain self-service form, which the
  // server signs for the session's own member.
  const selfService = useMemberSelfService(memberId);
  const [sepaModalOpen, setSepaModalOpen] = useState(false);
  const [planOpen, setPlanOpen] = useState(false);
  // A link elsewhere ("My data") opens the page on the mandate through the
  // ``sepa_mandate=open`` URL parameter, which closing the dialog removes.
  const [searchParams, setSearchParams] = useSearchParams();
  const mandateAsked = searchParams.get("sepa_mandate") === "open";
  const closeSepaModal = () => {
    setSepaModalOpen(false);
    if (mandateAsked) {
      setSearchParams(
        (params) => {
          params.delete("sepa_mandate");
          return params;
        },
        { replace: true },
      );
    }
  };

  const chargesQuery = usePaymentsChargeSchedulesList({ member: memberId });
  const chargesData = chargesQuery.data;
  const chargesState = loadStateOf(chargesQuery);
  // One billing profile per member; the server scopes it to this member.
  const profilesQuery = usePaymentsBillingProfilesList({ member: memberId });
  const profiles = profilesQuery.data;
  const profilesState = loadStateOf(profilesQuery);
  // A profile on SEPA, or one that had a mandate before it switched to bank
  // transfer: the SEPA register's own rule for which profiles hold a mandate.
  const mandateProfile = profiles?.find(
    (profile) =>
      profile.payment_method === PaymentMethodEnum.SEPA_DD ||
      !!profile.sepa_mandate_reference,
  );

  const charges = useMemo(() => chargesData ?? [], [chargesData]);
  const groups = useMemo(() => groupChargesByDueDate(charges), [charges]);
  const next = nextPaymentGroup(groups);
  const recentlyPaid = groups
    .filter((group) => group.isPast && group.isPaid)
    .slice(-2)
    .reverse();

  const withoutNextPayment = () => {
    if (chargesState === "loading") return t("common.loading");
    return groups.length > 0
      ? t("members.no_payment_due")
      : t("members.no_payments");
  };
  const mandateDetail = () => {
    if (profilesState === "loading") return t("common.loading");
    return mandateProfile?.iban_masked || t("members.sepa_no_mandate");
  };

  return (
    <Card title={t("members.payments")} className="section-card">
      <SepaSetupModal
        open={sepaModalOpen || mandateAsked}
        memberId={memberId}
        officeMode={!selfService}
        onClose={closeSepaModal}
      />

      <div className="payments-summary">
        <div className="payments-summary__label">{t("members.next_payment")}</div>
        {chargesState === "failed" && (
          <LoadFailedAlert onRetry={() => void chargesQuery.refetch()} />
        )}
        {next && (
          <div className="payments-summary__next">
            <span className="payments-summary__amount">
              {formatCurrency(next.total)}
            </span>
            <Text type="secondary">
              {t("members.due_on", { date: formatDate(next.date) })}
            </Text>
          </div>
        )}
        {!next && chargesState !== "failed" && (
          <Text type="secondary">{withoutNextPayment()}</Text>
        )}
      </div>

      <div className="payments-section payments-mandate">
        <div className="payments-mandate__text">
          <Space size={8} wrap>
            <Text strong>{t("members.sepa_direct_debit")}</Text>
            {mandateProfile && (
              <SepaMandateStatusTag
                paymentMethod={mandateProfile.payment_method}
                isActive={mandateProfile.is_active}
                isSepaReady={mandateProfile.is_sepa_ready}
              />
            )}
          </Space>
          {profilesState === "failed" ? (
            <LoadFailedAlert onRetry={() => void profilesQuery.refetch()} />
          ) : (
            <Text type="secondary" className="payments-mandate__detail">
              {mandateDetail()}
            </Text>
          )}
        </div>
        <Button size="small" onClick={() => setSepaModalOpen(true)}>
          {t("sepa.setup_action")}
        </Button>
      </div>

      {recentlyPaid.length > 0 && (
        <div className="payments-section">
          <div className="payments-summary__label">
            {t("members.recently_paid")}
            {!selfService && <ToolTipIcon title={t("tooltip.recently_paid")} />}
          </div>
          {recentlyPaid.map((group) => (
            <div key={group.date.toISOString()} className="payment-charge-row">
              <span>{formatDate(group.date)}</span>
              <span>{formatCurrency(group.total)}</span>
            </div>
          ))}
        </div>
      )}

      {groups.length > 0 && (
        <div className="payments-section">
          <Button
            type="link"
            size="small"
            className="payments-plan-toggle"
            aria-expanded={planOpen}
            onClick={() => setPlanOpen((open) => !open)}
          >
            {planOpen
              ? t("members.payment_plan_hide")
              : t("members.payment_plan_show")}
          </Button>
          {planOpen && <PaymentPlan charges={charges} />}
        </div>
      )}
    </Card>
  );
};

export default PaymentsCard;
