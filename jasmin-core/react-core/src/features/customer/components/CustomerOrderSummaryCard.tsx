import { Button, Card, Space, Typography } from "antd";
import { useId } from "react";
import { useTranslation } from "react-i18next";
import { useCurrency } from "@hooks/index";
import type { OrderDocuments } from "@features/customer/utils/orderDocuments";
import CustomerOrderDocuments from "./CustomerOrderDocuments";

const { Text } = Typography;

interface Props {
  /** The day's order; null while nothing is ordered. */
  order: { number: string | null } | null;
  /** The order's lines with an amount, the other articles included. */
  lineCount: number;
  /** The net total of the saved lines. */
  netTotal: number;
  /** Amounts may still change: ordering is open and the order unlocked. */
  editable: boolean;
  /** Typed amounts that differ from the saved ones. */
  pendingCount: number;
  saving: boolean;
  onSave: () => void;
  onDiscard: () => void;
  documents: OrderDocuments;
}

/**
 * The selected day's order beside the offers: what it holds and costs, the
 * amounts still to save, and its delivery note and invoice.
 */
export default function CustomerOrderSummaryCard({
  order,
  lineCount,
  netTotal,
  editable,
  pendingCount,
  saving,
  onSave,
  onDiscard,
  documents,
}: Props) {
  const { t } = useTranslation();
  const { formatCurrency } = useCurrency();
  const pendingTextId = useId();

  return (
    <Card
      className="section-card customer-order-summary"
      title={
        order?.number
          ? t("customer.order_number_title", { number: order.number })
          : t("customer.my_order")
      }
    >
      {order ? (
        <>
          <Text type="secondary">
            {t("customer.article_count", { count: lineCount })}
          </Text>
          <div className="customer-order-summary__total">
            <span>{t("customer.net_total")}</span>
            <span className="customer-order-summary__amount">
              {formatCurrency(netTotal)}
            </span>
          </div>
        </>
      ) : (
        <Text type="secondary">{t("customer.no_items")}</Text>
      )}

      {pendingCount > 0 ? (
        // On a narrow screen the box is fixed to the bottom of the window.
        <section
          className="customer-order-summary__pending"
          aria-labelledby={pendingTextId}
        >
          <Text id={pendingTextId} role="status">
            {t("customer.unsaved_changes", { count: pendingCount })}
          </Text>
          <Space>
            <Button onClick={onDiscard} disabled={saving}>
              {t("customer.discard")}
            </Button>
            <Button type="primary" loading={saving} onClick={onSave}>
              {t("common.save")}
            </Button>
          </Space>
        </section>
      ) : (
        order &&
        editable && (
          <Text type="success" className="customer-order-summary__saved">
            {t("customer.all_saved")}
          </Text>
        )
      )}

      {order && <CustomerOrderDocuments documents={documents} />}
    </Card>
  );
}
