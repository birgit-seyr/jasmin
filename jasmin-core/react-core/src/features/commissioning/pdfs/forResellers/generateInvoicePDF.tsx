import { loadTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import { commissioningInvoicesRetrieve } from "@shared/api/generated/commissioning/commissioning";
import axiosService from "@shared/services/api";
import { generatePaymentQRCode } from "../qrcodeGenerator";
import { generateZUGFeRDXML } from "../zugferd";
import { isCreditNote } from "./creditNote";
import { buildResellerPdfContext } from "./resellerPdfContext";
import {
  buildBankDetails,
  buildInvoicePdfData,
  resolvePaymentTerms,
} from "./resellerPdfData";

/**
 * Standalone function to generate invoice PDF + XML and upload both
 * to the backend. Called after finalization succeeds.
 *
 * ``@react-pdf/renderer`` and the ``InvoicePDF`` document component are
 * dynamic-imported inside the function body. The module still reaches
 * ``@react-pdf`` statically, through ``pdfBase`` (the XML builder takes its
 * helpers from there), so a caller that has to stay light imports this module
 * dynamically, as ``InvoicePDFButton`` does.
 */
export async function generateAndUploadInvoicePDF(
  invoiceId: string,
  tenant: Record<string, unknown> | null,
  getSetting: (key: string) => unknown,
  logoUrl: string | null | undefined,
  bioLogoUrl?: string | null,
): Promise<void> {
  const invoiceData = await commissioningInvoicesRetrieve(invoiceId);

  // Skip if already has stored files
  if (invoiceData.file) {
    return;
  }

  const t = await loadTenantLanguageT(tenant);
  const bankDetails = buildBankDetails(tenant);
  const invoicePdfData = buildInvoicePdfData(invoiceData, bankDetails);

  const { tenantSettings, footerSettings, currencySymbol, lineSettings } =
    await buildResellerPdfContext({
      tenant,
      getSetting,
      logoUrl,
      bioLogoUrl,
      docType: "invoice",
    });
  // ISO currency code for the embedded ZUGFeRD XML (the printed symbol
  // comes from ``currencySymbol`` above). Defaults to ``"EUR"``.
  const currencyCode = (getSetting("currency") as string) || "EUR";
  const dateFormat = (getSetting("date_format") as string) || "DD.MM.YYYY";

  // Per-invoice payment terms (per-reseller → tenant → hard-coded fallback).
  const paymentTerms = resolvePaymentTerms(invoiceData, getSetting);

  const qrCode = await generatePaymentQRCode(
    {
      prefix: invoicePdfData.invoice.prefix,
      invoice_number: invoicePdfData.invoice.invoice_number,
      total_brutto: invoicePdfData.totals.brutto,
    },
    bankDetails,
    t,
  );

  // LAZY IMPORTS — both @react-pdf/renderer and the InvoicePDF document
  // template load only when this function is actually called. Parallel
  // since they're independent.
  const [{ pdf }, { default: InvoicePDF }] = await Promise.all([
    import("@react-pdf/renderer"),
    import("./InvoicePDF"),
  ]);

  const pdfDocument = (
    <InvoicePDF
      data={invoicePdfData}
      t={t}
      qrCodeDataUrl={qrCode}
      bankDetails={bankDetails}
      footerSettings={footerSettings}
      lineSettings={lineSettings}
      tenantSettings={tenantSettings}
      currencySymbol={currencySymbol}
      dateFormat={dateFormat}
      paymentTerms={paymentTerms}
    />
  );

  // A storno / correction is stored (and emailed) as "Storno-Rechnung-…",
  // not "Rechnung-…", so the reseller's cancellation attachment isn't named
  // like a regular invoice.
  const docLabel = isCreditNote(invoicePdfData.invoice.document_type)
    ? t("commissioning.storno_invoice_title")
    : t("commissioning.invoice");
  const fileName = `${docLabel}-${invoicePdfData.invoice.prefix}-${invoicePdfData.invoice.invoice_number}.pdf`;
  const xmlFileName = `${docLabel}-${invoicePdfData.invoice.prefix}-${invoicePdfData.invoice.invoice_number}.xml`;

  // Generate PDF blob and XML string
  const pdfBlob = await pdf(pdfDocument).toBlob();
  const xmlString = generateZUGFeRDXML(
    invoicePdfData,
    bankDetails,
    tenantSettings,
    t,
    currencyCode,
    paymentTerms,
  );
  const xmlBlob = new Blob([xmlString], { type: "text/xml" });

  // Upload both to backend
  const formData = new FormData();
  formData.append("file", pdfBlob, fileName);
  formData.append("xml_file", xmlBlob, xmlFileName);
  await axiosService.post(
    `/api/commissioning/invoices/${invoiceId}/upload_pdf/`,
    formData,
    { headers: { "Content-Type": "multipart/form-data" } },
  );
}
