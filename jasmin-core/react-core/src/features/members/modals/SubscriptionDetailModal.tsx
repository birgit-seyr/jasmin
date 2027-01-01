import { Alert, Descriptions, Modal, Typography } from "antd";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { subscriptionTermEnd } from "@features/abos/utils/subscriptionTerm";
import type { Subscription } from "@shared/api/generated/models";
import {
  useCurrency,
  useDateFormat,
  useShareTypeVariationSizeOptions,
} from "@hooks/index";
import { StatusTag } from "@shared/ui";
import { deliveryCycleLabel, paymentCycleLabel } from "@shared/utils/cycleLabels";
import DeliveryStationMemberModal from "./DeliveryStationMemberModal";

const { Link } = Typography;

interface SubscriptionDetailModalProps {
  /** The subscription to show. ``null`` closes the modal. */
  subscription: Subscription | null;
  onClose: () => void;
}

/** Read-only detail view of a single subscription (opened by clicking a row in
 * ActiveSubscriptionsCard). The delivery station links to its station-day info. */
export default function SubscriptionDetailModal({
  subscription,
  onClose,
}: SubscriptionDetailModalProps) {
  const { t } = useTranslation();
  const { formatDate } = useDateFormat();
  const { formatCurrency } = useCurrency();
  const { getShareTypeVariationSizeLabel } = useShareTypeVariationSizeOptions();
  const [stationDayId, setStationDayId] = useState<string | null>(null);

  // This modal is mounted permanently by ActiveSubscriptionsCard (only the
  // ``subscription`` prop toggles), so the nested station-day modal's state
  // would otherwise survive an outer close / a switch to another subscription
  // and re-open stale. Reset it whenever the shown subscription changes.
  const [shownSubscriptionId, setShownSubscriptionId] = useState(
    subscription?.id,
  );
  if (subscription?.id !== shownSubscriptionId) {
    setShownSubscriptionId(subscription?.id);
    setStationDayId(null);
  }

  const statusTag = (sub: Subscription) => {
    if (sub.cancelled_at)
      return (
        <StatusTag state="cancelled">{t("members.status_cancelled")}</StatusTag>
      );
    if (sub.admin_rejected_at)
      return <StatusTag state="failed">{t("members.status_rejected")}</StatusTag>;
    if (sub.admin_confirmed)
      return (
        <StatusTag state="success">{t("members.status_confirmed")}</StatusTag>
      );
    return <StatusTag state="pending">{t("members.status_pending")}</StatusTag>;
  };

  const termEnd = subscription && subscriptionTermEnd(subscription);

  return (
    <Modal
      open={!!subscription}
      onCancel={onClose}
      onOk={onClose}
      footer={null}
      title={t("members.subscription_details")}
    >
      {subscription && (
        <>
          <Descriptions column={1} bordered size="small">
            <Descriptions.Item label={t("members.share_type")}>
              {subscription.share_type_name}{" "}
              {getShareTypeVariationSizeLabel(
                subscription.share_type_variation_size ?? "",
                subscription.share_type_variation_size_name,
              )}
            </Descriptions.Item>
            <Descriptions.Item label={t("members.term")}>
              {formatDate(subscription.valid_from)}
              {termEnd ? ` – ${formatDate(termEnd)}` : ""}
            </Descriptions.Item>
            <Descriptions.Item label={t("members.status")}>
              {statusTag(subscription)}
            </Descriptions.Item>
            <Descriptions.Item label={t("members.quantity")}>
              {subscription.quantity}×
            </Descriptions.Item>
            <Descriptions.Item label={t("members.price_per_delivery")}>
              {formatCurrency(Number(subscription.price_per_delivery))}
            </Descriptions.Item>
            <Descriptions.Item label={t("commissioning.delivery_cycle")}>
              {deliveryCycleLabel(t, subscription.delivery_cycle)}
            </Descriptions.Item>
            <Descriptions.Item label={t("members.payment_cycle")}>
              {paymentCycleLabel(t, subscription.payment_cycle_name)}
            </Descriptions.Item>
            <Descriptions.Item label={t("members.delivery_station")}>
              {subscription.default_delivery_station_day ? (
                <Link
                  onClick={() =>
                    setStationDayId(
                      subscription.default_delivery_station_day ?? null,
                    )
                  }
                >
                  {subscription.delivery_station_name ??
                    t("delivery_stations.show_station")}
                </Link>
              ) : (
                (subscription.delivery_station_name ?? "—")
              )}
            </Descriptions.Item>
            {(subscription.amount_of_jokers ?? 0) > 0 && (
              <Descriptions.Item label={t("members.jokers")}>
                {t("members.jokers_taken", {
                  taken: subscription.jokers_taken ?? 0,
                  total: subscription.amount_of_jokers ?? 0,
                })}
              </Descriptions.Item>
            )}
          </Descriptions>

          {subscription.requires_optin && (
            <Alert
              type="info"
              showIcon
              className="mt-12"
              title={t("members.optin_required")}
            />
          )}

          <DeliveryStationMemberModal
            stationDayId={stationDayId}
            onClose={() => setStationDayId(null)}
          />
        </>
      )}
    </Modal>
  );
}
