/**
 * PurchaseListPDF: the week's purchases to order, an article a row, with the
 * amount per PU and the PUs to order cut at their decimal marks.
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
import { buildPurchaseSheetRows } from "@features/commissioning/utils/purchaseSheet";
import PurchaseListPDF, { type PurchaseListPDFProps } from "../PurchaseListPDF";
import { pdfTheme } from "../pdfTheme";

const LABELS: Record<string, string> = {
  "commissioning.KW": "KW",
  "commissioning.pu": "PU",
  "commissioning.purchase_list": "Purchase list",
  "common.page": "Page",
  "common.of": "of",
};
const t = ((key: string, values?: Record<string, unknown>) =>
  values ? `${key} ${JSON.stringify(values)}` : (LABELS[key] ?? key)) as unknown as TFunction;
const { sheet } = pdfTheme.colors;

const rows = buildPurchaseSheetRows(
  [
    {
      id: "pears",
      computed_article_with_size: "Pears (large)",
      computed_unit_label: "kg",
      amount_per_pu: "12.50",
      computed_total_purchase_list_amount: 2,
      note: "Conference",
    },
    {
      id: "ginger",
      computed_article_with_size: "Ginger",
      computed_unit_label: "kg",
      amount_per_pu: null,
      computed_total_purchase_list_amount: 0,
      note: null,
    },
  ],
  { format: (value, decimals) => value.toFixed(decimals).replace(".", ","), decimalChar: "," },
);

const renderList = (props: Partial<PurchaseListPDFProps> = {}) =>
  render(
    <PurchaseListPDF
      rows={rows}
      tenant={{ name: "Sunny Acre Farm", logoUrl: null }}
      year={2026}
      week={49}
      nextWeek={null}
      supplier={null}
      t={t}
      {...props}
    />,
  );

const rowOf = (article: string) =>
  screen.getByText(article).closest<HTMLElement>("[data-wrap='false']")!;

describe("PurchaseListPDF", () => {
  it("heads a portrait A4 page with the farm, the list's name, its week and year", () => {
    const { container } = renderList();
    const page = container.querySelector("[data-pdf='page']")!;
    expect(page).toHaveAttribute("data-size", "A4");
    expect(page).toHaveAttribute("data-orientation", "portrait");
    for (const text of ["Sunny Acre Farm", "Purchase list", "KW", "49", "2026"]) {
      expect(screen.getByText(text)).toBeInTheDocument();
    }
    expect(screen.getByText("Purchase list · KW 49/2026")).toBeInTheDocument();
    expect(screen.getByText("Page 2 of 5")).toBeInTheDocument();
  });

  it("names the supplier and next week under the title, and both weeks in the foot", () => {
    renderList({ supplier: "Green Farm", nextWeek: { year: 2026, week: 50 } });
    expect(
      screen.getByText(
        'Green Farm · commissioning.purchase_list_with_next_week {"week":"50"}',
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Purchase list · KW 49+50/2026")).toBeInTheDocument();
  });

  it("names next week by its own year in the last week of a year", () => {
    renderList({ week: 53, nextWeek: { year: 2027, week: 1 } });
    expect(
      screen.getByText('commissioning.purchase_list_with_next_week {"week":"1/2027"}'),
    ).toBeInTheDocument();
    expect(screen.getByText("Purchase list · KW 53/2026+1/2027")).toBeInTheDocument();
  });

  it("prints an article's amount per PU and the PUs to order, cut at the decimal mark, and its note", () => {
    renderList();
    const pears = rowOf("Pears (large)");
    expect(
      Array.from(pears.children, (cell) => cell.textContent),
    ).toEqual(["Pears (large)", "12,50kg/PU", "2,00PU", "Conference"]);
    expect(styleOf(within(pears).getByText("12").parentElement)).toMatchObject({
      minWidth: 42,
      alignItems: "flex-end",
    });
    expect(styleOf(within(pears).getByText("2"))).toMatchObject({ fontWeight: 700 });
  });

  it("prints the amount to order in the article's unit where no amount per PU is known", () => {
    renderList({
      rows: [
        {
          key: "oranges",
          article: "Oranges",
          unitLabel: "kg",
          amountPerPu: null,
          packagingUnits: null,
          amountInUnit: { whole: "60", fraction: ",00" },
          note: "",
        },
      ],
    });
    expect(Array.from(rowOf("Oranges").children, (cell) => cell.textContent)).toEqual([
      "Oranges",
      "—",
      "60,00kg",
      "",
    ]);
  });

  it("prints a grey dash where an article has no amount per PU or nothing to order", () => {
    renderList();
    expect(Array.from(rowOf("Ginger").children, (cell) => cell.textContent)).toEqual([
      "Ginger",
      "—",
      "—",
      "",
    ]);
    expect(styleOf(within(rowOf("Ginger")).getAllByText("—")[0]!)).toMatchObject({
      color: sheet.secondary,
    });
  });

  it("repeats the column labels on every page and rules the last row in green", () => {
    const { container } = renderList();
    expect(container.querySelector("[data-fixed='true']")!.textContent).toBe(
      "commissioning.vegetables_and_fruitscommissioning.amount_per_pucommissioning.ordered_amount_purchasing_listcommissioning.note",
    );
    expect(styleOf(rowOf("Pears (large)")).borderBottomColor).toBe(sheet.rowRule);
    expect(styleOf(rowOf("Ginger")).borderBottomColor).toBe(sheet.accent);
  });
});
