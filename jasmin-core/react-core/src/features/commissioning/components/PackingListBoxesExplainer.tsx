import { useTranslation } from "react-i18next";
import { useCapability } from "@hooks/index";
import { ExplainerText } from "@shared/ui";

/**
 * The box packing list's info: what goes into each box, by box combination
 * with the box count, or per share where the share amounts are imported. A
 * host that keeps the delivery stations also keeps their box counts and pickup
 * lists, and the info says so.
 */
export default function PackingListBoxesExplainer({
  importsShareAmounts,
}: {
  importsShareAmounts: boolean;
}) {
  const { t } = useTranslation();
  const offersDeliveryStations = useCapability("delivery_stations");
  return (
    <ExplainerText>
      {t(
        importsShareAmounts
          ? "explainers.packing_list_boxes_imported"
          : "explainers.packing_list_boxes",
      )}
      {!offersDeliveryStations && ` ${t("explainers.station_lists_in_tapir")}`}
    </ExplainerText>
  );
}
