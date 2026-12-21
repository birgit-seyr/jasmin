import {
  useBoxCombinationColumns,
  useDeliveryStations,
  useShareDeliveryDays,
  useShareTypeVariations,
} from "@features/commissioning/hooks";
import OpenDeliveryStationButton from "@features/commissioning/components/OpenDeliveryStationButton";
import { DeliveryStationsOverviewPDFGenerator } from "@features/commissioning/pdfs";
import { filterBulkComboColumns } from "@features/commissioning/utils/filterBulkComboColumns";
import {
  useNumberFormat,
  useShareTypeVariationSizeOptions,
  useTenant,
  useYearWeekState,
} from "@hooks/index";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import { useCommissioningDeliveryStationToursOverviewRetrieve } from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningDeliveryStationToursOverviewRetrieveParams,
  PackingBoxesMatrixColumn,
  PackingModeEnum,
  ShareTypeVariationMetadata,
  StationOverview,
  TourOverview,
} from "@shared/api/generated/models";
import { DaySelector, WeekSelector } from "@shared/selectors";
import {
  EmptyHint,
  ExplainerText,
  LoadingState,
  PageHeader,
  PastWarningMessage,
} from "@shared/ui";
import { ReadOnlyReportTable } from "@shared/tables";
import {
  activeAtDateForWeek,
  formatDayLabel,
  formatWeekLabel,
  generatePdfFilename,
  getDayName,
} from "@shared/utils";
import { widthForNames } from "@shared/utils/nameColumnWidth";
import type { TableColumnsType } from "antd";
import type { TFunction } from "i18next";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

/** A station's count under one column key; the generated type leaves those keys out. */
const countAt = (station: StationOverview, key: string) =>
  Number((station as unknown as Record<string, unknown>)[key]);

/** The day itself when listed, else the first listed day, else none. */
const listedDayOf = (day: number | null, dayNumbers: number[]) =>
  dayNumbers.some((listed) => listed === day) ? day : (dayNumbers[0] ?? null);

// Flat per-variation columns (grouped by share type) for import-shares tenants:
// they have no box combinations, so the tour table shows one column per active
// share_type_variation. Each cell is that variation's box count at the station
// (the demand-service-backed ``variation_<id>`` value, which works in both modes).
function useVariationColumns(
  variations: ShareTypeVariationMetadata[],
): TableColumnsType<StationOverview> {
  const { format } = useNumberFormat();
  const { getShareTypeVariationSizeLabel } = useShareTypeVariationSizeOptions();

  return useMemo(() => {
    const groups = new Map<
      string,
      { name: string; vars: ShareTypeVariationMetadata[] }
    >();
    for (const variation of variations) {
      const group = groups.get(variation.share_type_id) ?? {
        name: variation.share_type_name,
        vars: [],
      };
      group.vars.push(variation);
      groups.set(variation.share_type_id, group);
    }
    return [...groups.values()].map((group) => ({
      title: group.name,
      align: "center" as const,
      children: group.vars.map((variation) => ({
        title: variation.size
          ? getShareTypeVariationSizeLabel(variation.size, variation.size_name)
          : variation.display_name,
        dataIndex: variation.key,
        key: variation.key,
        align: "center" as const,
        width: widthForNames("5em", [variation.size_name]),
        render: (value: unknown) => {
          const count = Number(value);
          return Number.isFinite(count) && count !== 0 ? format(count, 0) : "";
        },
      })),
    }));
  }, [variations, format, getShareTypeVariationSizeLabel]);
}

/**
 * The tours that still deliver once the bulk-packed share sizes are left out:
 * a box tour keeps only its other kinds of box, and a tour left with none —
 * or, for a farm that uploads its share amounts, with no share of another
 * size at any of its stations — is dropped from the screen and the PDF alike.
 */
function toursWithoutBulk(
  tours: TourOverview[],
  bulkVariationIds: ReadonlySet<string>,
  variations: ShareTypeVariationMetadata[],
  usesExternalDemand: boolean,
): TourOverview[] {
  if (usesExternalDemand) {
    return tours.filter((tour) =>
      tour.stations.some((station) =>
        variations.some((variation) => {
          const count = countAt(station, variation.key);
          return Number.isFinite(count) && count !== 0;
        }),
      ),
    );
  }
  return tours
    .map((tour) => ({
      ...tour,
      columns: filterBulkComboColumns(tour.columns, bulkVariationIds),
    }))
    .filter((tour) => tour.columns.length > 0);
}

// One tour's table: rows = stations, columns = THAT tour's box combinations.
// Each tour carries its own columns (they differ across tours), so the
// combination-column hook runs per tour, inside this child component.
function TourTable({
  tourNumber,
  columns: matrixColumns,
  stations,
  variationColumns,
  usesExternalDemand,
  t,
}: {
  tourNumber: number;
  columns: PackingBoxesMatrixColumn[];
  stations: StationOverview[];
  variationColumns: TableColumnsType<StationOverview>;
  usesExternalDemand: boolean;
  t: TFunction;
}) {
  const comboColumns = useBoxCombinationColumns(matrixColumns);

  const columns = useMemo<TableColumnsType<StationOverview>>(
    () => [
      {
        title: t("commissioning.delivery_station"),
        dataIndex: "delivery_station_short_name",
        key: "delivery_station_short_name",
        align: "left",
        width: "16em",
        fixed: "left",
        render: (text: string, record: StationOverview) => (
          <>
            <strong>{text || record.delivery_station_name || "-"}</strong>
            <OpenDeliveryStationButton
              deliveryStationId={record.delivery_station_id}
            />
          </>
        ),
      },
      // Import tenants have no combinations → show flat per-variation columns.
      ...(usesExternalDemand
        ? variationColumns
        : (comboColumns as unknown as TableColumnsType<StationOverview>)),
    ],
    [comboColumns, usesExternalDemand, variationColumns, t],
  );

  return (
    <div className="delivery-stations-overview__tour">
      <h3>{t("commissioning.tour_number", { number: tourNumber })}</h3>
      <ReadOnlyReportTable
        columns={columns}
        dataSource={stations}
        pagination={false}
        className="custom-jasmin-table w-max"
        rowKey="delivery_station_day_id"
        bordered
      />
    </div>
  );
}

export default function DeliveryStationsOverview() {
  const { selectedYear, setSelectedYear, selectedWeek, setSelectedWeek } =
    useYearWeekState();
  const [selectedDeliveryDay, setSelectedDeliveryDay] = useState<number | null>(
    null,
  );

  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const { getSetting, tenantName, logoUrl } = useTenant();
  const usesExternalDemand = getSetting(
    "uploads_weekly_share_amount",
    false,
  ) as boolean;

  // Derived in the same render as the week, so the days listed are never
  // another week's.
  const shareDeliveryDaysFilters = useMemo(
    () => ({ active_at_date: activeAtDateForWeek(selectedYear, selectedWeek) }),
    [selectedYear, selectedWeek],
  );

  const {
    dayNumbers,
    shareDeliveryDayOf,
    pending: daysPending,
    noDaysListed: weekHasNoDays,
    error: daysError,
  } = useShareDeliveryDays(shareDeliveryDaysFilters);

  // Once the week's days are in, the pick is one of them: a listed pick stays,
  // anything else becomes the first day, and a week without days leaves none.
  const listedDay = listedDayOf(selectedDeliveryDay, dayNumbers);
  if (!daysPending && listedDay !== selectedDeliveryDay) {
    setSelectedDeliveryDay(listedDay);
  }

  // A day picked in another week stays picked until this week's days arrive
  // and may not be one of them, so the tours are asked for only once it is.
  const dayInWeek =
    selectedDeliveryDay !== null &&
    dayNumbers.some((day) => day === selectedDeliveryDay);

  // The day's stations tell a day that serves none apart from one with
  // nothing to deliver.
  const selectedDeliveryDayId =
    shareDeliveryDayOf(selectedDeliveryDay)?.id ?? null;
  const { noStationsListed } = useDeliveryStations(
    selectedDeliveryDayId
      ? {
          delivery_day: selectedDeliveryDayId,
          active_at_date: shareDeliveryDaysFilters.active_at_date,
        }
      : {},
  );

  // The retrieve-params type marks year/delivery_week/day_number as
  // required. We always return a fully-typed object (with 0 placeholders
  // when not ready) and gate the actual request with `enabled` below.
  const queryParams =
    useMemo<CommissioningDeliveryStationToursOverviewRetrieveParams>(
      () => ({
        year: selectedYear,
        delivery_week: selectedWeek,
        day_number: selectedDeliveryDay ?? 0,
      }),
      [selectedYear, selectedWeek, selectedDeliveryDay],
    );

  const {
    data: responseData,
    isSuccess: toursLoaded,
    isError: toursFailed,
  } = useCommissioningDeliveryStationToursOverviewRetrieve(queryParams, {
    query: { enabled: dayInWeek && selectedWeek != null },
  });

  // Day-wide variation metadata (import tenants render these as flat columns).
  const rawVariations = useMemo<ShareTypeVariationMetadata[]>(
    () => responseData?.variations ?? [],
    [responseData?.variations],
  );

  // Loose-packed sizes belong on the bulk packing list, not the tour /
  // delivery box lists, so the ones flagged loose are left out here, a past
  // week's too; a farm whose sizes are all loose ("bulk") has no tours. The
  // tour metadata carries no ``is_packed_bulk`` flag, so it comes from the
  // variations list.
  const packingMode = getSetting("packing_mode", "BOXES") as PackingModeEnum;
  const { shareTypeVariations: bulkVariations, loading: bulkLoading } =
    useShareTypeVariations({ is_packed_bulk: true });
  const bulkVariationIds = useMemo(
    () => new Set(bulkVariations.map((variation) => String(variation.id))),
    [bulkVariations],
  );
  const variations = useMemo<ShareTypeVariationMetadata[]>(
    () => rawVariations.filter((v) => !bulkVariationIds.has(String(v.id))),
    [rawVariations, bulkVariationIds],
  );
  const variationColumns = useVariationColumns(variations);

  // The bulk filter runs before a tour counts as delivering, so the on-screen
  // tables and the PDF both see only the tours left with something to deliver.
  const tours = useMemo<TourOverview[]>(
    () =>
      packingMode === "BULK"
        ? []
        : toursWithoutBulk(
            responseData?.tours ?? [],
            bulkVariationIds,
            variations,
            usesExternalDemand,
          ),
    [
      packingMode,
      responseData?.tours,
      bulkVariationIds,
      variations,
      usesExternalDemand,
    ],
  );

  const showTours = dayInWeek && toursLoaded && !bulkLoading;
  // A failed load is reported by the app's error toast, not as an empty day.
  const showSpinner =
    !showTours && !weekHasNoDays && !daysError && !toursFailed;

  return (
    <div>
      <PageHeader
        title={t("commissioning.tour_lists")}
        subtitle={t("commissioning.tour_lists_subtitle")}
      />

      <WeekSelector
        selectedYear={selectedYear}
        setSelectedYear={setSelectedYear}
        selectedWeek={selectedWeek}
        setSelectedWeek={setSelectedWeek}
      />

      <DaySelector
        selectedDay={selectedDeliveryDay}
        setSelectedDay={setSelectedDeliveryDay}
        selectedWeek={selectedWeek}
        selectedYear={selectedYear}
        days={dayNumbers}
        suffix={t("commissioning.delivery_day")}
      />

      {/* PDF Download — combination-based, so only for subscription tenants
          (import tenants have no combos; the on-page flat view covers them). */}
      {showTours && tours.length > 0 && !usesExternalDemand && (
        <div className="delivery-stations-overview__pdf">
          <DeliveryStationsOverviewPDFGenerator
            tours={tours.map((tour) => ({
              tour_number: tour.tour_number,
              columns: tour.columns,
              stations: tour.stations,
            }))}
            tenant={{ name: tenantName, logoUrl }}
            year={selectedYear}
            week={selectedWeek}
            dayName={
              selectedDeliveryDay !== null
                ? getDayName(selectedDeliveryDay, tenantT)
                : ""
            }
            filename={generatePdfFilename([
              tenantT("commissioning.deliveries_overview"),
              selectedYear,
              formatWeekLabel(selectedWeek, tenantT),
              formatDayLabel(selectedDeliveryDay, tenantT),
            ])}
            buttonText={t("download.deliveries_overview")}
            t={tenantT}
          />
        </div>
      )}

      {showTours &&
        tours.map((tour) => (
          <TourTable
            key={tour.tour_number}
            tourNumber={tour.tour_number}
            columns={tour.columns}
            stations={tour.stations}
            variationColumns={variationColumns}
            usesExternalDemand={usesExternalDemand}
            t={t}
          />
        ))}

      {showTours &&
        tours.length === 0 &&
        (noStationsListed ? (
          <PastWarningMessage>
            {t("commissioning.no_station_days")}
          </PastWarningMessage>
        ) : (
          <EmptyHint>{t("commissioning.packing_list_no_columns")}</EmptyHint>
        ))}

      {weekHasNoDays && (
        <EmptyHint>{t("commissioning.no_delivery_days_in_week")}</EmptyHint>
      )}

      {showSpinner && <LoadingState />}

      <ExplainerText title={t("common.info")}>
        {t("explainers.delivery_stations_overview")}
      </ExplainerText>
    </div>
  );
}
