/** The countries the e-invoice states for the farm and its customer. */

import type { TFunction } from "i18next";
import { describe, expect, it } from "vitest";

import { generateZUGFeRDXML } from "../zugferd";

function party(
  tag: "ram:SellerTradeParty" | "ram:BuyerTradeParty",
  farmCountry: string | null,
  customerCountry: string | null,
) {
  const xml = generateZUGFeRDXML(
    {
      invoice: {
        invoice_number: 42,
        invoice_date: "2026-05-20",
        reseller_name: "Organic Market",
        reseller_country: customerCountry,
        reseller_uid: "123456789",
      },
      lineItems: [],
      crateItems: [],
      taxBreakdown: [{ rate: 7, netto: 100, tax: 7, brutto: 107 }],
      totals: { netto: 100, tax: 7, brutto: 107 },
    },
    { iban: "DE02 1203 0000 0000 2020 51", bic: "BYLADEM1001", beneficiary: "Farm" },
    {
      name: "Farm",
      country: farmCountry ?? undefined,
      uid: "987654321",
      payment_terms_reseller_in_days: 14,
    },
    ((key: string) => key) as unknown as TFunction,
  );
  const element = new DOMParser()
    .parseFromString(xml, "application/xml")
    .getElementsByTagName(tag)[0]!;
  const text = (name: string) =>
    element.getElementsByTagName(name)[0]?.textContent ?? null;
  return {
    country: text("ram:CountryID"),
    vatId: element
      .getElementsByTagName("ram:SpecifiedTaxRegistration")[0]!
      .getElementsByTagName("ram:ID")[0]!.textContent,
  };
}

describe("the e-invoice's countries (BT-40, BT-55)", () => {
  it.each([
    ["AT", "AT"],
    ["Österreich", "AT"],
    ["Niederlande", "NL"],
  ])("states the customer's own country %s", (country, code) => {
    expect(party("ram:BuyerTradeParty", "Deutschland", country)).toEqual({
      country: code,
      vatId: `${code}123456789`,
    });
  });

  it.each([null, "  ", "Atlantis"])(
    "takes the farm's country for a customer with %j",
    (country) => {
      expect(party("ram:BuyerTradeParty", "Deutschland", country)).toEqual({
        country: "DE",
        vatId: "DE123456789",
      });
    },
  );

  it("names no country where neither has one", () => {
    const none = { country: null, vatId: "987654321" };
    expect(party("ram:SellerTradeParty", null, null)).toEqual(none);
    expect(party("ram:BuyerTradeParty", null, null).country).toBeNull();
  });
});
