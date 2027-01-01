import QRCode from "qrcode";
import type { TFunction } from "i18next";

interface EPCQRCodeParams {
  iban: string;
  bic?: string;
  beneficiary: string;
  amount: number;
  remittanceInfo: string;
}

/**
 * Generate EPC QR Code for SEPA payments (European Payment Standard).
 *
 * A banking app reads the payload by line number, so an empty value keeps its
 * line.
 */
async function generateEPCQRCode({
  iban,
  bic = "",
  beneficiary,
  amount,
  remittanceInfo,
}: EPCQRCodeParams): Promise<string> {
  // EPC QR Code format (Version 002)
  const epcData = [
    "BCD", // Service Tag
    "002", // Version
    "1", // Character set (1 = UTF-8)
    "SCT", // Identification (SEPA Credit Transfer)
    bic.replace(/\s/g, ""), // BIC (optional in version 002)
    beneficiary.substring(0, 70), // Beneficiary name (max 70 chars)
    iban.replace(/\s/g, ""), // IBAN (remove spaces)
    `EUR${amount.toFixed(2)}`, // Amount with currency
    "", // Purpose (optional)
    "", // Structured reference: only one of the two references may be set
    remittanceInfo.substring(0, 140), // Unstructured remittance (max 140 chars)
    "", // Beneficiary to originator info
  ].join("\n");

  const qrCodeDataUrl = await QRCode.toDataURL(epcData, {
    errorCorrectionLevel: "M",
    margin: 1,
    width: 100,
  });

  return qrCodeDataUrl;
}

interface BankDetails {
  iban: string;
  bic?: string;
  beneficiary: string;
}

interface InvoiceQRData {
  prefix?: string;
  invoice_number?: string | number;
  total_brutto: number;
  currency: string;
}

/**
 * Generate QR code for invoice payments using EPC format.
 *
 * Resolves to ``null`` when the tenant's IBAN or name is missing or the amount
 * isn't payable (the EPC format requires at least 0.01): a banking app refuses
 * such a code, so the invoice goes without one. The format carries euros only,
 * so an invoice in another currency gets no code.
 */
export async function generatePaymentQRCode(
  invoiceData: InvoiceQRData,
  bankDetails: BankDetails,
  t: TFunction,
): Promise<string | null> {
  const amount = invoiceData.total_brutto;
  if (
    invoiceData.currency !== "EUR" ||
    !bankDetails.iban.trim() ||
    !bankDetails.beneficiary.trim() ||
    !Number.isFinite(amount) ||
    amount < 0.01
  ) {
    return null;
  }
  const reference = `${invoiceData.prefix}-${invoiceData.invoice_number}`;

  return generateEPCQRCode({
    iban: bankDetails.iban,
    bic: bankDetails.bic,
    beneficiary: bankDetails.beneficiary,
    amount,
    remittanceInfo: `${t("commissioning.invoice")} ${reference}`,
  });
}
