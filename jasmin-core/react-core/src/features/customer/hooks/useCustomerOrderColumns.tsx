import type { TableColumnsType } from "antd";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { useCurrency } from "@hooks/configuration/useCurrency";
import { useNumberFormat } from "@hooks/useNumberFormat";
import { useVegetableSizeOptions } from "@hooks/useVegetableSizeOptions";
import { useUnitOptions } from "@hooks/useUnitOptions";
import { computeLineNetto } from "@shared/utils/lineNetto";
import OrderAmountCell from "@features/customer/components/OrderAmountCell";
import type {
  CustomerOrderRow,
  CustomerOrderTableRow,
  StockError,
} from "@features/customer/types";

// The tier prices a row carries; a tier beyond the third has none.
const TIER_PRICE_KEYS = ["price_1", "price_2", "price_3"] as const;

/** Whether the row is a saved order line, not just an offer. */
const isSavedLine = (row: CustomerOrderTableRow): row is CustomerOrderRow =>
  Boolean(row.order_content_id);

interface Params {
  finalTiers: number[];
  orderAmounts: Record<string, number>;
  saving: boolean;
  /** The week is over or ordering has closed. */
  isReadOnly: boolean;
  /** The order is finalized or already has a delivery note. */
  orderLocked: boolean;
  /** Per-offer insufficient-stock errors from the last save, keyed by offer id. */
  stockErrors: Record<string, StockError>;
  onAmountChange: (offerId: string, value: number | null) => void;
  /** Saves every pending amount; Enter in an amount input calls it. */
  onSubmit: () => void;
}

export function useCustomerOrderColumns({
  finalTiers,
  orderAmounts,
  saving,
  isReadOnly,
  orderLocked,
  stockErrors,
  onAmountChange,
  onSubmit,
}: Params) {
  const { t } = useTranslation();
  const { formatCurrency } = useCurrency();
  const { format } = useNumberFormat();
  const { getUnitLabel } = useUnitOptions();
  const { getVegetableSizeLabel } = useVegetableSizeOptions();

  return useMemo(() => {
    const pricePerUnit = (price: string | null | undefined, unit: string) =>
      price && Number(price)
        ? `${formatCurrency(Number(price))}/${getUnitLabel(unit)}`
        : null;

    const cols: TableColumnsType<CustomerOrderTableRow> = [
      {
        title: t("customer.article"),
        dataIndex: "offer_share_article_name",
        key: "share_article_name",
        render: (name: string | null | undefined, record) => {
          const size = record.size;
          const suffix =
            size && size !== "M" ? `, ${getVegetableSizeLabel(size)}` : "";
          // Only the Offer-fallback rows carry a description; backend list
          // items don't expose one.
          const description =
            "description" in record ? record.description : undefined;
          const detail = [record.sort, description].filter(Boolean).join(" ");
          return (
            <>
              <div className="customer-order-article">
                {`${name ?? record.share_article_name ?? ""}${suffix}`}
              </div>
              {detail && (
                <div className="customer-order-cell-detail">{detail}</div>
              )}
            </>
          );
        },
      },
      {
        title: t("customer.per_pu"),
        dataIndex: "amount_per_pu",
        key: "amount_per_pu",
        align: "right" as const,
        // The column's title names the PU, so the cell gives the amount only.
        render: (val: string | null, record) => {
          if (!val) return "-";
          const amount = Number(val);
          const decimals = Number.isInteger(amount) ? 0 : 2;
          return `${format(amount, decimals)} ${getUnitLabel(record.unit)}`;
        },
      },
      {
        // The first tier's price per the article's own unit, and under it
        // the price from each further tier that has one.
        title: t("customer.price"),
        key: "price",
        align: "right" as const,
        render: (_: unknown, record) => {
          const tierLines = TIER_PRICE_KEYS.slice(1).flatMap((priceKey, index) => {
            const tier = finalTiers[index + 1];
            const price = pricePerUnit(record[priceKey], record.unit);
            return tier !== undefined && price ? [{ tier, price }] : [];
          });
          return (
            <>
              <div>{pricePerUnit(record.price_1, record.unit) ?? "-"}</div>
              {tierLines.map(({ tier, price }) => (
                <div key={tier} className="customer-order-cell-detail">
                  {t("commissioning.tier", { tier })} {price}
                </div>
              ))}
            </>
          );
        },
      },
      {
        title: t("customer.order_amount"),
        key: "order_col",
        align: "center" as const,
        width: 140,
        render: (_: unknown, record) => (
          <OrderAmountCell
            record={record}
            orderAmounts={orderAmounts}
            saving={saving}
            isReadOnly={isReadOnly || orderLocked}
            stockError={stockErrors[record.id as string]}
            onAmountChange={onAmountChange}
            onSubmit={onSubmit}
          />
        ),
      },
      {
        // The saved line's net total; an unsaved amount shows none yet.
        title: t("customer.line_total"),
        key: "line_total",
        align: "right" as const,
        className: "customer-order-line-total",
        render: (_: unknown, record) =>
          isSavedLine(record)
            ? formatCurrency(
                computeLineNetto({
                  amount: record.amount,
                  price_per_unit: record.price_per_unit,
                  rabatt: record.rabatt,
                }),
              )
            : "-",
      },
    ];

    return cols;
  }, [
    t,
    formatCurrency,
    format,
    getUnitLabel,
    getVegetableSizeLabel,
    finalTiers,
    orderAmounts,
    saving,
    isReadOnly,
    orderLocked,
    stockErrors,
    onAmountChange,
    onSubmit,
  ]);
}
