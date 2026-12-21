import { Steps } from "antd";
import type { StepsProps } from "antd";
import type { Dayjs } from "dayjs";
import { useTranslation } from "react-i18next";
import { useTimeFormat } from "@hooks/index";
import type { OrderDocuments } from "@features/customer/utils/orderDocuments";

/** Where the selected day's order stands, latest first. */
type OrderPhase =
  | "invoice"
  | "delivery_note"
  | "closed"
  | "ordered"
  | "no_order"
  | "open";

interface Props {
  /** The day's order; null while nothing is ordered. */
  order: { number: string | null; isLocked: boolean } | null;
  /** The ordering deadline; null where the farm has set none. */
  deadline: Dayjs | null;
  /** The week is over or the deadline has passed. */
  isClosed: boolean;
  documents: OrderDocuments;
}

function phaseOf({ order, isClosed, documents }: Props): OrderPhase {
  if (documents.invoice?.finalized) return "invoice";
  if (documents.deliveryNote?.finalized) return "delivery_note";
  if (!order) return isClosed ? "no_order" : "open";
  return isClosed || order.isLocked ? "closed" : "ordered";
}

/**
 * The order's state above the offers: a headline for where it stands, and the
 * steps from ordering to the invoice, each with its number or date once it
 * has one.
 */
export default function CustomerOrderStatus(props: Props) {
  const { order, deadline, documents } = props;
  const { t } = useTranslation();
  const { formatDateTime, dateFormat } = useTimeFormat();
  const phase = phaseOf(props);
  const deadlineText = deadline
    ? formatDateTime(deadline, `dd, ${dateFormat}`)
    : null;

  const detail =
    deadlineText && phase === "open"
      ? t("customer.status.order_by", { deadline: deadlineText })
      : deadlineText && phase === "ordered"
        ? t("customer.status.changeable_until", { deadline: deadlineText })
        : null;

  const steps: NonNullable<StepsProps["items"]> = [
    { title: t("customer.ordered"), content: order?.number },
    ...(deadlineText
      ? [{ title: t("customer.order_deadline"), content: deadlineText }]
      : []),
    {
      title: t("customer.delivery_note"),
      content: documents.deliveryNote?.finalized
        ? documents.deliveryNote.number
        : undefined,
    },
    {
      title: t("customer.invoice"),
      content: documents.invoice?.finalized
        ? documents.invoice.number
        : undefined,
    },
  ];
  // The step the order waits on: the order itself, then the deadline while
  // the order can still change, then the documents in turn.
  const deliveryNoteStep = steps.length - 2;
  const current = {
    open: 0,
    ordered: deadlineText ? 1 : deliveryNoteStep,
    closed: deliveryNoteStep,
    delivery_note: deliveryNoteStep + 1,
    invoice: deliveryNoteStep + 1,
    no_order: 0,
  }[phase];
  // In progress is the order, or its deadline; a document only waits.
  const stepStatus: StepsProps["status"] =
    phase === "invoice"
      ? "finish"
      : phase === "open" || (phase === "ordered" && deadlineText)
        ? "process"
        : "wait";
  const isOpen = phase === "open" || phase === "ordered";

  return (
    <section
      className={`customer-order-status${isOpen ? " customer-order-status--open" : ""}`}
    >
      <div className="customer-order-status__text">
        <div className="customer-order-status__headline">
          {t(`customer.status.${phase}`)}
        </div>
        {detail && <div className="customer-order-status__detail">{detail}</div>}
      </div>
      {phase !== "no_order" && (
        <Steps
          className="customer-order-status__steps"
          size="small"
          type="dot"
          current={current}
          status={stepStatus}
          items={steps}
        />
      )}
    </section>
  );
}
