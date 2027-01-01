/**
 * The purchase list's rows, each article line's together: the selected week's
 * rows with an amount, and each of next week's planned amounts on its
 * supplier's row of the week, an amount-less one included, else on a
 * next-week-only row of that supplier, whose save cannot reach next week's
 * entry. Each row takes its part of its line's stock.
 */
import { describe, expect, it } from "vitest";

import type { DocumentationSummaryRecord } from "@features/commissioning/hooks/useDocumentationSummaryPage";

import {
  expectedPurchases,
  isNextWeekOnlyRowKey,
  mergePurchaseListRows,
  purchaseAmounts,
  stockTakenByRow,
} from "../purchaseListWeeks";

const row = (overrides: Partial<DocumentationSummaryRecord>): DocumentationSummaryRecord => ({
  key: overrides.id ?? "row",
  id: "row",
  share_article: "carrot",
  share_article_name: "Carrots",
  unit: "KG",
  size: "M",
  note: "",
  theoretical_id: null,
  additional_id: null,
  forecast_plot_name: null,
  forecast_bed_number: null,
  forecast_note: null,
  theoretical_current_stock: null,
  amount_per_pu: "10",
  harvesting_crate: null,
  harvesting_crate_name: null,
  seller: "seller-1",
  seller_name: "Wholesale",
  price_per_unit: null,
  theoretical_purchase_amount: 0,
  additional_theoretical_purchase_amount: 0,
  purchase_amount: null,
  ...overrides,
});

describe("mergePurchaseListRows", () => {
  it("lists only the week's rows with an amount when next week isn't included", () => {
    const listed = row({ id: "a", theoretical_purchase_amount: 5 });
    const bought = row({ id: "b", share_article: "leek", purchase_amount: "2" });
    const empty = row({ id: "c", share_article: "kale" });

    const rows = mergePurchaseListRows([listed, bought, empty], undefined);

    expect(rows.map((r) => r.id)).toEqual(["a", "b"]);
    expect(rows.every((r) => r.next_week_theoretical === 0)).toBe(true);
  });

  it("copies the rows instead of changing the cached ones", () => {
    const listed = row({ id: "a", theoretical_purchase_amount: 5 });
    const [merged] = mergePurchaseListRows([listed], []);
    expect(merged).not.toBe(listed);
    expect(listed.next_week_theoretical).toBeUndefined();
  });

  it("gives each listed row next week's theoretical amount of its line", () => {
    const current = row({ id: "a", theoretical_purchase_amount: 5 });
    const nextSameLine = row({ id: "n1", theoretical_purchase_amount: 8 });
    const nextOtherSize = row({ id: "n2", size: "L", theoretical_purchase_amount: 0 });

    const rows = mergePurchaseListRows([current], [nextSameLine, nextOtherSize]);

    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ id: "a", next_week_theoretical: 8 });
  });

  it("gives next week's amount of a line to its supplier's row only", () => {
    const other = row({ id: "a", seller: "seller-2", purchase_amount: "3" });
    const planned = row({ id: "b", seller: "seller-1", theoretical_purchase_amount: 5 });
    const next = row({ id: "n1", seller: "seller-1", theoretical_purchase_amount: 8 });

    const rows = mergePurchaseListRows([other, planned], [next]);

    expect(rows.map((r) => [r.id, r.next_week_theoretical])).toEqual([
      ["a", 0],
      ["b", 8],
    ]);
  });

  it("gives a supplier without a row this week a next-week-only row beside its line's", () => {
    const bought = row({ id: "a", seller: "seller-2", purchase_amount: "3" });
    const leeks = row({ id: "l", share_article: "leek", theoretical_purchase_amount: 2 });
    const next = row({ id: "n1", seller: "seller-1", theoretical_purchase_amount: 8 });

    const rows = mergePurchaseListRows([bought, leeks], [next]);

    expect(rows.map((r) => [r.id, r.next_week_theoretical])).toEqual([
      ["a", 0],
      ["next_week_only:carrot_KG_M_seller-1", 8],
      ["l", 0],
    ]);
  });

  it("puts next week's amount on its supplier's amount-less row beside a listed one", () => {
    const planned = row({ id: "a", seller: "seller-2", theoretical_purchase_amount: 5 });
    const empty = row({ id: "b" });
    const next = row({ id: "n1", theoretical_purchase_amount: 8 });

    const rows = mergePurchaseListRows([planned, empty], [next]);

    expect(rows.map((r) => [r.id, r.next_week_theoretical])).toEqual([
      ["a", 0],
      ["b", 8],
    ]);
  });

  it("puts next week's amount without a supplier on the row without one", () => {
    const planned = row({ id: "a", theoretical_purchase_amount: 10 });
    const loose = row({ id: "b", seller: null, additional_theoretical_purchase_amount: 3 });
    const next = row({ id: "n1", seller: null, theoretical_purchase_amount: 6 });

    const rows = mergePurchaseListRows([loose, planned], [next]);

    expect(rows.map((r) => [r.id, r.next_week_theoretical])).toEqual([
      ["b", 6],
      ["a", 0],
    ]);
  });

  it("gives each supplier's row its own amount of next week", () => {
    const first = row({ id: "a", seller: "seller-1", theoretical_purchase_amount: 5 });
    const second = row({ id: "b", seller: "seller-2", theoretical_purchase_amount: 3 });
    const nextFirst = row({ id: "n1", seller: "seller-1", theoretical_purchase_amount: 8 });
    const nextSecond = row({ id: "n2", seller: "seller-2", theoretical_purchase_amount: 2 });

    const rows = mergePurchaseListRows([first, second], [nextSecond, nextFirst]);

    expect(rows.map((r) => [r.id, r.next_week_theoretical])).toEqual([
      ["a", 8],
      ["b", 2],
    ]);
  });

  it("adds up next week's amounts that go to the same row", () => {
    const current = row({ id: "a", theoretical_purchase_amount: 5 });
    const nextPlanned = row({ id: "n1", theoretical_purchase_amount: 8 });
    const nextOtherDay = row({ id: "n2", theoretical_purchase_amount: 2 });

    const rows = mergePurchaseListRows([current], [nextPlanned, nextOtherDay]);

    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ id: "a", next_week_theoretical: 10 });
  });

  it("adds a next-week-only row for a line the week lacks", () => {
    const next = row({
      id: "n1",
      share_article: "leek",
      theoretical_id: "theo-next",
      additional_id: "add-next",
      theoretical_purchase_amount: 4,
      additional_theoretical_purchase_amount: 1,
      purchase_amount: "3",
      note: "next week's note",
    });

    const added = mergePurchaseListRows([], [next])[0]!;

    expect(added.id).toBe("next_week_only:leek_KG_M_seller-1");
    expect(isNextWeekOnlyRowKey(added.id)).toBe(true);
    expect(added).toMatchObject({
      share_article: "leek",
      seller: "seller-1",
      amount_per_pu: "10",
      theoretical_id: null,
      additional_id: null,
      theoretical_purchase_amount: 0,
      additional_theoretical_purchase_amount: 0,
      purchase_amount: null,
      note: "",
      next_week_theoretical: 4,
    });
  });

  it("adds a next-week-only row for each supplier of a line the week lacks", () => {
    const first = row({ id: "n1", share_article: "leek", theoretical_purchase_amount: 4 });
    const second = row({
      id: "n2",
      share_article: "leek",
      seller: "seller-2",
      theoretical_purchase_amount: 2,
    });

    const rows = mergePurchaseListRows([], [first, second]);

    expect(rows.map((r) => [r.id, r.seller, r.next_week_theoretical])).toEqual([
      ["next_week_only:leek_KG_M_seller-1", "seller-1", 4],
      ["next_week_only:leek_KG_M_seller-2", "seller-2", 2],
    ]);
  });

  it("shows the week's own amount-less row for a line next week needs", () => {
    const currentEmpty = row({ id: "own", share_article: "leek" });
    const next = row({ id: "n1", share_article: "leek", theoretical_purchase_amount: 4 });

    const rows = mergePurchaseListRows([currentEmpty], [next]);

    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ id: "own", next_week_theoretical: 4 });
  });

  it("skips next week's lines without a theoretical amount or already listed", () => {
    const current = row({ id: "a", theoretical_purchase_amount: 5 });
    const nextListed = row({ id: "n1", theoretical_purchase_amount: 6 });
    const nextNothing = row({ id: "n2", share_article: "kale", theoretical_purchase_amount: 0 });

    const rows = mergePurchaseListRows([current], [nextListed, nextNothing]);

    expect(rows.map((r) => r.id)).toEqual(["a"]);
  });

  it("keeps a picked supplier's rows with their part of the line's stock", () => {
    const other = row({
      id: "a",
      seller: "seller-2",
      theoretical_purchase_amount: 5,
      theoretical_current_stock: 6,
    });
    const picked = row({ id: "b", theoretical_purchase_amount: 3, theoretical_current_stock: 6 });

    const rows = mergePurchaseListRows([other, picked], undefined, "seller-1");

    expect(rows.map((r) => [r.id, r.stock_taken])).toEqual([["b", 1]]);
  });

  it("treats a missing current week as empty", () => {
    const next = row({ id: "n1", theoretical_purchase_amount: 2 });
    expect(mergePurchaseListRows(undefined, [next])).toHaveLength(1);
    expect(mergePurchaseListRows(undefined, undefined)).toEqual([]);
  });
});

describe("stockTakenByRow", () => {
  it("takes a line's stock off its suppliers' rows once, in turn", () => {
    const first = row({ id: "a", theoretical_purchase_amount: 5, theoretical_current_stock: 4 });
    const second = row({
      id: "b",
      seller: "seller-2",
      theoretical_purchase_amount: 3,
      theoretical_current_stock: 4,
    });

    const taken = stockTakenByRow([first, second]);

    expect([taken.get(first), taken.get(second)]).toEqual([4, 0]);
  });

  it("shows what is left of the stock on the line's last row", () => {
    const first = row({ id: "a", theoretical_purchase_amount: 5, theoretical_current_stock: 20 });
    const second = row({
      id: "b",
      seller: "seller-2",
      theoretical_purchase_amount: 2,
      next_week_theoretical: 1,
      theoretical_current_stock: 20,
    });

    const taken = stockTakenByRow([first, second]);

    expect([taken.get(first), taken.get(second)]).toEqual([5, 15]);
  });

  it("gives a line's only row its whole stock, and none for a negative one", () => {
    const carrots = row({ id: "a", theoretical_purchase_amount: 5, theoretical_current_stock: 9 });
    const leeks = row({ id: "b", share_article: "leek", theoretical_current_stock: -3 });
    const kale = row({ id: "c", share_article: "kale" });

    const taken = stockTakenByRow([carrots, leeks, kale]);

    expect([taken.get(carrots), taken.get(leeks), taken.get(kale)]).toEqual([9, 0, 0]);
  });
});

describe("purchaseAmounts", () => {
  it("counts an order typed in the article's unit in the row's amount per PU, its amount unchanged", () => {
    const planned = { theoretical_purchase_amount: 60, additional_theoretical_purchase_amount: 30 };

    expect(purchaseAmounts(row({ ...planned, amount_per_pu: "15.000" }))).toMatchObject({
      theoreticalPurchaseInPu: 4,
      additionalPurchaseInPu: 2,
      totalPurchaseListAmount: 6,
    });
    // 30 kg are no whole number of 25 kg PUs: 1.2, still 30 kg.
    expect(purchaseAmounts(row({ ...planned, amount_per_pu: "25.000" }))).toMatchObject({
      theoreticalPurchaseInPu: 3,
      additionalPurchaseInPu: 1.2,
    });
  });
});

describe("expectedPurchases", () => {
  it("asks for the plan less the stock, in full packaging units, plus the correction", () => {
    const carrots = row({
      id: "a",
      theoretical_purchase_amount: 25,
      additional_theoretical_purchase_amount: 5,
      theoretical_current_stock: 4,
    });
    const leeks = { ...carrots, id: "b", share_article: "leek", amount_per_pu: null };

    // 21 are left to buy: three PUs of 10, or 21 as they are.
    expect([...expectedPurchases([carrots, leeks])]).toEqual([
      ["a", 35],
      ["b", 26],
    ]);
  });

  it("takes the stock off a line's suppliers once", () => {
    const line = { theoretical_current_stock: 6, amount_per_pu: null };
    const first = row({ id: "a", theoretical_purchase_amount: 5, ...line });
    const second = row({ id: "b", seller: "seller-2", theoretical_purchase_amount: 3, ...line });

    expect([...expectedPurchases([first, second])]).toEqual([
      ["a", 0],
      ["b", 2],
    ]);
  });

  it("is 0 where the stock covers the plan or a correction cancels it", () => {
    const covered = row({ id: "a", theoretical_purchase_amount: 5, theoretical_current_stock: 20 });
    const cancelled = row({
      id: "b",
      share_article: "leek",
      theoretical_purchase_amount: 10,
      additional_theoretical_purchase_amount: -20,
    });

    expect([...expectedPurchases([covered, cancelled])]).toEqual([
      ["a", 0],
      ["b", 0],
    ]);
  });

  it("has no entry for a row nothing is planned on", () => {
    const bought = row({ id: "a", purchase_amount: "3", theoretical_current_stock: 20 });
    expect(expectedPurchases([bought]).size).toBe(0);
  });
});

describe("isNextWeekOnlyRowKey", () => {
  it("recognises only the next-week-only prefix on a string key", () => {
    expect(isNextWeekOnlyRowKey("next_week_only:leek_KG_M")).toBe(true);
    expect(isNextWeekOnlyRowKey("AB12cdEFgh34")).toBe(false);
    expect(isNextWeekOnlyRowKey(-1)).toBe(false);
    expect(isNextWeekOnlyRowKey(undefined)).toBe(false);
  });
});
