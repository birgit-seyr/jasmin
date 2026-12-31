import { useQueries } from "@tanstack/react-query";
import { useMemo } from "react";
import { getCommissioningPackingListStationContentsRetrieveQueryOptions } from "@shared/api/generated/commissioning/commissioning";
import type { PackingModeEnum } from "@shared/api/generated/models";
import {
  useNumberFormat,
  useOrganicGate,
  useTenant,
  useTenantLanguageT,
} from "@hooks/index";
import { getShareTypeVariationSizeLabelPure } from "@hooks/useShareTypeVariationSizeOptions";
import { getVegetableSizeLabelPure } from "@hooks/useVegetableSizeOptions";
import { isWeekInPast, removePurchasedSuffix } from "@shared/utils";
import {
  buildStationContentsCards,
  marksPackingKind,
  type StationContentsPage,
} from "../utils/stationContents";
import { useStationSheetLabels } from "./useStationSheetLabels";

/** One station on one of the week's delivery days. */
export interface StationContentsSlot {
  dayNumber: number;
  stationId: string;
  stationName: string;
}

/**
 * The station notices of the given slots: one page per slot whose station has
 * shares collected that day, in the slots' order. None for no slots, and null
 * until every slot's contents are in.
 */
export function useStationContentsPages(
  year: number,
  week: number,
  slots: StationContentsSlot[],
) {
  const tenantT = useTenantLanguageT();
  const { getSetting } = useTenant();
  const { format } = useNumberFormat();
  const { sheetDate } = useStationSheetLabels(year, week);
  const { enabled: marksOrganic, controlNumber } = useOrganicGate();
  const packingMode = getSetting("packing_mode", "BOXES") as PackingModeEnum;
  const showsSellers = Boolean(
    getSetting("show_seller_name_of_share_article_in_share_for_member_on_page"),
  );
  const isPast = isWeekInPast(year, week);

  const queries = useQueries({
    queries: slots.map((slot) =>
      getCommissioningPackingListStationContentsRetrieveQueryOptions({
        year,
        delivery_week: week,
        day_number: slot.dayNumber,
        delivery_station: slot.stationId,
        is_past: isPast,
      }),
    ),
  });

  const pages = useMemo<StationContentsPage[] | null>(() => {
    if (queries.some((query) => query.data === undefined)) return null;
    const labels = {
      marksOrganic,
      showsSellers,
      // Members don't read that an article was bought in.
      articleName: (name: string) => removePurchasedSuffix(name, tenantT),
      shareSizeLabel: (size: string) =>
        getShareTypeVariationSizeLabelPure(size, tenantT),
      articleSizeLabel: (size: string) =>
        getVegetableSizeLabelPure(size, tenantT),
      // Every unit an amount can come in, grams too: the unit options offer
      // only the ones an article is planned in.
      unitLabel: (unit: string) => tenantT(`commissioning.units.${unit}`),
      format,
    };
    return slots.flatMap((slot, index) => {
      const cards = buildStationContentsCards(
        queries[index]?.data?.shares ?? [],
        labels,
      );
      if (cards.length === 0) return [];
      return [
        {
          key: `${slot.dayNumber}-${slot.stationId}`,
          stationName: slot.stationName,
          sheetDate: sheetDate(slot.dayNumber),
          marksKind: marksPackingKind(packingMode),
          organicControlNumber: controlNumber,
          cards,
        },
      ];
    });
  }, [
    slots,
    queries,
    packingMode,
    marksOrganic,
    showsSellers,
    controlNumber,
    sheetDate,
    format,
    tenantT,
  ]);

  return {
    pages,
    /** A slot's contents failed to load; a failed refetch keeps what it has. */
    failed: queries.some((query) => query.isError && query.data === undefined),
    retry: () => {
      queries.forEach((query) => {
        if (query.isError) void query.refetch();
      });
    },
  };
}
