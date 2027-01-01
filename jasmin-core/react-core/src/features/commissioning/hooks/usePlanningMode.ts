import { useEffect, useRef, useState } from "react";
import { finerPlanningMode, WEEK_PLANNING_MODE } from "./columns/columnKeys";

interface UsePlanningModeParams {
  /** The farm's ``default_planning_granularity``. */
  defaultMode: string;
  /** Whether the week's amounts are the same on every delivery day, at every
   *  station of a day, and at every station of a tour; undefined until the
   *  check has answered. */
  weeksOk: boolean | undefined;
  daysOk: boolean | undefined;
  toursOk: boolean | undefined;
  toursExist: boolean;
  /** Whether the week has more than one delivery day; with one, planning by
   *  week is planning by day. */
  severalDays: boolean;
  /** False while the week's delivery days are still loading. */
  ready: boolean;
  /** The week (and share option) shown; a new one opens afresh. */
  week: string;
}

/**
 * The share planning's mode. A week opens in the farm's default mode, or in a
 * finer one where its planned amounts already differ below that level
 * (between its days, the tours of a day, or the stations of a tour), so
 * nothing planned is hidden; a farm planning by weeks plans by days where the
 * week has a single delivery day, and one planning by tours where the week has
 * none. A new answer for the same week, after a save, only ever refines the
 * mode, so a mode picked in the selector stays. An effect, not a derived
 * value: a derived value would override the selector on every render.
 */
export function usePlanningMode({
  defaultMode,
  weeksOk,
  daysOk,
  toursOk,
  toursExist,
  severalDays,
  ready,
  week,
}: UsePlanningModeParams): [string, (mode: string) => void] {
  const [planningMode, setPlanningMode] = useState<string>(defaultMode);
  const openedAs = useRef<string | null>(null);

  useEffect(() => {
    if (daysOk === undefined || toursOk === undefined || !ready) return;
    const neededMode =
      weeksOk && severalDays
        ? WEEK_PLANNING_MODE
        : daysOk
          ? "basic"
          : toursOk && toursExist
            ? "tours"
            : "stations";
    // A changed farm default opens the week afresh too: after a reload the
    // tenant's settings can arrive after the week, which opened on the
    // fallback default.
    const opening = `${week}|${defaultMode}`;
    const opensWeek = openedAs.current !== opening;
    openedAs.current = opening;
    const farmDefault =
      (defaultMode === "tours" && !toursExist) ||
      (defaultMode === WEEK_PLANNING_MODE && !severalDays)
        ? "basic"
        : defaultMode;
    setPlanningMode((current) =>
      finerPlanningMode(opensWeek ? farmDefault : current, neededMode),
    );
  }, [
    weeksOk,
    daysOk,
    toursOk,
    toursExist,
    severalDays,
    ready,
    week,
    defaultMode,
  ]);

  return [planningMode, setPlanningMode];
}
