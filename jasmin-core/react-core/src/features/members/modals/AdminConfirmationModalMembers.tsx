import type { FC } from "react";
import {
  Alert,
  Button,
  Modal,
  Checkbox,
  Typography,
  Descriptions,
  Tag,
} from "antd";
import { usePaperReceivedToggle } from "@hooks/usePaperReceivedToggle";
import { useTranslation } from "react-i18next";
import { useQueryClient } from "@tanstack/react-query";
import {
  getCommissioningMembersListQueryKey,
  useCommissioningMembersPartialUpdate,
  useCommissioningMembersReopenCreate,
} from "@shared/api/generated/commissioning/commissioning";
import type { AdminConfirmationRequest } from "@shared/api/generated/models";
import {
  adminConfirmationAuditItems,
  getAdminConfirmationStatus,
  ModalStatusBanner,
  adminConfirmationFooter,
} from "@shared/modals/shared";
import ModalCloseFooter from "@shared/modals/ModalCloseFooter";
import { useDateFormat, useTenant, useTimeFormat } from "@hooks/index";
import { UndoIcon } from "@shared/icons";
import { StatusTag } from "@shared/ui";
import { notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import { OnboardingConfirmationDateField } from "@features/members/components/OnboardingConfirmationDateField";
import { useOnboardingConfirmationDate } from "@features/members/hooks/useOnboardingConfirmationDate";
import type { MemberRecord } from "@features/members/pages/types";

const { Title } = Typography;

/** Warns before an approval that leaves the member without portal access:
 *  approving neither re-activates a deactivated login nor creates a missing
 *  one, while the approval email goes out to a member who has an address. */
function LoginHint({ member }: { member: MemberRecord }) {
  const { t } = useTranslation();
  const login = member.linked_user_info;
  let text: string | null = null;
  if (login?.account_status === "inactive") {
    text = member.email
      ? t("members.confirm_member_login_inactive")
      : t("members.confirm_member_login_inactive_no_email");
  } else if (!login && member.email) {
    text = t("members.confirm_member_no_login");
  }
  if (!text) return null;
  return <Alert type="warning" showIcon className="mb-20" title={text} />;
}

interface AdminConfirmationModalMembersProps {
  open: boolean;
  onClose: () => void;
  member: MemberRecord | null;
  /** Receives the confirm request body: ``confirmed_at`` while the tenant's
   *  onboarding mode is on, empty otherwise. */
  onConfirm?: (body: AdminConfirmationRequest) => void;
  /**
   * Closes this modal and opens the RejectMemberModal for the same member,
   * from the destructive "Reject" button next to "Confirm" in the footer of
   * a pending member.
   */
  onReject: () => void;
  /** Receives the member whose rejected application the office re-opened,
   *  pending again, so the modal can show it ready to confirm. */
  onReopened: (member: MemberRecord) => void;
  loading?: boolean;
}

export const AdminConfirmationModalMembers: FC<
  AdminConfirmationModalMembersProps
> = ({
  open,
  onClose,
  member,
  onConfirm,
  onReject,
  onReopened,
  loading = false,
}) => {
  const { t } = useTranslation();
  const { formatDateTime } = useTimeFormat();
  const { formatDateWithFallback } = useDateFormat();
  const queryClient = useQueryClient();
  const { getSetting } = useTenant();
  const requiresMembershipPaper = Boolean(
    getSetting("requires_paper_signature_for_membership", false),
  );

  // Office-only: tick once the signed paper membership declaration arrives
  // (stamps Member.membership_paper_received_at).
  const patchMember = useCommissioningMembersPartialUpdate({
    mutation: { meta: { silent: true } },
  });
  const { paperReceived, handlePaperToggle } = usePaperReceivedToggle({
    initialValue: Boolean(member?.membership_paper_received_at),
    id: member?.id ? String(member.id) : undefined,
    patch: (id, value) =>
      patchMember.mutateAsync({
        id,
        data: { membership_paper_received_at: value },
      }),
    onPatched: () =>
      void queryClient.invalidateQueries({
        queryKey: getCommissioningMembersListQueryKey(),
      }),
  });

  const reopenMutation = useCommissioningMembersReopenCreate({
    mutation: {
      meta: { silent: true },
      onSuccess: (reopened) => {
        notify.success(t("members.application_reopened"));
        void queryClient.invalidateQueries({
          queryKey: getCommissioningMembersListQueryKey(),
        });
        if (member) {
          onReopened({
            ...member,
            admin_rejected_at: reopened.admin_rejected_at,
            admin_rejection_reason: reopened.admin_rejection_reason,
            // Re-opening clears who rejected the application.
            admin_confirmed_by_name: undefined,
          });
        }
      },
      onError: (err) => notify.error(getErrorMessage(err, t("common.action_failed"))),
    },
  });

  // A departed member can be confirmed in onboarding mode, on a day up to
  // their exit date.
  const exitDate = member?.cancelled_at
    ? (member.cancelled_effective_at ?? null)
    : null;
  const { onboardingMode, confirmedOn, setConfirmedOn, confirmationBody } =
    useOnboardingConfirmationDate({
      recordId: member?.id != null ? String(member.id) : null,
      entryDate: member?.entry_date ?? null,
      exitDate,
    });

  if (!member) {
    return null;
  }

  const memberStatus = getAdminConfirmationStatus(member, t);
  const isRejected = !!member.admin_rejected_at;
  const isTerminal = member.admin_confirmed || isRejected;

  return (
    <Modal
      title={
        isRejected
          ? t("members.rejected_modal_title")
          : t("members.admin_confirmation_title")
      }
      open={open}
      onCancel={onClose}
      footer={
        isRejected
          ? [
              <ModalCloseFooter key="close" onClose={onClose} />,
              <Button
                key="reopen"
                icon={<UndoIcon />}
                loading={reopenMutation.isPending}
                onClick={() =>
                  reopenMutation.mutate({ id: String(member.id) })
                }
              >
                {t("members.reopen_application")}
              </Button>,
            ]
          : adminConfirmationFooter({
              isTerminal,
              onClose,
              onConfirm: onConfirm
                ? () => onConfirm(confirmationBody())
                : undefined,
              confirmLabel: t("members.confirm_member"),
              cancelLabel: t("common.cancel"),
              loading,
              onReject,
              rejectLabel: t("members.reject_member"),
            })
      }
      width={600}
      destroyOnHidden
    >
      <div className="admin-confirmation-body">
        <Title level={4} className="mb-24">
          # {member.member_number} - {member.first_name} {member.last_name}
        </Title>

        {isRejected && (
          <ModalStatusBanner
            kind="rejected"
            at={member.admin_rejected_at}
            reason={member.admin_rejection_reason}
          />
        )}
        {!isTerminal && !onboardingMode && (
          <>
            <p className="modal-intro">{t("members.confirm_member_intro")}</p>
            <LoginHint member={member} />
          </>
        )}

        <Descriptions
          column={1}
          bordered
          size="small"
          className="mb-20"
        >
          {member.is_trial && (
            <Descriptions.Item label={t("members.member_type")}>
              <Tag color="blue">{t("members.trial_member")}</Tag>
            </Descriptions.Item>
          )}
          <Descriptions.Item label={t("members.member_number_long")}>
            {member.member_number}
          </Descriptions.Item>
          <Descriptions.Item label={t("members.entry_date_long")}>
            {formatDateWithFallback(member.entry_date, "-")}
          </Descriptions.Item>

          {member.company_name && (
            <Descriptions.Item label={t("members.company_name")}>
              {member.company_name}
            </Descriptions.Item>
          )}

          {member.first_name && (
            <Descriptions.Item label={t("members.first_name")}>
              {member.first_name}
            </Descriptions.Item>
          )}

          {member.last_name && (
            <Descriptions.Item label={t("members.last_name")}>
              {member.last_name}
            </Descriptions.Item>
          )}
          {member.email && (
            <Descriptions.Item label={t("members.email")}>
              {member.email}
            </Descriptions.Item>
          )}

          <Descriptions.Item label={t("members.current_status")}>
            {memberStatus && (
              <StatusTag state={memberStatus.state}>
                {memberStatus.text}
              </StatusTag>
            )}
          </Descriptions.Item>
          {requiresMembershipPaper && (
            <Descriptions.Item label={t("members.membership_paper_label")}>
              <Checkbox
                checked={paperReceived}
                disabled={patchMember.isPending}
                onChange={(e) => handlePaperToggle(e.target.checked)}
              >
                {t("members.membership_paper_received")}
              </Checkbox>
            </Descriptions.Item>
          )}
          {adminConfirmationAuditItems(member, t, formatDateTime)}
        </Descriptions>
        {onboardingMode && !isTerminal && (
          <OnboardingConfirmationDateField
            value={confirmedOn}
            onChange={setConfirmedOn}
            exitDate={exitDate}
          />
        )}
      </div>
    </Modal>
  );
};

