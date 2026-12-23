import { Card, Typography } from "antd";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { Member } from "@shared/api/generated/models";

const { Text } = Typography;

interface MemberContactCardProps {
  member: Member;
  /** The member is looking at their own page. */
  selfService: boolean;
}

/** The member's name, pickup name, email addresses and address. */
export default function MemberContactCard({
  member,
  selfService,
}: MemberContactCardProps) {
  const { t } = useTranslation();

  const name = [
    `${member.first_name ?? ""} ${member.last_name ?? ""}`.trim(),
    member.company_name,
  ]
    .filter(Boolean)
    .join(", ");
  const address = [
    member.address,
    [member.zip_code, member.city].filter(Boolean).join(" "),
    member.country,
  ].filter(Boolean);

  const rows: { label: string; value: ReactNode }[] = [
    { label: t("members.name"), value: name },
    { label: t("profile.pickup_name"), value: member.pickup_name?.trim() },
    { label: t("profile.email"), value: member.email },
    { label: t("profile.email_2"), value: member.email_2 },
    { label: t("profile.email_3"), value: member.email_3 },
    {
      label: t("profile.address"),
      value:
        address.length > 0
          ? address.map((line) => <div key={line}>{line}</div>)
          : null,
    },
  ];

  return (
    <Card className="section-card" title={t("members.contact")}>
      <dl className="member-contact">
        {rows
          .filter((row) => Boolean(row.value))
          .map((row) => (
            <div key={row.label} className="member-contact__row">
              <dt>{row.label}</dt>
              <dd>{row.value}</dd>
            </div>
          ))}
      </dl>
      {selfService && (
        <Text type="secondary" className="member-contact__hint">
          {t("members.contact_change_hint")}
        </Text>
      )}
    </Card>
  );
}
