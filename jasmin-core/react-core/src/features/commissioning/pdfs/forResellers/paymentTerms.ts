import type { TFunction } from "i18next";

/**
 * An invoice's payment terms as its PDF and its e-invoice state them;
 * ``resolvePaymentTerms`` builds them from a fetched invoice.
 */
export interface PaymentTerms {
  /** Net days from the invoice date to the due date (BT-9). */
  days: number;
  /** The Skonto, stated only when the percent is above 0. */
  earlyPaymentDiscountPercent?: number | null;
  earlyPaymentDiscountDays?: number | null;
  /**
   * The due date and the Skonto's last day of a finalized invoice, in the
   * tenant's date format. A draft has neither: finalizing sets them.
   */
  payableUntil?: string | null;
  earlyPaymentDiscountUntil?: string | null;
}

/**
 * The terms sentence and, where a Skonto is offered, its sentence: with the
 * invoice's dates where it has them, with the days otherwise.
 */
export function paymentTermsSentences(
  terms: PaymentTerms,
  t: TFunction,
): { terms: string; earlyPaymentDiscount: string | null } {
  const termsSentence = terms.payableUntil
    ? t("commissioning.payment_due_by_invoice_pdf", { date: terms.payableUntil })
    : t("commissioning.payment_terms_invoice_pdf", { days: terms.days });

  const percent = terms.earlyPaymentDiscountPercent;
  let earlyPaymentDiscount: string | null = null;
  if (percent != null && Number(percent) > 0) {
    if (terms.earlyPaymentDiscountUntil) {
      earlyPaymentDiscount = t(
        "commissioning.early_payment_discount_until_invoice_pdf",
        { percent, date: terms.earlyPaymentDiscountUntil },
      );
    } else if (terms.earlyPaymentDiscountDays != null) {
      earlyPaymentDiscount = t("commissioning.early_payment_discount_invoice_pdf", {
        percent,
        days: terms.earlyPaymentDiscountDays,
      });
    }
  }
  return { terms: termsSentence, earlyPaymentDiscount };
}
