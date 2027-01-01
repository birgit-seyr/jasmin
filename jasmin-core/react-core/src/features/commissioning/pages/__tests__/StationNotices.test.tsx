/**
 * StationNotices: the members' notices on a page of their own — what the
 * shares collected at a delivery station hold — for one station, every station
 * of a delivery day or the week. Rendered through its entry in the
 * commissioning route table with the real week, day and station selectors and
 * download buttons. The generated commissioning client is the mocking
 * boundary; the PDF library, the PDF template and the browser download are
 * stubbed.
 *
 * The clock is frozen on Tuesday 6 October 2026 (ISO week 41), before the
 * imports run as well as before every test.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Suspense } from "react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type {
  DeliveryStation,
  SharesDeliveryDay,
  StationContents,
} from "@shared/api/generated/models";
import { flushMicrotasks, profileRenders } from "@/test/profileRenders";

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

// Per-test tenant settings; anything unset falls back to the caller's default.
const tenantSettings = vi.hoisted(() => ({
  values: {} as Record<string, unknown>,
}));
vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    tenantName: "Green Acres",
    logoUrl: "https://example.test/logo.png",
    tenant: { email: "office@example.test", phone_number: "+49 30 1234567" },
    getSetting: (key: string, defaultValue?: unknown) =>
      key in tenantSettings.values ? tenantSettings.values[key] : defaultValue,
  });
  return { useTenant: () => tenant };
});

// What the deployment offers; a name left out is offered.
const capabilities = vi.hoisted(() => ({
  values: {} as Record<string, boolean>,
}));
vi.mock("@hooks/configuration/useCapability", () => ({
  useCapability: (name: string) => capabilities.values[name] ?? true,
}));

const session = vi.hoisted(() => ({ roles: [] as string[] }));
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({
    user: { roles: session.roles },
    isAuthenticated: true,
    loading: false,
  }),
}));

const api = vi.hoisted(() => ({
  deliveryDays: vi.fn(),
  stations: vi.fn(),
  stationContents: vi.fn(),
  shareTypes: vi.fn(),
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
    useCommissioningShareTypesList: queryHook("share_types", api.shareTypes),
    getCommissioningPackingListStationContentsRetrieveQueryOptions:
      queryOptions("packing_list/station_contents", api.stationContents),
  };
});

// The page only needs the notice downloads; the barrel would also load every
// other PDF template of the app.
vi.mock("@features/commissioning/pdfs", async () => ({
  StationContentsPDFGenerator: (
    await import("@features/commissioning/pdfs/exports/StationContentsPDFGenerator")
  ).default,
}));
vi.mock("@features/commissioning/pdfs/exports/StationContentsPDF", () => ({
  default: function StationContentsPDF() {
    return null;
  },
}));

const printed = vi.hoisted(() => ({
  documents: [] as { template: string; props: Record<string, unknown> }[],
  files: [] as string[],
}));
vi.mock("@react-pdf/renderer", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@react-pdf/renderer")>()),
  pdf: (document: {
    type: { name: string };
    props: Record<string, unknown>;
  }) => ({
    toBlob: async () => {
      printed.documents.push({
        template: document.type.name,
        props: document.props,
      });
      return new Blob(["%PDF-1.7"], { type: "application/pdf" });
    },
  }),
}));
vi.mock("@shared/utils/downloadBlob", () => ({
  downloadBlob: (_blob: Blob, filename: string) => {
    printed.files.push(filename);
  },
}));

import { commissioningRoutes } from "@app/routing/routes/commissioning";
// Loaded up front so the route's lazy import resolves at once.
import "../StationNotices";
import {
  TUESDAY,
  FRIDAY,
  deliveryDay,
  FARM_SHOP,
  MARKET,
  SCHOOL,
  CHURCH_HALL,
  FARM_SHOP_CONTENTS,
  MARKET_CONTENTS,
  VEGETABLES_S_CARD,
  FRUIT_CARD,
} from "./deliveryStationsDetails.fixtures";

type ContentsParams = {
  delivery_week: number;
  day_number: number;
  delivery_station: string;
};

let farm: {
  deliveryDays: SharesDeliveryDay[];
  stationsByDeliveryDay: Record<string, DeliveryStation[]>;
  contents: Record<string, StationContents>;
};

const noticeOf = (week: number, dayNumber: number, station: DeliveryStation) =>
  `${week}/${dayNumber}/${station.id}`;

const PATH = "/commissioning/station-notices";

function renderPage() {
  const route = commissioningRoutes.find((entry) => entry.path === PATH);
  if (!route) throw new Error(`No route for ${PATH}`);
  const profiler = profileRenders();
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[PATH]}>
        <Suspense fallback={null}>
          <Routes>
            <Route path={PATH} element={profiler.wrap(route.element)} />
          </Routes>
        </Suspense>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { profiler };
}

const STATION_NOTICE = /download\.station_contents_station$/;
const DAY_NOTICE = /download\.station_contents_day$/;
const WEEK_NOTICE = /download\.station_contents_week$/;
// The sheets head each page with its delivery day's week, weekday and date.
const TUESDAY_ON_THE_SHEET = {
  week: 41,
  weekday: "COMMON.WEEKDAY_TUESDAY",
  date: "06.10.2026",
};
const TENANT_ON_THE_PDF = {
  name: "Green Acres",
  logoUrl: "https://example.test/logo.png",
  email: "office@example.test",
  phone: "+49 30 1234567",
};
const download = (name: RegExp) => screen.getByRole("button", { name });
const downloadsIn = (element: HTMLElement) =>
  within(element)
    .getAllByRole("button", { name: /download\./ })
    .map((button) => button.textContent);
const settle = () => act(() => flushMicrotasks());

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  capabilities.values = {};
  tenantSettings.values = {};
  vi.setSystemTime(NOW);
  session.roles = ["office"];
  printed.documents = [];
  printed.files = [];
  farm = {
    deliveryDays: [
      deliveryDay("day-tue", TUESDAY),
      deliveryDay("day-fri", FRIDAY),
    ],
    stationsByDeliveryDay: {
      "day-tue": [FARM_SHOP, MARKET],
      "day-fri": [SCHOOL, MARKET],
    },
    contents: {
      [noticeOf(41, TUESDAY, FARM_SHOP)]: FARM_SHOP_CONTENTS,
      [noticeOf(41, TUESDAY, MARKET)]: MARKET_CONTENTS,
      [noticeOf(41, FRIDAY, MARKET)]: MARKET_CONTENTS,
    },
  };
  api.deliveryDays
    .mockReset()
    .mockImplementation(async () => [...farm.deliveryDays]);
  api.stations
    .mockReset()
    .mockImplementation(async (params: { delivery_day?: string }) => [
      ...(farm.stationsByDeliveryDay[params.delivery_day ?? ""] ?? []),
    ]);
  api.stationContents
    .mockReset()
    .mockImplementation(
      async (params: ContentsParams) =>
        farm.contents[
          `${params.delivery_week}/${params.day_number}/${params.delivery_station}`
        ] ?? { shares: [] },
    );
});

afterEach(() => {
  vi.useRealTimers();
});

describe("StationNotices", () => {
  it("opens on the week's first delivery day and its first station and offers only the notices", async () => {
    renderPage();

    expect(
      await screen.findByRole("heading", {
        name: "commissioning.station_contents.page_title",
      }),
    ).toBeInTheDocument();
    await waitFor(() => expect(download(STATION_NOTICE)).toBeEnabled());
    expect(api.stationContents).toHaveBeenCalledWith({
      year: 2026,
      delivery_week: 41,
      day_number: TUESDAY,
      delivery_station: FARM_SHOP.id,
      is_past: false,
    });
    expect(downloadsIn(document.body)).toEqual([
      "download.station_contents_day",
      "download.station_contents_week",
      "download.station_contents_station",
    ]);
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(
      screen.queryByText("explainers.station_lists_in_tapir"),
    ).not.toBeInTheDocument();
  });

  it("puts the day's and the week's notices under all stations, and the station's beside its selector", async () => {
    renderPage();
    await waitFor(() => expect(download(STATION_NOTICE)).toBeEnabled());

    const allStations = screen.getByRole("region", {
      name: "commissioning.download_scopes.all_stations",
    });
    const oneStation = screen.getByRole("region", {
      name: "commissioning.download_scopes.one_station",
    });
    expect(downloadsIn(allStations)).toEqual([
      "download.station_contents_day",
      "download.station_contents_week",
    ]);
    expect(within(allStations).queryByRole("combobox")).not.toBeInTheDocument();
    expect(downloadsIn(oneStation)).toEqual([
      "download.station_contents_station",
    ]);
    expect(within(oneStation).getByRole("combobox")).toBeInTheDocument();
  });

  it("says the day serves no delivery station instead of offering one to pick", async () => {
    farm.stationsByDeliveryDay["day-tue"] = [];
    renderPage();

    const oneStation = await screen.findByRole("region", {
      name: "commissioning.download_scopes.one_station",
    });
    expect(
      await within(oneStation).findByText("commissioning.no_station_days"),
    ).toBeInTheDocument();
    expect(within(oneStation).queryByRole("combobox")).not.toBeInTheDocument();
    expect(downloadsIn(oneStation.parentElement as HTMLElement)).toEqual([
      "download.station_contents_day",
      "download.station_contents_week",
    ]);
  });

  it("says where the box counts and pickup lists are when the host keeps the delivery stations", async () => {
    capabilities.values = { delivery_stations: false };
    renderPage();
    await waitFor(() => expect(download(STATION_NOTICE)).toBeEnabled());

    expect(
      screen.getByText("explainers.station_lists_in_tapir"),
    ).toBeInTheDocument();
  });

  it("prints the station's notice, a card per share collected there, named after the week, day and station", async () => {
    renderPage();
    await waitFor(() => expect(download(STATION_NOTICE)).toBeEnabled());

    await userEvent.click(download(STATION_NOTICE));

    await waitFor(() =>
      expect(printed.files).toEqual([
        "commissioning.station_contents.file_name_2026_commissioning.KW41_COMMONWEEKDAYTUESDAY_Farm_shop.pdf",
      ]),
    );
    const { template, props } = printed.documents[0]!;
    expect(template).toBe("StationContentsPDF");
    expect(props.tenant).toEqual(TENANT_ON_THE_PDF);
    expect(props.pages).toEqual([
      {
        key: `${TUESDAY}-${FARM_SHOP.id}`,
        stationName: "Farm shop",
        sheetDate: TUESDAY_ON_THE_SHEET,
        marksKind: false,
        // Without a control number the farm marks nothing organic.
        organicControlNumber: "",
        cards: [VEGETABLES_S_CARD, FRUIT_CARD],
      },
    ]);
  });

  it("marks shares boxed or loose only when the farm packs both ways", async () => {
    tenantSettings.values = { packing_mode: "MIXED" };
    renderPage();
    await waitFor(() => expect(download(STATION_NOTICE)).toBeEnabled());

    await userEvent.click(download(STATION_NOTICE));

    await waitFor(() => expect(printed.documents).toHaveLength(1));
    const [page] = printed.documents[0]!.props.pages as {
      marksKind: boolean;
      cards: { key: string; loose: boolean }[];
    }[];
    expect(page!.marksKind).toBe(true);
    expect(page!.cards.map((card) => [card.key, card.loose])).toEqual([
      ["var-veg-s", false],
      ["var-fruit", true],
    ]);
  });

  it.each([
    { onNotices: true, onMemberPages: false, printedName: "Obsthof Huber" },
    { onNotices: false, onMemberPages: true, printedName: "" },
  ])(
    "names the seller of a bought-in article by the notices' own setting ($onNotices), whatever the member pages show",
    async ({ onNotices, onMemberPages, printedName }) => {
      tenantSettings.values = {
        show_seller_name_on_station_notices: onNotices,
        show_seller_name_of_share_article_in_share_for_member_on_page:
          onMemberPages,
      };
      renderPage();
      await waitFor(() => expect(download(STATION_NOTICE)).toBeEnabled());

      await userEvent.click(download(STATION_NOTICE));

      await waitFor(() => expect(printed.documents).toHaveLength(1));
      const [page] = printed.documents[0]!.props.pages as {
        cards: { key: string; lines: { sellerName: string }[] }[];
      }[];
      const fruit = page!.cards.find((card) => card.key === "var-fruit");
      expect(fruit!.lines.map((line) => line.sellerName)).toEqual([
        printedName,
      ]);
    },
  );

  it("prints the notices of every station of the day where shares are collected", async () => {
    farm.stationsByDeliveryDay["day-tue"] = [FARM_SHOP, MARKET, CHURCH_HALL];
    renderPage();
    await waitFor(() => expect(download(DAY_NOTICE)).toBeEnabled());

    await userEvent.click(download(DAY_NOTICE));

    await waitFor(() =>
      expect(printed.files).toEqual([
        "commissioning.station_contents.file_name_2026_commissioning.KW41_COMMONWEEKDAYTUESDAY_commissioning.all_day.pdf",
      ]),
    );
    expect(
      (printed.documents[0]!.props.pages as { stationName: string }[]).map(
        (page) => page.stationName,
      ),
    ).toEqual(["Farm shop", "Market"]);
    expect(api.stationContents).toHaveBeenCalledWith(
      expect.objectContaining({ delivery_station: CHURCH_HALL.id }),
    );
  });

  it("prints every delivery day's stations where shares are collected for the whole week", async () => {
    renderPage();
    await waitFor(() => expect(download(WEEK_NOTICE)).toBeEnabled());

    await userEvent.click(download(WEEK_NOTICE));

    await waitFor(() => expect(printed.documents).toHaveLength(1));
    expect(
      (printed.documents[0]!.props.pages as { key: string }[]).map(
        (page) => page.key,
      ),
    ).toEqual([
      `${TUESDAY}-${FARM_SHOP.id}`,
      `${TUESDAY}-${MARKET.id}`,
      `${FRIDAY}-${MARKET.id}`,
    ]);
  });

  it("leaves out the week's download when the week has one delivery day", async () => {
    farm.deliveryDays = [deliveryDay("day-tue", TUESDAY)];
    renderPage();
    await waitFor(() => expect(download(DAY_NOTICE)).toBeEnabled());

    expect(
      screen.queryByRole("button", { name: WEEK_NOTICE }),
    ).not.toBeInTheDocument();
  });

  it("holds the notices of all stations back while one failed to load, but not another station's own", async () => {
    let marketFails = true;
    api.stationContents.mockImplementation(async (params: ContentsParams) => {
      if (marketFails && params.delivery_station === MARKET.id) {
        throw new Error("Network Error");
      }
      return (
        farm.contents[
          `${params.delivery_week}/${params.day_number}/${params.delivery_station}`
        ] ?? { shares: [] }
      );
    });
    renderPage();

    expect(
      await screen.findByText("table.load_failed_title"),
    ).toBeInTheDocument();
    await waitFor(() => expect(download(STATION_NOTICE)).toBeEnabled());
    expect(download(DAY_NOTICE)).toBeDisabled();
    expect(download(WEEK_NOTICE)).toBeDisabled();

    marketFails = false;
    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));

    await waitFor(() => expect(download(DAY_NOTICE)).toBeEnabled());
    await waitFor(() => expect(download(WEEK_NOTICE)).toBeEnabled());
    expect(
      screen.queryByText("table.load_failed_title"),
    ).not.toBeInTheDocument();
  });

  it("holds the week's notices back when a day's stations failed to load, and says so once", async () => {
    let fridayFails = true;
    api.stations.mockImplementation(
      async (params: { delivery_day?: string }) => {
        if (fridayFails && params.delivery_day === "day-fri") {
          throw new Error("Network Error");
        }
        return [
          ...(farm.stationsByDeliveryDay[params.delivery_day ?? ""] ?? []),
        ];
      },
    );
    renderPage();

    await waitFor(() => expect(download(DAY_NOTICE)).toBeEnabled());
    expect(
      await screen.findAllByText("table.load_failed_title"),
    ).toHaveLength(1);
    expect(download(WEEK_NOTICE)).toBeDisabled();

    fridayFails = false;
    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));

    await waitFor(() => expect(download(WEEK_NOTICE)).toBeEnabled());
  });

  it("doesn't take failed delivery days for a week without any", async () => {
    api.deliveryDays.mockRejectedValueOnce(new Error("Network Error"));
    renderPage();

    expect(
      await screen.findAllByText("table.load_failed_title"),
    ).toHaveLength(1);
    expect(download(DAY_NOTICE)).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));

    await waitFor(() => expect(download(WEEK_NOTICE)).toBeEnabled());
    expect(
      screen.queryByText("table.load_failed_title"),
    ).not.toBeInTheDocument();
  });

  it("refuses a member and loads nothing", async () => {
    session.roles = ["member"];
    renderPage();

    expect(
      await screen.findByText("auth.not_authorized.title"),
    ).toBeInTheDocument();
    await settle();
    expect(api.deliveryDays).not.toHaveBeenCalled();
    expect(api.stationContents).not.toHaveBeenCalled();
  });

  it("settles after loading instead of re-rendering in a loop", async () => {
    const { profiler } = renderPage();
    await waitFor(() => expect(download(WEEK_NOTICE)).toBeEnabled());
    await settle();

    expect(profiler.onRender.mock.calls.length).toBeLessThan(120);
  });
});
