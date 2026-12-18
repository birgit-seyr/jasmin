/**
 * InvoicePDFGenerator: the invoice shows with the payment QR code when one can
 * be built, and without it when building it fails.
 */
import { render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const { generatePaymentQRCodeMock, pdfProps } = vi.hoisted(() => ({
  generatePaymentQRCodeMock: vi.fn(),
  pdfProps: { last: null as Record<string, unknown> | null },
}));

vi.mock("@react-pdf/renderer", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@react-pdf/renderer")>()),
  PDFViewer: ({ children }: { children?: ReactNode }) => (
    <div data-testid="pdf-viewer">{children}</div>
  ),
}));

const invoice = {
  id: "inv-1",
  prefix: "RE",
  number: 7,
  date: "2026-03-05",
  reseller_name: "Corner Shop",
  is_finalized: true,
  sum_netto: "10.00",
  sum_brutto: "11.90",
  tax_breakdown: [],
  line_items: [],
  crate_items: [],
  file: "https://media.test/invoice-7.pdf",
  xml_file: "https://media.test/invoice-7.xml",
};

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningInvoicesRetrieve: () => ({
    data: invoice,
    isLoading: false,
    error: null,
  }),
}));

vi.mock("@hooks/index", () => ({
  useDateFormat: () => ({ dateFormat: "DD.MM.YYYY" }),
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    tenant: { name: "Green Farm", iban: "DE02120300000000202051" },
  });
  return { useTenant: () => ({ ...tenant, bioLogoUrl: null }) };
});

vi.mock("@hooks/configuration/useTenantLanguageT", () => {
  const farmT = (key: string) => `farm:${key}`;
  return { useTenantLanguageT: () => farmT };
});

vi.mock("../resellerPdfContext", () => ({
  useResellerPdfContext: () => ({}),
}));

vi.mock("../../qrcodeGenerator", () => ({
  generatePaymentQRCode: generatePaymentQRCodeMock,
}));

vi.mock("../InvoicePDF", () => ({
  default: (props: Record<string, unknown>) => {
    pdfProps.last = props;
    return <div data-testid="invoice-pdf" />;
  },
}));

import InvoicePDFGenerator from "../InvoicePDFGenerator";

beforeEach(() => {
  generatePaymentQRCodeMock.mockReset();
  pdfProps.last = null;
});

describe("InvoicePDFGenerator", () => {
  it("shows the invoice with the payment QR code for its total", async () => {
    generatePaymentQRCodeMock.mockResolvedValue("data:image/png;base64,qr");
    render(<InvoicePDFGenerator invoiceId="inv-1" viewMode />);

    await waitFor(() =>
      expect(pdfProps.last?.qrCodeDataUrl).toBe("data:image/png;base64,qr"),
    );
    expect(generatePaymentQRCodeMock).toHaveBeenCalledWith(
      { prefix: "RE", invoice_number: 7, total_brutto: 11.9 },
      expect.objectContaining({
        iban: "DE02120300000000202051",
        beneficiary: "Green Farm",
      }),
      expect.any(Function),
    );
  });

  it("shows the invoice without a QR code when building it fails", async () => {
    generatePaymentQRCodeMock.mockRejectedValue(new Error("bad payload"));
    render(<InvoicePDFGenerator invoiceId="inv-1" viewMode />);

    await waitFor(() => expect(generatePaymentQRCodeMock).toHaveBeenCalled());
    expect(screen.getByTestId("invoice-pdf")).toBeInTheDocument();
    expect(pdfProps.last?.qrCodeDataUrl).toBeNull();
  });
});
