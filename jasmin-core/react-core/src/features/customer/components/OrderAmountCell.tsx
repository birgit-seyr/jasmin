import { Button, Space, Typography } from "antd";
import { useTranslation } from "react-i18next";
import { useNumberFormat } from "@hooks/useNumberFormat";
import { DecreaseIcon, IncreaseIcon } from "@shared/icons";
import NumberInput from "@shared/ui/NumberInput";
import type {
  CustomerOrderTableRow,
  StockError,
} from "@features/customer/types";

const { Text } = Typography;

interface Props {
  record: CustomerOrderTableRow;
  orderAmounts: Record<string, number>;
  saving: boolean;
  /** The week is over, ordering has closed or the order is locked. */
  isReadOnly: boolean;
  /** Set when the last save rejected this row for insufficient stock. */
  stockError?: StockError;
  onAmountChange: (offerId: string, value: number | null) => void;
  onSubmit: () => void;
}

export default function OrderAmountCell({
  record,
  orderAmounts,
  saving,
  isReadOnly,
  stockError,
  onAmountChange,
  onSubmit,
}: Props) {
  const { t } = useTranslation();
  const { format } = useNumberFormat();
  // Table rows always carry the offer id (it's the rowKey); the base list
  // item type keeps id nullable for placeholder-free shapes.
  const offerId = record.id as string;
  const orderContentId = record.order_content_id;
  const ordered = record.ordered_amount_num;
  const orderFinalized = record.order_is_finalized;

  // Frozen rows — the week is over or closed, the order is locked, or this
  // line is finalized — show the placed amount, or a dash. The office can place
  // part of a PU.
  if (isReadOnly || (orderFinalized && orderContentId)) {
    if (ordered != null && ordered > 0) {
      return (
        <span className="order-amount-value">
          {format(ordered, Number.isInteger(ordered) ? 0 : 2)}
        </span>
      );
    }
    return <Text type="secondary">-</Text>;
  }

  // The current ordered PU amount, unless an edit is pending. An order takes
  // whole PUs and no negative amount.
  const current = orderAmounts[offerId] ?? Math.round(ordered ?? 0);
  const article =
    ("offer_share_article_name" in record
      ? record.offer_share_article_name
      : null) ?? record.share_article_name;

  return (
    <Space orientation="vertical" size={2} align="center">
      <Space.Compact className="order-amount-stepper">
        <Button
          icon={<DecreaseIcon />}
          onClick={() => onAmountChange(offerId, current - 1)}
          disabled={saving || current <= 0}
          aria-label={t("customer.amount_less", { article })}
        />
        <NumberInput
          value={current || null}
          placeholder="0"
          precision={0}
          min={0}
          controls={false}
          status={stockError ? "error" : undefined}
          onChange={(value) => onAmountChange(offerId, Math.max(0, value ?? 0))}
          onPressEnter={onSubmit}
          disabled={saving}
          className="order-amount-input"
          aria-label={t("customer.amount_of", { article })}
        />
        <Button
          icon={<IncreaseIcon />}
          onClick={() => onAmountChange(offerId, current + 1)}
          disabled={saving}
          aria-label={t("customer.amount_more", { article })}
        />
      </Space.Compact>
      {/* ``available`` is the PU ceiling the row can be set to (the remaining
          stock and the reseller's own ordered amount). The note stays until
          the amount is edited. */}
      {stockError && (
        <Text type="danger" className="order-stock-error">
          {t("customer.insufficient_stock_tag", {
            count: Math.floor(stockError.available),
          })}
        </Text>
      )}
    </Space>
  );
}
