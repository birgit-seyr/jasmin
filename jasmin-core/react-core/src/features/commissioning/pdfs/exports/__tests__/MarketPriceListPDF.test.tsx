/**
 * MarketPriceListPDF: the week's market price list, one section per product
 * group, a price that changed since last week in bold.
 */
import { render, screen } from "@testing-library/react";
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
import MarketPriceListPDF, {
  type MarketPriceListPDFProps,
} from "../MarketPriceListPDF";
import { pdfTheme } from "../pdfTheme";

const t = ((key: string) => key) as unknown as TFunction;
const { sheet } = pdfTheme.colors;

const GROUPS: MarketPriceListPDFProps["groups"] = [
  {
    label: "4 Apples",
    number: 4,
    name: "Apples",
    rows: [
      { id: "p-1", plu_number: 101, name: "Elstar apple DE", price_text: "3,49 €", unit_label: "kg", is_changed: true },
      { id: "p-2", plu_number: 102, name: "Topaz apple", price_text: "2,99 €", unit_label: "kg", is_changed: false },
    ],
  },
  { label: "9 Leafy greens", number: 9, name: "Leafy greens", rows: [] },
  {
    label: "No product group",
    number: null,
    name: "No product group",
    rows: [
      { id: "p-3", plu_number: 300, name: "Rye bread", price_text: "4,20 €", unit_label: "St.", is_changed: false },
    ],
  },
];

const renderList = (props: Partial<MarketPriceListPDFProps> = {}) =>
  render(
    <MarketPriceListPDF
      groups={GROUPS}
      tenant={{ name: "Sunny Acre Farm", logoUrl: "https://example.test/logo.png" }}
      year={2026}
      week={46}
      t={t}
      {...props}
    />,
  );

const rowOf = (name: string) => screen.getByText(name).closest("[data-wrap='false']")!;

describe("MarketPriceListPDF", () => {
  it("heads the page with the farm, the list's name and its week and year", () => {
    const { container } = renderList();
    expect(container.querySelector("[data-pdf='image']")).toHaveAttribute(
      "src",
      "https://example.test/logo.png",
    );
    for (const text of ["Sunny Acre Farm", "commissioning.KW", "46", "2026"]) {
      expect(screen.getByText(text)).toBeInTheDocument();
    }
    expect(screen.getAllByText("commissioning.market_price_list")).toHaveLength(1);
    expect(
      screen.getByText("commissioning.market_price_list · commissioning.KW 46/2026"),
    ).toBeInTheDocument();
  });

  it("prints what the list was narrowed to under its title", () => {
    renderList({ subtitle: "Changed prices only · 4 Apples" });
    expect(screen.getByText("Changed prices only · 4 Apples")).toBeInTheDocument();
  });

  it("heads each product group that has prices with its number and name, repeated on every page the group runs over", () => {
    renderList();
    const apples = screen.getByText("Apples").parentElement!;
    expect(apples.textContent).toBe("4Apples");
    expect(apples.parentElement).toHaveAttribute("data-fixed", "true");
    expect(styleOf(apples.firstElementChild)).toMatchObject({ color: sheet.accent });
    expect(screen.getByText("No product group").parentElement!.textContent).toBe(
      "No product group",
    );
    expect(screen.queryByText("Leafy greens")).not.toBeInTheDocument();
  });

  it("prints one row of column labels, repeated on each page, above all groups", () => {
    renderList();
    const labels = screen.getAllByText("commissioning.plu_number");
    expect(labels).toHaveLength(1);
    expect(labels[0]!.closest("[data-fixed='true']")?.textContent).toBe(
      "commissioning.plu_numbercommissioning.market_labelcommissioning.gross_price",
    );
  });

  it("prints a row's PLU, name, and price per unit", () => {
    renderList();
    expect(rowOf("Topaz apple").textContent).toBe("102Topaz apple2,99 €/kg");
    expect(rowOf("Rye bread").textContent).toBe("300Rye bread4,20 €/St.");
  });

  it("prints a changed price in bold, the others plain, and says what bold means", () => {
    renderList();
    expect(styleOf(rowOf("Elstar apple DE")).fontWeight).toBe(700);
    expect(styleOf(rowOf("Topaz apple")).fontWeight).toBe(400);
    expect(
      screen.getByText("commissioning.market_price_list_changed_legend"),
    ).toBeInTheDocument();
  });

  it("leaves the legend out when no price changed", () => {
    renderList({
      groups: [
        {
          ...GROUPS[0]!,
          rows: GROUPS[0]!.rows.map((row) => ({ ...row, is_changed: false })),
        },
      ],
    });
    expect(
      screen.queryByText("commissioning.market_price_list_changed_legend"),
    ).not.toBeInTheDocument();
  });

  it("rules a group's last row in green, its others in grey", () => {
    renderList();
    expect(styleOf(rowOf("Elstar apple DE")).borderBottomColor).toBe(sheet.rowRule);
    expect(styleOf(rowOf("Topaz apple")).borderBottomColor).toBe(sheet.accent);
    expect(styleOf(rowOf("Rye bread")).borderBottomColor).toBe(sheet.accent);
  });
});
