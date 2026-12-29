import { Badge, Button, Popconfirm, Space, Typography } from "antd";
import type { TFunction } from "i18next";
import { useQueryClient } from "@tanstack/react-query";
import { memo, useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { ROLES, type Role } from "@shared/auth/roles";
import { RoleTags } from "@shared/auth";
import { AddIcon, EditIcon, SendIcon } from "@shared/icons";
import { InviteUserModal } from '@shared/modals';
import { EditUserRolesModal } from '@features/configuration/modals';
import { EditableTable, READ_ONLY_PERMISSION } from "@shared/tables";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  DisabledReasonTooltip,
  ExplainerText,
  PastWarningMessage,
  PageHeader,
  ToolTipIcon,
} from "@shared/ui";
import { getErrorMessage } from "@shared/utils/apiError";
import {
  useDateFormat,
  useOnboardingMode,
  useTenant,
  useTenantSmtpConfigured,
} from "@hooks/index";
import {
  authAdminUsersCancelInvitationCreate,
  authAdminUsersPartialUpdate,
  authAdminUsersResendInvitationCreate,
  authAdminUsersResetTwoFactorCreate,
  getAuthAdminUsersListQueryKey,
  useAuthAdminUsersList,
} from "@shared/api/generated/auth/auth";
import type { AdminUserListRow } from "@shared/api/generated/models";
import { useAuth } from "@shared/contexts/AuthContext";
import { notify } from "@shared/utils";

const { Text } = Typography;

type UserRow = Omit<AdminUserListRow, "account_status"> &
  TableRecord & {
    account_status:
      | "active"
      | "pending_approval"
      | "pending_invitation"
      | "inactive";
  };

const STAFF_ROLES: Role[] = [
  ROLES.ADMIN,
  ROLES.MANAGEMENT,
  ROLES.OFFICE,
  ROLES.STAFF,
  ROLES.GARDENER,
];

/** A member's portal login: the member role and no internal or customer role.
 *  Matches ``is_member_portal_login`` in ``apps/authz/roles.py``. */
function isMemberPortalLogin(roles: readonly string[] | null | undefined) {
  const own = roles ?? [];
  return (
    own.includes(ROLES.MEMBER) &&
    !own.some((r) => (STAFF_ROLES as string[]).includes(r)) &&
    !own.includes(ROLES.CUSTOMER)
  );
}

const STATUS_BADGE_COLOR: Record<UserRow["account_status"], string> = {
  active: "success",
  pending_approval: "warning",
  pending_invitation: "processing",
  inactive: "default",
};

// The members list's own words and colours for a member's confirmation.
const MEMBERSHIP_BADGE: Record<
  NonNullable<UserRow["membership_status"]>,
  { color: "success" | "warning" | "error"; labelKey: string }
> = {
  confirmed: { color: "success", labelKey: "members.admin_confirmed" },
  pending: { color: "warning", labelKey: "members.admin_pending" },
  rejected: { color: "error", labelKey: "members.admin_rejected" },
};

/**
 * Where the approval of a login's member stands. The login's status says
 * whether the person can sign in; this says whether the member's own pages
 * open afterwards. Empty for a login without a member.
 */
function membershipColumn(
  t: TFunction,
  membersListOpen: boolean,
): EditableColumnConfig<TableRecord> {
  return {
    title: <>{t("users.membership")}</>,
    dataIndex: "membership_status",
    key: "membership_status",
    inputType: "text",
    width: "13em",
    sortable: true,
    readOnly: true,
    render: (s: unknown) => {
      const status = s as UserRow["membership_status"];
      if (!status) return null;
      const { color, labelKey } = MEMBERSHIP_BADGE[status];
      const badge = <Badge status={color} text={t(labelKey)} />;
      return (
        <>
          {status === "pending" && membersListOpen ? (
            // Opens the members list on the members awaiting approval, where
            // the office approves or rejects them.
            <Link to="/members/members?attention=members">{badge}</Link>
          ) : (
            badge
          )}
          <ToolTipIcon title={t(`users.membership_${status}_description`)} />
        </>
      );
    },
  };
}

// Display order for the status sorter: pending items first (need
// attention), then active, then inactive (no work needed).
const STATUS_SORT_ORDER: Record<UserRow["account_status"], number> = {
  pending_approval: 0,
  pending_invitation: 1,
  active: 2,
  inactive: 3,
};


interface UsersSectionProps {
  titleKey: string;
  rows: UserRow[];
  columns: EditableColumnConfig<TableRecord>[];
  loading: boolean;
}

// Each section is memoized so the parent re-rendering (e.g. resendingId
// flips, modals open/close) doesn't force all three EditableTables to
// re-render. Each section only re-renders when its own rows / columns /
// loading change.
const UsersSection = memo(function UsersSection({
  titleKey,
  rows,
  columns,
  loading,
}: UsersSectionProps) {
  const { t } = useTranslation();
  // UserRow already intersects TableRecord, so this is a plain widening.
  const data = useMemo<TableRecord[]>(() => rows, [rows]);
  return (
    <div className="users-section">
      <h4>
        {t(titleKey)} ({rows.length})
      </h4>
      <EditableTable
        columns={columns}
        initialData={data}
        loading={loading}
        permissions={READ_ONLY_PERMISSION}
        pagination={true}
        showSearchBar={true}
      />
    </div>
  );
});

export default function ConfigurationUsers() {
  const { t } = useTranslation();
  const { formatDate } = useDateFormat();

  const queryClient = useQueryClient();
  const { user: currentUser } = useAuth();
  const [createOpen, setCreateOpen] = useState(false);

  const [resendingId, setResendingId] = useState<string | null>(null);
  const [cancellingId, setCancellingId] = useState<string | null>(null);
  const [resettingId, setResettingId] = useState<string | null>(null);
  // A member's portal invitation is not re-sent while onboarding mode is on.
  const onboardingMode = useOnboardingMode();

  const [roleEditUser, setRoleEditUser] = useState<UserRow | null>(null);

  // Inviting a user sends an invitation email, which the backend refuses while
  // the tenant has no SMTP host of its own — so gate the invite and resend
  // buttons on it and explain why. ``undefined`` while the settings load.
  const smtpConfigured = useTenantSmtpConfigured();

  // A farm on imported share amounts has no members list to link to.
  const { getSetting } = useTenant();
  const membersListOpen = !getSetting("uploads_weekly_share_amount", false);

  // React Query — failures route through the global queryCache.onError
  // toast. Writes call `fetchUsers()` to invalidate and refetch.
  const { data: rawUsers, isFetching: loading } = useAuthAdminUsersList();
  const users = useMemo<UserRow[]>(
    () => (rawUsers ?? []) as UserRow[],
    [rawUsers],
  );
  const fetchUsers = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getAuthAdminUsersListQueryKey(),
    });
  }, [queryClient]);

  // ---- Resend invitation -----------------------------------------------
  const handleResend = useCallback(async (userId: string) => {
    setResendingId(userId);
    try {
      await authAdminUsersResendInvitationCreate(userId);
      notify.success(t("users.invitation_resent"));
      fetchUsers();
    } catch (error) {
      notify.error(getErrorMessage(error, t("users.resend_failed")));
    } finally {
      setResendingId(null);
    }
  }, [t, fetchUsers]);

  // ---- Cancel invitation ------------------------------------------------
  // Revokes the emailed link; the account stays and a resend undoes it.
  const handleCancelInvitation = useCallback(async (userId: string) => {
    setCancellingId(userId);
    try {
      await authAdminUsersCancelInvitationCreate(userId);
      notify.success(t("users.invitation_cancelled"));
      fetchUsers();
    } catch (error) {
      notify.error(getErrorMessage(error, t("users.cancel_invitation_failed")));
    } finally {
      setCancellingId(null);
    }
  }, [t, fetchUsers]);

  // ---- Reset two-factor auth --------------------------------------------
  // For a user who lost the authenticator and the recovery codes.
  const handleResetTwoFactor = useCallback(async (userId: string) => {
    setResettingId(userId);
    try {
      await authAdminUsersResetTwoFactorCreate(userId);
      notify.success(t("users.two_factor_reset_done"));
      fetchUsers();
    } catch (error) {
      notify.error(getErrorMessage(error, t("users.two_factor_reset_failed")));
    } finally {
      setResettingId(null);
    }
  }, [t, fetchUsers]);

  // ---- Toggle active/inactive -------------------------------------------
  const handleToggleActive = useCallback(async (u: UserRow) => {
    const next = u.account_status === "active" ? "inactive" : "active";
    try {
      await authAdminUsersPartialUpdate(u.id, { account_status: next });
      notify.success(
        next === "inactive"
          ? t("users.deactivated")
          : t("users.activated"),
      );
      fetchUsers();
    } catch (err: unknown) {
      notify.error(
        getErrorMessage(
          err,
          t("users.toggle_active_failed"),
        ),
      );
    }
  }, [t, fetchUsers]);

  // ---- Splitting users into three buckets ------------------------------
  const { staffUsers, customerUsers, memberOnlyUsers } = useMemo(() => {
    const staff: UserRow[] = [];
    const customers: UserRow[] = [];
    const memberOnly: UserRow[] = [];
    for (const u of users) {
      const { roles } = u;
      const isStaff = roles.some((r) => (STAFF_ROLES as string[]).includes(r));
      const isCustomer = roles.includes(ROLES.CUSTOMER);

      if (isStaff) staff.push(u);
      if (isCustomer) customers.push(u);
      if (isMemberPortalLogin(roles)) memberOnly.push(u);
    }
    // Sort each bucket so rows that need attention (pending) come first
    // and active/inactive rows (no work needed) come last. Within the same
    // status, sort alphabetically by last name.
    const sortByStatusThenName = (a: UserRow, b: UserRow) => {
      const diff =
        (STATUS_SORT_ORDER[a.account_status] ?? 99) -
        (STATUS_SORT_ORDER[b.account_status] ?? 99);
      if (diff !== 0) return diff;
      const na = `${a.last_name} ${a.first_name}`.trim().toLocaleLowerCase();
      const nb = `${b.last_name} ${b.first_name}`.trim().toLocaleLowerCase();
      return na.localeCompare(nb);
    };
    staff.sort(sortByStatusThenName);
    customers.sort(sortByStatusThenName);
    memberOnly.sort(sortByStatusThenName);
    return {
      staffUsers: staff,
      customerUsers: customers,
      memberOnlyUsers: memberOnly,
    };
  }, [users]);

  // ---- Shared columns ---------------------------------------------------
  const buildColumns = useCallback(
    (): EditableColumnConfig<TableRecord>[] => [
      {
        title: <>{t("users.name")}</>,
        dataIndex: "name",
        key: "name",
        inputType: "text",
        width: "16em",
        readOnly: true,
        render: (_: unknown, record: TableRecord) => {
          const u = record as UserRow;
          const name = `${u.first_name} ${u.last_name}`.trim();
          return name || "—";
        },
      },
      {
        title: <>{t("users.email")}</>,
        dataIndex: "email",
        key: "email",
        width: "15em",
        readOnly: true,
      },
      {
        title: <>{t("users.status")}</>,
        dataIndex: "account_status",
        key: "account_status",
        inputType: "text",
        width: "12em",
        sortable: true,
        readOnly: true,

        render: (s: unknown) => {
          const status = s as UserRow["account_status"];
          const color = STATUS_BADGE_COLOR[status] ?? "default";
          const label = t(`users.status_${status}`);
          return (
            <>
              <Badge status={color as never} text={label} />
              <ToolTipIcon title={t(`users.status_${status}_description`)} />
            </>
          );
        },
      },
      membershipColumn(t, membersListOpen),
      {
        title: <>{t("users.roles")}</>,
        dataIndex: "roles",
        key: "roles",
        width: "20em",
        readOnly: true,
        render: (_: unknown, record: TableRecord) => {
          const u = record as UserRow;
          return (
            <Space size={4} wrap>
              <Button
                type="primary"
                size="small"
                icon={<EditIcon />}
                aria-label={t("users.edit_roles")}
                onClick={() => setRoleEditUser(u)}
              />
              <RoleTags roles={u.roles} />
            </Space>
          );
        },
      },
      {
        title: <>{t("users.active_since")}</>,
        dataIndex: "activated_at",
        key: "activated_at",
        width: "8em",
        readOnly: true,
        sortable: true,
        sorter: (a: TableRecord, b: TableRecord) => {
          const va = (a as UserRow).activated_at;
          const vb = (b as UserRow).activated_at;
          if (!va && !vb) return 0;
          if (!va) return 1;
          if (!vb) return -1;
          return new Date(va).getTime() - new Date(vb).getTime();
        },
        render: (v: unknown) =>
          v ? formatDate(v as string) : <Text type="secondary">—</Text>,
      },
      {
        title: <>{t("users.last_login")}</>,
        dataIndex: "last_login",
        key: "last_login",
        width: "8em",
        readOnly: true,
        sortable: true,
        sorter: (a: TableRecord, b: TableRecord) => {
          const va = (a as UserRow).last_login;
          const vb = (b as UserRow).last_login;
          if (!va && !vb) return 0;
          if (!va) return 1;
          if (!vb) return -1;
          return new Date(va).getTime() - new Date(vb).getTime();
        },
        render: (v: unknown) =>
          v ? (
            formatDate(v as string)
          ) : (
            <Text type="secondary">{t("users.never")}</Text>
          ),
      },
      {
        title: <>{t("users.inactivated_at")}</>,
        dataIndex: "inactivated_at",
        key: "inactivated_at",
        width: "8em",
        readOnly: true,
        sortable: true,
        sorter: (a: TableRecord, b: TableRecord) => {
          const va = (a as UserRow).inactivated_at;
          const vb = (b as UserRow).inactivated_at;
          if (!va && !vb) return 0;
          if (!va) return 1;
          if (!vb) return -1;
          return new Date(va).getTime() - new Date(vb).getTime();
        },
        render: (v: unknown, record: TableRecord) => {
          const u = record as UserRow;
          if (u.account_status !== "inactive")
            return <Text type="secondary">—</Text>;
          return v ? formatDate(v as string) : <Text type="secondary">—</Text>;
        },
      },
      {
        title: <>{t("users.actions")}</>,
        dataIndex: "_actions",
        key: "_actions",
        width: "14em",
        readOnly: true,
        render: (_: unknown, record: TableRecord) => {
          const u = record as UserRow;
          const isPendingInvite = u.account_status === "pending_invitation";
          const isActive = u.account_status === "active";
          const isInactive = u.account_status === "inactive";
          const invitationExpired =
            !!u.invitation_expires_at &&
            new Date(u.invitation_expires_at).getTime() < Date.now();
          const expiryDate = u.invitation_expires_at
            ? formatDate(u.invitation_expires_at)
            : null;
          const resendDisabledReason =
            onboardingMode && isMemberPortalLogin(u.roles)
              ? t("onboarding.mode.invitation_disabled")
              : smtpConfigured === false
                ? t("users.smtp_missing_reason")
                : null;
          return (
            <Space size={4} wrap>
              {isPendingInvite &&
                (expiryDate
                  ? `${t("users.invitation_expires_on")} ${expiryDate}`
                  : t("users.no_open_invitation"))}
              {isPendingInvite && (
                <DisabledReasonTooltip reason={resendDisabledReason}>
                  {(reasonId) => (
                    <Button
                      size="small"
                      icon={<SendIcon />}
                      loading={resendingId === u.id}
                      disabled={invitationExpired || !!resendDisabledReason}
                      aria-describedby={reasonId}
                      onClick={() => handleResend(u.id)}
                    >
                      {t("users.resend_invitation")}
                    </Button>
                  )}
                </DisabledReasonTooltip>
              )}
              {isPendingInvite && expiryDate && !invitationExpired && (
                <Popconfirm
                  title={t("users.cancel_invitation_confirm")}
                  okText={t("users.cancel_invitation")}
                  okButtonProps={{ danger: true }}
                  cancelText={t("common.cancel")}
                  onConfirm={() => handleCancelInvitation(u.id)}
                >
                  <Button size="small" danger loading={cancellingId === u.id}>
                    {t("users.cancel_invitation")}
                  </Button>
                </Popconfirm>
              )}
              {(isActive || isInactive) && (
                <Button
                  size="small"
                  danger={isActive}
                  onClick={() => handleToggleActive(u)}
                >
                  {isActive
                    ? t("users.deactivate")
                    : t("users.activate")}
                </Button>
              )}
              {u.has_two_factor && u.id !== currentUser?.id && (
                <Popconfirm
                  title={t("users.reset_two_factor_confirm")}
                  okText={t("users.reset_two_factor")}
                  okButtonProps={{ danger: true }}
                  cancelText={t("common.cancel")}
                  onConfirm={() => handleResetTwoFactor(u.id)}
                >
                  <Button size="small" loading={resettingId === u.id}>
                    {t("users.reset_two_factor")}
                  </Button>
                </Popconfirm>
              )}
            </Space>
          );
        },
      },
    ],
    [
      t,
      formatDate,
      resendingId,
      cancellingId,
      resettingId,
      currentUser?.id,
      onboardingMode,
      smtpConfigured,
      membersListOpen,
      handleResend,
      handleCancelInvitation,
      handleResetTwoFactor,
      handleToggleActive,
    ],
  );

  const columns = useMemo(() => buildColumns(), [buildColumns]);

  return (
    <div>
      <PageHeader title={t("users.title")} />
      <div className="mt-2em mb-2em">
        {smtpConfigured === false && (
          <PastWarningMessage width="100%" className="mb-1em">
            {t("users.smtp_missing_warning")}{" "}
            <Link to="/configuration/email">
              {t("users.smtp_missing_link")}
            </Link>
          </PastWarningMessage>
        )}
        <Button
          type="primary"
          icon={<AddIcon />}
          disabled={!smtpConfigured}
          onClick={() => setCreateOpen(true)}
        >
          {t("users.invite_user")}
        </Button>
      </div>

      <UsersSection
        titleKey="users.section_staff"
        rows={staffUsers}
        columns={columns}
        loading={loading}
      />
      <UsersSection
        titleKey="users.section_customers"
        rows={customerUsers}
        columns={columns}
        loading={loading}
      />
      <UsersSection
        titleKey="users.section_members_only"
        rows={memberOnlyUsers}
        columns={columns}
        loading={loading}
      />

      <ExplainerText title={t("common.info")}>
        {t("explainers.users")}
      </ExplainerText>

      <InviteUserModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={() => fetchUsers()}
        defaultRoles={[ROLES.STAFF]}
        disallowedRoles={[ROLES.MEMBER]}
      />

      <EditUserRolesModal
        user={roleEditUser}
        onClose={() => setRoleEditUser(null)}
        onSaved={fetchUsers}
      />
    </div>
  );
}
