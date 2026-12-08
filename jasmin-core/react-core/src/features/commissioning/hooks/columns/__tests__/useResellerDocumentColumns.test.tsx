/**
 * useResellerDocumentColumns: the order overview's document columns the
 * delivery-note, invoice and payment pages share, read as EditableTable
 * renders them. The shared formatting hooks are stubbed.
 */
import { render, renderHook, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import type { CombinedOrderOverview } from "@shared/api/generated/models";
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
  currency: { formatCurrency: (value: number) => `${value.toFixed(2)} €` },
  date: { formatDate: (iso?: string | null) => (iso ? iso.split("-").reverse().join(".") : "") },
}));
vi.mock("@hooks/index", () => ({
  useCurrency: () => formatting.currency,
  useDateFormat: () => formatting.date,
}));

import { useResellerDocumentColumns } from "../useResellerDocumentColumns";

type Row = CombinedOrderOverview & TableRecord;

const row = (fields: Partial<CombinedOrderOverview>) => ({ key: "o1", id: "o1", ...fields }) as Row;

function cellText(column: EditableColumnConfig<Row>, record: Row) {
  const { container } = render(<>{column.render?.(undefined, record, 0) as ReactNode}</>);
  return container.textContent;
}

describe("useResellerDocumentColumns", () => {
  it("gives every date one width and every number another, shown and sorted but never saved", () => {
    const { result } = renderHook(() => useResellerDocumentColumns());
    const { orderDate, deliveryNoteDate, invoiceDate, orderNumber, deliveryNoteNumber, invoiceNumber } = result.current;

    for (const column of [orderDate, deliveryNoteDate, invoiceDate]) {
      expect(column).toMatchObject({ inputType: "date", width: "10em", align: "center", readOnly: true, sortable: true });
    }
    for (const column of [orderNumber, deliveryNoteNumber, invoiceNumber]) {
      expect(column).toMatchObject({ width: "12em", align: "left", readOnly: true, sortable: true });
    }
    expect(cellText(invoiceDate, row({ invoice_date: "2026-05-21" }))).toBe("21.05.2026");
  });

  it("tells a finalized number from a provisional one", () => {
    const { result } = renderHook(() => useResellerDocumentColumns());

    expect(cellText(result.current.orderNumber, row({ order_number: "BE-7", order_is_finalized: true }))).toBe(
      "commissioning.finalizedBE-7",
    );
    expect(cellText(result.current.orderNumber, row({ order_number: "BE-8v", order_is_finalized: false }))).toBe(
      "commissioning.not_finalizedBE-8v",
    );
  });

  it("shows a cancelled invoice's storno number beside it", () => {
    const { result } = renderHook(() => useResellerDocumentColumns());
    const record = row({
      invoice_number: "RE-1",
      has_finalized_invoice: true,
      invoice_cancelled_by: "inv-2",
      invoice_storno_number: "ST-1",
    });

    render(<>{result.current.invoiceNumber.render?.(undefined, record, 0) as ReactNode}</>);

    expect(screen.getByText("commissioning.storno_short ST-1")).toBeInTheDocument();
  });

  it("puts the delivery note's download beside its number only where the page asks for it", () => {
    const record = row({ delivery_note_id: "dn-1", delivery_note_number: "LS-1", delivery_note_is_finalized: true });
    const { result: plain } = renderHook(() => useResellerDocumentColumns());
    const { result: withDownload } = renderHook(() => useResellerDocumentColumns({ withDeliveryNoteDownload: true }));

    render(<>{plain.current.deliveryNoteNumber.render?.(undefined, record, 0) as ReactNode}</>);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();

    render(<>{withDownload.current.deliveryNoteNumber.render?.(undefined, record, 0) as ReactNode}</>);
    expect(screen.getByRole("button", { name: "commissioning.download_delivery_note_n" })).toBeInTheDocument();
  });

  it("shows the net total as money, and a missing one as zero", () => {
    const { result } = renderHook(() => useResellerDocumentColumns());

    expect(result.current.sumNetto).toMatchObject({ inputType: "decimal2", width: "8em", align: "right" });
    expect(cellText(result.current.sumNetto, row({ sum_netto: "120.00" }))).toBe("120.00 €");
    expect(cellText(result.current.sumNetto, row({ sum_netto: null }))).toBe("0.00 €");
  });

  it("keeps the columns across renders with equal options", () => {
    const { result, rerender } = renderHook(() => useResellerDocumentColumns({ withDeliveryNoteDownload: true }));
    const first = result.current;

    rerender();

    expect(result.current).toBe(first);
  });
});
