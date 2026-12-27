import { Tag, Typography } from "antd";
import { useTranslation } from "react-i18next";
import type { SupportTicketMessage } from "@shared/api/generated/models";
import { useDateFormat } from "@hooks/index";

const { Text, Paragraph } = Typography;

/** Read-only message thread (tenant side, AntD + i18n). The platform page has
 *  its own plain renderer — the two data sources differ and the platform app is
 *  deliberately AntD-free, so they are intentionally NOT shared. */
export default function TicketThread({
  messages,
}: {
  messages: readonly SupportTicketMessage[];
}) {
  const { t } = useTranslation();
  const { formatDate } = useDateFormat();

  if (!messages.length) {
    return <div className="color-text-tertiary">{t("support.thread.no_messages")}</div>;
  }

  return (
    <ul className="plain-list">
      {messages.map((message) => (
        <li key={message.id} className="support-thread-message">
          <div className="flex-between">
            <Text strong>
              {message.author_name ||
                t(`support.author.${message.author_kind}`)}
            </Text>
            <Tag color={message.author_kind === "super_admin" ? "blue" : "green"}>
              {t(`support.author.${message.author_kind}`)}
            </Tag>
          </div>
          <Paragraph className="text-prewrap mb-4">
            {message.body}
          </Paragraph>
          <Text type="secondary" className="text-12">
            {message.created_at ? formatDate(message.created_at) : ""}
          </Text>
        </li>
      ))}
    </ul>
  );
}
