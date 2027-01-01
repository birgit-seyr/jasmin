/**
 * Column factory for the Forecast page. The page supplies the prebuilt
 * shared column refs (share-article / amount-unit-size / note),
 * the per-variation + offer-group child columns, the master ⇄ variation
 * checkbox sync handlers, the tenant flags, and the plot options; every
 * column shape lives here.
 */

import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { editableOnlyOnCreate } from "@shared/utils";
import type { PlotOption } from "../usePlots";

interface UseForecastColumnsArgs {
  columnsReady: boolean;
  shareArticleColumn: EditableColumnConfig<TableRecord>;
  amountUnitSizeColumns: EditableColumnConfig<TableRecord>[];
  noteColumn: EditableColumnConfig<TableRecord>;
  fruit_and_veg_shares_are_separate: boolean;
  shareTypeVariationColumns: EditableColumnConfig<TableRecord>[];
  shareTypeVariationFruitsColumns: EditableColumnConfig<TableRecord>[];
  onForAllVegChange: (value: unknown) => Record<string, unknown>;
  onForAllFruitChange: (value: unknown) => Record<string, unknown>;
  sells_to_resellers: boolean;
  offerGroupsCount: number;
  offerGroupColumns: EditableColumnConfig<TableRecord>[];
  isResellerDisabled: (record: Record<string, unknown>) => boolean;
  has_markets: boolean;
  countPlots: number;
  plots: PlotOption[];
}

/**
 * The checkboxes of one share: "for all" beside one per size, or the only
 * size's alone, as "for all" would say the same.
 */
function shareColumn({
  key,
  title,
  forAllKey,
  forAllTitle,
  onForAllChange,
  sizeColumns,
}: {
  key: string;
  title: string;
  forAllKey: string;
  forAllTitle: string;
  onForAllChange: (value: unknown) => Record<string, unknown>;
  sizeColumns: EditableColumnConfig<TableRecord>[];
}): EditableColumnConfig<TableRecord> {
  const [onlySize, ...furtherSizes] = sizeColumns;
  if (onlySize && furtherSizes.length === 0) {
    return { ...onlySize, title, className: "column-group-start" };
  }
  return {
    title: <span className="text-xs">{title}</span>,
    dataIndex: key,
    key,
    className: "column-group-start",
    children: [
      {
        title: forAllTitle,
        dataIndex: forAllKey,
        key: forAllKey,
        inputType: "checkbox",
        required: false,
        className: "column-group-start",
        onFieldChange: onForAllChange,
      },
      ...sizeColumns,
    ],
  };
}

export function useForecastColumns({
  columnsReady,
  shareArticleColumn,
  amountUnitSizeColumns,
  noteColumn,
  fruit_and_veg_shares_are_separate,
  shareTypeVariationColumns,
  shareTypeVariationFruitsColumns,
  onForAllVegChange,
  onForAllFruitChange,
  sells_to_resellers,
  offerGroupsCount,
  offerGroupColumns,
  isResellerDisabled,
  has_markets,
  countPlots,
  plots,
}: UseForecastColumnsArgs): EditableColumnConfig<TableRecord>[] {
  const { t } = useTranslation();

  return useMemo<EditableColumnConfig<TableRecord>[]>(() => {
    if (!columnsReady) return [];

    // No finalized column: nothing reads a forecast's finalized flag.
    return [
      {
        ...shareArticleColumn,
        disabled: editableOnlyOnCreate,
      },
      ...amountUnitSizeColumns,
      ...(fruit_and_veg_shares_are_separate
        ? [
            shareColumn({
              key: "for_veg_shares",
              title: t("commissioning.for_veg_shares"),
              forAllKey: "for_all_harvest_shares",
              forAllTitle: t("commissioning.for_all"),
              onForAllChange: onForAllVegChange,
              sizeColumns: shareTypeVariationColumns,
            }),
            shareColumn({
              key: "for_fruit_shares",
              title: t("commissioning.for_fruit_shares"),
              forAllKey: "for_all_harvest_shares_fruit",
              forAllTitle: t("commissioning.for_all"),
              onForAllChange: onForAllFruitChange,
              sizeColumns: shareTypeVariationFruitsColumns,
            }),
          ]
        : [
            shareColumn({
              key: "for_shares",
              title: t("commissioning.for_shares"),
              forAllKey: "for_all_harvest_shares",
              forAllTitle: t("commissioning.for_all"),
              onForAllChange: onForAllVegChange,
              sizeColumns: shareTypeVariationColumns,
            }),
          ]),
      ...((sells_to_resellers
        ? [
            ...((offerGroupsCount > 1
              ? [
                  {
                    title: (
                      <span className="text-xs">
                        {t("commissioning.for_resellers")}
                      </span>
                    ),
                    dataIndex: "for_resellers",
                    key: "for_resellers",
                    className: "column-group-start",
                    children: [
                      {
                        title: <>{t("commissioning.for_all")}</>,
                        dataIndex: "for_all_resellers",
                        key: "for_all_resellers",
                        inputType: "checkbox",
                        required: false,
                        className: "column-group-start",
                        disabled: isResellerDisabled,
                      },
                      ...offerGroupColumns,
                    ],
                  },
                ]
              : [
                  {
                    title: <>{t("commissioning.for_resellers")}</>,
                    dataIndex: "for_all_resellers",
                    key: "for_all_resellers",
                    inputType: "checkbox",
                    required: false,
                    className: "column-group-start",
                    disabled: isResellerDisabled,
                  },
                ]) satisfies EditableColumnConfig<TableRecord>[]),
          ]
        : []) satisfies EditableColumnConfig<TableRecord>[]),
      ...((has_markets
        ? [
            {
              title: <>{t("commissioning.for_all_markets")}</>,
              dataIndex: "for_all_markets",
              key: "for_all_markets",
              inputType: "checkbox",
              required: false,
              className: "column-group-start",
            },
          ]
        : []) satisfies EditableColumnConfig<TableRecord>[]),
      ...((countPlots > 0
        ? [
            {
              title: <>{t("commissioning.plot")}</>,
              dataIndex: "plot_name",
              key: "plot_name",
              inputType: "select",
              options: plots,
              required: false,
              sortable: true,
              width: "14em",
              align: "left",
              className: "column-group-start",
              foreignKey: {
                valueField: "plot",
                displayField: "plot_name",
              },
            },
            {
              title: <>{t("commissioning.bed_number")}</>,
              dataIndex: "bed_number",
              key: "bed_number",
              inputType: "positive_integer",
              width: "7em",
              align: "center",
              required: false,
              sortable: true,
            },
          ]
        : []) satisfies EditableColumnConfig<TableRecord>[]),

      {
        ...noteColumn,
        ...(countPlots === 0 && { className: "column-group-start" }),
      },
    ] satisfies EditableColumnConfig<TableRecord>[];
  }, [
    columnsReady,
    shareArticleColumn,
    amountUnitSizeColumns,
    fruit_and_veg_shares_are_separate,
    shareTypeVariationColumns,
    shareTypeVariationFruitsColumns,
    onForAllVegChange,
    onForAllFruitChange,
    sells_to_resellers,
    offerGroupsCount,
    offerGroupColumns,
    isResellerDisabled,
    has_markets,
    countPlots,
    plots,
    t,
    noteColumn,
  ]);
}
