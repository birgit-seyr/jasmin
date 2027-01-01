/**
 * What a day's harvest row asks to be harvested. The harvest list, its printed
 * sheet, the confirmation on the phone and the harvest documentation all take
 * their amounts from here, so a harvest recorded as expected is the amount the
 * list asked for.
 */
import { fullPuCount, withoutFloatNoise } from "@shared/utils/amountFormat";

/**
 * The suffixes of a row's amounts: for the shares, for the resellers, and both
 * together. The total comes last, as it adds up the other two.
 */
export const HARVEST_AMOUNT_SUFFIXES = [
  "_share_content",
  "_order_content",
  "",
] as const;

type PerSuffix<T> = Record<(typeof HARVEST_AMOUNT_SUFFIXES)[number], T>;

interface HarvestAmounts {
  stillInStock: number;
  /** The need less the stock. */
  toHarvest: number;
  /** `toHarvest` with the office's correction. */
  total: number;
}

/** An amount as a number, 0 for none. */
export function parseNumber(value: unknown): number {
  const num = parseFloat(value as string);
  return isNaN(num) ? 0 : num;
}

/** A row's amounts per side and in total, none of them below 0. */
export function harvestAmounts(
  row: Record<string, unknown>,
): PerSuffix<HarvestAmounts> {
  const amounts = {} as PerSuffix<HarvestAmounts>;
  // What the stock of one side leaves over doesn't serve the other, so the
  // total adds up both sides instead of taking off the whole stock.
  const bothSides = { toHarvest: 0, additional: 0, total: 0 };

  for (const suffix of HARVEST_AMOUNT_SUFFIXES) {
    const theoretical = parseNumber(row[`theoretical_harvest_amount${suffix}`]);
    const inStock = parseNumber(row[`theoretical_current_stock${suffix}`]);
    const additional = parseNumber(
      row[`additional_theoretical_harvest_amount${suffix}`],
    );

    const stillInStock = Math.max(inStock, 0);
    const isTotal = suffix === "";
    const toHarvest = isTotal
      ? withoutFloatNoise(bothSides.toHarvest)
      : Math.max(withoutFloatNoise(theoretical - stillInStock), 0);
    // A correction that belongs to neither side counts in the total only.
    const beforeCorrection = isTotal
      ? bothSides.total - bothSides.additional
      : toHarvest;
    const total = Math.max(withoutFloatNoise(beforeCorrection + additional), 0);
    bothSides.toHarvest += toHarvest;
    bothSides.additional += additional;
    bothSides.total += total;
    amounts[suffix] = { stillInStock, toHarvest, total };
  }
  return amounts;
}

/**
 * The full packaging units each total fills. The boxes and the shops fill their
 * last crate separately, so the overall total takes at least both sides' crates.
 */
export function fullHarvestPus(
  totals: PerSuffix<number>,
  amountPerPu: number,
): PerSuffix<number> {
  const fullPus = (total: number) =>
    total > 0 ? fullPuCount(total, amountPerPu) : 0;
  const forShares = fullPus(totals._share_content);
  const forResellers = fullPus(totals._order_content);
  return {
    _share_content: forShares,
    _order_content: forResellers,
    "": Math.max(fullPus(totals[""]), forShares + forResellers),
  };
}

/**
 * The amount the harvest list asks for, rounded up to full packaging units
 * where the list is. 0 where the stock covers the whole plan, null for a row
 * nothing is planned on.
 */
export function expectedHarvest(
  row: Record<string, unknown>,
  roundUpToFullPU: boolean,
): number | null {
  if (
    !row.theoretical_harvest_amount &&
    !row.additional_theoretical_harvest_amount
  ) {
    return null;
  }
  const amounts = harvestAmounts(row);
  const { total } = amounts[""];
  const amountPerPu = parseNumber(row.amount_per_pu);
  if (!roundUpToFullPU || !(amountPerPu > 0)) return total;
  const fullPus = fullHarvestPus(
    {
      _share_content: amounts._share_content.total,
      _order_content: amounts._order_content.total,
      "": total,
    },
    amountPerPu,
  );
  return withoutFloatNoise(fullPus[""] * amountPerPu);
}
