import { Alert, Input, Modal, Space, Typography } from "antd";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { RejectIcon } from "@shared/icons";
import { ModalCancelSaveFooter } from "@shared/modals/shared";

const { Title, Paragraph } = Typography;

export interface AdminRejectionModalProps {
  isOpen: boolean;
  onClose: () => void;
  reason: string;
  onReasonChange: (value: string) => void;
  onReject: () => void;
  loading?: boolean;
  /** Modal title. */
  title: string;
  /** Heading line (the entity name) shown above the warning. */
  heading: ReactNode;
  /** Warning Alert copy. */
  warningTitle: string;
  warningBody: string;
  /** Reason textarea placeholder. */
  reasonPlaceholder: string;
  /** Label above the reason textarea. Defaults to saying the reason is sent to
   *  the applicant. */
  reasonLabel?: string;
}

/**
 * Generic "admin rejects an application with a reason" modal — the shared
 * structure behind the subscription (Abo) and member-application reject
 * flows, mirroring the AdminConfirmation side. The entity-specific copy
 * (title, heading, warning, placeholder) is supplied by the thin
 * per-feature wrappers (``RejectSubscriptionModal`` / ``RejectMemberModal``); the
 * Modal / footer / Alert / reason-textarea layout lives here once so
 * future changes (char limit, accessibility, validation) are made in a
 * single place.
 */
export default function AdminRejectionModal({
  isOpen,
  onClose,
  reason,
  onReasonChange,
  onReject,
  loading = false,
  title,
  heading,
  warningTitle,
  warningBody,
  reasonPlaceholder,
  reasonLabel,
}: AdminRejectionModalProps) {
  const { t } = useTranslation();

  return (
    <Modal
      title={title}
      open={isOpen}
      onCancel={onClose}
      footer={
        <ModalCancelSaveFooter
          onCancel={onClose}
          onPrimary={onReject}
          loading={loading}
          primaryDanger
          primaryIcon={<RejectIcon />}
          primaryLabel={t("members.reject_member")}
        />
      }
      width={560}
      destroyOnHidden
    >
      <Space orientation="vertical" size="medium" className="w-full">
        <Title level={5} className="m-0">
          {heading}
        </Title>

        <Alert
          type="warning"
          showIcon
          title={warningTitle}
          description={warningBody}
        />

        <div>
          <Paragraph className="mb-4">
            {reasonLabel ?? t("members.reject_reason_label")}
          </Paragraph>
          <Input.TextArea
            value={reason}
            onChange={(e) => onReasonChange(e.target.value)}
            rows={4}
            maxLength={1000}
            showCount
            placeholder={reasonPlaceholder}
            disabled={loading}
          />
        </div>
      </Space>
    </Modal>
  );
}
