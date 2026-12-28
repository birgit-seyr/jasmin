import { Modal, Space, Tag, Typography } from "antd";
import { EmptyHint } from "@shared/ui";
import { useTranslation } from "react-i18next";
import { subscriptionTermEnd } from "@features/abos/utils/subscriptionTerm";
import type { Subscription } from "@shared/api/generated/models";
import { useDateFormat, useShareTypeVariationSizeOptions } from "@hooks/index";

const { Text } = Typography;

interface PastSubscriptionsModalProps {
  open: boolean;
  /** Subscriptions that ran and have ended. */
  subscriptions: Subscription[];
  onClose: () => void;
}

/**
 * Read-only list of a member's past (ended) subscriptions, opened from the
 * subscriptions card. Shows the term, the share type, and how many jokers were
 * taken over that subscription.
 */
export default function PastSubscriptionsModal({
  open,
  subscriptions,
  onClose,
}: PastSubscriptionsModalProps) {
  const { t } = useTranslation();
  const { formatDate } = useDateFormat();
  const { getShareTypeVariationSizeLabel } = useShareTypeVariationSizeOptions();

  return (
    <Modal
      open={open}
      title={t("members.past_subscriptions")}
      onCancel={onClose}
      footer={null}
      width={560}
    >
      {subscriptions.length === 0 ? (
        <EmptyHint>{t("members.no_past_subscriptions")}</EmptyHint>
      ) : (
        <ul className="plain-list plain-list--divided">
          {subscriptions.map((sub) => {
            const total = sub.amount_of_jokers ?? 0;
            const donationTotal = sub.amount_of_donation_jokers ?? 0;
            const termEnd = subscriptionTermEnd(sub);
            return (
              <li key={sub.id} className="past-subscription">
                <Space size={8} wrap>
                  <Text type="secondary">
                    {formatDate(sub.valid_from)}
                    {termEnd ? ` – ${formatDate(termEnd)}` : ""}
                  </Text>
                  {sub.quantity > 1 && (
                    <Tag className="m-0">{sub.quantity}×</Tag>
                  )}
                  <Text strong>
                    {sub.share_type_name}{" "}
                    {getShareTypeVariationSizeLabel(
                      sub.share_type_variation_size ?? "",
                      sub.share_type_variation_size_name,
                    )}
                  </Text>
                  {total > 0 && (
                    <Text className="past-subscription-jokers">
                      (
                      {t("members.jokers_taken", {
                        taken: sub.jokers_taken ?? 0,
                        total,
                      })}
                      )
                    </Text>
                  )}
                  {donationTotal > 0 && (
                    <Text className="past-subscription-jokers">
                      (
                      {t("members.donation_jokers_taken", {
                        taken: sub.donation_jokers_taken ?? 0,
                        total: donationTotal,
                      })}
                      )
                    </Text>
                  )}
                </Space>
              </li>
            );
          })}
        </ul>
      )}
    </Modal>
  );
}
