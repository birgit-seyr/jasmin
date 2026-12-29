import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, type Key, type ReactNode } from "react";
import { hasWeekBegun, isWeekInPast } from "@shared/utils";
import {
  getWeekdayChoices,
  type WeekdayChoice,
} from "@shared/utils/weekdayChoices";
import { useTranslation } from "react-i18next";
import {
  commissioningSharesBulkUpdateUpdate,
  getCommissioningSharesGetDaysListQueryKey,
  useCommissioningSharesGetDaysList,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningSharesGetDaysListParams,
  Share,
} from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { WeekSelector } from "@shared/selectors";
import {
  EditableTable,
  gatedByPermissionOnlyEdit,
} from "@shared/tables";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { ExplainerText, PastWarningMessage, PageHeader } from "@shared/ui";
import {
  useInvalidateAfterTableMutation,
  useWashingCleaningVisibility,
  useYearWeekState,
} from "@hooks/index";

/** A weekday cell: the day's short name, marked when it differs from the
 *  share type's usual day. */
function weekdayCell(
  value: unknown,
  weekdayChoices: WeekdayChoice[],
  changed = false,
): ReactNode {
  if (typeof value !== "number") return "-";
  const label =
    weekdayChoices.find((choice) => choice.value === value)?.label ?? value;
  return changed ? <span className="changed-day">{label}</span> : label;
}

export default function ShareDays() {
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
  // The server refuses a change to a week whose Monday has come, so such a
  // week is read-only here, not only one more than a week back.
  const hasBegun = useMemo(
    () => hasWeekBegun(selectedYear, selectedWeek),
    [selectedYear, selectedWeek],
  );

  // Memoize so the same object reference is passed to the query hook and
  // the invalidator across renders. A fresh object every render would give
  // the query hook a new params identity each cycle.
  const listParams = useMemo<CommissioningSharesGetDaysListParams>(
    () => ({
      year: selectedYear,
      // The week picker offers no "all weeks", so a week is always picked.
      delivery_week: selectedWeek,
    }),
    [selectedYear, selectedWeek],
  );

  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const queryClient = useQueryClient();

  const { data: rawData, isFetching, isError } =
    useCommissioningSharesGetDaysList(listParams);
  const data = useMemo(
    () => (rawData ?? []) as unknown as TableRecord[],
    [rawData],
  );

  const invalidateData = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getCommissioningSharesGetDaysListQueryKey(listParams),
    });
  }, [queryClient, listParams]);
  const { onSaveSuccess, onDeleteSuccess } =
    useInvalidateAfterTableMutation(invalidateData);

  const weekdayChoices = useMemo(() => getWeekdayChoices(t), [t]);

  const customUpdate = useCallback(
    async (
      key: Key,
      formData: Record<string, unknown>,
    ): Promise<TableRecord> => {
      if (!key) return {} as TableRecord;

      // Convert key (id) back to delivery_day
      // Since id = delivery_day + 1, delivery_day = id - 1
      const deliveryDay = parseInt(String(key)) - 1;

      // A cleared day goes out as null: a moved delivery day then returns to
      // its own day, a work day to the delivery day's usual one. The selects'
      // blank option has the value "".
      const dataToSend = Object.keys(formData).reduce<
        Record<string, unknown>
      >((acc, fieldKey) => {
        if (formData[fieldKey] === "" || formData[fieldKey] === undefined) {
          acc[fieldKey] = null;
        } else {
          acc[fieldKey] = formData[fieldKey];
        }
        return acc;
      }, {});

      const response = await commissioningSharesBulkUpdateUpdate(
        {
          year: selectedYear,
          delivery_week: selectedWeek,
          day_number: deliveryDay,
        },
        dataToSend as unknown as Share,
      );

      // The response should be an array from get_days
      // Find the specific day that was updated
      const responseData = response as unknown as
        | Record<string, unknown>[]
        | Record<string, unknown>;
      const updatedDayData = Array.isArray(responseData)
        ? responseData.find((day) => day.delivery_day === deliveryDay)
        : responseData;

      // The table reports a thrown save as failed, so the row keeps the
      // office's values instead of turning blank.
      if (!updatedDayData) {
        throw new Error("The saved day is missing from the response");
      }

      // Make sure it has the correct structure with id field
      return {
        ...updatedDayData,
        id: updatedDayData.id || (updatedDayData.delivery_day as number) + 1,
      } as TableRecord;
    },
    [selectedYear, selectedWeek],
  );

  // A farm that hides washing or cleaning sets no days for them.
  const { showsWashing, showsCleaning } = useWashingCleaningVisibility();
  const columns = useMemo<EditableColumnConfig<TableRecord>[]>(
    () =>
      (
        [
          {
            title: t("configuration.delivery_day_shares"),
            dataIndex: "delivery_day",
            key: "delivery_day",
            inputType: "select",
            required: true,
            align: "center",
            width: "7em",
            options: weekdayChoices,
            render: (value: unknown) => weekdayCell(value, weekdayChoices),
            disabled: true,
          },
          {
            title: t("configuration.default_washing_day"),
            dataIndex: "washing_day",
            key: "washing_day",
            inputType: "select",
            required: false,
            width: "7em",
            align: "center",
            options: weekdayChoices,
            render: (value: unknown, record: TableRecord) =>
              weekdayCell(value, weekdayChoices, !!record.washing_day_changed),
          },
          {
            title: t("configuration.default_cleaning_day"),
            dataIndex: "cleaning_day",
            key: "cleaning_day",
            inputType: "select",
            required: false,
            align: "center",
            width: "7em",
            options: weekdayChoices,
            render: (value: unknown, record: TableRecord) =>
              weekdayCell(value, weekdayChoices, !!record.cleaning_day_changed),
          },
          {
            title: t("configuration.default_harvesting_day"),
            dataIndex: "harvesting_day",
            key: "harvesting_day",
            inputType: "select",
            required: false,
            width: "7em",
            align: "center",
            options: weekdayChoices,
            render: (value: unknown, record: TableRecord) =>
              weekdayCell(value, weekdayChoices, !!record.harvesting_day_changed),
          },
          {
            title: t("configuration.default_packing_day"),
            dataIndex: "packing_day",
            key: "packing_day",
            inputType: "select",
            required: false,
            width: "7em",
            align: "center",
            options: weekdayChoices,
            render: (value: unknown, record: TableRecord) =>
              weekdayCell(value, weekdayChoices, !!record.packing_day_changed),
          },
        ] satisfies EditableColumnConfig<TableRecord>[]
      ).filter(
        (column) =>
          (showsWashing || column.dataIndex !== "washing_day") &&
          (showsCleaning || column.dataIndex !== "cleaning_day"),
      ),
    [t, weekdayChoices, showsWashing, showsCleaning],
  );

  // Share days are edit-only, and only while the week hasn't begun.
  const permissions = useMemo(
    () => gatedByPermissionOnlyEdit(!hasBegun && isOffice),
    [hasBegun, isOffice],
  );

  return (
    <div>
      <PageHeader title={t("commissioning.share_delivery_days")} />
      <WeekSelector
        selectedYear={selectedYear}
        setSelectedYear={setSelectedYear}
        selectedWeek={selectedWeek}
        setSelectedWeek={(v) => v !== null && setSelectedWeek(v)}
      />
      {isPast ? (
        <PastWarningMessage>{t("table.past_week_readonly")}</PastWarningMessage>
      ) : (
        hasBegun && (
          <PastWarningMessage>
            {t("configuration.share_days_week_begun")}
          </PastWarningMessage>
        )
      )}
      {/* A row's id is its weekday, the same in every week, while the table
          remembers saved rows by id for as long as it is mounted: a new week
          gets a new table. */}
      <EditableTable
        key={`${selectedYear}-${selectedWeek}`}
        columns={columns}
        focusIndex="delivery_day"
        initialData={data}
        loading={isFetching}
        loadError={isError}
        onRetry={invalidateData}
        onSaveSuccess={onSaveSuccess}
        onDeleteSuccess={onDeleteSuccess}
        customUpdate={customUpdate}
        permissions={permissions}
        className="w-max custom-jasmin-table"
      />
      <ExplainerText title={t("common.info")}>
        {t("explainers.share_days")}
      </ExplainerText>
    </div>
  );
}
