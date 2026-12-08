/**
 * useExpectedActualColumns: the expected and the actual amount of the harvest,
 * purchase and stock documentation. The number format is stubbed to fixed
 * decimals.
 */
import { render, renderHook, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";
import { cellText, titleText } from "./columnTestHelpers";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) => (typeof fallback === "string" ? fallback : key),
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const numberFormat = vi.hoisted(() => ({
  format: (value: number, decimals: number) => value.toFixed(decimals),
}));
vi.mock("@hooks/useNumberFormat", () => ({ useNumberFormat: () => numberFormat }));

import { useExpectedActualColumns } from "../useExpectedActualColumns";

const row = (fields: Record<string, unknown>): TableRecord => ({ key: "r1", id: "r1", ...fields });
const planned = (record: TableRecord) => record.planned;
const recorded = (record: TableRecord) => record.recorded;

const columnsFor = (wholeNumbers?: boolean, expectedTooltipKey?: string) =>
  renderHook(() =>
    useExpectedActualColumns({
      expectedKey: "theoretical_harvest",
      expectedTitleKey: "commissioning.expected_harvest",
      expectedTooltipKey,
      expectedAmount: planned,
      actualTitleKey: "commissioning.actual_harvest",
      actualAmount: recorded,
      wholeNumbers,
    }),
  ).result.current;

describe("useExpectedActualColumns", () => {
  it("shows the expected amount only and lets the actual amount be entered", () => {
    const { expectedColumn, actualColumn } = columnsFor();

    expect(expectedColumn).toMatchObject({ key: "theoretical_harvest", readOnly: true, disabled: true });
    expect(actualColumn).toMatchObject({ dataIndex: "amount", inputType: "positive_decimal2" });
  });

  it("shows both amounts at their unit's precision, and nothing for none", () => {
    const { expectedColumn, actualColumn } = columnsFor();
    const carrots = row({ unit: "KG", planned: 12.5, recorded: "0.00" });
    const lettuce = row({ unit: "PCS", planned: 40, recorded: null });

    expect(cellText(expectedColumn, null, carrots)).toBe("12.50");
    expect(cellText(actualColumn, null, carrots)).toBe("0.00");
    expect(cellText(expectedColumn, null, lettuce)).toBe("40.0");
    expect(cellText(actualColumn, null, lettuce)).toBe("");
  });

  it("counts stock in whole numbers, a negative expected stock included, and marks a row not counted yet", () => {
    const { expectedColumn, actualColumn } = columnsFor(true);
    const counted = row({ unit: "KG", planned: -4, recorded: 38 });
    const notCounted = row({ unit: "KG", planned: null, recorded: "" });

    expect(actualColumn.inputType).toBe("positive_integer");
    expect(cellText(expectedColumn, null, counted)).toBe("-4");
    expect(cellText(actualColumn, null, counted)).toBe("38");
    expect(cellText(expectedColumn, null, notCounted)).toBe("-");
    expect(cellText(actualColumn, null, notCounted)).toBe("-");
  });

  it("puts a hint beside the expected title when one is given", () => {
    const hint = "tooltip.negative_amounts_in_current_stock";
    const withHint = render(<>{columnsFor(false, hint).expectedColumn.title}</>);
    const withoutHint = render(<>{columnsFor(false).expectedColumn.title}</>);

    expect(within(withHint.container).getByRole("img", { name: hint })).toBeInTheDocument();
    expect(within(withoutHint.container).queryByRole("img")).not.toBeInTheDocument();
    expect(titleText(columnsFor(false).expectedColumn.title)).toBe("commissioning.expected_harvest");
  });
});
