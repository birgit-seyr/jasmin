import { Alert, Card, Modal, Space, Steps, Typography } from "antd";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { useRoles } from "@shared/auth";
import CsvColumnsTable from "@shared/ui/CsvColumnsTable";
import DownloadCsvTemplateButton from "@shared/ui/DownloadCsvTemplateButton";

const { Paragraph, Text } = Typography;

interface ExistingSubscriptionImportModalProps {
  open: boolean;
  onClose: () => void;
  /** Tenant ``allow_upload_for_data_lists`` — gates the CSV upload/validate. */
  uploadAllowed: boolean;
  /** Refetch the abos page after a successful (partial or full) import. */
  onUploadSuccess?: () => void;
}

/**
 * Onboarding modal for a tenant that already has members + subscriptions
 * elsewhere. Shows the STAGED import order (reference data → members →
 * subscriptions) and, for subscriptions, the natural-key columns + a
 * template / validate / import affordance.
 *
 * Subscriptions import as unconfirmed DRAFTS — the office confirms them
 * afterwards (the normal flow), which is where deliveries + charges + capacity
 * checks correctly happen. Opened from the bottom of the Subscriptions page.
 */
export default function ExistingSubscriptionImportModal({
  open,
  onClose,
  uploadAllowed,
  onUploadSuccess,
}: ExistingSubscriptionImportModalProps) {
  const { t } = useTranslation();
  const { isAdmin } = useRoles();

  // Columns for the subscription CSV template (drives the 3-row download, the
  // help table and the upload's ``model_name``). Natural keys — never DB ids.
  const subscriptionColumns = [
    {
      dataIndex: "member_number",
      title: t("onboarding.sub_col.member_number"),
      inputType: "integer",
      required: true,
      help: t("onboarding.sub_help.member_number"),
    },
    {
      dataIndex: "share_type",
      title: t("onboarding.sub_col.share_type"),
      inputType: "text",
      required: true,
      help: t("onboarding.sub_help.share_type"),
    },
    {
      dataIndex: "size",
      title: t("onboarding.sub_col.size"),
      inputType: "text",
      required: true,
      help: t("onboarding.sub_help.size"),
    },
    {
      dataIndex: "payment_cycle",
      title: t("onboarding.sub_col.payment_cycle"),
      inputType: "text",
      required: true,
      help: t("onboarding.sub_help.payment_cycle"),
    },
    {
      dataIndex: "delivery_station",
      title: t("onboarding.sub_col.delivery_station"),
      inputType: "text",
      help: t("onboarding.sub_help.delivery_station"),
    },
    {
      dataIndex: "delivery_day",
      title: t("onboarding.sub_col.delivery_day"),
      inputType: "integer",
      help: t("onboarding.sub_help.delivery_day"),
    },
    {
      dataIndex: "valid_from",
      title: t("onboarding.sub_col.valid_from"),
      inputType: "date",
      required: true,
      help: t("onboarding.sub_help.valid_from"),
    },
    {
      dataIndex: "valid_until",
      title: t("onboarding.sub_col.valid_until"),
      inputType: "date",
      required: true,
      help: t("onboarding.sub_help.valid_until"),
    },
    {
      dataIndex: "quantity",
      title: t("onboarding.sub_col.quantity"),
      inputType: "integer",
      help: t("onboarding.sub_help.quantity"),
    },
    {
      dataIndex: "price_per_delivery",
      title: t("onboarding.sub_col.price_per_delivery"),
      inputType: "decimal2",
      help: t("onboarding.sub_help.price_per_delivery"),
    },
    {
      dataIndex: "is_trial",
      title: t("onboarding.sub_col.is_trial"),
      inputType: "checkbox",
      help: t("onboarding.sub_help.is_trial"),
    },
    {
      dataIndex: "subscription_number",
      title: t("onboarding.sub_col.subscription_number"),
      inputType: "integer",
      help: t("onboarding.sub_help.subscription_number"),
    },
  ];

  return (
    <Modal
      open={open}
      onCancel={onClose}
      title={t("onboarding.title")}
      footer={null}
      width={820}
      destroyOnHidden
    >
      <Paragraph type="secondary">{t("onboarding.intro")}</Paragraph>

      <Steps
        orientation="vertical"
        current={-1}
        items={[
          {
            title: t("onboarding.stage1.title"),
            content: (
              <Space orientation="vertical" size="small">
                <Text>{t("onboarding.stage1.body")}</Text>
                {isAdmin ? (
                  <Space size="small" wrap>
                    <Link to="/configuration/share-type-variations">
                      {t("configuration.share_type_variations")}
                    </Link>
                    <Link to="/configuration/time-management">
                      {t("configuration.delivery_days")}
                    </Link>
                    <Link to="/configuration/payments">
                      {t("configuration.payments")}
                    </Link>
                  </Space>
                ) : (
                  <Text type="secondary">{t("onboarding.stage1.ask_admin")}</Text>
                )}
              </Space>
            ),
          },
          {
            title: t("onboarding.stage2.title"),
            content: (
              <Space orientation="vertical" size="small">
                <Text>{t("onboarding.stage2.body")}</Text>
                <Link to="/members">{t("onboarding.stage2.link")}</Link>
              </Space>
            ),
          },
          {
            title: t("onboarding.stage3.title"),
            content: (
              <Space orientation="vertical" size="small" className="w-full">
                <Text>{t("onboarding.stage3.body")}</Text>
                <Alert
                  type="info"
                  showIcon
                  title={t("onboarding.stage3.drafts_notice")}
                />
                <Card size="small" title={t("onboarding.columns_title")}>
                  <CsvColumnsTable columns={subscriptionColumns} />
                  <div className="mt-12">
                    {uploadAllowed ? (
                      <DownloadCsvTemplateButton
                        columns={subscriptionColumns}
                        filename="subscriptions_template.csv"
                        modelName="subscription"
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
            ),
          },
        ]}
      />
    </Modal>
  );
}
