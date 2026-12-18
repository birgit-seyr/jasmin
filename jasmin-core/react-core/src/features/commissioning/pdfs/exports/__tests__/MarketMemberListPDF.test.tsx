/**
 * MarketMemberListPDF: the current members for the market stand, one row each
 * with a box to tick.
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
import MarketMemberListPDF from "../MarketMemberListPDF";
import { pdfTheme } from "../pdfTheme";

const t = ((key: string, values?: Record<string, unknown>) =>
  values ? `${key} ${JSON.stringify(values)}` : key) as unknown as TFunction;
const { sheet } = pdfTheme.colors;

const MEMBERS = [
  { id: "m-1", last_name: "Abel", first_name: "Jana", member_number: 12 },
  { id: "m-2", last_name: "Arndt", first_name: "Tom", member_number: 3 },
  { id: "m-3", last_name: "Bauer", first_name: "Lisa", member_number: 45 },
];

const renderList = () =>
  render(
    <MarketMemberListPDF
      members={MEMBERS}
      tenant={{ name: "Sunny Acre Farm", logoUrl: null }}
      asOf="12.11.2026"
      t={t}
    />,
  );

const rowOf = (name: string) => screen.getByText(name).closest("[data-wrap='false']")!;
const asOf = 'commissioning.market_member_list_as_of {"date":"12.11.2026"}';

describe("MarketMemberListPDF", () => {
  it("heads the page with the farm, the list's name and the day it is as of", () => {
    renderList();
    expect(screen.getByText("Sunny Acre Farm")).toBeInTheDocument();
    expect(screen.getByText("commissioning.market_member_list")).toBeInTheDocument();
    expect(screen.getByText(asOf)).toBeInTheDocument();
    expect(
      screen.getByText(`commissioning.market_member_list · ${asOf}`),
    ).toBeInTheDocument();
  });

  it("prints each member in the given order, without initial letters beside the names", () => {
    renderList();
    const rows = screen
      .getAllByText(/^(Abel|Arndt|Bauer)$/)
      .map((name) => rowOf(name.textContent!).textContent);
    expect(rows).toEqual(["AbelJana12", "ArndtTom3", "BauerLisa45"]);
  });

  it("gives each member a box to tick", () => {
    renderList();
    for (const name of ["Abel", "Bauer"]) {
      const cells = [...rowOf(name).children];
      expect(cells).toHaveLength(4);
      expect(styleOf(cells[3]!.firstElementChild)).toMatchObject({
        borderColor: sheet.tick,
      });
    }
  });

  it("rules off a new initial more firmly than the names of one initial, and the last name in green", () => {
    renderList();
    expect(styleOf(rowOf("Abel")).borderBottomColor).toBe(sheet.rowRule);
    expect(styleOf(rowOf("Arndt")).borderBottomColor).toBe(sheet.groupRule);
    expect(styleOf(rowOf("Bauer")).borderBottomColor).toBe(sheet.accent);
  });
});
