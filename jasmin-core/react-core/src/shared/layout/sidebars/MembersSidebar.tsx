import { useCapability, useTenant } from "@hooks/index";
import { filterByRole, useRoles, type RoleGatedItem } from "@shared/auth";
import {
  DataProtectionIcon,
  EmailLogIcon,
  LoansIcon,
  MembersIcon,
} from "@shared/icons";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import SidebarShell from "./SidebarShell";

interface MembersSidebarProps {
  openKeys?: string[];
  onOpenChange?: (keys: string[]) => void;
}

export default function MembersSidebar({
  openKeys,
  onOpenChange,
}: MembersSidebarProps) {
  const { getSetting } = useTenant();
  const { t } = useTranslation();
  const flags = useRoles();
  const uses_member_loans = getSetting("uses_member_loans", false);
  const logsEmails = useCapability("email_templates");

  const items = [
    {
      key: "members-members",

      requireRole: "isOffice",
      icon: <MembersIcon />,
      label: <Link to="/members/members">{t("members.members")}</Link>,
    },

    ...(uses_member_loans
      ? [
          {
            key: "members-loans",

            requireRole: "isOffice",
            icon: <LoansIcon />,
            label: <Link to="/members/loans">{t("members.loans")}</Link>,
          },
        ]
      : []),

    ...(logsEmails
      ? [
          {
            key: "members-email-log",

            requireRole: "isOffice",
            icon: <EmailLogIcon />,
            label: (
              <Link to="/members/email-log">
                {t("configuration.email_log")}
              </Link>
            ),
          },
        ]
      : []),
    {
      key: "members-data-protection",

      requireRole: "isOffice",
      icon: <DataProtectionIcon />,
      label: (
        <Link to="/members/data-protection">{t("members.dsgvo_deletion")}</Link>
      ),
    },
  ];

  return (
    <SidebarShell
      header={t("nav.members")}
      items={filterByRole(items as unknown as RoleGatedItem[], flags)}
      openKeys={openKeys}
      onOpenChange={onOpenChange}
    />
  );
}
