/**
 * The members list's "needs attention" filter counts and keeps the members
 * awaiting confirmation, those with coop shares awaiting confirmation, and
 * those who withdrew a consent the office hasn't reviewed. The chosen chip is
 * the page's ``attention`` URL parameter, which a link can set.
 */
import type { ReactNode } from "react";
import { act, renderHook } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router";
import { describe, expect, it } from "vitest";

import type { MemberRecord } from "@features/members/pages/types";

import { useMemberAttentionFilter } from "../useMemberAttentionFilter";

const ROWS: MemberRecord[] = [
  { key: "a", id: "a", admin_confirmed: true },
  {
    key: "b",
    id: "b",
    admin_confirmed: true,
    consent_withdrawn_at: "2026-09-30T10:00:00Z",
  },
  { key: "c", id: "c", admin_confirmed: false, coop_shares_pending_count: 1 },
];

const ALL_CONFIRMED = ROWS.map((row) => ({ ...row, admin_confirmed: true }));

interface FilterProps {
  data: MemberRecord[];
  loaded: boolean;
}

function renderFilter(
  url = "/members/members",
  initialProps: FilterProps = { data: ROWS, loaded: true },
) {
  return renderHook(
    ({ data, loaded }: FilterProps) => ({
      // A list still fetching counts as not loaded, whatever rows it shows.
      ...useMemberAttentionFilter(data, {
        isSuccess: true,
        isFetching: !loaded,
      }),
      search: useLocation().search,
    }),
    {
      initialProps,
      wrapper: ({ children }: { children: ReactNode }) => (
        <MemoryRouter initialEntries={[url]}>{children}</MemoryRouter>
      ),
    },
  );
}

describe("useMemberAttentionFilter", () => {
  it("counts each kind of attention", () => {
    const { result } = renderFilter();

    expect(result.current.counts).toEqual({ members: 1, coop: 1, consent: 1 });
    expect(result.current.rows).toHaveLength(3);
  });

  it("keeps the members who withdrew a consent, and toggles back", () => {
    const { result } = renderFilter();

    act(() => result.current.toggle("consent"));
    expect(result.current.rows.map((row) => row.id)).toEqual(["b"]);
    expect(result.current.search).toBe("?attention=consent");

    act(() => result.current.toggle("consent"));
    expect(result.current.rows).toHaveLength(3);
    expect(result.current.search).toBe("");
  });

  it("starts on the chip a link asked for, and toggles back to the full list", () => {
    const { result } = renderFilter("/members/members?attention=members");

    expect(result.current.attention).toBe("members");
    expect(result.current.rows.map((row) => row.id)).toEqual(["c"]);

    act(() => result.current.toggle("members"));
    expect(result.current.rows).toHaveLength(3);
    expect(result.current.search).toBe("");
  });

  it("moves from one chip to another and keeps the other parameters", () => {
    const { result } = renderFilter("/members/members?attention=members&x=1");

    act(() => result.current.toggle("consent"));

    expect(result.current.attention).toBe("consent");
    expect(result.current.search).toBe("?attention=consent&x=1");
  });

  it("keeps the link's chip while the list is still loading", () => {
    const { result, rerender } = renderFilter(
      "/members/members?attention=members",
      { data: [], loaded: false },
    );
    expect(result.current.search).toBe("?attention=members");

    rerender({ data: ROWS, loaded: true });

    expect(result.current.attention).toBe("members");
    expect(result.current.rows.map((row) => row.id)).toEqual(["c"]);
  });

  it("keeps the link's chip over stale rows without a match until the fresh ones arrive", () => {
    const { result, rerender } = renderFilter(
      "/members/members?attention=members",
      { data: ALL_CONFIRMED, loaded: false },
    );
    expect(result.current.attention).toBeNull();
    expect(result.current.search).toBe("?attention=members");

    rerender({ data: ROWS, loaded: true });

    expect(result.current.attention).toBe("members");
    expect(result.current.rows.map((row) => row.id)).toEqual(["c"]);
    expect(result.current.search).toBe("?attention=members");
  });

  it("forgets a chip that has no member left, also when one turns up later", () => {
    const { result, rerender } = renderFilter(
      "/members/members?attention=members",
    );
    expect(result.current.rows.map((row) => row.id)).toEqual(["c"]);

    rerender({ data: ALL_CONFIRMED, loaded: true });
    expect(result.current.attention).toBeNull();
    expect(result.current.rows).toHaveLength(3);
    expect(result.current.search).toBe("");

    rerender({ data: ROWS, loaded: true });
    expect(result.current.attention).toBeNull();
    expect(result.current.rows).toHaveLength(3);
  });

  it.each(["", "toString", "everyone"])(
    "starts on the full list for the unknown chip %j",
    (asked) => {
      const { result } = renderFilter(`/members/members?attention=${asked}`);

      expect(result.current.attention).toBeNull();
      expect(result.current.rows).toHaveLength(3);
    },
  );
});
