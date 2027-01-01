// No `@react-pdf` import here: the invoices and orders pages load this module
// with the page, the renderer only once a PDF is made. The documents' styles
// are in pdfStyles.ts.
import type { TaxBreakdownRow } from "@shared/api/generated/models";
import { formatNumber } from "@shared/utils/numberFormat";
import { organicControlNumberOf } from "@shared/utils/organicControlNumber";
import { decimalsForUnit } from "@shared/utils/amountFormat";
import {
  itemLineNetto,
  roundHalfUp,
  type LineNettoInput,
} from "@shared/utils/lineNetto";

export { isCreditNote } from "./creditNote";

// ─── Shared types ───────────────────────────────────────────────────────────

export interface TenantPDFSettings {
  logo?: string | null;
  /** EU 2018/848 organic-certification mark. Data URL (loaded via
   * ``pdfImageDataUrl`` in the generators). Rendered next to the
   * organic-control-number disclosure on invoice / delivery-note PDFs.
   * ``null``/``undefined`` → no mark image; the text-only disclosure
   * still appears when the tenant has an ``organic_control_number``. */
  bio_logo?: string | null;
  name?: string;
  address?: string;
  zip_code?: string;
  city?: string;
  country?: string;
  email?: string;
  email_for_orders?: string;
  phone_number?: string;
  uid?: string;
  payment_terms_reseller_in_days?: number;
  /** BCP-47 number locale, e.g. "de-DE". Drives decimal/grouping in PDFs. */
  number_locale?: string;
  /** EU 2018/848 Bio-Kontrollstellen-Nr. (e.g. "DE-ÖKO-XXX"). When
   * non-empty, ``ShareArticle.organic_status`` flows into the line
   * suffix ("*"/"**") and a footer disclosure references this number.
   * Empty → the whole organic feature is suppressed on PDFs. Set by
   * ``buildTenantSettings`` through ``organicControlNumberOf``, the rule of
   * the office-side ``useOrganicGate``: null while the farm's organic
   * documentation is off. */
  organic_control_number?: string | null;
}

export interface FooterSettings {
  left_column_footer_documents_reseller?: string;
  middle_column_footer_documents_reseller?: string;
  right_column_footer_documents_reseller?: string;
}

export interface ResellerInfo {
  reseller_name?: string | null;
  /** The recipient's second line: c/o, department. */
  reseller_name2?: string | null;
  reseller_address?: string | null;
  reseller_zip?: string | null;
  reseller_city?: string | null;
  reseller_country?: string | null;
  reseller_uid?: string | null;
}

export type OrganicStatus = "organic" | "in_conversion" | "conventional";

/**
 * A document line as the PDFs read it, typed as the API sends it: money and
 * amounts arrive as Decimal strings, so every reader goes through
 * ``Number()``.
 */
export interface LineItemBase {
  share_article_name?: string | null;
  crate_type_name?: string | null;
  sort?: string | null;
  amount?: number | string | null;
  price_per_unit?: number | string | null;
  unit?: string;
  size?: string | null;
  tax_rate?: number | string;
  rabatt?: number | null;
  /** Net line total (supplied by the backend; see models/mixin.py). */
  line_netto?: number | string;
  /** EU 2018/848 disclosure on the ShareArticle. Lines with
   * ``"organic"`` get a single asterisk suffix on the PDF; lines with
   * ``"in_conversion"`` get double. ``"conventional"`` is unmarked.
   * Whichever footer lines the PDF renders depends on which marks
   * actually appear in the document. */
  organic_status?: string | null;
}

/** Suffix appended to the article name on customer-facing PDFs.
 * Returns ``""`` for conventional / unknown so caller can blindly
 * concatenate. */
export function organicMarker(status: string | null | undefined): string {
  if (status === "organic") return " *";
  if (status === "in_conversion") return " **";
  return "";
}

/** "Has any organic / in-conversion line?" probe used by PDF footers
 * to decide which control-number disclosure rows to print. */
export function organicMarksPresent(items: LineItemBase[]): {
  hasOrganic: boolean;
  hasInConversion: boolean;
} {
  let hasOrganic = false;
  let hasInConversion = false;
  for (const item of items) {
    if (item.organic_status === "organic") hasOrganic = true;
    else if (item.organic_status === "in_conversion") hasInConversion = true;
    if (hasOrganic && hasInConversion) break;
  }
  return { hasOrganic, hasInConversion };
}

export interface TaxBreakdownItem {
  rate: number;
  netto: number;
  tax: number;
  brutto: number;
}

export interface Totals {
  netto: number;
  tax: number;
  brutto: number;
}

// ─── Shared helpers ─────────────────────────────────────────────────────────

/**
 * Format an amount for PDF display. Locale-aware via the caller-supplied
 * locale (PDFs are non-React-context, so the locale must be threaded in
 * explicitly — callers usually read it from `useNumberFormat().locale`
 * one level up and pass it through).
 */
export function formatAmount(
  amount: number | string | null | undefined,
  unit?: string,
  locale: string = "de-DE",
): string {
  const numValue = Number(amount);
  if (isNaN(numValue) || numValue === 0) return "";
  const decimals = decimalsForUnit(unit);
  return formatNumber(numValue, decimals, locale);
}

/**
 * Canonical tax-breakdown algorithm — mirrors backend `tax_breakdown` in
 * apps/commissioning/models/mixin.py:
 *   1. Sum net per tax_rate group.
 *   2. Quantize net to 2 decimals (ROUND_HALF_UP).
 *   3. tax  = round(net * rate / 100, 2)  (ROUND_HALF_UP)
 *   4. brutto = round(net + tax, 2)       (ROUND_HALF_UP)
 *
 * Note: the reseller invoice/delivery-note PDFs don't call this — they
 * render the backend's authoritative ``tax_breakdown`` directly (see
 * resellerPdfData.ts). It is the client-side fallback for InvoiceModal and
 * the order-total estimate in useOrdersData.
 *
 * Pass any number of item iterables (article items, crate items, …); they are
 * grouped together by rate so combined brutto matches the backend exactly.
 */
export function computeTaxBreakdown(
  ...itemGroups: (LineNettoInput & { tax_rate?: number | string | null })[][]
): TaxBreakdownItem[] {
  const buckets: Record<string, { rate: number; netto: number }> = {};
  for (const items of itemGroups) {
    for (const item of items) {
      const rate = Number(item.tax_rate || 0);
      const key = rate.toString();
      if (!buckets[key]) buckets[key] = { rate, netto: 0 };
      buckets[key].netto += itemLineNetto(item);
    }
  }
  return Object.values(buckets)
    .sort((a, b) => a.rate - b.rate)
    .map(({ rate, netto }) => {
      const nettoR = roundHalfUp(netto);
      const taxR = roundHalfUp((nettoR * rate) / 100);
      const bruttoR = roundHalfUp(nettoR + taxR);
      return { rate, netto: nettoR, tax: taxR, brutto: bruttoR };
    });
}

/** Sum a breakdown into the document totals (netto, tax, brutto). */
export function totalsFromBreakdown(breakdown: TaxBreakdownItem[]): Totals {
  const totals = breakdown.reduce(
    (acc, g) => ({
      netto: acc.netto + g.netto,
      tax: acc.tax + g.tax,
      brutto: acc.brutto + g.brutto,
    }),
    { netto: 0, tax: 0, brutto: 0 },
  );
  return {
    netto: roundHalfUp(totals.netto),
    tax: roundHalfUp(totals.tax),
    brutto: roundHalfUp(totals.brutto),
  };
}

/**
 * Map the backend's authoritative ``tax_breakdown`` payload (per-rate decimal
 * STRINGS, see TaxBreakdownFieldMixin in serializers_mixin.py) into numeric
 * ``TaxBreakdownItem``s for rendering. Prefer this over re-deriving on the
 * client: the backend values are the persisted, legally-binding figures.
 * Returns ``null`` when the rows are missing or hold something that isn't a
 * number; a document without lines has an empty list.
 */
export function taxBreakdownFromBackend(
  rows: readonly TaxBreakdownRow[] | undefined,
): TaxBreakdownItem[] | null {
  if (!rows) return null;
  // ``Number("")`` is 0, which would pass an empty value off as an amount.
  const toNumber = (value: string) => (value ? Number(value) : NaN);
  const parsed = rows.map((row) => ({
    rate: toNumber(row.rate),
    netto: toNumber(row.netto),
    tax: toNumber(row.tax),
    brutto: toNumber(row.brutto),
  }));
  return parsed.every((row) => Object.values(row).every(Number.isFinite))
    ? parsed
    : null;
}


/**
 * Build tenant settings object for PDF components from useTenant() data.
 */
export function buildTenantSettings(
  tenant: Record<string, unknown> | null,
  logoDataUrl: string | null,
  getSetting: (key: string, defaultValue?: unknown) => unknown,
  bioLogoDataUrl: string | null = null,
): TenantPDFSettings {
  return {
    logo: logoDataUrl,
    bio_logo: bioLogoDataUrl,
    name: (tenant?.name as string) ?? undefined,
    address: (tenant?.address as string) ?? undefined,
    zip_code: (tenant?.zip_code as string) ?? undefined,
    city: (tenant?.city as string) ?? undefined,
    country: (tenant?.country as string) ?? undefined,
    email: (tenant?.email as string) ?? undefined,
    email_for_orders: (tenant?.email_for_orders as string) ?? undefined,
    phone_number: (tenant?.phone_number as string) ?? undefined,
    uid: (tenant?.uid as string) ?? undefined,
    payment_terms_reseller_in_days: getSetting(
      "payment_terms_reseller_in_days",
    ) as number | undefined,
    number_locale:
      (getSetting("number_locale", "de-DE") as string) || "de-DE",
    organic_control_number: organicControlNumberOf(tenant, getSetting) || null,
  };
}

/**
 * Build footer settings object from getSetting.
 */
export function buildFooterSettings(
  getSetting: (key: string, defaultValue?: unknown) => unknown,
): FooterSettings {
  return {
    left_column_footer_documents_reseller: getSetting(
      "left_column_footer_documents_reseller",
    ) as string | undefined,
    middle_column_footer_documents_reseller: getSetting(
      "middle_column_footer_documents_reseller",
    ) as string | undefined,
    right_column_footer_documents_reseller: getSetting(
      "right_column_footer_documents_reseller",
    ) as string | undefined,
  };
}
