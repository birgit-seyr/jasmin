/**
 * ExportCsvPricesCrate: the price every crate has on a date the office picks,
 * as CSV. The date dialog it renders is a stub that loads the rows for one
 * date; the generated price list hook is the mocking boundary and lists every
 * price a crate ever had, newest first, as the backend does.
 */

import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock();
  return { useTenant: () => tenant };
});

const CRATE_PRICES = [
  { id: "small-2027", crate: "small", name: "Small", price: "4.00", valid_from: "2027-01-04", valid_until: null },
  { id: "small-2026", crate: "small", name: "Small", price: "3.00", valid_from: "2026-01-05", valid_until: "2027-01-03" },
  { id: "large-2025", crate: "large", name: "Large", price: "6.00", valid_from: "2025-01-06", valid_until: null },
];

const api = vi.hoisted(() => ({ prices: undefined as unknown, enabled: [] as unknown[] }));
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningCrateNetPricesList: (
    _params: unknown,
    options: { query: { enabled: boolean } },
  ) => {
    api.enabled.push(options.query.enabled);
    return { data: api.prices, isLoading: false };
  },
}));

type Rows = { rows: { id: string }[] | null };
const dialog = vi.hoisted(() => ({
  loadedDate: null as string | null,
  result: null as unknown,
}));
vi.mock("../ExportCsvAtDateModal", () => ({
  default: function DateDialogStub({ useRows }: { useRows: (date: string | null) => unknown }) {
    dialog.result = useRows(dialog.loadedDate);
    return null;
  },
}));

import ExportCsvPricesCrate from "../ExportCsvPricesCrate";

function pricesExportedFor(date: string | null) {
  dialog.loadedDate = date;
  render(<ExportCsvPricesCrate open onClose={() => {}} />);
  return (dialog.result as Rows).rows?.map((row) => row.id) ?? null;
}

beforeEach(() => {
  api.prices = CRATE_PRICES;
  api.enabled = [];
});

describe("ExportCsvPricesCrate", () => {
  it("exports the one price each crate has on the date", () => {
    expect(pricesExportedFor("2027-01-15")).toEqual(["small-2027", "large-2025"]);
    expect(pricesExportedFor("2026-12-15")).toEqual(["small-2026", "large-2025"]);
  });

  it("counts a price from its first through its last day", () => {
    expect(pricesExportedFor("2027-01-03")).toContain("small-2026");
    expect(pricesExportedFor("2027-01-04")).toContain("small-2027");
  });

  it("leaves out a crate without a price on the date", () => {
    expect(pricesExportedFor("2025-06-02")).toEqual(["large-2025"]);
  });

  it("asks for nothing before a date is loaded", () => {
    expect(pricesExportedFor(null)).toBeNull();
    expect(api.enabled).toEqual([false]);
  });
});
