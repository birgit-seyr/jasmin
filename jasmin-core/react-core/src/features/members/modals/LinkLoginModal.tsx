import { Modal, Typography } from "antd";
import { useTranslation } from "react-i18next";

import { useCommissioningMembersLinkLoginCreate } from "@shared/api/generated/commissioning/commissioning";
import { notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import type { MemberRecord } from "@features/members/pages/types";

const { Paragraph } = Typography;

interface LinkLoginModalProps {
  member: MemberRecord;
  onClose: () => void;
  onLinked: () => void;
}

/**
 * Link a member to the login that already has its email address. The server
 * decides who may: a staff or customer login needs an admin with step-up.
 */
export default function LinkLoginModal({
  member,
  onClose,
  onLinked,
}: LinkLoginModalProps) {
  const { t } = useTranslation();
  const linkMutation = useCommissioningMembersLinkLoginCreate({
    mutation: {
      meta: { silent: true },
      onSuccess: () => {
        notify.success(t("members.login_linked"));
        onLinked();
      },
      onError: (error) =>
        notify.error(getErrorMessage(error, t("members.link_login_failed"))),
    },
  });

  return (
    <Modal
      open
      title={t("members.link_login_title")}
      okText={t("members.link_login")}
      confirmLoading={linkMutation.isPending}
      // Closing hangs on this call: after a cancel, a late answer must not close
      // the dialog opened for another member since.
      onOk={() =>
        linkMutation.mutate({ id: String(member.id) }, { onSuccess: onClose })
      }
      onCancel={onClose}
    >
      <Paragraph>
        {t("members.link_login_intro", { email: member.email })}
      </Paragraph>
      <Paragraph>{t("members.link_login_admin_only")}</Paragraph>
    </Modal>
  );
}
