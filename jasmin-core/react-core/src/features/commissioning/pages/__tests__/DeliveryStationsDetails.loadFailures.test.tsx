/**
 * DeliveryStationsDetails when a part of the pickup lists fails to load: a PDF
 * for all stations is held back rather than printed without a station, the page
 * says that loading failed, and a retry brings the PDF back. The generated
 * commissioning client is the mocking boundary — real TanStack queries around
 * spies — and the download buttons are stubs, enabled while they have pages.
 *
 * The clock is frozen on Tuesday 6 October 2026 (ISO week 41), before the
 * imports run as well as before every test.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type {
  DeliveryStation,
  StationMemberMatrix,
  StationPickupWeeks,
} from "@shared/api/generated/models";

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
  const tenant = makeUseTenantMock({
    getSetting: (key: string, defaultValue?: unknown) =>
      key === "pickup_lists_include_delivery_note"
        ? farm.printsDeliveryNotes
        : defaultValue,
  });
  return { useTenant: () => tenant };
});

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({
    user: { roles: ["office"] },
    isAuthenticated: true,
    loading: false,
  }),
}));

// Whether the farm prints delivery notes in front of the lists.
const farm = vi.hoisted(() => ({ printsDeliveryNotes: false }));

const api = vi.hoisted(() => ({
  deliveryDays: vi.fn(),
  stations: vi.fn(),
  pickups: vi.fn(),
  pickupWeeks: vi.fn(),
  shareTypes: vi.fn(),
  variations: vi.fn(),
  crates: vi.fn(),
}));

vi.mock("@shared/api/generated/commissioning/commissioning", async () => {
  const { useQuery } = await import("@tanstack/react-query");
  const queryOptions =
    (path: string, request: (params: unknown) => unknown) =>
    (params?: unknown, options?: { query?: { enabled?: boolean } }) => ({
      queryKey: [`/api/commissioning/${path}/`, ...(params ? [params] : [])],
      queryFn: async () => request(params),
      ...options?.query,
    });
  const queryHook = (path: string, request: (params: unknown) => unknown) => {
    const optionsFor = queryOptions(path, request);
    return function useGeneratedQuery(
      params?: unknown,
      options?: { query?: { enabled?: boolean } },
    ) {
      return useQuery(optionsFor(params, options));
    };
  };
  const matrix = "share_delivery_details/matrix";
  return {
    useCommissioningSharesDeliveryDaysList: queryHook(
      "shares_delivery_days",
      api.deliveryDays,
    ),
    useCommissioningDeliveryStationsList: queryHook(
      "delivery_stations",
      api.stations,
    ),
    getCommissioningDeliveryStationsListQueryOptions: queryOptions(
      "delivery_stations",
      api.stations,
    ),
    useCommissioningShareDeliveryDetailsMatrixRetrieve: queryHook(
      matrix,
      api.pickups,
    ),
    getCommissioningShareDeliveryDetailsMatrixRetrieveQueryOptions:
      queryOptions(matrix, api.pickups),
    getCommissioningPackingListStationPickupWeeksRetrieveQueryOptions:
      queryOptions("packing_list/station_pickup_weeks", api.pickupWeeks),
    useCommissioningShareTypesList: queryHook("share_types", api.shareTypes),
    useCommissioningShareTypeVariationsList: queryHook(
      "share_type_variations",
      api.variations,
    ),
    useCommissioningCratesList: queryHook("crates", api.crates),
  };
});

vi.mock("@features/commissioning/pdfs", () => {
  const DownloadButton = ({
    pages,
    buttonText,
  }: {
    pages: unknown[] | null;
    buttonText: string;
  }) => (
    <button type="button" disabled={!pages?.length}>
      {buttonText}
    </button>
  );
  return {
    DeliveryStationDetailsPDFGenerator: DownloadButton,
    StationPickupWeeksPDFGenerator: DownloadButton,
  };
});

import DeliveryStationsDetails from "../DeliveryStationsDetails";
import {
  TUESDAY,
  FRIDAY,
  deliveryDay,
  FARM_SHOP,
  MARKET,
  SCHOOL,
  FARM_SHOP_TUESDAY,
  MARKET_TUESDAY,
  MARKET_FRIDAY,
  SCHOOL_FRIDAY,
} from "./deliveryStationsDetails.fixtures";

type ListParams = { day_number: number; delivery_station: string };

const listOf = (dayNumber: number, station: DeliveryStation) =>
  `${dayNumber}/${station.id}`;

const PICKUPS: Record<string, StationMemberMatrix> = {
  [listOf(TUESDAY, FARM_SHOP)]: FARM_SHOP_TUESDAY,
  [listOf(TUESDAY, MARKET)]: MARKET_TUESDAY,
  [listOf(FRIDAY, SCHOOL)]: SCHOOL_FRIDAY,
  [listOf(FRIDAY, MARKET)]: MARKET_FRIDAY,
};
const STATIONS: Record<string, DeliveryStation[]> = {
  "day-tue": [FARM_SHOP, MARKET],
  "day-fri": [SCHOOL, MARKET],
};
const PICKUP_WEEKS: StationPickupWeeks = {
  weeks: [{ year: 2026, delivery_week: 41 }],
  columns: FARM_SHOP_TUESDAY.columns,
  rows: [
    {
      id: "m-ana",
      name: "Ana Example",
      weeks: [{ status: "collects", boxes: {} }],
    },
  ],
};

/** The lists and delivery days whose requests fail for now. */
const failing = new Set<string>();

/** Answers with `answerOf` the request, or fails while it is in `failing`. */
const answering =
  <P, T>(nameOf: (params: P) => string, answerOf: (name: string) => T) =>
  async (params: P): Promise<T> => {
    const name = nameOf(params);
    if (failing.has(name)) throw new Error("Network Error");
    return answerOf(name);
  };

const listAskedFor = (params: ListParams) =>
  `${params.day_number}/${params.delivery_station}`;

const STATION_PDF = "download.delivery_details_station";
const DAY_PDF = "download.all_pdf_for_this_day";
const WEEK_PDF = "download.all_pdf_for_this_week";
const LOAD_FAILED = "table.load_failed_title";
const SEVERAL_WEEKS = "commissioning.pickup_weeks.toggle";

const download = (name: string) => screen.getByRole("button", { name });
const retry = () =>
  userEvent.click(screen.getByRole("button", { name: "table.retry" }));

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <DeliveryStationsDetails />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  failing.clear();
  farm.printsDeliveryNotes = false;
  api.deliveryDays
    .mockReset()
    .mockImplementation(
      answering(
        () => "delivery days",
        () => [deliveryDay("day-tue", TUESDAY), deliveryDay("day-fri", FRIDAY)],
      ),
    );
  api.stations
    .mockReset()
    .mockImplementation(
      answering(
        (params: { delivery_day?: string }) => params.delivery_day ?? "",
        (day) => [...(STATIONS[day] ?? [])],
      ),
    );
  api.pickups
    .mockReset()
    .mockImplementation(
      answering(listAskedFor, (list) => PICKUPS[list] ?? { columns: [], rows: [] }),
    );
  api.pickupWeeks
    .mockReset()
    .mockImplementation(answering(listAskedFor, () => PICKUP_WEEKS));
  api.shareTypes.mockReset().mockResolvedValue([]);
  api.variations.mockReset().mockResolvedValue([]);
  api.crates
    .mockReset()
    .mockImplementation(answering(() => "crates", () => []));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("DeliveryStationsDetails when a station's list fails to load", () => {
  it("offers no PDF without the station on screen, and all of them after a retry", async () => {
    failing.add(listOf(TUESDAY, FARM_SHOP));
    renderPage();

    expect(await screen.findByText("common.error_loading_data")).toBeInTheDocument();
    expect(await screen.findByText(LOAD_FAILED)).toBeInTheDocument();
    for (const name of [STATION_PDF, DAY_PDF, WEEK_PDF]) {
      expect(download(name)).toBeDisabled();
    }

    failing.clear();
    await retry();

    expect(await screen.findByText("Ana Example")).toBeInTheDocument();
    for (const name of [STATION_PDF, DAY_PDF, WEEK_PDF]) {
      await waitFor(() => expect(download(name)).toBeEnabled());
    }
    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });

  it("holds the day's and the week's PDFs back for another station of the day, but not the loaded station's", async () => {
    failing.add(listOf(TUESDAY, MARKET));
    renderPage();

    expect(await screen.findByText(LOAD_FAILED)).toBeInTheDocument();
    await waitFor(() => expect(download(STATION_PDF)).toBeEnabled());
    expect(download(DAY_PDF)).toBeDisabled();
    expect(download(WEEK_PDF)).toBeDisabled();
  });

  it("holds only the week's PDF back for a station of another day", async () => {
    failing.add(listOf(FRIDAY, SCHOOL));
    renderPage();

    expect(await screen.findByText(LOAD_FAILED)).toBeInTheDocument();
    await waitFor(() => expect(download(DAY_PDF)).toBeEnabled());
    expect(download(WEEK_PDF)).toBeDisabled();
  });

  it("holds the week's PDF back when another day's stations fail to load", async () => {
    failing.add("day-fri");
    renderPage();

    expect(await screen.findByText(LOAD_FAILED)).toBeInTheDocument();
    await waitFor(() => expect(download(DAY_PDF)).toBeEnabled());
    expect(download(WEEK_PDF)).toBeDisabled();

    failing.clear();
    await retry();

    await waitFor(() => expect(download(WEEK_PDF)).toBeEnabled());
    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });
});

describe("DeliveryStationsDetails when what all lists need fails to load", () => {
  it("says so when the crates of the delivery notes are missing, and offers the PDFs after a retry", async () => {
    farm.printsDeliveryNotes = true;
    failing.add("crates");
    renderPage();

    expect(await screen.findByText("Ana Example")).toBeInTheDocument();
    expect(await screen.findByText(LOAD_FAILED)).toBeInTheDocument();
    for (const name of [STATION_PDF, DAY_PDF, WEEK_PDF]) {
      expect(download(name)).toBeDisabled();
    }

    failing.clear();
    await retry();

    for (const name of [STATION_PDF, DAY_PDF, WEEK_PDF]) {
      await waitFor(() => expect(download(name)).toBeEnabled());
    }
    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });

  it("doesn't take failed delivery days for a week without any", async () => {
    failing.add("delivery days");
    renderPage();

    expect(await screen.findByText(LOAD_FAILED)).toBeInTheDocument();
    expect(download(DAY_PDF)).toBeDisabled();

    failing.clear();
    await retry();

    await waitFor(() => expect(download(WEEK_PDF)).toBeEnabled());
    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });
});

describe("DeliveryStationsDetails when a list over several weeks fails to load", () => {
  it("holds the day's PDF back, but not the loaded station's", async () => {
    renderPage();
    await screen.findByText("Ana Example");
    // The lists of one week are in; only the ones over several weeks fail.
    await waitFor(() => expect(download(WEEK_PDF)).toBeEnabled());
    failing.add(listOf(TUESDAY, MARKET));

    await userEvent.click(screen.getByRole("checkbox", { name: SEVERAL_WEEKS }));

    expect(await screen.findByText(LOAD_FAILED)).toBeInTheDocument();
    await waitFor(() => expect(download(STATION_PDF)).toBeEnabled());
    expect(download(DAY_PDF)).toBeDisabled();

    failing.clear();
    await retry();

    await waitFor(() => expect(download(DAY_PDF)).toBeEnabled());
    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });

  it.each([
    ["a station's list", listOf(FRIDAY, SCHOOL)],
    ["the stations", "day-fri"],
  ])("says nothing when %s of another day failed, which isn't printed then", async (_part, name) => {
    failing.add(name);
    renderPage();
    expect(await screen.findByText(LOAD_FAILED)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("checkbox", { name: SEVERAL_WEEKS }));

    await waitFor(() => expect(download(DAY_PDF)).toBeEnabled());
    expect(screen.queryByText(LOAD_FAILED)).not.toBeInTheDocument();
  });
});
