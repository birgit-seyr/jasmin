import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { filterByRole, useRoles, type RoleGatedItem } from "@shared/auth";
import {
  ChargesIcon,
  DirectDebitsIcon,
  EmailIcon,
  JokersIcon,
  SepaMandatesIcon,
  ShareDeliveriesIcon,
  SubscriptionsIcon,
  WaitingListIcon,
} from "@shared/icons";
import { useTenant } from "@hooks/index";
import SidebarShell from "./SidebarShell";

interface SubscriptionSidebarProps {
  openKeys?: string[];
  onOpenChange?: (keys: string[]) => void;
}

export default function SubscriptionSidebar({
  openKeys,
  onOpenChange,
}: SubscriptionSidebarProps) {
  const { t } = useTranslation();
  const flags = useRoles();
  const { getSetting } = useTenant();

  const uses_jokers = getSetting("uses_jokers", true);
  const allows_waiting_list = getSetting(
    "allows_waiting_list_for_subscriptions",
    true,
  );

  const items = [
    {
      key: "abos-abos",

      requireRole: "isOffice",
      icon: <SubscriptionsIcon />,
      label: <Link to="/abos/abos">{t("abos.shares")}</Link>,
    },

    ...(allows_waiting_list
      ? [
          {
            key: "abos-waiting-list",

            requireRole: "isOffice",
            icon: <WaitingListIcon />,
            label: (
              <Link to="/abos/waiting-list-abos">{t("abos.waiting_list")}</Link>
            ),
          },
        ]
      : []),
    {
      key: "abo-emails",

      requireRole: "isOffice",
      icon: <EmailIcon />,
      label: <Link to="/abos/abos-emails">{t("abos.emails")}</Link>,
    },
    {
      key: "abos-deliveries-overview",

      requireRole: "isOffice",
      icon: <ShareDeliveriesIcon />,
      label: (
        <Link to="/abos/share-deliveries">{t("abos.share_deliveries")}</Link>
      ),
    },
    ...(uses_jokers
      ? [
          {
            key: "abos-jokers",

            requireRole: "isOffice",
            icon: <JokersIcon />,
            label: <Link to="/abos/jokers">{t("abos.overview_jokers")}</Link>,
          },
        ]
      : []),
    {
      key: "abos-charges",

      requireRole: "isOffice",
      icon: <ChargesIcon />,
      label: <Link to="/abos/charges">{t("abos.charges")}</Link>,
    },
    {
      key: "abos-debits",

      requireRole: "isOffice",
      icon: <DirectDebitsIcon />,
      label: <Link to="/abos/debits-abos">{t("abos.debits")}</Link>,
    },
    {
      key: "abos-sepa-mandates",

      requireRole: "isOffice",
      icon: <SepaMandatesIcon />,
      label: (
        <Link to="/abos/sepa-mandates">{t("members.sepa_mandates")}</Link>
      ),
    },
  ];

  return (
    <SidebarShell
      header={t("nav.abos")}
      items={filterByRole(items as unknown as RoleGatedItem[], flags)}
      openKeys={openKeys}
      onOpenChange={onOpenChange}
    />
  );
}
