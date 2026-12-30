import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { LinkedUserInfo } from "@hooks/modals/useUserInfoModal";
import { commissioningMembersSendInvitationCreate } from "@shared/api/generated/commissioning/commissioning";
import { ROLES } from "@shared/auth/roles";
import { InviteUserModal } from "@shared/modals";
import { getErrorCode } from "@shared/utils/apiError";
import type { MemberRecord } from "@features/members/pages/types";

import LinkLoginModal from "./LinkLoginModal";

interface MemberInvitationModalProps {
  /** The member to invite; the dialog is open while one is set. */
  member: MemberRecord | null;
  onClose: () => void;
  /** Called once the invitation is sent or the existing login is linked. */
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
 * Whether the invitation was refused over a login that can be linked instead.
 * A member with a login of its own can't take over another one, and a rejected
 * member is linked only once the application is re-opened.
 */
function canLinkLoginInstead(member: MemberRecord, error: unknown): boolean {
  return (
    getErrorCode(error) === "member.email_held_by_non_member_login" &&
    !member.linked_user_info &&
    !member.admin_rejected_at
  );
}

/**
 * Send (or re-send) a member's invitation. Name and address are shown, not
 * typed: the server takes them from the member and its login. Where the
 * address already has a login without a member, linking that one is offered.
 */
export default function MemberInvitationModal({
  member,
  onClose,
  onSent,
}: MemberInvitationModalProps) {
  const { t } = useTranslation();
  // Kept by id: a refusal that arrives after the dialog was closed must not
  // offer the link for the member it is opened with next.
  const [linkOfferedFor, setLinkOfferedFor] = useState<string | null>(null);
  const offersLink = member !== null && String(member.id) === linkOfferedFor;

  const close = () => {
    setLinkOfferedFor(null);
    onClose();
  };

  const sendInvitation = async () => {
    try {
      // No request body: the server takes everything from the member row.
      const sent = await commissioningMembersSendInvitationCreate(
        String(member?.id ?? "0"),
      );
      const login = sent.linked_user_info as LinkedUserInfo | null;
      return { email: login?.email };
    } catch (error) {
      if (member && canLinkLoginInstead(member, error)) {
        setLinkOfferedFor(String(member.id));
      }
      // The invitation dialog shows the server's reason.
      throw error;
    }
  };

  return (
    <>
      <InviteUserModal
        open={member !== null && !offersLink}
        onClose={close}
        title={t("members.send_invitation")}
        okText={t("commissioning.send")}
        defaultRoles={[ROLES.MEMBER]}
        lockedRoles={[ROLES.MEMBER]}
        allowedRoles={[ROLES.MEMBER]}
        identityReadOnly
        submitFn={sendInvitation}
        initialValues={{
          first_name: member?.first_name ?? "",
          last_name: member?.last_name ?? "",
          email: invitationEmail(member),
        }}
        onCreated={onSent}
      />
      {offersLink && (
        <LinkLoginModal member={member} onClose={close} onLinked={onSent} />
      )}
    </>
  );
}
