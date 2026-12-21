/**
 * Column factory for the ListShareArticles (share-article data list) page.
 * The page supplies the prebuilt is-active / price-modal column refs, the
 * unit/crate/share-option options, the active-filter + tenant flags, and the
 * harvest/purchase number renderers; every column shape lives here.
 */

import type { TFunction } from "i18next";
import type { ReactNode } from "react";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { ToolTipIcon } from "@shared/ui";
import { useNumberFormat } from "@hooks/useNumberFormat";
import { useNumberColumn } from "./useNumberColumn";
import { useOrganicStatusColumn } from "./useOrganicStatusColumn";
import type { CrateOption } from "../useCrates";
import type { SellerOption } from "../useSellers";
import { decimalsOf, packingStep } from "../../utils/packingStep";
import {
  getShareOptionLabel,
  isLockedWhileInUse,
  renderNumber,
} from "@shared/utils";

// Pure row predicates — a row is harvest-only or purchase-only based on
// ``is_purchased``. Module-level so they're stable references.
const isHarvestDisabled = (record: TableRecord) => record.is_purchased === true;
const isPurchaseDisabled = (record: TableRecord) =>
  record.is_purchased === false;

// A column this list hides is one the farm doesn't use, so the edit dialog
// leaves its field out as well.
const hideUnusedInModal = (
  column: EditableColumnConfig<TableRecord>,
): EditableColumnConfig<TableRecord> =>
  column.hidden ? { ...column, hideInModal: true } : column;

/**
 * The weight per piece, the pieces per kg, the weight per bunch and the pieces
 * per bunch, each for the small, medium and large size. A farm that shows no
 * sizes keeps only the medium ones, named without the size.
 */
function sizeColumns(
  t: TFunction,
  format: ReturnType<typeof useNumberFormat>["format"],
  show_size_column: boolean,
): EditableColumnConfig<TableRecord>[] {
  const measures = [
    { field: "kg_per_piece", inputType: "positive_decimal3", decimals: 3 },
    { field: "pieces_per_kg", inputType: "positive_integer", decimals: 0 },
    { field: "kg_per_bunch", inputType: "positive_decimal3", decimals: 3 },
    { field: "pieces_per_bunch", inputType: "positive_integer", decimals: 0 },
  ] as const;
  return measures.flatMap(({ field, inputType, decimals }) =>
    (["S", "M", "L"] as const).map((size) => {
      const isMedium = size === "M";
      const named = show_size_column || !isMedium;
      const startsGroup = size === "S" || !named;
      return {
        title: (
          <span className="text-sm">
            {t(
              named
                ? `commissioning.${field}_${size}`
                : `commissioning.${field}`,
            )}
            {show_size_column && size === "S" && (
              <ToolTipIcon title={t("tooltip.weight_per_vegetable_size")} />
            )}
          </span>
        ),
        dataIndex: `${field}_${size}`,
        key: `${field}_${size}`,
        inputType,
        required: false,
        align: "center",
        width: "6em",
        ...(startsGroup ? { className: "column-group-start" } : {}),
        ...(startsGroup && field === "kg_per_piece"
          ? { modalSection: t("commissioning.article_sections.weights") }
          : {}),
        ...(isMedium ? {} : { hidden: !show_size_column }),
        render: renderNumber(format, decimals),
      } satisfies EditableColumnConfig<TableRecord>;
    }),
  );
}

/**
 * The step a share's amount of the article comes in, per unit. An empty cell
 * shows the default in grey. The tooltip names where the app distributes
 * amounts itself, which includes the forecast only while it is split by weight.
 */
function packingStepColumns(
  t: TFunction,
  format: ReturnType<typeof useNumberFormat>["format"],
  distributes_forecast_by_weight: boolean,
): EditableColumnConfig<TableRecord>[] {
  const units = [
    { field: "kg", unit: "KG" },
    { field: "pieces", unit: "PCS" },
    { field: "bunches", unit: "BUNCH" },
  ] as const;
  return units.map(({ field, unit }, index) => {
    const fallback = packingStep(undefined, unit);
    return {
      title: (
        <span className="text-sm">
          {t(`commissioning.packing_step.${field}`)}
          {index === 0 && (
            <ToolTipIcon
              title={t("tooltip.packing_step", {
                context: distributes_forecast_by_weight
                  ? "forecast"
                  : undefined,
              })}
            />
          )}
        </span>
      ),
      dataIndex: `packing_step_${field}`,
      key: `packing_step_${field}`,
      inputType: "positive_decimal3",
      required: false,
      align: "center",
      width: "7em",
      ...(index === 0 ? { className: "column-group-start" } : {}),
      render: (value: unknown) =>
        value === null || value === undefined || value === "" ? (
          <span className="color-text-tertiary">
            {format(fallback, decimalsOf(fallback))}
          </span>
        ) : (
          format(Number(value), decimalsOf(Number(value)))
        ),
    } satisfies EditableColumnConfig<TableRecord>;
  });
}

type NumberRender = (
  decimals: number,
) => (value: unknown, record: TableRecord) => ReactNode;

interface PuAmountOptions {
  use: "harvest" | "reseller" | "purchase";
  render: NumberRender;
  /** Merged into each of the three columns. */
  shared: Partial<EditableColumnConfig<TableRecord>>;
  /** Merged into the kg column, which starts the group. */
  first?: Partial<EditableColumnConfig<TableRecord>>;
  /** The kg column's tooltip. */
  tooltip?: string;
}

/** The default kg, pieces and bunches per packaging unit for one use. */
function puAmountColumns(
  t: TFunction,
  { use, render, shared, first = {}, tooltip }: PuAmountOptions,
): EditableColumnConfig<TableRecord>[] {
  const amounts = [
    { field: "kg", inputType: "positive_decimal3", decimals: 3, width: "6em" },
    {
      field: "pieces",
      inputType: "positive_integer",
      decimals: 0,
      width: "6.5em",
    },
    {
      field: "bunches",
      inputType: "positive_integer",
      decimals: 0,
      width: "7em",
    },
  ] as const;
  return amounts.map(({ field, inputType, decimals, width }, index) => ({
    title: (
      <span className="text-sm">
        {t(`commissioning.default_${field}_per_pu_${use}`)}
        {index === 0 && tooltip && <ToolTipIcon title={t(tooltip)} />}
      </span>
    ),
    dataIndex: `default_${field}_per_pu_${use}`,
    key: `default_${field}_per_pu_${use}`,
    inputType,
    required: false,
    align: "center",
    width,
    ...shared,
    ...(index === 0 ? first : {}),
    render: render(decimals),
  }));
}

interface ShareOptionLite {
  value: string;
  label: string;
}

interface UnitOptionLite {
  value: string;
  label: string;
}

interface UseShareArticleListColumnsArgs {
  isActiveColumn: EditableColumnConfig<TableRecord>;
  /** The prices button column; null leaves it out. */
  priceModalColumn: EditableColumnConfig<TableRecord> | null;
  unitOptions: UnitOptionLite[];
  getUnitLabel: (value: string) => string;
  crates: CrateOption[];
  sellers: SellerOption[];
  visibleShareOptions: ShareOptionLite[];
  activeFilter: string;
  /** Without resellers, their flag, the offer unit and the sale PU columns go. */
  sells_to_resellers: boolean;
  /** Without purchases, the purchased flag, the purchase PU and the supplier
   *  columns go. */
  has_purchases: boolean;
  /** Without sizes, only the medium weight and count stay, named without it. */
  show_size_column: boolean;
  /** One station or none leaves the packing station column out. */
  number_packing_stations: number;
  packingBulk: boolean;
  /** Whether a forecast is split across the sizes by weight, in the packing
   *  step: the step's tooltip names it then. */
  distributes_forecast_by_weight: boolean;
  renderHarvestNumber: NumberRender;
  renderPurchaseNumber: NumberRender;
}

export function useShareArticleListColumns({
  isActiveColumn,
  priceModalColumn,
  unitOptions,
  getUnitLabel,
  crates,
  sellers,
  visibleShareOptions,
  activeFilter,
  sells_to_resellers,
  has_purchases,
  show_size_column,
  number_packing_stations,
  packingBulk,
  distributes_forecast_by_weight,
  renderHarvestNumber,
  renderPurchaseNumber,
}: UseShareArticleListColumnsArgs): EditableColumnConfig<TableRecord>[] {
  const { t } = useTranslation();
  const { format } = useNumberFormat();
  const organicStatusColumn = useOrganicStatusColumn();
  const numberColumn = useNumberColumn({
    dataIndex: "article_number",
    inputType: "text",
    fixed: true,
  });

  return useMemo(
    () =>
      (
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
            fixed: true,
            sortable: true,
            disabled: isLockedWhileInUse,
          },
          {
            title: (
              <>
                {t("commissioning.default_movement_unit")}
                <ToolTipIcon title={t("tooltip.default_movement_unit")} />
              </>
            ),
            dataIndex: "default_movement_unit",
            key: "default_movement_unit",
            inputType: "select",
            required: true,
            width: "8em",
            align: "center",
            fixed: true,
            options: unitOptions,
            disabled: isLockedWhileInUse,
            render: (value: unknown) => getUnitLabel(value as string),
          },
          {
            title: <>{t("commissioning.is_purchased")}</>,
            dataIndex: "is_purchased",
            key: "is_purchased",
            inputType: "checkbox",
            required: false,
            fixed: true,
            hidden: !has_purchases,
            disabled: isLockedWhileInUse,
            sortable: true,
          },

          ...organicStatusColumn.map((column) => ({
            ...column,
            disabled: isLockedWhileInUse,
          })),
          ...(priceModalColumn ? [priceModalColumn] : []),
          {
            title: <>{t("commissioning.description")}</>,
            dataIndex: "description",
            key: "description",
            inputType: "text",
            required: false,
            width: "24em",
          },
          ...(activeFilter === "all"
            ? visibleShareOptions
            : visibleShareOptions.filter(
                (opt) => opt.value.toLowerCase() === activeFilter,
              )
          ).map(
            (opt, idx): EditableColumnConfig<TableRecord> => ({
              // A fragment, not the span itself: EditableTable sets a checkbox
              // column's title vertical only when it carries no className.
              title: (
                <>
                  <span className="text-label-sm">
                    {getShareOptionLabel(opt.value, t)}
                  </span>
                </>
              ),
              dataIndex: opt.value.toLowerCase(),
              key: opt.value.toLowerCase(),
              inputType: "checkbox",
              required: false,
              sortable: true,
              ...(idx === 0
                ? {
                    className: "column-group-start",
                    modalSection: t("commissioning.article_sections.use"),
                  }
                : {}),
            }),
          ),
          {
            title: <>{t("commissioning.for_resellers")}</>,
            dataIndex: "is_sold_to_resellers",
            key: "is_sold_to_resellers",
            inputType: "checkbox",
            required: false,
            hidden: !sells_to_resellers,
            className: "column-group-start",
            ...(visibleShareOptions.length === 0
              ? { modalSection: t("commissioning.article_sections.use") }
              : {}),
            sortable: true,
          },
          ...sizeColumns(t, format, show_size_column),
          {
            title: (
              <div className="checkbox-column-title">
                {t("commissioning.packing_station")}
                <ToolTipIcon title={t("tooltip.default_packing_station")} />
              </div>
            ),
            dataIndex: "default_packing_station",
            key: "default_packing_station",
            inputType: "select",
            width: "4.5em",
            required: true,
            className: "column-group-start",
            modalSection: t("commissioning.packing"),
            align: "center",
            sortable: true,
            hidden: number_packing_stations <= 1,
            options: Array.from(
              { length: number_packing_stations },
              (_, i) => ({
                label: i + 1,
                value: i + 1,
              }),
            ),
          },
          ...(packingBulk
            ? ([
                {
                  title: (
                    <span className="text-sm">
                      {t("commissioning.percentage_added_to_bulk_packing_list")}
                      <ToolTipIcon
                        title={t("tooltip.percentage_bulk_packing_list")}
                      />
                    </span>
                  ),
                  dataIndex: "percentage_added_to_bulk_packing_list",
                  key: "percentage_added_to_bulk_packing_list",
                  inputType: "positive_integer",
                  required: false,
                  align: "center",
                  width: "8em",
                  className: "column-group-start",
                  render: (value: unknown) =>
                    value ? `${format(Number(value), 0)} %` : null,
                },
              ] satisfies EditableColumnConfig<TableRecord>[])
            : []),
          {
            title: (
              <span className="text-sm">
                {t(
                  "commissioning.percentage_added_to_commissioning_list_packing",
                )}
                <ToolTipIcon
                  title={t(
                    "tooltip.percentage_added_to_commissioning_list_packing",
                  )}
                />
              </span>
            ),
            dataIndex: "percentage_added_to_commissioning_list_packing",
            key: "percentage_added_to_commissioning_list_packing",
            inputType: "positive_integer",
            required: false,
            align: "center",
            width: "8em",
            className: "column-group-start",
            render: (value: unknown) =>
              value ? `${format(Number(value), 0)} %` : null,
          },
          ...packingStepColumns(t, format, distributes_forecast_by_weight),
          ...puAmountColumns(t, {
            use: "harvest",
            render: renderHarvestNumber,
            shared: { disabled: isHarvestDisabled },
            first: {
              className: "column-group-start",
              modalSection: t("commissioning.harvest"),
            },
            tooltip: "tooltip.amount_per_pu_harvest",
          }),
          {
            title: (
              <span className="text-sm">
                {t("commissioning.default_crate_harvest")}
              </span>
            ),
            dataIndex: "default_crate_harvest_name",
            key: "default_crate_harvest_name",
            inputType: "select",
            required: false,
            align: "center",
            width: "9em",
            options: crates,
            foreignKey: {
              valueField: "default_crate_harvest",
              displayField: "default_crate_harvest_name",
            },
            sortable: true,
            disabled: isHarvestDisabled,
            render: (value: unknown, record: TableRecord) =>
              isHarvestDisabled(record) ? null : String(value ?? ""),
          },
          {
            title: (
              <span className="text-sm">
                {t("commissioning.default_commissioning_unit")}
                <ToolTipIcon title={t("tooltip.default_commissioning_unit")} />
              </span>
            ),
            dataIndex: "default_commissioning_unit",
            key: "default_commissioning_unit",
            inputType: "select",
            required: false,
            width: "8em",
            align: "center",
            options: unitOptions,
            className: "column-group-start",
            modalSection: t("commissioning.resellers"),
            hidden: !sells_to_resellers,
            render: (value: unknown) => getUnitLabel(value as string),
          },
          ...puAmountColumns(t, {
            use: "reseller",
            render: (decimals) => renderNumber(format, decimals),
            shared: { hidden: !sells_to_resellers },
          }),
          {
            title: (
              <span className="text-sm">
                {t("commissioning.default_crate_reseller")}
              </span>
            ),
            dataIndex: "default_crate_reseller_name",
            key: "default_crate_reseller_name",
            inputType: "select",
            required: false,
            align: "center",
            width: "9em",
            options: crates,
            foreignKey: {
              valueField: "default_crate_reseller",
              displayField: "default_crate_reseller_name",
            },
            sortable: true,
            hidden: !sells_to_resellers,
          },
          ...puAmountColumns(t, {
            use: "purchase",
            render: renderPurchaseNumber,
            shared: { hidden: !has_purchases, disabled: isPurchaseDisabled },
            first: {
              className: "column-group-start",
              modalSection: t("commissioning.purchase"),
            },
          }),
          {
            title: (
              <>
                {t("commissioning.seller")}
                <ToolTipIcon title={t("tooltip.article_seller")} />
              </>
            ),
            dataIndex: "seller_1_name",
            key: "seller_1_name",
            inputType: "select",
            required: false,
            width: "14em",
            options: sellers,
            foreignKey: {
              valueField: "seller_1",
              displayField: "seller_1_name",
            },
            sortable: true,
            hidden: !has_purchases,
            disabled: isPurchaseDisabled,
            render: (value: unknown, record: TableRecord) =>
              isPurchaseDisabled(record) ? null : String(value ?? ""),
          },
        ] satisfies EditableColumnConfig<TableRecord>[]
      ).map(hideUnusedInModal),
    [
      activeFilter,
      crates,
      distributes_forecast_by_weight,
      format,
      isActiveColumn,
      number_packing_stations,
      numberColumn,
      organicStatusColumn,
      packingBulk,
      priceModalColumn,
      renderHarvestNumber,
      renderPurchaseNumber,
      sellers,
      sells_to_resellers,
      has_purchases,
      show_size_column,
      t,
      unitOptions,
      getUnitLabel,
      visibleShareOptions,
    ],
  );
}
