/**
 * The box-combination sheets printed for the packing and the tours: the
 * packing list of the boxes (PackingBoxesMatrixPDF) and the tour lists
 * (DeliveryStationsOverviewPDF).
 */
import { render, screen, within } from "@testing-library/react";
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
import DeliveryStationsOverviewPDF from "../DeliveryStationsOverviewPDF";
import PackingBoxesMatrixPDF from "../PackingBoxesMatrixPDF";
import { pdfTheme } from "../pdfTheme";

const t = ((key: string, options?: { number?: number }) =>
  options?.number === undefined
    ? key
    : `${key} ${options.number}`) as unknown as TFunction;

const TENANT = { name: "Green Acres", logoUrl: null };
const { sheet } = pdfTheme.colors;

const column = (
  key: string,
  size: string,
  addOns: string[] = [],
  count = 0,
): PackingBoxesMatrixColumn => ({
  key,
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
    variation_id: `${shortName}-var`,
    size: shortName === "Honey" ? "ONE_SIZE" : "S",
    size_name: "",
    sort_order: 1,
    share_type_id: `st-${shortName}`,
    share_type_short_name: shortName,
    share_type_sort_index: 1,
    is_packed_bulk: false,
  })),
  count,
});

const SMALL = column("small", "S", [], 28);
const MEDIUM_BREAD = column("medium-bread", "M", ["Bread", "Honey"], 9);

/** The same combination, its base and its bread going by names. */
const MEDIUM_BREAD_NAMED: PackingBoxesMatrixColumn = {
  ...MEDIUM_BREAD,
  base_size_name: "Familienkiste",
  add_ons: MEDIUM_BREAD.add_ons.map((addOn) =>
    addOn.share_type_short_name === "Bread" ? { ...addOn, size_name: "klein" } : addOn,
  ),
};

/** A page's column labels: their widths, and the font size of a text. */
function columnLabels(page: HTMLElement) {
  const labels = fixedRows(page)[1]!;
  return {
    widths: Array.from(labels.children, (cell) => styleOf(cell).width),
    fontSizeOf: (text: string) =>
      Number(styleOf(within(labels).getByText(text)).fontSize),
  };
}

/** The rows that don't break across pages, each as its printed texts. */
const unbrokenRows = (container: HTMLElement) =>
  Array.from(container.querySelectorAll<HTMLElement>("[data-wrap='false']")).map(
    (row) =>
      Array.from(row.querySelectorAll("[data-pdf='text']")).map(
        (cell) => cell.textContent ?? "",
      ),
  );

const fixedRows = (container: HTMLElement) =>
  Array.from(container.querySelectorAll<HTMLElement>("[data-fixed='true']"));

// ── The packing list of the boxes ──────────────────────────────────────────

function renderPackingList(
  props: Partial<Parameters<typeof PackingBoxesMatrixPDF>[0]> = {},
) {
  return render(
    <PackingBoxesMatrixPDF
      columns={[SMALL, MEDIUM_BREAD]}
      data={[
        {
          id: "carrots",
          share_article_name: "Carrots",
          unit_label: "kg",
          size_label: "medium",
          note: "Washed",
          small: 0.5,
          "medium-bread": 0.75,
        },
        { id: "bread", share_article_name: "Spelt bread", unit_label: "pcs", "medium-bread": 1 },
      ]}
      tenant={TENANT}
      year={2026}
      week={41}
      dayName="Tuesday"
      cellText={(value) =>
        value === undefined ? "" : Number(value).toFixed(2).replace(".", ",")
      }
      decimalMark=","
      t={t}
      {...props}
    />,
  );
}

describe("PackingBoxesMatrixPDF", () => {
  it("heads the sheet with the farm, the list and its week, day and year, and names it in the foot", () => {
    renderPackingList();

    expect(screen.getByText("Green Acres")).toBeInTheDocument();
    expect(screen.getByText("commissioning.packing_list_boxes")).toBeInTheDocument();
    expect(screen.getByText("41")).toBeInTheDocument();
    expect(screen.getByText("Tuesday")).toBeInTheDocument();
    expect(screen.getByText("2026")).toBeInTheDocument();
    expect(
      screen.getByText(
        "commissioning.packing_list_boxes · commissioning.KW 41/2026 · Tuesday",
      ),
    ).toBeInTheDocument();
  });

  it("names the tour or station it is for under the title, and nothing for the whole day", () => {
    const { unmount } = renderPackingList({ scope: "Tour 2" });
    expect(screen.getByText("Tour 2")).toBeInTheDocument();
    unmount();

    const { container } = renderPackingList();
    expect(container.textContent).not.toContain("Tour");
  });

  it("labels the columns over every page, each combination by its size and add-ons under its share type", () => {
    const { container } = renderPackingList();

    const [groupRow, labels] = fixedRows(container);
    expect(within(groupRow!).getByText("Veg")).toBeInTheDocument();
    expect(labels!.textContent).toBe(
      [
        "commissioning.vegetables_and_fruits",
        "commissioning.unit",
        "commissioning.size",
        "commissioning.S",
        "commissioning.M",
        "Bread·commissioning.S",
        "Honey",
        "commissioning.note",
        "commissioning.done",
      ].join(""),
    );
    const comboOf = (size: string) =>
      within(labels!).getByText(size).closest("[data-pdf='view']");
    expect(styleOf(comboOf("commissioning.S")).borderLeftColor).toBe(sheet.groupRule);
    expect(styleOf(comboOf("commissioning.M")).borderLeftColor).toBe(sheet.guide);
  });

  it("sets a size's name smaller than a code, in a column as wide as before", () => {
    const { container: coded, unmount } = renderPackingList();
    const codedLabels = columnLabels(coded);
    expect(codedLabels.fontSizeOf("commissioning.M")).toBe(13.5);
    expect(codedLabels.fontSizeOf("Bread·commissioning.S")).toBe(7.5);
    unmount();

    const { container: named } = renderPackingList({
      columns: [SMALL, MEDIUM_BREAD_NAMED],
    });
    const namedLabels = columnLabels(named);
    expect(namedLabels.fontSizeOf("commissioning.S")).toBe(13.5);
    expect(namedLabels.fontSizeOf("Familienkiste")).toBeLessThanOrEqual(10);
    expect(namedLabels.fontSizeOf("Familienkiste")).toBeGreaterThanOrEqual(6);
    // The add-on's size stands on a line of its own.
    expect(namedLabels.fontSizeOf("Bread· klein")).toBe(7.5);
    expect(namedLabels.widths).toEqual(codedLabels.widths);
  });

  it("prints each article's amount per box cut at the decimal mark, a box to tick, and the boxes of each combination", () => {
    const { container } = renderPackingList();

    expect(unbrokenRows(container)).toEqual([
      ["Carrots", "kg", "medium", "0", ",50", "0", ",75", "Washed"],
      ["Spelt bread", "pcs", "", "", "", "1", ",00", ""],
      ["commissioning.box_count", "28", "9"],
    ]);
  });

  it("prints an article's backup under it, unbroken and with one box to tick for both", () => {
    const { container } = renderPackingList({
      data: [
        {
          id: "carrots",
          share_article_name: "Carrots",
          unit_label: "kg",
          size_label: "medium",
          small: 0.5,
          "medium-bread": 0.75,
          backups: [
            {
              share_article_name: "Parsnips",
              unit: "PCS",
              size: "L",
              unit_label: "pcs",
              size_label: "large",
              amounts: { small: 2, "medium-bread": null },
            },
          ],
        },
      ],
    });

    expect(unbrokenRows(container)[0]).toEqual([
      ...["Carrots", "kg", "medium", "0", ",50", "0", ",75", ""],
      ...["commissioning.backup: Parsnips", "pcs", "large", "2", ",00"],
      "commissioning.backup_amount_varies",
    ]);
    const tickBoxes = Array.from(container.querySelectorAll("[data-style]")).filter(
      (element) => styleOf(element).borderColor === sheet.tick,
    );
    expect(tickBoxes).toHaveLength(1);
  });

  it("leaves out the size column and the box count where the page does", () => {
    const { container } = renderPackingList({ showSize: false, showCountRow: false });

    expect(container.textContent).not.toContain("commissioning.size");
    expect(container.textContent).not.toContain("commissioning.box_count");
    expect(unbrokenRows(container)[0]).toEqual([
      "Carrots", "kg", "0", ",50", "0", ",75", "Washed",
    ]);
  });

  it("prints no filled band: green only in its rules and capitals", () => {
    const { container } = renderPackingList();

    const filled = Array.from(container.querySelectorAll("[data-style]")).filter(
      (element) => styleOf(element).backgroundColor !== undefined,
    );
    expect(filled.map((element) => styleOf(element).backgroundColor)).toEqual([
      pdfTheme.colors.page,
    ]);
  });
});

// ── The tour lists ─────────────────────────────────────────────────────────

const tour = (tourNumber: number, stations: string[]) => ({
  tour_number: tourNumber,
  columns: [SMALL, MEDIUM_BREAD],
  stations: stations.map((name, index) => ({
    delivery_station_day_id: `${tourNumber}-${index}`,
    delivery_station_short_name: name,
    small: index + 4,
    "medium-bread": index === 0 ? 0 : 2,
  })),
});

function renderTourLists(
  tours = [tour(1, ["Farm shop", "Kindergarten", "Town hall"]), tour(2, ["Market"])],
) {
  return render(
    <DeliveryStationsOverviewPDF
      tours={tours}
      tenant={TENANT}
      year={2026}
      week={41}
      dayName="Tuesday"
      t={t}
    />,
  );
}

describe("DeliveryStationsOverviewPDF", () => {
  it("prints a page per tour headed with the list, the tour and its week, day and year", () => {
    const { container } = renderTourLists();

    const pages = container.querySelectorAll("[data-pdf='page']");
    expect(pages).toHaveLength(2);
    expect(within(pages[0] as HTMLElement).getByText("commissioning.tour_number 1")).toBeInTheDocument();
    expect(within(pages[1] as HTMLElement).getByText("commissioning.tour_number 2")).toBeInTheDocument();
    expect(within(pages[0] as HTMLElement).getByText("commissioning.deliveries_overview")).toBeInTheDocument();
    expect(within(pages[0] as HTMLElement).getByText("2026")).toBeInTheDocument();
    expect(
      within(pages[0] as HTMLElement).getByText(
        "commissioning.deliveries_overview · commissioning.KW 41/2026 · Tuesday · commissioning.tour_number 1",
      ),
    ).toBeInTheDocument();
  });

  it("lists the tour's stations in order with the boxes of each combination, a blank for none", () => {
    const { container } = renderTourLists();

    const firstTour = container.querySelector<HTMLElement>("[data-pdf='page']")!;
    expect(unbrokenRows(firstTour)).toEqual([
      ["Farm shop", "4", ""],
      ["Kindergarten", "5", "2"],
      ["Town hall", "6", "2"],
    ]);
    const [groupRow, labels] = fixedRows(firstTour);
    expect(groupRow!.textContent).toBe("Veg");
    expect(labels!.textContent).toBe(
      "commissioning.delivery_stationcommissioning.Scommissioning.MBread·commissioning.SHoney",
    );
  });

  it("sets a size's name smaller than a code, in a column as wide as before", () => {
    const { container: coded, unmount } = renderTourLists([tour(1, ["Market"])]);
    const codedLabels = columnLabels(coded);
    expect(codedLabels.fontSizeOf("commissioning.M")).toBe(15);
    unmount();

    const { container: named } = renderTourLists([
      { ...tour(1, ["Market"]), columns: [SMALL, MEDIUM_BREAD_NAMED] },
    ]);
    const namedLabels = columnLabels(named);
    expect(namedLabels.fontSizeOf("commissioning.S")).toBe(15);
    expect(namedLabels.fontSizeOf("Familienkiste")).toBeLessThanOrEqual(10);
    expect(namedLabels.fontSizeOf("Familienkiste")).toBeGreaterThanOrEqual(6);
    expect(namedLabels.widths).toEqual(codedLabels.widths);
  });

  it("draws the route through the stops, from the first to the last", () => {
    const { container } = renderTourLists();

    const firstTour = container.querySelector<HTMLElement>("[data-pdf='page']")!;
    const routes = Array.from(firstTour.querySelectorAll("[data-wrap='false']")).map(
      (row) => {
        const route = row.firstElementChild!;
        const [above, , below] = Array.from(route.children);
        return [styleOf(above!).backgroundColor, styleOf(below!).backgroundColor];
      },
    );
    expect(routes).toEqual([
      [undefined, sheet.accent],
      [sheet.accent, sheet.accent],
      [sheet.accent, undefined],
    ]);
  });
});
