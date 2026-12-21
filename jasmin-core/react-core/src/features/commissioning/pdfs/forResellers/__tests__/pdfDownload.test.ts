/**
 * downloadInvoiceDocument: a finalized invoice downloads as its e-PDF, and its
 * stored PDF opens wherever no e-PDF can be had.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  eInvoice: vi.fn(),
  downloadBlob: vi.fn(),
  openStoredPdf: vi.fn(),
}));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  commissioningInvoicesEInvoicePdfRetrieve: mocks.eInvoice,
}));
vi.mock("@shared/utils", () => ({
  downloadBlob: mocks.downloadBlob,
  openStoredPdf: mocks.openStoredPdf,
}));

import { downloadInvoiceDocument } from "../pdfDownload";

beforeEach(() => {
  Object.values(mocks).forEach((mock) => mock.mockReset());
});

describe("downloadInvoiceDocument", () => {
  it("downloads the e-PDF of an invoice stored with its XML", async () => {
    const blob = new Blob(["%PDF"]);
    mocks.eInvoice.mockResolvedValue(blob);

    const fellBack = await downloadInvoiceDocument("inv-1", "/media/inv-1.pdf", true, "Rechnung-RE-1.pdf");

    expect(fellBack).toBe(false);
    expect(mocks.downloadBlob).toHaveBeenCalledWith(blob, "Rechnung-RE-1.pdf");
    expect(mocks.openStoredPdf).not.toHaveBeenCalled();
  });

  it("opens the stored PDF of an invoice stored without its XML", async () => {
    const fellBack = await downloadInvoiceDocument("inv-1", "/media/inv-1.pdf", false, "Rechnung-RE-1.pdf");

    expect(fellBack).toBe(false);
    expect(mocks.eInvoice).not.toHaveBeenCalled();
    expect(mocks.openStoredPdf).toHaveBeenCalledWith("/media/inv-1.pdf");
  });

  it("opens the stored PDF, and says it fell back, when the e-PDF can't be built", async () => {
    mocks.eInvoice.mockRejectedValue(new Error("invoice.e_invoice_failed"));

    const fellBack = await downloadInvoiceDocument("inv-1", "/media/inv-1.pdf", true, "Rechnung-RE-1.pdf");

    expect(fellBack).toBe(true);
    expect(mocks.downloadBlob).not.toHaveBeenCalled();
    expect(mocks.openStoredPdf).toHaveBeenCalledWith("/media/inv-1.pdf");
  });
});
