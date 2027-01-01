import { Alert } from "antd";
import { useTranslation } from "react-i18next";

interface InactiveStationNoticeProps {
  /** Whether the subscription's delivery station is inactive. */
  inactive: boolean;
}

/**
 * Warns the office that a subscription goes to an inactive station, which gets
 * no amounts from the planning. It can be entered and confirmed all the same.
 */
export default function InactiveStationNotice({
  inactive,
}: InactiveStationNoticeProps) {
  const { t } = useTranslation();

  if (!inactive) return null;
  return (
    <Alert
      type="warning"
      showIcon
      className="mb-16"
      title={t("abos.station_inactive_notice")}
    />
  );
}
