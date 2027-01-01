/**
 * The delivery note and invoice PDFs the browser stores once a document is
 * finalized: both are written in the farm's language, file names included, and
 * none is stored while that language can't be loaded. What the documents print
 * is covered elsewhere, so the PDF renderer and the data builders are stubbed.
 */
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { loadTenantLanguageT, generatePaymentQRCode, upload, rendered, invoice } = vi.hoisted(
  () => ({
    loadTenantLanguageT: vi.fn(),
    generatePaymentQRCode: vi.fn(),
    upload: vi.fn(),
    rendered: [] as Record<string, unknown>[],
    invoice: { prefix: "RE", invoice_number: 12, document_type: "invoice" },
  }),
);

vi.mock("@hooks/configuration/useTenantLanguageT", () => ({ loadTenantLanguageT }));

vi.mock("@shared/services/api", () => ({
  default: { post: (...args: unknown[]) => upload(...args) },
}));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  commissioningInvoicesRetrieve: async (id: string) => ({ id, file: null }),
  commissioningDeliveryNotesRetrieve: async (id: string) => ({ id, file: null }),
}));

vi.mock("@react-pdf/renderer", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@react-pdf/renderer")>()),
  pdf: (document: ReactElement<Record<string, unknown>>) => {
    rendered.push(document.props);
    return { toBlob: async () => new Blob(["pdf"]) };
  },
}));

vi.mock("../InvoicePDF", () => ({ default: () => null }));
vi.mock("../DeliveryNotePDF", () => ({ default: () => null }));
vi.mock("../resellerPdfContext", () => ({ buildResellerPdfContext: async () => ({}) }));
vi.mock("../../qrcodeGenerator", () => ({ generatePaymentQRCode }));
vi.mock("../../zugferd", () => ({ generateZUGFeRDXML: () => "<xml/>" }));
vi.mock("../resellerPdfData", () => ({
  buildBankDetails: () => ({}),
  resolvePaymentTerms: () => ({}),
  buildInvoicePdfData: () => ({ invoice, totals: { brutto: 10 } }),
  buildDeliveryNotePdfData: () => ({
    deliveryNote: { prefix: "LS", delivery_note_number: 31 },
  }),
}));

import { generateAndUploadDeliveryNotePDF } from "../generateDeliveryNotePDF";
import { generateAndUploadInvoicePDF } from "../generateInvoicePDF";

const FARM = { tenant_language: "fr" };
const noSetting = () => undefined;

const storeInvoice = () => generateAndUploadInvoicePDF("inv-12", FARM, noSetting, null);
const storeDeliveryNote = () => generateAndUploadDeliveryNotePDF("dn-31", FARM, noSetting, null);

const uploadedFileName = (field: string) =>
  ((upload.mock.calls[0]![1] as FormData).get(field) as File).name;

beforeEach(() => {
  rendered.length = 0;
  invoice.document_type = "invoice";
  upload.mockReset().mockResolvedValue(undefined);
  generatePaymentQRCode.mockReset().mockResolvedValue(null);
  loadTenantLanguageT.mockReset().mockResolvedValue((key: string) => `farm:${key}`);
});

describe("stored reseller documents", () => {
  it("writes an invoice and its e-invoice file name in the farm's language", async () => {
    await storeInvoice();

    expect(loadTenantLanguageT).toHaveBeenCalledWith(FARM);
    const t = rendered[0]!.t as (key: string) => string;
    expect(t("commissioning.amount")).toBe("farm:commissioning.amount");
    expect(uploadedFileName("file")).toBe("farm:commissioning.invoice-RE-12.pdf");
    expect(uploadedFileName("xml_file")).toBe("farm:commissioning.invoice-RE-12.xml");
  });

  it("names both files of a storno as one", async () => {
    invoice.document_type = "storno";

    await storeInvoice();

    expect(uploadedFileName("file")).toBe("farm:commissioning.storno_invoice_title-RE-12.pdf");
    expect(uploadedFileName("xml_file")).toBe("farm:commissioning.storno_invoice_title-RE-12.xml");
  });

  it.each([
    ["the farm's currency", "CHF", "CHF"],
    ["the euro when the farm has set none", undefined, "EUR"],
  ])("makes an invoice and its payment QR code in %s", async (_case, setting, currency) => {
    const getSetting = (key: string) => (key === "currency" ? setting : undefined);

    await generateAndUploadInvoicePDF("inv-12", FARM, getSetting, null);

    expect(generatePaymentQRCode.mock.calls[0]![0]).toMatchObject({ currency });
    expect(rendered[0]!.currencyCode).toBe(currency);
  });

  it("writes a delivery note in the farm's language", async () => {
    await storeDeliveryNote();

    expect(loadTenantLanguageT).toHaveBeenCalledWith(FARM);
    const t = rendered[0]!.t as (key: string) => string;
    expect(t("commissioning.amount")).toBe("farm:commissioning.amount");
    expect(uploadedFileName("file")).toBe("farm:commissioning.delivery_note-LS-31.pdf");
  });

  it("makes one PDF of a delivery note for two calls at once", async () => {
    await Promise.all([storeDeliveryNote(), storeDeliveryNote()]);

    expect(rendered).toHaveLength(1);
    expect(upload).toHaveBeenCalledTimes(1);

    // The next call reads the delivery note again instead of the finished run.
    await storeDeliveryNote();
    expect(upload).toHaveBeenCalledTimes(2);
  });

  it("tries a delivery note's PDF again after it failed for every waiting call", async () => {
    upload.mockRejectedValueOnce(new Error("connection lost"));

    const calls = await Promise.allSettled([storeDeliveryNote(), storeDeliveryNote()]);
    expect(calls.map(({ status }) => status)).toEqual(["rejected", "rejected"]);

    await expect(storeDeliveryNote()).resolves.toBeUndefined();
    expect(upload).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["invoice", storeInvoice],
    ["delivery note", storeDeliveryNote],
  ])("stores no %s while the farm's language can't be loaded", async (_document, store) => {
    loadTenantLanguageT.mockRejectedValue(new Error("no farm language"));

    await expect(store()).rejects.toThrow("no farm language");
    expect(upload).not.toHaveBeenCalled();
  });
});
