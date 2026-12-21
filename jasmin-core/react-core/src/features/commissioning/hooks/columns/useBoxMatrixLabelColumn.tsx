import type { TableColumnType } from "antd";
import type { TFunction } from "i18next";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";

import type { WeeklyComboMatrixRow } from "@shared/api/generated/models";

import OpenDeliveryStationButton from "../../components/OpenDeliveryStationButton";

/** A box-matrix row: the declared fields plus the dynamic counts the
 *  combination columns read by `dataIndex`. */
export type BoxMatrixRow = WeeklyComboMatrixRow & Record<string, unknown>;

// The weekday, plus the tour or the delivery station when the rows are split
// that way.
function boxRowLabel(row: WeeklyComboMatrixRow, t: TFunction): string {
  const day = t(`commissioning.weekdays.${row.day_number}`);
  if (row.tour != null) return `${day} · T${row.tour}`;
  if (row.delivery_station_name) return `${day} · ${row.delivery_station_name}`;
  return day;
}

/**
 * The fixed left column of the box matrices that says which delivery a row
 * counts, with the arrow that opens a row's delivery station for the office.
 * The combination columns beside it come from `useBoxCombinationColumns`.
 */
export function useBoxMatrixLabelColumn(): TableColumnType<BoxMatrixRow> {
  const { t } = useTranslation();
  return useMemo(
    () => ({
      title: t("commissioning.delivery_day"),
      key: "__day_label",
      align: "left",
      width: "14em",
      fixed: "left",
      render: (_: unknown, row: BoxMatrixRow) => (
        <>
          <strong>{boxRowLabel(row, t)}</strong>
          {row.tour == null && (
            <OpenDeliveryStationButton
              deliveryStationId={row.delivery_station_id}
            />
          )}
        </>
      ),
    }),
    [t],
  );
}
