/** What the weekly share planning page loads in its tests. */

// Ids carry no underscore: the planning cell keys use "_" as the delimiter.
export const DELIVERY_DAYS = [
  {
    id: "dtue",
    day_number: 1,
    valid_from: "2026-01-05",
    number_of_tours: 1,
    used_tours: [1],
    delivery_stations: [
      { id: "stmarket", short_name: "Market", tour_number: 1, stop_order: 1 },
    ],
  },
];
export const VARIATIONS = [
  { id: "vsmall", size: "S", sort_order: 1, share_type: "harvest", valid_from: "2026-01-05" },
  { id: "vlarge", size: "L", sort_order: 2, share_type: "harvest", valid_from: "2026-01-05" },
];
export const SHARE_ARTICLES = [
  {
    id: "art-carrot",
    name: "Carrots",
    default_movement_unit: "KG",
    kg_per_piece_M: "0.150",
    net_price_for_boxes_pieces: "0.40",
    default_packing_station: 2,
  },
  {
    id: "art-apple",
    name: "Apples commissioning.purchased_name_suffix",
    default_movement_unit: "KG",
    is_purchased: true,
    seller_1: "seller-orchard",
  },
];
export const SELLERS = [{ id: "seller-orchard", company_name: "Orchard Co" }];
// Subscribers per (day, variation) this week.
export const SUBSCRIBER_COUNTS = {
  "day_dtue_variation_vsmall": 10,
  "day_dtue_variation_vlarge": 4,
  "day_dfri_variation_vsmall": 3,
};
// Per-share amounts. 10 * 0.5 kg + 4 * 1 kg = 9 kg of bought-in apples.
export const PLANNING_ROWS = [
  {
    id: "row-carrot",
    share_article: "art-carrot",
    share_article_name: "Carrots",
    unit: "KG",
    size: "M",
    price_per_unit: "1.10",
    "day_dtue_variation_vsmall": 0.3,
    "day_dtue_variation_vlarge": 0.6,
  },
  {
    id: "row-apple",
    share_article: "art-apple",
    share_article_name: "Apples commissioning.purchased_name_suffix",
    unit: "KG",
    size: "M",
    price_per_unit: "2.00",
    "day_dtue_variation_vsmall": 0.5,
    "day_dtue_variation_vlarge": 1,
  },
];
// A tour-planned week: Tuesday runs tours 1 and 2, Friday's station carries no
// tour number (the backend sends ``used_tours: null`` for it).
export const TOUR_WEEK_DAYS = [
  { ...DELIVERY_DAYS[0], number_of_tours: 2, used_tours: [1, 2] },
  {
    id: "dfri",
    day_number: 4,
    valid_from: "2026-01-05",
    number_of_tours: 1,
    used_tours: null,
    delivery_stations: [
      { id: "stfarm", short_name: "Farm", tour_number: null, stop_order: 1 },
    ],
  },
];
