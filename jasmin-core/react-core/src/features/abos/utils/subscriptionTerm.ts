interface TermDates {
  valid_from?: string | null;
  valid_until?: string | null;
  cancelled_effective_at?: string | null;
}

/**
 * The last day a subscription runs, as an API date: its `valid_until`, pulled
 * back to `cancelled_effective_at` when that comes first; `null` is open-ended.
 * A member's exit ends a subscription through `cancelled_effective_at` alone,
 * so `valid_until` by itself overstates such a term.
 */
export function subscriptionTermEnd(subscription: TermDates): string | null {
  const { valid_until: until, cancelled_effective_at: cancelled } = subscription;
  if (!until) return cancelled ?? null;
  if (!cancelled) return until;
  return cancelled < until ? cancelled : until;
}

/** Whether the subscription was ended before its first day, so it never runs. */
export function endsBeforeItStarts(subscription: TermDates): boolean {
  const end = subscriptionTermEnd(subscription);
  return !!end && !!subscription.valid_from && end < subscription.valid_from;
}
