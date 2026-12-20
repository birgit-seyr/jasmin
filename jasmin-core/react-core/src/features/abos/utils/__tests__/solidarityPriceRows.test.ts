import { describe, expect, it } from "vitest";

import type { ShareTypeVariation } from "@shared/api/generated/models";
import { buildSolidarityPriceRows, paidPricesByVariation } from "../solidarityPriceRows";

const subscription = (overrides: Record<string, unknown>) =>
  ({
    admin_confirmed: true,
    is_trial: false,
    on_waiting_list: false,
    valid_from: "2026-03-02",
    price_per_delivery: "20.00",
    share_type_variation: "v-1",
    ...overrides,
  }) as Parameters<typeof paidPricesByVariation>[0][number];

describe("paidPricesByVariation", () => {
  it("counts only confirmed subscriptions that are no trial and not waiting", () => {
    const prices = paidPricesByVariation(
      [
        subscription({ price_per_delivery: "24.00" }),
        subscription({ admin_confirmed: false, price_per_delivery: "30.00" }),
        subscription({ is_trial: true, price_per_delivery: "10.00" }),
        subscription({ on_waiting_list: true, price_per_delivery: "40.00" }),
        subscription({ share_type_variation: "v-2", price_per_delivery: "18.00" }),
      ],
      null,
    );

    expect(prices).toEqual(
      new Map([
        ["v-1", [24]],
        ["v-2", [18]],
      ]),
    );
  });

  it("counts the subscriptions started in the range, both ends included", () => {
    const prices = paidPricesByVariation(
      [
        subscription({ valid_from: "2025-12-29", price_per_delivery: "1.00" }),
        subscription({ valid_from: "2026-01-01", price_per_delivery: "2.00" }),
        subscription({ valid_from: "2026-12-31", price_per_delivery: "3.00" }),
        subscription({ valid_from: "2027-01-04", price_per_delivery: "4.00" }),
        subscription({ valid_from: null, price_per_delivery: "5.00" }),
      ],
      ["2026-01-01", "2026-12-31"],
    );

    expect(prices).toEqual(new Map([["v-1", [2, 3]]]));
  });
});

const variation = (
  id: string,
  validFrom: string,
  validUntil: string | null = null,
): ShareTypeVariation =>
  ({ id, size: "M", valid_from: validFrom, valid_until: validUntil }) as ShareTypeVariation;

// Every size's reference price is 20.00 until 2026-06-28 and 22.00 from then.
const referencePriceOn = (_: ShareTypeVariation, date: string | null) =>
  date && date <= "2026-06-28" ? "20.00" : "22.00";

const build = (variations: ShareTypeVariation[], range: [string, string] | null) =>
  buildSolidarityPriceRows(variations, {
    range,
    paidPricesByVariation: new Map([["v-old", [18, 24]]]),
    referencePriceOn,
    nameOf: (each) => String(each.id),
  });

describe("buildSolidarityPriceRows", () => {
  it("lists the sizes running in the range, at their price on their last day in it", () => {
    const rows = build(
      [
        variation("v-ended", "2025-01-06", "2025-12-28"),
        variation("v-old", "2025-01-06", "2026-06-28"),
        variation("v-new", "2026-06-29"),
        variation("v-later", "2027-01-04"),
      ],
      ["2026-01-01", "2026-12-31"],
    );

    expect(rows).toEqual([
      { id: "v-old", name: "v-old", reference: 20, avg: 21, count: 2 },
      { id: "v-new", name: "v-new", reference: 22, avg: null, count: 0 },
    ]);
  });

  it("lists every size at today's price without a range", () => {
    const rows = build([variation("v-ended", "2025-01-06", "2025-12-28")], null);

    expect(rows).toEqual([{ id: "v-ended", name: "v-ended", reference: 22, avg: null, count: 0 }]);
  });
});
