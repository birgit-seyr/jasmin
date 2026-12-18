import { useState } from "react";

import { useDeliveryStations } from "./useDeliveryStations";

/**
 * The selected delivery station, kept to the stations of the delivery day:
 * none when the selected one isn't scheduled that day — including on a day
 * whose station list came back empty — and, with `selectFirst`, the day's
 * first station whenever none is selected. Only a loaded list counts: while
 * the day or its stations are still loading the list is empty too, and the
 * selection has to survive that. A `null` day checks nothing and keeps the
 * selection as it is.
 *
 * The third value says whether the selection is one of the day's loaded
 * stations — false while that is still unknown — so a page can hold a request
 * that a station left over from another day would make.
 */
export function useDeliveryStationOfDay(
  deliveryDayId: string | null,
  {
    selectFirst = true,
    activeAtDate,
  }: {
    selectFirst?: boolean;
    /** A date of the week whose stations count. */
    activeAtDate?: string;
  } = {},
) {
  const [selectedDeliveryStation, setSelectedDeliveryStation] = useState<
    string | null
  >(null);
  const { deliveryStations, loading } = useDeliveryStations({
    delivery_day: deliveryDayId ?? undefined,
    active_at_date: activeAtDate,
  });

  const isStationOfDay =
    deliveryDayId !== null &&
    !loading &&
    deliveryStations.some((station) => station.value === selectedDeliveryStation);

  if (deliveryDayId !== null && !loading && !isStationOfDay) {
    const firstStation = deliveryStations[0];
    if (selectedDeliveryStation !== null) {
      setSelectedDeliveryStation(null);
    } else if (selectFirst && firstStation) {
      setSelectedDeliveryStation(firstStation.value);
    }
  }

  return [selectedDeliveryStation, setSelectedDeliveryStation, isStationOfDay] as const;
}
