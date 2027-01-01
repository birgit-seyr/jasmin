/**
 * DocumentationPurchase's expected amounts: the purchase list's, the week's
 * plan less the row's part of the stock, shown in the table and booked by "set
 * as expected". A plan the stock covers is expected as 0, and booking that 0
 * counts as an entry. The generated client is the mocking boundary.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Tuesday of week 41, set before the page reads "today".
const NOW = vi.hoisted(() => {
  const now = new Date(2026, 9, 6, 12, 0);
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(now);
  return now;
});

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({ tenant: { organic_control_number: "" } });
  return { useTenant: () => tenant };
});
vi.mock("@shared/contexts/ModalContext", () => ({
  useModal: () => ({ isModalMode: false }),
}));
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: ["office"] } }),
}));
vi.mock("@features/commissioning/modals", () => ({
  ExportCsvPurchase: () => null,
  ShareArticleModal: () => null,
}));
vi.mock("@features/commissioning/modals/OrganicCertificatesModal", () => ({
  default: () => null,
}));

const api = vi.hoisted(() => ({
  summary: vi.fn<() => Promise<unknown>>(),
  storages: vi.fn<() => Promise<unknown>>(),
  sellers: vi.fn<() => Promise<unknown>>(),
  setAsExpected: vi.fn(),
}));
vi.mock("@shared/api/generated/commissioning/commissioning", async () => {
  const { useQuery } = await import("@tanstack/react-query");
  const summaryKey = (params?: unknown) => ["summary", params];
  return {
    useCommissioningDocumentationSummarySummaryRetrieve: (
      params: unknown,
      options?: { query?: { enabled?: boolean } },
    ) =>
      useQuery({
        queryKey: summaryKey(params),
        queryFn: async () => api.summary(),
        enabled: options?.query?.enabled,
      }),
    getCommissioningDocumentationSummarySummaryRetrieveQueryKey: summaryKey,
    useCommissioningStoragesList: () =>
      useQuery({ queryKey: ["storages"], queryFn: async () => api.storages() }),
    useCommissioningShareArticlesList: () =>
      useQuery({ queryKey: ["share_articles"], queryFn: async () => [] }),
    getCommissioningShareArticlesListQueryKey: () => ["share_articles"],
    useCommissioningResellersList: () =>
      useQuery({ queryKey: ["resellers"], queryFn: async () => api.sellers() }),
    useCommissioningResellersRetrieve: () =>
      useQuery({ queryKey: ["reseller"], queryFn: async () => null, enabled: false }),
    commissioningResellersPartialUpdate: vi.fn(),
    commissioningPurchaseCreate: vi.fn(),
    commissioningPurchasePartialUpdate: vi.fn(),
    commissioningPurchaseDestroy: vi.fn(),
    commissioningPurchaseBulkSetAsExpectedCreate: (body: unknown): unknown =>
      api.setAsExpected(body),
    commissioningPurchaseExportCsvRetrieve: vi.fn(),
  };
});

import DocumentationPurchase from "../DocumentationPurchase";
import type { Row } from "./documentationPurchase.fixtures";
import {
  ACTUAL,
  COLD_STORE,
  EXPECTED,
  ONIONS,
  PACKING_SHED,
  purchaseRow,
  RIVERSIDE,
  soldBy,
  SUNNY_HILL,
} from "./documentationPurchase.fixtures";

const setAsExpected = () =>
  screen.getByRole("button", { name: "commissioning.set_as_expected_purchase_for" });

const bodyRows = () =>
  Array.from(document.querySelectorAll<HTMLElement>(".ant-table-tbody > tr.ant-table-row"));

/** The texts of the rows' cells under the column titled ``title``. */
function column(title: string): (string | null)[] {
  const index = screen
    .getAllByRole("columnheader")
    .findIndex((header) => header.textContent === title);
  return bodyRows().map((row) => within(row).getAllByRole("cell")[index]!.textContent);
}

/** What the week's summary answers with; booking writes to its first row. */
let week: Row[];

/** 100 kg of onions planned from Sunny Hill. */
const plannedOnions = (fields: Partial<Row> = {}) =>
  purchaseRow(ONIONS, COLD_STORE, {
    theoretical_purchase_amount: 100,
    ...soldBy(SUNNY_HILL),
    ...fields,
  });

async function renderWeek(...rows: Row[]) {
  week = rows;
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <DocumentationPurchase />
    </QueryClientProvider>,
  );
  await waitFor(() => expect(bodyRows()).toHaveLength(rows.length));
  await userEvent.click(within(bodyRows()[0]!).getByRole("checkbox"));
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  api.storages.mockReset().mockResolvedValue([COLD_STORE, PACKING_SHED]);
  api.sellers.mockReset().mockResolvedValue([SUNNY_HILL, RIVERSIDE]);
  api.summary.mockReset().mockImplementation(async () => [...week]);
  api.setAsExpected.mockReset().mockImplementation(
    async (body: { selectedData: { theoretical_purchase_amount: string }[] }) => {
      const purchase_amount = body.selectedData[0]!.theoretical_purchase_amount;
      week = week.map((row, index) => (index === 0 ? { ...row, purchase_amount } : row));
    },
  );
});

afterEach(() => {
  vi.useRealTimers();
});

describe("DocumentationPurchase expected amounts", () => {
  it.each([
    ["the plan less the stock", 20, null, "80,00", "80.00"],
    ["0 where the stock covers the plan", 120, null, "0,00", "0.00"],
    ["full packaging units, as the purchase list orders them", 20, "15.000", "90,00", "90.00"],
  ])("shows and books %s", async (_what, stock, amountPerPu, shown, booked) => {
    await renderWeek(
      plannedOnions({ theoretical_current_stock: stock, amount_per_pu: amountPerPu }),
    );
    expect(column(EXPECTED)).toEqual([shown]);
    expect(column(ACTUAL)).toEqual([""]);

    await userEvent.click(setAsExpected());

    await waitFor(() => expect(api.setAsExpected).toHaveBeenCalledTimes(1));
    expect(api.setAsExpected.mock.lastCall?.[0]).toMatchObject({
      selectedData: [
        { id: ONIONS.id, theoretical_purchase_amount: booked, seller: SUNNY_HILL.id },
      ],
    });
    await waitFor(() => expect(column(ACTUAL)).toEqual([shown]));
    expect(column(EXPECTED)).toEqual([shown]);
    expect(setAsExpected()).toBeDisabled();
  });

  it("takes the stock off two suppliers' rows of an article once", async () => {
    await renderWeek(
      plannedOnions({ theoretical_current_stock: 120 }),
      plannedOnions({
        id: "purchase-onions-riverside",
        ...soldBy(RIVERSIDE),
        theoretical_current_stock: 120,
      }),
    );

    expect(column(EXPECTED)).toEqual(["0,00", "80,00"]);
  });

  it("books beside another supplier's purchase recorded as 0, but not over it", async () => {
    await renderWeek(
      plannedOnions(),
      plannedOnions({
        id: "purchase-onions-riverside",
        ...soldBy(RIVERSIDE),
        purchase_amount: "0.00",
      }),
    );
    expect(setAsExpected()).toBeEnabled();

    await userEvent.click(within(bodyRows()[1]!).getByRole("checkbox"));

    expect(setAsExpected()).toBeDisabled();
  });
});
