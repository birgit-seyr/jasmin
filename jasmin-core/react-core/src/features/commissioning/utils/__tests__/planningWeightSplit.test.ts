import { describe, expect, it } from "vitest";

import {
  deliveryWeekNumbers,
  suggestPerShareAmounts,
  type VariationWeightCount,
} from "../planningWeightSplit";

// These fixtures MIRROR apps/commissioning/tests/tests_utils/test_forecast_distribution.py.
// The Python split takes a per-delivery forecast_amount; here that's
// targetTotal / numFilteredWeeks, so weeks=1 makes targetTotal == forecast_amount.
const smallAndMediumVariations = (
  countS: number,
  countM: number,
): VariationWeightCount[] => [
  { variationId: "S", targetWeight: 1, subscriberCount: countS },
  { variationId: "M", targetWeight: 2, subscriberCount: countM },
];

describe("suggestPerShareAmounts", () => {
  it("scales each size with its weight (mirror: {S:5.0, M:10.0})", () => {
    const r = suggestPerShareAmounts(100, 1, smallAndMediumVariations(10, 5));
    expect(r.amountsByVariation).toEqual({ S: 5, M: 10 });
    expect(r.amountsByVariation.S! * 2).toBe(r.amountsByVariation.M);
  });

  it("hands out the whole total when it divides cleanly", () => {
    const r = suggestPerShareAmounts(100, 1, smallAndMediumVariations(10, 5));
    // Σ count × amount = 10×5 + 5×10 = 100
    expect(r.actualTotal).toBe(100);
  });

  it("gives the rest of the rounding to the size that lost most (mirror: {S:3.3, M:6.7})", () => {
    // Floored 3.3 and 6.6 leave 1.0; M lost more and its ten shares get a tenth.
    const r = suggestPerShareAmounts(100, 1, smallAndMediumVariations(10, 10));
    expect(r.amountsByVariation).toEqual({ S: 3.3, M: 6.7 });
    expect(r.actualTotal).toBe(100);
  });

  it("leaves a rest too small for every share of a size (mirror: lettuce 450)", () => {
    const r = suggestPerShareAmounts(
      450,
      1,
      [
        { variationId: "small", targetWeight: 2.5, subscriberCount: 100 },
        { variationId: "large", targetWeight: 5, subscriberCount: 100 },
      ],
      { floorStep: 1 },
    );
    expect(r.amountsByVariation).toEqual({ small: 1, large: 3 });
    expect(r.actualTotal).toBe(400);
  });

  it("gives the rest to the heavier size on a tie (mirror: pumpkins 6)", () => {
    const r = suggestPerShareAmounts(
      6,
      1,
      [
        { variationId: "small", targetWeight: 1, subscriberCount: 1 },
        { variationId: "large", targetWeight: 3, subscriberCount: 1 },
      ],
      { floorStep: 1 },
    );
    expect(r.amountsByVariation).toEqual({ small: 1, large: 5 });
  });

  it("gives nothing more to a size the rounding left whole (mirror: step 2)", () => {
    const r = suggestPerShareAmounts(100, 1, smallAndMediumVariations(10, 5), {
      floorStep: 2,
    });
    expect(r.amountsByVariation).toEqual({ S: 4, M: 10 });
  });

  it("never over-allocates (floored total ≤ target)", () => {
    const r = suggestPerShareAmounts(100, 1, smallAndMediumVariations(10, 10));
    expect(r.actualTotal).toBeLessThanOrEqual(100);
  });

  it("divides the total across the weeks (2 weeks halves per-share vs 1 week)", () => {
    const oneWeek = suggestPerShareAmounts(100, 1, smallAndMediumVariations(10, 5));
    const twoWeeks = suggestPerShareAmounts(200, 2, smallAndMediumVariations(10, 5));
    // 200 over 2 weeks == 100 per delivery == the one-week/100 case
    expect(twoWeeks.amountsByVariation).toEqual(oneWeek.amountsByVariation);
    expect(twoWeeks.actualTotal).toBe(200);
  });

  it("counts a size only for the weeks it runs in", () => {
    // A size replaced after three of the four weeks, and the one replacing it.
    const r = suggestPerShareAmounts(300, 4, [
      { variationId: "M_OLD", targetWeight: 2, subscriberCount: 10, weeks: 3 },
      { variationId: "M_NEW", targetWeight: 2, subscriberCount: 10, weeks: 1 },
    ]);
    // 10 × 7.5 × 3 + 10 × 7.5 × 1 = 300
    expect(r.amountsByVariation).toEqual({ M_OLD: 7.5, M_NEW: 7.5 });
    expect(r.actualTotal).toBe(300);
  });

  it("suggests nothing for a size that runs in none of the weeks", () => {
    const r = suggestPerShareAmounts(100, 1, [
      ...smallAndMediumVariations(10, 5),
      { variationId: "ENDED", targetWeight: 2, subscriberCount: 4, weeks: 0 },
    ]);
    expect(r.amountsByVariation).toEqual({ S: 5, M: 10 });
  });

  it("skips a size with missing target weight", () => {
    const r = suggestPerShareAmounts(100, 1, [
      ...smallAndMediumVariations(10, 5),
      { variationId: "NO_WEIGHT", targetWeight: null, subscriberCount: 3 },
    ]);
    expect(r.amountsByVariation).toEqual({ S: 5, M: 10 });
    expect("NO_WEIGHT" in r.amountsByVariation).toBe(false);
  });

  it("skips non-positive weights", () => {
    const r = suggestPerShareAmounts(100, 1, [
      { variationId: "S", targetWeight: 1, subscriberCount: 10 },
      { variationId: "ZERO", targetWeight: 0, subscriberCount: 5 },
      { variationId: "NEG", targetWeight: -2, subscriberCount: 5 },
    ]);
    expect(Object.keys(r.amountsByVariation)).toEqual(["S"]);
  });

  it("is not distributable with zero subscribers", () => {
    const r = suggestPerShareAmounts(100, 1, smallAndMediumVariations(0, 0));
    expect(r.distributable).toBe(false);
    expect(r.amountsByVariation).toEqual({});
  });

  it("is not distributable with no target, zero or negative weeks", () => {
    expect(suggestPerShareAmounts(0, 1, smallAndMediumVariations(10, 5)).distributable).toBe(false);
    expect(suggestPerShareAmounts(100, 0, smallAndMediumVariations(10, 5)).distributable).toBe(false);
    expect(suggestPerShareAmounts(-5, 1, smallAndMediumVariations(10, 5)).distributable).toBe(false);
  });

  it("comes in whole units for a step of 1 (mirror: lettuce 500)", () => {
    // 500 heads over 100 small (2.5 kg) and 100 large (5 kg) shares: exactly
    // 1.67 and 3.33; whole heads give 1 and 3, and the 100 left over give each
    // small share one more.
    const r = suggestPerShareAmounts(
      500,
      1,
      [
        { variationId: "small", targetWeight: 2.5, subscriberCount: 100 },
        { variationId: "large", targetWeight: 5, subscriberCount: 100 },
      ],
      { floorStep: 1 },
    );
    expect(r.amountsByVariation).toEqual({ small: 2, large: 3 });
    expect(r.actualTotal).toBe(500);
  });

  it("caps an amount over 99.999 to 99.99 (mirror: forecast 200 over 1 share)", () => {
    const r = suggestPerShareAmounts(200, 1, [
      { variationId: "S", targetWeight: 1, subscriberCount: 1 },
    ]);
    expect(r.amountsByVariation.S).toBe(99.99);
  });

  it("keeps an amount that fits the column in finer steps (mirror: 99.95 in 0.05 steps)", () => {
    const r = suggestPerShareAmounts(
      99.95,
      1,
      [{ variationId: "S", targetWeight: 1, subscriberCount: 1 }],
      { floorStep: 0.05 },
    );
    expect(r.amountsByVariation.S).toBe(99.95);
  });

  it("avoids float-noise off-by-a-tenth (0.4, not a naive-floored 0.3)", () => {
    // total 2, count 5 → amount = 2/5 = 0.4 exactly, but 1.2 × (2/6) evaluates
    // to 0.39999999999999997 in float. Naive `Math.floor(v/0.1)*0.1` would give
    // 0.3; the toFixed-guarded floor must give 0.4.
    const r = suggestPerShareAmounts(2, 1, [
      { variationId: "X", targetWeight: 1.2, subscriberCount: 5 },
    ]);
    expect(r.amountsByVariation.X).toBe(0.4);
  });
});

describe("deliveryWeekNumbers", () => {
  it("counts an inclusive range", () => {
    expect(deliveryWeekNumbers(10, 12)).toHaveLength(3); // 10, 11, 12
  });

  it("only odd weeks", () => {
    expect(deliveryWeekNumbers(10, 15, { onlyOdd: true })).toHaveLength(3); // 11,13,15
  });

  it("only even weeks", () => {
    expect(deliveryWeekNumbers(10, 15, { onlyEven: true })).toHaveLength(3); // 10,12,14
  });

  it("every third week from the start", () => {
    expect(deliveryWeekNumbers(10, 20, { onlyEveryThree: true })).toHaveLength(4); // 10,13,16,19
  });

  it("returns 0 for an inverted or invalid range", () => {
    expect(deliveryWeekNumbers(20, 10)).toHaveLength(0);
    expect(deliveryWeekNumbers(null, 10)).toHaveLength(0);
    expect(deliveryWeekNumbers(10, undefined)).toHaveLength(0);
  });
});
