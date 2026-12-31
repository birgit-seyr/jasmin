/**
 * HarvestingList when a part of it fails to load: the page says so and offers
 * to try again, and the PDF is held back while the share totals it prints lack
 * a delivery. The generated commissioning client is the mocking boundary — real
 * TanStack queries around spies.
 *
 * The clock is frozen on Tuesday 6 October 2026 (ISO week 41), before the
 * imports run as well as before every test. Tuesday's harvest is for the
 * deliveries on Wednesday and Thursday.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { DocumentationSummaryRow } from "@shared/api/generated/models";

const NOW = vi.hoisted(() => {
  const now = new Date(2026, 9, 6, 12, 0);
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(now);
  return now;
});

// One `t` for every render, as react-i18next keeps it.
const i18nMock = vi.hoisted(() => ({
  t: (key: string, fallback?: unknown) =>
    typeof fallback === "string" ? fallback : key,
}));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: i18nMock.t,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock();
  return { useTenant: () => tenant };
});
vi.mock("@hooks/configuration/useIsMobile", () => ({ useIsMobile: () => false }));
vi.mock("@shared/contexts/ModalContext", () => ({
  useModal: () => ({ isModalMode: false }),
}));
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { roles: ["office"] }, logout: () => {} }),
}));

const api = vi.hoisted(() => ({
  summary: vi.fn(),
  shares: vi.fn(),
  deliveryDays: vi.fn(),
  totals: vi.fn(),
  variations: vi.fn(),
  shareTypes: vi.fn(),
}));

vi.mock("@shared/api/generated/commissioning/commissioning", async () => {
  const { useQuery } = await import("@tanstack/react-query");
  const queryOptions = (
    path: string,
    request: (params: unknown) => unknown,
    params?: unknown,
  ) => ({
    queryKey: [`/api/commissioning/${path}/`, ...(params ? [params] : [])],
    queryFn: async () => request(params),
  });
  const queryHook = (path: string, request: (params: unknown) => unknown) =>
    function useGeneratedQuery(
      params?: unknown,
      options?: { query?: { enabled?: boolean } },
    ) {
      return useQuery({
        ...queryOptions(path, request, params),
        enabled: options?.query?.enabled,
      });
    };
  const summary = "documentation_summary/summary";
  return {
    useCommissioningDocumentationSummarySummaryRetrieve: queryHook(
      summary,
      api.summary,
    ),
    getCommissioningDocumentationSummarySummaryRetrieveQueryKey: (
      params?: unknown,
    ) => queryOptions(summary, api.summary, params).queryKey,
    commissioningDocumentationSummaryAddAdditionalTheoreticalAmountCreate: vi.fn(),
    commissioningDocumentationSummaryUpdateAdditionalTheoreticalAmountPartialUpdate:
      vi.fn(),
    commissioningHarvestPartialUpdate: vi.fn(),
    useCommissioningSharesList: queryHook("shares", api.shares),
    useCommissioningSharesDeliveryDaysList: queryHook(
      "shares_delivery_days",
      api.deliveryDays,
    ),
    getCommissioningShareTypeVariationsTotalsRetrieveQueryOptions: (
      params: unknown,
    ) => queryOptions("share_type_variations_totals", api.totals, params),
    useCommissioningShareTypeVariationsList: queryHook(
      "share_type_variations",
      api.variations,
    ),
    useCommissioningCratesList: queryHook("crates", () => []),
    useCommissioningShareArticlesList: queryHook("share_articles", () => []),
    useCommissioningShareTypesList: queryHook("share_types", api.shareTypes),
  };
});

import HarvestingList from "../HarvestingList";

const CARROTS: DocumentationSummaryRow = {
  id: "h-carrots",
  share_article: "art-carrots",
  share_article_name: "Carrots",
  unit: "KG",
  size: "M",
  note: "",
  is_finalized: false,
  theoretical_id: null,
  additional_id: null,
  harvest_amount: null,
  theoretical_harvest_amount: 30,
  theoretical_harvest_amount_share_content: 30,
  theoretical_harvest_amount_order_content: 0,
  theoretical_current_stock: 0,
  theoretical_current_stock_share_content: 0,
  theoretical_current_stock_order_content: 0,
  additional_theoretical_harvest_amount: 0,
  additional_theoretical_harvest_amount_share_content: 0,
  additional_theoretical_harvest_amount_order_content: 0,
  forecast_plot_name: null,
  forecast_bed_number: null,
  forecast_note: null,
  amount_per_pu: null,
  harvesting_crate: null,
  harvesting_crate_name: null,
  seller: null,
  seller_name: null,
  price_per_unit: null,
  organic_status: null,
};

const WEDNESDAY = 2;
const THURSDAY = 3;
const sharesOf = ({ year, delivery_week }: { year: number; delivery_week: number }) =>
  [WEDNESDAY, THURSDAY].map((deliveryDay) => ({
    id: `share-${delivery_week}-${deliveryDay}`,
    year,
    delivery_week,
    delivery_day_number: deliveryDay,
    harvesting_day: 1,
  }));
const DELIVERY_DAYS = [
  { id: "dd-wed", day_number: WEDNESDAY, valid_from: "2026-01-05" },
  { id: "dd-thu", day_number: THURSDAY, valid_from: "2026-01-05" },
];
const SHARE_COUNTS: Record<string, number> = { "dd-wed": 40, "dd-thu": 10 };
const totalsOf = (deliveryDay: string) => ({
  variations: [
    {
      share__share_type_variation_id: "stv-veg-s",
      share__share_type_variation__size: "S",
      share__share_type_variation__size_name: "",
      total_quantity: SHARE_COUNTS[deliveryDay] ?? 0,
    },
  ],
});

type Part = "summary" | "shares" | "deliveryDays" | "totals";
/** The part of the page whose requests fail for now. */
let failing: Part | null = null;

function answerUnlessFailing<T>(part: Part, answer: T): T {
  if (failing === part) throw new Error("Network Error");
  return answer;
}

const LOAD_FAILED = "table.load_failed_title";
const downloadButton = () =>
  screen.getByRole("button", { name: /download\.harvesting_list/ });
const retry = () =>
  userEvent.click(screen.getByRole("button", { name: "table.retry" }));

function shareTotalsCard(): HTMLElement {
  const card = screen
    .getByText("commissioning.variations_totals")
    .closest<HTMLElement>(".variations-totals-card");
  if (!card) throw new Error("No share totals");
  return card;
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <HarvestingList />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  failing = null;
  api.summary
    .mockReset()
    .mockImplementation(async () => answerUnlessFailing("summary", [CARROTS]));
  api.shares
    .mockReset()
    .mockImplementation(async (params: { year: number; delivery_week: number }) =>
      answerUnlessFailing("shares", sharesOf(params)),
    );
  api.deliveryDays
    .mockReset()
    .mockImplementation(async () =>
      answerUnlessFailing("deliveryDays", DELIVERY_DAYS),
    );
  // Wednesday's totals always load; only Thursday's fail.
  api.totals
    .mockReset()
    .mockImplementation(async ({ delivery_day }: { delivery_day: string }) =>
      delivery_day === "dd-thu"
        ? answerUnlessFailing("totals", totalsOf(delivery_day))
        : totalsOf(delivery_day),
    );
  api.variations.mockReset().mockResolvedValue([
    {
      id: "stv-veg-s",
      size: "S",
      share_type: "st-veg",
      share_type_name: "Vegetables",
      sort_order: 1,
    },
  ]);
  api.shareTypes
    .mockReset()
    .mockResolvedValue([
      { id: "st-veg", name: "Vegetables", share_option: "HARVEST_SHARE" },
    ]);
});

afterEach(() => {
  vi.useRealTimers();
});

describe("HarvestingList when a part fails to load", () => {
  it("says that the list failed to load and shows it after a retry", async () => {
    failing = "summary";
    renderPage();

    expect(await screen.findByText(LOAD_FAILED)).toBeInTheDocument();
    expect(downloadButton()).toBeDisabled();

    failing = null;
    await retry();

    expect(await screen.findByText("Carrots")).toBeInTheDocument();
    await waitFor(() => expect(downloadButton()).toBeEnabled());
    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });

  it.each<[string, Part]>([
    ["one delivery day's share totals", "totals"],
    ["the shares", "shares"],
    ["the delivery days", "deliveryDays"],
  ])(
    "holds the PDF back without %s, and offers it after a retry",
    async (_missing, part) => {
      failing = part;
      renderPage();

      expect(await screen.findByText("Carrots")).toBeInTheDocument();
      expect(
        await within(shareTotalsCard()).findByText(LOAD_FAILED),
      ).toBeInTheDocument();
      expect(within(shareTotalsCard()).queryByRole("listitem")).toBeNull();
      expect(downloadButton()).toBeDisabled();

      failing = null;
      await retry();

      await waitFor(() => expect(downloadButton()).toBeEnabled());
      expect(within(shareTotalsCard()).getByRole("listitem")).toHaveTextContent(
        "Vegetables commissioning.S: 50",
      );
      expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
    },
  );
});
