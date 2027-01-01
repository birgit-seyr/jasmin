import dayjs from "dayjs";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  useCommissioningPackingListBoxesMatrixRetrieve,
  useCommissioningPackingListMemberAmountsRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningPackingListBoxesMatrixRetrieveParams,
  CommissioningPackingListMemberAmountsRetrieveParams,
  CommissioningSharesDeliveryDaysListParams,
  PackingBoxesMatrixColumn,
  PackingBoxesMatrixRow,
} from "@shared/api/generated/models";
import { DaySelector, WeekSelector } from "@shared/selectors";
import {
  DeliveryStationSelector,
  PackingStationSelector,
  TourSelector,
} from "@features/commissioning/selectors";
import { EmptyHint, MobileStack, PageHeader } from "@shared/ui";
import {
  EditableTable,
  READ_ONLY_PERMISSION,
  SUMMARY_ROW_STYLE,
  wrapApiFunctions,
} from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  SummaryRow,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  useBoxCombinationColumns,
  useDeliveryStationOfDay,
  useDeliveryStations,
  usePackingBaseColumns,
  usePackingStationCount,
  useShareContentGranularity,
  useShareDeliveryDays,
  useListedDeliveryDay,
  withBackupSublines,
} from "@features/commissioning/hooks";
import type { ShareDeliveryDayOption } from "@features/commissioning/hooks/useShareDeliveryDays";
import {
  PackingListBoxesCountCard,
  PackingListBoxesMobileCard,
} from "@features/commissioning/components/mobileCards";
import ShareWeightsSection from "@features/commissioning/components/ShareWeightsSection";
import PackingListBoxesExplainer from "@features/commissioning/components/PackingListBoxesExplainer";
import { PackingBoxesMatrixPDFGenerator } from "@features/commissioning/pdfs";
import {
  backupCellText,
  rowBackups,
} from "@features/commissioning/utils/packingBackups";
import {
  useIsMobile,
  useNumberFormat,
  useTenant,
  useYearWeekState,
} from "@hooks/index";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import {
  activeAtDateForWeek,
  amountCellText,
  formatDayLabel,
  formatShareAmount,
  formatWeekLabel,
  generatePdfFilename,
  getDayName,
  isWeekInPast,
} from "@shared/utils";

/** The matrix the page shows: the boxes of each combination, or — for a farm
 *  that uploads its weekly share amounts — the amounts per share. */
function usePackingMatrix(
  params: CommissioningPackingListBoxesMatrixRetrieveParams,
  { enabled, usesExternalDemand }: { enabled: boolean; usesExternalDemand: boolean },
) {
  const boxesQuery = useCommissioningPackingListBoxesMatrixRetrieve(params, {
    query: { enabled: enabled && !usesExternalDemand },
  });
  const memberQuery = useCommissioningPackingListMemberAmountsRetrieve(
    params as CommissioningPackingListMemberAmountsRetrieveParams,
    { query: { enabled: enabled && usesExternalDemand } },
  );
  const query = usesExternalDemand ? memberQuery : boxesQuery;
  return {
    data: query.data,
    isFetching: query.isFetching,
    isError: query.isError,
    refetch: query.refetch,
  };
}

/**
 * Which part of the delivery day the list covers. The tenant's ShareContent
 * granularity decides it — not scoped to a share type, since the matrix spans
 * every share type: the whole day when every station gets the same amounts
 * (days_ok); one of the day's tours when the amounts are tour- but not
 * day-consistent and the day has several tours; and otherwise one of the
 * day's stations, which is also asked for while the granularity is loading.
 */
function usePackingScope({
  year,
  week,
  dayNumber,
  dayRecord,
}: {
  year: number;
  week: number | null;
  dayNumber: number | null;
  dayRecord: ShareDeliveryDayOption | undefined;
}) {
  const tenantT = useTenantLanguageT();
  const [selectedTour, setSelectedTour] = useState<number | "all" | null>("all");
  const { daysOk, toursOk } = useShareContentGranularity({
    year,
    delivery_week: week ?? undefined,
    day_number: dayNumber ?? undefined,
  });

  // The tours the day's stations sit on that week, which need not start at 1.
  const dayTours = useMemo(
    () => [...(dayRecord?.used_tours ?? [])].sort((a, b) => a - b),
    [dayRecord],
  );
  const tourSelectorActive = !daysOk && Boolean(toursOk) && dayTours.length > 1;
  const needsStation = !daysOk && !toursOk;

  // The tour picker offers only the day's tours, so the list asks for one of
  // them from the start: the first until another is picked, and the first
  // again when the picked one isn't among the day's or none is picked.
  const effectiveTour = useMemo<number | undefined>(() => {
    if (!tourSelectorActive) return undefined;
    return typeof selectedTour === "number" && dayTours.includes(selectedTour)
      ? selectedTour
      : dayTours[0];
  }, [tourSelectorActive, selectedTour, dayTours]);

  // The station is checked only while one is asked for, so a farm whose
  // stations all get the same amounts loads no station list.
  const stationDayId = needsStation ? (dayRecord?.id ?? null) : null;
  // The stations the day served in that week.
  const activeAtDate = activeAtDateForWeek(year, week);
  const [selectedDeliveryStation, setSelectedDeliveryStation, isStationOfDay] =
    useDeliveryStationOfDay(stationDayId, {
      selectFirst: false,
      activeAtDate,
    });
  // The same list the station check reads, for the picked station's name.
  const { deliveryStations } = useDeliveryStations({
    delivery_day: stationDayId ?? undefined,
    active_at_date: activeAtDate,
  });
  const selectedStationName = deliveryStations.find(
    (station) => station.value === selectedDeliveryStation,
  )?.label;
  // The tour or station the list covers, where it covers only part of the day.
  const partOfDayLabel =
    effectiveTour !== undefined
      ? tenantT("commissioning.tour_number", { number: effectiveTour })
      : needsStation
        ? selectedStationName
        : undefined;

  return {
    tourSelectorActive,
    needsStation,
    selectedTour,
    setSelectedTour,
    effectiveTour,
    selectedDeliveryStation,
    setSelectedDeliveryStation,
    partOfDayLabel,
    /** No station is asked for, or one of the day's is picked. */
    scopeComplete: !needsStation || isStationOfDay,
  };
}

/** One packing station's articles, or every station's. The import matrix
 *  reads no station, so a farm uploading its share amounts gets no choice. */
function usePackingStationChoice(usesExternalDemand: boolean) {
  const tenantT = useTenantLanguageT();
  const packingStationCount = usePackingStationCount();
  const picksPackingStation = packingStationCount > 1 && !usesExternalDemand;
  const [selectedPackingStation, setSelectedPackingStation] = useState<
    number | null
  >(null);
  const packingStation = picksPackingStation ? selectedPackingStation : null;
  const packingStationLabel =
    packingStation !== null
      ? tenantT("commissioning.packing_station_number", { number: packingStation })
      : undefined;
  return {
    packingStationCount,
    picksPackingStation,
    selectedPackingStation,
    setSelectedPackingStation,
    packingStation,
    packingStationLabel,
  };
}

/**
 * Packing boxes MATRIX.
 *
 * Columns are the distinct box COMBINATIONS that actually occur — a base box
 * (non-additional share) plus the add-ons ("Zusatz") packed into it — derived
 * server-side from the week's subscriptions. Each combination header shows the
 * base size with a superscript badge per add-on (short_name size). Rows are
 * share_articles; each cell is the per-box quantity of that article in that
 * combination. The pinned first row is the box count per combination.
 *
 * Scope: the tenant's ShareContent granularity decides which scope selector
 * is needed — nothing when every day has the same amounts (days_ok), a tour
 * selector when amounts are tour- but not day-consistent, and a required
 * delivery-station selector otherwise. The count row follows whichever scope
 * is active.
 */
export default function PackingListBoxes() {
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const { getSetting, tenantName, logoUrl } = useTenant();
  const isMobile = useIsMobile();

  // Shared identity columns (article / unit / size + note).
  const { baseColumns, noteColumn, withUnitSizeLabels } =
    usePackingBaseColumns();

  const showSize = Boolean(getSetting("show_size_column"));
  // Import-shares tenants have no ShareDelivery rows, so the box-combination
  // matrix is empty. Fall back to the flat per-variation matrix (member amounts,
  // ShareContent-based) — same {columns, rows} shape, just add_ons-empty columns.
  const usesExternalDemand = getSetting(
    "uploads_weekly_share_amount",
    false,
  ) as boolean;

  // --- Filters (scope). No ShareType selector — all share types at once. ---
  const {
    selectedYear,
    setSelectedYear,
    selectedWeek,
    setSelectedWeek,
  } = useYearWeekState();

  const isPast = useMemo(
    () => isWeekInPast(selectedYear, selectedWeek),
    [selectedYear, selectedWeek],
  );

  const shareDeliveryDaysParams =
    useMemo<CommissioningSharesDeliveryDaysListParams>(
      () => ({
        active_at_date: activeAtDateForWeek(selectedYear, selectedWeek),
        need_info_on_tours: true,
      }),
      [selectedYear, selectedWeek],
    );
  const {
    dayNumbers,
    shareDeliveryDayOf,
    failed: deliveryDaysFailed,
    refetch: refetchDeliveryDays,
  } = useShareDeliveryDays(shareDeliveryDaysParams);

  // Opens on today's weekday when it is a delivery day.
  const [selectedDeliveryDay, setSelectedDeliveryDay] = useListedDeliveryDay(
    dayNumbers,
    dayjs().isoWeekday() - 1,
  );

  const selectedDayRecord = shareDeliveryDayOf(selectedDeliveryDay);
  const selectedDeliveryDayId = selectedDayRecord?.id ?? null;

  const {
    tourSelectorActive,
    needsStation,
    selectedTour,
    setSelectedTour,
    effectiveTour,
    selectedDeliveryStation,
    setSelectedDeliveryStation,
    partOfDayLabel,
    scopeComplete,
  } = usePackingScope({
    year: selectedYear,
    week: selectedWeek,
    dayNumber: selectedDeliveryDay,
    dayRecord: selectedDayRecord,
  });
  const {
    packingStationCount,
    picksPackingStation,
    selectedPackingStation,
    setSelectedPackingStation,
    packingStation,
    packingStationLabel,
  } = usePackingStationChoice(usesExternalDemand);

  // The part of the day the list covers, and the packing station whose
  // articles it lists.
  const scope =
    [partOfDayLabel, packingStationLabel].filter(Boolean).join(" · ") ||
    undefined;

  // While the delivery days failed to load, the selected day is only today's
  // weekday, which need not be one of them.
  const queryEnabled =
    !deliveryDaysFailed && selectedDeliveryDay !== null && scopeComplete;

  const matrixParams =
    useMemo<CommissioningPackingListBoxesMatrixRetrieveParams>(
      () => ({
        year: selectedYear,
        delivery_week: selectedWeek,
        day_number: selectedDeliveryDay ?? 0,
        delivery_station: needsStation
          ? (selectedDeliveryStation ?? undefined)
          : undefined,
        tour: effectiveTour,
        is_past: isPast,
        // The boxes matrix leaves out the sizes packed loose.
        is_packed_bulk: false,
        packing_station: packingStation ?? undefined,
      }),
      [
        selectedYear,
        selectedWeek,
        selectedDeliveryDay,
        needsStation,
        selectedDeliveryStation,
        effectiveTour,
        isPast,
        packingStation,
      ],
    );

  const { data, isFetching, isError, refetch } = usePackingMatrix(matrixParams, {
    enabled: queryEnabled,
    usesExternalDemand,
  });

  const matrixColumns = useMemo<PackingBoxesMatrixColumn[]>(
    () => data?.columns ?? [],
    [data],
  );

  const rows = useMemo<TableRecord[]>(
    () =>
      withUnitSizeLabels(
        (data?.rows ?? []).map(
          (row: PackingBoxesMatrixRow) =>
            ({ ...row, key: row.id }) as TableRecord,
        ),
      ),
    [data, withUnitSizeLabels],
  );

  // A cell is an article's amount in one box of a combination, often a
  // fraction: shown at its unit's precision in the tenant's number format, on
  // screen, on the phone and on paper alike.
  const { format, separators } = useNumberFormat();
  const amountText = useCallback(
    (value: unknown, record: Record<string, unknown>) =>
      amountCellText(
        value,
        record.unit as string | undefined,
        format,
        formatShareAmount,
      ),
    [format],
  );
  const renderAmounts = useCallback(
    (value: unknown, record: TableRecord, _index: number, columnKey: string) =>
      withBackupSublines(
        amountText(value, record),
        rowBackups(record).map((backup) =>
          backupCellText(backup, columnKey, amountText, t),
        ),
      ),
    [amountText, t],
  );

  // --- Combination columns (grouped by base share_type) — the SAME columns
  // the delivery-station member matrix uses. ---
  const comboColumns = useBoxCombinationColumns(matrixColumns, {
    renderCell: renderAmounts,
  });

  const columns = useMemo<EditableColumnConfig<TableRecord>[]>(
    () => [...baseColumns, ...comboColumns, noteColumn],
    [baseColumns, comboColumns, noteColumn],
  );

  // --- Pinned count row (boxes per combination in the current scope) ---
  // The flat per-variation (import) matrix carries per-share amounts, not box
  // counts, so it has no count row.
  const summaryRows = useMemo<SummaryRow[]>(
    () =>
      usesExternalDemand
        ? []
        : [
            {
              label: t("commissioning.box_count"),
              columns: matrixColumns.map((col) => col.key),
              // Strings so the summary renders "12", not the "12.00" path.
              data: Object.fromEntries(
                matrixColumns.map((col) => [col.key, String(col.count)]),
              ),
              style: SUMMARY_ROW_STYLE,
            },
          ],
    [matrixColumns, t, usesExternalDemand],
  );

  const apiFunctions = useMemo<ApiFunctions>(() => wrapApiFunctions({}), []);

  const dayName =
    selectedDeliveryDay !== null ? getDayName(selectedDeliveryDay, tenantT) : "";
  const pdfFilename = generatePdfFilename([
    tenantT("commissioning.packing_list_boxes"),
    selectedYear,
    formatWeekLabel(selectedWeek, tenantT),
    formatDayLabel(selectedDeliveryDay, tenantT),
    packingStationLabel,
  ]);

  // The matrix ran but produced no combination columns (no share type
  // variations for this scope) → show the warning instead of an empty grid.
  // A failed load is shown as such, never as a day without deliveries.
  const loadFailed = queryEnabled && !isFetching && isError;
  const noColumns =
    queryEnabled && !isFetching && !isError && matrixColumns.length === 0;

  return (
    <div>
      <PageHeader title={t("commissioning.packing_list_boxes")} />

      <MobileStack>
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
        {tourSelectorActive && (
          <TourSelector
            selectedTour={selectedTour}
            setSelectedTour={setSelectedTour}
            delivery_day={selectedDeliveryDayId}
            selectedYear={selectedYear}
            selectedWeek={selectedWeek}
          />
        )}
        {needsStation && (
          <DeliveryStationSelector
            selectedDeliveryStation={selectedDeliveryStation}
            setSelectedDeliveryStation={setSelectedDeliveryStation}
            delivery_day={selectedDeliveryDayId}
            active_at_date={activeAtDateForWeek(selectedYear, selectedWeek)}
          />
        )}
      </MobileStack>
      {picksPackingStation && (
        <div className="mt-1em">
          <PackingStationSelector
            selectedPackingStation={selectedPackingStation}
            setSelectedPackingStation={setSelectedPackingStation}
            count={packingStationCount}
          />
        </div>
      )}

      {!isMobile && (
        <div className="section-divider flex-row gap-1em">
          <PackingBoxesMatrixPDFGenerator
            columns={matrixColumns.length ? matrixColumns : null}
            data={rows.length ? rows : null}
            tenant={{ name: tenantName, logoUrl }}
            year={selectedYear}
            week={selectedWeek}
            dayName={dayName}
            scope={scope}
            showSize={showSize}
            // Flat per-variation (import) matrix has no box counts.
            showCountRow={!usesExternalDemand}
            cellText={amountText}
            decimalMark={separators.decimalChar}
            filename={pdfFilename}
            buttonText={t("download.packing_list")}
            t={tenantT}
          />
        </div>
      )}

      {isMobile && !usesExternalDemand && matrixColumns.length > 0 && (
        <PackingListBoxesCountCard groups={comboColumns} columns={matrixColumns} />
      )}

      {noColumns ? (
        <EmptyHint>{t("commissioning.packing_list_no_columns")}</EmptyHint>
      ) : (
        <EditableTable
          key={`${selectedYear}-${selectedWeek}-${selectedDeliveryDay}-${selectedDeliveryStation}-${effectiveTour}`}
          columns={columns}
          apiFunctions={apiFunctions}
          initialData={rows}
          loading={isFetching}
          loadError={deliveryDaysFailed || loadFailed}
          onRetry={() => void (deliveryDaysFailed ? refetchDeliveryDays() : refetch())}
          permissions={READ_ONLY_PERMISSION}
          summaryRows={summaryRows}
          summaryPosition="bottom"
          summaryLabelColumnIndex={0}
          className="w-max custom-jasmin-table"
          renderMobileCard={(record) => (
            <PackingListBoxesMobileCard
              record={record}
              groups={comboColumns}
              columns={matrixColumns}
              amountText={amountText}
            />
          )}
        />
      )}
      {!isMobile && (
        <PackingListBoxesExplainer importsShareAmounts={usesExternalDemand} />
      )}
      <ShareWeightsSection
        year={selectedYear}
        week={selectedWeek}
        deliveryDayId={selectedDeliveryDayId}
      />
    </div>
  );
}
