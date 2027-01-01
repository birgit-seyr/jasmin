import dayjs from "dayjs";
import type { TFunction } from "i18next";
import type { SubscriptionRecord } from "@features/abos/pages/types";
import { toApiDate } from "@shared/utils/apiDate";
import { stillRuns, subscriptionTermEnd } from "./subscriptionTerm";

const startKey = (row: SubscriptionRecord, start: string) =>
  `${row.member}|${row.share_type_id}|${start}`;

/** The last day a subscription runs, for comparing; an open end comes last. */
const lastDay = (row: SubscriptionRecord) => subscriptionTermEnd(row) ?? "9999-12-31";

const isDraftRenewal = (row: SubscriptionRecord) =>
  Boolean(row.previous_subscription) &&
  !row.admin_confirmed &&
  !row.admin_rejected_at &&
  !row.cancelled_at;

/**
 * For each renewal draft, by its id: the member's other subscription of the
 * same share type that already follows the renewed term, which both would then
 * run beside each other. A subscription that renews a term of its own is no
 * such follower, as a member can hold two of a share type side by side.
 */
export function findRenewalOverlaps(
  rows: readonly SubscriptionRecord[],
): Map<string, SubscriptionRecord> {
  const byId = new Map<string, SubscriptionRecord>();
  const newByStart = new Map<string, SubscriptionRecord>();
  for (const row of rows) {
    byId.set(String(row.id), row);
    if (
      row.valid_from &&
      !row.previous_subscription &&
      !row.admin_rejected_at &&
      stillRuns(row)
    ) {
      const key = startKey(row, row.valid_from);
      const known = newByStart.get(key);
      if (!known || lastDay(row) > lastDay(known)) newByStart.set(key, row);
    }
  }

  const overlaps = new Map<string, SubscriptionRecord>();
  for (const draft of rows) {
    if (!isDraftRenewal(draft)) continue;
    const renewed = byId.get(String(draft.previous_subscription));
    const end = renewed && subscriptionTermEnd(renewed);
    const nextStart = end && toApiDate(dayjs(end).add(1, "day"));
    const other = nextStart && newByStart.get(startKey(draft, nextStart));
    // After a term ended early, a short one can be over before the draft starts.
    if (!other || lastDay(other) < (draft.valid_from ?? "")) continue;
    overlaps.set(String(draft.id), other);
  }
  return overlaps;
}

/** What the office is told about a renewal draft beside ``other``. */
export const renewalOverlapText = (
  other: SubscriptionRecord,
  t: TFunction,
  formatDate: (date: string | null | undefined) => string | null,
): string =>
  t("abos.renewal_overlap_notice", {
    subscription: other.renewal_display_id,
    date: formatDate(other.valid_from),
  });
