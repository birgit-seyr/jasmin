/**
 * The two packing lists of a delivery day: everything to load, a group per
 * share option (CommissioningListPackingPDF), and what each station gets
 * loose, a page per station (PackingListBulkPDF).
 */
import { render, screen, within } from "@testing-library/react";
import type { TFunction } from "i18next";
import { describe, expect, it, vi } from "vitest";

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
import CommissioningListPackingPDF, {
  type CommissioningListPackingPDFProps,
} from "../CommissioningListPackingPDF";
import PackingListBulkPDF, { type PackingListBulkPDFProps } from "../PackingListBulkPDF";
import { pdfTheme } from "../pdfTheme";

const LABELS: Record<string, string> = {
  "common.page": "Page",
  "common.of": "of",
  "commissioning.KW": "KW",
  "commissioning.commissioning_list_packing": "Packing list",
  "commissioning.packing_list_bulk": "Loose packing list",
  "commissioning.vegetables_and_fruits": "Vegetables and fruits",
  "commissioning.total_amount": "Total",
  "commissioning.size": "Size",
  "commissioning.note": "Note",
  "commissioning.done": "Done",
  "commissioning.delivery_station": "Delivery station",
};
const t = ((key: string) => LABELS[key] ?? key) as unknown as TFunction;

const { sheet } = pdfTheme.colors;

const TENANT = { name: "Sunny Acre Farm", logoUrl: "https://example.test/logo.png" };

/** The rows, each never split across pages. */
const rowsOf = (container: HTMLElement) =>
  Array.from(container.querySelectorAll<HTMLElement>("[data-wrap='false']"));
const cellsOf = (row: Element) => Array.from(row.children, (cell) => cell.textContent);
/** The column labels, each set repeating on every page its rows run over
 *  (the foot repeats too, but stands on no green rule). */
const labelRows = (container: HTMLElement) =>
  Array.from(container.querySelectorAll<HTMLElement>("[data-fixed='true']")).filter(
    (element) => styleOf(element).borderBottomColor === sheet.accent,
  );

const VEGETABLES = {
  label: "Vegetables",
  rows: [
    { id: "carrots", share_article_name: "Carrots", unit_label: "bunch", size_label: "", total_amount_text: "18,0" },
    { id: "potatoes", share_article_name: "Potatoes", unit_label: "kg", size_label: "small", total_amount_text: "176,00" },
  ],
};
const FRUIT = {
  label: "Fruit",
  rows: [{ id: "apples", share_article_name: "Apples", unit_label: "kg", size_label: "", total_amount_text: "25,00" }],
};

const renderPacking = (props: Partial<CommissioningListPackingPDFProps> = {}) =>
  render(
    <CommissioningListPackingPDF
      groups={[VEGETABLES, FRUIT]}
      tenant={TENANT}
      year={2026}
      week={41}
      dayName="TUESDAY"
      decimalChar=","
      showSize={false}
      t={t}
      {...props}
    />,
  );

describe("CommissioningListPackingPDF", () => {
  it("heads a portrait A4 page with the farm, the list's name and its week, day and year, and names them in the foot", () => {
    const { container } = renderPacking();
    expect(container.querySelector("[data-pdf='page']")).toHaveAttribute("data-orientation", "portrait");
    for (const text of ["Sunny Acre Farm", "Packing list", "41", "TUESDAY", "2026"]) {
      expect(screen.getByText(text)).toBeInTheDocument();
    }
    expect(screen.getByText("Packing list · KW 41/2026 · TUESDAY")).toBeInTheDocument();
    expect(screen.getByText("Page 2 of 5")).toBeInTheDocument();
  });

  it("names each share option in its group's column labels when there are several", () => {
    const { container } = renderPacking();
    expect(labelRows(container).map((labels) => labels.textContent)).toEqual([
      "VegetablesTotalDone",
      "FruitTotalDone",
    ]);
    expect(styleOf(screen.getByText("Vegetables"))).toMatchObject({ fontWeight: 700, color: sheet.ink });
  });

  it("labels the articles' column instead for a farm with one share option, and leaves out an option without rows", () => {
    const { container } = renderPacking({ groups: [VEGETABLES, { label: "Eggs", rows: [] }] });
    expect(labelRows(container).map((labels) => labels.textContent)).toEqual([
      "Vegetables and fruitsTotalDone",
    ]);
    expect(screen.queryByText("Eggs")).toBeNull();
  });

  it("prints each article with its total cut at the decimal mark, its unit and a tick box, the group's last row ruled in green", () => {
    const { container } = renderPacking();
    const rows = rowsOf(container);
    expect(rows.map((row) => cellsOf(row))).toEqual([
      ["Carrots", "18,0bunch", ""],
      ["Potatoes", "176,00kg", ""],
      ["Apples", "25,00kg", ""],
    ]);
    expect(styleOf(within(rows[1]!).getByText("176").parentElement)).toMatchObject({ minWidth: 48 });
    expect(styleOf(rows[0]!).borderBottomColor).toBe(sheet.rowRule);
    expect(styleOf(rows[1]!).borderBottomColor).toBe(sheet.accent);
  });

  it("adds the size column when the farm shows sizes", () => {
    const { container } = renderPacking({ showSize: true });
    expect(labelRows(container)[0]!.textContent).toBe("VegetablesSizeTotalDone");
    expect(cellsOf(rowsOf(container)[1]!)).toEqual(["Potatoes", "small", "176,00kg", ""]);
  });

  it("leaves the week out of the head and the foot while none is chosen", () => {
    renderPacking({ week: null, dayName: "" });
    expect(screen.queryByText("KW")).toBeNull();
    // The title in the head, and alone in the foot.
    expect(screen.getAllByText("Packing list")).toHaveLength(2);
  });
});

const FARM_SHOP = {
  deliveryStationName: "Farm shop",
  data: [
    { id: 1, share_article_name: "Pears", unit_label: "kg", size_label: "medium", total_amount_text: "3,30", note: "" },
    { id: 2, share_article_name: "Apples", unit_label: "kg", size_label: "medium", total_amount_text: "6,60", note: "Topaz" },
  ],
};
const MARKET = {
  deliveryStationName: "Market",
  data: [{ id: 3, share_article_name: "Leeks", unit_label: "pcs", size_label: "", total_amount_text: "", note: "" }],
};

const renderBulk = (props: Partial<PackingListBulkPDFProps> = {}) =>
  render(
    <PackingListBulkPDF
      pages={[FARM_SHOP, MARKET]}
      tenant={TENANT}
      year={2026}
      week={41}
      dayName="TUESDAY"
      decimalChar=","
      showSize
      t={t}
      {...props}
    />,
  );

/** A loose row's lines, the article's and one per backup, each as its cells. */
const linesOf = (row: HTMLElement) => Array.from(row.children, cellsOf);

describe("PackingListBulkPDF", () => {
  it("prints a page per station, each headed by the list and naming its station", () => {
    const { container } = renderBulk();
    const pages = Array.from(container.querySelectorAll<HTMLElement>("[data-pdf='page']"));
    expect(pages).toHaveLength(2);
    expect(within(pages[0]!).getByText("Loose packing list")).toBeInTheDocument();
    expect(within(pages[0]!).getByText("Delivery station")).toBeInTheDocument();
    expect(within(pages[0]!).getByText("Farm shop")).toBeInTheDocument();
    expect(within(pages[1]!).getByText("Market")).toBeInTheDocument();
  });

  it("names the list, its week and day in the foot, with the station's pages counted after its name", () => {
    const { container } = renderBulk();
    const [farmShop] = container.querySelectorAll<HTMLElement>("[data-pdf='page']");
    expect(within(farmShop!).getByText("Loose packing list · KW 41/2026 · TUESDAY")).toBeInTheDocument();
    expect(within(farmShop!).getByText("Farm shop · Page 1 of 2")).toBeInTheDocument();
  });

  it("prints each article with its size, its total cut at the decimal mark, its note and a tick box", () => {
    const { container } = renderBulk();
    expect(labelRows(container)[0]!.textContent).toBe(
      "Vegetables and fruitsSizeTotalNoteDone",
    );
    expect(rowsOf(container).flatMap(linesOf)).toEqual([
      ["Pears", "medium", "3,30kg", "", ""],
      ["Apples", "medium", "6,60kg", "Topaz", ""],
      ["Leeks", "", "—", "", ""],
    ]);
    expect(styleOf(within(rowsOf(container)[0]!).getByText("3").parentElement)).toMatchObject({
      minWidth: 60,
    });
  });

  it("prints an article's backup under it, unbroken, with one tick box and the row's rule below both", () => {
    const quinces = {
      share_article_name: "Quinces",
      unit: "PCS",
      size: "L",
      unit_label: "pcs",
      size_label: "large",
      total_amount_text: "12,0",
    };
    const [pears, apples] = FARM_SHOP.data;
    const { container } = renderBulk({
      pages: [{ ...FARM_SHOP, data: [{ ...pears!, backups: [quinces] }, apples!] }],
    });
    const [withBackup, last] = rowsOf(container);
    expect(linesOf(withBackup!)).toEqual([
      ["Pears", "medium", "3,30kg", "", ""],
      ["commissioning.backup: Quinces", "large", "12,0pcs"],
    ]);
    expect(styleOf(withBackup!).borderBottomColor).toBe(sheet.rowRule);
    expect(linesOf(last!)).toHaveLength(1);
    expect(styleOf(last!).borderBottomColor).toBe(sheet.accent);
  });

  it("leaves the size column out when the farm doesn't show sizes", () => {
    const { container } = renderBulk({ showSize: false });
    expect(labelRows(container)[0]!.textContent).toBe("Vegetables and fruitsTotalNoteDone");
    expect(linesOf(rowsOf(container)[1]!)).toEqual([["Apples", "6,60kg", "Topaz", ""]]);
  });
});
