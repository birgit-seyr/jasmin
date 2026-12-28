import {
  endsBeforeItStarts,
  subscriptionTermEnd,
} from "@features/abos/utils/subscriptionTerm";
import type { Subscription } from "@shared/api/generated/models";
import { todayApiDate } from "@shared/utils/apiDate";

export interface SubscriptionBuckets {
  /** Confirmed, started and not ended. */
  active: Subscription[];
  /** Confirmed, not started yet. */
  coming: Subscription[];
  /** Not confirmed yet; rejected and cancelled ones are left out. */
  pending: Subscription[];
  /** Confirmed and ended, after at least a day. */
  past: Subscription[];
}

/** A member's subscriptions by where they stand on ``today``. */
export function bucketSubscriptions(
  subscriptions: readonly Subscription[],
  today = todayApiDate(),
): SubscriptionBuckets {
  const buckets: SubscriptionBuckets = {
    active: [],
    coming: [],
    pending: [],
    past: [],
  };
  for (const subscription of subscriptions) {
    const bucket = bucketOf(subscription, today);
    if (bucket) buckets[bucket].push(subscription);
  }
  return buckets;
}

function bucketOf(
  subscription: Subscription,
  today: string,
): keyof SubscriptionBuckets | null {
  const end = subscriptionTermEnd(subscription);
  const ended = !!end && end < today;
  if (!subscription.admin_confirmed) {
    // A request whose dates have passed never ran: it is no past subscription.
    const open =
      !ended && !subscription.admin_rejected_at && !subscription.cancelled_at;
    return open ? "pending" : null;
  }
  if (endsBeforeItStarts(subscription)) return null;
  if (ended) return "past";
  return subscription.valid_from > today ? "coming" : "active";
}
