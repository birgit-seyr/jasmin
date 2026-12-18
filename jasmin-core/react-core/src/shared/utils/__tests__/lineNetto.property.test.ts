import * as fc from "fast-check";
import { describe, expect, it } from "vitest";

import { computeLineNetto, roundHalfUp } from "../lineNetto";

// The reference works in integers, so it is exact where the helpers compute in
// binary floats: amount in thousandths, price in cents, rabatt in hundredths of
// a percent — the precision the backend stores and sends them with.

/** A scaled integer as the canonical decimal string the API sends. */
function decimalString(scaled: bigint, places: number): string {
  const negative = scaled < 0n;
  const digits = (negative ? -scaled : scaled).toString().padStart(places + 1, "0");
  const whole = digits.slice(0, digits.length - places);
  const fraction = digits.slice(digits.length - places);
  return `${negative ? "-" : ""}${whole}.${fraction}`;
}

/** `numerator / denominator` rounded to an integer, halves away from zero —
 * Decimal's ROUND_HALF_UP. */
function divideHalfUp(numerator: bigint, denominator: bigint): bigint {
  const magnitude = numerator < 0n ? -numerator : numerator;
  const rounded = (magnitude * 2n + denominator) / (2n * denominator);
  return numerator < 0n ? -rounded : rounded;
}

/** The backend's `_calc_line_netto`, in cents. */
function referenceLineNettoCents(
  amountThousandths: bigint,
  priceCents: bigint,
  rabattHundredths: bigint,
): bigint {
  // thousandths × cents × (10000 - rabatt) is in units of 1e-9 €; 1e7 of them
  // make a cent.
  return divideHalfUp(
    amountThousandths * priceCents * (10_000n - rabattHundredths),
    10_000_000n,
  );
}

/** A negative line that rounds to nothing is -0 here and Decimal("-0.00") on
 * the backend; both are zero, which `toBe` alone would tell apart. */
function expectCents(actual: number, expectedCents: bigint) {
  expect(actual === 0 ? 0 : actual).toBe(Number(decimalString(expectedCents, 2)));
}

const RUNS = { numRuns: 1000 };

// Amount and price as the model fields hold them — amount DecimalField(7, 3),
// negative on a cancellation, price DecimalField(5, 2) — so lines reach
// 10 million €. 76.1 × 968.55 = 73,706.655 is the tie a fixed float tolerance
// rounded a cent low.
const MAX_LINE_EUROS = 10_000_000;
const priceCents = fc.integer({ min: 0, max: 99_999 });
const rabattHundredths = fc.integer({ min: 0, max: 10_000 });
const line = priceCents.chain((price) => {
  const maxAmount = Math.min(
    9_999_999,
    price === 0 ? 9_999_999 : Math.floor((MAX_LINE_EUROS * 100_000) / price),
  );
  return fc.tuple(
    fc.integer({ min: -maxAmount, max: maxAmount }),
    fc.constant(price),
  );
});

describe("computeLineNetto against an exact reference", () => {
  it("matches the backend's ROUND_HALF_UP cent for every line", async () => {
    await fc.assert(
      fc.property(line, rabattHundredths, ([amount, price], rabatt) => {
        const actual = computeLineNetto({
          amount: decimalString(BigInt(amount), 3),
          price_per_unit: decimalString(BigInt(price), 2),
          rabatt: decimalString(BigInt(rabatt), 2),
        });
        expectCents(
          actual,
          referenceLineNettoCents(BigInt(amount), BigInt(price), BigInt(rabatt)),
        );
      }),
      RUNS,
    );
  });

  it("matches it on lines that land exactly on a half cent", async () => {
    // Random inputs rarely hit a tie, which is where a float rounder goes
    // wrong. Rounding an amount of the generated line to whole tenths, made
    // odd, and its price to an odd multiple of five cents always does:
    // 0.3 × 0.05 = 0.015.
    await fc.assert(
      fc.property(line, ([amount, price]) => {
        const tenths = BigInt(Math.trunc(amount / 100) | 1);
        const tiePrice = BigInt(Math.max(5, Math.trunc(price / 10) * 10 - 5));
        const actual = computeLineNetto({
          amount: decimalString(tenths * 100n, 3),
          price_per_unit: decimalString(tiePrice, 2),
        });
        expectCents(actual, referenceLineNettoCents(tenths * 100n, tiePrice, 0n));
      }),
      RUNS,
    );
  });
});

describe("roundHalfUp against an exact reference", () => {
  it("rounds every three-decimal value to the cent the backend would", async () => {
    await fc.assert(
      fc.property(
        fc.integer({ min: -MAX_LINE_EUROS * 1000, max: MAX_LINE_EUROS * 1000 }),
        (thousandths) => {
          const actual = roundHalfUp(Number(decimalString(BigInt(thousandths), 3)));
          expectCents(actual, divideHalfUp(BigInt(thousandths), 10n));
        },
      ),
      RUNS,
    );
  });

  it("leaves a value that is already whole cents unchanged", async () => {
    await fc.assert(
      fc.property(
        fc.integer({ min: -MAX_LINE_EUROS * 100, max: MAX_LINE_EUROS * 100 }),
        (cents) => {
          const value = Number(decimalString(BigInt(cents), 2));
          expect(roundHalfUp(value)).toBe(value);
        },
      ),
      RUNS,
    );
  });
});
