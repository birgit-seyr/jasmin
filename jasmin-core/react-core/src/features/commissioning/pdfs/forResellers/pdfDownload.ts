/**
 * Shared download flows for the stored reseller invoice documents, used by both
 * ``InvoicePDFButton`` (lazy) and ``InvoicePDFGenerator`` (eager). Each
 * component keeps its own loading/error UI; only the download mechanics +
 * filename live here.
 */

import type { TFunction } from "i18next";
import { commissioningInvoicesEInvoicePdfRetrieve } from "@shared/api/generated/commissioning/commissioning";
import { downloadBlob, openStoredPdf } from "@shared/utils";
import { isCreditNote } from "./pdfBase";

// Relocated to the shared utils layer (it only opens a stored URL, no
// @react-pdf deps). Re-exported here so existing reseller-PDF importers keep
// working; new callers should import from "@shared/utils".
export { openStoredPdf } from "@shared/utils";

/** Canonical reseller-document PDF filename: ``<Label>-<prefix>-<number>.pdf``.
 * A storno / correction is labeled "Storno-Rechnung", not "Rechnung", so a
 * cancellation isn't named like a regular invoice. */
export function invoicePdfFilename(
  t: TFunction,
  prefix: string | number | null | undefined,
  number: string | number | null | undefined,
  documentType?: string | null,
): string {
  const label = isCreditNote(documentType)
    ? t("commissioning.storno_invoice_title")
    : t("commissioning.invoice");
  return `${label}-${prefix}-${number}.pdf`;
}

/** Canonical reseller delivery-note PDF filename: ``<Label>-<prefix>-<number>.pdf``.
 * Mirrors ``invoicePdfFilename`` (delivery notes have no storno variant). Kept
 * next to it so both reseller-document filenames live in one place. */
export function deliveryNotePdfFilename(
  t: TFunction,
  prefix: string | number | null | undefined,
  number: string | number | null | undefined,
): string {
  return `${t("commissioning.delivery_note")}-${prefix}-${number}.pdf`;
}

/**
 * The invoice's factur-x (ZUGFeRD) e-invoice PDF — the "e-PDF" — as the server
 * keeps it: one PDF/A-3 that carries its XML. Throws on a failed request; a
 * caller reads the server's reason with ``readBlobErrorBody``. Split out from
 * ``downloadZugferd`` so the bulk-ZIP flow can collect the blob without
 * triggering a per-file browser download.
 */
export function fetchZugferdBlob(invoiceId: string): Promise<Blob> {
  return commissioningInvoicesEInvoicePdfRetrieve(invoiceId);
}

/** Download the invoice's e-PDF (see ``fetchZugferdBlob``). */
export async function downloadZugferd(
  invoiceId: string,
  filename: string,
): Promise<void> {
  downloadBlob(await fetchZugferdBlob(invoiceId), filename);
}

/**
 * Download a finalized invoice's e-PDF. An invoice stored without its XML, or
 * one whose e-PDF the server can't build, opens its stored PDF instead, so the
 * document stays reachable. Resolves ``true`` when it fell back that way after
 * a failed e-PDF, for the caller to say so.
 */
export async function downloadInvoiceDocument(
  invoiceId: string,
  storedFileUrl: string,
  hasXml: boolean,
  filename: string,
): Promise<boolean> {
  if (!hasXml) {
    openStoredPdf(storedFileUrl);
    return false;
  }
  try {
    await downloadZugferd(invoiceId, filename);
    return false;
  } catch {
    openStoredPdf(storedFileUrl);
    return true;
  }
}
