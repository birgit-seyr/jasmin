import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import ToolTipIcon from "@shared/ui/ToolTipIcon";
import { useCurrency } from "@hooks/configuration/useCurrency";
import { useIsActiveColumn } from "@hooks/columns/useIsActiveColumn";
import { useUnitOptions } from "@hooks/useUnitOptions";
import type { MarketArticleOption } from "../useMarketArticles";
import { useNumberColumn } from "./useNumberColumn";
import { useVarietyColumn } from "./useVarietyColumn";
import { isNewRow } from "@shared/tables";

/**
 * Columns of the weekly market price list. The PLU's own fields come with
 * each price and are read-only here; a new row picks its PLU, which an
 * existing price keeps (it moves to another week by copying). A price that
 * changed since last week shows in bold.
 */
export const useMarketPricesColumns = ({
  marketArticles,
}: {
  marketArticles: MarketArticleOption[];
}) => {
  const { t } = useTranslation();
  const { currencySymbol, formatCurrency } = useCurrency();
  const { getUnitLabel } = useUnitOptions();
  const isActiveOptions = useMemo(
    () => ({ tooltipTitle: t("tooltip.is_active_market_prices") }),
    [t],
  );
  const isActiveColumn = useIsActiveColumn(isActiveOptions);
  const numberColumn = useNumberColumn({
    title: t("commissioning.plu_number"),
    dataIndex: "plu_number",
    readOnly: true,
  });
  const varietyColumn = useVarietyColumn({ readOnly: true });

  return useMemo<EditableColumnConfig<TableRecord>[]>(
    () => [
      isActiveColumn,
      numberColumn,
      {
        title: <>{t("commissioning.market_label")}</>,
        dataIndex: "name",
        key: "name",
        inputType: "select",
        required: true,
        width: "16em",
        align: "left",
        options: marketArticles,
        foreignKey: { valueField: "market_article", displayField: "name" },
        disabled: (record: TableRecord) => !isNewRow(record),
        sortable: true,
      },
      varietyColumn,
      {
        title: <>{t("commissioning.origin")}</>,
        dataIndex: "origin",
        key: "origin",
        inputType: "text",
        required: false,
        width: "9em",
        align: "left",
      },
      {
        title: <>{t("commissioning.unit")}</>,
        dataIndex: "unit",
        key: "unit",
        readOnly: true,
        width: "5em",
        align: "center",
        render: (value: unknown) => (value ? getUnitLabel(value as string) : ""),
      },
      {
        title: (
          <>
            {t("commissioning.gross_price")}
            <ToolTipIcon title={t("commissioning.price_changed_tooltip")} />
          </>
        ),
        dataIndex: "gross_price",
        key: "gross_price",
        inputType: "positive_decimal2",
        required: true,
        suffix: currencySymbol,
        width: "9em",
        align: "right",
        render: (value: unknown, record: TableRecord) => {
          if (value == null || value === "") return "";
          const price = formatCurrency(Number(value));
          return record.is_changed ? <strong>{price}</strong> : price;
        },
      },
      {
        title: <>{t("commissioning.previous_gross_price")}</>,
        dataIndex: "previous_gross_price",
        key: "previous_gross_price",
        readOnly: true,
        width: "9em",
        align: "right",
        render: (value: unknown) =>
          value == null ? "" : formatCurrency(Number(value)),
      },
      {
        title: <>{t("commissioning.market_product_group")}</>,
        dataIndex: "product_group_name",
        key: "product_group_name",
        readOnly: true,
        width: "10em",
        align: "left",
        sortable: true,
      },
    ],
    [
      isActiveColumn,
      numberColumn,
      varietyColumn,
      t,
      marketArticles,
      getUnitLabel,
      currencySymbol,
      formatCurrency,
    ],
  );
};
