import { describe, expect, it } from "vitest";
import {
  amountCellText,
  formatMemberAmount,
  formatPuCount,
  formatShareAmount,
} from "../amountFormat";
import { formatNumber } from "../numberFormat";

const format = (value: number, decimals: number) =>
  formatNumber(value, decimals, "de-DE");

describe("formatShareAmount", () => {
  it.each([
    [0.015, "KG", "0,015"],
    [0.004, "KG", "0,004"],
    [0.5, "KG", "0,50"],
    [1.25, "KG", "1,25"],
    [1.1, "KG", "1,10"],
    [0.075, null, "0,075"],
    [2, null, "2,00"],
    [2, "PCS", "2,0"],
    [0.5, "BUNCH", "0,5"],
    [0.25, "PCS", "0,25"],
  ])("reads %s %s as %s", (value, unit, shown) => {
    expect(formatShareAmount(value, unit, format)).toBe(shown);
  });
});

describe("amountCellText", () => {
  it.each([0, "0.000", null, undefined, "", "n/a"])("leaves %s blank", (value) => {
    expect(amountCellText(value, "KG", format, formatShareAmount)).toBe("");
  });

  it("writes an amount at its unit's precision unless given another way", () => {
    expect(amountCellText("0.015", "KG", format)).toBe("0,02");
    expect(amountCellText("0.015", "KG", format, formatShareAmount)).toBe("0,015");
  });
});

describe("formatMemberAmount", () => {
  it.each([
    [0.5, "KG", "500", "G"],
    [0.333, "KG", "333", "G"],
    [1, "KG", "1", "KG"],
    [1.5, "KG", "1,5", "KG"],
    [1.25, "KG", "1,25", "KG"],
    [2, "PCS", "2", "PCS"],
    [0.5, "BUNCH", "0,5", "BUNCH"],
    [150, "G", "150", "G"],
    [0.5, null, "0,5", null],
  ])("reads %s %s as %s %s", (value, unit, amount, shownUnit) => {
    expect(formatMemberAmount(value, unit, format)).toEqual({
      amount,
      unit: shownUnit,
    });
  });
});

describe("formatPuCount", () => {
  it.each([
    [2, "2,0"],
    [2.5, "2,5"],
    [1.25, "1,25"],
    [1 / 3, "0,33"],
    [2.999, "3,0"],
  ])("reads %s as %s", (count, shown) => {
    expect(formatPuCount(count, format)).toBe(shown);
  });
});
