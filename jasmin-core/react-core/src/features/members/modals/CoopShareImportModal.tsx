import { Alert, Card, Modal, Space, Typography } from "antd";
import { useTranslation } from "react-i18next";
import CsvColumnsTable from "@shared/ui/CsvColumnsTable";
import DownloadCsvTemplateButton from "@shared/ui/DownloadCsvTemplateButton";

const { Paragraph, Text } = Typography;

interface CoopShareImportModalProps {
  open: boolean;
  onClose: () => void;
  /** Tenant ``allow_upload_for_data_lists`` — gates the CSV upload/validate. */
  uploadAllowed: boolean;
  /** Refetch the page after a successful (partial or full) import. */
  onUploadSuccess?: () => void;
}

/**
 * Onboarding modal for bulk-importing members' EXISTING cooperative shares
 * (GenG equity). Each row resolves a member by member number and creates an
 * **unconfirmed** ``CoopShare`` — the office confirms it afterwards (the normal
 * flow, where the min/max equity window is enforced for confirmed members).
 * Opened from the bottom of the members page.
 */
export default function CoopShareImportModal({
  open,
  onClose,
  uploadAllowed,
  onUploadSuccess,
}: CoopShareImportModalProps) {
  const { t } = useTranslation();

  const columns = [
    {
      dataIndex: "member_number",
      title: t("onboarding.coop_col.member_number"),
      inputType: "integer",
      required: true,
      help: t("onboarding.coop_help.member_number"),
    },
    {
      dataIndex: "amount_of_coop_shares",
      title: t("onboarding.coop_col.amount"),
      inputType: "decimal2",
      required: true,
      help: t("onboarding.coop_help.amount"),
    },
    {
      dataIndex: "value_one_coop_share",
      title: t("onboarding.coop_col.value_one"),
      inputType: "integer",
      required: true,
      help: t("onboarding.coop_help.value_one"),
    },
    {
      dataIndex: "is_increase",
      title: t("onboarding.coop_col.is_increase"),
      inputType: "checkbox",
      help: t("onboarding.coop_help.is_increase"),
    },
    {
      dataIndex: "due_date",
      title: t("onboarding.coop_col.due_date"),
      inputType: "date",
      help: t("onboarding.coop_help.due_date"),
    },
    {
      dataIndex: "paid_at",
      title: t("onboarding.coop_col.paid_at"),
      inputType: "date",
      help: t("onboarding.coop_help.paid_at"),
    },
    {
      dataIndex: "note",
      title: t("onboarding.coop_col.note"),
      inputType: "text",
      help: t("onboarding.coop_help.note"),
    },
  ];

  return (
    <Modal
      open={open}
      onCancel={onClose}
      title={t("onboarding.coop_title")}
      footer={null}
      width={720}
      destroyOnHidden
    >
      <Space orientation="vertical" size="medium" className="w-full">
        <Paragraph type="secondary">{t("onboarding.coop_intro")}</Paragraph>

        <Alert
          type="info"
          showIcon
          title={t("onboarding.coop_unconfirmed_notice")}
        />

        <Card size="small" title={t("onboarding.columns_title")}>
          <CsvColumnsTable columns={columns} />
          <div className="mt-12">
            {uploadAllowed ? (
              <DownloadCsvTemplateButton
                columns={columns}
                filename="coop_shares_template.csv"
                modelName="coop_share"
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
