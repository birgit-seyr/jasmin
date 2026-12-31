/**
 * SellerCertificatesPDF: the suppliers and their organic certificates for the
 * organic inspection.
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
    Link: ({ src, children }: { src: string; children?: React.ReactNode }) => (
      <a href={src}>{children}</a>
    ),
  };
});

import { styleOf } from "@features/commissioning/pdfs/__tests__/pdfDomPrimitives";
import { pdfTheme } from "../pdfTheme";
import SellerCertificatesPDF, {
  type PrintedSeller,
} from "../SellerCertificatesPDF";

const TEXT = "resellers.certificates_pdf";
const t = ((key: string, values?: Record<string, unknown>) =>
  values
    ? `${key} ${Object.values(values).join(" ")}`
    : key) as unknown as TFunction;

const SELLERS: PrintedSeller[] = [
  {
    id: "gruber",
    name: "Gemüsebau Gruber",
    isActive: true,
    controlNumber: "DE-ÖKO-006",
    details: ["Anna Gruber", "Feldweg 4, 04109 Leipzig"],
    certificate: {
      number: "Z-2026",
      link: "https://certificates.example/2026",
      validity: "05.01.2026 – 03.01.2027",
      state: "valid",
    },
  },
  {
    id: "maier",
    name: "Obsthof Maier",
    isActive: false,
    controlNumber: "",
    details: [],
    certificate: {
      number: "",
      link: "",
      validity: "06.01.2025 – 04.01.2026",
      state: "expired",
    },
  },
  {
    id: "berger",
    name: "Hofkäserei Berger",
    isActive: true,
    controlNumber: "DE-ÖKO-007",
    details: [],
    certificate: null,
  },
];

const renderList = (sellers = SELLERS) =>
  render(
    <SellerCertificatesPDF
      sellers={sellers}
      tenant={{ name: "Sunny Acre Farm", logoUrl: null }}
      asOf="15.06.2026"
      t={t}
    />,
  );

const rowOf = (name: string | RegExp) =>
  screen.getByText(name).closest("[data-wrap='false']")!;

describe("SellerCertificatesPDF", () => {
  it("heads the page with the farm and the title, and names the day in the footer", () => {
    renderList();

    expect(screen.getByText("Sunny Acre Farm")).toBeInTheDocument();
    expect(screen.getByText(`${TEXT}.title`)).toBeInTheDocument();
    expect(
      screen.getByText(`${TEXT}.title · ${TEXT}.as_of 15.06.2026`),
    ).toBeInTheDocument();
  });

  it("prints a supplier's details, control number and certificate with its period and state", () => {
    renderList();

    expect(rowOf("Gemüsebau Gruber").textContent).toBe(
      "Gemüsebau GruberAnna GruberFeldweg 4, 04109 LeipzigDE-ÖKO-006" +
        `Z-2026${TEXT}.open_link05.01.2026 – 03.01.2027${TEXT}.state.valid`,
    );
    expect(screen.getByText(`${TEXT}.open_link`)).toHaveAttribute(
      "href",
      "https://certificates.example/2026",
    );
  });

  it("says what a supplier lacks, and marks one the farm no longer buys from", () => {
    renderList();

    expect(rowOf(/Obsthof Maier/).textContent).toBe(
      `Obsthof Maier (${TEXT}.inactive)${TEXT}.without_control_number` +
        `${TEXT}.without_number06.01.2025 – 04.01.2026${TEXT}.state.expired`,
    );
    expect(rowOf("Hofkäserei Berger").textContent).toBe(
      `Hofkäserei BergerDE-ÖKO-007${TEXT}.without_certificate`,
    );
  });

  it("prints in red what isn't valid on the day", () => {
    renderList();
    const { certificate, sheet } = pdfTheme.colors;

    expect(styleOf(screen.getByText(`${TEXT}.state.valid`)).color).toBe(
      sheet.accent,
    );
    for (const text of ["state.expired", "without_certificate"]) {
      expect(styleOf(screen.getByText(`${TEXT}.${text}`)).color).toBe(
        certificate.missing,
      );
    }
  });

  it("says so where there is no organic supplier to print", () => {
    renderList([]);

    expect(screen.getByText(`${TEXT}.none`)).toBeInTheDocument();
  });
});
