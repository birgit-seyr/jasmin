import dayjs from "dayjs";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useTranslation } from "react-i18next";
import { toApiDate } from "@shared/utils";
import { useCommissioningDeliveryToursList } from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningDeliveryToursListParams,
  CommissioningSharesDeliveryDaysListParams,
  DeliveryTourResponse,
} from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { SharesDeliveryDaySelector } from "@features/commissioning/selectors";
import {
  AutoSaveIndicator,
  DateRangeStatusLegend,
  DndGrid,
  DraggableChip,
  DroppableCell,
  ExplainerText,
  LoadFailedAlert,
  PageHeader,
  usePastelColorMap,
} from "@shared/ui";
import type { DndDragPayload, GridPos } from "@shared/ui";
import {
  useDeliveryStations,
  useSaveTourPlan,
  useShareDeliveryDays,
} from "@features/commissioning/hooks";
import type { DeliveryStationOption } from "@features/commissioning/hooks/useDeliveryStations";
import type { ShareDeliveryDayOption } from "@features/commissioning/hooks/useShareDeliveryDays";

type StationSlot = DeliveryStationOption | null;

// tourPlans is indexed [tourIndex (col)][positionIndex (row)]; a GridPos maps
// to tourPlans[pos.col][pos.row].
function buildTourData(tourPlans: StationSlot[][]) {
  return tourPlans
    .map((tour, tourIndex) => ({
      tour_number: tourIndex + 1,
      positions: tour
        .map((station, positionIndex) =>
          station
            ? { position: positionIndex + 1, delivery_station_id: station.value }
            : null,
        )
        .filter(Boolean) as { position: number; delivery_station_id: string }[],
    }))
    .filter((tour) => tour.positions.length > 0);
}

/** The plan resized to the grid, keeping the stops that still fit. */
function padTourPlans(
  tourPlans: StationSlot[][],
  numberOfTours: number,
  totalPositions: number,
): StationSlot[][] {
  return Array(numberOfTours)
    .fill(null)
    .map((_, tourIndex) =>
      Array(totalPositions)
        .fill(null)
        .map((_, i) => tourPlans[tourIndex]?.[i] || null),
    );
}

export default function DeliveryTours() {
  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const [selectedDay, setSelectedDay] = useState<string | null>(null);

  // The plan applies from next week on: weeks up to this one keep their tours.
  // Only the stations served on the day by then can take a stop.
  const planStart = useMemo(() => dayjs().isoWeekday(8), []);
  const deliveryStationsFilters = useMemo(() => {
    return selectedDay !== null
      ? {
          delivery_day: selectedDay,
          active_at_date_or_future: toApiDate(planStart)!,
        }
      : {};
  }, [selectedDay, planStart]);
  const {
    deliveryStations,
    loading: stationsLoading,
    failed: stationsFailed,
    retry: retryStations,
  } = useDeliveryStations(deliveryStationsFilters);

  // Ref to avoid putting deliveryStations in the transform/handler deps (the
  // hook returns a new array ref every render).
  const deliveryStationsRef = useRef<DeliveryStationOption[]>([]);
  useLayoutEffect(() => {
    deliveryStationsRef.current = deliveryStations;
  });
  const stationKey = deliveryStations.map((station) => station.value).join();

  const listParams = useMemo<CommissioningDeliveryToursListParams>(
    () => ({
      delivery_day: selectedDay!,
    }),
    [selectedDay],
  );
  const { savePlan, isSaving, isSavingDay, saveFailed } =
    useSaveTourPlan(selectedDay);

  // Not while a save of this day runs: read before the save lands, the plan
  // would come back without it. It is read again once the save is through.
  const {
    data: toursData,
    isLoadingError: toursFailed,
    refetch: refetchTours,
  } = useCommissioningDeliveryToursList(listParams, {
    query: {
      enabled: !!selectedDay && !isSavingDay,
    },
  });

  // The selected day's own tour count, out of every day the day picker
  // offers (ended ones too), and never fewer tours than the saved plan uses:
  // a stop the grid has no column for would be dropped by the next save.
  const everyDay = useShareDeliveryDays();
  const { toursByDay } = everyDay;
  const numberOfTours = useMemo(() => {
    const plannedTours = ((toursData ?? []) as DeliveryTourResponse[]).map(
      (tour) => tour.tour_number,
    );
    const dayTours = selectedDay ? (toursByDay[selectedDay] ?? 1) : 1;
    return Math.max(dayTours, ...plannedTours);
  }, [selectedDay, toursByDay, toursData]);

  const [tourPlans, setTourPlans] = useState<StationSlot[][]>([]);
  // Freshest plan for the DnD handler (it runs on DOM events, not in render).
  const tourPlansRef = useRef(tourPlans);
  useLayoutEffect(() => {
    tourPlansRef.current = tourPlans;
  }, [tourPlans]);
  // The day whose saved plan the grid holds. Every save replaces a day's whole
  // plan, so the grid takes edits only once it holds the selected day's.
  const [planDay, setPlanDay] = useState<string | null>(null);
  const canEdit = isOffice && planDay === selectedDay;

  // Another day starts from an empty grid, not the last day's plan, and the
  // grid follows the number of stations and tours.
  const gridShape = `${deliveryStations.length}:${numberOfTours}`;
  const [shapedFor, setShapedFor] = useState<{
    day: string | null;
    shape: string;
  } | null>(null);
  if (shapedFor?.day !== selectedDay || shapedFor?.shape !== gridShape) {
    setShapedFor({ day: selectedDay, shape: gridShape });
    const kept = shapedFor?.day === selectedDay ? tourPlans : [];
    setTourPlans(
      deliveryStations.length > 0
        ? padTourPlans(kept, numberOfTours, deliveryStations.length + 5)
        : kept,
    );
  }

  const assignedStationIds = useMemo(() => {
    const assignedIds = new Set<string>();
    tourPlans.forEach((tour) => {
      tour.forEach((station) => {
        if (station) {
          assignedIds.add(station.value);
        }
      });
    });
    return assignedIds;
  }, [tourPlans]);

  const stationIds = useMemo(
    () => deliveryStations.map((station) => station.value),
    [deliveryStations],
  );
  const stationColorMap = usePastelColorMap(stationIds);

  const shareDeliveryDaysParams =
    useMemo<CommissioningSharesDeliveryDaysListParams>(
      () => ({ active_at_date: toApiDate(dayjs())! }),
      [],
    );
  const futureShareDeliveryDaysParams =
    useMemo<CommissioningSharesDeliveryDaysListParams>(
      () => ({ active_at_date: toApiDate(dayjs())!, future: true }),
      [],
    );

  const activeDays = useShareDeliveryDays(shareDeliveryDaysParams);
  const { shareDeliveryDays: currentlyActiveDeliveryDays } = activeDays;
  const futureDays = useShareDeliveryDays(futureShareDeliveryDaysParams);
  const { shareDeliveryDays: futureDeliveryDays } = futureDays;

  const shareDeliveryDays = useMemo(() => {
    return [...currentlyActiveDeliveryDays, ...futureDeliveryDays];
  }, [currentlyActiveDeliveryDays, futureDeliveryDays]);

  // Make distinct by day_number, prioritizing records with valid_until null/blank
  const distinctShareDeliveryDays = useMemo(() => {
    const dayNumberMap = new Map<
      number | string | undefined,
      ShareDeliveryDayOption
    >();

    shareDeliveryDays.forEach((day) => {
      const existing = dayNumberMap.get(day.day_number);

      if (!existing) {
        dayNumberMap.set(day.day_number, day);
      } else {
        const currentHasNoValidUntil = !day.valid_until;
        const existingHasNoValidUntil = !existing.valid_until;

        if (currentHasNoValidUntil && !existingHasNoValidUntil) {
          dayNumberMap.set(day.day_number, day);
        }
      }
    });

    return Array.from(dayNumberMap.values());
  }, [shareDeliveryDays]);

  // The opening day is the first of today's days, else of the later ones,
  // picked once both lists are in so the order they answer in can't change it,
  // and no later one while today's failed to load.
  const openingDaysPending = activeDays.pending || futureDays.pending;
  const openingDay = activeDays.failed
    ? null
    : (distinctShareDeliveryDays[0]?.id ?? null);
  if (!openingDaysPending && selectedDay === null && openingDay !== null) {
    setSelectedDay(openingDay);
  }

  // Without the list of every day the grid can't know the day's tour count,
  // without an opening day there is no plan to show, and without the day's
  // stations or its saved tours the plan would look empty.
  const neededLoads =
    selectedDay === null
      ? [everyDay, activeDays, futureDays]
      : [
          everyDay,
          { failed: stationsFailed, refetch: retryStations },
          { failed: toursFailed, refetch: refetchTours },
        ];
  const failedLoads = neededLoads.filter((load) => load.failed);

  // The day picker lists every day, ended ones too, and falls back to the
  // first of them; the page picks its own opening day instead, so only a day
  // the user chooses (``onSharesDeliveryDayChange``) replaces it.
  const ignorePickerFallback = useCallback(() => {}, []);

  // Filter out already assigned stations
  const availableStations = useMemo(() => {
    return deliveryStations.filter(
      (station) => !assignedStationIds.has(station.value),
    );
  }, [deliveryStations, assignedStationIds]);

  // Transform API response into tour plans
  useEffect(() => {
    const stations = deliveryStationsRef.current;
    if (!toursData || stations.length === 0) return;

    const tours = toursData as DeliveryTourResponse[];
    const maxPositions = stations.length + 5;
    const emptyTourPlans: StationSlot[][] = Array(numberOfTours)
      .fill(null)
      .map(() => Array(maxPositions).fill(null));

    if (tours.length > 0) {
      tours.forEach((tour) => {
        const tourPlan = emptyTourPlans[tour.tour_number - 1];
        if (tourPlan) {
          tour.positions.forEach((position) => {
            const positionIndex = position.position - 1;
            if (positionIndex >= 0 && positionIndex < tourPlan.length) {
              const station = stations.find(
                (s) => s.value === position.delivery_station_id,
              );
              if (station) {
                tourPlan[positionIndex] = station;
              }
            }
          });
        }
      });
    }

    setTourPlans(emptyTourPlans);
    setPlanDay(selectedDay);
  }, [toursData, numberOfTours, stationKey, selectedDay]);

  // Only a genuine user edit (place / remove / move) should POST. The other
  // writers of tourPlans — padding the grid when the station or tour count
  // changes, and loading the saved plan from the API — must NOT trigger a
  // save. A ref the edit handlers set flags real edits, rather than trying to
  // time-gate the load/reshape effects (which is racy).
  const userEditedRef = useRef(false);

  useEffect(() => {
    if (!userEditedRef.current) return;
    userEditedRef.current = false;
    savePlan(buildTourData(tourPlans));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- saves only on a user edit, reading the day as of it
  }, [tourPlans]);

  // Place a chip: from the palette (unique — clears any existing copy) or moved
  // between cells (swaps if the target is occupied).
  const handlePlace = useCallback((payload: DndDragPayload, to: GridPos) => {
    const next = tourPlansRef.current.map((tour) => [...tour]);
    const toTour = next[to.col];
    if (!toTour) return;
    if (payload.from) {
      const fromTour = next[payload.from.col];
      const moved = fromTour?.[payload.from.row];
      // A pick-up kept over a day switch may point at a cell that holds another
      // station by now: move none rather than that one.
      if (!fromTour || moved?.value !== payload.chip.id) return;
      fromTour[payload.from.row] = toTour[to.row] ?? null;
      toTour[to.row] = moved;
    } else {
      const station = deliveryStationsRef.current.find(
        (s) => s.value === payload.chip.id,
      );
      // Picked up on a day that serves it, put down on one that doesn't.
      if (!station) return;
      next.forEach((tour) =>
        tour.forEach((slot, row) => {
          if (slot && slot.value === station.value) {
            tour[row] = null;
          }
        }),
      );
      toTour[to.row] = station;
    }
    userEditedRef.current = true;
    setTourPlans(next);
  }, []);

  const handleRemove = useCallback((pos: GridPos) => {
    userEditedRef.current = true;
    setTourPlans((prev) => {
      const next = prev.map((tour) => [...tour]);
      const tour = next[pos.col];
      if (tour) {
        tour[pos.row] = null;
      }
      return next;
    });
  }, []);

  const tableWidth = `${numberOfTours * 15 + 5}em`;

  return (
    <DndGrid onPlace={handlePlace} onRemove={handleRemove}>
      <div className="delivery-tours-page">
        <PageHeader
          title={t("commissioning.delivery_tours")}
          subtitle={t("commissioning.tour_plan_applies_from", {
            week: planStart.isoWeek(),
          })}
        />

        <SharesDeliveryDaySelector
          selectedSharesDeliveryDay={selectedDay}
          setSelectedSharesDeliveryDay={ignorePickerFallback}
          onSharesDeliveryDayChange={setSelectedDay}
        />
        <DateRangeStatusLegend />

        {failedLoads.length > 0 ? (
          <LoadFailedAlert
            onRetry={() => failedLoads.forEach((load) => void load.refetch())}
          />
        ) : (
          <div className="delivery-tours-layout">
            {/* Available Delivery Stations */}
            <div className="delivery-tours-palette">
              <h3>{t("commissioning.available_delivery_stations")}</h3>
              <div className="delivery-tours-palette-box">
                {availableStations.length === 0 ? (
                  <p className="color-text-tertiary text-center">
                    {stationsLoading || (selectedDay === null && openingDaysPending)
                      ? t("common.loading")
                      : deliveryStations.length === 0
                        ? t("commissioning.no_stations_available")
                        : t("commissioning.all_stations_assigned")}
                  </p>
                ) : (
                  availableStations.map((station) => (
                    <DraggableChip
                      key={station.value}
                      chip={{
                        id: station.value,
                        label: station.label,
                        color: stationColorMap.get(station.value),
                      }}
                      canDrag={canEdit}
                    />
                  ))
                )}
              </div>
            </div>

            {/* Tour Planning Table */}
            <div className="flex-1">
              <div className="flex-between">
                <h3>{t("commissioning.tour_planning")}</h3>
                <AutoSaveIndicator
                  saving={isSaving}
                  hasChanges={false}
                  failed={saveFailed}
                />
              </div>

              <table
                className="delivery-tours-grid-table"
                style={{ width: tableWidth }}
              >
                <thead>
                  <tr>
                    <th className="delivery-tours-th-position">
                      {t("delivery_stations.position")}
                    </th>
                    {Array.from({ length: numberOfTours }, (_, index) => (
                      <th key={`tour-${index}`} className="delivery-tours-th-tour">
                        {t("commissioning.tour_label", { number: index + 1 })}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {tourPlans[0]?.map((_, positionIndex) => (
                    <tr key={positionIndex}>
                      <td className="delivery-tours-pos-number">
                        {positionIndex + 1}
                      </td>
                      {Array.from({ length: numberOfTours }, (_, tourIndex) => {
                        const station =
                          tourPlans[tourIndex]?.[positionIndex] ?? null;
                        return (
                          <td key={`tour-${tourIndex}`} className="delivery-tours-cell">
                            <DroppableCell
                              pos={{ row: positionIndex, col: tourIndex }}
                              occupant={
                                station
                                  ? {
                                      id: station.value,
                                      label: station.label,
                                      color: stationColorMap.get(station.value),
                                    }
                                  : null
                              }
                              canEdit={canEdit}
                              emptyLabel={t("commissioning.drop_station_here")}
                              removeAriaLabelFor={(label) =>
                                t("commissioning.remove_station", { station: label })
                              }
                            />
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        <ExplainerText>
          {t("explainers.delivery_tours")}
        </ExplainerText>
      </div>
    </DndGrid>
  );
}
