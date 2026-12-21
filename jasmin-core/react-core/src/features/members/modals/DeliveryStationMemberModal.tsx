import {
  useCommissioningDeliveryStationsDaysRetrieve,
  useCommissioningDeliveryStationsRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  DeliveryStation,
  DeliveryStationDay,
} from "@shared/api/generated/models";
import {
  LocationIcon,
  MessengerIcon,
  PhoneIcon,
  UserIcon,
} from "@shared/icons";
import { DeliveryStationMap, LoadingState } from "@shared/ui";
import {
  formatStationDayLabel,
  weekdayLabel,
} from "@shared/utils/stationDayLabel";
import { safeExternalHref } from "@shared/utils/safeUrl";
import { Descriptions, Image, Modal, Space, Typography } from "antd";
import DOMPurify from "dompurify";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";

const { Link } = Typography;

/** The weekdays after ``deliveryDay`` on which the share can still be picked
 *  up, ``extraDays`` of them and at most a week's. */
function extraPickupWeekdays(
  t: TFunction,
  deliveryDay: number | string | null | undefined,
  extraDays: number | null | undefined,
): string {
  if (deliveryDay == null || deliveryDay === "" || !extraDays || extraDays < 1) {
    return "";
  }
  return Array.from({ length: Math.min(extraDays, 6) }, (_, index) =>
    weekdayLabel(t, (Number(deliveryDay) + index + 1) % 7),
  ).join(", ");
}

/** The rows for the further pickup days and for self-service, each only where
 *  the office set it: a station left at the default says nothing either way. */
function pickupExtraItems(
  t: TFunction,
  stationDay: DeliveryStationDay,
  station: DeliveryStation | undefined,
) {
  const alsoPickupOn = extraPickupWeekdays(
    t,
    stationDay.delivery_day_number,
    stationDay.additional_pickup_days,
  );
  return [
    alsoPickupOn && (
      <Descriptions.Item
        key="also_pickup_on"
        label={t("delivery_stations.also_pickup_on")}
      >
        {alsoPickupOn}
      </Descriptions.Item>
    ),
    station?.self_service && (
      <Descriptions.Item
        key="self_service"
        label={t("delivery_stations.self_service")}
      >
        {t("common.yes")}
      </Descriptions.Item>
    ),
  ].filter(Boolean);
}

interface DeliveryStationMemberModalProps {
  /** The station-day to show. ``null`` closes the modal. The rich station data
   *  (picture / messenger / contact) is fetched from its ``delivery_station``. */
  stationDayId: string | null;
  onClose: () => void;
}

const hourMinute = (value?: string | null) => (value ? value.slice(0, 5) : "");

/** Read-only member-facing view of a delivery station-day: the pickup weekday +
 * times from the station-day, and the station's photo / address / access /
 * contact / messenger group / map. Both are fetched by id when opened. */
export default function DeliveryStationMemberModal({
  stationDayId,
  onClose,
}: DeliveryStationMemberModalProps) {
  const { t } = useTranslation();

  const { data: stationDay, isLoading: dayLoading } =
    useCommissioningDeliveryStationsDaysRetrieve(stationDayId ?? "", {
      query: { enabled: !!stationDayId },
    });
  const stationId = stationDay?.delivery_station ?? null;
  const { data: station } = useCommissioningDeliveryStationsRetrieve(
    stationId ?? "",
    { query: { enabled: !!stationId } },
  );

  const rawLat = station?.coords_lat ?? stationDay?.coords_lat;
  const rawLon = station?.coords_lon ?? stationDay?.coords_lon;
  const lat = Number(rawLat);
  const lon = Number(rawLon);
  // ``Number(null)`` / ``Number("")`` are 0 (finite), so an un-geocoded station
  // would otherwise pin the map at (0,0) "Null Island". Require non-empty raw
  // values and exclude the exact 0/0 placeholder.
  const hasCoords =
    !!rawLat &&
    !!rawLon &&
    Number.isFinite(lat) &&
    Number.isFinite(lon) &&
    (lat !== 0 || lon !== 0);
  const pictureSrc = station?.picture || station?.photo_link || undefined;
  const addressLine = station
    ? [
        station.address,
        [station.zip_code, station.city].filter(Boolean).join(" "),
      ]
        .filter(Boolean)
        .join(", ")
    : "";
  const pickup =
    stationDay?.pickup_time_begin || stationDay?.pickup_time_end
      ? `${hourMinute(stationDay.pickup_time_begin)}–${hourMinute(stationDay.pickup_time_end)}`
      : "";

  return (
    <Modal
      open={!!stationDayId}
      onCancel={onClose}
      onOk={onClose}
      footer={null}
      width={560}
      title={
        <Space>
          <LocationIcon />
          {stationDay
            ? formatStationDayLabel(t, stationDay)
            : t("members.delivery_station")}
        </Space>
      }
    >
      {dayLoading || !stationDay ? (
        <LoadingState />
      ) : (
        <Space orientation="vertical" size={12} className="w-full">
          {pictureSrc && (
            <Image
              src={pictureSrc}
              alt={stationDay.delivery_station_short_name ?? ""}
              className="delivery-station-picture"
            />
          )}
          <Descriptions column={1} size="small" bordered>
            <Descriptions.Item
              label={
                <Space size={4}>{t("delivery_stations.pickup_day")}</Space>
              }
            >
              {weekdayLabel(t, stationDay.delivery_day_number)}
            </Descriptions.Item>

            <Descriptions.Item
              label={
                <Space size={4}>{t("delivery_stations.pickup_times")}</Space>
              }
            >
              {pickup}
            </Descriptions.Item>

            {pickupExtraItems(t, stationDay, station)}

            <Descriptions.Item
              label={
                <Space size={4}>
                  {t("delivery_stations.special_instructions")}
                </Space>
              }
            >
              {stationDay.special_instructions ? (
                <span
                  dangerouslySetInnerHTML={{
                    __html: DOMPurify.sanitize(stationDay.special_instructions),
                  }}
                />
              ) : null}
            </Descriptions.Item>

            <Descriptions.Item label={t("delivery_stations.address")}>
              {addressLine}
            </Descriptions.Item>

            <Descriptions.Item label={t("delivery_stations.info")}>
              {station?.info ? (
                <span
                  dangerouslySetInnerHTML={{
                    __html: DOMPurify.sanitize(station.info),
                  }}
                />
              ) : null}
            </Descriptions.Item>

            <Descriptions.Item
              label={
                <Space size={4}>{t("delivery_stations.access_code")}</Space>
              }
            >
              {station?.access_code}
            </Descriptions.Item>

            <Descriptions.Item
              label={
                <Space size={4}>
                  <UserIcon />
                  {t("delivery_stations.contact_name")}
                </Space>
              }
            >
              {station?.contact_name}
            </Descriptions.Item>

            <Descriptions.Item
              label={
                <Space size={4}>
                  <PhoneIcon />
                  {t("delivery_stations.phone")}
                </Space>
              }
            >
              {station?.contact_phone}
            </Descriptions.Item>

            {safeExternalHref(station?.messenger_group_link) && (
              <Descriptions.Item
                label={
                  <Space size={4}>
                    <MessengerIcon />
                    {t("delivery_stations.messenger_group_link")}
                  </Space>
                }
              >
                <Link
                  href={safeExternalHref(station?.messenger_group_link)}
                  target="_blank"
                  rel="noreferrer"
                >
                  {t("delivery_stations.messenger_open")}
                </Link>
              </Descriptions.Item>
            )}
          </Descriptions>

          {hasCoords && (
            <DeliveryStationMap
              markers={[
                {
                  id: stationId ?? "station",
                  lat,
                  lon,
                  label: stationDay.delivery_station_short_name ?? "",
                },
              ]}
              height={260}
            />
          )}
        </Space>
      )}
    </Modal>
  );
}
