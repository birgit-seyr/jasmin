/**
 * Per-document data mapping for the reseller PDFs (invoice / delivery note /
 * offer).
 *
 * The invoice/DN ``pdfData`` object, the ``bankDetails`` block, the totals,
 * the per-invoice payment-terms cascade and the address block of an offer are
 * shared here by the upload helpers (``generate*PDF.tsx``) and the offer's
 * generator (``OfferPDFGenerator.tsx``, whose page maps its resellers) so the
 * wire shape lives in exactly one place.
 *
 * ``buildInvoicePdfData`` takes the backend's authoritative ``tax_breakdown`` +
 * ``sum_netto`` / ``sum_brutto`` (quantized ROUND_HALF_UP per VAT rate — see
 * apps/commissioning/models/mixin.py) instead of re-deriving money on the
 * client, so the printed / ZUGFeRD totals match the persisted, legally-binding
 * document to the cent.
 */

import dayjs from "dayjs";
import type {
  DeliveryNoteReseller,
  InvoiceReseller,
  OfferSendingStatus,
} from "@shared/api/generated/models";
import i18n from "@shared/i18n";
import type { DeliveryNotePDFData } from "./DeliveryNotePDF";
import type { InvoicePDFData } from "./InvoicePDF";
import type { PaymentTerms } from "./paymentTerms";
import {
  taxBreakdownFromBackend,
  type LineItemBase,
  type ResellerInfo,
  type Totals,
} from "./pdfBase";

export interface BankDetails {
  iban: string;
  bic: string;
  beneficiary: string;
}

type GetSetting = (key: string, defaultValue?: unknown) => unknown;

/** The address block of a reseller's offer. */
export function offerResellerInfo(reseller: OfferSendingStatus): ResellerInfo {
  return {
    reseller_name: reseller.name ?? "",
    reseller_address: reseller.address ?? "",
    reseller_zip: reseller.zip_code ?? "",
    reseller_city: reseller.city ?? "",
    reseller_uid: reseller.uid || undefined,
  };
}

/** Tenant bank/beneficiary block for the invoice footer + QR + ZUGFeRD XML.
 * The Tenant model has NO plain ``bic`` column — the BIC lives in
 * ``sepa_creditor_bic`` (reading ``tenant.bic`` yields an empty BIC in every
 * EPC QR code and drops the BICID from the ZUGFeRD XML). */
export function buildBankDetails(
  tenant: Record<string, unknown> | null | undefined,
): BankDetails {
  return {
    iban: (tenant?.iban as string) || "",
    bic: (tenant?.sepa_creditor_bic as string) || "",
    beneficiary: (tenant?.name as string) || "",
  };
}

/**
 * Per-invoice payment terms. The days run to the invoice's stored due date,
 * which the email and the reminders state too; an invoice without one (a
 * draft) takes the reseller's terms, then the tenant setting, then 14. The
 * Skonto is the reseller's own. A finalized invoice states the two dates
 * stored with it, in the date format the caller prints the invoice in.
 */
export function resolvePaymentTerms(
  invoiceRecord: InvoiceReseller | null | undefined,
  getSetting: GetSetting,
  dateFormat = "DD.MM.YYYY",
): PaymentTerms {
  const daysToDueDate =
    invoiceRecord?.due_date && invoiceRecord.date
      ? dayjs(invoiceRecord.due_date).diff(dayjs(invoiceRecord.date), "day")
      : null;
  const statedDate = (date: string | null | undefined): string | null =>
    invoiceRecord?.is_finalized && date ? dayjs(date).format(dateFormat) : null;
  return {
    payableUntil: statedDate(invoiceRecord?.due_date),
    earlyPaymentDiscountUntil: statedDate(
      invoiceRecord?.early_payment_discount_until,
    ),
    days:
      daysToDueDate ??
      invoiceRecord?.reseller_payment_terms_in_days ??
      (getSetting("payment_terms_reseller_in_days") as number | undefined) ??
      14,
    earlyPaymentDiscountPercent:
      invoiceRecord?.reseller_early_payment_discount_percent != null
        ? Number(invoiceRecord.reseller_early_payment_discount_percent)
        : null,
    earlyPaymentDiscountDays:
      invoiceRecord?.reseller_early_payment_discount_days ?? null,
  };
}

const toCents = (n: number) => Math.round(n * 100);

/**
 * Map a fetched invoice (the generated ``InvoiceReseller`` payload) to the
 * ``InvoicePDFData`` the PDF renders. Per-rate tax + totals come from the
 * backend's authoritative fields (see module docstring), NOT re-derived.
 */
export function buildInvoicePdfData(
  invoiceData: InvoiceReseller,
  bankDetails: BankDetails,
): InvoicePDFData {
  const lineItems: LineItemBase[] = [...(invoiceData.line_items ?? [])];
  const crateItems: LineItemBase[] = [...(invoiceData.crate_items ?? [])];

  // An invoice without its VAT rows must not be stored or sent.
  const taxBreakdown = taxBreakdownFromBackend(invoiceData.tax_breakdown);
  if (!taxBreakdown) {
    throw new Error(i18n.t("common.error_loading_data"));
  }
  const netto =
    invoiceData.sum_netto != null
      ? Number(invoiceData.sum_netto)
      : taxBreakdown.reduce((sum, group) => sum + group.netto, 0);
  const brutto =
    invoiceData.sum_brutto != null
      ? Number(invoiceData.sum_brutto)
      : taxBreakdown.reduce((sum, group) => sum + group.brutto, 0);
  // Cents-exact difference (both inputs are 2dp) keeps binary-float noise out
  // of the QR amount + ZUGFeRD XML.
  const totals: Totals = {
    netto,
    tax: (toCents(brutto) - toCents(netto)) / 100,
    brutto,
  };

  return {
    invoice: {
      prefix: invoiceData.prefix,
      invoice_number: invoiceData.number ?? undefined,
      invoice_date: invoiceData.date ?? undefined,
      reseller_name: invoiceData.reseller_name,
      reseller_name2: invoiceData.reseller_name2,
      reseller_address: invoiceData.reseller_address,
      reseller_zip: invoiceData.reseller_zip,
      reseller_city: invoiceData.reseller_city,
      reseller_country: invoiceData.reseller_country,
      reseller_uid: invoiceData.reseller_uid,
      corresponding_delivery_notes:
        invoiceData.corresponding_delivery_notes || "-",
      first_delivery_date: invoiceData.first_delivery_date,
      last_delivery_date: invoiceData.last_delivery_date,
      is_finalized: invoiceData.is_finalized,
      finalized_at: invoiceData.finalized_at,
      company_name: bankDetails.beneficiary,
      document_hash: invoiceData.document_hash ?? "",
      document_type: invoiceData.document_type as string | undefined,
      cancels_invoice_number: invoiceData.cancels_invoice_number,
      correction_reason: invoiceData.correction_reason,
    },
    lineItems,
    crateItems,
    taxBreakdown,
    totals,
  };
}

/**
 * Map a fetched delivery note (generated ``DeliveryNoteReseller`` payload) to
 * its ``DeliveryNotePDFData``. Delivery notes carry no totals / tax.
 */
export function buildDeliveryNotePdfData(
  deliveryNoteData: DeliveryNoteReseller,
): DeliveryNotePDFData {
  return {
    deliveryNote: {
      prefix: deliveryNoteData.prefix,
      delivery_note_number: deliveryNoteData.number ?? undefined,
      delivery_note_date: deliveryNoteData.date ?? undefined,
      reseller_name: deliveryNoteData.reseller_name,
      reseller_address: deliveryNoteData.reseller_address,
      reseller_zip: deliveryNoteData.reseller_zip,
      reseller_city: deliveryNoteData.reseller_city,
      reseller_country: deliveryNoteData.reseller_country,
      reseller_uid: undefined,
    },
    lineItems: [...(deliveryNoteData.line_items ?? [])],
    crateItems: [...(deliveryNoteData.crate_items ?? [])],
  };
}
