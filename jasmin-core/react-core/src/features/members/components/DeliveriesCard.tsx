import { Card } from "antd";
import { useTranslation } from "react-i18next";
import type {
  DeliveryExceptionGap,
  ShareDelivery,
} from "@shared/api/generated/models";
import { EmptyHint, LoadFailedAlert, LoadingState } from "@shared/ui";
import type { LoadState } from "../utils/loadState";
import CurrentWeekDelivery from "./CurrentWeekDelivery";
import UpcomingDeliveries from "./UpcomingDeliveries";

interface DeliveriesCardProps {
  /** The member's deliveries of confirmed subscriptions. */
  shareDeliveries: ShareDelivery[];
  loadState: LoadState;
  onRetry: () => void;
  exceptionGaps: DeliveryExceptionGap[];
  currentWeek: number;
  currentYear: number;
  onEditDelivery: (delivery: ShareDelivery) => void;
  /** Whether a coming delivery offers the edit; every one when omitted. */
  canEditDelivery?: (delivery: ShareDelivery) => boolean;
  onToggleOptin: (delivery: ShareDelivery, optIn: boolean) => void;
  togglingOptinId: string | null;
}

/** The member's deliveries: this week's in full, the other weeks in rows. */
export default function DeliveriesCard({
  shareDeliveries,
  loadState,
  onRetry,
  exceptionGaps,
  currentWeek,
  currentYear,
  onEditDelivery,
  canEditDelivery,
  onToggleOptin,
  togglingOptinId,
}: DeliveriesCardProps) {
  const { t } = useTranslation();

  if (loadState !== "loaded") {
    return (
      <Card className="section-card" title={t("members.deliveries")}>
        {loadState === "loading" ? (
          <LoadingState />
        ) : (
          <LoadFailedAlert onRetry={onRetry} />
        )}
      </Card>
    );
  }

  return (
    <Card className="section-card" title={t("members.deliveries")}>
      {shareDeliveries.length === 0 ? (
        <EmptyHint>{t("members.no_deliveries")}</EmptyHint>
      ) : (
        <>
          <CurrentWeekDelivery
            shareDeliveries={shareDeliveries}
            currentWeek={currentWeek}
            currentYear={currentYear}
            onToggleOptin={onToggleOptin}
            togglingOptinId={togglingOptinId}
          />
          <UpcomingDeliveries
            shareDeliveries={shareDeliveries}
            exceptionGaps={exceptionGaps}
            currentWeek={currentWeek}
            currentYear={currentYear}
            onEditDelivery={onEditDelivery}
            canEditDelivery={canEditDelivery}
            onToggleOptin={onToggleOptin}
            togglingOptinId={togglingOptinId}
          />
        </>
      )}
    </Card>
  );
}
