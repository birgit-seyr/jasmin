/**
 * The packing lists and the tour planning when the list of delivery days fails
 * to load: each says so and offers to try again, instead of asking for a day,
 * reporting a day without deliveries or showing an empty plan. The same goes
 * for what else a page can't do without: the day's stations and saved tours,
 * the share types and their sizes. The generated
 * commissioning client is the mocking boundary — real TanStack queries around
 * spies — and the download buttons are stubs.
 *
 * The clock is frozen on Tuesday 6 October 2026 (ISO week 41), before the
 * imports run as well as before every test.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type {
  CommissioningSharesDeliveryDaysListParams,
  PackingListBulkRow,
} from "@shared/api/generated/models";
import { flushMicrotasks } from "@/test/profileRenders";

const NOW = vi.hoisted(() => {
  const now = new Date(2026, 9, 6, 12, 0);
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(now);
  return now;
});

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

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    getSetting: (_key: string, defaultValue?: unknown) => defaultValue,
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

const api = vi.hoisted(() => ({
  deliveryDays: vi.fn(),
  boxesMatrix: vi.fn(),
  bulkList: vi.fn(),
  stations: vi.fn(),
  tours: vi.fn(),
  shareTypes: vi.fn(),
  sizes: vi.fn(),
}));

vi.mock("@shared/api/generated/commissioning/commissioning", async () => {
  const { useMutation, useQuery } = await import("@tanstack/react-query");
  const fixtures = await import("./packingListBoxes.fixtures");
  const packing = await import("./commissioningListPacking.fixtures");
  const keyOf = (path: string, params?: unknown) => [
    `/api/commissioning/${path}/`,
    ...(params ? [params] : []),
  ];
  const queryHook = (path: string, request: (params: unknown) => unknown) =>
    function useGeneratedQuery(
      params?: unknown,
      options?: { query?: { enabled?: boolean } },
    ) {
      return useQuery({
        queryKey: keyOf(path, params),
        queryFn: async () => request(params),
        enabled: options?.query?.enabled,
      });
    };
  const none = () => [];
  return {
    useCommissioningSharesDeliveryDaysList: queryHook("shares_delivery_days", api.deliveryDays),
    useCommissioningDeliveryStationsList: queryHook("delivery_stations", api.stations),
    useCommissioningShareArticlesList: queryHook("share_articles", none),
    useCommissioningSharesList: queryHook("shares", none),
    useCommissioningGranularityRetrieve: queryHook(
      "granularity",
      () => fixtures.ALIKE_ALL_DAY,
    ),
    useCommissioningPackingListBoxesMatrixRetrieve: queryHook(
      "packing_list/boxes_matrix",
      api.boxesMatrix,
    ),
    useCommissioningPackingListMemberAmountsRetrieve: queryHook(
      "packing_list/member_amounts",
      () => ({ columns: [], rows: [] }),
    ),
    useCommissioningPackingListBulkList: queryHook("packing_list_bulk", api.bulkList),
    getCommissioningPackingListBulkListQueryKey: (params?: unknown) =>
      keyOf("packing_list_bulk", params),
    useCommissioningShareTypesList: queryHook("share_types", api.shareTypes),
    getCommissioningShareTypeVariationsListQueryKey: (params?: unknown) =>
      keyOf("share_type_variations", params),
    getCommissioningShareTypeVariationsListQueryOptions: (params?: unknown) => ({
      queryKey: keyOf("share_type_variations", params),
      queryFn: async (): Promise<unknown> => api.sizes(),
    }),
    useCommissioningHarvestSharePlanningList: queryHook(
      "harvest_share_planning",
      () => packing.WEEK_41_VEGETABLES,
    ),
    useCommissioningDeliveryToursList: queryHook("delivery_tours", api.tours),
    getCommissioningDeliveryToursListQueryKey: (params: unknown) =>
      keyOf("delivery_tours", params),
    getCommissioningDeliveryToursUpdateToursCreateMutationKey: () => ["saveTours"],
    useCommissioningDeliveryToursUpdateToursCreate: () =>
      useMutation({ mutationKey: ["saveTours"], mutationFn: async () => ({}) }),
  };
});

vi.mock("@features/commissioning/components/ShareWeightsSection", () => ({
  default: () => null,
}));
vi.mock("@features/commissioning/pdfs", () => ({
  PackingBoxesMatrixPDFGenerator: () => null,
  PackingListBulkPDFGenerator: () => null,
  CommissioningListPackingPDFGenerator: ({ isReady }: { isReady: boolean }) => (
    <button type="button" disabled={!isReady}>
      download
    </button>
  ),
}));

import CommissioningListPacking from "../CommissioningListPacking";
import DeliveryTours from "../DeliveryTours";
import PackingListBoxes from "../PackingListBoxes";
import PackingListBulk from "../PackingListBulk";
import { VEGETABLE_SHARE, variation } from "./commissioningListPacking.fixtures";
import { arrow } from "./commissioningListPacking.helpers";
import { deliveryDay, FARM_SHOP, TUESDAY, TUESDAY_BOXES } from "./packingListBoxes.fixtures";

const LOAD_FAILED = "table.load_failed_title";

const LOOSE_CARROTS: PackingListBulkRow = {
  id: "st-farm-shop_Carrots",
  delivery_station: FARM_SHOP.id ?? "",
  delivery_station_name: "Farm shop",
  share_article: "sa-Carrots",
  share_article_name: "Carrots",
  unit: "KG",
  size: "M",
  total_amount: 12,
  note: "",
  backups: [],
};

/** Whether a request for delivery days fails for now. */
let daysFail: (params: CommissioningSharesDeliveryDaysListParams) => boolean;

function renderPage(page: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  render(<QueryClientProvider client={queryClient}>{page}</QueryClientProvider>);
}

/** Opens a page whose delivery days fail to load, once it says so. */
async function openFailed(page: ReactNode) {
  renderPage(page);
  expect(await screen.findByText(LOAD_FAILED)).toBeInTheDocument();
  await flushMicrotasks();
}

async function retry() {
  daysFail = () => false;
  await userEvent.click(screen.getByRole("button", { name: "table.retry" }));
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  daysFail = () => true;
  api.deliveryDays
    .mockReset()
    .mockImplementation(async (params: CommissioningSharesDeliveryDaysListParams) => {
      if (daysFail(params)) throw new Error("Network Error");
      // The tour planning asks for the days starting later as well.
      return params.future ? [] : [deliveryDay("day-tue", TUESDAY)];
    });
  api.boxesMatrix.mockReset().mockResolvedValue({ columns: [], rows: [] });
  api.bulkList.mockReset().mockResolvedValue([LOOSE_CARROTS]);
  api.stations.mockReset().mockResolvedValue([FARM_SHOP]);
  api.tours.mockReset().mockResolvedValue([]);
  api.shareTypes.mockReset().mockResolvedValue([VEGETABLE_SHARE]);
  api.sizes.mockReset().mockResolvedValue([variation("st-veg", "S", "boxes")]);
});

afterEach(() => {
  vi.useRealTimers();
});

describe("PackingListBoxes without its delivery days", () => {
  it("says that loading failed, not that there are no deliveries, and lists the boxes after a retry", async () => {
    await openFailed(<PackingListBoxes />);

    expect(screen.queryByText("commissioning.packing_list_no_columns")).not.toBeInTheDocument();
    expect(screen.queryByText("table.no_data")).not.toBeInTheDocument();

    api.boxesMatrix.mockResolvedValue(TUESDAY_BOXES);
    await retry();

    expect(await screen.findByText("Carrots")).toBeInTheDocument();
    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });
});

describe("PackingListBulk without its delivery days", () => {
  it("says that loading failed, asks for no day or station, and lists the articles after a retry", async () => {
    await openFailed(<PackingListBulk />);

    for (const request of ["please_select_delivery_day", "please_select_delivery_station"]) {
      expect(screen.queryByText(`commissioning.${request}`)).not.toBeInTheDocument();
    }
    expect(api.bulkList).not.toHaveBeenCalled();

    await retry();

    expect(await screen.findByText("Carrots")).toBeInTheDocument();
    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });
});

describe("DeliveryTours without its delivery days", () => {
  const PLAN = "commissioning.tour_planning";

  it("says that loading failed instead of showing an empty plan, and opens the plan after a retry", async () => {
    await openFailed(<DeliveryTours />);

    expect(screen.queryByText(PLAN)).not.toBeInTheDocument();
    expect(screen.queryByText("commissioning.no_stations_available")).not.toBeInTheDocument();

    await retry();

    expect(await screen.findByRole("button", { name: "Farm shop" })).toBeInTheDocument();
    expect(screen.getByText(PLAN)).toBeInTheDocument();
    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });

  it("holds the plan back when only the list with every day's tour count fails, and asks only for that again", async () => {
    daysFail = (params) => params.active_at_date === undefined;
    await openFailed(<DeliveryTours />);
    expect(screen.queryByText(PLAN)).not.toBeInTheDocument();
    api.deliveryDays.mockClear();

    await retry();

    expect(await screen.findByText(PLAN)).toBeInTheDocument();
    expect(api.deliveryDays.mock.calls).toEqual([[{}]]);
  });

  it.each([
    ["saved tours", api.tours],
    ["stations", api.stations],
  ])("says so too when only the day's %s fail to load", async (_what, request) => {
    daysFail = () => false;
    request.mockRejectedValueOnce(new Error("Network Error"));
    await openFailed(<DeliveryTours />);
    expect(screen.queryByText(PLAN)).not.toBeInTheDocument();

    await retry();

    expect(await screen.findByRole("button", { name: "Farm shop" })).toBeInTheDocument();
    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });
});

describe("CommissioningListPacking without its delivery days", () => {
  const download = () => screen.getByRole("button", { name: "download" });

  it("says that loading failed, not that there is nothing to pack, and lists the articles after a retry", async () => {
    await openFailed(<CommissioningListPacking />);

    expect(screen.queryByText("table.no_data")).not.toBeInTheDocument();
    expect(download()).toBeDisabled();

    await retry();

    expect(await screen.findByText("Carrots")).toBeInTheDocument();
    await waitFor(() => expect(download()).toBeEnabled());
    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });

  it.each([
    ["share types", api.shareTypes],
    ["sizes", api.sizes],
  ])("says so too when the %s fail to load", async (_what, request) => {
    daysFail = () => false;
    request.mockRejectedValueOnce(new Error("Network Error"));
    await openFailed(<CommissioningListPacking />);
    expect(download()).toBeDisabled();

    await retry();

    expect(await screen.findByText("Carrots")).toBeInTheDocument();
    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });

  it("offers no download of the week shown before when the next week's days fail", async () => {
    daysFail = (params) => params.active_at_date === "2026-10-17";
    renderPage(<CommissioningListPacking />);
    await waitFor(() => expect(download()).toBeEnabled());

    await userEvent.click(arrow("common.week", "common.next"));

    expect(await screen.findByText(LOAD_FAILED)).toBeInTheDocument();
    await flushMicrotasks();
    expect(download()).toBeDisabled();
  });
});
