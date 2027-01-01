import { UnitEnum } from "@shared/api/generated/models";

/** The tenant-locale number formatter returned by `useNumberFormat` — passed
 *  in so these stay plain (non-hook) utils importable from anywhere. */
type NumberFormatter = (value: number, decimals: number) => string;

/**
 * Display precision for a produce amount by its unit: KG (and a missing unit)
 * render at 2 decimals, every other unit (PCS / BUNCH / L / G) at 1. The
 * missing-unit → 2dp fallback is deliberate.
 */
export const decimalsForUnit = (unit: string | null | undefined): number =>
  unit && unit !== UnitEnum.KG ? 1 : 2;

/**
 * Format a produce amount at its unit's display precision (see
 * {@link decimalsForUnit}).
 */
export const formatAmountForUnit = (
  value: number,
  unit: string | null | undefined,
  format: NumberFormatter,
): string => format(value, decimalsForUnit(unit));

/**
 * An amount per share at its unit's display precision, with one decimal more
 * where that one isn't zero: 15 g read 0,015 and a pound 0,50, a quarter of a
 * cabbage 0,25 and a half 0,5.
 */
export const formatShareAmount = (
  value: number,
  unit: string | null | undefined,
  format: NumberFormatter,
): string => {
  const decimals = decimalsForUnit(unit);
  const needsOneMore = Math.round(value * 10 ** (decimals + 1)) % 10 !== 0;
  return format(value, needsOneMore ? decimals + 1 : decimals);
};

/**
 * A produce amount as a matrix cell shows it: blank for none — null, empty,
 * zero or not a number — and otherwise as `formatAmount` writes it, by default
 * at its unit's display precision.
 */
export const amountCellText = (
  value: unknown,
  unit: string | null | undefined,
  format: NumberFormatter,
  formatAmount = formatAmountForUnit,
): string => {
  const amount = Number(value);
  return value == null || value === "" || !Number.isFinite(amount) || amount === 0
    ? ""
    : formatAmount(amount, unit, format);
};

/**
 * Build a numeric table-cell renderer that blanks null / empty / non-finite
 * values and otherwise formats via `format` at the given precision. Use it
 * instead of an inline `value ? format(Number(value), N) : ""` cell body.
 */
export const renderNumber =
  (format: NumberFormatter, decimals: number) =>
  (value: unknown): string => {
    if (value == null || value === "" || !Number.isFinite(Number(value)))
      return "";
    return format(Number(value), decimals);
  };

/**
 * A produce amount as members read it on the station notice: less than a
 * kilogram in grams, and without trailing zeros — "500 g", "1,5 kg", "2".
 * Returns the number in the tenant's format and the unit it is in now.
 */
export const formatMemberAmount = (
  value: number,
  unit: string | null | undefined,
  format: NumberFormatter,
): { amount: string; unit: string | null } => {
  const inGrams = unit === UnitEnum.KG && value < 1;
  const shown = inGrams ? Math.round(value * 1000) : value;
  const shownUnit = inGrams ? UnitEnum.G : (unit ?? null);
  const maxDecimals = decimalsForUnit(shownUnit);
  const rounded = (decimals: number) =>
    Math.round(shown * 10 ** decimals) / 10 ** decimals;
  let decimals = maxDecimals;
  while (decimals > 0 && rounded(decimals - 1) === rounded(maxDecimals)) {
    decimals -= 1;
  }
  return { amount: format(shown, decimals), unit: shownUnit };
};

/**
 * How many packaging units an amount fills: one decimal, or two where the second
 * one counts, so 1.25 does not read as 1.3.
 */
export const formatPuCount = (count: number, format: NumberFormatter): string => {
  const tenths = Math.round(count * 100) / 10;
  return format(count, Number.isInteger(tenths) ? 1 : 2);
};

/**
 * Trims the binary floating-point noise off a sum, product or quotient of decimal
 * amounts, so 2.1 / 0.3 (7.000000000000001) counts as 7 full PUs rather than 8,
 * and 3 PUs of 0.1 make 0.3 rather than 0.30000000000000004.
 */
export const withoutFloatNoise = (value: number): number =>
  Number(value.toFixed(6));

/** The full packaging units an amount fills, the last one partly. */
export const fullPuCount = (total: number, amountPerPu: number): number =>
  Math.ceil(withoutFloatNoise(total / amountPerPu));
