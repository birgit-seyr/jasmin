import { useMutationState, useQueryClient } from "@tanstack/react-query";
import { Checkbox } from "antd";
import type { TableColumnsType } from "antd";
import { useCallback, useEffect, useMemo, useRef } from "react";
import { useTranslation } from "react-i18next";

import {
  getStaffSaturdayShiftsYearCreateMutationOptions,
  getStaffSaturdayShiftsYearRetrieveQueryKey,
  getStaffWeeklyPlanGridRetrieveQueryKey,
  useStaffSaturdayShiftsYearCreate,
  useStaffSaturdayShiftsYearRetrieve,
} from "@shared/api/generated/staff/staff";
import type {
  SaturdayShiftEmployee,
  SaturdayShiftSetRequest,
  SaturdayShiftYear,
} from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { YearSelector } from "@shared/selectors";
import { ReadOnlyReportTable, type TotalsRow } from "@shared/tables";
import { AutoSaveIndicator, ExplainerText, PageHeader } from "@shared/ui";
import {
  dateForWeekDayNumber,
  generatePdfFilename,
  hasWeekEnded,
  notify,
} from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import { useDateFormat, useTenant, useYearWeekState } from "@hooks/index";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import type { SaturdayShiftsPDFProps } from "@features/staff/pdfs/SaturdayShiftsPDF";
import SaturdayShiftsPDFGenerator from "@features/staff/pdfs/SaturdayShiftsPDFGenerator";
import { SATURDAY } from "@features/staff/utils/weekdays";

const SAVE_MUTATION_KEY =
  getStaffSaturdayShiftsYearCreateMutationOptions().mutationKey;

/**
 * A year of Saturday shifts, a cross per ISO week an employee works its
 * Saturday, under a row counting them per week. A cross saves at once. It is
 * the employee's Saturday row in the weekly plan: the server places a new one
 * there, so the plan shows it.
 */
export default function SaturdayShifts() {
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const queryClient = useQueryClient();
  const { isOffice } = useRoles();
  const { selectedYear, setSelectedYear, currentYear, currentWeek } =
    useYearWeekState();
  const { formatDate, mobileDateFormat } = useDateFormat();
  const { tenantName, logoUrl } = useTenant();

  const yearParams = useMemo(() => ({ year: selectedYear }), [selectedYear]);
  const {
    data: saturdays,
    isFetching,
    isError: loadFailed,
    refetch,
  } = useStaffSaturdayShiftsYearRetrieve(yearParams);

  // The current year opens on the current week, once per year shown: a save
  // changes the data too, and must not scroll away from the cross just set.
  const tableRef = useRef<HTMLDivElement>(null);
  const scrolledYear = useRef<number | null>(null);
  useEffect(() => {
    if (!saturdays || scrolledYear.current === saturdays.year) return;
    scrolledYear.current = saturdays.year;
    if (saturdays.year !== currentYear) return;
    tableRef.current
      ?.querySelector("th.saturday-shifts-current-week")
      ?.scrollIntoView?.({ inline: "center", block: "nearest" });
  }, [saturdays, currentYear]);

  // Writes one employee's row into the cached year, leaving the others as
  // they are, so a save's answer can't undo a cross set meanwhile in another
  // row.
  const showEmployee = useCallback(
    (
      year: number,
      employeeId: string,
      change: Partial<SaturdayShiftEmployee>,
    ) =>
      queryClient.setQueryData<SaturdayShiftYear>(
        getStaffSaturdayShiftsYearRetrieveQueryKey({ year }),
        (cached) =>
          cached && {
            ...cached,
            employees: cached.employees.map((employee) =>
              employee.id === employeeId ? { ...employee, ...change } : employee,
            ),
          },
      ),
    [queryClient],
  );

  // Each row's weeks as they were before its unsaved cross, for a refused save
  // to put back: the reload after it may fail as well.
  const weeksBeforeCrossRef = useRef(new Map<string, number[]>());

  const { mutate: saveShift, isError: saveFailed } =
    useStaffSaturdayShiftsYearCreate({
      mutation: {
        meta: { silent: true },
        onSuccess: (savedYear, { data }) => {
          const saved = savedYear.employees.find(
            (employee) => employee.id === data.employee_id,
          );
          if (saved) showEmployee(data.year, saved.id, saved);
          void queryClient.invalidateQueries({
            queryKey: getStaffWeeklyPlanGridRetrieveQueryKey(),
          });
        },
        onError: (error, { data }) => {
          notify.error(getErrorMessage(error, t("staff.save_failed")));
          const weeks = weeksBeforeCrossRef.current.get(data.employee_id);
          if (weeks) showEmployee(data.year, data.employee_id, { weeks });
          void queryClient.invalidateQueries({
            queryKey: getStaffSaturdayShiftsYearRetrieveQueryKey({
              year: data.year,
            }),
          });
        },
      },
    });
  // A row waits for its save before it takes the next cross, so an answer
  // never shows the row as it was before a later cross.
  const savingEmployees = useMutationState({
    filters: { mutationKey: SAVE_MUTATION_KEY, status: "pending" },
    select: (mutation) =>
      (
        mutation.state.variables as
          | { data: SaturdayShiftSetRequest }
          | undefined
      )?.data.employee_id,
  });

  const setOnDuty = useCallback(
    (employee: SaturdayShiftEmployee, week: number, onDuty: boolean) => {
      const weeks = onDuty
        ? [...employee.weeks, week].sort((a, b) => a - b)
        : employee.weeks.filter((other) => other !== week);
      weeksBeforeCrossRef.current.set(employee.id, employee.weeks);
      showEmployee(selectedYear, employee.id, { weeks });
      saveShift({
        data: {
          year: selectedYear,
          week,
          employee_id: employee.id,
          on_duty: onDuty,
        },
      });
    },
    [saveShift, selectedYear, showEmployee],
  );

  // The year for the PDF: every employee the page lists, with the date of
  // each Saturday they work.
  const pdfProps = useMemo<SaturdayShiftsPDFProps>(() => {
    const year = saturdays?.year ?? selectedYear;
    return {
      year,
      tenant: { name: tenantName, logoUrl },
      t: tenantT,
      rows: (saturdays?.employees ?? []).map((employee) => ({
        id: employee.id,
        name: employee.short_name_for_weekly_plan,
        inactive: !employee.is_active,
        saturdays: employee.weeks.map((week) => {
          const saturday = dateForWeekDayNumber(year, week, SATURDAY);
          return {
            // The last ISO week's Saturday can fall in January of the next
            // year, and is then written with its year.
            date:
              formatDate(
                saturday,
                saturday.year() === year ? mobileDateFormat : undefined,
              ) ?? "",
            absent: employee.absent_weeks.includes(week),
          };
        }),
      })),
    };
  }, [
    formatDate,
    logoUrl,
    mobileDateFormat,
    saturdays,
    selectedYear,
    tenantT,
    tenantName,
  ]);

  const weekCount = saturdays?.weeks ?? 0;
  // How many work each week's Saturday, under the name and count columns'
  // label, which stays in view as those two columns do.
  const totalsRow = useMemo<TotalsRow | null>(() => {
    if (!saturdays?.employees.length) return null;
    const onDutyPerWeek = new Map<number, number>();
    for (const employee of saturdays.employees) {
      for (const week of employee.weeks) {
        onDutyPerWeek.set(week, (onDutyPerWeek.get(week) ?? 0) + 1);
      }
    }
    const shownCurrentWeek =
      saturdays.year === currentYear ? currentWeek : null;
    return {
      label: t("staff.sum"),
      labelColSpan: 2,
      labelFixed: true,
      cells: Array.from({ length: saturdays.weeks }, (_, index) => ({
        value: onDutyPerWeek.get(index + 1) ?? 0,
        className:
          index + 1 === shownCurrentWeek
            ? "saturday-shifts-current-week"
            : undefined,
      })),
    };
  }, [currentWeek, currentYear, saturdays, t]);

  const columns = useMemo<TableColumnsType<SaturdayShiftEmployee>>(() => {
    const crossFor = (employee: SaturdayShiftEmployee, week: number) => {
      const onDuty = employee.weeks.includes(week);
      const absent = employee.absent_weeks.includes(week);
      const label = { employee: employee.short_name_for_weekly_plan, week };
      // No new shift on an absent Saturday or for an inactive employee; one
      // they hold can still be taken away. A week that is over is closed.
      const settable = onDuty || (!absent && employee.is_active);
      return (
        <Checkbox
          checked={onDuty}
          className={onDuty && absent ? "saturday-shift-conflict" : undefined}
          disabled={
            !isOffice ||
            !settable ||
            hasWeekEnded(selectedYear, week) ||
            savingEmployees.includes(employee.id)
          }
          aria-label={
            absent
              ? t("staff.saturday_shift_absent", label)
              : t("staff.saturday_shift", label)
          }
          onChange={(event) => setOnDuty(employee, week, event.target.checked)}
        />
      );
    };
    return [
      {
        title: t("staff.employee"),
        dataIndex: "short_name_for_weekly_plan",
        key: "short_name_for_weekly_plan",
        fixed: "left",
        width: "12em",
        render: (name: string, employee) =>
          employee.is_active
            ? name
            : t("staff.inactive_employee", { employee: name }),
      },
      {
        title: t("staff.saturday_shift_count"),
        key: "count",
        fixed: "left",
        width: "6em",
        align: "center",
        sorter: (a, b) => a.weeks.length - b.weeks.length,
        sortDirections: ["descend", "ascend"],
        showSorterTooltip: false,
        render: (_: unknown, employee) => employee.weeks.length,
      },
      ...Array.from({ length: weekCount }, (_, index) => {
        const week = index + 1;
        const isCurrent = selectedYear === currentYear && week === currentWeek;
        return {
          title: t("staff.week_option", { week }),
          key: `week_${week}`,
          align: "center" as const,
          width: "6.5em",
          className: isCurrent ? "saturday-shifts-current-week" : undefined,
          onHeaderCell: () =>
            isCurrent ? { "aria-current": "date" as const } : {},
          // Ascending puts whoever works that Saturday on top.
          sorter: (a: SaturdayShiftEmployee, b: SaturdayShiftEmployee) =>
            Number(b.weeks.includes(week)) - Number(a.weeks.includes(week)),
          showSorterTooltip: false,
          render: (_: unknown, employee: SaturdayShiftEmployee) =>
            crossFor(employee, week),
        };
      }),
    ];
  }, [
    currentWeek,
    currentYear,
    isOffice,
    savingEmployees,
    selectedYear,
    setOnDuty,
    t,
    weekCount,
  ]);

  return (
    <div>
      <PageHeader title={t("staff.saturday_shifts")} />
      <AutoSaveIndicator
        saving={savingEmployees.length > 0}
        hasChanges={false}
        failed={saveFailed}
      />
      <YearSelector
        selectedYear={selectedYear}
        setSelectedYear={setSelectedYear}
      />
      <div className="mt-16">
        <SaturdayShiftsPDFGenerator
          documentProps={pdfProps}
          isReady={!isFetching && !!saturdays}
          filename={generatePdfFilename([
            tenantT("staff.saturday_shifts"),
            pdfProps.year,
          ])}
          buttonText={t("staff.saturday_shifts_pdf")}
        />
      </div>
      <div ref={tableRef} className="saturday-shifts-table mt-16">
        <ReadOnlyReportTable<SaturdayShiftEmployee>
          searchable
          totalsRow={totalsRow}
          sortScope={selectedYear}
          rowKey="id"
          columns={columns}
          dataSource={saturdays?.employees ?? []}
          loading={isFetching}
          loadError={loadFailed}
          onRetry={() => void refetch()}
          pagination={false}
          scroll={{ x: "max-content" }}
        />
      </div>
      <ExplainerText>
        {t("explainers.saturday_shifts")}
      </ExplainerText>
    </div>
  );
}
