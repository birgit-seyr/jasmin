/**
 * The pickup list over several weeks: a row per member with their box and a
 * square to tick for each week.
 */
import { render, screen } from "@testing-library/react";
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

vi.mock("@react-pdf/renderer", async (importOriginal) => {
  const { pdfDomPrimitives } =
    await import("@features/commissioning/pdfs/__tests__/pdfDomPrimitives");
  return {
    ...(await importOriginal<typeof import("@react-pdf/renderer")>()),
    ...pdfDomPrimitives(),
  };
});

import { styleOf } from "@features/commissioning/pdfs/__tests__/pdfDomPrimitives";
import StationPickupWeeksPDF, {
  type PickupWeeksPageData,
} from "../StationPickupWeeksPDF";

const t = ((key: string) => key) as unknown as TFunction;

const column = (size: string): PackingBoxesMatrixColumn => ({
  key: `combo_veg-${size}|`,
  base_variation_id: `veg-${size}`,
  base_size: size,
  base_size_name: "",
  base_sort_order: 1,
  base_share_type_id: "st-veg",
  base_share_type_name: "Vegetables",
  base_share_type_short_name: "Veg",
  base_share_type_sort_index: 0,
  base_is_packed_bulk: false,
  add_ons: [],
  count: 1,
});
const SMALL = column("S");
const MEDIUM = column("M");

const PAGE: PickupWeeksPageData = {
  stationName: "Farm shop",
  sheetDate: { week: 50, weekday: "Tuesday", date: "to week 52" },
  weeks: [
    { week: 50, date: "08.12.2026" },
    { week: 51, date: "15.12.2026" },
    { week: 52, date: "22.12.2026" },
  ],
  columns: [SMALL, MEDIUM],
  rows: [
    {
      id: "anna",
      name: "Anna",
      weeks: [
        { status: "collects", boxes: { [SMALL.key]: 1 } },
        { status: "joker", boxes: { [SMALL.key]: 1 } },
        { status: "collects", boxes: { [MEDIUM.key]: 1 } },
      ],
    },
    {
      id: "ben",
      name: "Ben",
      weeks: [
        { status: "none", boxes: {} },
        { status: "collects", boxes: { [MEDIUM.key]: 1 } },
        { status: "donation_joker", boxes: { [MEDIUM.key]: 1 } },
      ],
    },
  ],
};

const TENANT = { name: "Green Acres", logoUrl: null };

function renderSheet(page = PAGE) {
  return render(<StationPickupWeeksPDF pages={[page]} tenant={TENANT} t={t} />);
}

/** The texts of one member's row, left to right. */
function rowTexts(name: string): string[] {
  const row = screen.getByText(name).parentElement?.parentElement;
  if (!row) throw new Error(`No row for ${name}`);
  return Array.from(row.children, (cell) => cell.textContent ?? "");
}

describe("StationPickupWeeksPDF", () => {
  it("heads the sheet with the station, its first week and up to which week it runs", () => {
    renderSheet();

    expect(screen.getByText("Farm shop")).toBeInTheDocument();
    expect(screen.getByText("to week 52")).toBeInTheDocument();
  });

  it("gives each week a column headed by its number and date, repeated on every page", () => {
    const { container } = renderSheet();

    const header = container.querySelector("[data-fixed='true']");
    expect(header?.textContent).toContain("08.12.2026");
    expect(header?.textContent).toContain("22.12.2026");
    expect(header?.textContent).toContain(
      "commissioning.pickup_weeks_sheet.your_box",
    );
  });

  it("shows each member's box, and a joker, a donation or no box where they don't collect", () => {
    renderSheet();

    expect(rowTexts("Anna")).toEqual([
      "Anna",
      "commissioning.S",
      "",
      "commissioning.pickup_weeks_sheet.joker",
      "commissioning.M",
    ]);
    expect(rowTexts("Ben")).toEqual([
      "Ben",
      "commissioning.M",
      "–",
      "",
      "commissioning.pickup_weeks_sheet.donation_joker",
    ]);
  });

  it("sets a size's name as large as its column takes, a code as ever", () => {
    renderSheet({
      ...PAGE,
      columns: [SMALL, { ...MEDIUM, base_size_name: "Kleiner Gemüseanteil ohne Kartoffeln" }],
    });

    expect(rowTexts("Anna")[1]).toBe("commissioning.S");
    expect(styleOf(screen.getByText("commissioning.S")).fontSize).toBe(9.75);
    const [weekBox, usualBox] = screen.getAllByText("Kleiner Gemüseanteil ohne Kartoffeln");
    expect(Number(styleOf(usualBox!).fontSize)).toBeLessThan(9.75);
    expect(Number(styleOf(usualBox!).fontSize)).toBeGreaterThanOrEqual(6);
    expect(styleOf(weekBox!).fontSize).toBe(6);
  });
});
