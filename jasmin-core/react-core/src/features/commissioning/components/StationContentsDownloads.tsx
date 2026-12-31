import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { useTenant } from "@hooks/index";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import { LoadFailedAlert, ToolTipIcon } from "@shared/ui";
import {
  formatDayLabel,
  formatWeekLabel,
  generatePdfFilename,
} from "@shared/utils";
import { StationContentsPDFGenerator } from "@features/commissioning/pdfs";
import type { DeliveryStationOption } from "../hooks/useDeliveryStations";
import {
  useStationContentsPages,
  type StationContentsSlot,
} from "../hooks/useStationContentsPages";
import type { WeekStationSlot } from "../hooks/useWeekStationSlots";

type NoticeScope = "station" | "day" | "week";

interface StationContentsDownloadsProps {
  year: number;
  week: number;
  dayNumber: number | null;
  /** The station on screen, once one is chosen. */
  station: DeliveryStationOption | undefined;
  /** Every station the chosen delivery day serves. */
  dayStations: DeliveryStationOption[];
  weekSlots: WeekStationSlot[];
  /** The stations of one of the week's delivery days failed to load. */
  weekSlotsFailed: boolean;
  retryWeekSlots: () => void;
  /** Off when the week has one delivery day, whose notices the day's are. */
  showWeek: boolean;
  /** The downloads this instance offers, so a page can place them apart. */
  scopes: readonly NoticeScope[];
}

const fileNamePart = (text: string) => text.replace(/[^a-zA-Z0-9]/g, "_");

/**
 * The downloads of the members' notices — what the shares collected at a
 * station hold — for the station on screen, every station of the delivery
 * day and every station of the week. A download lacking a station whose load
 * failed stays disabled, and an alert offers to load it again.
 */
export default function StationContentsDownloads({
  year,
  week,
  dayNumber,
  station,
  dayStations,
  weekSlots,
  weekSlotsFailed,
  retryWeekSlots,
  showWeek,
  scopes,
}: StationContentsDownloadsProps) {
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const { tenantName, logoUrl, tenant } = useTenant();
  const tenantInfo = useMemo(
    () => ({
      name: tenantName,
      logoUrl,
      email: (tenant?.email as string) || "",
      phone: (tenant?.phone_number as string) || "",
    }),
    [tenantName, logoUrl, tenant],
  );

  // A scope left out loads nothing: its slots stay empty.
  const offersStation = scopes.includes("station");
  const offersDay = scopes.includes("day");
  const offersWeek = scopes.includes("week") && showWeek;

  const stationSlots = useMemo<StationContentsSlot[]>(
    () =>
      offersStation && dayNumber !== null && station
        ? [{ dayNumber, stationId: station.value, stationName: station.label }]
        : [],
    [offersStation, dayNumber, station],
  );
  const daySlots = useMemo<StationContentsSlot[]>(
    () =>
      !offersDay || dayNumber === null
        ? []
        : dayStations.map((option) => ({
            dayNumber,
            stationId: option.value,
            stationName: option.label,
          })),
    [offersDay, dayNumber, dayStations],
  );
  const weekNoticeSlots = useMemo<StationContentsSlot[]>(
    () =>
      offersWeek
        ? weekSlots.map((slot) => ({
            dayNumber: slot.dayNum,
            stationId: slot.station.value,
            stationName: slot.station.label,
          }))
        : [],
    [offersWeek, weekSlots],
  );
  const stationNotices = useStationContentsPages(year, week, stationSlots);
  const dayNotices = useStationContentsPages(year, week, daySlots);
  const weekNotices = useStationContentsPages(year, week, weekNoticeSlots);
  const notices = [stationNotices, dayNotices, weekNotices];
  // The week's days include the chosen one, whose stations the day's need.
  const loadFailed =
    ((offersDay || offersWeek) && weekSlotsFailed) ||
    notices.some((scope) => scope.failed);
  const retry = () => {
    retryWeekSlots();
    notices.forEach((scope) => scope.retry());
  };

  const fileName = tenantT("commissioning.station_contents.file_name");

  const downloads = (
    <div className="download-scope__buttons">
      {offersStation && (
        <>
          <StationContentsPDFGenerator
            pages={stationNotices.pages}
            tenant={tenantInfo}
            filename={generatePdfFilename([
              fileName,
              year,
              formatWeekLabel(week, tenantT),
              formatDayLabel(dayNumber, tenantT),
              fileNamePart(station?.label ?? ""),
            ])}
            buttonText={t("download.station_contents_station")}
            t={tenantT}
          />
          <ToolTipIcon
            title={t("tooltip.station_contents_station")}
            className="tooltip-icon-beside-button"
          />
        </>
      )}

      {offersDay && (
        <>
          <StationContentsPDFGenerator
            pages={dayNotices.pages}
            tenant={tenantInfo}
            filename={generatePdfFilename([
              fileName,
              year,
              formatWeekLabel(week, tenantT),
              formatDayLabel(dayNumber, tenantT),
              tenantT("commissioning.all_day"),
            ])}
            buttonText={t("download.station_contents_day")}
            t={tenantT}
          />
          <ToolTipIcon
            title={t("tooltip.station_contents_day")}
            className="tooltip-icon-beside-button"
          />
        </>
      )}

      {offersWeek && (
        <>
          <StationContentsPDFGenerator
            pages={weekNotices.pages}
            tenant={tenantInfo}
            filename={generatePdfFilename([
              fileName,
              year,
              formatWeekLabel(week, tenantT),
              tenantT("commissioning.whole_week"),
            ])}
            buttonText={t("download.station_contents_week")}
            t={tenantT}
          />
          <ToolTipIcon
            title={t("tooltip.station_contents_week")}
            className="tooltip-icon-beside-button"
          />
        </>
      )}
    </div>
  );

  return (
    <>
      {downloads}
      {loadFailed && <LoadFailedAlert onRetry={retry} />}
    </>
  );
}
