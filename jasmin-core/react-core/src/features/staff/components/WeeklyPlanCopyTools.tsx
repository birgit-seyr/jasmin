import { Button, Select } from "antd";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { useQueryClient } from "@tanstack/react-query";
import type { TFunction } from "i18next";

import {
  getStaffWeeklyPlanGridRetrieveQueryKey,
  useStaffWeeklyPlanCopyCreate,
} from "@shared/api/generated/staff/staff";
import type {
  WeeklyPlanCopyResult,
  WeeklyPlanNotRestoredCell,
} from "@shared/api/generated/models";
import { notify, previousIsoWeek, weeksInIsoYear } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import {
  cellsFromGrid,
  hasNoWorkdayCell,
} from "@features/staff/utils/weeklyPlanCells";

/**
 * "Anna (MO, DI), Ben (FR)": the employees of ``cells`` with their weekdays,
 * each day followed by its category where ``withCategory`` asks for it.
 */
function describeCells(
  cells: WeeklyPlanNotRestoredCell[],
  copied: WeeklyPlanCopyResult,
  t: TFunction,
  withCategory = false,
): string {
  const nameOf = new Map(
    copied.employees.map((employee) => [
      employee.id,
      employee.short_name_for_weekly_plan,
    ]),
  );
  const categoryOf = new Map(
    copied.categories.map((category) => [category.id, category.name]),
  );
  const daysPerEmployee = new Map<string, string[]>();
  for (const cell of cells) {
    const day = t(`commissioning.weekdays.${cell.day}`);
    const days = daysPerEmployee.get(cell.employee_id) ?? [];
    days.push(
      withCategory ? `${day} ${categoryOf.get(cell.category_id) ?? ""}` : day,
    );
    daysPerEmployee.set(cell.employee_id, days);
  }
  return [...daysPerEmployee]
    .map(
      ([employeeId, days]) =>
        `${nameOf.get(employeeId) ?? ""} (${[...new Set(days)].join(", ")})`,
    )
    .join(", ");
}

interface WeeklyPlanCopyToolsProps {
  year: number;
  week: number;
  /** Called once a copy has filled the week, while the tools are still shown. */
  onCopied: () => void;
}

/**
 * Copies another week's plan into the empty ``week`` of ``year``. The source
 * is the week before by default, in week 1 the last week of the year before;
 * any week of this year or the one before can be picked instead. Render it
 * with a key per week, so a pick never carries over to another week.
 *
 * The copy also puts back the employees an absence took out of the source
 * week; the toast names them, and a warning names those no row was left for.
 * A source week without a plan copies nothing, and the toast says so.
 */
export default function WeeklyPlanCopyTools({
  year,
  week,
  onCopied,
}: WeeklyPlanCopyToolsProps) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();

  // A source as "<year>-<week>"; null keeps the default.
  const [pickedSource, setPickedSource] = useState<string | null>(null);
  const lastYear = year - 1;
  const weekBefore = previousIsoWeek(year, week);
  const source = pickedSource ?? `${weekBefore.year}-${weekBefore.week}`;

  const sourceOptions = useMemo(
    () => [
      ...Array.from({ length: weeksInIsoYear(lastYear) }, (_, index) => ({
        value: `${lastYear}-${index + 1}`,
        label: t("staff.week_of_year_option", {
          week: index + 1,
          year: lastYear,
        }),
      })),
      ...Array.from({ length: weeksInIsoYear(year) }, (_, index) => index + 1)
        .filter((other) => other !== week)
        .map((other) => ({
          value: `${year}-${other}`,
          label: t("staff.week_option", { week: other }),
        })),
    ],
    [lastYear, t, week, year],
  );

  const { mutate: copyWeek, isPending: isCopying } =
    useStaffWeeklyPlanCopyCreate({
      mutation: {
        meta: { silent: true },
        onSuccess: (copied) => {
          void queryClient.invalidateQueries({
            queryKey: getStaffWeeklyPlanGridRetrieveQueryKey({ year, week }),
          });
          if (hasNoWorkdayCell(cellsFromGrid(copied))) {
            notify.info(t("staff.copy_source_empty"));
            return;
          }
          notify.success(
            copied.restored.length > 0
              ? t("staff.weekly_plan_copied_with_restored", {
                  employees: describeCells(copied.restored, copied, t),
                })
              : t("staff.weekly_plan_copied_success"),
          );
          if (copied.not_restored.length > 0) {
            notify.warning(
              t("staff.weekly_plan_copy_not_restored", {
                employees: describeCells(copied.not_restored, copied, t, true),
              }),
            );
          }
          onCopied();
        },
        onError: (error) => {
          notify.error(
            getErrorMessage(error, t("staff.copy_target_not_empty")),
          );
        },
      },
    });

  const handleCopy = () => {
    const [fromYear, fromWeek] = source.split("-").map(Number);
    if (fromYear === undefined || fromWeek === undefined) return;
    copyWeek({
      data: { year, from_year: fromYear, from_week: fromWeek, to_week: week },
    });
  };

  return (
    <div className="weekly-plan-toolbar">
      <div className="weekly-plan-copy">
        <label className="weekly-plan-copy-field">
          {t("staff.copy_weekly_plan_from")}
          <Select
            aria-label={t("staff.copy_weekly_plan_from")}
            size="small"
            showSearch={{ optionFilterProp: "label" }}
            className="weekly-plan-copy-select"
            value={source}
            onChange={(value) => setPickedSource(value)}
            options={sourceOptions}
          />
        </label>
        <Button
          type="primary"
          size="small"
          onClick={handleCopy}
          loading={isCopying}
        >
          {t("staff.copy_into_this_week")}
        </Button>
      </div>
    </div>
  );
}
