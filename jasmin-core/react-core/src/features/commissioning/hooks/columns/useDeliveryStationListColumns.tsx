import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import type { DeliveryStation } from "@shared/api/generated/models";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { ToolTipIcon } from "@shared/ui";
import { useContactColumns, useIsActiveColumn, useTenant } from "@hooks/index";
import { isFieldDisabled } from "@shared/utils";
import { useNumberColumn } from "./useNumberColumn";
import { isNewRow } from "@shared/tables";

export type DeliveryStationRow = DeliveryStation & TableRecord;

const NO_ACTION_COLUMNS: EditableColumnConfig<DeliveryStationRow>[] = [];

// The linked reseller shares the station's address, so its lock holds here too.
const isStationFieldLocked = (record: TableRecord): boolean =>
  isFieldDisabled(record) ||
  (!isNewRow(record) && record.linked_reseller_can_be_deleted === false);

/**
 * The columns of the delivery station list, also used by a station's edit
 * dialog elsewhere. The list puts its buttons after the short name; the
 * dialog leaves them out.
 */
export function useDeliveryStationListColumns(
  actionColumns: EditableColumnConfig<DeliveryStationRow>[] = NO_ACTION_COLUMNS,
): EditableColumnConfig<DeliveryStationRow>[] {
  const { t } = useTranslation();
  const { getSetting } = useTenant();
  const isActiveOptions = useMemo(
    () => ({ tooltipTitle: t("tooltip.is_active_delivery_stations") }),
    [t],
  );
  const isActiveColumn = useIsActiveColumn(isActiveOptions);
  const numberColumn = useNumberColumn({ title: "#" });
  // A station can be a reseller only on a farm that sells to resellers.
  const sellsToResellers = getSetting("sells_to_resellers", true) !== false;

  const contactColumns = useContactColumns({
    translationPrefix: "delivery_stations",
    overrides: {
      address: {
        inputType: "text",
        required: true,
        disabled: isStationFieldLocked,
      },
      zipCode: {
        inputType: "text",
        required: true,
        disabled: isStationFieldLocked,
      },
      city: { inputType: "text", required: true, disabled: isStationFieldLocked },
    },
  });

  return useMemo<EditableColumnConfig<DeliveryStationRow>[]>(
    () => [
      isActiveColumn,
      ...(sellsToResellers
        ? ([
            {
              title: (
                <>
                  {t("delivery_stations.is_also_reseller")}
                  <ToolTipIcon title={t("tooltip.station_is_also_reseller")} />
                </>
              ),
              dataIndex: "is_also_reseller",
              key: "is_also_reseller",
              inputType: "checkbox",
              required: false,
              sortable: true,
              // Disable unticking when the linked reseller has dependants and
              // can't be deleted.
              disabled: (record: TableRecord) =>
                !!(record.is_also_reseller || record.is_also_seller) &&
                record.linked_reseller_can_be_deleted === false,
            },
          ] satisfies EditableColumnConfig<DeliveryStationRow>[])
        : []),
      numberColumn,
      {
        title: <>{t("delivery_stations.short_name")}</>,
        dataIndex: "short_name",
        key: "short_name",
        inputType: "text",
        required: true,
        width: "9em",
        align: "left",
        sortable: true,
        disabled: isStationFieldLocked,
      },
      ...actionColumns,
      contactColumns.companyName,
      contactColumns.firstName,
      contactColumns.lastName,
      contactColumns.address,
      contactColumns.zipCode,
      contactColumns.city,
      contactColumns.email,
      contactColumns.phone,
    ],
    [
      t,
      isActiveColumn,
      numberColumn,
      contactColumns,
      sellsToResellers,
      actionColumns,
    ],
  );
}
