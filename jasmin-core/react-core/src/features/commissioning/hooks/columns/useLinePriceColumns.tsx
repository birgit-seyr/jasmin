import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import DiffCell from "@shared/ui/DiffCell";
import { itemLineNetto, type LineNettoInput } from "@shared/utils/lineNetto";
import { useCurrency, useNumberFormat, useUnitOptions } from "@hooks/index";

interface LinePriceColumnsOptions {
  /** On a delivery note or invoice: the value the line had on the document
   *  before, below a value the office changed. */
  withDiffs?: boolean;
  /** The single price as a price per unit, "2.50 €/kg". */
  priceWithUnit?: boolean;
  priceRequired?: boolean;
  /** An invoice line may credit an amount. */
  allowNegativePrice?: boolean;
  /** The crate's VAT rate counts, so the line's can't be changed. */
  taxRateLocked?: boolean;
}

type LinePriceColumn = EditableColumnConfig<TableRecord>;

/**
 * The price columns of an order, delivery note or invoice line: single price,
 * discount, net line total and VAT rate. The net total is the server's where
 * the line has one, else computed as the server would.
 */
export function useLinePriceColumns({
  withDiffs = false,
  priceWithUnit = false,
  priceRequired = false,
  allowNegativePrice = false,
  taxRateLocked = false,
}: LinePriceColumnsOptions = {}) {
  const { t } = useTranslation();
  const { currencySymbol, formatCurrency } = useCurrency();
  const { format } = useNumberFormat();
  const { getUnitLabel } = useUnitOptions();

  return useMemo(() => {
    const priceText = (record: TableRecord) => {
      if (!record.price_per_unit) return "";
      const price = formatCurrency(Number(record.price_per_unit));
      return priceWithUnit
        ? `${price}/${getUnitLabel(record.unit as string)}`
        : price;
    };

    const pricePerUnit: LinePriceColumn = {
      title: t("commissioning.single_price"),
      dataIndex: "price_per_unit",
      key: "price_per_unit",
      inputType: allowNegativePrice ? "decimal2" : "positive_decimal2",
      required: priceRequired,
      suffix: currencySymbol,
      align: "center",
      width: "9em",
      render: (_: unknown, record: TableRecord) =>
        withDiffs ? (
          <DiffCell
            value={priceText(record)}
            differs={record.price_per_unit_differs as boolean | undefined}
            original={record.original_price_per_unit}
            formatOriginal={(original) => formatCurrency(Number(original))}
          />
        ) : (
          priceText(record)
        ),
    };

    const rabatt: LinePriceColumn = {
      title: t("commissioning.rabatt"),
      dataIndex: "rabatt",
      key: "rabatt",
      inputType: "positive_integer",
      required: false,
      suffix: "%",
      align: "center",
      width: "7em",
      render: (_: unknown, record: TableRecord) => {
        const discount = record.rabatt ? `${record.rabatt} %` : "";
        return withDiffs ? (
          <DiffCell
            value={discount}
            differs={record.rabatt_differs as boolean | undefined}
            original={record.original_rabatt}
            originalSuffix=" %"
          />
        ) : (
          discount
        );
      },
    };

    const lineNetto: LinePriceColumn = {
      title: t("commissioning.line_netto"),
      dataIndex: "line_netto",
      key: "line_netto",
      inputType: "positive_decimal2",
      required: false,
      readOnly: true,
      disabled: true,
      align: "right",
      width: "8em",
      // A line without an amount, an offer not ordered yet say, has no total.
      render: (_: unknown, record: TableRecord) =>
        Number(record.amount)
          ? formatCurrency(itemLineNetto(record as LineNettoInput))
          : "",
    };

    const taxRate: LinePriceColumn = {
      title: <span className="text-xs">{t("commissioning.ust")}</span>,
      dataIndex: "tax_rate",
      key: "tax_rate",
      // The server keeps two decimals, for a reduced rate such as 16.5 %.
      inputType: "positive_decimal2",
      required: false,
      ...(taxRateLocked ? { disabled: true } : {}),
      align: "center",
      width: "5em",
      render: (_: unknown, record: TableRecord) => (
        <span className="text-xs">
          {record.tax_rate == null || record.tax_rate === ""
            ? ""
            : `${format(Number(record.tax_rate), 2)} %`}
        </span>
      ),
    };

    return { pricePerUnit, rabatt, lineNetto, taxRate };
  }, [
    t,
    currencySymbol,
    formatCurrency,
    format,
    getUnitLabel,
    withDiffs,
    priceWithUnit,
    priceRequired,
    allowNegativePrice,
    taxRateLocked,
  ]);
}
