import dayjs from "dayjs";
import { useMemo } from "react";
import { workDayDate } from "@shared/utils";

type OddDefaults = {
  default_last_possible_ordering_day: number | null;
  default_last_possible_ordering_time: string | null;
} | null;

/**
 * When the customer's ordering for ``deliveryDay`` of the selected week closes,
 * as the server holds it (``customer_order_policy.ordering_deadline``): on the
 * delivery day's deadline weekday, at its minute or else at the day's end. A
 * weekday after the delivery day falls in the week before, as the order's work
 * days do, so a Friday deadline for a Tuesday delivery is the Friday before it.
 */
export function useOrderingDeadline(
  oddDefaults: OddDefaults,
  selectedYear: number,
  selectedWeek: number,
  deliveryDay: number,
) {
  return useMemo(() => {
    const lastDay = oddDefaults?.default_last_possible_ordering_day;
    const lastTime = oddDefaults?.default_last_possible_ordering_time;
    if (lastDay == null) {
      return { orderingDeadline: null, isOrderingClosed: false };
    }

    const deadlineDate = workDayDate(
      selectedYear,
      selectedWeek,
      lastDay,
      deliveryDay,
    );
    let deadline: dayjs.Dayjs;
    if (lastTime) {
      const [h = 0, m = 0] = lastTime.split(":").map(Number);
      deadline = deadlineDate.hour(h).minute(m).second(0);
    } else {
      deadline = deadlineDate.endOf("day");
    }
    return {
      orderingDeadline: deadline,
      isOrderingClosed: dayjs().isAfter(deadline),
    };
  }, [oddDefaults, selectedYear, selectedWeek, deliveryDay]);
}
