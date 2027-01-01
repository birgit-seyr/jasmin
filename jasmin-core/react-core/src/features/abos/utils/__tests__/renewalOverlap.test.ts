/**
 * ``findRenewalOverlaps`` names, for a renewal draft, the subscription the
 * member already has for the time after the renewed term. Two subscriptions of
 * a share type that are each renewed are no duplicate.
 */
import { describe, expect, it } from "vitest";
import type { SubscriptionRecord } from "@features/abos/pages/types";
import { findRenewalOverlaps } from "../renewalOverlap";

function row(overrides: Partial<SubscriptionRecord>): SubscriptionRecord {
  return {
    key: String(overrides.id),
    member: "m-1",
    share_type_id: "vegetables",
    valid_from: "2027-01-04",
    valid_until: "2028-01-02",
    admin_confirmed: true,
    admin_rejected_at: null,
    cancelled_at: null,
    previous_subscription: null,
    ...overrides,
  };
}

const OLD = row({ id: "old", valid_from: "2026-01-05", valid_until: "2027-01-03" });
const DRAFT = row({ id: "draft", previous_subscription: "old", admin_confirmed: false });
const OTHER = row({ id: "other" });

const overlapIds = (rows: SubscriptionRecord[]) =>
  [...findRenewalOverlaps(rows)].map(([draft, other]) => [draft, other.id]);

describe("findRenewalOverlaps", () => {
  it("finds the subscription that already follows the renewed term", () => {
    expect(overlapIds([DRAFT, OTHER, OLD])).toEqual([["draft", "other"]]);
  });

  it("counts an unconfirmed one as well", () => {
    expect(overlapIds([OLD, DRAFT, row({ id: "other", admin_confirmed: false })])).toEqual([
      ["draft", "other"],
    ]);
  });

  describe("after a term that ends early", () => {
    const ended = {
      ...OLD,
      cancelled_at: "2026-04-01T10:00:00Z",
      cancelled_effective_at: "2026-06-28",
    };

    it.each([
      ["still running when the draft starts", "2027-01-10", [["draft", "other"]]],
      ["over before the draft starts", "2027-01-03", []],
    ])("looks from the day after it, at one %s", (_case, valid_until, overlaps) => {
      const other = row({ id: "other", valid_from: "2026-06-29", valid_until });

      expect(overlapIds([ended, DRAFT, other])).toEqual(overlaps);
    });

    it("names the longer of two that start together, in either order", () => {
      const short = row({ id: "short", valid_from: "2026-06-29", valid_until: "2026-07-26" });
      const long = row({ id: "long", valid_from: "2026-06-29", valid_until: "2027-06-27" });

      expect(overlapIds([ended, DRAFT, short, long])).toEqual([["draft", "long"]]);
      expect(overlapIds([ended, DRAFT, long, short])).toEqual([["draft", "long"]]);
    });
  });

  it.each([
    ["another member's", { member: "m-2" }],
    ["of another share type", { share_type_id: "bread" }],
    ["starting later", { valid_from: "2027-01-11" }],
    ["rejected", { admin_confirmed: false, admin_rejected_at: "2026-12-01T10:00:00Z" }],
    ["a cancelled draft", { admin_confirmed: false, cancelled_at: "2026-12-01T10:00:00Z" }],
    ["the renewal of a second subscription", { previous_subscription: "old-2" }],
  ])("leaves out one that is %s", (_case, overrides) => {
    expect(overlapIds([OLD, DRAFT, row({ id: "other", ...overrides })])).toEqual([]);
  });

  it.each([
    ["confirmed", { admin_confirmed: true }],
    ["rejected", { admin_rejected_at: "2026-12-01T10:00:00Z" }],
    ["cancelled", { cancelled_at: "2026-12-01T10:00:00Z" }],
  ])("says nothing about a renewal already %s", (_case, overrides) => {
    expect(overlapIds([OLD, { ...DRAFT, ...overrides }, OTHER])).toEqual([]);
  });

  it("says nothing about a renewal whose previous term isn't in the list", () => {
    expect(overlapIds([DRAFT, OTHER])).toEqual([]);
  });
});
