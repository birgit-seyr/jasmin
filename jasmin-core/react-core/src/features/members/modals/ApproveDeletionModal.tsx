import { Alert, Modal, Typography } from "antd";
import { useTranslation } from "react-i18next";

import { useGdprAdminPendingDeletionsPreviewRetrieve } from "@shared/api/generated/gdpr/gdpr";
import type {
  AdminPendingDeletion,
  DeletionPreview,
} from "@shared/api/generated/models";

import { retentionBlockerText } from "../utils/retentionBlockers";
import { LoadingState } from "@shared/ui";
import { getErrorMessage } from "@shared/utils/apiError";

const { Paragraph, Text } = Typography;

// The preview names each record by its Django model label and each further
// deletion by a target; both are translated here. An unknown label shows as
// it is, an unknown target with the server's own description.
const MODEL_LABEL_KEYS: Record<string, string> = {
  "accounts.JasminUser": "gdpr.preview.model.user",
  "commissioning.Member": "gdpr.preview.model.member",
  "commissioning.Subscription": "gdpr.preview.model.subscription",
  "commissioning.CoopShare": "gdpr.preview.model.coop_share",
  "commissioning.MemberLoan": "gdpr.preview.model.member_loan",
  "commissioning.CoopShareTransfer": "gdpr.preview.model.coop_share_transfer",
  "commissioning.ShareDelivery": "gdpr.preview.model.share_delivery",
  "payments.BillingProfile": "gdpr.preview.model.billing_profile",
  "commissioning.ConsentRecord": "gdpr.preview.model.consent_record",
  "commissioning.Reseller": "gdpr.preview.model.reseller",
  "commissioning.ContactEntity": "gdpr.preview.model.contact",
  "commissioning.UserInvitation": "gdpr.preview.model.invitation",
  "notifications.EmailLog": "gdpr.preview.model.email_log",
  "commissioning.Order": "gdpr.preview.model.order",
  "commissioning.OrderContent": "gdpr.preview.model.order_content",
  "commissioning.CrateOrderContent": "gdpr.preview.model.crate_order_content",
  "commissioning.DeliveryNoteContent":
    "gdpr.preview.model.delivery_note_content",
  "commissioning.CrateDeliveryNoteContent":
    "gdpr.preview.model.crate_delivery_note_content",
  "commissioning.InvoiceReseller": "gdpr.preview.model.invoice",
  "commissioning.InvoiceResellerContent": "gdpr.preview.model.invoice_content",
  "commissioning.CrateContentInvoiceReseller":
    "gdpr.preview.model.crate_invoice_content",
  "commissioning.TheoreticalHarvest": "gdpr.preview.model.planned_harvest",
  "commissioning.TheoreticalPurchase": "gdpr.preview.model.planned_purchase",
  "commissioning.TheoreticalWashAmount": "gdpr.preview.model.planned_washing",
  "commissioning.TheoreticalCleanAmount": "gdpr.preview.model.planned_cleaning",
  "commissioning.AdditionalTheoreticalHarvest":
    "gdpr.preview.model.additional_harvest",
  "commissioning.AdditionalTheoreticalPurchase":
    "gdpr.preview.model.additional_purchase",
  "commissioning.AdditionalTheoreticalWashAmount":
    "gdpr.preview.model.additional_washing",
  "commissioning.AdditionalTheoreticalCleanAmount":
    "gdpr.preview.model.additional_cleaning",
  "commissioning.Harvest": "gdpr.preview.model.harvest",
  "commissioning.Purchase": "gdpr.preview.model.purchase",
  "commissioning.MovementShareArticle": "gdpr.preview.model.stock_movement",
};
const SIDE_CHANNEL_KEYS: Record<string, string> = {
  auditlog: "gdpr.preview.side_channel.auditlog",
  axes: "gdpr.preview.side_channel.axes",
  sepa_export: "gdpr.preview.side_channel.sepa_export",
  reseller_documents: "gdpr.preview.side_channel.reseller_documents",
  organic_certificates: "gdpr.preview.side_channel.organic_certificates",
};

interface ApproveDeletionModalProps {
  /** The request to approve; ``null`` keeps the modal closed. */
  request: AdminPendingDeletion | null;
  approving: boolean;
  onApprove: (request: AdminPendingDeletion) => void;
  onCancel: () => void;
}

/**
 * Approving a deletion request erases at once and for good, so the modal
 * first shows the dry-run of what it erases: the records and fields
 * anonymized, what else is deleted, and any retention obligation that still
 * blocks it — in which case it can't be approved yet.
 */
export default function ApproveDeletionModal({
  request,
  approving,
  onApprove,
  onCancel,
}: ApproveDeletionModalProps) {
  const { t } = useTranslation();
  const {
    data: preview,
    isLoading,
    isError,
    error,
  } = useGdprAdminPendingDeletionsPreviewRetrieve(request?.id ?? "", {
    // The modal shows a refused preview itself.
    query: { enabled: Boolean(request), meta: { silent: true } },
  });
  const blocked = !preview || !preview.can_anonymize_now;

  return (
    <Modal
      open={Boolean(request)}
      title={t("gdpr.preview.title")}
      onCancel={onCancel}
      onOk={() => request && onApprove(request)}
      okText={t("gdpr.preview.approve")}
      okButtonProps={{ danger: true, disabled: blocked }}
      confirmLoading={approving}
      destroyOnHidden
      width={640}
    >
      {isLoading && <LoadingState />}
      {isError && (
        <Alert
          type="error"
          showIcon
          title={getErrorMessage(error, t("gdpr.preview.load_error"))}
        />
      )}
      {preview && request && (
        <DeletionPreviewDetails
          preview={preview}
          subjectLabel={request.subject_label}
        />
      )}
    </Modal>
  );
}

function DeletionPreviewDetails({
  preview,
  subjectLabel,
}: {
  preview: DeletionPreview;
  subjectLabel: string;
}) {
  const { t } = useTranslation();
  const translatedOr = (key: string | undefined, fallback: string) =>
    key ? t(key) : fallback;
  return (
    <>
      {preview.retention_block_codes.length > 0 && (
        <Alert
          type="warning"
          showIcon
          title={t("gdpr.preview.blocked")}
          description={
            <ul>
              {preview.retention_block_codes.map((blocker) => (
                <li key={blocker.code}>{retentionBlockerText(t, blocker)}</li>
              ))}
            </ul>
          }
        />
      )}
      <Paragraph>
        {t("gdpr.preview.intro", { subject: subjectLabel })}
      </Paragraph>
      <ul>
        {preview.models.map((entry) => (
          <li key={entry.model}>
            <Text strong>
              {translatedOr(MODEL_LABEL_KEYS[entry.model], entry.model)}
            </Text>{" "}
            <Text type="secondary">
              ({t("gdpr.preview.rows", { rows: entry.row_count })}):{" "}
              {entry.scrubbed_fields.map((field) => field.field).join(", ")}
            </Text>
          </li>
        ))}
      </ul>
      <Paragraph>{t("gdpr.preview.also_cleared")}</Paragraph>
      <ul>
        {preview.side_channels.map((channel) => (
          <li key={channel.target}>
            {translatedOr(SIDE_CHANNEL_KEYS[channel.target], channel.description)}
          </li>
        ))}
      </ul>
      {preview.contact_kept_for_station && (
        <Alert
          type="info"
          showIcon
          title={t("gdpr.contact_kept_for_station")}
        />
      )}
    </>
  );
}
