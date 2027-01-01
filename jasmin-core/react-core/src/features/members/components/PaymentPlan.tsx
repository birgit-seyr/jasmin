import { Button, Divider, Space, Timeline, Typography } from "antd";
import dayjs from "dayjs";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import type { ChargeSchedule } from "@shared/api/generated/models";
import {
  DueDateIcon,
  FailedIcon,
  PaymentBatchIcon,
  PendingIcon,
  ShowEarlierIcon,
  ShowLaterIcon,
  SuccessIcon,
} from "@shared/icons";
import { useCurrency, useDateFormat, useVariationLabel } from "@hooks/index";
import { StatusTag } from "@shared/ui";
import type { PaymentGroup } from "../utils/paymentGroups";
import { groupChargesByDueDate, nextPaymentGroup } from "../utils/paymentGroups";

const { Text } = Typography;

const PAGE_SIZE = 5;

/** A recap of what a member pays across one billing cycle (e.g. a month).
 *  Only built when EVERY subscription shares the same non-weekly cycle. */
interface Recap {
  /** monthly → label the window with the month name, not a date range. */
  isMonthly: boolean;
  /** Inclusive calendar range of window ``i``. */
  windowRange: (i: number) => { start: dayjs.Dayjs; end: dayjs.Dayjs };
  /** windowIndex → summed payable total of the FUTURE groups in it. */
  windowTotals: Map<number, number>;
  /** windowIndex → index (within futureGroups) of its LAST group, so the
   *  subtotal renders right after that group is fully loaded. */
  lastGroupIndexByWindow: Map<number, number>;
  /** the window of the next date with something to pay — carries the "next
   *  payment" tag. */
  nextBatchWindowIndex: number | undefined;
}

type BillingCycle =
  | "weekly"
  | "biweekly"
  | "monthly"
  | "quarterly"
  | "semiannual"
  | "annual";

// Classify a billing-period length (in days) into a canonical cycle. The ledger
// carries period_start/period_end per charge, so the cycle is inferred without
// a backend field. Missing dates → weekly (legacy/period-less data).
function cycleOf(days: number): BillingCycle {
  if (days <= 8) return "weekly";
  if (days <= 20) return "biweekly";
  if (days <= 45) return "monthly";
  if (days <= 135) return "quarterly";
  if (days <= 270) return "semiannual";
  return "annual";
}

// Months per recap window; 0 = day-stepped (biweekly).
const CYCLE_MONTHS: Record<BillingCycle, number> = {
  weekly: 0,
  biweekly: 0,
  monthly: 1,
  quarterly: 3,
  semiannual: 6,
  annual: 12,
};

// The recap subtotal only appears when EVERY charge shares the same non-weekly
// cycle: mixed cycles keep the plain per-charge timeline (a weekly+monthly mash
// is confusing), and pure-weekly needs no batching (each week is a payment).
function sharedRecapCycle(rows: readonly ChargeSchedule[]): BillingCycle | null {
  const cycles = new Set<BillingCycle>();
  for (const c of rows) {
    const days =
      c.period_start && c.period_end
        ? dayjs(c.period_end).diff(dayjs(c.period_start), "day")
        : 0;
    cycles.add(cycleOf(days));
  }
  const [only, ...others] = cycles;
  if (!only || others.length > 0 || only === "weekly") return null;
  return only;
}

/** Sorts the future groups into recap windows; null without a shared cycle. */
function buildRecap(
  rows: readonly ChargeSchedule[],
  future: PaymentGroup[],
): Recap | null {
  const first = future[0]?.date;
  const recapCycle = first ? sharedRecapCycle(rows) : null;
  if (!first || !recapCycle) return null;
  const months = CYCLE_MONTHS[recapCycle];
  const anchor = months > 0 ? first.startOf("month") : first.startOf("day");
  const windowIndexFor = (d: dayjs.Dayjs) =>
    months > 0
      ? Math.floor(d.diff(anchor, "month") / months)
      : Math.floor(d.diff(anchor, "day") / 14);
  const windowRange = (i: number) =>
    months > 0
      ? {
          start: anchor.add(i * months, "month"),
          end: anchor.add((i + 1) * months, "month").subtract(1, "day"),
        }
      : {
          start: anchor.add(i * 14, "day"),
          end: anchor.add((i + 1) * 14, "day").subtract(1, "day"),
        };

  const windowTotals = new Map<number, number>();
  const lastGroupIndexByWindow = new Map<number, number>();
  future.forEach((group, index) => {
    const windowIndex = windowIndexFor(group.date);
    group.windowIndex = windowIndex;
    windowTotals.set(
      windowIndex,
      (windowTotals.get(windowIndex) ?? 0) + group.total,
    );
    lastGroupIndexByWindow.set(windowIndex, index);
  });
  return {
    isMonthly: recapCycle === "monthly",
    windowRange,
    windowTotals,
    lastGroupIndexByWindow,
    nextBatchWindowIndex: nextPaymentGroup(future)?.windowIndex,
  };
}

/**
 * A date's dot in the timeline. A past one is done unless one of its charges
 * failed or still has money to collect. ISSUED counts as done: an exported
 * debit only turns PAID weeks after its collection.
 */
function markOf(group: PaymentGroup, isNext: boolean) {
  if (isNext) return { color: "green", icon: <DueDateIcon /> };
  if (!group.isPast) return { color: "blue", icon: <PendingIcon /> };
  const statuses = group.items
    .filter((item) => item.amount > 0)
    .map((item) => item.status);
  if (statuses.includes("FAILED")) return { color: "red", icon: <FailedIcon /> };
  if (statuses.includes("PLANNED") || statuses.includes("PARTIAL")) {
    return { color: "gray", icon: <PendingIcon /> };
  }
  return { color: "gray", icon: <SuccessIcon /> };
}

/**
 * Every charge of a member by due date: the past ones on request, the coming
 * ones a page at a time, and — when every subscription is billed in the same
 * non-weekly cycle — what is due across each cycle.
 */
export default function PaymentPlan({
  charges,
}: {
  charges: readonly ChargeSchedule[];
}) {
  const { t } = useTranslation();
  const { formatCurrency } = useCurrency();
  const { formatDate, monthFormat } = useDateFormat();
  const variationLabel = useVariationLabel();
  const [futureCount, setFutureCount] = useState(PAGE_SIZE);
  const [pastCount, setPastCount] = useState(0);

  const { pastGroups, futureGroups, nextGroup, recap } = useMemo(() => {
    const groups = groupChargesByDueDate(charges);
    const past = groups.filter((group) => group.isPast);
    const future = groups.filter((group) => !group.isPast);
    return {
      pastGroups: past,
      futureGroups: future,
      nextGroup: nextPaymentGroup(future),
      recap: buildRecap(charges, future),
    };
  }, [charges]);

  const visiblePast = useMemo(
    () =>
      pastCount > 0
        ? pastGroups.slice(Math.max(0, pastGroups.length - pastCount))
        : [],
    [pastGroups, pastCount],
  );
  const visibleFuture = useMemo(
    () => futureGroups.slice(0, futureCount),
    [futureGroups, futureCount],
  );
  const hasMorePast = pastCount < pastGroups.length;
  const hasMoreFuture = futureCount < futureGroups.length;

  const timelineItems = useMemo(() => {
    const renderGroup = (
      group: PaymentGroup,
      isNext: boolean,
      key: string,
      showTotal: boolean,
    ) => ({
      key,
      ...markOf(group, isNext),
      content: (
        <div>
          <Space>
            <Text strong>{formatDate(group.date)}</Text>
            {isNext && (
              <StatusTag state="pending">{t("members.next_payment")}</StatusTag>
            )}
            {group.isPaid && (
              <StatusTag state="success">{t("members.paid")}</StatusTag>
            )}
          </Space>
          {group.items.map((item, i) => (
            <div key={`${item.label}-${i}`} className="payment-charge-row">
              <Space size={6}>
                <Text type="secondary">{variationLabel(item.label)}</Text>

                {t(`abos.charge_status.${item.status}`)}
              </Space>
              <Text
                type={group.items.length > 1 ? "secondary" : undefined}
                strong
                delete={item.status === "WAIVED"}
                className="text-nowrap ml-8"
              >
                {formatCurrency(item.amount)}
              </Text>
            </div>
          ))}
          {showTotal && group.items.length > 1 && (
            <>
              <Divider className="payment-total-divider" />
              <div className="flex-row justify-between">
                <Text strong>{t("members.total")}</Text>
                <Text strong className="text-nowrap ml-8">
                  {formatCurrency(group.total)}
                </Text>
              </div>
            </>
          )}
        </div>
      ),
    });

    const renderBatchSubtotal = (windowIndex: number, isNextBatch: boolean) => {
      const range = recap!.windowRange(windowIndex);
      const label = recap!.isMonthly
        ? range.start.format(monthFormat)
        : `${formatDate(range.start)} – ${formatDate(range.end)}`;
      return {
        key: `batch-${windowIndex}`,
        color: isNextBatch ? "green" : "gray",
        icon: <PaymentBatchIcon />,
        content: (
          <div className="payment-batch-subtotal">
            <Space size={6} wrap>
              <Text strong>{t("members.batch_total")}</Text>
              <Text type="secondary">{label}</Text>
              {isNextBatch && (
                <StatusTag state="pending">{t("members.next_payment")}</StatusTag>
              )}
            </Space>
            <Text strong className="text-nowrap ml-8">
              {formatCurrency(recap!.windowTotals.get(windowIndex) ?? 0)}
            </Text>
          </div>
        ),
      };
    };

    const items: ReturnType<typeof renderGroup>[] = [];
    // Past groups: never "next", keep their own totals.
    visiblePast.forEach((group, idx) =>
      items.push(renderGroup(group, false, `past-${idx}`, true)),
    );
    // Future groups: with a recap the "next payment" emphasis + the per-cycle
    // total move onto the batch subtotal (so the per-group total isn't a
    // redundant second line); without one it's the plain per-week timeline.
    visibleFuture.forEach((group, futureIndex) => {
      const isNext = !recap && group === nextGroup;
      items.push(renderGroup(group, isNext, `future-${futureIndex}`, !recap));
      if (
        recap &&
        group.windowIndex !== undefined &&
        recap.lastGroupIndexByWindow.get(group.windowIndex) === futureIndex
      ) {
        items.push(
          renderBatchSubtotal(
            group.windowIndex,
            group.windowIndex === recap.nextBatchWindowIndex,
          ),
        );
      }
    });
    return items;
  }, [
    visiblePast,
    visibleFuture,
    nextGroup,
    recap,
    t,
    formatCurrency,
    formatDate,
    monthFormat,
    variationLabel,
  ]);

  return (
    <div className="payment-plan">
      {hasMorePast && (
        <div className="text-center mb-8">
          <Button
            type="link"
            icon={<ShowEarlierIcon />}
            onClick={() => setPastCount((c) => c + PAGE_SIZE)}
          >
            {t("common.load_more")}
          </Button>
        </div>
      )}
      <Timeline items={timelineItems} />
      {hasMoreFuture && (
        <div className="text-center">
          <Button
            type="link"
            icon={<ShowLaterIcon />}
            onClick={() => setFutureCount((c) => c + PAGE_SIZE)}
          >
            {t("common.load_more")}
          </Button>
        </div>
      )}
    </div>
  );
}
