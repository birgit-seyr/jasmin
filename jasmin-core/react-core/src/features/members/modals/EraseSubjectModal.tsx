import { useQueryClient } from "@tanstack/react-query";
import { Alert, Modal, Select, Typography } from "antd";
import type { TFunction } from "i18next";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import {
  getGdprAdminDecidedDeletionsListQueryKey,
  getGdprAdminPendingDeletionsRetrieveQueryKey,
  useGdprAdminMembersEraseCreate,
  useGdprAdminResellersEraseCreate,
  useGdprAdminUsersEraseCreate,
} from "@shared/api/generated/gdpr/gdpr";
import { ChannelEnum } from "@shared/api/generated/models";
import type { RetentionBlocker } from "@shared/api/generated/models";
import { notify } from "@shared/utils";
import {
  getErrorCode,
  getErrorDetails,
  getErrorMessage,
} from "@shared/utils/apiError";

import type { GdprSubject } from "../components/GdprSubjectActions";
import { retentionBlockerText } from "../utils/retentionBlockers";

const { Paragraph, Text } = Typography;

interface EraseSubjectModalProps {
  open: boolean;
  subject: GdprSubject;
  onClose: () => void;
  onErased?: () => void;
}

/**
 * Erase a member's, reseller's or login's personal data on their request,
 * recording how they asked. When obligations the law makes us keep the data
 * for still block it, the modal lists them: the request then waits in the
 * deletion inbox until they are settled.
 */
export default function EraseSubjectModal({
  open,
  subject,
  onClose,
  onErased,
}: EraseSubjectModalProps) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [channel, setChannel] = useState<ChannelEnum | undefined>();
  const [blockers, setBlockers] = useState<string[] | null>(null);
  // Erased, but a delivery station still runs on the contact data: the modal
  // stays open to say so.
  const [contactKept, setContactKept] = useState(false);
  const eraseMember = useGdprAdminMembersEraseCreate({
    mutation: { meta: { silent: true } },
  });
  const eraseReseller = useGdprAdminResellersEraseCreate({
    mutation: { meta: { silent: true } },
  });
  const eraseUser = useGdprAdminUsersEraseCreate({
    mutation: { meta: { silent: true } },
  });
  const erasing =
    eraseMember.isPending || eraseReseller.isPending || eraseUser.isPending;

  const erase = (data: { channel: ChannelEnum }) => {
    switch (subject.kind) {
      case "member":
        return eraseMember.mutateAsync({ memberId: subject.id, data });
      case "reseller":
        return eraseReseller.mutateAsync({ resellerId: subject.id, data });
      case "user":
        return eraseUser.mutateAsync({ userId: subject.id, data });
    }
  };

  const close = () => {
    setChannel(undefined);
    setBlockers(null);
    setContactKept(false);
    onClose();
  };
  const closeAfterErasing = () => {
    onErased?.();
    close();
  };

  const refreshInbox = () => {
    void queryClient.invalidateQueries({
      queryKey: getGdprAdminPendingDeletionsRetrieveQueryKey(),
    });
    void queryClient.invalidateQueries({
      queryKey: getGdprAdminDecidedDeletionsListQueryKey(),
    });
  };

  const handleErase = async () => {
    if (!channel) return;
    try {
      const erased = await erase({ channel });
      notify.success(t("gdpr.office_actions.erased"));
      refreshInbox();
      if (erased.contact_kept_for_station) setContactKept(true);
      else closeAfterErasing();
    } catch (error) {
      // A request that was filed before the erasure was refused now waits in
      // the inbox: with open obligations, for a farm's last admin, or for a
      // login whose role is above the caller's.
      refreshInbox();
      const blockerTexts = retentionBlockersOf(error, t);
      if (blockerTexts) {
        setBlockers(blockerTexts);
      } else {
        notify.error(getErrorMessage(error, t("common.action_failed")));
      }
    }
  };

  const decided = contactKept || !!blockers;
  const closeDecided = contactKept ? closeAfterErasing : close;

  return (
    <Modal
      open={open}
      title={t("gdpr.office_actions.erase_title")}
      onCancel={closeDecided}
      onOk={decided ? closeDecided : handleErase}
      okText={decided ? t("common.close") : t("gdpr.office_actions.erase_confirm")}
      okButtonProps={{ danger: !decided, disabled: !decided && !channel }}
      cancelButtonProps={{ hidden: decided }}
      confirmLoading={erasing}
      destroyOnHidden
    >
      {contactKept ? (
        <Alert
          type="info"
          showIcon
          title={t("gdpr.contact_kept_for_station")}
        />
      ) : blockers ? (
        <Alert
          type="warning"
          showIcon
          title={t("gdpr.office_actions.blocked_title")}
          description={
            <>
              <Paragraph>{t("gdpr.office_actions.blocked_intro")}</Paragraph>
              <ul>
                {blockers.map((blocker) => (
                  <li key={blocker}>{blocker}</li>
                ))}
              </ul>
            </>
          }
        />
      ) : (
        <>
          <Paragraph>{t("gdpr.office_actions.erase_intro")}</Paragraph>
          <label htmlFor="erase-subject-channel">
            <Text strong>{t("gdpr.office_actions.channel_label")}</Text>
          </label>
          <Select<ChannelEnum>
            id="erase-subject-channel"
            className="w-full"
            value={channel}
            onChange={setChannel}
            placeholder={t("gdpr.office_actions.channel_placeholder")}
            options={Object.values(ChannelEnum).map((value) => ({
              value,
              label: t(`gdpr.channel.${value}`),
            }))}
          />
        </>
      )}
    </Modal>
  );
}

/** What a ``gdpr.retention_active`` error says still blocks the erasure, one
 *  text each; ``null`` for any other error. An error without coded blockers
 *  gives its English reasons. */
function retentionBlockersOf(error: unknown, t: TFunction): string[] | null {
  const details = getErrorDetails(error);
  if (getErrorCode(error) !== "gdpr.retention_active" || !details) return null;
  if (Array.isArray(details.blocker_codes)) {
    return (details.blocker_codes as RetentionBlocker[]).map((blocker) =>
      retentionBlockerText(t, blocker),
    );
  }
  return Array.isArray(details.reasons) ? details.reasons.map(String) : null;
}
