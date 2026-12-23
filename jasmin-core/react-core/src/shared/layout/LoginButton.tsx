import { Button, Dropdown } from "antd";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";
import { useAuth } from "@shared/contexts/AuthContext";
import { useRoles } from "@shared/auth/useRoles";
import { useIsMobile } from "@hooks/index";
import { LogoutIcon, MemberPageIcon, UserIcon } from "@shared/icons";
import UserProfileModal from "./UserProfileModal";

export default function LoginButton() {
  const { user, isAuthenticated, logout } = useAuth();
  const navigate = useNavigate();
  const isMobile = useIsMobile();
  const { t } = useTranslation();
  const { hasMemberRole } = useRoles();
  const [profileOpen, setProfileOpen] = useState(false);
  const currentUser = user as {
    first_name?: string;
    firstName?: string;
    username?: string;
    member_id?: string | number | null;
  } | null;
  const displayName = currentUser?.first_name || currentUser?.firstName || currentUser?.username;
  const memberId = currentUser?.member_id;

  const items = [
    {
      key: "profile",
      icon: <UserIcon />,
      label: t("profile.title"),
      onClick: () => setProfileOpen(true),
    },
    ...(hasMemberRole && memberId
      ? [
          {
            key: "member-page",
            icon: <MemberPageIcon />,
            label: t("profile.my_member_page"),
            onClick: () => navigate(`/members/members/${memberId}`),
          },
        ]
      : []),
    {
      key: "logout",
      icon: <LogoutIcon />,
      label: t("common.logout"),
      onClick: logout,
      danger: true,
    },
  ];

  return isAuthenticated ? (
    <>
      <Dropdown menu={{ items }} placement="bottomRight" trigger={["click"]}>
        <Button
          className="login-button"
          style={
            isMobile
              ? { width: "32px", height: "32px", padding: 0 }
              : { width: "auto", minWidth: "fit-content" }
          }
          icon={isMobile ? <UserIcon /> : undefined}
          aria-label={isMobile ? t("profile.menu_aria") : undefined}
        >
          {!isMobile && displayName}
        </Button>
      </Dropdown>
      <UserProfileModal
        open={profileOpen}
        onClose={() => setProfileOpen(false)}
      />
    </>
  ) : (
    <Button type="primary" onClick={() => navigate("/login")}>
      {t("common.login")}
    </Button>
  );
}
