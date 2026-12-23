import { useQueries } from "@tanstack/react-query";
import { Checkbox } from "antd";
import type { TableColumnsType } from "antd";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  getCommissioningShareDeliveryDetailsMatrixRetrieveQueryOptions,
  useCommissioningShareDeliveryDetailsMatrixRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningShareDeliveryDetailsMatrixRetrieveParams,
  PackingModeEnum,
  PackingBoxesMatrixColumn,
  StationMemberMatrix,
} from "@shared/api/generated/models";
import {
  DownloadScopeSection,
  ImportSharesModeBanner,
  StationDeliveryNoteChoice,
} from "@features/commissioning/components";
import {
  DeliveryStationDetailsPDFGenerator,
  StationPickupWeeksPDFGenerator,
} from "@features/commissioning/pdfs";
import type { StationPageData } from "@features/commissioning/pdfs/exports/DeliveryStationDetailsPDF";
import { DaySelector, WeekSelector } from "@shared/selectors";
import { DeliveryStationSelector } from "@features/commissioning/selectors";
import OpenMemberButton from "@features/members/components/OpenMemberButton";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";
import {
  EmptyHint,
  ExplainerText,
  PageHeader,
  PastWarningMessage,
  ToolTipIcon,
} from "@shared/ui";
import { ReadOnlyReportTable } from "@shared/tables";
import { useTenant, useYearWeekState } from "@hooks/index";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import {
  useBoxCombinationColumns,
  useDeliveryStationOfDay,
  useDeliveryStations,
  useShareDeliveryDays,
  useStationDeliveryNote,
  useStationPickupWeeksPages,
  useStationSheetLabels,
  useWeekStationSlots,
  useListedDeliveryDay,
} from "@features/commissioning/hooks";
import { PICKUP_WEEKS_PER_SHEET } from "@features/commissioning/utils/pickupWeeksSheet";
import { stationRecipient } from "@features/commissioning/utils/stationDeliveryNote";
import {
  activeAtDateForWeek,
  formatDayLabel,
  formatWeekLabel,
  generatePdfFilename,
} from "@shared/utils";

type StationQuery = { data?: unknown; isLoading: boolean };

/**
 * One PDF page per station and day that has pickups, the pickup matrix read
 * from the query at the same index. Null while any of them loads, or when no
 * station has pickups.
 */
function buildStationPages(
  stations: Pick<StationPageData, "stationName" | "sheetDate" | "recipient">[],
  matrixQueries: StationQuery[],
): StationPageData[] | null {
  if (stations.length === 0 || matrixQueries.some((query) => query.isLoading))
    return null;
  const pages = stations.flatMap((station, index) => {
    const matrix = matrixQueries[index]?.data as StationMemberMatrix | undefined;
    const rows = (matrix?.rows ?? []) as unknown as StationPageData["rows"];
    if (rows.length === 0) return [];
    return [{ ...station, columns: matrix?.columns ?? [], rows }];
  });
  return pages.length > 0 ? pages : null;
}

export default function DeliveryStationsDetails() {
  const { selectedYear, setSelectedYear, selectedWeek, setSelectedWeek } =
    useYearWeekState();

  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const { tenantName, logoUrl, tenant, getSetting } = useTenant();
  const usesExternalDemand = getSetting(
    "uploads_weekly_share_amount",
    false,
  ) as boolean;

  // delivery days — derived purely from the selected year/week (no effect).
  const shareDeliveryDaysFilters = useMemo(
    () => ({
      active_at_date: activeAtDateForWeek(selectedYear, selectedWeek),
    }),
    [selectedYear, selectedWeek],
  );

  const { shareDeliveryDays, dayNumbers, shareDeliveryDayOf } =
    useShareDeliveryDays(shareDeliveryDaysFilters);

  const [selectedDeliveryDay, setSelectedDeliveryDay] =
    useListedDeliveryDay(dayNumbers);

  const selectedDeliveryDayId =
    shareDeliveryDayOf(selectedDeliveryDay)?.id ?? null;

  // The stations the day served in the selected week.
  const weekDate = activeAtDateForWeek(selectedYear, selectedWeek);
  const [selectedDeliveryStation, setSelectedDeliveryStation, isStationOfDay] =
    useDeliveryStationOfDay(selectedDeliveryDayId, { activeAtDate: weekDate });
  const { deliveryStations, noStationsListed } = useDeliveryStations(
    selectedDeliveryDayId
      ? { delivery_day: selectedDeliveryDayId, active_at_date: weekDate }
      : {},
  );

  const isQueryEnabled =
    !usesExternalDemand && selectedDeliveryDay !== null && isStationOfDay;

  // --- Combination matrix (members × box combinations) for the table AND
  // the pickup-list PDFs — both render the same box-combination columns. ---
  const matrixParams =
    useMemo<CommissioningShareDeliveryDetailsMatrixRetrieveParams>(
      () => ({
        year: selectedYear,
        delivery_week: selectedWeek,
        day_number: selectedDeliveryDay ?? 0,
        delivery_station: selectedDeliveryStation ?? "",
      }),
      [selectedYear, selectedWeek, selectedDeliveryDay, selectedDeliveryStation],
    );
  const {
    data: matrix,
    isFetching: matrixFetching,
    isError: matrixError,
  } = useCommissioningShareDeliveryDetailsMatrixRetrieve(matrixParams, {
      query: { enabled: isQueryEnabled },
    });
  const matrixColumns = useMemo<PackingBoxesMatrixColumn[]>(
    () => (isQueryEnabled ? (matrix?.columns ?? []) : []),
    [isQueryEnabled, matrix],
  );
  const matrixRows = useMemo<TableRecord[]>(
    () =>
      isQueryEnabled ? ((matrix?.rows ?? []) as unknown as TableRecord[]) : [],
    [isQueryEnabled, matrix],
  );
  const comboColumns = useBoxCombinationColumns(matrixColumns);
  const loading = isQueryEnabled && matrixFetching;
  // A failed load is shown as such, never as a station nobody collects at.
  const matrixFailed = isQueryEnabled && !loading && matrixError;

  // Bulk fetch: the combination matrix for every station on the selected day,
  // fired once the day's stations are known — independent of the station on
  // screen, which may have nobody collecting. Each result carries that
  // station's own columns + member rows.
  const allStationsDayQueries = useQueries({
    queries:
      selectedDeliveryDay !== null
        ? deliveryStations.map((station) =>
            getCommissioningShareDeliveryDetailsMatrixRetrieveQueryOptions(
              {
                year: selectedYear,
                delivery_week: selectedWeek,
                day_number: selectedDeliveryDay,
                delivery_station: station.value,
              },
              { query: { enabled: !usesExternalDemand } },
            ),
          )
        : [],
  });

  const weekSlots = useWeekStationSlots(dayNumbers, shareDeliveryDays, weekDate);

  // Bulk fetch: the combination matrix for every station on every day of the
  // week it serves.
  const allStationsWeekQueries = useQueries({
    queries: weekSlots.map(({ dayNum, station }) =>
      getCommissioningShareDeliveryDetailsMatrixRetrieveQueryOptions(
        {
          year: selectedYear,
          delivery_week: selectedWeek,
          day_number: dayNum,
          delivery_station: station.value,
        },
        { query: { enabled: !usesExternalDemand } },
      ),
    ),
  });

  const selectedStation = deliveryStations.find(
    (s) => s.value === selectedDeliveryStation,
  );
  const selectedStationName = selectedStation?.label ?? "";

  const { sheetDate } = useStationSheetLabels(selectedYear, selectedWeek);

  // Build PDF pages for the current station — reuses the already-fetched
  // matrix.
  const currentStationPages = useMemo<StationPageData[] | null>(() => {
    if (!selectedStation || selectedDeliveryDay === null || matrixRows.length === 0)
      return null;
    return [
      {
        stationName: selectedStationName,
        sheetDate: sheetDate(selectedDeliveryDay),
        recipient: stationRecipient(selectedStation),
        columns: matrixColumns,
        rows: matrixRows as unknown as StationPageData["rows"],
      },
    ];
  }, [
    selectedDeliveryDay,
    selectedStation,
    selectedStationName,
    sheetDate,
    matrixColumns,
    matrixRows,
  ]);

  // Build PDF pages for all stations on the selected day.
  const allStationsDayPages = useMemo(
    () =>
      selectedDeliveryDay === null
        ? null
        : buildStationPages(
            deliveryStations.map((station) => ({
              stationName: station.label,
              sheetDate: sheetDate(selectedDeliveryDay),
              recipient: stationRecipient(station),
            })),
            allStationsDayQueries,
          ),
    [allStationsDayQueries, deliveryStations, selectedDeliveryDay, sheetDate],
  );

  // Build PDF pages for all stations across all days in the week.
  const allStationsWeekPages = useMemo(
    () =>
      buildStationPages(
        weekSlots.map(({ dayNum, station }) => ({
          stationName: station.label,
          sheetDate: sheetDate(dayNum),
          recipient: stationRecipient(station),
        })),
        allStationsWeekQueries,
      ),
    [allStationsWeekQueries, weekSlots, sheetDate],
  );

  // A sheet over several weeks, for farms that hang one up for a stretch of
  // weeks instead of a new one each week.
  const [printsSeveralWeeks, setPrintsSeveralWeeks] = useState(false);
  const pickupWeeks = useStationPickupWeeksPages({
    year: selectedYear,
    week: selectedWeek,
    dayNumber: selectedDeliveryDay,
    stations: deliveryStations,
    enabled: printsSeveralWeeks,
  });
  const weeksInFilename = printsSeveralWeeks
    ? tenantT("commissioning.pickup_weeks.file_name", { count: PICKUP_WEEKS_PER_SHEET })
    : undefined;

  const { deliveryNote, withDeliveryNote } = useStationDeliveryNote(weekDate);

  // With one delivery day in the week, the week's PDFs would be the day's.
  const hasSeveralDeliveryDays = dayNumbers.length > 1;
  const packingMode = getSetting("packing_mode", "BOXES") as PackingModeEnum;

  // Tenant info for PDF header
  const tenantInfo = useMemo(
    () => ({
      name: tenantName,
      logoUrl,
      email: (tenant?.email as string) || "",
      phone: (tenant?.phone_number as string) || "",
    }),
    [tenantName, logoUrl, tenant],
  );

  const columns = useMemo<TableColumnsType<any>>(() => {
    const baseColumns: TableColumnsType<any> = [
      {
        title: t("commissioning.pickup_name"),
        dataIndex: "name",
        key: "name",
        align: "left",
        width: "15em",
        fixed: "left",
        render: (text: string, record: { id?: string }) => (
          <>
            <strong>{text || "-"}</strong>
            <OpenMemberButton memberId={record.id} />
          </>
        ),
      },
    ];

    return [
      ...baseColumns,
      // The SAME combination columns the packing boxes matrix uses. Cast:
      // EditableColumnConfig is a superset of Ant's column type.
      ...(comboColumns as unknown as TableColumnsType<unknown>),
    ];
  }, [comboColumns, t]);

  // NOTE: no "reset station to null on day/week change" effect here — it
  // would wipe a still-valid station (and blank the table, because the query
  // is gated on a station being selected). The station selector reconciles
  // itself via preserveSelection — it keeps the pick when it's still
  // scheduled for the new day, and only falls back to the first station when
  // it's gone.

  // Pickup lists are inherently per-member (rows are members); import-shares
  // tenants have no members / ShareDeliveries, so the list can't be built. Show
  // the "not available" notice instead of an empty grid + dead PDF buttons.
  if (usesExternalDemand) {
    return (
      <div>
        <PageHeader
          title={t("commissioning.delivery_notes_delivery_stations_details_title")}
        />
        <ImportSharesModeBanner messageKey="commissioning.pickup_lists_import_unavailable" />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title={t("commissioning.delivery_notes_delivery_stations_details_title")}
        subtitle={t("commissioning.pickup_lists_subtitle")}
      />
      <div>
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
      </div>
      <div className="mt-1em">
        <Checkbox
          checked={printsSeveralWeeks}
          onChange={(event) => setPrintsSeveralWeeks(event.target.checked)}
        >
          {t("commissioning.pickup_weeks.toggle", {
            count: PICKUP_WEEKS_PER_SHEET,
          })}
        </Checkbox>
        <ToolTipIcon title={t("tooltip.pickup_list_several_weeks")} />
      </div>
      <StationDeliveryNoteChoice printsSeveralWeeks={printsSeveralWeeks} />
      <DownloadScopeSection
        title={t("commissioning.download_scopes.all_stations")}
      >
        <div className="download-scope__buttons">
          {printsSeveralWeeks ? (
            <StationPickupWeeksPDFGenerator
              pages={pickupWeeks.dayPages}
              tenant={tenantInfo}
              filename={generatePdfFilename([
                tenantT("commissioning.pickup_lists"),
                selectedYear,
                formatWeekLabel(selectedWeek, tenantT),
                weeksInFilename,
                formatDayLabel(selectedDeliveryDay, tenantT),
                tenantT("commissioning.all_day"),
              ])}
              buttonText={t("download.all_pdf_for_this_day")}
              t={tenantT}
            />
          ) : (
            <DeliveryStationDetailsPDFGenerator
              pages={withDeliveryNote(allStationsDayPages)}
              packingMode={packingMode}
              tenant={tenantInfo}
              deliveryNote={deliveryNote}
              filename={generatePdfFilename([
                tenantT("commissioning.pickup_lists"),
                selectedYear,
                formatWeekLabel(selectedWeek, tenantT),
                formatDayLabel(selectedDeliveryDay, tenantT),
                tenantT("commissioning.all_day"),
              ])}
              buttonText={t("download.all_pdf_for_this_day")}
              t={tenantT}
            />
          )}
          <ToolTipIcon
            title={t("tooltip.pickup_list_whole_day")}
            className="tooltip-icon-beside-button"
          />

          {hasSeveralDeliveryDays && !printsSeveralWeeks && (
            <>
              <DeliveryStationDetailsPDFGenerator
                pages={withDeliveryNote(allStationsWeekPages)}
                packingMode={packingMode}
                tenant={tenantInfo}
                deliveryNote={deliveryNote}
                filename={generatePdfFilename([
                  tenantT("commissioning.pickup_lists"),
                  selectedYear,
                  formatWeekLabel(selectedWeek, tenantT),
                  tenantT("commissioning.whole_week"),
                ])}
                buttonText={t("download.all_pdf_for_this_week")}
                t={tenantT}
              />
              <ToolTipIcon
                title={t("tooltip.pickup_list_whole_week")}
                className="tooltip-icon-beside-button"
              />
            </>
          )}
        </div>
      </DownloadScopeSection>

      <DownloadScopeSection
        title={t("commissioning.download_scopes.one_station")}
      >
        {noStationsListed ? (
          <PastWarningMessage>
            {t("commissioning.no_station_days")}
          </PastWarningMessage>
        ) : (
          <>
            <div className="download-scope__station-row">
              <DeliveryStationSelector
                selectedDeliveryStation={selectedDeliveryStation}
                setSelectedDeliveryStation={setSelectedDeliveryStation}
                delivery_day={selectedDeliveryDayId}
                active_at_date={weekDate}
                preserveSelection
              />
              <div className="download-scope__buttons">
                {printsSeveralWeeks ? (
                  <StationPickupWeeksPDFGenerator
                    pages={pickupWeeks.stationPages(selectedDeliveryStation)}
                    tenant={tenantInfo}
                    filename={generatePdfFilename([
                      tenantT("commissioning.pickup_list"),
                      selectedYear,
                      formatWeekLabel(selectedWeek, tenantT),
                      weeksInFilename,
                      formatDayLabel(selectedDeliveryDay, tenantT),
                      selectedStationName.replace(/[^a-zA-Z0-9]/g, "_"),
                    ])}
                    buttonText={t("download.delivery_details_station")}
                    t={tenantT}
                  />
                ) : (
                  <DeliveryStationDetailsPDFGenerator
                    pages={withDeliveryNote(currentStationPages)}
                    packingMode={packingMode}
                    tenant={tenantInfo}
                    deliveryNote={deliveryNote}
                    filename={generatePdfFilename([
                      tenantT("commissioning.pickup_list"),
                      selectedYear,
                      formatWeekLabel(selectedWeek, tenantT),
                      formatDayLabel(selectedDeliveryDay, tenantT),
                      selectedStationName.replace(/[^a-zA-Z0-9]/g, "_"),
                    ])}
                    buttonText={t("download.delivery_details_station")}
                    t={tenantT}
                  />
                )}
                <ToolTipIcon
                  title={t("tooltip.pickup_list_single_delivery_station")}
                  className="tooltip-icon-beside-button"
                />
              </div>
            </div>

            {isQueryEnabled &&
            !loading &&
            !matrixFailed &&
            matrixColumns.length === 0 ? (
              <EmptyHint>{t("commissioning.packing_list_no_columns")}</EmptyHint>
            ) : (
              <ReadOnlyReportTable
                columns={columns}
                dataSource={matrixRows}
                pagination={false}
                loading={loading}
                className="custom-jasmin-table w-max mt-2em"
                rowKey="id"
                bordered
                emptyText={
                  matrixFailed
                    ? t("common.error_loading_data")
                    : selectedDeliveryStation
                      ? t("table.no_data")
                      : t("commissioning.select_delivery_station")
                }
              />
            )}
          </>
        )}
      </DownloadScopeSection>

      <ExplainerText title={t("common.info")}>
        {t("explainers.delivery_stations_details")}
      </ExplainerText>
    </div>
  );
}
