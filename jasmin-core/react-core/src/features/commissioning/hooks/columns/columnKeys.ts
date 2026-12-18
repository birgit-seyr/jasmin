/**
 * SINGLE SOURCE OF TRUTH for the planning grid's column / data-index key format.
 *
 * The planning + backup grids encode a (delivery-day × share-type-variation)
 * matrix into flat record keys that travel to and from the Django backend
 * verbatim. Build and parse keys ONLY through these helpers — hand-written
 * template literals (`` `day_${d}_variation_${v}` ``, `` `backup_day_…` ``,
 * `` `amount_day_…` ``) and ad-hoc `startsWith`/`includes` parsers let the
 * format drift between call sites.
 *
 * Key grammar (day/variation ids are UUIDs → never contain `_`):
 *   [<prefix>]day_<dayId>_variation_<variationId>[ _tour_<n> | _station_<sid> ]
 *   [<prefix>]day_<dayId>_planned_amount        (per-day trailer leaf)
 *   [<prefix>]day_<dayId>_available_stock       (per-day trailer leaf)
 *   amount_day_<dayId>[ _tour_<n> | _station_<sid> ]   (AmountShareTypeVariations, transposed)
 *   [<prefix>]variation_<variationId>           (day-less, day fixed by query)
 */

/** The three granularity tiers a day×variation cell can carry. */
export type ColumnKeyTier = "bare" | "tour" | "station";

export interface DayVariationKeyParts {
  dayId: string | number;
  variationId: string | number;
  /** Tour number for the `tours` planning mode. Mutually exclusive with `station`. */
  tour?: string | number | null;
  /** Delivery-station id for the `stations` planning mode. Mutually exclusive with `tour`. */
  station?: string | number | null;
  /** Namespace prefix, e.g. `"backup_"`. Defaults to none. */
  prefix?: string;
}

/**
 * Build `[<prefix>]day_<dayId>_variation_<variationId>[_tour_<n>|_station_<sid>]`.
 * Pass at most one of `tour` / `station` (they are the two non-basic tiers).
 */
export function dayVariationKey({
  dayId,
  variationId,
  tour,
  station,
  prefix = "",
}: DayVariationKeyParts): string {
  let key = `${prefix}day_${dayId}_variation_${variationId}`;
  if (tour !== undefined && tour !== null) key += `_tour_${tour}`;
  if (station !== undefined && station !== null) key += `_station_${station}`;
  return key;
}

/** Per-day "total planned amount" trailer leaf: `[<prefix>]day_<dayId>_planned_amount`. */
export function dayPlannedAmountKey(
  dayId: string | number,
  prefix = "",
): string {
  return `${prefix}day_${dayId}_planned_amount`;
}

/** Per-day "available by current stock" trailer leaf, the article's stock
 *  before the day's shares are packed:
 *  `[<prefix>]day_<dayId>_available_stock`. */
export function dayAvailableStockKey(
  dayId: string | number,
  prefix = "",
): string {
  return `${prefix}day_${dayId}_available_stock`;
}

export interface DayAmountKeyParts {
  dayId: string | number;
  tour?: string | number | null;
  station?: string | number | null;
}

/**
 * AmountShareTypeVariations' transposed key: `amount_day_<dayId>[_tour_<n>|_station_<sid>]`.
 * There is no `_variation_` segment — the variation is the table ROW there, so
 * the column encodes only the day (+ optional tour/station tier). The backend
 * emits exactly these keys on `variationDeliveryCountRow`.
 */
export function dayAmountKey({ dayId, tour, station }: DayAmountKeyParts): string {
  let key = `amount_day_${dayId}`;
  if (tour !== undefined && tour !== null) key += `_tour_${tour}`;
  if (station !== undefined && station !== null) key += `_station_${station}`;
  return key;
}

/** Day-less variation column key: `[<prefix>]variation_<variationId>`. */
export function variationColumnKey(
  variationId: string | number,
  prefix = "",
): string {
  return `${prefix}variation_${variationId}`;
}

/**
 * Long-term planner's per-variation amount key: `amount_<variationId>`. The
 * default-share-content backend reads every `amount_*` field as a
 * share_type_variation id (there is no day axis in the long-term planner), so
 * this is a DISTINCT format from `dayAmountKey`'s `amount_day_<dayId>…`.
 */
export function variationAmountKey(variationId: string | number): string {
  return `amount_${variationId}`;
}

export interface ParsedDayVariationKey {
  /** Everything before `day_` (e.g. `"backup_"`, or `""`). */
  prefix: string;
  dayId: string;
  variationId: string;
  tour?: string;
  station?: string;
  tier: ColumnKeyTier;
}

// Anchored so a stray `..._planned_amount` / `..._available_stock` trailer does
// NOT masquerade as a variation cell. day/variation/station ids are UUIDs and tour
// is an integer — none contain `_`, so greedy `[^_]+` captures each segment
// exactly up to the next delimiter.
const DAY_VARIATION_RE =
  /^(.*?)day_([^_]+)_variation_([^_]+)(?:_tour_([^_]+)|_station_([^_]+))?$/;

/**
 * Parse a day×variation key into its parts, or return `null` if `key` is not
 * one (including the `_planned_amount` / `_available_stock` trailer leaves,
 * which are day-scoped but carry no variation).
 */
export function parseDayVariationKey(key: string): ParsedDayVariationKey | null {
  const match = DAY_VARIATION_RE.exec(key);
  if (!match) return null;
  const [, prefix, dayId, variationId, tour, station] = match;
  // The first three groups are not optional, so a match always fills them.
  return {
    prefix: prefix!,
    dayId: dayId!,
    variationId: variationId!,
    tour,
    station,
    tier: tour !== undefined ? "tour" : station !== undefined ? "station" : "bare",
  };
}

/** Cheap predicate: is `key` any day×variation cell (any prefix, any tier)? */
export function isDayVariationKey(key: string): boolean {
  return DAY_VARIATION_RE.test(key);
}

/** The planning mode that plans one amount per size for the whole week. */
export const WEEK_PLANNING_MODE = "weeks";

/** The planning modes from the coarsest to the finest. */
const PLANNING_MODES_BY_DETAIL = [
  WEEK_PLANNING_MODE,
  "basic",
  "tours",
  "stations",
];

/** The finer of two planning modes. */
export const finerPlanningMode = (a: string, b: string): string =>
  PLANNING_MODES_BY_DETAIL.indexOf(a) >= PLANNING_MODES_BY_DETAIL.indexOf(b)
    ? a
    : b;

/**
 * The cell a size is planned in for the whole week: the whole-day cell of the
 * week's first delivery day, which {@link spreadWeekAmounts} copies to the
 * other days.
 */
export function weekCellKey(
  deliveryDays: readonly PlanningDayTiers[],
  variationId: string | number,
): string | null {
  const firstDay = deliveryDays[0];
  return firstDay ? dayVariationKey({ dayId: firstDay.id!, variationId }) : null;
}

/**
 * `record` with each size's week amount (see {@link weekCellKey}) in the
 * whole-day cell of every delivery day, so the backend writes it to every
 * station of the week, as it writes a whole-day amount to every station of
 * the day.
 */
export function spreadWeekAmounts<T extends Record<string, unknown>>(
  record: T,
  deliveryDays: readonly PlanningDayTiers[],
  variations: readonly { id?: string | number }[],
): T {
  const spread: Record<string, unknown> = { ...record };
  for (const { id: variationId } of variations) {
    if (variationId === undefined) continue;
    const weekKey = weekCellKey(deliveryDays, variationId);
    if (weekKey === null) continue;
    for (const deliveryDay of deliveryDays) {
      spread[dayVariationKey({ dayId: deliveryDay.id!, variationId })] =
        record[weekKey];
    }
  }
  return spread as T;
}

/**
 * The key tier that a planning mode's editable cells live in:
 * `weeks` and `basic` → `bare`, `tours` → `tour`, `stations` → `station`
 * (unknown → `bare`).
 * The single mapping between the mode selector and the key grammar, so the
 * "which keys belong to this mode" scans and the structural key builders agree.
 */
export function planningModeTier(planningMode: string): ColumnKeyTier {
  return planningMode === "tours"
    ? "tour"
    : planningMode === "stations"
      ? "station"
      : "bare";
}

/**
 * Which granularity tier a day×variation `key` belongs to, or `null` if it is
 * not a day×variation key. Mirrors the mode filter the summary/save code uses:
 * `basic` ↔ `bare`, `tours` ↔ `tour`, `stations` ↔ `station`.
 */
export function dayVariationTier(key: string): ColumnKeyTier | null {
  return parseDayVariationKey(key)?.tier ?? null;
}

/** The parts of a delivery day that decide which tier its cells live in. */
export interface PlanningDayTiers {
  id?: string | number;
  used_tours?: readonly number[] | null;
  delivery_stations?: readonly { id: string | number }[] | null;
}

/**
 * The tier a delivery day's cells are planned in under `planningMode`. Every
 * station day carries a tour number, so the backend sends `used_tours: null`
 * only for a day without active station days; such a day has no tour or
 * station to plan per, so it is planned as a whole day in either mode, which
 * the backend fans out to every station of the day.
 */
export function dayCellTier(
  deliveryDay: PlanningDayTiers,
  planningMode: string,
): ColumnKeyTier {
  const tier = planningModeTier(planningMode);
  if (tier === "tour" && !deliveryDay.used_tours?.length) return "bare";
  if (tier === "station" && !deliveryDay.delivery_stations?.length) return "bare";
  return tier;
}

/**
 * The editable cell keys of one (day, variation) under `planningMode`: one per
 * tour, one per station, or the single whole-day key (see {@link dayCellTier}).
 */
export function dayCellKeys(
  deliveryDay: PlanningDayTiers,
  variationId: string | number,
  planningMode: string,
): string[] {
  const dayId = deliveryDay.id!;
  switch (dayCellTier(deliveryDay, planningMode)) {
    case "tour":
      return (deliveryDay.used_tours ?? []).map((tour) =>
        dayVariationKey({ dayId, variationId, tour }),
      );
    case "station":
      return (deliveryDay.delivery_stations ?? []).map((station) =>
        dayVariationKey({ dayId, variationId, station: station.id }),
      );
    default:
      return [dayVariationKey({ dayId, variationId })];
  }
}

/** How many amount columns a size's header spans over `deliveryDays`. */
export function amountColumnCount(
  deliveryDays: readonly PlanningDayTiers[],
  variationId: string | number,
  planningMode: string,
): number {
  return deliveryDays.flatMap((day) => dayCellKeys(day, variationId, planningMode))
    .length;
}
