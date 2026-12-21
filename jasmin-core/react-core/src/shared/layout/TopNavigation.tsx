import { Divider, Layout, Menu, Space } from "antd";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { useRoles, type RoleFlags } from "@shared/auth";
import { useNavigation } from "@shared/contexts/NavigationContext";
import { useCapability, useIsMobile, useTenant } from "@hooks/index";
import ConfigurationButton from "./ConfigurationButton";
import HelpButton from "./HelpButton";
import ModalToggle from "./ModalToggle";
import SidebarToggle from "./SidebarToggle";
import UserMenu from "./UserMenu";

import {
  DataIcon,
  CommissioningSectionIcon,
  CultivationSectionIcon,
  EconomicsSectionIcon,
  MembersIcon,
  StaffSectionIcon,
  SubscriptionsSectionIcon,
  WarehouseSectionIcon,
} from "@shared/icons";

const { Header } = Layout;

/** Whether the viewer gets the configuration, an icon of the top bar: admins,
 *  unless the tenant's navigation hides it. */
function useShowsConfiguration(): boolean {
  const { isAdmin } = useRoles();
  const { getSetting } = useTenant();
  return isAdmin && Boolean(getSetting("navigation.show_configuration", true));
}

function PrimaryNavigation() {
  const { logoUrl, tenantName } = useTenant();
  const { t } = useTranslation();
  const isMobile = useIsMobile();
  const offersSupportTickets = useCapability("support_tickets");
  const showsConfigurationIcon = useShowsConfiguration() && !isMobile;

  return (
    <Header
      className="flex-between"
      style={{
        background: "var(--color-bg-base)",
        height: isMobile ? "60px" : "100px",
        paddingLeft: isMobile ? "12px" : "24px",
        paddingRight: isMobile ? "12px" : "24px",
        paddingTop: isMobile ? "0px" : "10px",
        paddingBottom: "0px",
        borderTop: "solid 1px var(--color-brand)",
        borderBottom: "solid 1px var(--color-brand)",
        position: "relative",
      }}
    >
      <div className="logo top-navigation-logo">
        {logoUrl && (
          <img
            src={logoUrl}
            alt={tenantName ?? t("common.logo")}
            width={isMobile ? 160 : 200}
            height={isMobile ? 50 : 75}
            {...({ fetchpriority: "high" } as Record<string, string>)}
            style={{
              height: isMobile ? "50px" : "75px",
              width: "auto",
              objectFit: "contain",
            }}
          />
        )}
      </div>
      <div className="top-navigation-spacer" />
      <Space
        size={isMobile ? "small" : "medium"}
        className="top-navigation-actions"
      >
        {!isMobile && <SidebarToggle />}
        {!isMobile && (
          <Divider orientation="vertical" className="top-navigation-divider" />
        )}
        {!isMobile && <ModalToggle />}
        {!isMobile && (
          <Divider orientation="vertical" className="top-navigation-divider" />
        )}
        {showsConfigurationIcon && <ConfigurationButton />}
        {showsConfigurationIcon && (
          <Divider orientation="vertical" className="top-navigation-divider" />
        )}
        {offersSupportTickets && <HelpButton />}
        {offersSupportTickets && !isMobile && (
          <Divider orientation="vertical" className="top-navigation-divider" />
        )}
        <UserMenu />
      </Space>
    </Header>
  );
}

function SecondaryNavigation() {
  const { activeSection, switchSection, NAVIGATION_SECTIONS } = useNavigation();
  const { t } = useTranslation();
  const { getSetting } = useTenant();
  const flags = useRoles();
  // Where commissioning's data lists aren't a group of its sidebar, they are a
  // section of their own.
  const dataInCommissioning = useCapability("commissioning_data_group");

  // A tenant that imports its weekly share demand as aggregate rows keeps no
  // member or subscription records, so the members and abos sections have
  // nothing to show and are dropped whatever their navigation.show_* settings
  // say. The flag can only ever remove those two — every other section, and
  // the show_* settings themselves, keep deciding on their own.
  const weeklyUpload = getSetting(
    "uploads_weekly_share_amount",
    false,
  ) as boolean;

  const navigationSettings = useMemo(
    () => ({
      members: !weeklyUpload && getSetting("navigation.show_members", true),
      abos: !weeklyUpload && getSetting("navigation.show_abos", true),
      commissioning: getSetting("navigation.show_commissioning", true),
      staff: getSetting("navigation.show_staff", true),
      warehouse: getSetting("navigation.show_warehouse", true),
      economics: getSetting("navigation.show_economics", true),
      cultivation: getSetting("navigation.show_cultivation", true),
    }),
    [getSetting, weeklyUpload],
  );

  const topMenuItems = useMemo(() => {
    const menuItemsConfig: Array<{
      key: string;
      icon: React.ReactNode;
      label: React.ReactNode;
      show: unknown;
      requireRole: keyof RoleFlags;
    }> = [
      {
        key: NAVIGATION_SECTIONS.COMMISSIONING,
        icon: <CommissioningSectionIcon />,
        label: (
          <Link to="/commissioning/dashboard">{t("nav.commissioning")}</Link>
        ),
        show: navigationSettings.commissioning,
        requireRole: "isStaff",
      },
      {
        key: NAVIGATION_SECTIONS.COMMISSIONING_DATA,
        icon: <DataIcon className="secondary-navigation-icon--small" />,
        label: (
          <Link to="/commissioning/list-harvest-share-articles">
            {t("commissioning.data")}
          </Link>
        ),
        show: navigationSettings.commissioning && !dataInCommissioning,
        requireRole: "isStaff",
      },
      {
        key: NAVIGATION_SECTIONS.MEMBERS,
        icon: <MembersIcon />,
        label: <Link to="/members/dashboard">{t("nav.members")}</Link>,
        show: navigationSettings.members,
        requireRole: "isOffice",
      },
      {
        key: NAVIGATION_SECTIONS.ABOS,
        icon: <SubscriptionsSectionIcon />,
        label: <Link to="/abos/dashboard">{t("nav.abos")}</Link>,
        show: navigationSettings.abos,
        requireRole: "isOffice",
      },

      {
        key: NAVIGATION_SECTIONS.STAFF,
        icon: <StaffSectionIcon />,
        label: <Link to="/staff/dashboard">{t("nav.staff")}</Link>,
        show: navigationSettings.staff,
        // isStaff, matching the routes and the backend: every apps/staff
        // viewset reads IsStaff and writes IsOffice, so the crew tier can read
        // these pages and could already reach them by URL. Offering the menu
        // entry makes the three layers agree instead of hiding a live surface.
        requireRole: "isStaff",
      },
      {
        key: NAVIGATION_SECTIONS.WAREHOUSE,
        icon: <WarehouseSectionIcon />,
        label: <Link to="/warehouse/dashboard">{t("nav.warehouse")}</Link>,
        show: navigationSettings.warehouse,
        requireRole: "isStaff",
      },
      {
        key: NAVIGATION_SECTIONS.ECONOMICS,
        icon: <EconomicsSectionIcon />,
        label: <Link to="/economics/dashboard">{t("nav.economics")}</Link>,
        show: navigationSettings.economics,
        requireRole: "isManagement",
      },
      {
        key: NAVIGATION_SECTIONS.CULTIVATION,
        icon: <CultivationSectionIcon />,
        label: <Link to="/cultivation/dashboard">{t("nav.cultivation")}</Link>,
        show: navigationSettings.cultivation,
        requireRole: "canEditCultivation",
      },
    ];

    return menuItemsConfig
      .filter((item) => item.show && flags[item.requireRole])
      .map(({ show: _show, requireRole: _requireRole, ...item }) => item);
  }, [
    navigationSettings,
    t,
    flags,
    NAVIGATION_SECTIONS,
    dataInCommissioning,
  ]);

  return (
    <Header className="flex-between secondary-navigation">
      <div className="flex-1"></div> {/* Left spacer */}
      {/* Semantic landmark for the section navigation. display:contents so the
          <nav> generates no box — the Menu stays the flex child between the
          spacers and the layout is unchanged. */}
      <nav aria-label={t("nav.main")} className="secondary-navigation-landmark">
        {/* ``disabledOverflow``: every section stays visible instead of
            folding into a "…" menu when the bar is narrow. */}
        <Menu
          mode="horizontal"
          disabledOverflow
          selectedKeys={[activeSection]}
          items={topMenuItems}
          onSelect={({ key }) => switchSection(key as typeof activeSection)}
          className="secondary-navigation-menu"
        />
      </nav>
      <div className="flex-1"></div> {/* Right spacer */}
    </Header>
  );
}

export default function DoubleTopNavigation() {
  const isMobile = useIsMobile();
  return (
    <>
      <PrimaryNavigation />
      {!isMobile && <SecondaryNavigation />}
    </>
  );
}
