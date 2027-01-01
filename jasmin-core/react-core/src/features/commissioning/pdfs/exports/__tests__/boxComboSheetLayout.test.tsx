/**
 * @vitest-environment node
 *
 * Lays the packing list of the boxes and the tour lists out with the real
 * react-pdf engine and its fonts: a short one fits one page, a long one runs
 * onto further pages with its column labels over every page.
 */
import type { TFunction } from "i18next";
import { describe, expect, it, vi } from "vitest";
import type { PackingBoxesMatrixColumn } from "@shared/api/generated/models";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

// The size labels are read through the hooks barrel, which loads the app's
// i18n setup; that touches ``document`` and has no place in Node.
vi.mock("@shared/i18n", () => ({
  default: { t: (key: string) => key, language: "de", on: () => {} },
}));

import { pageTexts, printedTexts } from "../../__tests__/pdfPageText";
import DeliveryStationsOverviewPDF from "../DeliveryStationsOverviewPDF";
import PackingBoxesMatrixPDF from "../PackingBoxesMatrixPDF";

// Labels as short as the real ones, so no narrow column hyphenates them.
const LABELS: Record<string, string> = {
  "commissioning.vegetables_and_fruits": "Produce",
  "commissioning.unit": "Unit",
  "commissioning.size": "Size",
  "commissioning.note": "Note",
  "commissioning.done": "Done",
  "commissioning.box_count": "Boxes",
  "commissioning.backup": "Backup",
  "commissioning.backup_amount_varies": "varies",
  "commissioning.delivery_station": "Depot",
  "commissioning.S": "S",
  "commissioning.M": "M",
  "commissioning.L": "L",
};
const t = ((key: string) => LABELS[key] ?? key) as unknown as TFunction;
const TENANT = { name: "Green Acres", logoUrl: null };

const column = (size: string, addOns: string[] = []): PackingBoxesMatrixColumn => ({
  key: `combo_veg-${size}|${addOns.join("-")}`,
  base_variation_id: `veg-${size}`,
  base_size: size,
  base_size_name: "",
  base_sort_order: 1,
  base_share_type_id: "st-veg",
  base_share_type_name: "Vegetables",
  base_share_type_short_name: "Veg",
  base_share_type_sort_index: 0,
  base_is_packed_bulk: false,
  add_ons: addOns.map((shortName) => ({
    variation_id: `${shortName}-M`,
    size: "M",
    size_name: "",
    sort_order: 1,
    share_type_id: `st-${shortName}`,
    share_type_short_name: shortName,
    share_type_sort_index: 1,
    is_packed_bulk: false,
  })),
  count: 12,
});
const COLUMNS = [column("S"), column("M"), column("M", ["Bread"]), column("L", ["Bread", "Fruit"])];

/** The columns with a name for every size but the first. */
const NAMED_COLUMNS = COLUMNS.map((col, index) => ({
  ...col,
  base_size_name: [
    "",
    "Familienkiste",
    "Kleiner Anteil ohne Kartoffeln",
    "mittelmittelmittel",
  ][index]!,
  add_ons: col.add_ons.map((addOn) => ({ ...addOn, size_name: "klein" })),
}));

const articles = (count: number) =>
  Array.from({ length: count }, (_, index) => ({
    id: String(index),
    share_article_name: `Article ${String(index).padStart(3, "0")}`,
    unit_label: "kg",
    size_label: "medium",
    note: index % 4 === 0 ? "A longer note that has to wrap ".repeat(2) : "",
    ...Object.fromEntries(COLUMNS.map((col) => [col.key, "0,25"])),
  }));

/** The articles, each with one planned as its backup. */
const articlesWithBackups = (count: number) =>
  articles(count).map((article, index) => ({
    ...article,
    backups: [
      {
        share_article_name: `Chard ${String(index).padStart(3, "0")}`,
        unit: "KG",
        size: "M",
        unit_label: "kg",
        size_label: "medium",
        amounts: Object.fromEntries(COLUMNS.map((col) => [col.key, index % 2 ? 0.015 : null])),
      },
    ],
  }));

const packingList = (count: number, columns = COLUMNS, data = articles(count)) => (
  <PackingBoxesMatrixPDF
    columns={columns}
    data={data}
    tenant={TENANT}
    year={2026}
    week={41}
    dayName="Tuesday"
    cellText={(value) => String(value)}
    decimalMark=","
    t={t}
  />
);

const tour = (tourNumber: number, stations: number) => ({
  tour_number: tourNumber,
  columns: COLUMNS,
  stations: Array.from({ length: stations }, (_, index) => ({
    delivery_station_day_id: `${tourNumber}-${index}`,
    delivery_station_short_name: `Station ${tourNumber}.${String(index).padStart(2, "0")}`,
    ...Object.fromEntries(COLUMNS.map((col) => [col.key, index + 1])),
  })),
});

const tourLists = (...tours: ReturnType<typeof tour>[]) => (
  <DeliveryStationsOverviewPDF
    tours={tours}
    tenant={TENANT}
    year={2026}
    week={41}
    dayName="Tuesday"
    t={t}
  />
);

describe("box-combination sheet layout", () => {
  it("prints a short packing list on one page", async () => {
    const pages = await pageTexts(packingList(5));
    expect(pages).toHaveLength(1);
    expect(pages[0]).toContain("article 004");
    expect(pages[0]).toContain("boxes");
  }, 30_000);

  it("runs a long packing list onto further pages with its column labels on each", async () => {
    const pages = await pageTexts(packingList(90));
    expect(pages.length).toBeGreaterThan(1);
    for (const page of pages) {
      expect(page).toContain("produce");
      expect(page).toContain("note");
      expect(page).toContain("veg");
    }
    expect(pages.at(-1)).toContain("article 089");
    expect(pages.at(-1)).toContain("boxes");
  }, 30_000);

  it("keeps each article and its backup on one page of a long packing list", async () => {
    const pages = await pageTexts(packingList(60, COLUMNS, articlesWithBackups(60)));
    expect(pages.length).toBeGreaterThan(1);
    const numbersOf = (name: string) =>
      pages.map((page) => Array.from(page.matchAll(new RegExp(`${name} (\\d{3})`, "g")), (match) => match[1]));
    expect(numbersOf("chard")).toEqual(numbersOf("article"));
    expect(numbersOf("chard").flat()).toHaveLength(60);
  }, 30_000);

  it("prints a short tour on one page", async () => {
    const pages = await pageTexts(tourLists(tour(1, 3)));
    expect(pages).toHaveLength(1);
    expect(pages[0]).toContain("station 1.02");
  }, 30_000);

  it("gives each tour its own page and runs a long one onto further pages with its column labels on each", async () => {
    const pages = await pageTexts(tourLists(tour(1, 3), tour(2, 40)));
    expect(pages.length).toBeGreaterThan(2);
    expect(pages[0]).not.toContain("station 2.00");
    for (const page of pages.slice(1)) {
      expect(page).toContain("depot");
      expect(page).toContain("veg");
    }
    expect(pages.at(-1)).toContain("station 2.39");
  }, 30_000);

  it("prints the packing list's size names in the lines they fit, a long word in two parts without a hyphen", async () => {
    const texts = await printedTexts(packingList(2, NAMED_COLUMNS));
    expect(texts).toContainEqual({ lines: ["S"], overflows: false });
    expect(texts).toContainEqual({ lines: ["Familienkiste"], overflows: false });
    expect(texts).toContainEqual({ lines: ["Kleiner", "Anteil", "ohne", "Kartoffeln"], overflows: false });
    expect(texts).toContainEqual({ lines: ["mittelmit", "telmittel"], overflows: false });
    expect(texts).toContainEqual({ lines: ["Bread·", "klein"], overflows: false });
  }, 30_000);

  it("prints the tour list's size names whole, its columns being wider", async () => {
    const texts = await printedTexts(tourLists({ ...tour(1, 2), columns: NAMED_COLUMNS }));
    expect(texts).toContainEqual({ lines: ["S"], overflows: false });
    expect(texts).toContainEqual({ lines: ["Familienkiste"], overflows: false });
    expect(texts).toContainEqual({ lines: ["Kleiner Anteil", "ohne Kartoffeln"], overflows: false });
    expect(texts).toContainEqual({ lines: ["mittelmittelmittel"], overflows: false });
  }, 30_000);
});
