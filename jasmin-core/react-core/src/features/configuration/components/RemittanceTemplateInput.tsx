import { ClickableTag } from "@shared/ui";
import { Input, Space, Typography } from "antd";
import dayjs from "dayjs";
import { useTranslation } from "react-i18next";
import type { SettingConfig } from "./SettingsRenderer";

const { Text } = Typography;

// Mirror of the backend ``render_remittance`` (apps/payments/sepa_export.py):
// same placeholders + German month names, so the office's live preview matches
// the text actually written into the pain.008 ``Ustrd`` at export.
const DE_MONTHS = [
  "Januar",
  "Februar",
  "März",
  "April",
  "Mai",
  "Juni",
  "Juli",
  "August",
  "September",
  "Oktober",
  "November",
  "Dezember",
];

const PLACEHOLDERS = [
  "{creditor}",
  "{member}",
  "{month}",
  "{period}",
  "{amount}",
];

// Same default the backend falls back to when the template is blank.
const DEFAULT_TEMPLATE = "{creditor} - {month}";

// The SEPA export writes the period in this format whatever the tenant's date
// format is, and the preview shows what the bank statement will carry.
const STATEMENT_DATE_FORMAT = "DD.MM.YYYY";

function renderPreview(template: string): string {
  const now = dayjs();
  const sample: Record<string, string> = {
    "{creditor}": "Marillenhof",
    "{member}": "Anna Huber",
    "{month}": `${DE_MONTHS[now.month()]} ${now.year()}`,
    "{period}": `${now.startOf("month").format(STATEMENT_DATE_FORMAT)}–${now
      .endOf("month")
      .format(STATEMENT_DATE_FORMAT)}`,
    "{amount}": "25.00",
  };
  let text = (template || "").trim() || DEFAULT_TEMPLATE;
  for (const [token, value] of Object.entries(sample)) {
    text = text.split(token).join(value);
  }
  return text.slice(0, 140);
}

interface Props {
  setting: SettingConfig;
  value: string;
  onChange: (value: string) => void;
}

/**
 * Editor for the SEPA remittance template (the bank-statement text). A plain
 * text field is opaque — a user has no way to know which ``{placeholders}``
 * exist or what the result looks like. This adds: clickable chips that append
 * each supported placeholder, and a live preview rendered with sample data so
 * the office sees exactly what a member will read on their statement.
 */
export function RemittanceTemplateInput({ setting, value, onChange }: Props) {
  const { t } = useTranslation();
  const current = value || "";

  return (
    <div>
      <Text strong>{setting.label}</Text>
      <Input
        aria-label={setting.label}
        value={current}
        onChange={(e) => onChange(e.target.value)}
        placeholder={DEFAULT_TEMPLATE}
        maxLength={setting.maxLength}
        className="mt-4"
      />
      <Space size={4} wrap className="mt-8">
        <Text type="secondary" className="text-12">
          {t("tenant.sepa.remittance_insert")}
        </Text>
        {PLACEHOLDERS.map((token) => (
          <ClickableTag
            key={token}
            onClick={() => onChange(`${current}${token}`)}
            className="m-0"
          >
            {token}
          </ClickableTag>
        ))}
      </Space>
      <div className="mt-8">
        <Text type="secondary" className="text-12">
          {t("tenant.sepa.remittance_preview")}:{" "}
        </Text>
        <Text code className="text-12">
          {renderPreview(current)}
        </Text>
      </div>
    </div>
  );
}
