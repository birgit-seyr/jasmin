import type { TFunction } from "i18next";
import {
  organicStatusLabel,
} from "@hooks/configuration/useOrganicGate";
import { todayApiDate } from "@shared/utils/apiDate";
import {
  isCreditNote,
  organicMarksPresent,
  type LineItemBase,
  type TaxBreakdownItem,
  type TenantPDFSettings,
  type Totals,
} from "./forResellers/pdfBase";
import {
  paymentTermsSentences,
  type PaymentTerms,
} from "./forResellers/paymentTerms";

// ─── Types ──────────────────────────────────────────────────────────────────

interface BankDetails {
  iban: string;
  bic?: string;
  beneficiary: string;
}

interface InvoiceData {
  prefix?: string;
  invoice_number?: string | number;
  invoice_date?: string;
  first_delivery_date?: string | null;
  last_delivery_date?: string | null;
  reseller_name?: string | null;
  reseller_name2?: string | null;
  reseller_address?: string | null;
  reseller_zip?: string | null;
  reseller_city?: string | null;
  reseller_country?: string | null;
  reseller_uid?: string | null;
  document_hash?: string;
  company_name?: string;
  /** "invoice" | "storno" | "correction" — drives the credit-note
   * TypeCode (381) and the positive-amount convention. */
  document_type?: string;
  /** Number of the original invoice a storno/correction reverses (BG-3
   * preceding-invoice reference). */
  cancels_invoice_number?: string | null;
}

interface ZUGFeRDInput {
  invoice: InvoiceData;
  lineItems: LineItemBase[];
  crateItems: LineItemBase[];
  taxBreakdown: TaxBreakdownItem[];
  totals: Totals;
}

// ─── Helpers ────────────────────────────────────────────────────────────────

function escapeXml(str: string): string {
  return str
    // Drop what XML 1.0 forbids even escaped — the C0 controls but tab, line
    // feed and carriage return, U+FFFE / U+FFFF and unpaired surrogates. The
    // document would not parse, and the upload refuses an e-invoice that doesn't.
    .replace(/[^\t\n\r\u0020-\uD7FF\uE000-\uFFFD\u{10000}-\u{10FFFF}]/gu, "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

/** Map free-text country names (German + English) and 3-letter codes to
 * the ISO 3166-1 alpha-2 code that BR-CL-14 requires. Returns the input
 * upper-cased if it already looks like a 2-letter code, and ``null`` for a
 * blank or unknown country. */
function toIso3166Alpha2(country: string | null | undefined): string | null {
  const v = (country ?? "").trim().toUpperCase();
  if (/^[A-Z]{2}$/.test(v)) return v;
  const map: Record<string, string> = {
    ÖSTERREICH: "AT", OESTERREICH: "AT", AUSTRIA: "AT", AUT: "AT",
    DEUTSCHLAND: "DE", GERMANY: "DE", DEU: "DE",
    SCHWEIZ: "CH", SWITZERLAND: "CH", SUISSE: "CH", CHE: "CH",
    ITALIEN: "IT", ITALY: "IT", ITA: "IT",
    FRANKREICH: "FR", FRANCE: "FR", FRA: "FR",
    SLOWENIEN: "SI", SLOVENIA: "SI", SVN: "SI",
    UNGARN: "HU", HUNGARY: "HU", HUN: "HU",
    TSCHECHIEN: "CZ", "CZECH REPUBLIC": "CZ", CZE: "CZ",
    NIEDERLANDE: "NL", NETHERLANDS: "NL", NLD: "NL",
    BELGIEN: "BE", BELGIUM: "BE", BEL: "BE",
    LUXEMBURG: "LU", LUXEMBOURG: "LU", LUX: "LU",
    LIECHTENSTEIN: "LI", LIE: "LI",
    DÄNEMARK: "DK", DENMARK: "DK", DNK: "DK",
    POLEN: "PL", POLAND: "PL", POL: "PL",
    SLOWAKEI: "SK", SLOVAKIA: "SK", SVK: "SK",
  };
  return map[v] ?? null;
}

/** An address's country line. Without a known country it is left out: a
 * validator then names the gap, where a guess would state a wrong country. */
function countryLine(country: string | null): string {
  return country
    ? `
          <ram:CountryID>${country}</ram:CountryID>`
    : "";
}

/** An address's second line (BT-51 for the buyer), left out where there is none. */
function secondAddressLine(text: string | null | undefined): string {
  return text
    ? `
          <ram:LineTwo>${escapeXml(text)}</ram:LineTwo>`
    : "";
}

/** The seller's and the buyer's country. A customer without a known country is
 * taken to be in the farm's own. */
function partyCountries(
  tenantSettings: TenantPDFSettings,
  invoice: InvoiceData,
): { sellerCountry: string | null; buyerCountry: string | null } {
  const sellerCountry = toIso3166Alpha2(tenantSettings.country);
  return {
    sellerCountry,
    buyerCountry: toIso3166Alpha2(invoice.reseller_country) ?? sellerCountry,
  };
}

/** Ensure a VAT identifier starts with an ISO 3166-1 alpha-2 country
 * prefix (BR-CO-09). If the tenant stored just the local part
 * (e.g. ``U12345678``), we prepend the party's country code, if known. */
function ensureVatPrefix(vatId: string, country: string | null): string {
  const trimmed = vatId.trim().replace(/\s+/g, "").toUpperCase();
  if (/^[A-Z]{2}/.test(trimmed)) return trimmed;
  return `${country ?? ""}${trimmed}`;
}

/** Map our internal unit codes to UN/ECE Recommendation 20 codes that
 * BR-CL-23 requires. Falls back to ``C62`` ("one") which is the safe
 * "unitless thing" code per Rec 20 when we don't know better. */
function toUnEceUnitCode(unit: string | null | undefined): string {
  if (!unit) return "C62";
  const map: Record<string, string> = {
    KG: "KGM",   // kilogram
    G: "GRM",    // gram
    L: "LTR",    // litre
    ML: "MLT",   // millilitre
    PCS: "H87",  // piece
    PC: "H87",
    EACH: "H87",
    BUNCH: "C62",  // no Rec 20 code for "bunch" — fall back to unit
    BUND: "C62",
    BOX: "BX",   // box (Rec 21)
    PACK: "PK",  // pack (Rec 21)
  };
  const v = unit.trim().toUpperCase();
  return map[v] ?? "C62";
}

/** Strip whitespace from an IBAN (BR-DE-19 wants ``DE89370400440532013000``
 * not ``DE89 3704 0044 0532 0130 00``). */
function normalizeIban(iban: string): string {
  return iban.replace(/\s+/g, "").toUpperCase();
}

/** The invoice's ``YYYY-MM-DD`` date at UTC midnight, the calendar day the CII
 * dates carry. ZUGFeRD requires an IssueDateTime, so an empty or unparseable
 * value (e.g. a storno PDF built from a stripped-down invoice record with no
 * invoice_date) falls back to today's local date. */
function invoiceDay(dateString: string): Date {
  const date = new Date(dateString);
  return Number.isNaN(date.getTime()) ? new Date(todayApiDate()) : date;
}

function formatDate(dateString: string): string {
  return invoiceDay(dateString).toISOString().slice(0, 10).replace(/-/g, "");
}

function formatDueDate(dateString: string, daysToAdd: number): string {
  // BT-9 DueDateDateTime = invoice_date + payment_terms_reseller_in_days.
  // Use UTC ms arithmetic so DST transitions can't shift the result by a
  // day; ZUGFeRD dates are calendar-day (qualifier 102) anyway.
  const due = new Date(invoiceDay(dateString).getTime() + daysToAdd * 86_400_000);
  return due.toISOString().slice(0, 10).replace(/-/g, "");
}

// ─── XML generation ─────────────────────────────────────────────────────────

/** Emit a CII ``ApplicableProductCharacteristic`` block carrying the
 * EU 2018/848 organic status for one line item. Returns an empty
 * string for ``conventional`` / unset — those make no organic claim
 * and shouldn't appear in the machine-readable invoice. The
 * ``Description`` is the i18n label of the field itself (a constant
 * "Bio-Status" in DE); the ``Value`` is the localised status label
 * shared with the PDF + UI via ``organicStatusLabel``. */
function organicCharacteristicXml(
  status: string | null | undefined,
  t: TFunction,
): string {
  if (status !== "organic" && status !== "in_conversion") return "";
  return `
          <ram:ApplicableProductCharacteristic>
            <ram:Description>${escapeXml(
              t("commissioning.organic_status"),
            )}</ram:Description>
            <ram:Value>${escapeXml(organicStatusLabel(t, status))}</ram:Value>
          </ram:ApplicableProductCharacteristic>`;
}

/** Document-level Bio-Kontrollstelle disclosure(s).
 *
 * Mirrors the PDF footer: one note per organic mark that actually
 * appears among the line items, naming the tenant's control body.
 * Suppressed entirely when the tenant has no
 * ``organic_control_number`` (i.e. isn't certified) or when no line
 * carries a non-conventional status.
 *
 * The note text matches the PDF wording so DATEV / lexoffice / a
 * tax auditor cross-checking the e-PDF against its visual content
 * see the same string both places. */
function organicIncludedNotesXml(
  lineItems: LineItemBase[],
  controlNumber: string | null | undefined,
  t: TFunction,
): string {
  if (!controlNumber) return "";
  const { hasOrganic, hasInConversion } = organicMarksPresent(lineItems);
  if (!hasOrganic && !hasInConversion) return "";

  const notes: string[] = [];
  if (hasOrganic) {
    notes.push(
      `${t("commissioning.organic.organic_footer")}: ${controlNumber}`,
    );
  }
  if (hasInConversion) {
    notes.push(
      `${t("commissioning.organic.in_conversion_footer")}: ${controlNumber}`,
    );
  }
  return notes
    .map(
      (text) => `
    <ram:IncludedNote>
      <ram:Content>${escapeXml(text)}</ram:Content>
    </ram:IncludedNote>`,
    )
    .join("");
}

/** A line's unit price and quantity as EN 16931 wants them: the price is never
 * negative (BR-27), so a credit's sign goes to the quantity. */
function withPositivePrice(
  price: number,
  quantity: number,
): { price: number; quantity: number } {
  return price < 0 ? { price: -price, quantity: -quantity } : { price, quantity };
}

function generateLineItemsXML(
  lineItems: LineItemBase[],
  crateItems: LineItemBase[],
  t: TFunction,
  isCreditNote: boolean,
): string {
  let xml = "";
  let lineNumber = 1;
  // A storno / correction is emitted as a credit note (TypeCode 381), which
  // states the reversed invoice's amounts with their own signs, while its
  // records carry them negated — so flip every sign back. A line that was
  // negative on the invoice (returned empties) stays negative here. The records
  // never negate the unit price.
  const asStated = (value: number): number => (isCreditNote ? -value : value);

  for (const item of lineItems) {
    const amount = Number(item.amount);
    const pricePerUnit = Number(item.price_per_unit);
    const discount = (amount * pricePerUnit * Number(item.rabatt || 0)) / 100;
    // Authoritative cent-rounded net from the backend (models/mixin.py),
    // not a client float recompute, so sum(lines) == TaxBasisTotalAmount
    // (BR-CO-10).
    const netAmount =
      item.line_netto != null
        ? Number(item.line_netto)
        : amount * pricePerUnit - discount;
    // Derive the line allowance from the authoritative net IN CENTS, so
    // (NetPrice × BilledQty) − Allowance == LineTotalAmount exactly under a
    // strict EN 16931 line check — instead of an independently-rounded float
    // that can drift a cent on small discounted lines.
    const allowanceCents =
      Math.round(amount * pricePerUnit * 100) - Math.round(netAmount * 100);
    const stated = withPositivePrice(pricePerUnit, asStated(amount));

    xml += `
      <ram:IncludedSupplyChainTradeLineItem>
        <ram:AssociatedDocumentLineDocument>
          <ram:LineID>${lineNumber}</ram:LineID>
        </ram:AssociatedDocumentLineDocument>
        <ram:SpecifiedTradeProduct>
          <ram:Name>${escapeXml(item.share_article_name || "")}</ram:Name>${
      item.size && item.size !== "M"
        ? `
          <ram:Description>${escapeXml(t("commissioning.size"))}: ${escapeXml(item.size)}</ram:Description>`
        : ""
    }${organicCharacteristicXml(item.organic_status, t)}
        </ram:SpecifiedTradeProduct>
        <ram:SpecifiedLineTradeAgreement>
          <ram:NetPriceProductTradePrice>
            <ram:ChargeAmount>${stated.price.toFixed(2)}</ram:ChargeAmount>
            <ram:BasisQuantity unitCode="${toUnEceUnitCode(item.unit)}">1</ram:BasisQuantity>
          </ram:NetPriceProductTradePrice>
        </ram:SpecifiedLineTradeAgreement>
        <ram:SpecifiedLineTradeDelivery>
          <ram:BilledQuantity unitCode="${toUnEceUnitCode(item.unit)}">${stated.quantity.toFixed(3)}</ram:BilledQuantity>
        </ram:SpecifiedLineTradeDelivery>
        <ram:SpecifiedLineTradeSettlement>
          <ram:ApplicableTradeTax>
            <ram:TypeCode>VAT</ram:TypeCode>
            <ram:CategoryCode>S</ram:CategoryCode>
            <ram:RateApplicablePercent>${Number(item.tax_rate || 0).toFixed(2)}</ram:RateApplicablePercent>
          </ram:ApplicableTradeTax>${
      item.rabatt
        ? `
          <ram:SpecifiedTradeAllowanceCharge>
            <ram:ChargeIndicator>
              <udt:Indicator>false</udt:Indicator>
            </ram:ChargeIndicator>
            <ram:ActualAmount>${(asStated(allowanceCents) / 100).toFixed(2)}</ram:ActualAmount>
            <ram:Reason>${escapeXml(t("commissioning.rabatt_pdf"))} ${item.rabatt}%</ram:Reason>
          </ram:SpecifiedTradeAllowanceCharge>`
        : ""
    }
          <ram:SpecifiedTradeSettlementLineMonetarySummation>
            <ram:LineTotalAmount>${asStated(netAmount).toFixed(2)}</ram:LineTotalAmount>
          </ram:SpecifiedTradeSettlementLineMonetarySummation>
        </ram:SpecifiedLineTradeSettlement>
      </ram:IncludedSupplyChainTradeLineItem>`;

    lineNumber++;
  }

  for (const item of crateItems) {
    const amount = Number(item.amount);
    const pricePerUnit = Number(item.price_per_unit);
    const discount = (amount * pricePerUnit * Number(item.rabatt || 0)) / 100;
    const netAmount =
      item.line_netto != null
        ? Number(item.line_netto)
        : amount * pricePerUnit - discount;
    // See the article line above: allowance derived from the authoritative net
    // in cents so the EN 16931 line calculation balances exactly.
    const allowanceCents =
      Math.round(amount * pricePerUnit * 100) - Math.round(netAmount * 100);
    const stated = withPositivePrice(pricePerUnit, asStated(amount));

    xml += `
      <ram:IncludedSupplyChainTradeLineItem>
        <ram:AssociatedDocumentLineDocument>
          <ram:LineID>${lineNumber}</ram:LineID>
        </ram:AssociatedDocumentLineDocument>
        <ram:SpecifiedTradeProduct>
          <ram:Name>${escapeXml(item.crate_type_name || "")}</ram:Name>
          <ram:Description>${escapeXml(t("commissioning.crate_deposit"))}</ram:Description>
        </ram:SpecifiedTradeProduct>
        <ram:SpecifiedLineTradeAgreement>
          <ram:NetPriceProductTradePrice>
            <ram:ChargeAmount>${stated.price.toFixed(2)}</ram:ChargeAmount>
            <ram:BasisQuantity unitCode="${toUnEceUnitCode(item.unit)}">1</ram:BasisQuantity>
          </ram:NetPriceProductTradePrice>
        </ram:SpecifiedLineTradeAgreement>
        <ram:SpecifiedLineTradeDelivery>
          <ram:BilledQuantity unitCode="${toUnEceUnitCode(item.unit)}">${stated.quantity.toFixed(0)}</ram:BilledQuantity>
        </ram:SpecifiedLineTradeDelivery>
        <ram:SpecifiedLineTradeSettlement>
          <ram:ApplicableTradeTax>
            <ram:TypeCode>VAT</ram:TypeCode>
            <ram:CategoryCode>S</ram:CategoryCode>
            <ram:RateApplicablePercent>${Number(item.tax_rate || 0).toFixed(2)}</ram:RateApplicablePercent>
          </ram:ApplicableTradeTax>${
      item.rabatt
        ? `
          <ram:SpecifiedTradeAllowanceCharge>
            <ram:ChargeIndicator>
              <udt:Indicator>false</udt:Indicator>
            </ram:ChargeIndicator>
            <ram:ActualAmount>${(asStated(allowanceCents) / 100).toFixed(2)}</ram:ActualAmount>
            <ram:Reason>${escapeXml(t("commissioning.rabatt_pdf"))} ${item.rabatt}%</ram:Reason>
          </ram:SpecifiedTradeAllowanceCharge>`
        : ""
    }
          <ram:SpecifiedTradeSettlementLineMonetarySummation>
            <ram:LineTotalAmount>${asStated(netAmount).toFixed(2)}</ram:LineTotalAmount>
          </ram:SpecifiedTradeSettlementLineMonetarySummation>
        </ram:SpecifiedLineTradeSettlement>
      </ram:IncludedSupplyChainTradeLineItem>`;

    lineNumber++;
  }

  return xml;
}

function generateTaxBreakdownXML(
  taxBreakdown: TaxBreakdownItem[],
  isCreditNote: boolean,
): string {
  const asStated = (value: number): number => (isCreditNote ? -value : value);
  return taxBreakdown
    .map(
      (item) => `
      <ram:ApplicableTradeTax>
        <ram:CalculatedAmount>${asStated(item.tax).toFixed(2)}</ram:CalculatedAmount>
        <ram:TypeCode>VAT</ram:TypeCode>
        <ram:BasisAmount>${asStated(item.netto).toFixed(2)}</ram:BasisAmount>
        <ram:CategoryCode>S</ram:CategoryCode>
        <ram:RateApplicablePercent>${item.rate.toFixed(2)}</ram:RateApplicablePercent>
      </ram:ApplicableTradeTax>`,
    )
    .join("");
}

/**
 * When the goods were delivered: deliveries on several days as the invoicing
 * period (BG-14) in the settlement block, a single day as the delivery date
 * (BT-72) in the delivery block. Without a delivery note, as on a storno, that
 * is the invoice date.
 */
function generateDeliveryTimeXML(invoice: InvoiceData): {
  header: string;
  settlement: string;
} {
  const { first_delivery_date: first, last_delivery_date: last } = invoice;
  if (first && last && first !== last) {
    return {
      header: "",
      settlement: `
      <ram:BillingSpecifiedPeriod>
        <ram:StartDateTime>
          <udt:DateTimeString format="102">${formatDate(first)}</udt:DateTimeString>
        </ram:StartDateTime>
        <ram:EndDateTime>
          <udt:DateTimeString format="102">${formatDate(last)}</udt:DateTimeString>
        </ram:EndDateTime>
      </ram:BillingSpecifiedPeriod>`,
    };
  }
  return {
    header: `
      <ram:ActualDeliverySupplyChainEvent>
        <ram:OccurrenceDateTime>
          <udt:DateTimeString format="102">${formatDate(last || invoice.invoice_date || "")}</udt:DateTimeString>
        </ram:OccurrenceDateTime>
      </ram:ActualDeliverySupplyChainEvent>`,
    settlement: "",
  };
}

// ─── Main export ────────────────────────────────────────────────────────────

/**
 * The BG-20 payment terms: the sentences the PDF prints, the Skonto's only
 * when it is offered, and the BT-9 due date. A credit note is not paid, so it
 * says so instead and has no due date.
 */
function generatePaymentTermsXML(
  invoiceDate: string,
  terms: PaymentTerms,
  creditNote: boolean,
  t: TFunction,
): string {
  const sentences = paymentTermsSentences(terms, t);
  let description = sentences.terms;
  if (creditNote) {
    description = t("commissioning.credit_note_payment_terms_pdf");
  } else if (sentences.earlyPaymentDiscount) {
    description = `${sentences.terms} ${sentences.earlyPaymentDiscount}`;
  }
  // BT-9 is optional in EN 16931 but recommended: receivers that schedule
  // payments themselves (DATEV, SAP, Lexware) read it instead of the text.
  const dueDate = creditNote
    ? ""
    : `
        <ram:DueDateDateTime>
          <udt:DateTimeString format="102">${formatDueDate(invoiceDate, terms.days)}</udt:DateTimeString>
        </ram:DueDateDateTime>`;
  return `
      <ram:SpecifiedTradePaymentTerms>
        <ram:Description>${escapeXml(description)}</ram:Description>${dueDate}
      </ram:SpecifiedTradePaymentTerms>`;
}

/**
 * Generates ZUGFeRD 2.1 / EN 16931 compliant XML for e-invoicing.
 *
 * ``currencyCode`` is the ISO 4217 alpha-3 code (``"EUR"``, ``"USD"``,
 * ``"CHF"``, …). It is emitted in the ``InvoiceCurrencyCode`` element
 * and, per CII-DT-031, as a ``currencyID`` attribute ONLY on
 * ``TaxTotalAmount`` (the one summation amount that may be stated in a
 * second tax-reporting currency) — never on the other monetary totals.
 * Defaults to ``"EUR"``.
 *
 * ``paymentTerms`` is the per-invoice resolved payment terms. When
 * omitted, the tenant's payment terms on ``tenantSettings`` apply,
 * without Skonto.
 */
export function generateZUGFeRDXML(
  invoiceData: ZUGFeRDInput,
  bankDetails: BankDetails,
  tenantSettings: TenantPDFSettings,
  t: TFunction,
  currencyCode: string = "EUR",
  paymentTerms?: PaymentTerms,
): string {
  const { invoice, lineItems, crateItems, taxBreakdown, totals } = invoiceData;

  // A storno / correction is a credit note: TypeCode 381, the reversed
  // invoice's amounts with their signs flipped back (the record carries them
  // negated), and a BG-3 reference back to the original invoice. A plain
  // invoice stays 380 with its values as-is.
  const creditNote = isCreditNote(invoice.document_type);
  const documentTypeCode = creditNote ? "381" : "380";
  const asStated = (value: number): number => (creditNote ? -value : value);
  const deliveryTime = generateDeliveryTimeXML(invoice);
  const { sellerCountry, buyerCountry } = partyCountries(tenantSettings, invoice);

  const resolvedTerms: PaymentTerms = paymentTerms ?? {
    days: tenantSettings.payment_terms_reseller_in_days ?? 14,
    earlyPaymentDiscountPercent: null,
    earlyPaymentDiscountDays: null,
  };

  // The guideline ID is the plain EN 16931 identifier, not XRechnung's:
  // declaring XRechnung would switch on its BR-DE-* rules, and these invoices
  // don't implement the XRechnung CIUS extensions.
  return `<?xml version="1.0" encoding="UTF-8"?>
<rsm:CrossIndustryInvoice 
  xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
  xmlns:qdt="urn:un:unece:uncefact:data:standard:QualifiedDataType:100"
  xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"
  xmlns:xs="http://www.w3.org/2001/XMLSchema"
  xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">
  
  <rsm:ExchangedDocumentContext>
    <ram:GuidelineSpecifiedDocumentContextParameter>
      <ram:ID>urn:cen.eu:en16931:2017</ram:ID>
    </ram:GuidelineSpecifiedDocumentContextParameter>
  </rsm:ExchangedDocumentContext>
  
  <rsm:ExchangedDocument>
    <ram:ID>${escapeXml(`${invoice.prefix}-${invoice.invoice_number}`)}</ram:ID>
    <ram:TypeCode>${documentTypeCode}</ram:TypeCode>
    <ram:IssueDateTime>
      <udt:DateTimeString format="102">${formatDate(invoice.invoice_date || "")}</udt:DateTimeString>
    </ram:IssueDateTime>${
      invoice.document_hash
        ? `
    <ram:IncludedNote>
      <ram:Content>${escapeXml(invoice.document_hash)}</ram:Content>
    </ram:IncludedNote>`
        : ""
    }${organicIncludedNotesXml(
      lineItems,
      tenantSettings.organic_control_number,
      t,
    )}
  </rsm:ExchangedDocument>
  
  <rsm:SupplyChainTradeTransaction>
    ${generateLineItemsXML(lineItems, crateItems, t, creditNote)}
    
    <ram:ApplicableHeaderTradeAgreement>
      <ram:BuyerReference>${escapeXml(`${invoice.prefix}-${invoice.invoice_number}`)}</ram:BuyerReference>
      <ram:SellerTradeParty>
        <ram:Name>${escapeXml(tenantSettings.name || "")}</ram:Name>${
      // BG-6 Seller contact — required by the XRechnung CIUS (BR-DE-2).
      // EN 16931 alone doesn't require it, but emitting it makes the
      // invoice acceptable to validators that auto-apply XRechnung
      // rules. Only emitted when we actually have phone OR email to
      // put inside; empty TelephoneUniversalCommunication is invalid.
      // CII child order requires DefinedTradeContact BEFORE
      // PostalTradeAddress.
      (tenantSettings.phone_number || tenantSettings.email)
        ? `
        <ram:DefinedTradeContact>
          <ram:PersonName>${escapeXml(tenantSettings.name || "")}</ram:PersonName>${
            tenantSettings.phone_number
              ? `
          <ram:TelephoneUniversalCommunication>
            <ram:CompleteNumber>${escapeXml(tenantSettings.phone_number)}</ram:CompleteNumber>
          </ram:TelephoneUniversalCommunication>`
              : ""
          }${
            tenantSettings.email
              ? `
          <ram:EmailURIUniversalCommunication>
            <ram:URIID>${escapeXml(tenantSettings.email)}</ram:URIID>
          </ram:EmailURIUniversalCommunication>`
              : ""
          }
        </ram:DefinedTradeContact>`
        : ""
    }
        <ram:PostalTradeAddress>
          <ram:PostcodeCode>${escapeXml(tenantSettings.zip_code || "")}</ram:PostcodeCode>
          <ram:LineOne>${escapeXml(tenantSettings.address || "")}</ram:LineOne>
          <ram:CityName>${escapeXml(tenantSettings.city || "")}</ram:CityName>${countryLine(sellerCountry)}
        </ram:PostalTradeAddress>${
      tenantSettings.uid
        ? `
        <ram:SpecifiedTaxRegistration>
          <ram:ID schemeID="VA">${escapeXml(
            ensureVatPrefix(tenantSettings.uid, sellerCountry),
          )}</ram:ID>
        </ram:SpecifiedTaxRegistration>`
        : ""
    }
      </ram:SellerTradeParty>

      <ram:BuyerTradeParty>
        <ram:Name>${escapeXml(invoice.reseller_name || "")}</ram:Name>
        <ram:PostalTradeAddress>
          <ram:PostcodeCode>${escapeXml(invoice.reseller_zip || "")}</ram:PostcodeCode>
          <ram:LineOne>${escapeXml(invoice.reseller_address || "")}</ram:LineOne>${secondAddressLine(invoice.reseller_name2)}
          <ram:CityName>${escapeXml(invoice.reseller_city || "")}</ram:CityName>${countryLine(buyerCountry)}
        </ram:PostalTradeAddress>${
      invoice.reseller_uid
        ? `
        <ram:SpecifiedTaxRegistration>
          <ram:ID schemeID="VA">${escapeXml(
            ensureVatPrefix(invoice.reseller_uid, buyerCountry),
          )}</ram:ID>
        </ram:SpecifiedTaxRegistration>`
        : ""
    }
      </ram:BuyerTradeParty>
    </ram:ApplicableHeaderTradeAgreement>
    
    <ram:ApplicableHeaderTradeDelivery>${deliveryTime.header}
    </ram:ApplicableHeaderTradeDelivery>
    
    <ram:ApplicableHeaderTradeSettlement>
      <ram:InvoiceCurrencyCode>${currencyCode}</ram:InvoiceCurrencyCode>${
      // CII D16B enforces a strict child-element sequence here:
      //   InvoiceCurrencyCode → SpecifiedTradeSettlementPaymentMeans →
      //   ApplicableTradeTax → BillingSpecifiedPeriod →
      //   SpecifiedTradePaymentTerms →
      //   SpecifiedTradeSettlementHeaderMonetarySummation
      // PaymentMeans MUST appear before ApplicableTradeTax — putting it
      // at the end triggers xsd:cvc-complex-type.2.4.a in Mustang/KoSIT.
      bankDetails.iban
        ? `
      <ram:SpecifiedTradeSettlementPaymentMeans>
        <ram:TypeCode>58</ram:TypeCode>
        <ram:PayeePartyCreditorFinancialAccount>
          <ram:IBANID>${escapeXml(normalizeIban(bankDetails.iban))}</ram:IBANID>
          <ram:AccountName>${escapeXml(bankDetails.beneficiary)}</ram:AccountName>
        </ram:PayeePartyCreditorFinancialAccount>${
          bankDetails.bic
            ? `
        <ram:PayeeSpecifiedCreditorFinancialInstitution>
          <ram:BICID>${escapeXml(bankDetails.bic)}</ram:BICID>
        </ram:PayeeSpecifiedCreditorFinancialInstitution>`
            : ""
        }
      </ram:SpecifiedTradeSettlementPaymentMeans>`
        : ""
    }
      ${generateTaxBreakdownXML(taxBreakdown, creditNote)}${deliveryTime.settlement}
${generatePaymentTermsXML(invoice.invoice_date || "", resolvedTerms, creditNote, t)}

      <ram:SpecifiedTradeSettlementHeaderMonetarySummation>
        <ram:LineTotalAmount>${asStated(totals.netto).toFixed(2)}</ram:LineTotalAmount>
        <ram:TaxBasisTotalAmount>${asStated(totals.netto).toFixed(2)}</ram:TaxBasisTotalAmount>
        <ram:TaxTotalAmount currencyID="${currencyCode}">${asStated(totals.tax).toFixed(2)}</ram:TaxTotalAmount>
        <ram:GrandTotalAmount>${asStated(totals.brutto).toFixed(2)}</ram:GrandTotalAmount>
        <ram:DuePayableAmount>${asStated(totals.brutto).toFixed(2)}</ram:DuePayableAmount>
      </ram:SpecifiedTradeSettlementHeaderMonetarySummation>${
      // BG-3 preceding-invoice reference (BT-25): a credit note must point
      // back at the invoice it reverses so the receiver can net them.
      creditNote && invoice.cancels_invoice_number
        ? `
      <ram:InvoiceReferencedDocument>
        <ram:IssuerAssignedID>${escapeXml(String(invoice.cancels_invoice_number))}</ram:IssuerAssignedID>
      </ram:InvoiceReferencedDocument>`
        : ""
    }
    </ram:ApplicableHeaderTradeSettlement>
  </rsm:SupplyChainTradeTransaction>
</rsm:CrossIndustryInvoice>`;
}

