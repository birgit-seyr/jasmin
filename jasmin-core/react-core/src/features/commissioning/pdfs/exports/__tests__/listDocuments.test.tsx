/**
 * The table-style list documents: HarvestingListPDF (the harvest sheet: box and crate counts, then the rows
 * plot by plot) and the washing / cleaning worksheets
 * (ArticleAmountTickListPDF).
 */
import { render, screen, within } from "@testing-library/react";
import type { TFunction } from "i18next";
import { describe, expect, it, vi } from "vitest";
import type {
  HarvestSheetAmount,
  HarvestSheetRow,
} from "@features/commissioning/utils/harvestSheet";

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
  const { pdfDomPrimitives } = await import(
    "@features/commissioning/pdfs/__tests__/pdfDomPrimitives"
  );
  return {
    ...(await importOriginal<typeof import("@react-pdf/renderer")>()),
    ...pdfDomPrimitives(),
  };
});

import { styleOf } from "@features/commissioning/pdfs/__tests__/pdfDomPrimitives";
import ArticleAmountTickListPDF, {
  type ArticleAmountTickItem,
} from "../ArticleAmountTickListPDF";
import CleaningListPDF from "../CleaningListPDF";
import HarvestingListPDF, {
  type HarvestingListPDFProps,
} from "../HarvestingListPDF";
import WashingListPDF from "../WashingListPDF";
import { pdfTheme } from "../pdfTheme";

const LABELS: Record<string, string> = {
  "common.page": "Page",
  "common.of": "of",
  "commissioning.KW": "KW",
  "commissioning.washing_list": "Washing list",
  "commissioning.cleaning_list": "Cleaning list",
  "commissioning.harvesting_list": "Harvest list",
  "commissioning.vegetables_and_fruits": "Vegetables and fruits",
  "commissioning.amount": "Amount",
  "commissioning.note": "Note",
  "commissioning.variations_totals": "Boxes to pack",
  "commissioning.harvesting_crate": "Harvest crate",
  "commissioning.needed_harvesting_crates": "Needed harvest crates",
  "commissioning.quantity": "Quantity",
  "commissioning.bed_number": "Bed no.",
  "commissioning.for_shares": "For shares",
  "commissioning.for_resellers": "For resellers",
  "commissioning.amount_harvesting_list": "To harvest",
  "commissioning.per_pu": "Per PU",
  "commissioning.harvesting_crate_short": "Crate",
  "commissioning.done": "Done",
  "commissioning.plot": "Plot",
  "commissioning.harvest_without_plot": "No plot",
  "commissioning.pu": "PU",
  "commissioning.S": "S",
  "commissioning.M": "M",
};
const t = ((key: string) => LABELS[key] ?? key) as unknown as TFunction;

const rowsOf = (container: HTMLElement) =>
  Array.from(container.querySelectorAll("[data-wrap='false']"));

const amount = (
  whole: string,
  fraction: string,
  packagingUnits = "",
): HarvestSheetAmount => ({ amount: { whole, fraction }, packagingUnits });

const sheetRow = (fields: Partial<HarvestSheetRow>): HarvestSheetRow => ({
  key: "row",
  article: "",
  unitLabel: "kg",
  shares: null,
  resellers: null,
  amountPerPu: null,
  crate: "",
  note: "",
  plot: "",
  bed: "",
  ...fields,
});

/** In the harvesting list's order: by plot, then bed, the row without a plot
 *  last. */
const harvestRowsData: HarvestSheetRow[] = [
  sheetRow({
    key: "lambs-lettuce",
    article: "Lamb's lettuce",
    shares: amount("16", ",75", "33,5"),
    resellers: amount("4", ",00", "8,0"),
    amountPerPu: { whole: "0", fraction: ",50" },
    crate: "E1",
    note: "Dry leaves only",
    plot: "Greenhouse 1",
    bed: "2",
  }),
  sheetRow({
    key: "purslane",
    article: "Purslane",
    resellers: amount("3", ",00", "6,0"),
    amountPerPu: { whole: "0", fraction: ",50" },
    crate: "E1",
    plot: "Greenhouse 1",
    bed: "4",
  }),
  sheetRow({
    key: "radishes",
    article: "Radishes",
    unitLabel: "bunch",
    shares: amount("120", ",0"),
    plot: "North field",
  }),
  sheetRow({
    key: "parsley",
    article: "Parsley",
    unitLabel: "bunch",
    resellers: amount("20", ",0", "2,0"),
    amountPerPu: { whole: "10", fraction: ",0" },
    crate: "E2",
  }),
];

/** The rows without a plot or a bed. */
const rowsOnNoPlot = harvestRowsData.map((row) => ({ ...row, plot: "", bed: "" }));

const renderHarvestingList = (props: Partial<HarvestingListPDFProps> = {}) =>
  render(
    <HarvestingListPDF
      rows={harvestRowsData}
      variationsTotals={[
        { id: "veg-s", size: "S", shareTypeName: "Vegetables", totalQuantity: 28 },
        { id: "veg-m", size: "M", shareTypeName: "Vegetables", totalQuantity: 61 },
      ]}
      crates={[
        { crate_name: "E1", quantity: 53 },
        { crate_name: "E2", quantity: 12 },
      ]}
      showsResellers
      tenant={{ name: "Sunny Acre Farm", logoUrl: "https://example.test/logo.png" }}
      year={2026}
      week={49}
      dayName="MONDAY"
      t={t}
      {...props}
    />,
  );

const { sheet } = pdfTheme.colors;

/** The table's rows, each never split across pages. */
const harvestRows = (container: HTMLElement) =>
  Array.from(container.querySelectorAll<HTMLElement>("[data-wrap='false']"));
/** The plots' headings: the blocks repeated on every page whose name stands
 *  behind a bar. */
const plotHeadingBlocks = (container: HTMLElement) =>
  Array.from(container.querySelectorAll<HTMLElement>("[data-fixed='true']")).filter(
    (block) => styleOf(block.firstElementChild).borderLeftWidth === 3,
  );
/** The plots' names, in their order. */
const plotHeadings = (container: HTMLElement) =>
  plotHeadingBlocks(container).map((heading) => heading.firstElementChild!.textContent);
const cellsOf = (row: Element) =>
  Array.from(row.children, (cell) => cell.textContent);
const harvestRowOf = (container: HTMLElement, article: string) =>
  harvestRows(container).find((row) => row.firstElementChild?.textContent === article)!;
/** The labels and counts of a summary group, by the group's title. */
const countsUnder = (title: string) =>
  Array.from(screen.getByText(title).nextElementSibling!.children, (count) => count.textContent);
/** The first table's column labels. */
const columnLabels = () => screen.getAllByText("Note")[0]!.parentElement!;

/** The width the note column keeps: the page's width between its margins,
 *  less the widths of the other columns. */
function noteRoom(container: HTMLElement, pageWidth: number) {
  const page = container.querySelector("[data-pdf='page']")!;
  const margins = 2 * Number(styleOf(page).paddingHorizontal);
  const labels = Array.from(columnLabels().children);
  const others = labels.reduce((sum, label) => sum + Number(styleOf(label).width ?? 0), 0);
  return pageWidth - margins - others;
}

// A4's long side in points.
const A4_LONG_SIDE = 841.89;

describe("HarvestingListPDF", () => {
  it("heads an A4 page with the farm, the list's name and its week, day and year", () => {
    const { container } = renderHarvestingList();
    expect(container.querySelector("[data-pdf='page']")).toHaveAttribute("data-size", "A4");
    expect(container.querySelector("[data-pdf='image']")).toHaveAttribute(
      "src",
      "https://example.test/logo.png",
    );
    for (const text of ["Sunny Acre Farm", "Harvest list", "KW", "49", "MONDAY", "2026"]) {
      expect(screen.getByText(text)).toBeInTheDocument();
    }
  });

  it("prints a farm that sells to resellers on a landscape page, its two amounts side by side", () => {
    const { container } = renderHarvestingList({ showsResellers: true });
    expect(container.querySelector("[data-pdf='page']")).toHaveAttribute(
      "data-orientation",
      "landscape",
    );
    expect(styleOf(screen.getAllByText("For shares")[0]!)).toMatchObject({ width: 128 });
    expect(styleOf(screen.getAllByText("For resellers")[0]!)).toMatchObject({ width: 128 });
    // With the bed shown too.
    expect(noteRoom(container, A4_LONG_SIDE)).toBeGreaterThan(160);
  });

  it("prints a farm that doesn't sell to resellers on a landscape page too, the note taking the resellers' column's room", () => {
    const { container } = renderHarvestingList({ showsResellers: false });
    expect(container.querySelector("[data-pdf='page']")).toHaveAttribute(
      "data-orientation",
      "landscape",
    );
    expect(screen.queryByText("For resellers")).toBeNull();
    expect(styleOf(screen.getAllByText("To harvest")[0]!)).toMatchObject({ width: 128 });
    // With the bed shown too.
    expect(noteRoom(container, A4_LONG_SIDE)).toBeGreaterThan(280);
    const lambsLettuce = harvestRowOf(container, "Lamb's lettuce");
    expect(styleOf(lambsLettuce.firstElementChild)).toMatchObject({ width: 104 });
  });

  it("names the list, its week and day in the foot, with the page counted through the document", () => {
    renderHarvestingList();
    expect(screen.getByText("Harvest list · KW 49/2026 · MONDAY")).toBeInTheDocument();
    expect(screen.getByText("Page 2 of 5")).toBeInTheDocument();
  });

  it("sums up the harvest crates to bring and, right of them, the boxes to pack per size, each in a green frame", () => {
    renderHarvestingList();
    expect(countsUnder("Needed harvest crates")).toEqual(["E1 53", "E2 12"]);
    expect(countsUnder("Boxes to pack")).toEqual(["S 28", "M 61"]);
    const crates = screen.getByText("Needed harvest crates").parentElement!;
    const boxes = screen.getByText("Boxes to pack").parentElement!;
    expect(crates.nextElementSibling).toBe(boxes);
    for (const group of [crates, boxes]) {
      expect(styleOf(group)).toMatchObject({ borderWidth: 0.75, borderColor: sheet.accent });
    }
  });

  it("names each size's share type where the boxes are of more than one", () => {
    renderHarvestingList({
      variationsTotals: [
        { id: "veg-m", size: "M", shareTypeName: "Vegetables", totalQuantity: 25 },
        { id: "bread-m", size: "M", shareTypeName: "Bread", totalQuantity: 12 },
      ],
    });
    expect(countsUnder("Boxes to pack")).toEqual(["Vegetables M 25", "Bread M 12"]);
  });

  it("names a size that has a name by its name", () => {
    renderHarvestingList({
      variationsTotals: [
        { id: "veg-s", size: "S", sizeName: "Family box", shareTypeName: "Vegetables", totalQuantity: 28 },
        { id: "veg-m", size: "M", sizeName: "", shareTypeName: "Vegetables", totalQuantity: 61 },
      ],
    });
    expect(countsUnder("Boxes to pack")).toEqual(["Family box 28", "M 61"]);
  });

  it("keeps the crates' group as wide as its title needs beside sizes with names", () => {
    const cratesGroup = () =>
      styleOf(screen.getByText("Needed harvest crates").parentElement);
    const { unmount } = renderHarvestingList();
    expect(cratesGroup().flexShrink).toBe(1);
    unmount();

    renderHarvestingList({
      variationsTotals: [
        { id: "veg-s", size: "S", sizeName: "Family box", shareTypeName: "Vegetables", totalQuantity: 28 },
      ],
    });
    expect(cratesGroup()).toMatchObject({ flexShrink: 0, maxWidth: "50%" });
  });

  it("leaves a summary group without counts out, and the summary without any", () => {
    const { unmount } = renderHarvestingList({ crates: [] });
    expect(screen.queryByText("Needed harvest crates")).toBeNull();
    expect(countsUnder("Boxes to pack")).toEqual(["S 28", "M 61"]);
    unmount();

    renderHarvestingList({ variationsTotals: [], crates: [] });
    expect(screen.queryByText("Boxes to pack")).toBeNull();
    expect(screen.getByText("Lamb's lettuce")).toBeInTheDocument();
  });

  it("heads each plot's table with the plot's name over its column labels, repeated on every page the plot runs over", () => {
    const { container } = renderHarvestingList();
    const blocks = plotHeadingBlocks(container);
    expect(blocks).toHaveLength(3);
    // The name stands out: large and bold behind a green bar.
    expect(styleOf(screen.getByText("Greenhouse 1"))).toMatchObject({ fontSize: 12, fontWeight: 700 });
    expect(styleOf(blocks[0]!.firstElementChild)).toMatchObject({ borderLeftColor: sheet.accent });
    for (const block of blocks) {
      const labels = block.lastElementChild!;
      expect(labels.textContent).toBe(
        "Vegetables and fruitsFor sharesFor resellersPer PUCrateNoteBed no.Done",
      );
      expect(styleOf(labels)).toMatchObject({ borderBottomColor: sheet.accent });
      // Fixed with its heading, not on its own.
      expect(labels).not.toHaveAttribute("data-fixed");
    }
  });

  it("repeats one table's column labels on every page where no row names a plot", () => {
    renderHarvestingList({ rows: rowsOnNoPlot });
    expect(screen.getAllByText("Note")).toHaveLength(1);
    expect(columnLabels()).toHaveAttribute("data-fixed", "true");
  });

  it("prints a row's article, amounts with their PUs, amount per PU, crate, note and bed, and a tick box", () => {
    const { container } = renderHarvestingList();
    const row = harvestRowOf(container, "Lamb's lettuce");
    expect(cellsOf(row)).toEqual([
      "Lamb's lettuce",
      "33,5PU(16,75 kg)",
      "8,0PU(4,00 kg)",
      "0,50kg/PU",
      "E1",
      "Dry leaves only",
      "2",
      "",
    ]);
    expect(styleOf(row.lastElementChild!.firstElementChild)).toMatchObject({
      borderColor: sheet.tick,
    });
  });

  it("prints the rows plot by plot under the plot's name, the rows without a plot last", () => {
    const { container } = renderHarvestingList();
    expect(plotHeadings(container)).toEqual([
      "PlotGreenhouse 1",
      "PlotNorth field",
      "No plot",
    ]);
    expect(harvestRows(container).map((row) => row.firstElementChild!.textContent)).toEqual([
      "Lamb's lettuce",
      "Purslane",
      "Radishes",
      "Parsley",
    ]);
  });

  it("prints one table without headings, and without the bed column, when no row names a plot or a bed", () => {
    const { container } = renderHarvestingList({ rows: rowsOnNoPlot });
    expect(plotHeadings(container)).toEqual([]);
    expect(columnLabels().textContent).toBe(
      "Vegetables and fruitsFor sharesFor resellersPer PUCrateNoteDone",
    );
    expect(cellsOf(harvestRowOf(container, "Lamb's lettuce"))).toEqual([
      "Lamb's lettuce",
      "33,5PU(16,75 kg)",
      "8,0PU(4,00 kg)",
      "0,50kg/PU",
      "E1",
      "Dry leaves only",
      "",
    ]);
  });

  it("decides on the plot headings and the bed column each on its own", () => {
    const { container, unmount } = renderHarvestingList({
      rows: harvestRowsData.map((row) => ({ ...row, bed: "" })),
    });
    expect(plotHeadings(container)).toHaveLength(3);
    expect(columnLabels().textContent).toBe(
      "Vegetables and fruitsFor sharesFor resellersPer PUCrateNoteDone",
    );
    unmount();

    const other = renderHarvestingList({
      rows: harvestRowsData.map((row) => ({ ...row, plot: "" })),
    });
    expect(plotHeadings(other.container)).toEqual([]);
    expect(columnLabels().textContent).toBe(
      "Vegetables and fruitsFor sharesFor resellersPer PUCrateNoteBed no.Done",
    );
  });

  it("rules each row off in grey and each table's last one in green", () => {
    const { container } = renderHarvestingList();
    const ruleUnder = (article: string) =>
      styleOf(harvestRowOf(container, article)).borderBottomColor;
    expect(ruleUnder("Lamb's lettuce")).toBe(sheet.rowRule);
    for (const article of ["Purslane", "Radishes", "Parsley"]) {
      expect(ruleUnder(article)).toBe(sheet.accent);
    }
  });

  it("leads an amount with its PUs, bold and flush right, the amount after them quieter", () => {
    const { container } = renderHarvestingList();
    const row = harvestRowOf(container, "Lamb's lettuce");
    const packagingUnits = within(row).getByText("33,5");
    expect(styleOf(packagingUnits)).toMatchObject({
      fontWeight: 600,
      color: sheet.ink,
    });
    expect(styleOf(packagingUnits.parentElement)).toMatchObject({
      minWidth: 25.5,
      alignItems: "flex-end",
    });
    expect(styleOf(within(row).getByText("(16,75 kg)"))).toMatchObject({
      color: sheet.secondary,
    });
  });

  it("prints a grey dash where a row has no amount, amount per PU, crate, note or bed", () => {
    const { container } = renderHarvestingList();
    expect(cellsOf(harvestRowOf(container, "Parsley"))).toEqual([
      "Parsley",
      "—",
      "2,0PU(20,0 bunch)",
      "10,0bunch/PU",
      "E2",
      "—",
      "—",
      "",
    ]);
    // An amount without PUs prints a dash where they stand.
    expect(cellsOf(harvestRowOf(container, "Radishes"))).toEqual([
      "Radishes",
      "—(120,0 bunch)",
      "—",
      "—",
      "—",
      "—",
      "—",
      "",
    ]);
    const crate = harvestRowOf(container, "Radishes").children[4]!.firstElementChild;
    expect(styleOf(crate)).toMatchObject({ color: sheet.secondary });
  });

  it("leaves the resellers' column out for a farm that doesn't sell to them, its shares' amount titled as the harvest", () => {
    const { container } = renderHarvestingList({ showsResellers: false });
    expect(columnLabels().textContent).toBe(
      "Vegetables and fruitsTo harvestPer PUCrateNoteBed no.Done",
    );
    expect(cellsOf(harvestRowOf(container, "Lamb's lettuce"))).toEqual([
      "Lamb's lettuce",
      "33,5PU(16,75 kg)",
      "0,50kg/PU",
      "E1",
      "Dry leaves only",
      "2",
      "",
    ]);
  });

  it("keeps every row from splitting across pages", () => {
    const { container } = renderHarvestingList();
    expect(harvestRows(container)).toHaveLength(4);
    for (const row of harvestRows(container)) {
      expect(row).toHaveAttribute("data-wrap", "false");
    }
  });
});

const items: ArticleAmountTickItem[] = [
  {
    id: 1,
    computed_article_with_size: "Carrots (large)",
    computed_total_amount_text: "12,50",
    computed_unit_label: "kg",
    note: "Remove the leaves",
  },
  {
    id: 2,
    computed_article_with_size: "Leek",
    computed_total_amount_text: "3,0",
    computed_unit_label: "bunch",
  },
  {
    id: 3,
    computed_article_with_size: "Red cabbage",
    computed_total_amount_text: "",
    computed_unit_label: "pcs",
  },
];

const tickListProps = {
  data: items,
  tenant: { name: "Sunny Acre Farm", logoUrl: "https://example.test/logo.png" },
  year: 2026,
  week: 49,
  dayName: "TUESDAY",
  decimalChar: ",",
  t,
};

/** The tick list's column labels, which repeat on every page. */
const tickListLabels = (container: HTMLElement) =>
  container.querySelector("[data-fixed='true']")!;

describe("ArticleAmountTickListPDF", () => {
  it("heads a portrait A4 page with the farm, the list's name and its week, day and year", () => {
    const { container } = render(
      <ArticleAmountTickListPDF {...tickListProps} titleKey="commissioning.washing_list" />,
    );
    const page = container.querySelector("[data-pdf='page']")!;
    expect(page).toHaveAttribute("data-orientation", "portrait");
    expect(page).toHaveAttribute("data-size", "A4");
    expect(container.querySelector("[data-pdf='image']")).toHaveAttribute(
      "src",
      "https://example.test/logo.png",
    );
    for (const text of ["Sunny Acre Farm", "Washing list", "KW", "49", "TUESDAY", "2026"]) {
      expect(screen.getByText(text)).toBeInTheDocument();
    }
  });

  it("names the list, its week and day in the foot, with the page counted through the document", () => {
    render(<ArticleAmountTickListPDF {...tickListProps} titleKey="commissioning.washing_list" />);
    expect(screen.getByText("Washing list · KW 49/2026 · TUESDAY")).toBeInTheDocument();
    expect(screen.getByText("Page 2 of 5")).toBeInTheDocument();
  });

  it("repeats the column labels on every page under a green rule", () => {
    const { container } = render(
      <ArticleAmountTickListPDF {...tickListProps} titleKey="commissioning.washing_list" />,
    );
    expect(tickListLabels(container).textContent).toBe("Vegetables and fruitsAmountNoteDone");
    expect(styleOf(tickListLabels(container))).toMatchObject({
      borderBottomColor: sheet.accent,
    });
  });

  it("prints a row per article with its amount cut at the decimal mark, its unit, its note and a tick box", () => {
    const { container } = render(
      <ArticleAmountTickListPDF {...tickListProps} titleKey="commissioning.washing_list" />,
    );
    const rows = rowsOf(container);
    expect(rows.map((row) => cellsOf(row))).toEqual([
      ["Carrots (large)", "12,50kg", "Remove the leaves", ""],
      ["Leek", "3,0bunch", "", ""],
      ["Red cabbage", "—", "", ""],
    ]);
    const carrots = rows[0] as HTMLElement;
    expect(styleOf(within(carrots).getByText("12").parentElement)).toMatchObject({
      minWidth: 48,
      alignItems: "flex-end",
    });
    expect(styleOf(within(carrots).getByText(",50"))).toMatchObject({ minWidth: 21 });
    expect(styleOf(rows[1]!.lastElementChild!.firstElementChild)).toMatchObject({
      borderColor: sheet.tick,
    });
  });

  it("prints a grey dash where an article has nothing to do, and rules the last row in green", () => {
    const { container } = render(
      <ArticleAmountTickListPDF {...tickListProps} titleKey="commissioning.washing_list" />,
    );
    const rows = rowsOf(container);
    expect(styleOf(within(rows[2] as HTMLElement).getByText("—"))).toMatchObject({
      color: sheet.secondary,
    });
    expect(styleOf(rows[0]!).borderBottomColor).toBe(sheet.rowRule);
    expect(styleOf(rows[2]!).borderBottomColor).toBe(sheet.accent);
  });

  it("prints just the column labels for an empty list", () => {
    const { container } = render(
      <ArticleAmountTickListPDF
        {...tickListProps}
        data={[]}
        titleKey="commissioning.washing_list"
      />,
    );
    expect(rowsOf(container)).toHaveLength(0);
    expect(screen.getByText("Vegetables and fruits")).toBeInTheDocument();
  });
});

describe("WashingListPDF / CleaningListPDF", () => {
  it("the washing list prints under the washing list's title", () => {
    const { container } = render(<WashingListPDF {...tickListProps} />);
    expect(screen.getByText("Washing list")).toBeInTheDocument();
    expect(rowsOf(container)[0]!.textContent).toContain("12,50kg");
  });

  it("the cleaning list prints under the cleaning list's title", () => {
    render(<CleaningListPDF {...tickListProps} dayName="FRIDAY" />);
    expect(screen.getByText("Cleaning list")).toBeInTheDocument();
    expect(screen.getByText("Cleaning list · KW 49/2026 · FRIDAY")).toBeInTheDocument();
  });
});
