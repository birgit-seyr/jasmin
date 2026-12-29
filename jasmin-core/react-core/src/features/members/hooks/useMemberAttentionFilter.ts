import { useCallback, useEffect, useMemo } from "react";
import { useSearchParams } from "react-router";

import type { MemberRecord } from "@features/members/pages/types";

/** What the members list's "needs attention" chips filter by. */
export type MemberAttention = "members" | "coop" | "consent";

// The rows each chip keeps: members awaiting the office's confirmation,
// members with coop shares awaiting confirmation, and members who withdrew a
// consent the office hasn't reviewed yet.
const NEEDS_ATTENTION: Record<
  MemberAttention,
  (record: MemberRecord) => boolean
> = {
  members: (record) => !record.admin_confirmed && !record.admin_rejected_at,
  coop: (record) => Number(record.coop_shares_pending_count ?? 0) > 0,
  consent: (record) => Boolean(record.consent_withdrawn_at),
};

/**
 * The "needs attention" quick filter of the members list. Filters the loaded
 * rows client-side; toggling the active chip again restores the full list.
 *
 * The chosen chip is the page's ``attention`` URL parameter, so a link opens
 * the list on a chip and a reload keeps it; anything but a chip's name means
 * the full list.
 *
 * A chip without a member to show is not drawn, so its filter doesn't apply
 * either: the list would be empty with nothing to click to get it back. Once
 * the list is loaded, such a choice is dropped from the address, so it doesn't
 * narrow the list again by itself when a matching member turns up later.
 * Cached rows shown while their refetch runs are not the loaded list yet: a
 * chip they have no member for may have one in the answer.
 */
export function useMemberAttentionFilter(
  data: MemberRecord[],
  list: { isSuccess: boolean; isFetching: boolean },
) {
  const loaded = list.isSuccess && !list.isFetching;
  const [searchParams, setSearchParams] = useSearchParams();
  const asked = searchParams.get("attention");
  const chosen =
    asked && Object.keys(NEEDS_ATTENTION).includes(asked)
      ? (asked as MemberAttention)
      : null;
  const counts = useMemo(
    () => ({
      members: data.filter(NEEDS_ATTENTION.members).length,
      coop: data.filter(NEEDS_ATTENTION.coop).length,
      consent: data.filter(NEEDS_ATTENTION.consent).length,
    }),
    [data],
  );
  const attention = chosen && counts[chosen] > 0 ? chosen : null;
  const rows = useMemo(
    () => (attention ? data.filter(NEEDS_ATTENTION[attention]) : data),
    [data, attention],
  );
  const choose = useCallback(
    (chip: MemberAttention | null) =>
      setSearchParams(
        (params) => {
          if (chip) params.set("attention", chip);
          else params.delete("attention");
          return params;
        },
        { replace: true },
      ),
    [setSearchParams],
  );
  const toggle = useCallback(
    (chip: MemberAttention) => choose(chip === chosen ? null : chip),
    [choose, chosen],
  );
  const chosenIsEmpty = loaded && chosen !== null && counts[chosen] === 0;
  useEffect(() => {
    if (chosenIsEmpty) choose(null);
  }, [chosenIsEmpty, choose]);
  return { attention, counts, rows, toggle };
}
