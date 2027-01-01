/** Lines with a negative price, and the customer's second address line. */

import type { TFunction } from "i18next";
import { describe, expect, it } from "vitest";

import { generateZUGFeRDXML } from "../zugferd";

type Input = Parameters<typeof generateZUGFeRDXML>[0];

function invoiceXml(input: Partial<Input>, invoice: Partial<Input["invoice"]> = {}) {
  const xml = generateZUGFeRDXML(
    {
      invoice: {
        invoice_number: 42,
        invoice_date: "2026-05-20",
        reseller_name: "Organic Market",
        reseller_address: "Main Street 5",
        reseller_city: "Graz",
        ...invoice,
      },
      lineItems: [],
      crateItems: [],
      taxBreakdown: [],
      totals: { netto: 0, tax: 0, brutto: 0 },
      ...input,
    },
    { iban: "", beneficiary: "Farm" },
    { name: "Farm", country: "AT", payment_terms_reseller_in_days: 14 },
    ((key: string) => key) as unknown as TFunction,
  );
  return new DOMParser().parseFromString(xml, "application/xml");
}

const texts = (document: Document, ...tags: string[]) =>
  tags.map((tag) => document.getElementsByTagName(tag)[0]?.textContent);

const LINE_TAGS = [
  "ram:ChargeAmount",
  "ram:BilledQuantity",
  "ram:ActualAmount",
  "ram:LineTotalAmount",
];

describe("a line with a negative price (BR-27)", () => {
  const discount = {
    share_article_name: "Voucher",
    unit: "PCS",
    amount: 2,
    price_per_unit: "-5.00",
    rabatt: 10,
    line_netto: "-9.00",
    tax_rate: 7,
  };

  it("states a positive price and a negative quantity", () => {
    // 5.00 × −2 − (−1.00) = −9.00
    expect(texts(invoiceXml({ lineItems: [discount] }), ...LINE_TAGS)).toEqual([
      "5.00",
      "-2.000",
      "-1.00",
      "-9.00",
    ]);
  });

  it("states it positive on the storno, like the storno's total", () => {
    const reversed = { ...discount, amount: -2, line_netto: "9.00" };
    expect(
      texts(
        invoiceXml({ lineItems: [reversed] }, { document_type: "storno" }),
        ...LINE_TAGS,
      ),
    ).toEqual(["5.00", "-2.000", "-1.00", "-9.00"]);
  });

  it("does the same for a crate", () => {
    const crate = {
      crate_type_name: "Crate",
      amount: 3,
      price_per_unit: "-1.50",
      line_netto: "-4.50",
      tax_rate: 19,
    };
    expect(
      texts(
        invoiceXml({ crateItems: [crate] }),
        "ram:ChargeAmount",
        "ram:BilledQuantity",
        "ram:LineTotalAmount",
      ),
    ).toEqual(["1.50", "-3", "-4.50"]);
  });
});

describe("the customer's second address line (BT-51)", () => {
  const buyerAddress = (reseller_name2: string | null) => {
    const document = invoiceXml({}, { reseller_name2 });
    const buyer = document.getElementsByTagName("ram:BuyerTradeParty")[0]!;
    const address = buyer.getElementsByTagName("ram:PostalTradeAddress")[0]!;
    return Array.from(address.children).map((line) => line.tagName);
  };

  it("stands between the street and the town", () => {
    expect(buyerAddress("c/o Bookkeeping")).toEqual([
      "ram:PostcodeCode",
      "ram:LineOne",
      "ram:LineTwo",
      "ram:CityName",
      "ram:CountryID",
    ]);
  });

  it.each([null, ""])("is left out for %j", (name2) => {
    expect(buyerAddress(name2)).not.toContain("ram:LineTwo");
  });
});
