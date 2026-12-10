import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { useIsActiveColumn, useUnitOptions } from "@hooks/index";
import { isLockedWhileInUse } from "@shared/utils";
import { useNumberColumn } from "./useNumberColumn";

/** An extra article is saved as one, in pieces, whatever the form sent. */
export const saveAsExtraArticle = (transformedData: Record<string, unknown>) => ({
  ...transformedData,
  is_extra: true,
  default_movement_unit: "PCS",
});

/**
 * The columns of the extra-article list, also used by an extra article's edit
 * dialog elsewhere. The prices column goes after the name; null leaves it out.
 */
export function useExtraArticleListColumns(
  priceModalColumn: EditableColumnConfig<TableRecord> | null,
): EditableColumnConfig<TableRecord>[] {
  const { t } = useTranslation();
  const { unitOptions, getUnitLabel } = useUnitOptions();
  const isActiveColumn = useIsActiveColumn();
  const numberColumn = useNumberColumn({
    dataIndex: "article_number",
    inputType: "text",
    fixed: true,
  });

  return useMemo(
    () =>
      [
        isActiveColumn,
        numberColumn,
        {
          title: <>{t("commissioning.name")}</>,
          dataIndex: "name",
          key: "name",
          inputType: "text",
          required: true,
          width: "16em",
          align: "left",
          sortable: true,
          disabled: isLockedWhileInUse,
        },
        ...(priceModalColumn ? [priceModalColumn] : []),
        {
          title: <>{t("commissioning.default_movement_unit")}</>,
          dataIndex: "default_movement_unit",
          key: "default_movement_unit",
          inputType: "select",
          required: false,
          disabled: true,
          readOnly: true,
          options: unitOptions,
          // Extras are constrained server-side to PCS only — keep the column
          // visible (so the value is shown), but never editable. The import
          // sets it on every row, so the template leaves it out.
          render: (value: unknown) => getUnitLabel(value as string),
        },
        {
          title: <>{t("commissioning.description")}</>,
          dataIndex: "description",
          key: "description",
          inputType: "text",
          required: false,
        },
      ] as EditableColumnConfig<TableRecord>[],
    [isActiveColumn, numberColumn, t, priceModalColumn, unitOptions, getUnitLabel],
  );
}
