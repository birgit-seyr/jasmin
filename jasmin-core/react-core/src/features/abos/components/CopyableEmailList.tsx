import { Button, Flex, Input, Typography } from "antd";
import { useTranslation } from "react-i18next";
import type { SubscriptionMemberEmailsResponse } from "@shared/api/generated/models";
import { CopyIcon } from "@shared/icons";
import { LoadFailedAlert, LoadingState } from "@shared/ui";
import { notify } from "@shared/utils";
import "./CopyableEmailList.css";

const { Text } = Typography;

interface CopyableEmailListProps {
  /** Missing once loading is over means that it failed. */
  recipients: SubscriptionMemberEmailsResponse | undefined;
  loading: boolean;
  onRetry: () => void;
  /** Whether a filter is selected — otherwise we prompt the office to pick one. */
  enabled: boolean;
}

/**
 * A copyable e-mail distribution list: the recipient count, a read-only
 * ``;``-joined block of addresses, and a one-click copy button. Fed by the
 * ``subscription_member_emails`` endpoint on the SubscriptionEmails page.
 */
export default function CopyableEmailList({
  recipients,
  loading,
  onRetry,
  enabled,
}: CopyableEmailListProps) {
  const { t } = useTranslation();

  if (!enabled) {
    return (
      <Text type="secondary" className="copyable-email-list__hint">
        {t("abos.emails_select_filter_hint")}
      </Text>
    );
  }

  if (loading) {
    return <LoadingState />;
  }

  if (!recipients) {
    return <LoadFailedAlert onRetry={onRetry} />;
  }

  const emails = recipients.members.map((m) => m.email);

  if (emails.length === 0) {
    return (
      <Text type="secondary" className="copyable-email-list__hint">
        {t("abos.emails_no_recipients")}
      </Text>
    );
  }

  const joined = emails.join("; ");
  const copy = () => {
    navigator.clipboard.writeText(joined).then(
      () => notify.success(t("abos.emails_copied", { count: emails.length })),
      () => notify.error(t("common.error")),
    );
  };

  return (
    <div className="w-full">
      <Flex align="center" gap="small" className="copyable-email-list__header">
        <Text strong>
          {t("abos.emails_recipients", { count: emails.length })}
        </Text>
        <Button size="small" icon={<CopyIcon />} onClick={copy}>
          {t("abos.emails_copy")}
        </Button>
      </Flex>
      <Input.TextArea
        readOnly
        value={joined}
        autoSize={{ minRows: 2, maxRows: 8 }}
        onFocus={(e) => e.target.select()}
      />
    </div>
  );
}
