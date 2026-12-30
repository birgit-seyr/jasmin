import { Button, Descriptions, Modal, Space } from "antd";
import type { FC, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { useDateFormat, useInvitationDisabledReason } from "@hooks/index";
import DisabledReasonTooltip from "@shared/ui/DisabledReasonTooltip";
import StatusTag from "@shared/ui/StatusTag";
import type { StatusTagState } from "@shared/ui/StatusTag";
import type {
  AccountStatus,
  LinkedUserInfo,
} from "@hooks/modals/useUserInfoModal";

interface UserRecord {
  linked_user_info?: LinkedUserInfo | null;
  company_name?: string;
  first_name?: string;
  last_name?: string;
  email?: string;
  last_login?: string;
  [key: string]: unknown;
}

interface UserInfoModalProps {
  open: boolean;
  onClose: () => void;
  record: UserRecord | null;
  /** Send a fresh invitation (no existing user account). */
  onSendInvitation?: (record: UserRecord) => void;
  /** Resend an invitation that's still pending. */
  onResendInvitation?: (record: UserRecord) => void;
  /** Why no invitation can be sent right now (onboarding mode, say). Disables
   *  the send and resend buttons and explains why on hover and to assistive
   *  technology. The modal adds a missing SMTP host of the tenant's own
   *  itself, since no invitation goes out without one. */
  invitationDisabledReason?: string | null;
  /** Activate a deactivated user. */
  onActivateUser?: (record: UserRecord) => void;
  /** Offer an invitation for a deactivated login instead of activating it:
   *  a rejected member comes back only by accepting a new invitation, while
   *  activating the login would leave them rejected. */
  invitesInactiveLogin?: boolean;
  /** Deactivate an active user. */
  onDeactivateUser?: (record: UserRecord) => void;
  /** More content below the account details, e.g. a feature's own actions
   *  for this person. */
  extra?: ReactNode;
}

const ACCOUNT_TAG_STATE: Record<AccountStatus | "no_user", StatusTagState> = {
  active: "success",
  pending_approval: "pending",
  pending_invitation: "pending",
  inactive: "neutral",
  no_user: "failed",
};

/** The label of the button that sends a new invitation, or null where none is
 *  offered: for no login, an expired invitation, or a deactivated login that
 *  comes back through an invitation. */
function newInvitationLabelKey(
  accountStatus: AccountStatus | "no_user",
  isInvitationExpired: boolean,
  invitesInactiveLogin: boolean,
): string | null {
  if (accountStatus === "no_user") return "users.send_invitation";
  if (accountStatus === "pending_invitation" && isInvitationExpired) {
    return "users.send_new_invitation";
  }
  if (accountStatus === "inactive" && invitesInactiveLogin) {
    return "users.send_invitation";
  }
  return null;
}

const UserInfoModal: FC<UserInfoModalProps> = ({
  open,
  onClose,
  record,
  onSendInvitation,
  onResendInvitation,
  invitationDisabledReason = null,
  onActivateUser,
  invitesInactiveLogin = false,
  onDeactivateUser,
  extra,
}) => {
  const { t } = useTranslation();
  const { formatDateWithFallback } = useDateFormat();
  const disabledReason = useInvitationDisabledReason(invitationDisabledReason);

  if (!record) return null;

  const linkedUser = record.linked_user_info;

  const accountStatus: AccountStatus | "no_user" =
    linkedUser?.account_status ?? "no_user";

  const isInvitationExpired = !!linkedUser?.is_invitation_expired;
  const newInvitationKey = newInvitationLabelKey(
    accountStatus,
    isInvitationExpired,
    invitesInactiveLogin,
  );
  const statusKey =
    accountStatus === "no_user" ? "status_no_user" : `status_${accountStatus}`;
  const descriptionKey = `${statusKey}_description`;

  // ---- Display fields ---------------------------------------------------
  const firstName = linkedUser?.first_name || record.first_name || "";
  const lastName = linkedUser?.last_name || record.last_name || "";
  const email = linkedUser?.email || record.email || "";
  const lastLogin = linkedUser?.last_login || record.last_login || null;
  const activatedAt = linkedUser?.activated_at || null;
  const inactivatedAt = linkedUser?.inactivated_at || null;
  const invitationExpiresAt = linkedUser?.invitation_expires_at || null;

  const handleSendInvitation = () => onSendInvitation?.(record);
  const handleResendInvitation = () => onResendInvitation?.(record);
  const handleActivate = () => onActivateUser?.(record);
  const handleDeactivate = () => onDeactivateUser?.(record);
  return (
    <Modal
      title={t("members.user_info_modal_title")}
      open={open}
      onCancel={onClose}
      footer={null}
      width={700}
    >
      <Descriptions column={1} bordered>
        {record.company_name ? (
          <Descriptions.Item label={t("resellers.company_name")}>
            {record.company_name}
          </Descriptions.Item>
        ) : null}
        <Descriptions.Item label={t("resellers.first_name")}>
          {firstName || "—"}
        </Descriptions.Item>
        <Descriptions.Item label={t("resellers.last_name")}>
          {lastName || "—"}
        </Descriptions.Item>
        <Descriptions.Item label={t("resellers.email")}>
          {email || "—"}
        </Descriptions.Item>
        <Descriptions.Item label={t("members.user_status")}>
          <StatusTag state={ACCOUNT_TAG_STATE[accountStatus]}>
            {t(`users.${statusKey}`)}
          </StatusTag>
          <div className="mt-8 text-12 color-text-secondary">
            {t(`users.${descriptionKey}`)}
          </div>
        </Descriptions.Item>
        {accountStatus === "pending_invitation" && invitationExpiresAt ? (
          <Descriptions.Item label={t("users.invitation_expires")}>
            {formatDateWithFallback(invitationExpiresAt)}
            {isInvitationExpired && (
              <StatusTag state="failed" className="ml-8">
                {t("users.invitation_expired")}
              </StatusTag>
            )}
          </Descriptions.Item>
        ) : null}
        {activatedAt ? (
          <Descriptions.Item label={t("users.active_since")}>
            {formatDateWithFallback(activatedAt)}
          </Descriptions.Item>
        ) : null}
        {accountStatus === "inactive" && inactivatedAt ? (
          <Descriptions.Item label={t("users.inactivated_at")}>
            {formatDateWithFallback(inactivatedAt)}
          </Descriptions.Item>
        ) : null}
        {accountStatus === "active" && lastLogin ? (
          <Descriptions.Item label={t("users.last_login")}>
            {formatDateWithFallback(lastLogin)}
          </Descriptions.Item>
        ) : null}
        {accountStatus === "active" && !lastLogin ? (
          <Descriptions.Item label={t("users.last_login")}>
            <span className="color-text-tertiary text-italic">
              {t("users.never")}
            </span>
          </Descriptions.Item>
        ) : null}
      </Descriptions>

      <div className="mt-16 text-right">
        <Space>
          {accountStatus === "pending_invitation" && onResendInvitation && (
            <DisabledReasonTooltip reason={disabledReason}>
              {(reasonId) => (
                <Button
                  type={isInvitationExpired ? "default" : "primary"}
                  disabled={isInvitationExpired || !!disabledReason}
                  onClick={handleResendInvitation}
                  aria-describedby={reasonId}
                >
                  {t("users.resend_invitation")}
                </Button>
              )}
            </DisabledReasonTooltip>
          )}
          {newInvitationKey && onSendInvitation && (
            <DisabledReasonTooltip reason={disabledReason}>
              {(reasonId) => (
                <Button
                  type="primary"
                  onClick={handleSendInvitation}
                  disabled={!!disabledReason}
                  aria-describedby={reasonId}
                >
                  {t(newInvitationKey)}
                </Button>
              )}
            </DisabledReasonTooltip>
          )}
          {accountStatus === "active" && onDeactivateUser && (
            <Button danger onClick={handleDeactivate}>
              {t("users.deactivate")}
            </Button>
          )}
          {accountStatus === "inactive" && !invitesInactiveLogin && onActivateUser && (
            <Button type="primary" onClick={handleActivate}>
              {t("users.activate")}
            </Button>
          )}
        </Space>
      </div>
      {extra}
    </Modal>
  );
};

export default UserInfoModal;
