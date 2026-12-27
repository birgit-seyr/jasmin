import { Button, Tag, Typography } from "antd";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import type {
  DeliveryExceptionGap,
  ShareDelivery,
} from "@shared/api/generated/models";
import { useDateFormat, useShareTypeVariationSizeOptions } from "@hooks/index";
import { EditIcon } from "@shared/icons";
import { DELIVERY_DAY_SHORT_KEYS } from "@shared/utils/weekdayNames";
import DeliveryOptinSwitch from "./DeliveryOptinSwitch";
import {
  deliveryDate,
  orderedShareName,
  orderedShareWeekKey,
  yearWeekKey,
} from "../utils/memberDeliveries";

const { Text } = Typography;

const PAGE_SIZE = 5;

interface UpcomingDeliveriesProps {
  shareDeliveries: ShareDelivery[];
  /** Weeks a subscription would deliver but doesn't (delivery exception /
   *  Lieferpause) — no ShareDelivery row exists, so they're passed in and
   *  interleaved as paused rows. */
  exceptionGaps?: DeliveryExceptionGap[];
  currentWeek: number;
  currentYear: number;
  onEditDelivery: (delivery: ShareDelivery) => void;
  /** Whether a coming delivery offers the edit. Omit to offer it on every
   *  coming one. */
  canEditDelivery?: (delivery: ShareDelivery) => boolean;
  /** On-off opt-in toggle for ``requires_optin`` deliveries. Omit to hide
   *  the toggle (e.g. read-only contexts). */
  onToggleOptin?: (delivery: ShareDelivery, optIn: boolean) => void;
  /** Id of the delivery whose opt-in toggle is mid-flight (spinner). */
  togglingOptinId?: string | null;
}

type Row =
  | { key: string; sortKey: number; delivery: ShareDelivery }
  | { key: string; sortKey: number; gap: DeliveryExceptionGap };

/**
 * The member's deliveries before and after this week, one compact row per
 * ordered share and week, with the paused weeks between them. This week's
 * delivery is shown above, with its contents.
 */
const UpcomingDeliveries = ({
  shareDeliveries,
  exceptionGaps = [],
  currentWeek,
  currentYear,
  onEditDelivery,
  canEditDelivery,
  onToggleOptin,
  togglingOptinId,
}: UpcomingDeliveriesProps) => {
  const { t } = useTranslation();
  const { formatDate, mobileDateFormat } = useDateFormat();
  const { getShareTypeVariationSizeLabel } = useShareTypeVariationSizeOptions();
  const [futureCount, setFutureCount] = useState(PAGE_SIZE);
  const [pastCount, setPastCount] = useState(0);
  const currentKey = yearWeekKey(currentYear, currentWeek);

  const { pastDeliveries, futureDeliveries } = useMemo(() => {
    const seen = new Set<string>();
    const past: ShareDelivery[] = [];
    const future: ShareDelivery[] = [];
    const sorted = [...shareDeliveries].sort(
      (a, b) =>
        yearWeekKey(a.year, a.delivery_week) -
        yearWeekKey(b.year, b.delivery_week),
    );
    for (const delivery of sorted) {
      const key = orderedShareWeekKey(delivery);
      if (seen.has(key)) continue;
      seen.add(key);
      const week = yearWeekKey(delivery.year, delivery.delivery_week);
      if (week < currentKey) past.push(delivery);
      else if (week > currentKey) future.push(delivery);
    }
    return { pastDeliveries: past, futureDeliveries: future };
  }, [shareDeliveries, currentKey]);

  const rows = useMemo<Row[]>(() => {
    const visiblePast =
      pastCount > 0 ? pastDeliveries.slice(-pastCount) : [];
    const visible = [...visiblePast, ...futureDeliveries.slice(0, futureCount)];
    const deliveryRows: Row[] = visible.map((delivery) => ({
      key: `delivery-${delivery.id}`,
      sortKey: yearWeekKey(delivery.year, delivery.delivery_week),
      delivery,
    }));
    const firstRow = deliveryRows[0];
    const lastRow = deliveryRows.at(-1);
    if (!firstRow || !lastRow) return [];

    // Paging stays delivery-driven: the paused weeks fill the span between
    // the first shown week (this week, unless earlier ones are shown) and the
    // last shown delivery.
    const first = visiblePast.length > 0 ? firstRow.sortKey : currentKey;
    const last = lastRow.sortKey;
    const seen = new Set<string>();
    const gapRows: Row[] = [];
    for (const gap of exceptionGaps) {
      const sortKey = yearWeekKey(gap.year, gap.delivery_week);
      const key = `gap-${gap.year}-${gap.delivery_week}-${gap.share_type_name}-${gap.share_type_variation_size}`;
      if (sortKey < first || sortKey > last || seen.has(key)) continue;
      seen.add(key);
      gapRows.push({ key, sortKey, gap });
    }
    return [...deliveryRows, ...gapRows].sort((a, b) => a.sortKey - b.sortKey);
  }, [
    pastDeliveries,
    futureDeliveries,
    pastCount,
    futureCount,
    exceptionGaps,
    currentKey,
  ]);

  const hasMorePast = pastCount < pastDeliveries.length;
  const hasMoreFuture = futureCount < futureDeliveries.length;
  if (rows.length === 0 && !hasMorePast) return null;

  const weekLabel = (year: number, week: number) =>
    `${t("commissioning.KW")} ${week}${year === currentYear ? "" : `/${year}`}`;

  const renderRow = (row: Row) => {
    const isPast = row.sortKey < currentKey;
    if ("gap" in row) {
      const { gap } = row;
      return (
        <li key={row.key} className="delivery-row delivery-row--muted">
          <span className="delivery-row__when">
            {weekLabel(gap.year, gap.delivery_week)}
          </span>
          <span className="delivery-row__what">
            <Tag>{t("members.pause_tag")}</Tag>
            {gap.share_type_name}{" "}
            {getShareTypeVariationSizeLabel(
              gap.share_type_variation_size,
              gap.share_type_variation_size_name,
            )}
            {gap.note ? ` — ${gap.note}` : ""}
          </span>
        </li>
      );
    }

    const { delivery } = row;
    const dayKey = DELIVERY_DAY_SHORT_KEYS[delivery.delivery_day_number];
    const date = formatDate(
      deliveryDate(delivery),
      delivery.year === currentYear ? mobileDateFormat : null,
    );
    return (
      <li
        key={row.key}
        className={isPast ? "delivery-row delivery-row--muted" : "delivery-row"}
      >
        <span className="delivery-row__when">
          {weekLabel(delivery.year, delivery.delivery_week)} ·{" "}
          {dayKey && t(dayKey)} {date}
        </span>
        <span className="delivery-row__what">
          <span>{orderedShareName(delivery, getShareTypeVariationSizeLabel)}</span>
          <Text type="secondary">{delivery.delivery_station_name}</Text>
          {delivery.joker_taken && <Tag className="joker-tag">Joker</Tag>}
          {delivery.donation_joker_taken && (
            <Tag className="joker-tag">{t("members.donation_joker_tag")}</Tag>
          )}
          {delivery.requires_optin && onToggleOptin && (
            <DeliveryOptinSwitch
              delivery={delivery}
              isPast={isPast}
              onToggle={onToggleOptin}
              toggling={togglingOptinId === delivery.id}
            />
          )}
        </span>
        <span className="delivery-row__action">
          {!isPast && (canEditDelivery?.(delivery) ?? true) && (
            <Button
              size="small"
              icon={<EditIcon />}
              onClick={() => onEditDelivery(delivery)}
              aria-label={t("members.edit_delivery")}
            />
          )}
        </span>
      </li>
    );
  };

  return (
    <section className="upcoming-deliveries">
      <h3 className="member-deliveries__heading">{t("members.other_weeks")}</h3>
      {hasMorePast && (
        <Button
          type="link"
          size="small"
          className="upcoming-deliveries__more"
          onClick={() => setPastCount((count) => count + PAGE_SIZE)}
        >
          {t("members.show_earlier")}
        </Button>
      )}
      {rows.length > 0 && (
        <ul className="upcoming-deliveries__list">{rows.map(renderRow)}</ul>
      )}
      {hasMoreFuture && (
        <Button
          type="link"
          size="small"
          className="upcoming-deliveries__more"
          onClick={() => setFutureCount((count) => count + PAGE_SIZE)}
        >
          {t("common.load_more")}
        </Button>
      )}
    </section>
  );
};

export default UpcomingDeliveries;
