/**
 * useLinePriceColumns: the single price, discount, net line total and VAT
 * cells of an order, delivery note or invoice line, read as EditableTable
 * renders them. The shared formatting hooks are stubbed.
 */
import { render, renderHook, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import type { EditableColumnConfig, TableRecord } from "@shared/tables/BasicEditableTable/types";

// One `t` for every render, as react-i18next keeps it.
const i18nMock = vi.hoisted(() => ({
  t: (key: string, fallback?: unknown) => (typeof fallback === "string" ? fallback : key),
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: i18nMock.t,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const formatting = vi.hoisted(() => ({
  currency: { currencySymbol: "€", formatCurrency: (value: number) => `${value.toFixed(2)} €` },
  number: { format: (value: number, digits: number) => value.toFixed(digits) },
  units: { getUnitLabel: (unit: string) => unit.toLowerCase() },
}));
vi.mock("@hooks/index", () => ({
  useCurrency: () => formatting.currency,
  useNumberFormat: () => formatting.number,
  useUnitOptions: () => formatting.units,
}));

import { useLinePriceColumns } from "../useLinePriceColumns";

const line = (fields: Record<string, unknown>): TableRecord => ({ key: "l1", id: "l1", ...fields });

function cellText(column: EditableColumnConfig<TableRecord>, record: TableRecord) {
  const { container } = render(<>{column.render?.(undefined, record, 0) as ReactNode}</>);
  return container.textContent;
}

describe("useLinePriceColumns", () => {
  it("shows an order line's price per unit, discount, net total and VAT", () => {
    const { result } = renderHook(() => useLinePriceColumns({ priceWithUnit: true, priceRequired: true }));
    const { pricePerUnit, rabatt, lineNetto, taxRate } = result.current;
    const record = line({ amount: "4.000", unit: "KG", price_per_unit: "2.50", rabatt: 10, line_netto: "9.00", tax_rate: "10.00" });

    expect(pricePerUnit).toMatchObject({ inputType: "positive_decimal2", required: true, width: "9em" });
    expect(cellText(pricePerUnit, record)).toBe("2.50 €/kg");
    expect(cellText(rabatt, record)).toBe("10 %");
    expect(cellText(lineNetto, record)).toBe("9.00 €");
    expect(cellText(taxRate, record)).toBe("10.00 %");
  });

  it("computes the net total as the server would where the line has none yet", () => {
    const { result } = renderHook(() => useLinePriceColumns());

    // 3 × 1.99 = 5.97, less 15 % = 5.0745, rounded half up.
    expect(cellText(result.current.lineNetto, line({ amount: 3, price_per_unit: "1.99", rabatt: 15 }))).toBe("5.07 €");
  });

  it("shows no total on a line without an amount, and 0.00 on one priced at nothing", () => {
    const { result } = renderHook(() => useLinePriceColumns());

    expect(cellText(result.current.lineNetto, line({ amount: null, price_per_unit: "2.50", line_netto: 0 }))).toBe("");
    expect(cellText(result.current.lineNetto, line({ amount: "0.000", price_per_unit: "2.50" }))).toBe("");
    expect(cellText(result.current.lineNetto, line({ amount: 2, price_per_unit: null }))).toBe("0.00 €");
  });

  it("shows a 0 % VAT rate, and nothing where the line has none", () => {
    const { result } = renderHook(() => useLinePriceColumns());

    expect(cellText(result.current.taxRate, line({ tax_rate: "0.00" }))).toBe("0.00 %");
    expect(cellText(result.current.taxRate, line({ tax_rate: null }))).toBe("");
  });

  it("shows a document line's earlier price and discount below the ones the office changed", () => {
    const { result } = renderHook(() => useLinePriceColumns({ withDiffs: true }));
    const record = line({
      price_per_unit: "3.00",
      price_per_unit_differs: true,
      original_price_per_unit: "2.50",
      rabatt: 5,
      rabatt_differs: true,
      original_rabatt: "10",
    });

    render(<>{result.current.pricePerUnit.render?.(undefined, record, 0) as ReactNode}</>);
    render(<>{result.current.rabatt.render?.(undefined, record, 0) as ReactNode}</>);

    expect(screen.getByText("3.00 €")).toHaveClass("jasmin-diff-cell__value--changed");
    expect(screen.getByText("2.50 €")).toBeInTheDocument();
    expect(screen.getByText("10 %")).toBeInTheDocument();
    expect(screen.getAllByRole("img", { name: "table.original_value" })).toHaveLength(2);
  });

  it("lets an invoice credit a negative price and a crate line keep its VAT rate", () => {
    const { result: invoice } = renderHook(() => useLinePriceColumns({ allowNegativePrice: true }));
    const { result: crates } = renderHook(() => useLinePriceColumns({ taxRateLocked: true }));

    expect(invoice.current.pricePerUnit.inputType).toBe("decimal2");
    expect(invoice.current.taxRate).not.toHaveProperty("disabled");
    expect(crates.current.taxRate.disabled).toBe(true);
  });

  it("keeps the columns across renders with equal options", () => {
    const { result, rerender } = renderHook(() => useLinePriceColumns({ withDiffs: true, priceWithUnit: true }));
    const first = result.current;

    rerender();

    expect(result.current).toBe(first);
  });
});
