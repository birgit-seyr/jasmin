import { Button, Card, Collapse, Typography } from "antd";
import type { CollapseProps } from "antd";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { useCommissioningConsentsList } from "@shared/api/generated/commissioning/commissioning";
import { isSupersededConsent } from "@shared/consent/supersededConsent";
import { CancelIcon } from "@shared/icons";
import MemberConsentsList from "./MemberConsentsList";

const { Text } = Typography;

interface MemberFurtherDetailsProps {
  memberId: string;
  /** The member may cancel their own membership from here. */
  canCancelMembership: boolean;
  onCancelMembership: () => void;
}

/**
 * What a member rarely needs, folded away under a one-line summary: their
 * consents and, on their own page, cancelling the membership.
 */
export default function MemberFurtherDetails({
  memberId,
  canCancelMembership,
  onCancelMembership,
}: MemberFurtherDetailsProps) {
  const { t } = useTranslation();
  // The same query as the consents list's, so the two share one request.
  const { data: consents } = useCommissioningConsentsList({ member: memberId });

  const consentsSummary = useMemo(() => {
    if (!consents?.length) return null;
    // A consent closed by a newer signature of the same kind is replaced, not
    // withdrawn.
    return t("members.consents_summary", {
      given: consents.filter((record) => record.is_active).length,
      withdrawn: consents.filter(
        (record) =>
          !record.is_active &&
          record.revoked_at &&
          !isSupersededConsent(record),
      ).length,
    });
  }, [consents, t]);

  const items: CollapseProps["items"] = [
    {
      key: "consents",
      label: (
        <span className="further-details__label">
          <span>{t("consent.card_title")}</span>
          {consentsSummary && <Text type="secondary">{consentsSummary}</Text>}
        </span>
      ),
      children: <MemberConsentsList memberId={memberId} />,
    },
  ];
  if (canCancelMembership) {
    items.push({
      key: "cancel-membership",
      label: t("members.cancel_membership_self_button"),
      children: (
        <>
          <Text type="secondary">{t("members.cancel_membership_self_hint")}</Text>
          <div className="mt-12">
            <Button danger icon={<CancelIcon />} onClick={onCancelMembership}>
              {t("members.cancel_membership_self_button")}
            </Button>
          </div>
        </>
      ),
    });
  }

  return (
    <Card
      className="section-card member-further-details"
      title={t("members.further_details")}
    >
      <Collapse ghost items={items} />
    </Card>
  );
}
