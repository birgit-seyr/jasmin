import { Alert } from "antd";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useTranslation } from "react-i18next";

import {
  useStaffWeeklyPlanGridRetrieve,
} from "@shared/api/generated/staff/staff";
import type {
  WeeklyPlanEmployee,
  WeeklyPlanGrid,
} from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { WeekSelector } from "@shared/selectors";
import {
  AutoSaveIndicator,
  DndGrid,
  EmptyHint,
  ExplainerText,
  LoadFailedAlert,
  usePastelColorMap,
  PageHeader,
} from "@shared/ui";
import type { DndDragPayload, GridPos } from "@shared/ui";
import { hasWeekEnded, notify } from "@shared/utils";
import { useYearWeekState } from "@hooks/index";
import WeeklyPlanCell from "@features/staff/components/WeeklyPlanCell";
import WeeklyPlanCopyTools from "@features/staff/components/WeeklyPlanCopyTools";
import WeeklyPlanImageButton from "@features/staff/components/WeeklyPlanImageButton";
import WeeklyPlanPalette from "@features/staff/components/WeeklyPlanPalette";
import WeeklyPlanSizerRow from "@features/staff/components/WeeklyPlanSizerRow";
import { useSaveWeeklyPlan } from "@features/staff/hooks/useSaveWeeklyPlan";
import { STAFF_WEEKDAYS } from "@features/staff/utils/weekdays";
import {
  cellKey,
  cellsFromGrid,
  hasNoWorkdayCell,
} from "@features/staff/utils/weeklyPlanCells";

// Absent on all of them, an employee is left out of the palette.
const WORKDAYS = [0, 1, 2, 3, 4];

/** A flat grid row: which category + which line inside it. ``pos.row`` indexes
 *  into the flat list; ``pos.col`` is the weekday. */
interface FlatRow {
  categoryId: string;
  rowIndex: number;
}

/** True if any employee appears more than once in the same (category, day) —
 *  the invariant we enforce: a person may work several categories/days, but not
 *  the same category twice on one day (across rows). */
function hasCategoryDayDuplicate(state: Record<string, string>): boolean {
  const seen = new Set<string>();
  for (const [key, employeeId] of Object.entries(state)) {
    const [categoryId, , day] = key.split("|");
    const slot = `${categoryId}|${day}|${employeeId}`;
    if (seen.has(slot)) return true;
    seen.add(slot);
  }
  return false;
}

export default function WeeklyStaffPlan() {
  const { t } = useTranslation();
  const { isOffice } = useRoles();

  const { selectedYear, setSelectedYear, selectedWeek, setSelectedWeek } =
    useYearWeekState();
  const listParams = useMemo(
    () => ({ year: selectedYear, week: selectedWeek }),
    [selectedYear, selectedWeek],
  );
  // A week that is over is closed: the server refuses a save or a copy into
  // it.
  const weekIsOver = hasWeekEnded(selectedYear, selectedWeek);
  const canEdit = isOffice && !weekIsOver;

  const { saveWeek, isSaving, isSavingWeek, saveFailed } =
    useSaveWeeklyPlan(listParams);

  // Not while a save of this week runs: read before the save lands, the week
  // would come back without it. It is read again once the save is through.
  const {
    data: grid,
    isFetching,
    isError,
    refetch,
  } = useStaffWeeklyPlanGridRetrieve(listParams, {
    query: { enabled: !isSavingWeek },
  });

  // Editable grid state: filled cells only, keyed by `${category}|${row}|${day}`.
  const [cells, setCells] = useState<Record<string, string>>({});
  // Freshest cells for the DnD handlers (they run on DOM events, not in render).
  const cellsRef = useRef(cells);
  useLayoutEffect(() => {
    cellsRef.current = cells;
  }, [cells]);

  // Only a genuine user edit (place / remove / move) should POST — NOT the
  // seeding of `cells` from a freshly-fetched week. A ref the edit handlers set
  // flags real edits (mirrors the DeliveryTours pattern).
  const userEditedRef = useRef(false);

  // Seed local state whenever a new week's grid arrives. Starts empty, so a
  // grid already cached on mount seeds too.
  const [seededGrid, setSeededGrid] = useState<WeeklyPlanGrid>();
  if (grid !== seededGrid) {
    setSeededGrid(grid);
    if (grid) setCells(cellsFromGrid(grid));
  }

  // The grid lists a deactivated employee only while they hold a shift this
  // week, so the shift shows; the palette offers the active ones alone, and
  // of them not those absent the whole working week.
  const employees: WeeklyPlanEmployee[] = useMemo(
    () => grid?.employees ?? [],
    [grid],
  );
  const activeEmployees = useMemo(
    () => employees.filter((employee) => employee.is_active !== false),
    [employees],
  );
  const paletteEmployees = useMemo(
    () =>
      activeEmployees.filter(
        (employee) =>
          !WORKDAYS.every((day) => employee.absent_days.includes(day)),
      ),
    [activeEmployees],
  );
  const employeeById = useMemo(
    () => new Map(employees.map((e) => [e.id, e])),
    [employees],
  );
  // From the active employees, so a colour doesn't change with the week's
  // absences.
  const colorMap = usePastelColorMap(
    useMemo(() => activeEmployees.map((e) => e.id), [activeEmployees]),
  );
  const absentDaysByEmployee = useMemo(
    () => new Map(employees.map((e) => [e.id, new Set(e.absent_days)])),
    [employees],
  );
  const isAbsent = useCallback(
    (employeeId: string, day: number) =>
      absentDaysByEmployee.get(employeeId)?.has(day) ?? false,
    [absentDaysByEmployee],
  );

  // Live tally of how many cells each employee fills in the visible week —
  // shown as a small badge on their palette chip.
  const planCountByEmployee = useMemo(() => {
    const counts = new Map<string, number>();
    for (const employeeId of Object.values(cells)) {
      counts.set(employeeId, (counts.get(employeeId) ?? 0) + 1);
    }
    return counts;
  }, [cells]);

  // Shifts that fall on an absence, planned before it was known. They stay
  // until the office moves them; the grid marks them, on the days it shows.
  const conflictCount = useMemo(
    () =>
      Object.entries(cells).filter(([key, employeeId]) => {
        const day = Number(key.split("|")[2]);
        return STAFF_WEEKDAYS.includes(day) && isAbsent(employeeId, day);
      }).length,
    [cells, isAbsent],
  );

  // Flat row list (for pos.row) + its reverse (category,row → flat index).
  const flatRows = useMemo<FlatRow[]>(() => {
    const rows: FlatRow[] = [];
    grid?.categories.forEach((category) => {
      for (let rowIndex = 0; rowIndex < category.max_lines; rowIndex++) {
        rows.push({ categoryId: category.id, rowIndex });
      }
    });
    return rows;
  }, [grid]);
  const flatRowsRef = useRef(flatRows);
  useLayoutEffect(() => {
    flatRowsRef.current = flatRows;
  }, [flatRows]);
  const flatIndexByCell = useMemo(() => {
    const map = new Map<string, number>();
    flatRows.forEach((r, index) =>
      map.set(`${r.categoryId}|${r.rowIndex}`, index),
    );
    return map;
  }, [flatRows]);

  // Auto-save the whole week on any real edit (last-write-wins replace-all).
  useEffect(() => {
    if (!userEditedRef.current) return;
    userEditedRef.current = false;
    saveWeek(cells);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- saves only on a user edit, reading the week as of it
  }, [cells]);

  const handlePlace = useCallback(
    (payload: DndDragPayload, to: GridPos) => {
      const target = flatRowsRef.current[to.row];
      if (!target) return;

      const next = { ...cellsRef.current };
      const targetKey = cellKey(target.categoryId, target.rowIndex, to.col);
      if (payload.from) {
        const source = flatRowsRef.current[payload.from.row];
        if (!source) return;
        const sourceKey = cellKey(
          source.categoryId,
          source.rowIndex,
          payload.from.col,
        );
        const moved = next[sourceKey];
        // A pick-up kept over a week switch or a refetch may point at a cell
        // that holds someone else by now: move no one rather than them.
        if (moved !== payload.chip.id) return;
        const displaced = next[targetKey];
        delete next[sourceKey];
        next[targetKey] = moved;
        // Swap: the target's previous occupant falls back into the source cell.
        if (displaced !== undefined) next[sourceKey] = displaced;
      } else {
        // From the palette: repeatable ACROSS categories/days — an employee may
        // fill many cells, just not the same category twice on one day.
        next[targetKey] = payload.chip.id;
      }

      // Enforce the one-per-category-per-day rule client-side: reject the drop
      // (leave the grid untouched) rather than create a duplicate.
      if (hasCategoryDayDuplicate(next)) {
        notify.warning(t("staff.already_in_category_that_day"));
        return;
      }

      userEditedRef.current = true;
      setCells(next);
    },
    [t],
  );

  // No one goes to a day they're absent: not the chip placed, nor, in a swap,
  // the occupant it sends back to the chip's old day.
  const canPlace = useCallback(
    (payload: DndDragPayload, to: GridPos) => {
      if (isAbsent(payload.chip.id, to.col)) return false;
      const target = flatRowsRef.current[to.row];
      if (!payload.from || !target) return true;
      const displaced =
        cellsRef.current[cellKey(target.categoryId, target.rowIndex, to.col)];
      return !displaced || !isAbsent(displaced, payload.from.col);
    },
    [isAbsent],
  );

  const handleRemove = useCallback((pos: GridPos) => {
    const target = flatRowsRef.current[pos.row];
    if (!target) return;
    userEditedRef.current = true;
    setCells((prev) => {
      const next = { ...prev };
      delete next[cellKey(target.categoryId, target.rowIndex, pos.col)];
      return next;
    });
  }, []);

  // A week planned on the Saturday alone still takes a copy.
  const currentWeekIsEmpty = hasNoWorkdayCell(cells);

  // Focus the grid region after a copy: the copy tools go once the week is no
  // longer empty, so keyboard focus would otherwise be lost.
  const gridRegionRef = useRef<HTMLElement>(null);

  // The employee's name as a cell shows it, an inactive one marked so.
  const labelFor = useCallback(
    (employee: WeeklyPlanEmployee) =>
      employee.is_active === false
        ? t("staff.inactive_employee", {
            employee: employee.short_name_for_weekly_plan,
          })
        : employee.short_name_for_weekly_plan,
    [t],
  );

  // What a cell shows, in the grid and in the week's image alike. No tint for
  // an inactive employee, who has no palette colour, nor on an absence, shown
  // red.
  const cellAt = useCallback(
    (categoryId: string, rowIndex: number, day: number) => {
      const employeeId = cells[cellKey(categoryId, rowIndex, day)];
      const employee = employeeId
        ? (employeeById.get(employeeId) ?? null)
        : null;
      const absent = !!employee && isAbsent(employee.id, day);
      const inactive = employee?.is_active === false;
      return {
        employee,
        label: employee ? labelFor(employee) : "",
        color:
          employee && !inactive && !absent
            ? colorMap.get(employee.id)
            : undefined,
        absent,
      };
    },
    [cells, colorMap, employeeById, isAbsent, labelFor],
  );
  // Every name a cell can show, for the columns' common width.
  const allLabels = useMemo(
    () => [...new Set(employees.map(labelFor))],
    [employees, labelFor],
  );
  const imageCellAt = useCallback(
    (categoryId: string, rowIndex: number, day: number) => {
      const { employee, label, color, absent } = cellAt(
        categoryId,
        rowIndex,
        day,
      );
      return employee ? { label, color, absent } : null;
    },
    [cellAt],
  );

  const hasCategories = (grid?.categories.length ?? 0) > 0;

  return (
    <>
      <PageHeader title={t("staff.weekly_staff_plan")} />
      <AutoSaveIndicator
        saving={isSaving}
        hasChanges={false}
        failed={saveFailed}
      />
      <WeekSelector
        selectedYear={selectedYear}
        setSelectedYear={setSelectedYear}
        selectedWeek={selectedWeek}
        setSelectedWeek={setSelectedWeek}
      />
      {grid && hasCategories && (
        <div className="mt-16">
          <WeeklyPlanImageButton
            year={selectedYear}
            week={selectedWeek}
            categories={grid.categories}
            cellAt={imageCellAt}
            disabled={Object.keys(cells).length === 0}
          />
        </div>
      )}
      {isOffice && weekIsOver && (
        <p className="color-text-tertiary mt-16">{t("staff.week_is_over")}</p>
      )}
      {isError && !grid && <LoadFailedAlert onRetry={() => void refetch()} />}
      {/* Only once the week is known: until then the cells are not its own. */}
      {grid && canEdit && currentWeekIsEmpty && (
        <WeeklyPlanCopyTools
          key={`${selectedYear}-${selectedWeek}`}
          year={selectedYear}
          week={selectedWeek}
          onCopied={() => gridRegionRef.current?.focus()}
        />
      )}
      {conflictCount > 0 && (
        <Alert
          type="warning"
          showIcon
          className="mb-1em"
          title={t("staff.absence_conflicts", { count: conflictCount })}
        />
      )}
      <DndGrid
        onPlace={handlePlace}
        onRemove={handleRemove}
        canPlace={canPlace}
      >
        <div className="weekly-plan-page">
          {!grid ? null : !hasCategories ? (
            <EmptyHint>{t("staff.no_categories")}</EmptyHint>
          ) : (
            <div className="weekly-plan-layout">
              <WeeklyPlanPalette
                employees={paletteEmployees}
                planCountByEmployee={planCountByEmployee}
                colorMap={colorMap}
                canDrag={canEdit}
                everyoneAbsent={activeEmployees.length > 0}
              />

              <section
                className="weekly-plan-grid-wrap"
                aria-label={t("staff.grid_caption", {
                  week: selectedWeek,
                  year: selectedYear,
                })}
                tabIndex={-1}
                ref={gridRegionRef}
              >
                <table
                  className="weekly-plan-grid-table"
                  aria-label={t("staff.grid_caption", {
                    week: selectedWeek,
                    year: selectedYear,
                  })}
                >
                  <thead>
                    <tr>
                      <th className="weekly-plan-th-row-label" scope="col" />
                      {STAFF_WEEKDAYS.map((day) => (
                        <th key={day} scope="col">
                          {t(`commissioning.weekdays.${day}`)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  {grid?.categories.map((category) => (
                    <tbody
                      key={category.id}
                      className="weekly-plan-category-group"
                    >
                      <tr className="weekly-plan-category-row">
                        <th colSpan={STAFF_WEEKDAYS.length + 1} scope="colgroup">
                          {category.name}
                        </th>
                      </tr>
                      {Array.from(
                        { length: category.max_lines },
                        (_, rowIndex) => (
                          <tr key={`${category.id}-${rowIndex}`}>
                            <th className="weekly-plan-row-label" scope="row">
                              {rowIndex + 1}
                            </th>
                            {STAFF_WEEKDAYS.map((day) => {
                              const { employee, label, color, absent } =
                                cellAt(category.id, rowIndex, day);
                              return (
                                <WeeklyPlanCell
                                  key={day}
                                  flatIndex={
                                    flatIndexByCell.get(
                                      `${category.id}|${rowIndex}`,
                                    ) ?? 0
                                  }
                                  categoryName={category.name}
                                  rowIndex={rowIndex}
                                  day={day}
                                  employee={employee}
                                  label={label}
                                  color={color}
                                  absent={absent}
                                  canEdit={canEdit}
                                />
                              );
                            })}
                          </tr>
                        ),
                      )}
                    </tbody>
                  ))}
                  <WeeklyPlanSizerRow
                    labels={allLabels}
                    days={STAFF_WEEKDAYS}
                    canEdit={canEdit}
                  />
                </table>
              </section>
            </div>
          )}

          {(isFetching || isSavingWeek) && !grid && (
            <p className="color-text-tertiary">{t("common.loading")}</p>
          )}
        </div>
      </DndGrid>
      <ExplainerText>
        {t("explainers.weekly_plan")}
      </ExplainerText>
    </>
  );
}
