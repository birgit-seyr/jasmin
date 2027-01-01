/**
 * DocumentationHarvest's expected amounts: the harvest list's, the day's plan
 * less what is free in stock, shown in the table and booked by "set as
 * expected". A plan the stock covers is expected as 0, and booking that 0
 * counts as an entry. The generated client is the mocking boundary; booking
 * writes to the rows the summary answers with.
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

const tenantSettings = vi.hoisted(() => ({
  values: {} as Record<string, unknown>,
}));
vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    getSetting: (key: string, defaultValue?: unknown) =>
      key in tenantSettings.values ? tenantSettings.values[key] : defaultValue,
  });
  return { useTenant: () => tenant };
});

vi.mock("@hooks/configuration/useIsMobile", () => ({ useIsMobile: () => false }));
vi.mock("@shared/contexts/ModalContext", () => ({
  useModal: () => ({ isModalMode: false }),
}));
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: ["office"] } }),
}));
vi.mock("@features/commissioning/modals", () => ({
  ExportCsvHarvest: () => null,
  ShareArticleModal: () => null,
}));

const api = vi.hoisted(() => ({
  summary: vi.fn<() => Promise<unknown>>(),
  storages: vi.fn<() => Promise<unknown>>(),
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
    commissioningHarvestCreate: vi.fn(),
    commissioningHarvestPartialUpdate: vi.fn(),
    commissioningHarvestDestroy: vi.fn(),
    commissioningBulkFinalizeCreate: vi.fn(),
    commissioningHarvestBulkSetAsExpectedCreate: (body: unknown): unknown =>
      api.setAsExpected(body),
    commissioningHarvestExportCsvRetrieve: vi.fn(),
  };
});

import DocumentationHarvest from "../DocumentationHarvest";
import type { HarvestRow } from "./documentationHarvest.fixtures";
import { CARROTS, COLD_STORE, harvest, STORAGES } from "./documentationHarvest.fixtures";

const EXPECTED = "commissioning.expected_harvest";
const ACTUAL = "commissioning.actual_harvest";
const setAsExpected = () =>
  screen.getByRole("button", { name: "commissioning.set_as_expected_harvest_for" });

const carrotsRow = () => screen.getByText("Carrots").closest("tr")!;

function cellOf(header: string): HTMLElement {
  const column = screen
    .getAllByRole("columnheader")
    .findIndex((cell) => cell.textContent?.includes(header));
  return within(carrotsRow()).getAllByRole("cell")[column]!;
}

/** The day's one row: 100 kg of carrots planned for the shares. */
let carrots: HarvestRow;

async function renderCarrots(fields: Partial<HarvestRow>) {
  carrots = harvest("h-carrots", CARROTS, COLD_STORE, {
    theoretical_harvest_amount: 100,
    ...fields,
  });
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <DocumentationHarvest />
    </QueryClientProvider>,
  );
  await screen.findByText("Carrots");
  await userEvent.click(within(carrotsRow()).getByRole("checkbox"));
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  tenantSettings.values = {};
  api.storages.mockReset().mockResolvedValue([...STORAGES]);
  api.summary.mockReset().mockImplementation(async () => [carrots]);
  api.setAsExpected.mockReset().mockImplementation(
    async (body: { selectedData: { theoretical_harvest_amount: string }[] }) => {
      carrots = {
        ...carrots,
        harvest_amount: body.selectedData[0]!.theoretical_harvest_amount,
      };
    },
  );
});

afterEach(() => {
  vi.useRealTimers();
});

describe("DocumentationHarvest expected amounts", () => {
  it.each([
    ["the plan less the stock", 20, false, "80,00", "80.00"],
    ["0 where the stock covers the plan", 120, false, "0,00", "0.00"],
    ["full packaging units where the harvest list rounds up", 20, true, "90,00", "90.00"],
  ])("shows and books %s", async (_what, stock, roundsUp, shown, booked) => {
    tenantSettings.values = { round_up_to_full_pu_harvesting: roundsUp };
    await renderCarrots({
      theoretical_current_stock: stock,
      theoretical_current_stock_share_content: stock,
      amount_per_pu: "15.000",
    });
    expect(cellOf(EXPECTED).textContent).toBe(shown);
    expect(cellOf(ACTUAL)).toHaveTextContent(/^$/);

    await userEvent.click(setAsExpected());

    await waitFor(() => expect(api.setAsExpected).toHaveBeenCalledTimes(1));
    expect(api.setAsExpected.mock.lastCall?.[0]).toMatchObject({
      selectedData: [{ id: CARROTS.id, theoretical_harvest_amount: booked }],
    });
    await waitFor(() => expect(cellOf(ACTUAL).textContent).toBe(shown));
    expect(cellOf(EXPECTED).textContent).toBe(shown);
  });

  it("won't book over a harvest recorded as 0", async () => {
    await renderCarrots({ harvest_amount: "0.00" });

    expect(cellOf(EXPECTED).textContent).toBe("100,00");
    expect(setAsExpected()).toBeDisabled();
  });
});
