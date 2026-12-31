import { useQueries } from "@tanstack/react-query";
import { useMemo } from "react";
import { getCommissioningShareDeliveryDetailsMatrixRetrieveQueryOptions } from "@shared/api/generated/commissioning/commissioning";
import type { StationPageData } from "@features/commissioning/pdfs/exports/DeliveryStationDetailsPDF";
import { stationRecipient } from "@features/commissioning/utils/stationDeliveryNote";
import type { DeliveryStationOption } from "./useDeliveryStations";
import { useStationSheetLabels } from "./useStationSheetLabels";
import type { WeekStationSlot } from "./useWeekStationSlots";

/**
 * One PDF page per slot that has pickups, each with its station's own box
 * combinations and members. Null until every slot's matrix is in, or when no
 * slot has pickups.
 */
function useSlotPages(
  year: number,
  week: number,
  slots: WeekStationSlot[],
  enabled: boolean,
) {
  const { sheetDate } = useStationSheetLabels(year, week);

  const queries = useQueries({
    queries: slots.map(({ dayNum, station }) =>
      getCommissioningShareDeliveryDetailsMatrixRetrieveQueryOptions(
        {
          year,
          delivery_week: week,
          day_number: dayNum,
          delivery_station: station.value,
        },
        { query: { enabled } },
      ),
    ),
  });

  const pages = useMemo<StationPageData[] | null>(() => {
    if (queries.some((query) => query.data === undefined)) return null;
    const slotPages = slots.flatMap(({ dayNum, station }, index) => {
      const matrix = queries[index]?.data;
      const rows = (matrix?.rows ?? []) as unknown as StationPageData["rows"];
      if (rows.length === 0) return [];
      return [
        {
          stationName: station.label,
          sheetDate: sheetDate(dayNum),
          recipient: stationRecipient(station),
          columns: matrix?.columns ?? [],
          rows,
        },
      ];
    });
    return slotPages.length > 0 ? slotPages : null;
  }, [queries, slots, sheetDate]);

  return { queries, pages };
}

/**
 * The pickup lists of every station: of the chosen delivery day's `stations`,
 * and of the week's `weekSlots`. They load independently of the station on
 * screen, which may have nobody collecting.
 */
export function useAllStationsPickupPages({
  year,
  week,
  dayNumber,
  stations,
  weekSlots,
  enabled,
}: {
  year: number;
  week: number;
  dayNumber: number | null;
  stations: DeliveryStationOption[];
  weekSlots: WeekStationSlot[];
  enabled: boolean;
}) {
  const daySlots = useMemo<WeekStationSlot[]>(
    () =>
      dayNumber === null
        ? []
        : stations.map((station) => ({ dayNum: dayNumber, station })),
    [dayNumber, stations],
  );
  const day = useSlotPages(year, week, daySlots, enabled);
  const wholeWeek = useSlotPages(year, week, weekSlots, enabled);
  const queries = [...day.queries, ...wholeWeek.queries];

  return {
    dayPages: day.pages,
    weekPages: wholeWeek.pages,
    /** A station's list failed to load; a failed refetch keeps the list it has. */
    failed: queries.some((query) => query.isError && query.data === undefined),
    retry: () => {
      queries.forEach((query) => {
        if (query.isError) void query.refetch();
      });
    },
  };
}
