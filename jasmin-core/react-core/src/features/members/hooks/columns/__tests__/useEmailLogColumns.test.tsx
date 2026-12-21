/**
 * useEmailLogColumns: the columns the email log page and a member's sent
 * emails share. The time format and the purpose names are stubbed.
 */
import { render, renderHook } from "@testing-library/react";
import type { TableColumnType } from "antd";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) => (typeof fallback === "string" ? fallback : key),
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const stubs = vi.hoisted(() => ({
  time: { formatDateTime: (iso: string) => `at ${iso}` },
  purposeLabel: (purpose: string) => ({ offer: "Angebot", invoice: "Rechnung" })[purpose] ?? purpose,
}));
vi.mock("@hooks/index", () => ({ useTimeFormat: () => stubs.time }));
vi.mock("../../useEmailPurposeLabel", () => ({ useEmailPurposeLabel: () => stubs.purposeLabel }));

import { useEmailLogColumns } from "../useEmailLogColumns";

interface Row {
  created_at: string;
  subject: string;
  purpose: string;
  status: string;
  sent_at: string | null;
  recipient?: string;
}

const email = (fields: Partial<Row>): Row => ({
  created_at: "2026-12-01T09:00:00Z",
  subject: "Dein Angebot",
  purpose: "offer",
  status: "sent",
  sent_at: null,
  ...fields,
});

const column = (columns: TableColumnType<Row>[], key: string) => columns.find((c) => c.key === key)!;

function cellText(col: TableColumnType<Row>, row: Row) {
  const value = row[col.dataIndex as keyof Row];
  const { container } = render(<>{col.render?.(value, row, 0) as ReactNode}</>);
  return container.textContent;
}

describe("useEmailLogColumns", () => {
  it("names the recipient only on the list of everyone's emails", () => {
    const { result: everyone } = renderHook(() => useEmailLogColumns<Row>({ showRecipient: true }));
    const { result: oneMember } = renderHook(() => useEmailLogColumns<Row>());

    expect(everyone.current.map((c) => c.key)).toEqual(["created_at", "recipient", "subject", "purpose", "status", "sent_at"]);
    expect(oneMember.current.map((c) => c.key)).toEqual(["created_at", "subject", "purpose", "status", "sent_at"]);
  });

  it("lists the newest email first and sorts the purposes by their names", () => {
    const { result } = renderHook(() => useEmailLogColumns<Row>());
    const columns = result.current as TableColumnType<Row>[];
    const sortPurpose = column(columns, "purpose").sorter as (a: Row, b: Row) => number;

    expect(column(columns, "created_at").defaultSortOrder).toBe("descend");
    expect(sortPurpose(email({ purpose: "offer" }), email({ purpose: "invoice" }))).toBeLessThan(0);
    expect(cellText(column(columns, "purpose"), email({ purpose: "invoice" }))).toBe("Rechnung");
  });

  it("shows when an email went out, and a dash for one still waiting", () => {
    const { result } = renderHook(() => useEmailLogColumns<Row>());
    const sentAt = column(result.current as TableColumnType<Row>[], "sent_at");

    expect(cellText(sentAt, email({ sent_at: "2026-12-01T09:05:00Z" }))).toBe("at 2026-12-01T09:05:00Z");
    expect(cellText(sentAt, email({ sent_at: null }))).toBe("—");
  });
});
