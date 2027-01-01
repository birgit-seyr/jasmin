import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  getWeekdayChoices,
  type WeekdayChoice,
} from "@shared/utils/weekdayChoices";
import {
  commissioningOrdersDeliveryDaysCreate,
  commissioningOrdersDeliveryDaysDestroy,
  commissioningOrdersDeliveryDaysPartialUpdate,
  commissioningSharesDeliveryDaysCreate,
  commissioningSharesDeliveryDaysDestroy,
  commissioningSharesDeliveryDaysPartialUpdate,
  getCommissioningOrdersDeliveryDaysListQueryKey,
  getCommissioningSharesDeliveryDaysListQueryKey,
  useCommissioningOrdersDeliveryDaysList,
  useCommissioningSharesDeliveryDaysList,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  OrdersDeliveryDay,
  SharesDeliveryDay,
} from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { SelectedIcon } from "@shared/icons";
import {
  EditableTable,
  gatedByPermissionOnlyEdit,
  permissionsWithDeletable,
  withNewRowDefaults,
  wrapApiFunctions,
} from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  DateRangeStatusLegend,
  ExplainerText,
  HideInactiveSwitch,
  ToolTipIcon,
  PageHeader,
} from "@shared/ui";
import {
  useActiveStatusColumn,
  useCapability,
  useEarlierStartWindow,
  useWashingCleaningVisibility,
  useInvalidateAfterTableMutation,
  useTenant,
  useTimeBoundColumns,
} from "@hooks/index";
import {
  editableOnlyOnCreate,
  getDateRangeStatus,
  isFieldDisabled,
} from "@shared/utils";
import { writeSavedRowIntoQuery } from "@shared/utils/writeIntoQuery";
import {
  missingWorkDays,
  shownWorkDayFields,
} from "@features/commissioning/utils/workDays";

type SharesDeliveryDayRecord = SharesDeliveryDay & TableRecord;
type OrdersDeliveryDayRecord = OrdersDeliveryDay & TableRecord;

// A delivery day's earlier versions are the closed rows of its weekday.
const sameWeekday = (a: SharesDeliveryDayRecord, b: SharesDeliveryDayRecord) =>
  a.day_number === b.day_number;
// A later start would strand what is already on a delivery day in use.
const notInUse = (row: SharesDeliveryDayRecord) => row.can_be_deleted !== false;
// A new delivery day starts with one tour.
const startWithOneTour = withNewRowDefaults({ number_of_tours: 1 });

/** The order delivery days' columns: the weekday, its work days and the
 * ordering deadline. */
function useOrderDayColumns(
  weekdayChoices: WeekdayChoice[],
  renderWeekday: (value: unknown) => string | number,
  isShownColumn: (column: EditableColumnConfig<TableRecord>) => boolean,
): EditableColumnConfig<TableRecord>[] {
  const { t } = useTranslation();
  return useMemo<EditableColumnConfig<TableRecord>[]>(
    () =>
      (
        [
          {
            title: t("configuration.delivery_day"),
            dataIndex: "day_number",
            key: "day_number",
            inputType: "select",
            required: true,
            align: "center",
            width: "8em",
            options: weekdayChoices,
            render: renderWeekday,
            disabled: isFieldDisabled,
          },
          {
            title: t("configuration.default_washing_day"),
            dataIndex: "default_washing_day",
            key: "default_washing_day",
            inputType: "select",
            required: false,
            width: "8em",
            align: "center",
            options: weekdayChoices,
            render: renderWeekday,
            disabled: isFieldDisabled,
          },
          {
            title: t("configuration.default_cleaning_day"),
            dataIndex: "default_cleaning_day",
            key: "default_cleaning_day",
            inputType: "select",
            required: false,
            align: "center",
            width: "8em",
            options: weekdayChoices,
            render: renderWeekday,
            disabled: isFieldDisabled,
          },
          {
            title: t("configuration.default_harvesting_day"),
            dataIndex: "default_harvesting_day",
            key: "default_harvesting_day",
            inputType: "select",
            required: false,
            width: "8em",
            align: "center",
            options: weekdayChoices,
            render: renderWeekday,
            disabled: isFieldDisabled,
          },
          {
            title: t("configuration.default_packing_day"),
            dataIndex: "default_packing_day",
            key: "default_packing_day",
            inputType: "select",
            required: false,
            width: "8em",
            align: "center",
            options: weekdayChoices,
            render: renderWeekday,
            disabled: isFieldDisabled,
          },
          {
            title: (
              <>
                {t("configuration.default_last_possible_ordering_day")}
                <ToolTipIcon title={t("tooltip.ordering_deadline_day")} />
              </>
            ),
            key: "ordering_day",
            dataIndex: "ordering_day",
            align: "center",
            width: "16em",
            children: [
              {
                title: t("configuration.day"),
                dataIndex: "default_last_possible_ordering_day",
                key: "default_last_possible_ordering_day",
                inputType: "select",
                required: false,
                align: "center",
                width: "8em",
                options: weekdayChoices,
                render: renderWeekday,
                disabled: isFieldDisabled,
              },
              {
                title: t("configuration.time"),
                dataIndex: "default_last_possible_ordering_time",
                key: "default_last_possible_ordering_time",
                inputType: "time",
                required: false,
                align: "center",
                width: "8em",
                disabled: isFieldDisabled,
              },
            ],
          },
        ] satisfies EditableColumnConfig<TableRecord>[]
      ).filter(isShownColumn),
    [t, weekdayChoices, renderWeekday, isShownColumn],
  );
}

export default function ConfigurationDeliveryDays() {
  const [hideInactive, setHideInactive] = useState(true);

  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const permissions = useMemo(
    () => permissionsWithDeletable(isOffice),
    [isOffice],
  );
  // A host that keeps its pickup locations itself brings the share delivery
  // days with their weekday and validity, and puts the stations on its own
  // tours; only the days' work days are set here, and a day the host
  // delivers on can be started anew from a later Monday.
  const offersDeliveryStations = useCapability("delivery_stations");
  // Order days are the resellers' delivery days; a farm that doesn't sell to
  // resellers has none to set.
  const { getSetting } = useTenant();
  const sellsToResellers = Boolean(getSetting("sells_to_resellers", true));
  // A farm that hides washing or cleaning sets no days for them.
  const { showsWashing, showsCleaning } = useWashingCleaningVisibility();
  const isShownColumn = useCallback(
    (column: EditableColumnConfig<TableRecord>) =>
      (showsWashing || column.dataIndex !== "default_washing_day") &&
      (showsCleaning || column.dataIndex !== "default_cleaning_day") &&
      (offersDeliveryStations || column.dataIndex !== "number_of_tours"),
    [showsWashing, showsCleaning, offersDeliveryStations],
  );
  const queryClient = useQueryClient();

  const activeStatusColumn = useActiveStatusColumn({
    defaultSortOrder: "descend",
  });
  const {
    data: rawShareData,
    isLoading: sharesLoading,
    isError: sharesFailed,
  } = useCommissioningSharesDeliveryDaysList();
  // Directional cast at the orval boundary: rows gain the table-only
  // ``key`` field.
  const data = useMemo(
    () => (rawShareData ?? []) as SharesDeliveryDayRecord[],
    [rawShareData],
  );
  // Hiding the inactive days leaves out the ended ones; a day that starts
  // later stays, so a day just added for next week doesn't vanish.
  const shownDays = useMemo(
    () =>
      hideInactive
        ? data.filter(
            (day) => getDateRangeStatus(day.valid_from, day.valid_until) !== "inactive",
          )
        : data,
    [data, hideInactive],
  );

  // A delivery day in use keeps its work days, except while it lacks one and
  // the banner over the commissioning pages names it: a host's sync brings
  // days without them, and they could otherwise never be set. The stored row
  // decides, so the cells don't close while the last one is being picked.
  const incompleteDayIds = useMemo(() => {
    const fields = shownWorkDayFields(showsWashing, showsCleaning);
    return new Set(
      data
        .filter(
          (day) =>
            getDateRangeStatus(day.valid_from, day.valid_until) !== "inactive" &&
            missingWorkDays(day, fields).length > 0,
        )
        .map((day) => String(day.id)),
    );
  }, [data, showsWashing, showsCleaning]);
  const workDayDisabled = useCallback(
    (record: TableRecord) =>
      isFieldDisabled(record) && !incompleteDayIds.has(String(record.id)),
    [incompleteDayIds],
  );

  const validFromEarlierMove = useEarlierStartWindow({
    rows: data,
    sameLineage: sameWeekday,
    laterAllowed: notInUse,
  });
  const { validFromColumn, validUntilColumn } = useTimeBoundColumns({
    overlapGroup: ["day_number"],
    // A new delivery day can only be scheduled going forward — the backend
    // rejects a past valid_from; this aligns the picker with that rule.
    validFromFutureOnly: true,
    // In onboarding mode a saved one may move back into past weeks.
    validFromEarlierMove,
  });

  const {
    data: rawOrderData,
    isLoading: ordersLoading,
    isError: ordersFailed,
  } = useCommissioningOrdersDeliveryDaysList({
    query: { enabled: sellsToResellers },
  });
  const dataOrders = useMemo(
    () => (rawOrderData ?? []) as OrdersDeliveryDayRecord[],
    [rawOrderData],
  );

  // Where a host brings the days the tours column is hidden; a successor
  // starts with as many tours as the day it follows, so the stations' tour
  // numbers still fit.
  const sharesApiFunctions: ApiFunctions = useMemo(
    () =>
      wrapApiFunctions<SharesDeliveryDayRecord>({
        create: (day) =>
          commissioningSharesDeliveryDaysCreate(
            offersDeliveryStations
              ? day
              : {
                  ...day,
                  number_of_tours:
                    data.find(
                      (row) => row.day_number === day.day_number && row.valid_until == null,
                    )?.number_of_tours ?? 1,
                },
          ),
        update: (id, data) =>
          commissioningSharesDeliveryDaysPartialUpdate(id, data),
        delete: (id) => commissioningSharesDeliveryDaysDestroy(id),
      }),
    [offersDeliveryStations, data],
  );

  const ordersApiFunctions: ApiFunctions = useMemo(
    () =>
      wrapApiFunctions<OrdersDeliveryDayRecord>({
        create: (data) => commissioningOrdersDeliveryDaysCreate(data),
        update: (id, data) =>
          commissioningOrdersDeliveryDaysPartialUpdate(id, data),
        delete: (id) => commissioningOrdersDeliveryDaysDestroy(id),
      }),
    [],
  );

  const invalidateShares = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getCommissioningSharesDeliveryDaysListQueryKey(),
    });
  }, [queryClient]);
  const invalidateOrders = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getCommissioningOrdersDeliveryDaysListQueryKey(),
    });
  }, [queryClient]);
  const { onDeleteSuccess: onSharesDeleteSuccess } =
    useInvalidateAfterTableMutation(invalidateShares);
  // A new day closes the open day of its weekday on the server, so the list is
  // fetched again. An update reloads nothing, but whether a day's work days are
  // open goes by its stored row, so the saved one takes its place in the cached
  // list.
  const onSharesSaveSuccess = useCallback(
    (record: TableRecord, action: "create" | "update") => {
      if (action === "create") {
        invalidateShares();
        return;
      }
      writeSavedRowIntoQuery(
        queryClient,
        getCommissioningSharesDeliveryDaysListQueryKey(),
        record,
        action,
      );
    },
    [queryClient, invalidateShares],
  );
  const {
    onSaveSuccess: onOrdersSaveSuccess,
    onDeleteSuccess: onOrdersDeleteSuccess,
  } = useInvalidateAfterTableMutation(invalidateOrders);

  const weekdayChoices = useMemo(() => getWeekdayChoices(t), [t]);
  // Where a host brings the delivery days, the office changes a day's work
  // days for good by starting it anew from a later Monday; the old row keeps
  // the weeks before. Only the weekdays with an open row, the one a new row
  // succeeds.
  const hostWeekdayChoices = useMemo(() => {
    const weekdays = new Set<number>(
      data.filter((day) => day.valid_until == null).map((day) => day.day_number),
    );
    return weekdayChoices.filter((choice) => weekdays.has(choice.value));
  }, [data, weekdayChoices]);
  const sharesPermissions = useMemo(
    () =>
      offersDeliveryStations
        ? permissions
        : {
            ...gatedByPermissionOnlyEdit(isOffice),
            canAdd: isOffice && hostWeekdayChoices.length > 0,
          },
    [offersDeliveryStations, permissions, isOffice, hostWeekdayChoices],
  );

  const renderWeekday = useCallback(
    (value: unknown) => {
      if (typeof value !== "number") return "-";
      const day = weekdayChoices.find((d) => d.value === value);
      return day ? day.label : value;
    },
    [weekdayChoices],
  );

  const columnsSharesDeliveryDays = useMemo<
    EditableColumnConfig<TableRecord>[]
  >(
    () =>
      (
        [
          activeStatusColumn,
          {
            title: (
              <div className="checkbox-column-title">
                {t("configuration.in_use")}
                <ToolTipIcon title={t("tooltip.delivery_day_in_use")} />
              </div>
            ),
            dataIndex: "can_be_deleted",
            key: "can_be_deleted",
            required: false,
            align: "center",
            disabled: true,
            width: "4em",
            readOnly: true,
            render: (_: unknown, record: TableRecord) => {
              return record.can_be_deleted === false ? (
                <SelectedIcon
                  className="icon-check-success"
                  role="img"
                  aria-label={t("configuration.in_use")}
                />
              ) : null;
            },
          },
          {
            title: t("configuration.delivery_day"),
            dataIndex: "day_number",
            key: "day_number",
            inputType: "select",
            required: true,
            align: "center",
            width: "8em",
            options: offersDeliveryStations ? weekdayChoices : hostWeekdayChoices,
            sortable: true,
            render: renderWeekday,
            disabled: offersDeliveryStations ? isFieldDisabled : editableOnlyOnCreate,
          },
          offersDeliveryStations
            ? validFromColumn
            : { ...validFromColumn, disabled: editableOnlyOnCreate },
          offersDeliveryStations
            ? validUntilColumn
            : { ...validUntilColumn, disabled: true },
          {
            title: t("configuration.default_washing_day"),
            dataIndex: "default_washing_day",
            key: "default_washing_day",
            inputType: "select",
            required: true,
            width: "8em",
            align: "center",
            options: weekdayChoices,
            render: renderWeekday,
            disabled: workDayDisabled,
          },
          {
            title: t("configuration.default_cleaning_day"),
            dataIndex: "default_cleaning_day",
            key: "default_cleaning_day",
            inputType: "select",
            required: true,
            align: "center",
            width: "8em",
            options: weekdayChoices,
            render: renderWeekday,
            disabled: workDayDisabled,
          },
          {
            title: t("configuration.default_harvesting_day"),
            dataIndex: "default_harvesting_day",
            key: "default_harvesting_day",
            inputType: "select",
            required: true,
            width: "8em",
            align: "center",
            options: weekdayChoices,
            render: renderWeekday,
            disabled: workDayDisabled,
          },
          {
            title: t("configuration.default_packing_day"),
            dataIndex: "default_packing_day",
            key: "default_packing_day",
            inputType: "select",
            required: true,
            width: "8em",
            align: "center",
            options: weekdayChoices,
            render: renderWeekday,
            disabled: workDayDisabled,
          },
          {
            title: (
              <>
                {t("configuration.number_of_tours")}
                <ToolTipIcon title={t("tooltip.number_of_tours")} />
              </>
            ),
            dataIndex: "number_of_tours",
            key: "number_of_tours",
            inputType: "positive_integer",
            required: true,
            width: "10em",
            align: "center",
          },
        ] satisfies EditableColumnConfig<TableRecord>[]
      ).filter(isShownColumn),
    [
      activeStatusColumn,
      t,
      weekdayChoices,
      hostWeekdayChoices,
      renderWeekday,
      validFromColumn,
      validUntilColumn,
      offersDeliveryStations,
      isShownColumn,
      workDayDisabled,
    ],
  );

  const columnsOrderDays = useOrderDayColumns(
    weekdayChoices,
    renderWeekday,
    isShownColumn,
  );

  return (
    <div>
      <PageHeader title={t("configuration.time_management_title")} />
      <h4>{t("configuration.time_management_for_shares")}</h4>
      <div className="mb-1em">
        <HideInactiveSwitch value={hideInactive} onChange={setHideInactive} />
      </div>

      <EditableTable
        key={1}
        columns={columnsSharesDeliveryDays}
        apiFunctions={sharesApiFunctions}
        focusIndex="day_number"
        initialData={shownDays}
        loading={sharesLoading}
        loadError={sharesFailed}
        onRetry={invalidateShares}
        onSaveSuccess={onSharesSaveSuccess}
        onDeleteSuccess={onSharesDeleteSuccess}
        customEdit={startWithOneTour}
        permissions={sharesPermissions}
        className="custom-jasmin-table mb-1em"
      />
      <DateRangeStatusLegend />
      {sellsToResellers && (
        <>
          <h4 className="order-days-heading">
            {t("configuration.time_manamagent_for_orders")}
          </h4>

          <EditableTable
            key={2}
            columns={columnsOrderDays}
            apiFunctions={ordersApiFunctions}
            focusIndex="day_number"
            initialData={dataOrders}
            loading={ordersLoading}
            loadError={ordersFailed}
            onRetry={invalidateOrders}
            uniqueCheck={["day_number"]}
            uniqueCheckMessage={t(
              "validation.unique.time_management_order_days",
            )}
            permissions={permissions}
            onSaveSuccess={onOrdersSaveSuccess}
            onDeleteSuccess={onOrdersDeleteSuccess}
          />
        </>
      )}
      <ExplainerText>
        {t(
          offersDeliveryStations
            ? "explainers.configuration_time_management"
            : "explainers.configuration_time_management_synced",
        )}
        {sellsToResellers &&
          `\n\n${t("explainers.configuration_time_management_orders")}`}
      </ExplainerText>
    </div>
  );
}
