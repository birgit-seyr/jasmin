import dayjs, { type Dayjs } from "dayjs";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import type { EditableColumnConfig, TableRecord } from "@shared/tables/BasicEditableTable/types";
import ToolTipIcon from "@shared/ui/ToolTipIcon";
import { isFieldDisabled } from "@shared/utils";
import { outsideWindow, type ValidityWindow } from "@shared/utils/validityRange";
import { useDateFormat } from "../configuration/useDateFormat";
import { isNewRow } from "@shared/tables/newRow";

/** Where a saved row's start may move — see ``validFromEarlierMove``. */
export interface EarlierStartWindow {
  /** The row's stored start. */
  savedStart: Dayjs;
  /** The earliest start the backend accepts for the row; ``null`` if none is known. */
  floor: Dayjs | null;
  /** Whether later Mondays stay open too, under the usual rules. */
  laterAllowed: boolean;
}

/**
 * Returns reusable valid_from (Monday-only) and valid_until (Sunday-only)
 * column definitions for any EditableTable backed by a TimeBoundMixin model.
 */
interface TimeBoundColumnOptions {
  /**
   * The fields whose values form a row's overlap group — the model's
   * `overlap_unique_fields`. The rows of a group may not share a day, and a
   * new row closes the group's open row the day before it starts; the table
   * refuses a save that breaks this, in the backend's words. `null` for rows
   * that may overlap (subscriptions).
   */
  overlapGroup: readonly string[] | null;
  validFromRequired?: boolean;
  validUntilRequired?: boolean;
  width?: string;
  /**
   * Restrict ``valid_from`` to the first Monday on or after today — no past
   * dates. Use on forward-looking operational configs (delivery days, station
   * days, delivery-exception periods) where a past start is never valid (the
   * backend already rejects it). Already-saved past rows keep rendering; the
   * floor only blocks NEW selections, and ``isFieldDisabled`` already locks
   * ``valid_from`` on saved in-use rows. Default ``false`` — catalogue / price /
   * back-dated surfaces keep the past open.
   */
  validFromFutureOnly?: boolean;
  /**
   * The window a SAVED row's start may move back in (the tenant's onboarding
   * mode), or ``null`` to keep the row on the usual rules. With a window the
   * picker offers the Mondays from ``floor`` up to the stored start, later
   * Mondays only when ``laterAllowed``, and the start stays editable even on
   * an in-use row. New rows stay future-only: the backend refuses a past start
   * on create. Pass a stable function (``useEarlierStartWindow``).
   */
  validFromEarlierMove?: (record: TableRecord) => EarlierStartWindow | null;
  /**
   * Lock ``valid_from`` on every saved row, not only on in-use ones (a start
   * set on create only) — except for a move back in its
   * ``validFromEarlierMove`` window.
   */
  validFromLockedOnSave?: boolean;
  /**
   * Per-row lower bound for ``valid_until``: dates before ``minDate`` are
   * disabled, and ``blockAll`` disables EVERY date (a still-active child — e.g.
   * an open-ended subscription/variation — makes any end date invalid). Stops
   * the office picking an end date the backend would reject for stranding
   * children. (The cross-field ``valid_until > valid_from`` rule is always
   * enforced separately, regardless of this option.)
   */
  validUntilFloor?: (record: TableRecord) => {
    minDate?: Dayjs | null;
    blockAll?: boolean;
  };
  /**
   * The window every row lies in, its parent's validity: both pickers disable
   * the dates outside it. Pass a stable object.
   */
  withinPeriod?: ValidityWindow | null;
}

export const useTimeBoundColumns = (options: TimeBoundColumnOptions) => {
  const {
    overlapGroup,
    validFromRequired = true,
    validUntilRequired = false,
    width = "10em",
    validFromFutureOnly = false,
    validFromEarlierMove,
    validFromLockedOnSave = false,
    validUntilFloor,
    withinPeriod,
  } = options;

  const { t } = useTranslation();
  const { dateFormat } = useDateFormat();
  // Keyed as a string, so a caller's inline array doesn't renew the column —
  // and make the table re-read its rows — on every render.
  const overlapGroupKey = overlapGroup ? overlapGroup.join(",") : null;

  // The first Monday on or after today (equal to today when today is a Monday,
  // otherwise next Monday) — the earliest a future-only ``valid_from`` may be.
  // Core ``day()`` (0=Sun … 6=Sat), no isoWeek plugin (see below).
  const earliestValidFrom = useMemo(() => {
    const today = dayjs().startOf("day");
    const monday = today.day(1); // Monday of the current (Sun–Sat) week
    return monday.isBefore(today, "day") ? monday.add(7, "day") : monday;
  }, []);

  // valid_from: Mondays only, and — when ``validFromFutureOnly`` — not before
  // the first upcoming Monday, except for a saved row's move back into its
  // ``validFromEarlierMove`` window. Uses core ``day()`` rather than the ``isoWeek``
  // plugin's ``isoWeekday()``: ``day()`` needs no ``dayjs.extend`` and is
  // immune to chunk load-order. Relying on the plugin here would crash the
  // picker if this column mounted before any module had run
  // ``dayjs.extend(isoWeek)`` (``isoWeekday`` undefined).
  const disabledDateValidFrom = useMemo(
    () => (current: unknown, record?: TableRecord) => {
      const day = current as Dayjs | undefined;
      if (!day) return false;
      if (day.day() !== 1) return true;
      const moveWindow = record ? validFromEarlierMove?.(record) : null;
      if (moveWindow) {
        if (moveWindow.floor && day.isBefore(moveWindow.floor, "day")) {
          return true;
        }
        if (!day.isAfter(moveWindow.savedStart, "day")) return false;
        if (!moveWindow.laterAllowed) return true;
      }
      if (validFromFutureOnly && day.isBefore(earliestValidFrom, "day")) {
        return true;
      }
      return outsideWindow(day, withinPeriod);
    },
    [validFromFutureOnly, earliestValidFrom, validFromEarlierMove, withinPeriod],
  );

  // A saved row's start is locked when in use (or on every saved row with
  // ``validFromLockedOnSave``), unless it may move back in onboarding mode.
  const validFromDisabled = useMemo(() => {
    if (!validFromEarlierMove && !validFromLockedOnSave) return isFieldDisabled;
    return (record: TableRecord) =>
      !validFromEarlierMove?.(record) &&
      (validFromLockedOnSave ? !isNewRow(record) : isFieldDisabled(record));
  }, [validFromEarlierMove, validFromLockedOnSave]);

  // valid_until: Sundays only; strictly AFTER the (live) valid_from — a range
  // end can never precede its start; and not before any supplied per-row floor
  // (a still-active child forces the row open-ended → blockAll).
  const disabledDateValidUntil = useMemo(
    () => (current: unknown, record?: TableRecord) => {
      const day = current as Dayjs | undefined;
      if (!day) return false;
      if (day.day() !== 0) return true;
      // Cross-field: ``record`` is the live row (form values merged), so this
      // tracks the valid_from the office just picked. valid_until must land
      // after it — the backend enforces the same rule.
      const validFromRaw = record?.valid_from;
      if (validFromRaw) {
        const validFrom = dayjs(validFromRaw as string);
        if (validFrom.isValid() && !day.isAfter(validFrom, "day")) return true;
      }
      if (validUntilFloor && record) {
        const { minDate, blockAll } = validUntilFloor(record);
        if (blockAll) return true;
        if (minDate && day.isBefore(minDate, "day")) return true;
      }
      return outsideWindow(day, { valid_until: withinPeriod?.valid_until });
    },
    [validUntilFloor, withinPeriod],
  );

  const validFromColumn = useMemo<EditableColumnConfig<TableRecord>>(
    () => ({
      title: (
        <>
          {t("configuration.valid_from")}
          <ToolTipIcon title={t("configuration.valid_from_must_be_monday")} />
        </>
      ),
      dataIndex: "valid_from",
      key: "valid_from",
      inputType: "datepicker",
      required: validFromRequired,
      width,
      align: "center",
      disabledDate: disabledDateValidFrom,
      disabled: validFromDisabled,
      overlapGroup:
        overlapGroupKey === null ? null : overlapGroupKey.split(",").filter(Boolean),
      render: (value: unknown) => (value ? dayjs(value as string).format(dateFormat) : (value as string)),
    }),
    [t, dateFormat, validFromRequired, width, disabledDateValidFrom, validFromDisabled, overlapGroupKey],
  );

  const validUntilColumn = useMemo<EditableColumnConfig<TableRecord>>(
    () => ({
      title: (
        <>
          {t("configuration.valid_until")}
          <ToolTipIcon title={t("configuration.valid_until_must_be_sunday")} />
        </>
      ),
      dataIndex: "valid_until",
      key: "valid_until",
      inputType: "datepicker",
      required: validUntilRequired,
      width,
      align: "center",
      disabledDate: disabledDateValidUntil,
      render: (value: unknown) => (value ? dayjs(value as string).format(dateFormat) : ""),
    }),
    [t, dateFormat, validUntilRequired, width, disabledDateValidUntil],
  );

  return { validFromColumn, validUntilColumn };
};
