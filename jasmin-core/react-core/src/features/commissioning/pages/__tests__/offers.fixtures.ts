import dayjs from "dayjs";

// The offers page opens on the current week.
export const YEAR = dayjs().isoWeekYear();
export const WEEK = dayjs().isoWeek();

export const SHARE_ARTICLES = [
  {
    id: "art-carrot",
    name: "Carrots",
    default_movement_unit: "KG",
    net_price_for_orders_kg_1: 2.4,
    net_price_for_orders_kg_2: 2.2,
    net_price_for_orders_kg_3: 2.0,
  },
];

export const OFFER_GROUPS = [
  {
    id: "og-1",
    number: 1,
    name: "Restaurants",
    reseller_names: "Bistro Blau, Cafe Gruen",
    rabatt_price_tier_2: 10,
    rabatt_price_tier_3: 20,
  },
  { id: "og-2", number: 2, name: "Shops", reseller_names: "Corner Shop" },
];

export function makeOffer(overrides: Record<string, unknown> = {}) {
  return {
    id: "offer-1",
    year: YEAR,
    delivery_week: WEEK,
    offer_group: "og-1",
    share_article: "art-carrot",
    share_article_name: "Carrots",
    unit: "KG",
    size: "M",
    amount_per_pu: "5.00",
    amount: "20",
    amount_ordered: "0.000",
    price_1: "2.40",
    price_2: "2.20",
    price_3: "2.00",
    is_finalized: true,
    ...overrides,
  };
}

export const SENDING_STATUS = [
  {
    id: "res-1",
    name: "Bistro Blau",
    address: "Lindenweg 2",
    zip_code: "10115",
    city: "Berlin",
    uid: "DE111",
    sent: false,
    sent_at: null,
  },
  {
    id: "res-2",
    name: "Cafe Gruen",
    address: "Ufer 9",
    zip_code: "10117",
    city: "Berlin",
    uid: null,
    sent: false,
    sent_at: null,
  },
  {
    id: "res-3",
    name: "Hotel Rot",
    address: "Ring 1",
    zip_code: "10119",
    city: "Berlin",
    uid: null,
    sent: true,
    sent_at: "2026-09-28T09:00:00",
  },
];
