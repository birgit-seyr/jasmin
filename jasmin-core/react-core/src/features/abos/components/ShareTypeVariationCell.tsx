import { Tag } from "antd";
import { useTranslation } from "react-i18next";
import type { SubscriptionRecord } from "@features/abos/pages/types";
import { renewalOverlapText } from "@features/abos/utils/renewalOverlap";
import { useDateFormat } from "@hooks/configuration/useDateFormat";
import { StatusTag, ToolTipIcon } from "@shared/ui";

interface ShareTypeVariationCellProps {
  name: string;
  /** On-off sizes bill per opted-in delivery, not every period. */
  requiresOptin: boolean;
  /** The subscription a renewal draft would run beside. */
  overlapping: SubscriptionRecord | undefined;
}

/** The size of a row in the Subscriptions table, with the marks it carries. */
export default function ShareTypeVariationCell({
  name,
  requiresOptin,
  overlapping,
}: ShareTypeVariationCellProps) {
  const { t } = useTranslation();
  const { formatDate } = useDateFormat();
  return (
    <span>
      {name}
      {requiresOptin && (
        <Tag color="cyan" variant="filled" className="ml-8">
          {t("abos.on_off_tag")}
        </Tag>
      )}
      {overlapping && (
        <>
          <StatusTag state="warning" className="ml-8">
            {t("abos.renewal_overlap_tag")}
          </StatusTag>
          <ToolTipIcon title={renewalOverlapText(overlapping, t, formatDate)} />
        </>
      )}
    </span>
  );
}
