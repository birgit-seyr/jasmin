import { Alert, Card, Modal, Space, Typography } from "antd";
import { useTranslation } from "react-i18next";
import CsvColumnsTable from "@shared/ui/CsvColumnsTable";
import DownloadCsvTemplateButton from "@shared/ui/DownloadCsvTemplateButton";

const { Paragraph, Text } = Typography;

interface SepaMandateImportModalProps {
  open: boolean;
  onClose: () => void;
  /** Tenant ``allow_upload_for_data_lists`` — gates the CSV upload/validate. */
  uploadAllowed: boolean;
  /** Refetch the mandates page after a successful (partial or full) import. */
  onUploadSuccess?: () => void;
}

/**
 * Onboarding modal for bulk-importing EXISTING SEPA direct-debit mandates.
 *
 * A mandate is the SEPA fields on a member's billing profile (one per member),
 * so each row CREATES that member's profile, keyed by member number. Create-only:
 * a member who already has a billing profile is reported as a per-row conflict
 * and left untouched, so a live mandate is never overwritten. Opened from the
 * bottom of the SEPA mandates page.
 */
export default function SepaMandateImportModal({
  open,
  onClose,
  uploadAllowed,
  onUploadSuccess,
}: SepaMandateImportModalProps) {
  const { t } = useTranslation();

  // Natural keys + mandate fields — never DB ids. Drives the 3-row template
  // download, the help table and the upload's ``model_name``.
  const columns = [
    {
      dataIndex: "member_number",
      title: t("onboarding.sepa_col.member_number"),
      inputType: "integer",
      required: true,
      help: t("onboarding.sepa_help.member_number"),
    },
    {
      dataIndex: "account_holder",
      title: t("onboarding.sepa_col.account_holder"),
      inputType: "text",
      required: true,
      help: t("onboarding.sepa_help.account_holder"),
    },
    {
      dataIndex: "iban",
      title: t("onboarding.sepa_col.iban"),
      inputType: "text",
      required: true,
      help: t("onboarding.sepa_help.iban"),
    },
    {
      dataIndex: "sepa_mandate_reference",
      title: t("onboarding.sepa_col.reference"),
      inputType: "text",
      help: t("onboarding.sepa_help.reference"),
    },
    {
      dataIndex: "sepa_mandate_signed_at",
      title: t("onboarding.sepa_col.signed_at"),
      inputType: "date",
      required: true,
      help: t("onboarding.sepa_help.signed_at"),
    },
    {
      dataIndex: "sepa_mandate_paper_received_at",
      title: t("onboarding.sepa_col.paper_received_at"),
      inputType: "date",
      help: t("onboarding.sepa_help.paper_received_at"),
    },
  ];

  return (
    <Modal
      open={open}
      onCancel={onClose}
      title={t("onboarding.sepa_title")}
      footer={null}
      width={720}
      destroyOnHidden
    >
      <Space orientation="vertical" size="medium" className="w-full">
        <Paragraph type="secondary">{t("onboarding.sepa_intro")}</Paragraph>

        <Alert
          type="info"
          showIcon
          title={t("onboarding.sepa_create_only_notice")}
        />

        <Card size="small" title={t("onboarding.columns_title")}>
          <CsvColumnsTable columns={columns} />
          <div className="mt-12">
            {uploadAllowed ? (
              <DownloadCsvTemplateButton
                columns={columns}
                filename="sepa_mandates_template.csv"
                modelName="sepa_mandate"
                onUploadSuccess={onUploadSuccess}
                onImported={onClose}
              />
            ) : (
              <Text type="secondary">
                {t("onboarding.members_upload_disabled")}
              </Text>
            )}
          </div>
        </Card>
      </Space>
    </Modal>
  );
}
