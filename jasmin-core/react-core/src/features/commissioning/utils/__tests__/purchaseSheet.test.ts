import { describe, expect, it } from "vitest";
import { formatNumber } from "@shared/utils/numberFormat";
import { buildPurchaseSheetRows } from "../purchaseSheet";

const german = {
  format: (value: number, decimals: number) =>
    formatNumber(value, decimals, "de-DE"),
  decimalChar: ",",
};

/** The sheet's row for a purchase list row as the page computes it. */
const sheetRow = (fields: Record<string, unknown>) =>
  buildPurchaseSheetRows(
    [
      {
        id: "oranges",
        unit: "KG",
        computed_article_with_size: "Oranges",
        computed_unit_label: "kg",
        amount_per_pu: null,
        computed_to_purchase_combined: 60,
        additional_theoretical_purchase_amount: 0,
        computed_total_purchase_list_amount: 0,
        note: "",
        ...fields,
      },
    ],
    german,
  )[0]!;

describe("buildPurchaseSheetRows", () => {
  it("orders in the article's unit where a row has no amount per PU", () => {
    expect(sheetRow({})).toMatchObject({
      unitLabel: "kg",
      amountPerPu: null,
      packagingUnits: null,
      amountInUnit: { whole: "60", fraction: ",00" },
    });
  });

  it("counts the office's correction in, and orders nothing where it takes the need away", () => {
    expect(
      sheetRow({ additional_theoretical_purchase_amount: -12.5 }).amountInUnit,
    ).toEqual({ whole: "47", fraction: ",50" });
    expect(
      sheetRow({ additional_theoretical_purchase_amount: -60 }).amountInUnit,
    ).toBeNull();
  });

  it("prints pieces at their own precision", () => {
    expect(
      sheetRow({ unit: "PCS", computed_to_purchase_combined: 120 }).amountInUnit,
    ).toEqual({ whole: "120", fraction: ",0" });
  });

  it("orders in packaging units where a row has an amount per PU", () => {
    const row = sheetRow({
      amount_per_pu: "15.000",
      computed_total_purchase_list_amount: 4,
    });
    expect(row).toMatchObject({
      amountPerPu: { whole: "15", fraction: ",00" },
      packagingUnits: { whole: "4", fraction: ",00" },
    });
    expect(row.amountInUnit).toBeUndefined();
  });
});
