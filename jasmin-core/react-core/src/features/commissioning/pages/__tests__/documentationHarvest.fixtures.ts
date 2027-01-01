/**
 * The farm the harvest documentation tests run against: its storages and
 * articles, and harvests as the day's summary lists them.
 */
import type { DocumentationSummaryRow, ShareArticle, Storage } from "@shared/api/generated/models";
import { makeShareArticle, makeStorage } from "@/test/modelFixtures";

export const COLD_STORE: Storage = makeStorage({ id: "st-cold", name: "Cold store", is_short_term_harvest_storage: true });
export const ROOT_CELLAR: Storage = makeStorage({ id: "st-cellar", name: "Root cellar", is_long_term_harvest_storage: true });
export const FARM_SHOP: Storage = makeStorage({ id: "st-shop", name: "Farm shop" });
export const STORAGES = [COLD_STORE, ROOT_CELLAR, FARM_SHOP];

const article = (
  name: string,
  unit: ShareArticle["default_movement_unit"],
  fields: Partial<ShareArticle> = {},
): ShareArticle => makeShareArticle({ id: `sa-${name.toLowerCase()}`, name, default_movement_unit: unit, ...fields });

export const CARROTS = article("Carrots", "KG");
export const LETTUCE = article("Lettuce", "PCS");
export const RADISHES = article("Radishes", "BUNCH");
export const KALE = article("Kale", "KG");
export const POTATOES = article("Potatoes", "KG");
export const BEETROOT = article("Beetroot", "KG");
export const LEEKS = article("Leeks", "KG");
export const PUMPKINS = article("Pumpkins", "PCS", { default_pieces_per_pu_harvest: "8", default_crate_harvest: "crate-e2" });
export const CHARD = article("Chard", "BUNCH");

/** A summary row: one recorded harvest of one article in one storage. */
export type HarvestRow = DocumentationSummaryRow & Record<string, unknown>;

export const harvest = (
  id: string,
  ofArticle: ShareArticle,
  storage: Storage,
  fields: Partial<HarvestRow> = {},
): HarvestRow => ({
  id,
  share_article: ofArticle.id ?? null,
  share_article_name: ofArticle.name,
  unit: ofArticle.default_movement_unit,
  size: "M", note: "", is_finalized: false, harvest_amount: null,
  theoretical_harvest_amount: null, additional_theoretical_harvest_amount: null,
  // The plan is for the shares, unless a row says otherwise.
  theoretical_harvest_amount_share_content: fields.theoretical_harvest_amount ?? null,
  theoretical_id: null, additional_id: null, theoretical_current_stock: null,
  forecast_plot_name: null, forecast_bed_number: null, forecast_note: null,
  amount_per_pu: null, harvesting_crate: null, harvesting_crate_name: null,
  seller: null, seller_name: null, price_per_unit: null,
  // The summary flags the storage a row is kept in among all active ones.
  ...Object.fromEntries(STORAGES.map((s) => [`storage_${s.id}`, s.id === storage.id])),
  ...fields,
});

// Tuesday of week 41 in the cold store: carrots harvested against a plan of
// 10 kg plus 2.5 kg added later, lettuce planned but not harvested yet, and
// radishes harvested without a plan. Kale carries no amount at all.
export const CARROTS_ROW = harvest("h-carrots", CARROTS, COLD_STORE, {
  theoretical_harvest_amount: 10, additional_theoretical_harvest_amount: 2.5,
  harvest_amount: "11.00", note: "Bed 3",
});
export const LETTUCE_ROW = harvest("h-lettuce", LETTUCE, COLD_STORE, { size: "L", theoretical_harvest_amount: 40 });
export const RADISHES_ROW = harvest("h-radishes", RADISHES, COLD_STORE, { harvest_amount: "6.00" });
export const KALE_ROW = harvest("h-kale", KALE, COLD_STORE, { theoretical_harvest_amount: 0 });
export const POTATOES_ROW = harvest("h-potatoes", POTATOES, ROOT_CELLAR, { harvest_amount: "250.00" });
export const BEETROOT_ROW = harvest("h-beetroot", BEETROOT, COLD_STORE, { harvest_amount: "4.00" });
export const LEEKS_ROW = harvest("h-leeks", LEEKS, COLD_STORE, { harvest_amount: "7.00" });
