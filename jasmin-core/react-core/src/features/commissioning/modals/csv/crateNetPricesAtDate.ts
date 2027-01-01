import type { CrateNetPrice } from "@shared/api/generated/models";

/**
 * The price each crate has on `date` (`YYYY-MM-DD`), at most one per crate.
 * The crate-prices endpoint takes no date and lists every price a crate ever
 * had; a price counts through its last day.
 */
export function crateNetPricesAtDate(
  prices: CrateNetPrice[],
  date: string,
): CrateNetPrice[] {
  const pricedCrates = new Set<string>();
  return prices.filter((price) => {
    if (pricedCrates.has(price.crate)) return false;
    if (price.valid_from > date) return false;
    if (price.valid_until && price.valid_until < date) return false;
    pricedCrates.add(price.crate);
    return true;
  });
}
