/**
 * The amount a day's harvest row asks for: each side's plan less its own free
 * stock, plus the office's correction, in full packaging units where the list
 * is rounded up.
 */
import { describe, expect, it } from "vitest";

import { expectedHarvest, harvestAmounts } from "../harvestAmounts";

/** A summary row with a plan and a free stock per side. */
const row = (
  shares: { planned?: number; stock?: number },
  orders: { planned?: number; stock?: number } = {},
  fields: Record<string, unknown> = {},
) => ({
  theoretical_harvest_amount: (shares.planned ?? 0) + (orders.planned ?? 0),
  theoretical_harvest_amount_share_content: shares.planned ?? 0,
  theoretical_harvest_amount_order_content: orders.planned ?? 0,
  theoretical_current_stock: (shares.stock ?? 0) + (orders.stock ?? 0),
  theoretical_current_stock_share_content: shares.stock ?? 0,
  theoretical_current_stock_order_content: orders.stock ?? 0,
  additional_theoretical_harvest_amount: 0,
  amount_per_pu: null,
  ...fields,
});

describe("expectedHarvest", () => {
  it("asks for the plan less what is left in stock", () => {
    expect(expectedHarvest(row({ planned: 100, stock: 20 }), false)).toBe(80);
  });

  it("doesn't let what one side has left over serve the other", () => {
    const both = row({ planned: 60, stock: 80 }, { planned: 20 });
    expect(expectedHarvest(both, false)).toBe(20);
    expect(harvestAmounts(both)._share_content.total).toBe(0);
  });

  it("adds the manual correction to what is left to harvest, never below 0", () => {
    const corrected = (amount: number) =>
      row({ planned: 100, stock: 20 }, {}, {
        additional_theoretical_harvest_amount: amount,
        additional_theoretical_harvest_amount_share_content: amount,
      });
    expect(expectedHarvest(corrected(-5), false)).toBe(75);
    expect(expectedHarvest(corrected(-90), false)).toBe(0);
  });

  it("is 0 where the stock covers the plan, and null where nothing is planned", () => {
    expect(expectedHarvest(row({ planned: 100, stock: 120 }), false)).toBe(0);
    expect(expectedHarvest(row({ stock: 120 }), false)).toBeNull();
  });

  it("expects a row planned by a correction alone", () => {
    const added = row({}, {}, { additional_theoretical_harvest_amount: 6 });
    expect(expectedHarvest(added, false)).toBe(6);
  });

  it("takes a negative stock for none", () => {
    expect(expectedHarvest(row({ planned: 100, stock: -20 }), false)).toBe(100);
  });
});

describe("expectedHarvest in full packaging units", () => {
  const perPu = { amount_per_pu: "15.000" };

  it("rounds up only where the list does and the row has an amount per PU", () => {
    const carrots = row({ planned: 100, stock: 20 }, {}, perPu);
    expect(expectedHarvest(carrots, true)).toBe(90);
    expect(expectedHarvest(carrots, false)).toBe(80);
    expect(expectedHarvest(row({ planned: 100, stock: 20 }), true)).toBe(80);
  });

  it("fills the last crate of each side separately", () => {
    // 16 take two crates and 14 one; together 30 would fit into two.
    expect(expectedHarvest(row({ planned: 16 }, { planned: 14 }, perPu), true)).toBe(45);
  });

  it("keeps a 0 at 0", () => {
    expect(expectedHarvest(row({ planned: 100, stock: 120 }, {}, perPu), true)).toBe(0);
  });
});
