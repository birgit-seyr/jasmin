/**
 * The plan the long-term planning tests run against: the share types and
 * sizes of the harvest share, its articles and sellers, and the planned rows.
 */
import {
  ShareTypeEnum,
  type DefaultShareContentResponse,
  type Reseller,
  type ShareArticle,
  type ShareType,
  type ShareTypeVariation,
  type ShareTypeVariationTargetWeight,
  type UnitEnum,
} from "@shared/api/generated/models";
import {
  makeReseller,
  makeShareArticle,
  makeShareType,
  makeShareTypeVariation,
} from "@/test/modelFixtures";

export const HARVEST = ShareTypeEnum.HARVEST_SHARE;
export const HONEY = ShareTypeEnum.HONEY_SHARE;

const shareType = (option: ShareTypeEnum, fields: Partial<ShareType>): ShareType => makeShareType({
  id: `st-${option}`, share_option: option, valid_from: "2026-01-05", valid_until: null, ...fields,
});
export const HARVEST_SHARE_TYPE = shareType(HARVEST, { needs_complex_planning: true });
export const HONEY_SHARE_TYPE = shareType(HONEY, { needs_complex_planning: false, is_additional_share_type: true });

// The two physical share sizes, their target weights and active subscribers.
// They run from the first week of ISO year 2026 on, so all the planned year.
export const VARIATIONS: ShareTypeVariation[] = [
  makeShareTypeVariation({
    id: "var-small", size: "S", share_type: "st-HARVEST_SHARE", valid_from: "2025-12-29",
  }),
  makeShareTypeVariation({
    id: "var-large", size: "L", share_type: "st-HARVEST_SHARE", valid_from: "2025-12-29",
  }),
];
const targetWeight = (
  id: string, variation: string, weight: string, valid_from = "2025-12-29", valid_until: string | null = null,
): ShareTypeVariationTargetWeight => ({ id, share_type_variation: variation, target_weight: weight, valid_from, valid_until });
export const TARGET_WEIGHTS: ShareTypeVariationTargetWeight[] = [
  targetWeight("tw-small", "var-small", "2.000"),
  targetWeight("tw-large", "var-large", "4.000"),
];
export const SUBSCRIBERS: Record<string, number> = { "var-small": 20, "var-large": 10 };

export const article = (id: string, name: string, unit: UnitEnum, extra: Partial<ShareArticle> = {}): ShareArticle =>
  makeShareArticle({
    id, name, default_movement_unit: unit, is_active: true, is_purchased: false, harvest_share: true, ...extra,
  });

/** The flag an article carries for each share option it is offered for. */
const SHARE_OPTION_FLAGS = {
  HARVEST_SHARE: "harvest_share",
  HARVEST_SHARE_FRUIT: "harvest_share_fruit",
  CHICKEN_SHARE: "chicken_share",
  HONEY_SHARE: "honey_share",
  OIL_SHARE: "oil_share",
  GRAIN_SHARE: "grain_share",
  BREAD_SHARE: "bread_share",
} as const satisfies Record<ShareTypeEnum, keyof ShareArticle>;

/** Whether the article list returns an article for a share option filter. */
export const offeredFor = (item: ShareArticle, option?: string) =>
  !option || item[SHARE_OPTION_FLAGS[option as ShareTypeEnum]] === true;

export const ARTICLES: ShareArticle[] = [
  article("art-carrot", "Carrots", "KG"),
  article("art-apple", "Apples", "KG", { is_purchased: true }),
  article("art-kohlrabi", "Kohlrabi", "PCS"),
  article("art-beet", "Beetroot", "KG"),
  article("art-pear", "Pears", "KG", { is_purchased: true }),
  article("art-plum", "Plums", "KG", { is_purchased: true, seller_1: "seller-orchard" }),
  article("art-lettuce", "Lettuce", "PCS"),
  article("art-honey", "Forest honey", "PCS", { is_purchased: true, harvest_share: false, honey_share: true }),
];
export const SELLERS: Reseller[] = [
  makeReseller({ id: "seller-orchard", company_name: "Orchard Co", address: "Hill 1", zip_code: "3400", city: "Krems" }),
];

export type PlanRow = DefaultShareContentResponse & Record<`amount_${string}`, string>;

/** The backend's total: subscribers × per-share amount × delivery weeks. */
function neededAmount(row: Record<string, unknown>): string {
  const first = Number(row.range_1);
  let weeks = 0;
  for (let week = first; week <= Number(row.range_2); week++) {
    if (row.only_odd_weeks && week % 2 === 0) continue;
    if (row.only_even_weeks && week % 2 === 1) continue;
    if (row.only_every_three_weeks && (week - first) % 3 !== 0) continue;
    weeks += 1;
  }
  const total = Object.entries(SUBSCRIBERS).reduce(
    (sum, [id, count]) => sum + count * Number(row[`amount_${id}`] ?? 0) * weeks,
    0,
  );
  return total.toFixed(2);
}

export function planRow(
  fields: Partial<PlanRow> & Pick<PlanRow, "share_article" | "range_1" | "range_2">,
): PlanRow {
  const row = {
    year: 2026, share_option: HARVEST, unit: "KG", size: "M", note: null, seller: null,
    only_odd_weeks: false, only_even_weeks: false, only_every_three_weeks: false,
    ...fields,
  };
  return {
    ...row,
    id: `${row.year}_${row.share_article}_${row.unit}_${row.size}`,
    seller_name: SELLERS.find((seller) => seller.id === row.seller)?.company_name ?? null,
    needed_amount: neededAmount(row),
  } as PlanRow;
}

// 20 × 3 kg + 10 × 5.5 kg a week for ten weeks: 1,150 kg.
export const CARROTS = planRow({
  share_article: "art-carrot", range_1: 20, range_2: 29, note: "Sow under fleece",
  "amount_var-small": "3.000", "amount_var-large": "5.500",
});
// Bought in from the orchard, in the even weeks 36 to 44 only: 300 kg.
export const APPLES = planRow({
  share_article: "art-apple", range_1: 36, range_2: 44, only_even_weeks: true,
  seller: "seller-orchard", "amount_var-small": "1.500", "amount_var-large": "3.000",
});
// Counted in pieces, every third week from 24: weeks 24, 27, 30 and 33.
export const KOHLRABI = planRow({
  share_article: "art-kohlrabi", unit: "PCS", range_1: 24, range_2: 35, only_every_three_weeks: true,
  "amount_var-small": "4.000", "amount_var-large": "6.000",
});
// Thirteen weeks of 20 × 2 kg + 10 × 4 kg: 1,040 kg.
export const CARROTS_2025 = planRow({
  year: 2025, share_article: "art-carrot", range_1: 18, range_2: 30,
  "amount_var-small": "2.000", "amount_var-large": "4.000",
});

/** A slot as the backend saves it: an update keeps the year, article, unit and
 *  size its id names. */
export function savedSlot(id: string | null, payload: Record<string, unknown>): PlanRow {
  const [year, shareArticle, unit, size] = id
    ? id.split("_")
    : [payload.year, payload.share_article, payload.unit, payload.size].map(String);
  const amounts = Object.fromEntries(
    Object.entries(payload)
      .filter(([key]) => key.startsWith("amount_"))
      .map(([key, value]) => [key, Number(value).toFixed(3)]),
  );
  return planRow({
    ...amounts,
    year: Number(year), share_article: shareArticle!, unit, size,
    share_option: String(payload.share_option),
    range_1: Number(payload.range_1), range_2: Number(payload.range_2),
    only_odd_weeks: Boolean(payload.only_odd_weeks),
    only_even_weeks: Boolean(payload.only_even_weeks),
    only_every_three_weeks: Boolean(payload.only_every_three_weeks),
    note: (payload.note as string | null) || null,
    seller: (payload.seller as string | null) ?? null,
  });
}
