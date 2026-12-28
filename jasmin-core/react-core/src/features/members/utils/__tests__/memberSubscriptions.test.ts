import { describe, expect, it } from "vitest";
import type { Subscription } from "@shared/api/generated/models";
import { bucketSubscriptions } from "../memberSubscriptions";

const TODAY = "2026-04-06";

function subscription(fields: Partial<Subscription>): Subscription {
  return {
    id: "s",
    admin_confirmed: true,
    valid_from: "2026-01-05",
    valid_until: "2026-12-27",
    admin_rejected_at: null,
    cancelled_at: null,
    cancelled_effective_at: null,
    ...fields,
  } as Subscription;
}

const bucketOf = (fields: Partial<Subscription>) => {
  const buckets = bucketSubscriptions([subscription(fields)], TODAY);
  return (Object.keys(buckets) as (keyof typeof buckets)[]).filter(
    (name) => buckets[name].length > 0,
  );
};

describe("bucketSubscriptions", () => {
  it("sorts confirmed subscriptions by their term", () => {
    expect(bucketOf({})).toEqual(["active"]);
    expect(bucketOf({ valid_from: "2026-05-04" })).toEqual(["coming"]);
    expect(
      bucketOf({ valid_from: "2025-01-06", valid_until: "2025-12-28" }),
    ).toEqual(["past"]);
    expect(bucketOf({ valid_until: null })).toEqual(["active"]);
  });

  it("ends a subscription on its cancellation date when that comes first", () => {
    const ended = {
      cancelled_at: "2026-01-20T10:00:00Z",
      cancelled_effective_at: "2026-01-31",
    };

    expect(bucketOf(ended)).toEqual(["past"]);
    expect(bucketOf({ ...ended, valid_until: null })).toEqual(["past"]);
  });

  it("leaves out a subscription that was ended before its first day", () => {
    const withdrawn = {
      valid_from: "2027-04-05",
      valid_until: "2028-04-02",
      cancelled_at: "2026-01-20T10:00:00Z",
      cancelled_effective_at: "2027-01-31",
    };

    expect(bucketOf(withdrawn)).toEqual([]);
    // Also once its dates have passed.
    expect(
      bucketSubscriptions([subscription(withdrawn)], "2028-05-01").past,
    ).toEqual([]);
  });

  it("shows a request that isn't decided as pending, and never as past", () => {
    const request = { admin_confirmed: false };

    expect(bucketOf(request)).toEqual(["pending"]);
    expect(
      bucketOf({ ...request, admin_rejected_at: "2026-02-01T10:00:00Z" }),
    ).toEqual([]);
    expect(
      bucketOf({ ...request, cancelled_at: "2026-02-01T10:00:00Z" }),
    ).toEqual([]);
    expect(
      bucketOf({
        ...request,
        valid_from: "2025-01-06",
        valid_until: "2025-12-28",
      }),
    ).toEqual([]);
  });
});
