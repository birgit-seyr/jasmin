import { useTranslation } from "react-i18next";

import type { LinkedUserInfo } from "@hooks/modals/useUserInfoModal";
import { commissioningMembersSendInvitationCreate } from "@shared/api/generated/commissioning/commissioning";
import { ROLES } from "@shared/auth/roles";
import { InviteUserModal } from "@shared/modals";
import type { MemberRecord } from "@features/members/pages/types";

interface MemberInvitationModalProps {
  /** The member to invite; the dialog is open while one is set. */
  member: MemberRecord | null;
  onClose: () => void;
  /** Called once the invitation is sent. */
  onSent: () => void;
}

/**
 * The address a member's invitation goes to: a login that was active once
 * keeps its own address, whatever the member row says.
 */
function invitationEmail(member: MemberRecord | null): string {
  const login = member?.linked_user_info;
  if (login?.activated_at && login.email) return login.email;
  return member?.email ?? "";
}

/**
 * Send (or re-send) a member's invitation. Name and address are shown, not
 * typed: the server takes them from the member and its login.
 */
export default function MemberInvitationModal({
  member,
  onClose,
  onSent,
}: MemberInvitationModalProps) {
  const { t } = useTranslation();

  return (
    <InviteUserModal
      open={member !== null}
      onClose={onClose}
      title={t("members.send_invitation")}
      okText={t("commissioning.send")}
      defaultRoles={[ROLES.MEMBER]}
      lockedRoles={[ROLES.MEMBER]}
      allowedRoles={[ROLES.MEMBER]}
      identityReadOnly
      submitFn={async () => {
        // No request body: the server takes everything from the member row.
        const sent = await commissioningMembersSendInvitationCreate(
          String(member?.id ?? "0"),
        );
        const login = sent.linked_user_info as LinkedUserInfo | null;
        return { email: login?.email };
      }}
      initialValues={{
        first_name: member?.first_name ?? "",
        last_name: member?.last_name ?? "",
        email: invitationEmail(member),
      }}
      onCreated={onSent}
    />
  );
}
