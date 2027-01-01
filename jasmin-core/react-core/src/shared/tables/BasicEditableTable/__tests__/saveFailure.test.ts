import { describe, expect, it, vi } from "vitest";

// The message comes from the server's body; the code lookup never matches here.
vi.mock("@shared/utils/apiError", () => ({
  getErrorMessage: (error: { response?: { data?: { message?: string } } }, fallback: string) =>
    error?.response?.data?.message ?? fallback,
}));

import type { TFunction } from "i18next";
import { createElement } from "react";
import { describeSaveFailure } from "../saveFailure";
import type { EditableColumnConfig } from "../types";

const columns: EditableColumnConfig[] = [
  { title: "Article", dataIndex: "share_article", inputType: "select" },
  { title: "Amount", dataIndex: "amount", inputType: "positive_decimal2" },
];

/** Price columns in a group, as the article prices have them. */
const groupedColumns: EditableColumnConfig[] = [
  { title: "Valid from", dataIndex: "valid_from", inputType: "date" },
  {
    title: "For resellers",
    dataIndex: "for_resellers",
    children: [
      {
        title: createElement("span", null, "€/kg\nfrom 1 PU"),
        dataIndex: "net_price_for_orders_kg_1",
        inputType: "positive_decimal2",
      },
      { title: "", dataIndex: "untitled", inputType: "text" },
    ],
  },
  { title: "Note", dataIndex: "note", inputType: "text" },
];

const refusal = (data: Record<string, unknown>) => ({
  isAxiosError: true,
  response: { status: 400, data },
});

/** The texts the banner is built from, as the English locale words them. */
const texts: Record<string, (options: { fields?: string; count?: number }) => string> = {
  "table.save_failed_generic": () => "Save failed",
  "table.required": () => "*",
  "table.required_missing": ({ fields, count }) =>
    count === 1 ? `Required field not filled in: ${fields}` : `Required fields not filled in: ${fields}`,
};
const messages = ((key: string, options: { fields?: string; count?: number } = {}) =>
  texts[key]!(options)) as unknown as TFunction;

/** The form's own refusal, as AntD's validateFields rejects. */
const formRefusal = (errorFields: { name: string[]; errors: string[] }[]) => ({
  errorFields,
  values: {},
  outOfDate: false,
});

describe("describeSaveFailure", () => {
  it("names the required field left empty", () => {
    const failure = describeSaveFailure(
      formRefusal([{ name: ["amount"], errors: ["*"] }]),
      columns,
      messages,
    );

    expect(failure.message).toBe("Required field not filled in: Amount");
    expect(failure.fieldErrors).toEqual({});
  });

  it("names every empty required field, then each other refused field with its reason", () => {
    const failure = describeSaveFailure(
      formRefusal([
        { name: ["share_article"], errors: ["*"] },
        { name: ["amount"], errors: ["*"] },
        { name: ["note"], errors: ["Too long."] },
      ]),
      columns,
      messages,
    );

    expect(failure.message).toBe(
      "Required fields not filled in: Article, Amount; note: Too long.",
    );
  });

  it("falls back to the general message when the form gives no reason", () => {
    const failure = describeSaveFailure(formRefusal([]), columns, messages);

    expect(failure.message).toBe("Save failed");
  });

  it("leads the banner with the titles of the columns at fault", () => {
    const failure = describeSaveFailure(
      refusal({ code: "validation_error", message: "Too big.", details: { amount: ["Too big."] } }),
      columns,
      messages,
    );

    expect(failure.message).toBe("Amount: Too big.");
    expect(failure.fieldErrors).toEqual({ amount: "Too big." });
  });

  it.each([
    ["inside a group by its own title", "net_price_for_orders_kg_1", "€/kg\nfrom 1 PU"],
    ["before the group", "valid_from", "Valid from"],
    ["after the group", "note", "Note"],
    ["without a title by the field's name", "untitled", "untitled"],
    ["the table doesn't have by the field's name", "tax_rate", "tax_rate"],
  ])("names a refused column %s", (_label, field, title) => {
    const failure = describeSaveFailure(
      refusal({ code: "validation_error", message: "Too big.", details: { [field]: ["Too big."] } }),
      groupedColumns,
      messages,
    );

    expect(failure.message).toBe(`${title}: Too big.`);
    expect(failure.fieldErrors).toEqual({ [field]: "Too big." });
  });

  it("names a required field left empty inside a group", () => {
    const failure = describeSaveFailure(
      formRefusal([{ name: ["net_price_for_orders_kg_1"], errors: ["*"] }]),
      groupedColumns,
      messages,
    );

    expect(failure.message).toBe("Required field not filled in: €/kg\nfrom 1 PU");
  });

  it.each([
    ["DRF's non-field key", "non_field_errors"],
    ["the canonical list key", "_errors"],
    ["Django's model-wide key", "__all__"],
  ])("shows a refusal under %s without a field prefix or a red border", (_label, key) => {
    const reason = "The fields year, share_article must make a unique set.";
    const failure = describeSaveFailure(
      refusal({ code: "validation_error", message: reason, details: { [key]: [reason] } }),
      columns,
      messages,
    );

    expect(failure.message).toBe(reason);
    expect(failure.fieldErrors).toEqual({});
  });

  it("shows a top-level DRF non-field refusal without a prefix", () => {
    const reason = "Duplicate entry.";
    const failure = describeSaveFailure(
      refusal({ message: reason, non_field_errors: [reason] }),
      columns,
      messages,
    );

    expect(failure.message).toBe(reason);
    expect(failure.fieldErrors).toEqual({});
  });
});
