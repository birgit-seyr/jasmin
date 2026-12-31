import {
  DownloadScopeSection,
  RelatedDayInfo,
} from "@features/commissioning/components";
import { PackingListBulkMobileCard } from "@features/commissioning/components/mobileCards";
import {
  useAmountUnitSizeColumns,
  useCurrentDays,
  useDeliveryStationOfDay,
  useDeliveryStations,
  useShareArticleColumn,
  useShareDeliveryDays,
  useListedDeliveryDay,
} from "@features/commissioning/hooks";
import { PackingListBulkPDFGenerator } from "@features/commissioning/pdfs";
import type { PackingListBulkPage } from "@features/commissioning/pdfs/exports/PackingListBulkPDF";
import { DeliveryStationSelector } from "@features/commissioning/selectors";
import {
  useDateFormat,
  useDeliveryDayLabel,
  useInvalidateAfterTableMutation,
  useIsMobile,
  useNoteColumn,
  useNumberFormat,
  useTenant,
  useYearWeekState,
} from "@hooks/index";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import { getUnitLabelPure } from "@hooks/useUnitOptions";
import { getVegetableSizeLabelPure } from "@hooks/useVegetableSizeOptions";
import {
  getCommissioningPackingListBulkListQueryKey,
  useCommissioningPackingListBulkList,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningPackingListBulkListParams,
  CommissioningSharesDeliveryDaysListParams,
  PackingListBulkRow,
} from "@shared/api/generated/models";
import { DaySelector, WeekSelector } from "@shared/selectors";
import {
  EditableTable,
  READ_ONLY_PERMISSION,
  wrapApiFunctions,
} from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  ExplainerText,
  LoadFailedAlert,
  MobileStack,
  PageHeader,
  PastWarningMessage,
  ToolTipIcon,
} from "@shared/ui";
import {
  activeAtDateForWeek,
  editableOnlyOnCreate,
  formatAmountForUnit,
  formatDayLabel,
  formatWeekLabel,
  generatePdfFilename,
  getDayName,
  isWeekInPast,
  workDayDate,
} from "@shared/utils";
import { useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { useCallback, useMemo } from "react";
import { useTranslation } from "react-i18next";

const shareArticleFilters = {
  is_harvest_share_article: true,
  is_active: true,
};

/** A row's total in the tenant's number format, at its unit's precision —
 *  the text the table, the phone card and the printed list all show. */
const totalAmountText = (
  amount: unknown,
  unit: unknown,
  format: (value: number, decimals: number) => string,
): string =>
  amount == null || amount === "" || !Number.isFinite(Number(amount))
    ? ""
    : formatAmountForUnit(Number(amount), unit as string | null, format);

// Bulk endpoint accepts ``delivery_station`` and ``is_packed_bulk`` (only the
// sizes packed loose); ``share_type`` is optional — omitting it sums every
// share_type.
type BulkParams = CommissioningPackingListBulkListParams & {
  delivery_station?: string;
  is_packed_bulk?: boolean;
};

/**
 * Per-delivery-station bulk packing list. Answers "how much of each article
 * does this station need on this delivery day" — a warehouse total that sums
 * across ALL share types (there is deliberately no share-type filter). The
 * office picks year/week/delivery-day + a delivery station.
 */
export default function PackingListBulk() {
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const queryClient = useQueryClient();
  const isMobile = useIsMobile();
  const { format, separators } = useNumberFormat();
  const { dateFormat, mobileDateFormat } = useDateFormat();
  const deliveryDayLabel = useDeliveryDayLabel();
  const { noteColumn } = useNoteColumn({ disabled: true });
  const { getSetting, tenantName, logoUrl } = useTenant();
  const showSize = Boolean(getSetting("show_size_column"));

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

  // ----- Delivery-day resolution -----------------------------------------
  const shareDeliveryDaysParams =
    useMemo<CommissioningSharesDeliveryDaysListParams>(
      () => ({
        active_at_date: activeAtDateForWeek(selectedYear, selectedWeek),
      }),
      [selectedYear, selectedWeek],
    );
  const { shareDeliveryDays, shareDeliveryDayOf } = useShareDeliveryDays(
    shareDeliveryDaysParams,
  );

  const { getRelatedDays, isLoaded } = useCurrentDays(
    selectedWeek ?? undefined,
    selectedYear,
  );

  // The day selector lists only the tenant's ACTUAL delivery weekdays.
  const deliveryDayOptions = useMemo<number[]>(
    () =>
      Array.from(
        new Set(shareDeliveryDays.map((day) => Number(day.day_number))),
      ).sort((a, b) => a - b),
    [shareDeliveryDays],
  );

  // Backend day numbers run 0 = Monday … 6 = Sunday; the page opens on
  // today's weekday when it is a delivery day.
  const [selectedDeliveryDay, setSelectedDeliveryDay] = useListedDeliveryDay(
    deliveryDayOptions,
    dayjs().isoWeekday() - 1,
  );

  const selectedDeliveryDayId =
    shareDeliveryDayOf(selectedDeliveryDay)?.id ?? null;

  // The packing day(s) derived from the selected delivery day (informational).
  const packingDaysForDelivery = useMemo<number[]>(() => {
    if (!isLoaded || selectedDeliveryDay === null) {
      return [];
    }
    return getRelatedDays.getPackingDaysForDelivery(selectedDeliveryDay);
  }, [isLoaded, getRelatedDays, selectedDeliveryDay]);

  // A packing weekday later than the selected delivery's weekday packs for it
  // in the week before. One packing day can serve several delivery days, so
  // the comparison is with the selected one.
  const calculatePackingDate = useCallback(
    (packingDayNum: number | null) => {
      if (packingDayNum === null) return "";
      const date = workDayDate(
        selectedYear,
        selectedWeek,
        packingDayNum,
        selectedDeliveryDay,
      );
      return isMobile
        ? date.format(`dd, ${mobileDateFormat}`)
        : date.format(`dddd, ${dateFormat}`);
    },
    [
      selectedYear,
      selectedWeek,
      selectedDeliveryDay,
      isMobile,
      dateFormat,
      mobileDateFormat,
    ],
  );

  const calculateDeliveryDate = useCallback(
    (deliveryDayNum: number | null) =>
      deliveryDayLabel(selectedYear, selectedWeek, deliveryDayNum),
    [deliveryDayLabel, selectedYear, selectedWeek],
  );

  // The stations the day served in the selected week.
  const weekDate = activeAtDateForWeek(selectedYear, selectedWeek);
  const [selectedDeliveryStation, setSelectedDeliveryStation] =
    useDeliveryStationOfDay(selectedDeliveryDayId, { activeAtDate: weekDate });
  const { noStationsListed } = useDeliveryStations(
    selectedDeliveryDayId
      ? { delivery_day: selectedDeliveryDayId, active_at_date: weekDate }
      : {},
  );

  const generateFilename = useCallback(
    (prefix: string) =>
      generatePdfFilename([
        prefix,
        selectedYear,
        formatWeekLabel(selectedWeek, tenantT),
        formatDayLabel(selectedDeliveryDay, tenantT),
      ]),
    [selectedYear, selectedWeek, selectedDeliveryDay, tenantT],
  );
  const dayName =
    selectedDeliveryDay !== null ? getDayName(selectedDeliveryDay, tenantT) : "";
  // What both downloads print besides their stations' rows.
  const printedDay = {
    tenant: { name: tenantName, logoUrl },
    year: selectedYear,
    week: selectedWeek,
    dayName,
    decimalChar: separators.decimalChar,
    showSize,
    t: tenantT,
  };

  // ----- Columns ---------------------------------------------------------
  const { shareArticleColumn } = useShareArticleColumn({
    filters: shareArticleFilters,
    showFruitsAndVegs: true,
    autofillContext: "harvest",
  });

  const { amountUnitSizeColumns } = useAmountUnitSizeColumns({
    overrides: {
      unit: { disabled: editableOnlyOnCreate },
      size: { disabled: editableOnlyOnCreate },
    },
    showAmount: false,
  });

  const columns = useMemo<EditableColumnConfig<TableRecord>[]>(() => {
    const baseColumns: EditableColumnConfig<TableRecord>[] = [
      {
        ...shareArticleColumn,
        disabled: editableOnlyOnCreate,
      },
      ...amountUnitSizeColumns,
    ];

    const totalAmountColumn: EditableColumnConfig<TableRecord> = {
      title: t("commissioning.total_amount"),
      dataIndex: "total_amount",
      key: "total_amount",
      inputType: "positive_decimal2",
      align: "center",
      width: "10em",
      disabled: true,
      render: (value: unknown, record: TableRecord) =>
        totalAmountText(value, record.unit, format),
    };

    const endColumns: EditableColumnConfig<TableRecord>[] = [
      noteColumn,
    ];

    return [...baseColumns, totalAmountColumn, ...endColumns];
  }, [t, shareArticleColumn, amountUnitSizeColumns, noteColumn, format]);

  const apiFunctions = useMemo<ApiFunctions>(() => wrapApiFunctions({}), []);

  // ----- Data ------------------------------------------------------------
  // Without a station the endpoint answers every station's rows at once,
  // grouped by station name — the day's lists, one PDF page each.
  const dayParams: BulkParams = useMemo(
    () =>
      ({
        year: selectedYear,
        delivery_week: selectedWeek ?? undefined,
        day_number: selectedDeliveryDay ?? undefined,
        is_past: isPast,
        // Only the sizes packed loose, a past week's as they were.
        is_packed_bulk: true,
      }) as BulkParams,
    [selectedYear, selectedWeek, selectedDeliveryDay, isPast],
  );
  const listParams: BulkParams = useMemo(
    () => ({
      ...dayParams,
      delivery_station: selectedDeliveryStation ?? undefined,
    }),
    [dayParams, selectedDeliveryStation],
  );

  const queryEnabled =
    selectedDeliveryDay !== null && selectedDeliveryStation !== null;

  const {
    data: rawData,
    isFetching,
    isError,
  } = useCommissioningPackingListBulkList(
    listParams as unknown as CommissioningPackingListBulkListParams,
    { query: { enabled: queryEnabled } },
  );

  const data = useMemo(
    () => (rawData as unknown as (PackingListBulkRow & TableRecord)[]) ?? [],
    [rawData],
  );

  const toPrintRows = useCallback(
    (rows: PackingListBulkRow[]) =>
      rows.map((item) => ({
        ...item,
        total_amount_text: totalAmountText(item.total_amount, item.unit, format),
        unit_label: item.unit ? getUnitLabelPure(item.unit, tenantT) : "",
        size_label: item.size
          ? getVegetableSizeLabelPure(item.size, tenantT)
          : "",
      })),
    [format, tenantT],
  );

  const stationPages = useMemo<PackingListBulkPage[] | null>(
    () =>
      data[0]
        ? [
            {
              deliveryStationName: data[0].delivery_station_name,
              data: toPrintRows(data),
            },
          ]
        : null,
    [data, toPrintRows],
  );

  // Asked once the day's stations are known, like the station's own list,
  // and only where its download is offered: a phone shows no downloads.
  const {
    data: dayRows,
    isError: dayError,
    refetch: refetchDay,
  } = useCommissioningPackingListBulkList(
    dayParams as unknown as CommissioningPackingListBulkListParams,
    { query: { enabled: queryEnabled && !isMobile } },
  );
  // A station without loose amounts has no rows, so no page.
  const dayPages = useMemo<PackingListBulkPage[] | null>(() => {
    const pagesByStation = new Map<string, PackingListBulkPage>();
    for (const row of toPrintRows(dayRows ?? [])) {
      const page = pagesByStation.get(row.delivery_station) ?? {
        deliveryStationName: row.delivery_station_name,
        data: [],
      };
      page.data.push(row);
      pagesByStation.set(row.delivery_station, page);
    }
    return pagesByStation.size > 0 ? [...pagesByStation.values()] : null;
  }, [dayRows, toPrintRows]);

  const filename = useMemo(
    () => generateFilename(tenantT("commissioning.packing_list_bulk")),
    [generateFilename, tenantT],
  );
  const dayFilename = useMemo(
    () =>
      generatePdfFilename([
        tenantT("commissioning.packing_list_bulk"),
        selectedYear,
        formatWeekLabel(selectedWeek, tenantT),
        formatDayLabel(selectedDeliveryDay, tenantT),
        tenantT("commissioning.all_day"),
      ]),
    [selectedYear, selectedWeek, selectedDeliveryDay, tenantT],
  );

  const invalidateData = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getCommissioningPackingListBulkListQueryKey(
        listParams as unknown as CommissioningPackingListBulkListParams,
      ),
    });
  }, [queryClient, listParams]);
  const { onSaveSuccess, onDeleteSuccess } =
    useInvalidateAfterTableMutation(invalidateData);

  return (
    <div>
      <PageHeader title={t("commissioning.packing_list_bulk")} />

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
          days={deliveryDayOptions}
          suffix={t("commissioning.delivery_day")}
          customDateCalculator={calculateDeliveryDate}
        />
      </MobileStack>

      {!isMobile && (
        <div>
          <RelatedDayInfo
            label={t("commissioning.packing_day")}
            relatedDayNumbers={packingDaysForDelivery}
            selectedWeek={selectedWeek}
            selectedYear={selectedYear}
            formatDate={calculatePackingDate}
          />
        </div>
      )}

      {!isMobile && (
        <DownloadScopeSection
          title={t("commissioning.download_scopes.all_stations")}
        >
          <div className="download-scope__buttons">
            <PackingListBulkPDFGenerator
              {...printedDay}
              pages={dayPages}
              filename={dayFilename}
              buttonText={t("download.packing_lists_bulk_day")}
            />
            <ToolTipIcon
              title={t("tooltip.packing_lists_bulk_day")}
              className="tooltip-icon-beside-button"
            />
          </div>
          {dayError && dayRows === undefined && (
            <LoadFailedAlert onRetry={() => void refetchDay()} />
          )}
        </DownloadScopeSection>
      )}

      <DownloadScopeSection
        title={t("commissioning.download_scopes.one_station")}
      >
        {noStationsListed ? (
          <PastWarningMessage>{t("commissioning.no_station_days")}</PastWarningMessage>
        ) : (
          <>
            <div className="download-scope__station-row">
              <DeliveryStationSelector
                selectedDeliveryStation={selectedDeliveryStation}
                setSelectedDeliveryStation={setSelectedDeliveryStation}
                delivery_day={selectedDeliveryDayId}
                active_at_date={weekDate}
              />
              {!isMobile && (
                <PackingListBulkPDFGenerator
                  {...printedDay}
                  pages={stationPages}
                  filename={filename}
                  buttonText={t("download.packing_list_bulk")}
                />
              )}
            </div>

            {queryEnabled ? (
              <EditableTable
                key={`${selectedYear}-${selectedWeek}-${selectedDeliveryDay}-${selectedDeliveryStation}`}
                columns={columns}
                apiFunctions={apiFunctions}
                initialData={data}
                loading={isFetching}
                loadError={isError}
                onRetry={invalidateData}
                onSaveSuccess={onSaveSuccess}
                onDeleteSuccess={onDeleteSuccess}
                permissions={READ_ONLY_PERMISSION}
                className={"w-max custom-jasmin-table"}
                renderMobileCard={(record: TableRecord) => (
                  <PackingListBulkMobileCard
                    key={String(record.key)}
                    record={record}
                  />
                )}
              />
            ) : (
              <PastWarningMessage>
                {selectedDeliveryDay === null
                  ? t("commissioning.please_select_delivery_day")
                  : t("commissioning.please_select_delivery_station")}
              </PastWarningMessage>
            )}
          </>
        )}
      </DownloadScopeSection>

      {!isMobile && (
        <ExplainerText>
          {t("explainers.packing_list_bulk")}
        </ExplainerText>
      )}
    </div>
  );
}
