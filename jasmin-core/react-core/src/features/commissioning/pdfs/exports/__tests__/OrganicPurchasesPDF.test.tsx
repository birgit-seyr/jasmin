/**
 * OrganicPurchasesPDF: the organic and in-conversion goods bought in a period,
 * for the organic inspection.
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
  const { pdfDomPrimitives } =
    await import("@features/commissioning/pdfs/__tests__/pdfDomPrimitives");
  return {
    ...(await importOriginal<typeof import("@react-pdf/renderer")>()),
    ...pdfDomPrimitives(),
  };
});

import { styleOf } from "@features/commissioning/pdfs/__tests__/pdfDomPrimitives";
import OrganicPurchasesPDF, {
  type PrintedPurchase,
} from "../OrganicPurchasesPDF";
import { pdfTheme } from "../pdfTheme";

const TEXT = "commissioning.organic_purchases_pdf";
const SUPPLIER_TEXT = "resellers.certificates_pdf";
const IN_CONVERSION = "commissioning.organic.in_conversion";
const PERIOD = "01.09.2026 – 30.09.2026 (KW 36–40)";
const t = ((key: string, values?: Record<string, unknown>) =>
  values
    ? `${key} ${Object.values(values).join(" ")}`
    : key) as unknown as TFunction;

const CARROTS: PrintedPurchase = {
  key: "0",
  week: "36/2026",
  article: "Karotten (klein)",
  inConversion: false,
  amount: "12,50",
  unit: "kg",
  supplier: "Gemüsebau Gruber",
  controlNumber: "DE-ÖKO-006",
  certificateNumber: "Z-2026",
  certificateMissing: false,
};

const PURCHASES: PrintedPurchase[] = [
  CARROTS,
  {
    ...CARROTS,
    key: "1",
    week: "37/2026",
    article: "Äpfel",
    inConversion: true,
    amount: "30",
    unit: "Stück",
    supplier: "Obsthof Maier",
    controlNumber: "",
    certificateNumber: "",
  },
  {
    ...CARROTS,
    key: "2",
    week: "38/2026",
    article: "Zwiebeln",
    supplier: "",
    controlNumber: "",
    certificateNumber: "",
    certificateMissing: true,
  },
];

const renderList = (purchases = PURCHASES) =>
  render(
    <OrganicPurchasesPDF
      purchases={purchases}
      tenant={{ name: "Sunny Acre Farm", logoUrl: null }}
      period={PERIOD}
      asOf="05.10.2026"
      decimalChar=","
      t={t}
    />,
  );

const rowOf = (article: string) =>
  screen.getByText(article).closest("[data-wrap='false']")!;

describe("OrganicPurchasesPDF", () => {
  it("heads the page with the farm, the title, the period and the note on the status", () => {
    renderList();

    expect(screen.getByText("Sunny Acre Farm")).toBeInTheDocument();
    expect(screen.getByText(`${TEXT}.title`)).toBeInTheDocument();
    expect(screen.getByText(PERIOD)).toBeInTheDocument();
    expect(screen.getByText(`${TEXT}.note 05.10.2026`)).toBeInTheDocument();
    expect(screen.getByText(`${TEXT}.title · ${PERIOD}`)).toBeInTheDocument();
  });

  it("repeats the column labels on every page", () => {
    renderList();

    expect(
      screen
        .getByText("commissioning.share_article")
        .closest("[data-fixed='true']")!.textContent,
    ).toBe(
      [
        "commissioning.share_article",
        `${SUPPLIER_TEXT}.supplier`,
        "commissioning.KW",
        "commissioning.amount",
        `${SUPPLIER_TEXT}.certificate_number`,
      ].join(""),
    );
  });

  it("prints a purchase's article, supplier, week, amount and certificate", () => {
    renderList();

    expect(rowOf("Karotten (klein)").textContent).toBe(
      "Karotten (klein)Gemüsebau Gruber" +
        `${SUPPLIER_TEXT}.control_number DE-ÖKO-00636/202612,50kgZ-2026`,
    );
  });

  it("marks only the goods in conversion, and says which numbers a supplier lacks", () => {
    renderList();

    expect(rowOf("Äpfel").textContent).toBe(
      `Äpfel${IN_CONVERSION}Obsthof Maier` +
        `${SUPPLIER_TEXT}.control_number ${SUPPLIER_TEXT}.without_control_number37/202630Stück` +
        `${SUPPLIER_TEXT}.without_number`,
    );
    expect(screen.getAllByText(IN_CONVERSION)).toHaveLength(1);
  });

  it("prints no control number where no supplier is recorded", () => {
    renderList();

    expect(rowOf("Zwiebeln").textContent).toBe(
      `Zwiebeln${TEXT}.without_supplier38/202612,50kg${TEXT}.without_certificate`,
    );
  });

  it("prints a missing certificate in red, but not one without a number", () => {
    renderList();
    const { certificate, sheet } = pdfTheme.colors;

    expect(
      styleOf(screen.getByText(`${TEXT}.without_certificate`)).color,
    ).toBe(certificate.missing);
    expect(
      styleOf(screen.getByText(`${SUPPLIER_TEXT}.without_number`)).color,
    ).toBe(sheet.secondary);
  });

  it("says so where nothing organic was bought in the period", () => {
    renderList([]);

    expect(screen.getByText(`${TEXT}.none`)).toBeInTheDocument();
    expect(screen.getByText("commissioning.share_article")).toBeInTheDocument();
  });
});
