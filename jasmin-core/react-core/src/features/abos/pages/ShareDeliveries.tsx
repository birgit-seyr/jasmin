import { useQueryClient } from "@tanstack/react-query";
import { Checkbox } from "antd";
import dayjs from "dayjs";
import { mondayOfIsoWeek, weeksInIsoYear } from "@shared/utils";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningShareDeliveryOverviewCreate,
  commissioningShareDeliveryOverviewDestroy,
  commissioningShareDeliveryOverviewPartialUpdate,
  getCommissioningShareDeliveryOverviewListQueryKey,
  useCommissioningShareDeliveryOverviewList,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningShareDeliveryOverviewListParams,
  ShareDeliveryOverview,
} from "@shared/api/generated/models";
import { MemberSelector, WeekSelector } from "@shared/selectors";
import { MAX_VARIATION_WIDTH } from "@features/abos/hooks/columns/useSharedSubscriptionColumns";
import { useRefreshCapacity } from "@features/abos/hooks/useRefreshCapacity";
import OpenDeliveryStationButton from "@features/commissioning/components/OpenDeliveryStationButton";
import { DeliveryStationSelector } from "@features/commissioning/selectors";
import {
  EditableTable,
  gatedByPermissionOnlyEdit,
  wrapApiFunctions,
  isNewRow,
} from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { ExplainerText, ToolTipIcon, PageHeader } from "@shared/ui";
import { useRoles } from "@shared/auth";
import { widthForNames, withSizeName } from "@shared/utils/nameColumnWidth";
import {
  useDateFormat,
  useDeliveryStationDays,
  useNoteColumn,
  useTableRowSelection,
  useTenant,
  useVariationLabel,
  useYearWeekState,
} from "@hooks/index";
import type { ShareDeliveryRecord } from "./types";

/**
 * The table's `onSaveSuccess` and `onDeleteSuccess`. Every row carries its
 * subscription's joker counts, so an edited delivery is written into the
 * cached list together with the counts its answer brings for the
 * subscription's other rows; a new one arrives through a refetch. Every change
 * can free or take a place at a station.
 */
function useDeliveryListCache(
  listParams: CommissioningShareDeliveryOverviewListParams,
) {
  const queryClient = useQueryClient();
  const refreshCapacity = useRefreshCapacity();
  const invalidateData = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getCommissioningShareDeliveryOverviewListQueryKey(listParams),
    });
  }, [queryClient, listParams]);
  const onDeleteSuccess = useCallback(() => {
    refreshCapacity();
    invalidateData();
  }, [refreshCapacity, invalidateData]);
  const onSaveSuccess = useCallback(
    (saved: TableRecord, action: "create" | "update") => {
      refreshCapacity();
      if (action === "create") {
        invalidateData();
        return;
      }
      const edited = saved as Partial<ShareDeliveryOverview>;
      queryClient.setQueryData<ShareDeliveryOverview[]>(
        getCommissioningShareDeliveryOverviewListQueryKey(listParams),
        (cached) =>
          cached?.map((row) => {
            if (row.id === saved.id) return { ...row, ...edited };
            if (!edited.subscription || row.subscription !== edited.subscription)
              return row;
            return {
              ...row,
              jokers_taken: edited.jokers_taken,
              donation_jokers_taken: edited.donation_jokers_taken,
            };
          }),
      );
    },
    [invalidateData, refreshCapacity, queryClient, listParams],
  );
  return { onSaveSuccess, onDeleteSuccess };
}

/**
 * Whether a subscription took more (donation) jokers than its share type
 * grants. Both numbers ride on every row: the subscription's count over its
 * whole term and the share type's allowance. A warning, never a block — the
 * office may over-grant for special reasons.
 */
function overAllowance(taken: number | undefined, allowed: number | undefined) {
  return {
    over: (taken ?? 0) > (allowed ?? 0),
    taken: taken ?? 0,
    allowed: allowed ?? 0,
  };
}

export default function ShareDeliveries() {
  const [selectedMember, setSelectedMember] = useState<string | null>(null);
  // ``null`` / ``"none"`` = "all stations" (the selector's null option).
  const [selectedDeliveryStation, setSelectedDeliveryStation] = useState<
    string | null
  >(null);
  // Opens on the current ISO week; ``null`` is the selector's "all weeks" and
  // asks for the whole year.
  const { selectedYear, setSelectedYear, selectedWeek, setSelectedWeek } =
    useYearWeekState({ allWeeks: true });

  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const permissions = useMemo(
    () => ({
      ...gatedByPermissionOnlyEdit(isOffice),
      canEditRecord: (record: ShareDeliveryRecord) =>
        !!record.delivery_date &&
        dayjs(record.delivery_date).isAfter(dayjs(), "day"),
    }),
    [isOffice],
  );
  const { getSetting } = useTenant();

  const uses_jokers = getSetting("uses_jokers", true);

  const { formatDate } = useDateFormat();
  const variationLabel = useVariationLabel();
  const { noteColumn } = useNoteColumn({ disabled: true });

  // row selection state and handler:
  const {
    selectedRowKeys,
    onSelectedRowsChange: handleRowSelectionChange,
    rowSelection: rowSelectionConfig,
  } = useTableRowSelection((record: ShareDeliveryRecord) =>
    Boolean(
      isNewRow(record) ||
      (record.delivery_date &&
        dayjs(record.delivery_date).isSameOrBefore(dayjs(), "day")),
    ),
  );

  // Capacity is shown per row as ``(occupied/capacity)`` for the row's week,
  // keyed ``${selectedYear}-${week}``. Fetch the capacity window for the whole
  // selected year, week 53 included where the year has one, so every row's key
  // resolves — otherwise the default current-week window misses past/other
  // weeks and shows nothing.
  const deliveryStationDayParams = useMemo(
    () => ({
      year: selectedYear,
      delivery_week: 1,
      num_weeks: weeksInIsoYear(selectedYear),
    }),
    [selectedYear],
  );
  const { deliveryStationDays } = useDeliveryStationDays(
    deliveryStationDayParams,
  );
  // A delivery row knows its station-day only; the station's arrow needs the
  // station itself.
  const stationIdByStationDay = useMemo(
    () =>
      new Map(
        deliveryStationDays.map((stationDay) => [
          stationDay.value,
          stationDay.delivery_station,
        ]),
      ),
    [deliveryStationDays],
  );

  const customEdit = useCallback(
    (
      record: ShareDeliveryRecord,
      form: { setFieldsValue: (v: Record<string, unknown>) => void },
    ) => {
      if (isNewRow(record)) {
        const defaultValues = {
          is_trial: false,
          quantity: 1,
        };
        form.setFieldsValue(defaultValues);
        return { ...record, ...defaultValues };
      }
      return record;
    },
    [],
  );

  const customSave = useCallback((transformedData: Record<string, unknown>) => {
    return transformedData;
  }, []);

  const listParams = useMemo<CommissioningShareDeliveryOverviewListParams>(
    () => ({
      year: selectedYear,
      ...(selectedWeek != null ? { delivery_week: selectedWeek } : {}),
      ...(selectedMember ? { member: selectedMember } : {}),
      // The selector's "all stations" option yields ``"none"``/null — only send
      // the (backend-filtered) param for a real station.
      ...(selectedDeliveryStation && selectedDeliveryStation !== "none"
        ? { delivery_station: selectedDeliveryStation }
        : {}),
    }),
    [selectedYear, selectedWeek, selectedMember, selectedDeliveryStation],
  );

  // The server narrows by year, week, member and station; "all weeks" without
  // a member is every member's deliveries of the year.
  // ``isFetching`` (not ``isLoading``): each selector changes the query key,
  // and with the global ``staleTime: 0`` a revisited (cached) key would have
  // ``isLoading === false`` → no spinner.
  const { data: rawData, isFetching } =
    useCommissioningShareDeliveryOverviewList(listParams, {
      query: { enabled: !!selectedYear },
    });

  // Single directional cast at the generated-client boundary: the overview
  // rows flow into the table as ``ShareDeliveryRecord`` (the ``key`` field
  // is injected by EditableTable itself).
  const data = useMemo(
    () => (rawData ?? []) as unknown as ShareDeliveryRecord[],
    [rawData],
  );

  const variationColumnWidth = useMemo(
    () =>
      widthForNames(
        "16em",
        withSizeName(
          data.map((row) => row.share_type_variation_string as string | undefined),
        ),
        { maxWidth: MAX_VARIATION_WIDTH },
      ),
    [data],
  );

  // Display-mode checkbox for the joker columns: mirrors EditableTable's default
  // green checkbox, but turns ORANGE (with an explanatory info icon) when the
  // subscription is over its allowance and THIS row is one of the taken ones.
  const renderJokerCheckbox = useCallback(
    (checked: boolean, limit: { over: boolean; taken: number; allowed: number }) => {
      const warn = limit.over && checked;
      const box = (
        <Checkbox
          checked={checked}
          disabled
          className={warn ? "over-limit-checkbox" : "green-checkbox"}
        />
      );
      if (!warn) return box;
      return (
        <span>
          {box}
          <ToolTipIcon
            title={t("abos.joker_over_limit_tooltip", {
              taken: limit.taken,
              allowed: limit.allowed,
            })}
          />
        </span>
      );
    },
    [t],
  );

  const { onSaveSuccess, onDeleteSuccess } = useDeliveryListCache(listParams);

  const apiFunctions = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<ShareDeliveryOverview & TableRecord>({
        create: (data) => commissioningShareDeliveryOverviewCreate(data),
        update: (id, data) =>
          commissioningShareDeliveryOverviewPartialUpdate(id, data),
        delete: (id) => commissioningShareDeliveryOverviewDestroy(id),
      }),
    [],
  );

  const columns: EditableColumnConfig<ShareDeliveryRecord>[] = useMemo(
    () => [
      {
        title: t("commissioning.KW"),
        dataIndex: "delivery_week",
        key: "delivery_week",
        inputType: "kw",
        width: "5em",
        disabled: true,
        align: "center",
        sortable: true,
        render: (value: unknown) => <strong>{value as number}</strong>,
      },
      {
        title: (
          <>
            {t("members.delivery_station")}{" "}
            <ToolTipIcon title={t("tooltip.delivery_station_day")} />
          </>
        ),
        dataIndex: "delivery_station_day_string",
        key: "delivery_station_day_string",
        inputType: "select",
        required: true,
        align: "left",
        width: "16em",
        options: (record: ShareDeliveryRecord) => {
          const week = record.delivery_week;
          const year = selectedYear;
          if (!week) return deliveryStationDays;
          const weekStart = mondayOfIsoWeek(year, week);
          const weekEnd = weekStart.endOf("isoWeek");
          const weekKey = `${year}-${week}`;
          return deliveryStationDays
            .filter((stationDay) => {
              const from = dayjs(stationDay.valid_from);
              const until = stationDay.valid_until
                ? dayjs(stationDay.valid_until)
                : null;
              return (
                from.isSameOrBefore(weekEnd, "day") &&
                (!until || until.isSameOrAfter(weekStart, "day"))
              );
            })
            .map((stationDay) => {
              const cap = stationDay.capacity_by_week?.[weekKey];
              const capacityLabel =
                cap && stationDay.capacity != null
                  ? ` (${cap.occupied}/${stationDay.capacity})`
                  : "";
              // Grey out (disable) a full station-day for this week, but keep
              // the row's currently-assigned one selectable so an edit isn't
              // blocked.
              const isFull = cap != null && cap.free <= 0;
              const isCurrent =
                stationDay.value === record.delivery_station_day;
              return {
                ...stationDay,
                label: `${stationDay.label}${capacityLabel}`,
                disabled: isFull && !isCurrent,
              };
            });
        },
        foreignKey: {
          valueField: "delivery_station_day",
          displayField: "delivery_station_day_string",
        },
        render: (value: unknown, record: ShareDeliveryRecord) => (
          <>
            {value as string}
            <OpenDeliveryStationButton
              deliveryStationId={stationIdByStationDay.get(
                record.delivery_station_day ?? "",
              )}
            />
          </>
        ),
      },
      {
        title: t("members.delivery_date"),
        dataIndex: "delivery_date",
        key: "delivery_date",
        disabled: true,
        readOnly: true,
        align: "center",
        width: "10em",
        sortable: true,
        render: (value: unknown) => formatDate(value as string),
      },
      ...(uses_jokers
        ? ([
            {
              title: t("abos.joker_taken"),
              dataIndex: "joker_taken",
              key: "joker_taken",
              inputType: "checkbox",
              align: "center",
              required: false,
              disabled: !uses_jokers,
              sortable: true,
              // Joker and donation-joker are mutually exclusive (enforced in
              // ShareDelivery.clean) — ticking one clears the other so the
              // office never hits the validation error.
              onFieldChange: (checked: unknown) =>
                checked ? { donation_joker_taken: false } : undefined,
              render: (_: unknown, record: ShareDeliveryRecord) =>
                renderJokerCheckbox(
                  Boolean(record.joker_taken),
                  overAllowance(record.jokers_taken, record.amount_of_jokers),
                ),
            },
            {
              title: t("abos.donation_joker_taken"),
              dataIndex: "donation_joker_taken",
              key: "donation_joker_taken",
              inputType: "checkbox",
              align: "center",
              required: false,
              disabled: !uses_jokers,
              sortable: true,
              onFieldChange: (checked: unknown) =>
                checked ? { joker_taken: false } : undefined,
              render: (_: unknown, record: ShareDeliveryRecord) =>
                renderJokerCheckbox(
                  Boolean(record.donation_joker_taken),
                  overAllowance(
                    record.donation_jokers_taken,
                    record.amount_of_donation_jokers,
                  ),
                ),
            },
          ] satisfies EditableColumnConfig<ShareDeliveryRecord>[])
        : []),
      {
        title: <>{t("members.share_type_variation")}</>,
        dataIndex: "share_type_variation_string",
        key: "share_type_variation_string",
        inputType: "select",
        disabled: true,
        readOnly: true,
        fixed: true,
        align: "left",
        width: variationColumnWidth,
        sortable: true,
        render: (value: unknown) => variationLabel(value as string),
      },
      {
        title: <>{t("members.quantity")}</>,
        dataIndex: "quantity",
        key: "quantity",
        inputType: "positive_integer",
        required: false,
        disabled: true,
        readOnly: true,
        align: "center",
        width: "5em",
      },

      noteColumn,
    ],
    [
      t,
      deliveryStationDays,
      stationIdByStationDay,
      uses_jokers,
      formatDate,
      selectedYear,
      noteColumn,
      variationLabel,
      variationColumnWidth,
      renderJokerCheckbox,
    ],
  );

  const rowClassName = useCallback((record: ShareDeliveryRecord) => {
    return record.joker_taken ? "joker-taken-row" : "";
  }, []);

  return (
    <div>
      <PageHeader title={t("abos.share_deliveries")} />
      <WeekSelector
        selectedYear={selectedYear}
        setSelectedYear={setSelectedYear}
        selectedWeek={selectedWeek}
        setSelectedWeek={setSelectedWeek}
        include_null_option
      />
      <MemberSelector
        selectedMember={selectedMember}
        setSelectedMember={setSelectedMember}
      />
      <DeliveryStationSelector
        selectedDeliveryStation={selectedDeliveryStation}
        setSelectedDeliveryStation={setSelectedDeliveryStation}
        include_null_option
        allStations
      />

      <EditableTable
        columns={columns}
        apiFunctions={apiFunctions}
        focusIndex="delivery_week"
        initialData={data}
        loading={isFetching}
        onSaveSuccess={onSaveSuccess}
        onDeleteSuccess={onDeleteSuccess}
        customSave={customSave}
        customEdit={customEdit}
        permissions={permissions}
        pagination={true}
        showSearchBar={true}
        rowSelection={rowSelectionConfig}
        onSelectedRowsChange={handleRowSelectionChange}
        selectedRowKeys={selectedRowKeys}
        rowClassName={rowClassName}
      />

      <ExplainerText title={t("common.info")}>
        {t("explainers.share_deliveries_overview")}
      </ExplainerText>
    </div>
  );
}
