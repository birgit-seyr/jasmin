import { useCapability, useTenant } from "@hooks/index";
import { filterByRole, useRoles, type RoleGatedItem } from "@shared/auth";
import {
  AppConfigurationIcon,
  BankDetailsIcon,
  CommissioningConfigurationIcon,
  ConsentsIcon,
  DataProtectionIcon,
  DeliveryDaysIcon,
  DeliveryExceptionsIcon,
  EmailIcon,
  EmailTemplatesIcon,
  GeneralConfigurationIcon,
  LabelsIcon,
  MembersIcon,
  ResellerDocumentsIcon,
  ShareTypeVariationsIcon,
  SubscriptionsIcon,
  UsersConfigurationIcon,
} from "@shared/icons";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import SidebarShell from "./SidebarShell";

interface ConfigurationSidebarProps {
  openKeys?: string[];
  onOpenChange?: (keys: string[]) => void;
}

export default function ConfigurationSidebar({
  openKeys,
  onOpenChange,
}: ConfigurationSidebarProps) {
  const { t } = useTranslation();
  const flags = useRoles();
  const { getSetting } = useTenant();
  const weeklyUpload = getSetting(
    "uploads_weekly_share_amount",
    false,
  ) as boolean;
  const offersUserAccounts = useCapability("user_accounts");
  const offersGeneralConfiguration = useCapability("general_configuration");
  const offersEmailTemplates = useCapability("email_templates");
  const sellsToResellers = Boolean(getSetting("sells_to_resellers", true));
  // With the share amounts imported, the logins kept by the host (as under
  // Tapir) and no resellers, jasmin sends no email at all.
  const sendsEmail = !weeklyUpload || offersUserAccounts || sellsToResellers;
  const paymentsItem = {
    key: "configuration-payments",
    requireRole: "isAdmin",
    icon: <BankDetailsIcon />,
    label: (
      <Link to="/configuration/payments">{t("configuration.payments")}</Link>
    ),
  };
  /** The entry for one group's templates, where they can be edited. */
  const emailTemplatesItem = (group: "general" | "members" | "resellers") =>
    offersEmailTemplates
      ? [
          {
            key: `configuration-email-templates-${group}`,
            requireRole: "isAdmin",
            icon: <EmailTemplatesIcon />,
            label: (
              <Link to={`/configuration/email-templates/${group}`}>
                {t("configuration.email_templates")}
              </Link>
            ),
          },
        ]
      : [];

  const items = [
    {
      key: "configuration-group-general",
      label: (
        <div className="sidebar-section-header">
          {t("configuration.group.general")}
        </div>
      ),
      children: [
        {
          key: "configuration-app",
          requireRole: "isAdmin",
          icon: <AppConfigurationIcon />,
          label: <Link to="/configuration/app">{t("configuration.app")}</Link>,
        },
        ...(offersGeneralConfiguration
          ? [
              {
                key: "configuration-general",
                requireRole: "isAdmin",
                icon: <GeneralConfigurationIcon />,
                label: (
                  <Link to="/configuration/general">
                    {t("configuration.general")}
                  </Link>
                ),
              },
            ]
          : []),
        ...(sendsEmail
          ? [
              {
                key: "configuration-email",
                requireRole: "isAdmin",
                icon: <EmailIcon />,
                label: (
                  <Link to="/configuration/email">
                    {t("configuration.email")}
                  </Link>
                ),
              },
            ]
          : []),
        // The general templates are the logins' invitation, password reset and
        // welcome, which a host that keeps the logins sends itself.
        ...(offersUserAccounts
          ? [
              ...emailTemplatesItem("general"),
              {
                key: "configuration-users",
                requireRole: "isAdmin",
                icon: <UsersConfigurationIcon />,
                label: (
                  <Link to="/configuration/users">{t("users.title")}</Link>
                ),
              },
            ]
          : []),
      ],
    },

    // A tenant that uploads its weekly share amounts runs no subscriptions and
    // keeps no member records, so every page in this group — data protection
    // and consents included — would act on nothing.
    ...(weeklyUpload
      ? []
      : [
          {
            key: "configuration-group-members",
            label: (
              <div className="sidebar-section-header">
                {t("configuration.group.members")}
              </div>
            ),
            children: [
              {
                key: "configuration-members",
                requireRole: "isAdmin",
                icon: <MembersIcon />,
                label: (
                  <Link to="/configuration/members">
                    {t("configuration.members")}
                  </Link>
                ),
              },
              {
                key: "configuration-subscriptions",
                requireRole: "isAdmin",
                icon: <SubscriptionsIcon />,
                label: (
                  <Link to="/configuration/subscriptions">
                    {t("configuration.subscriptions")}
                  </Link>
                ),
              },
              paymentsItem,
              {
                key: "configuration-gdpr",
                requireRole: "isAdmin",
                icon: <DataProtectionIcon />,
                label: (
                  <Link to="/configuration/gdpr">
                    {t("configuration.data_protection")}
                  </Link>
                ),
              },
              {
                key: "configuration-consents",
                requireRole: "isAdmin",
                icon: <ConsentsIcon />,
                label: (
                  <Link to="/configuration/consents">
                    {t("consent.admin.title")}
                  </Link>
                ),
              },
              ...emailTemplatesItem("members"),
            ],
          },
        ]),
    {
      key: "configuration-group-commissioning",
      label: (
        <div className="sidebar-section-header">
          {t("configuration.group.commissioning")}
        </div>
      ),
      children: [
        {
          key: "configuration-share-type-variations",
          requireRole: "isAdmin",
          icon: <ShareTypeVariationsIcon />,
          label: (
            <Link to="/configuration/share-type-variations">
              {t("configuration.share_type_variations")}
            </Link>
          ),
        },
        {
          key: "configuration-commissioning",
          requireRole: "isAdmin",
          icon: <CommissioningConfigurationIcon />,
          label: (
            <Link to="/configuration/commissioning">
              {t("configuration.commissioning")}
            </Link>
          ),
        },

        {
          key: "configuration-time-management",
          requireRole: "isAdmin",
          icon: <DeliveryDaysIcon />,
          label: (
            <Link to="/configuration/time-management">
              {t("configuration.delivery_days")}
            </Link>
          ),
        },
        // Delivery exceptions pause subscriptions' deliveries; a tenant that
        // uploads its weekly share amounts has none to pause.
        ...(weeklyUpload
          ? []
          : [
              {
                key: "configuration-delivery-exceptions",
                requireRole: "isAdmin",
                icon: <DeliveryExceptionsIcon />,
                label: (
                  <Link to="/configuration/delivery-exceptions">
                    {t("commissioning.delivery_exceptions")}
                  </Link>
                ),
              },
            ]),

        // Offers, delivery notes and invoices, and the emails they go out
        // with, are for resellers only. Without members the payments page
        // holds only the bank account those invoices print, so it sits here.
        ...(sellsToResellers
          ? [
              ...(weeklyUpload ? [paymentsItem] : []),
              {
                key: "configuration-reseller-documents",
                requireRole: "isAdmin",
                icon: <ResellerDocumentsIcon />,
                label: (
                  <Link to="/configuration/reseller-documents">
                    {t("configuration.reseller_documents")}
                  </Link>
                ),
              },
              {
                key: "configuration-labels",
                requireRole: "isAdmin",
                icon: <LabelsIcon />,
                label: (
                  <Link to="/configuration/labels">
                    {t("commissioning.labels.template_title")}
                  </Link>
                ),
              },
              ...emailTemplatesItem("resellers"),
            ]
          : []),
      ],
    },
  ];

  return (
    <SidebarShell
      header={t("configuration.sidebar-header")}
      items={filterByRole(items as unknown as RoleGatedItem[], flags)}
      openKeys={openKeys}
      onOpenChange={onOpenChange}
    />
  );
}
