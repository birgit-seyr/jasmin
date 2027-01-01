/** When the e-invoice says the goods were delivered. */

import type { TFunction } from "i18next";
import { describe, expect, it } from "vitest";

import { generateZUGFeRDXML } from "../zugferd";

describe("when the goods were delivered (BT-72, BG-14)", () => {
  const withDeliveries = (first: string | null, last: string | null) =>
    new DOMParser().parseFromString(
      generateZUGFeRDXML(
        {
          invoice: {
            invoice_number: 42,
            invoice_date: "2026-05-20",
            reseller_name: "Bio Markt Wien",
            first_delivery_date: first,
            last_delivery_date: last,
          },
          lineItems: [],
          crateItems: [],
          taxBreakdown: [{ rate: 10, netto: 35, tax: 3.5, brutto: 38.5 }],
          totals: { netto: 35, tax: 3.5, brutto: 38.5 },
        },
        { iban: "AT12 3456 7890 1234 5678", bic: "RZOOAT2L", beneficiary: "Farm" },
        { name: "Farm", country: "AT", payment_terms_reseller_in_days: 14 },
        ((key: string) => key) as unknown as TFunction,
      ),
      "application/xml",
    );
  const findAll = (doc: Document, tag: string) =>
    Array.from(doc.getElementsByTagName(tag));
  const findFirst = (doc: Document, tag: string) => findAll(doc, tag)[0] ?? null;
  const dateIn = (doc: Document, tag: string) =>
    findFirst(doc, tag)
      ?.getElementsByTagName("udt:DateTimeString")[0]
      ?.textContent?.trim();

  it("states deliveries on several days as a period, not as one day", () => {
    const doc = withDeliveries("2026-04-28", "2026-05-12");

    expect(dateIn(doc, "ram:StartDateTime")).toBe("20260428");
    expect(dateIn(doc, "ram:EndDateTime")).toBe("20260512");
    expect(findFirst(doc, "ram:OccurrenceDateTime")).toBeNull();
    // The block itself is mandatory in CII, also when it is empty.
    expect(findAll(doc, "ram:ApplicableHeaderTradeDelivery")).toHaveLength(1);
  });

  it("puts the period between the tax and the payment terms (CII order)", () => {
    const settlement = findFirst(
      withDeliveries("2026-04-28", "2026-05-12"),
      "ram:ApplicableHeaderTradeSettlement",
    )!;
    const childTags = Array.from(settlement.children).map((el) => el.tagName);
    const period = childTags.indexOf("ram:BillingSpecifiedPeriod");

    expect(period).toBe(childTags.lastIndexOf("ram:ApplicableTradeTax") + 1);
    expect(period).toBe(childTags.indexOf("ram:SpecifiedTradePaymentTerms") - 1);
  });

  it("states a single delivery day, which may differ from the invoice date", () => {
    const doc = withDeliveries("2026-05-12", "2026-05-12");

    expect(dateIn(doc, "ram:OccurrenceDateTime")).toBe("20260512");
    expect(findFirst(doc, "ram:BillingSpecifiedPeriod")).toBeNull();
  });

  it("states the invoice date without a delivery note", () => {
    const doc = withDeliveries(null, null);

    expect(dateIn(doc, "ram:OccurrenceDateTime")).toBe("20260520");
    expect(findFirst(doc, "ram:BillingSpecifiedPeriod")).toBeNull();
  });
});
