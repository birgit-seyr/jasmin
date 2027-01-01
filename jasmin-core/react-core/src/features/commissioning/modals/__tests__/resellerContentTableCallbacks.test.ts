/**
 * The reseller content tables seed a new line with size M, unit KG and the
 * tenant's default tax rate, stamp the parent document on every save and
 * refuse a new line that repeats a listed article, size and unit.
 */
import type { FormInstance } from "antd";
import { describe, expect, it, vi } from "vitest";

import { RowSaveRefused } from "@shared/tables/BasicEditableTable/RowSaveRefused";

import { makeContentCustomEdit, makeLineCustomSave } from "../resellerContentTableCallbacks";

const fakeForm = () =>
  ({ setFieldsValue: vi.fn() }) as unknown as FormInstance & {
    setFieldsValue: ReturnType<typeof vi.fn>;
  };

describe("makeContentCustomEdit", () => {
  it("seeds a new line with the defaults, in the form and the record", () => {
    const form = fakeForm();
    const record = makeContentCustomEdit(7)({ key: -1, note: "x" }, form);
    const defaults = { size: "M", unit: "KG", tax_rate: 7 };
    expect(form.setFieldsValue).toHaveBeenCalledWith(defaults);
    expect(record).toEqual({ key: -1, note: "x", ...defaults });
  });

  it("leaves a saved line alone", () => {
    const form = fakeForm();
    const saved = { key: "line-1", size: "L", unit: "PCS", tax_rate: 19 };
    expect(makeContentCustomEdit(7)(saved, form)).toBe(saved);
    expect(form.setFieldsValue).not.toHaveBeenCalled();
  });
});

describe("makeLineCustomSave", () => {
  const REPEATED = "Already listed";
  const carrots = { share_article: "art-carrot", size: "M", unit: "KG" };
  // The same carrots at two prices, as the server bills them.
  const rows = [
    { key: "line-1", id: "line-1", ...carrots, price_per_unit: "3.50" },
    { key: "line-2", id: "line-2", ...carrots, price_per_unit: "3.00" },
  ];
  const save = makeLineCustomSave("invoice", "inv-1", rows, REPEATED);

  it("stamps the parent document onto the row", () => {
    expect(save({ share_article: "art-leek", amount: 2 }, { key: -1 })).toEqual({
      share_article: "art-leek",
      amount: 2,
      invoice: "inv-1",
    });
  });

  it("overrides a stale parent value on the row", () => {
    expect(save({ invoice: "inv-0" }, { key: "line-1" })).toEqual({
      invoice: "inv-1",
    });
  });

  it("refuses a new line repeating a listed article, size and unit, on the article", () => {
    let refusal: unknown;
    try {
      save({ ...carrots, amount: "1" }, { key: -1 });
    } catch (error) {
      refusal = error;
    }

    expect(refusal).toBeInstanceOf(RowSaveRefused);
    expect((refusal as RowSaveRefused).message).toBe(REPEATED);
    expect((refusal as RowSaveRefused).fieldErrors).toEqual({
      share_article_name: REPEATED,
    });
  });

  it("takes a new line of a listed article in another size or unit", () => {
    for (const line of [
      { ...carrots, size: "L" },
      { ...carrots, unit: "PCS" },
    ]) {
      expect(save(line, { key: -1 })).toEqual({ ...line, invoice: "inv-1" });
    }
  });

  it("saves a listed line that shares its article, size and unit with another", () => {
    const edited = { ...carrots, price_per_unit: "3.20" };

    expect(save(edited, { key: "line-2" })).toEqual({
      ...edited,
      invoice: "inv-1",
    });
  });

  it("doesn't check a new line against the unsaved draft itself", () => {
    const saveDraft = makeLineCustomSave(
      "invoice",
      "inv-1",
      [{ key: -1, ...carrots }],
      REPEATED,
    );

    expect(saveDraft(carrots, { key: -1 })).toEqual({
      ...carrots,
      invoice: "inv-1",
    });
  });
});
