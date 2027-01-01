/**
 * Tier-4 integration smoke for ``CustomerOrderPage``.
 *
 * The seam tests (useCustomerOrderMutations, OrderAmountCell,
 * useCustomerOrderColumns, CustomerOrderHeader, CustomerOrderStatus,
 * CustomerOrderSummaryCard, CustomerOrderDocuments) verify each piece in
 * isolation. This test verifies the *wiring* between them:
 *
 *   - the page mounts when a reseller id is present (route param) and
 *     falls back to a "no reseller linked" placeholder otherwise
 *   - ``isReadOnly = isPastWeek || isOrderingClosed`` reaches the columns
 *     and the status band
 *   - the order's number, net total (rabatt included), line count and
 *     unsaved amounts reach the order card, and its save covers every row
 *   - the "ordered" filter narrows the offers table
 *   - ``setsPrice`` follows the caller's roles: the office prices the lines
 *     it saves, the server a customer's
 *   - render-loop smoke: a real setState-in-render loop produces
 *     thousands of commits, so we assert a LOOSE upper bound
 *
 * Boundary mocks: all generated query hooks + the seam hooks themselves
 * (so we can inspect the params the page hands them) + every visual
 * sub-component (already covered by their own seam tests).
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import dayjs from "dayjs";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { flushMicrotasks, profileRenders } from "@/test/profileRenders";
import { dateForWeekDayNumber } from "@shared/utils";

// ── Mocks ───────────────────────────────────────────────────────────────────

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    // Appends a date or count, so a test can see it reached the text.
    t: (key: string, options?: unknown) => {
      if (typeof options === "string") return options;
      const values = options as { date?: string; count?: number } | undefined;
      const value = values?.date ?? values?.count;
      return value != null ? `${key} ${value}` : key;
    },
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const logoutMock = vi.fn();
// Read at render time, so a test can set the caller's roles before mounting.
let authUser: { id: string; roles?: string[] } = { id: "u-1" };
vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: authUser, logout: logoutMock }),
}));

// ``CustomerOrderPage`` resolves its price tiers via ``useOfferTiers`` (which
// reads ``used_tiers_for_offers`` under the hood). Stub it so the page mounts
// without a real TenantContext.
vi.mock("@features/commissioning/hooks/useOfferTiers", () => ({
  useOfferTiers: () => [1, 3, 5],
  resolveOfferTiers: (usedTiers?: number[] | null) =>
    usedTiers && usedTiers.length > 0 ? usedTiers : [1],
}));

vi.mock("@hooks/index", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    logoUrl: "https://example.test/logo.png",
    getSetting: (_key: string, defaultValue?: unknown) => defaultValue,
  });
  const { useYearWeekState } = await import("@hooks/useYearWeekState");
  return {
    useYearWeekState,
    useTenant: () => tenant,
    // ``dayjs`` is referenced lazily from the test-file scope — the factory
    // body only runs when the SUT first imports the module.
    useDateFormat: () => ({
      dateFormat: "DD.MM.YYYY",
      formatDate: (value: unknown, format?: string) =>
        value ? dayjs(value as never).format(format ?? "DD.MM.YYYY") : null,
    }),
  };
});

// ── Generated API mocks ─────────────────────────────────────────────────────

const resellerRetrieveMock = vi.fn();
const offersListMock = vi.fn();
const orderContentsListMock = vi.fn();
const deliveryDaysListMock = vi.fn();

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningResellersRetrieve: (id: string, opts?: unknown) =>
    resellerRetrieveMock(id, opts),
  useCommissioningOffersList: (params: unknown, opts?: unknown) =>
    offersListMock(params, opts),
  useCommissioningOrderContentsList: (params: unknown, opts?: unknown) =>
    orderContentsListMock(params, opts),
  useCommissioningOrdersDeliveryDaysList: () => deliveryDaysListMock(),
  // pass-through cache-key helpers (their identity doesn't matter here)
  getCommissioningOffersListQueryKey: (p?: unknown) => ["offers", p],
  getCommissioningOrderContentsListQueryKey: (p?: unknown) => ["orderContents", p],
}));

// ── Seam-hook mocks ─────────────────────────────────────────────────────────

const useCustomerOrderColumnsMock = vi.fn();
const useCustomerOrderMutationsMock = vi.fn();
const useOrderingDeadlineMock = vi.fn();

vi.mock("@features/customer/hooks/useCustomerOrderColumns", () => ({
  useCustomerOrderColumns: (params: unknown) =>
    useCustomerOrderColumnsMock(params),
}));
// The read-only table names each line, so a test can tell which table holds it.
vi.mock("@features/customer/hooks/useOtherArticleColumns", () => ({
  useOtherArticleColumns: () => [
    {
      key: "name",
      title: "name",
      render: (_: unknown, row: { offer_share_article_name?: string }) =>
        row.offer_share_article_name,
    },
  ],
}));
vi.mock(
  "@features/customer/hooks/useCustomerOrderMutations",
  async (importOriginal) => ({
    ...(await importOriginal<
      typeof import("@features/customer/hooks/useCustomerOrderMutations")
    >()),
    useCustomerOrderMutations: (params: unknown) =>
      useCustomerOrderMutationsMock(params),
  }),
);
vi.mock("@features/customer/hooks/useOrderingDeadline", () => ({
  useOrderingDeadline: (
    defaults: unknown,
    year: unknown,
    week: unknown,
  ) => useOrderingDeadlineMock(defaults, year, week),
}));

// ── Sub-component stubs ─────────────────────────────────────────────────────

vi.mock("@shared/selectors", () => ({
  // A click switches to another of the order days.
  DaySelector: ({
    selectedDay,
    setSelectedDay,
  }: {
    selectedDay: number;
    setSelectedDay: (day: number | null) => void;
  }) => (
    <button
      type="button"
      data-testid="day-selector"
      onClick={() => setSelectedDay(selectedDay === 3 ? 2 : 3)}
    >
      other day
    </button>
  ),
  WeekSelector: () => <div data-testid="week-selector" />,
}));

vi.mock("@features/customer/components/CustomerOrderHeader", () => ({
  default: () => <div data-testid="order-header" />,
}));

const statusPropsMock = vi.fn();
vi.mock("@features/customer/components/CustomerOrderStatus", () => ({
  default: (props: unknown) => {
    statusPropsMock(props);
    return <div data-testid="order-status" />;
  },
}));

const summaryPropsMock = vi.fn();
vi.mock("@features/customer/components/CustomerOrderSummaryCard", () => ({
  default: (props: unknown) => {
    summaryPropsMock(props);
    return <div data-testid="order-summary" />;
  },
}));

// ── Imports under test (after mocks) ────────────────────────────────────────

import CustomerOrderPage from "../CustomerOrderPage";

// ── Helpers ─────────────────────────────────────────────────────────────────

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0, staleTime: 0 },
      mutations: { retry: false },
    },
  });
}

function renderPage({ route = "/customer/r-1" } = {}) {
  return render(
    <QueryClientProvider client={makeQueryClient()}>
      <MemoryRouter initialEntries={[route]}>
        <Routes>
          <Route
            path="/customer/:resellerId"
            element={<CustomerOrderPage />}
          />
          <Route path="/customer" element={<CustomerOrderPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

// The page calls its seam hooks and children every render; the LAST call
// holds the values of the final committed state.
const lastArg = <T,>(mock: ReturnType<typeof vi.fn>) =>
  mock.mock.calls[mock.mock.calls.length - 1]![0] as T;
const lastColumnsParams = () =>
  lastArg<{ isReadOnly: boolean; orderLocked: boolean }>(
    useCustomerOrderColumnsMock,
  );
const lastMutationsParams = () =>
  lastArg<{ selectedDay: number; setsPrice: boolean }>(
    useCustomerOrderMutationsMock,
  );
const lastStatusProps = () =>
  lastArg<{
    order: { number: string | null; isLocked: boolean } | null;
    deadline: unknown;
    isClosed: boolean;
  }>(statusPropsMock);
const lastSummaryProps = () =>
  lastArg<{
    order: { number: string | null } | null;
    lineCount: number;
    netTotal: number;
    editable: boolean;
    pendingCount: number;
    onSave: () => void;
  }>(summaryPropsMock);

const nameColumn = {
  key: "name",
  title: "name",
  render: (_: unknown, row: { offer_share_article_name?: string }) =>
    row.offer_share_article_name,
};

const handleSaveAllMock = vi.fn();

/** What the mutations hook hands the page, with nothing typed yet. */
const mutations = (orderAmounts: Record<string, number> = {}) => ({
  orderAmounts,
  saving: false,
  stockErrors: {},
  handleAmountChange: vi.fn(),
  discardChanges: vi.fn(),
  handleSaveAll: handleSaveAllMock,
});

beforeEach(() => {
  resellerRetrieveMock.mockReset().mockReturnValue({
    data: { id: "r-1", company_name: "Acme" },
  });
  offersListMock.mockReset().mockReturnValue({ data: [] });
  orderContentsListMock.mockReset().mockReturnValue({ data: { items: [] } });
  deliveryDaysListMock.mockReset().mockReturnValue({
    data: [{ day_number: 1 }, { day_number: 2 }, { day_number: 3 }],
  });

  useCustomerOrderColumnsMock.mockReset().mockReturnValue([]);
  handleSaveAllMock.mockReset();
  useCustomerOrderMutationsMock.mockReset().mockReturnValue(mutations());
  useOrderingDeadlineMock.mockReset().mockReturnValue({
    orderingDeadline: null,
    isOrderingClosed: false,
  });
  statusPropsMock.mockReset();
  summaryPropsMock.mockReset();

  logoutMock.mockReset();
  authUser = { id: "u-1" };
});

afterEach(() => {
  vi.clearAllMocks();
});

// ── Mount branches ──────────────────────────────────────────────────────────

describe("mount", () => {
  it("renders the header, selectors, status and order card when resellerId is in the route", async () => {
    renderPage({ route: "/customer/r-1" });

    expect(await screen.findByTestId("order-header")).toBeInTheDocument();
    expect(screen.getByTestId("week-selector")).toBeInTheDocument();
    expect(screen.getByTestId("day-selector")).toBeInTheDocument();
    expect(screen.getByTestId("order-status")).toBeInTheDocument();
    expect(screen.getByTestId("order-summary")).toBeInTheDocument();

    expect(useCustomerOrderMutationsMock).toHaveBeenCalled();
    expect(useCustomerOrderColumnsMock).toHaveBeenCalled();
    expect(resellerRetrieveMock).toHaveBeenCalledWith(
      "r-1",
      expect.objectContaining({ query: expect.objectContaining({ enabled: true }) }),
    );
  });

  it("shows the no-reseller placeholder when neither route param nor user.reseller_id is present", () => {
    renderPage({ route: "/customer" });
    expect(screen.getByText("customer.no_reseller_linked")).toBeInTheDocument();
    expect(screen.queryByTestId("order-header")).not.toBeInTheDocument();
  });

  it("titles the offers with the selected day's date", async () => {
    deliveryDaysListMock.mockReturnValue({ data: [{ day_number: 2 }] });
    const now = dayjs();
    const wednesday = dateForWeekDayNumber(now.isoWeekYear(), now.isoWeek(), 2);

    renderPage();

    expect(
      await screen.findByText(
        `customer.offer_for ${wednesday.format("dddd, DD.MM.YYYY")}`,
      ),
    ).toBeInTheDocument();
  });
});

// ── isReadOnly propagation ──────────────────────────────────────────────────

describe("isReadOnly propagation", () => {
  it("freezes the columns and closes the status once ordering has closed", async () => {
    const deadline = dayjs("2026-06-15T18:00");
    useOrderingDeadlineMock.mockReturnValue({
      orderingDeadline: deadline,
      isOrderingClosed: true,
    });

    renderPage();
    await screen.findByTestId("order-header");

    expect(lastColumnsParams().isReadOnly).toBe(true);
    expect(lastStatusProps().isClosed).toBe(true);
    expect(lastStatusProps().deadline).toBe(deadline);
    expect(lastSummaryProps().editable).toBe(false);
  });

  it("keeps everything open when neither past-week nor closed", async () => {
    renderPage();
    await screen.findByTestId("order-header");

    expect(lastColumnsParams().isReadOnly).toBe(false);
    expect(lastStatusProps().isClosed).toBe(false);
    expect(lastSummaryProps().editable).toBe(true);
  });
});

// ── Delivery-day auto-correction ────────────────────────────────────────────

describe("orderDayNumbers effect", () => {
  it("snaps selectedDay to the first allowed day when the current selection isn't in the list", async () => {
    // Backend only allows Wednesday (=2). The page's initial selectedDay
    // comes from today's iso-weekday minus 1, so unless we're running on
    // a Wednesday it should snap to 2 after the effect fires.
    deliveryDaysListMock.mockReturnValue({ data: [{ day_number: 2 }] });

    renderPage();
    await screen.findByTestId("order-header");

    await waitFor(() => {
      expect(lastMutationsParams().selectedDay).toBe(2);
    });
  });
});

// ── Who prices the lines ────────────────────────────────────────────────────

describe("setsPrice", () => {
  it("leaves a customer's line prices to the server", async () => {
    authUser = { id: "u-1", roles: ["customer"] };

    renderPage();
    await screen.findByTestId("order-header");

    expect(lastMutationsParams().setsPrice).toBe(false);
  });

  it.each(["office", "admin", "management"])(
    "lets %s price the lines it saves",
    async (role) => {
      authUser = { id: "u-1", roles: [role] };

      renderPage({ route: "/customer/r-1" });
      await screen.findByTestId("order-header");

      expect(lastMutationsParams().setsPrice).toBe(true);
    },
  );
});

// ── The order ───────────────────────────────────────────────────────────────

describe("the order", () => {
  const orderItems: Record<string, unknown>[] = [
    {
      id: "oc-1",
      offer: "offer-a",
      order_id: "order-1",
      order_number: "0187",
      order_number_prefix: "B",
      order_is_finalized: false,
      delivery_note_id: null,
      offer_share_article_name: "Carrots",
      ordered_amount: "3",
      amount: "6.000",
      price_per_unit: "2.00",
      rabatt: "10",
    },
    {
      id: null,
      offer: "offer-b",
      order_id: null,
      offer_share_article_name: "Leeks",
      ordered_amount: null,
      amount: null,
    },
    {
      id: "oc-2",
      offer: null,
      order_id: "order-1",
      offer_share_article_name: "Eggs",
      amount: "10",
      price_per_unit: "0.50",
      rabatt: null,
    },
  ];

  beforeEach(() => {
    useCustomerOrderColumnsMock.mockReturnValue([nameColumn]);
    offersListMock.mockReturnValue({
      data: [
        { id: "offer-a", is_finalized: true },
        { id: "offer-b", is_finalized: true },
      ],
    });
    orderContentsListMock.mockReturnValue({ data: { items: orderItems } });
  });

  it("hands the order's number and state to the status and the order card", async () => {
    renderPage();
    await screen.findByTestId("order-header");

    expect(lastStatusProps().order).toEqual({
      number: "B-0187",
      isLocked: false,
    });
    expect(lastSummaryProps().order).toEqual({
      number: "B-0187",
      isLocked: false,
    });
  });

  it.each([
    ["finalized", { order_is_finalized: true }],
    ["given a delivery note", { delivery_note_id: "dn-1" }],
  ])("freezes an order the office has %s", async (_label, lock) => {
    orderContentsListMock.mockReturnValue({
      data: {
        items: orderItems.map((item) =>
          item.order_id ? { ...item, ...lock } : item,
        ),
      },
    });

    renderPage();
    await screen.findByTestId("order-header");

    expect(lastStatusProps().order).toMatchObject({ isLocked: true });
    expect(lastColumnsParams().orderLocked).toBe(true);
    expect(lastSummaryProps().editable).toBe(false);
  });

  it("sums the saved lines net of their rabatt, the other articles included", async () => {
    renderPage();
    await screen.findByTestId("order-header");

    // Carrots 6 × 2.00 less 10 % = 10.80; eggs 10 × 0.50 = 5.00.
    expect(lastSummaryProps().netTotal).toBe(15.8);
    expect(lastSummaryProps().lineCount).toBe(2);
  });

  it("counts only typed amounts that differ from the saved ones", async () => {
    useCustomerOrderMutationsMock.mockReturnValue(
      mutations({ "offer-a": 3, "offer-b": 2 }),
    );

    renderPage();
    await screen.findByTestId("order-header");

    expect(lastSummaryProps().pendingCount).toBe(1);
  });

  it("narrows the offers to the ordered ones and still saves every row", async () => {
    renderPage();
    const offersCard = (
      await screen.findByText(/customer\.offer_for/)
    ).closest(".ant-card") as HTMLElement;
    expect(within(offersCard).getByText("Leeks")).toBeInTheDocument();

    await userEvent.click(screen.getByText("customer.filter_ordered 1"));

    expect(within(offersCard).getByText("Carrots")).toBeInTheDocument();
    expect(within(offersCard).queryByText("Leeks")).not.toBeInTheDocument();

    lastSummaryProps().onSave();
    const savedRows = handleSaveAllMock.mock.calls[0]![0] as { id: string }[];
    expect(savedRows.map((row) => row.id)).toEqual(["offer-a", "offer-b"]);
  });

  it("switches the day at once with nothing typed", async () => {
    renderPage();
    await screen.findByTestId("order-header");
    const dayBefore = lastMutationsParams().selectedDay;

    await userEvent.click(screen.getByTestId("day-selector"));

    expect(lastMutationsParams().selectedDay).not.toBe(dayBefore);
    expect(screen.queryByText("customer.discard_pending_text")).not.toBeInTheDocument();
  });

  it("asks before a day switch drops typed amounts, and stays on cancel", async () => {
    useCustomerOrderMutationsMock.mockReturnValue(mutations({ "offer-b": 2 }));
    renderPage();
    await screen.findByTestId("order-header");
    const dayBefore = lastMutationsParams().selectedDay;

    await userEvent.click(screen.getByTestId("day-selector"));
    expect(await screen.findByText("customer.discard_pending_text")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "common.cancel" }));

    expect(lastMutationsParams().selectedDay).toBe(dayBefore);
  });

  it("switches the day once the customer discards the typed amounts", async () => {
    useCustomerOrderMutationsMock.mockReturnValue(mutations({ "offer-b": 2 }));
    renderPage();
    await screen.findByTestId("order-header");
    const dayBefore = lastMutationsParams().selectedDay;

    await userEvent.click(screen.getByTestId("day-selector"));
    await userEvent.click(await screen.findByRole("button", { name: "customer.discard" }));

    await waitFor(() => expect(lastMutationsParams().selectedDay).not.toBe(dayBefore));
  });

  /** Whether the browser would ask before it closes or reloads the tab. */
  const asksBeforeUnload = () => {
    const event = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(event);
    return event.defaultPrevented;
  };

  it("asks before the tab closes, only while an amount is unsaved", async () => {
    useCustomerOrderMutationsMock.mockReturnValue(mutations({ "offer-b": 2 }));
    const { container, unmount } = renderPage();
    await screen.findByTestId("order-header");

    expect(asksBeforeUnload()).toBe(true);
    // Leaves room for the box that is fixed to the bottom of a narrow screen.
    expect(container.querySelector(".customer-order-page--pending")).not.toBeNull();

    unmount();
    expect(asksBeforeUnload()).toBe(false);
  });

  it("lets the tab close with nothing unsaved", async () => {
    // The amount typed is the one already ordered.
    useCustomerOrderMutationsMock.mockReturnValue(mutations({ "offer-a": 3 }));
    const { container } = renderPage();
    await screen.findByTestId("order-header");

    expect(asksBeforeUnload()).toBe(false);
    expect(container.querySelector(".customer-order-page--pending")).toBeNull();
  });
});

describe("while the order loads", () => {
  it("shows a spinner instead of the bare offers or a 'no offers' line", async () => {
    useCustomerOrderColumnsMock.mockReturnValue([nameColumn]);
    offersListMock.mockReturnValue({
      data: [{ id: "offer-a", is_finalized: true, offer_share_article_name: "Carrots" }],
    });
    orderContentsListMock.mockReturnValue({ data: undefined, isFetching: true });

    const { container } = renderPage();
    await screen.findByTestId("order-header");

    expect(container.querySelector(".ant-spin-spinning")).not.toBeNull();
    expect(screen.queryByText("Carrots")).not.toBeInTheDocument();
    expect(screen.queryByText("customer.no_offers")).not.toBeInTheDocument();
  });
});

describe("when a load fails", () => {
  it("shows the failure with a retry of both loads, not a week without offers", async () => {
    const refetchOffers = vi.fn();
    const refetchOrder = vi.fn();
    offersListMock.mockReturnValue({ data: [], refetch: refetchOffers });
    orderContentsListMock.mockReturnValue({
      data: undefined,
      isError: true,
      refetch: refetchOrder,
    });

    renderPage();

    expect(await screen.findByText("table.load_failed_title")).toBeInTheDocument();
    expect(screen.queryByText("customer.no_offers")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));

    expect(refetchOffers).toHaveBeenCalledTimes(1);
    expect(refetchOrder).toHaveBeenCalledTimes(1);
  });

  it("keeps the rows it has when a refetch fails", async () => {
    useCustomerOrderColumnsMock.mockReturnValue([nameColumn]);
    offersListMock.mockReturnValue({
      data: [{ id: "offer-a", is_finalized: true, offer_share_article_name: "Carrots" }],
      isError: true,
    });

    renderPage();

    expect(await screen.findByText("Carrots")).toBeInTheDocument();
    expect(screen.queryByText("table.load_failed_title")).not.toBeInTheDocument();
  });
});

// ── Which table a line goes to ──────────────────────────────────────────────

describe("office lines", () => {
  const line = (id: string, offer: string, name: string) => ({
    id,
    offer,
    order_id: "order-1",
    offer_share_article_name: name,
  });

  beforeEach(() => {
    useCustomerOrderColumnsMock.mockReturnValue([nameColumn]);
    orderContentsListMock.mockReturnValue({
      data: {
        items: [
          line("line-1", "offer-listed", "Carrots"),
          line("line-2", "offer-draft", "Leeks"),
          line("line-3", "offer-other-group", "Celeriac"),
        ],
      },
    });
  });

  it("shows a line on an offer the customer can't order read-only", async () => {
    offersListMock.mockReturnValue({
      data: [
        { id: "offer-listed", is_finalized: true },
        { id: "offer-draft", is_finalized: false },
      ],
    });

    renderPage();

    const otherArticles = (
      await screen.findByText("customer.other_articles")
    ).closest(".ant-card") as HTMLElement;
    expect(within(otherArticles).getByText("Leeks")).toBeInTheDocument();
    expect(within(otherArticles).getByText("Celeriac")).toBeInTheDocument();
    expect(within(otherArticles).queryByText("Carrots")).not.toBeInTheDocument();
    expect(screen.getByText("Carrots")).toBeInTheDocument();
  });

  it("leaves the office every offer line to change", async () => {
    authUser = { id: "u-1", roles: ["office"] };
    offersListMock.mockReturnValue({
      data: [
        { id: "offer-listed", is_finalized: true },
        { id: "offer-draft", is_finalized: false },
      ],
    });

    renderPage();

    expect(await screen.findByText("Leeks")).toBeInTheDocument();
    expect(screen.queryByText("customer.other_articles")).not.toBeInTheDocument();
  });

  it("keeps every offer line in the offers table until the offers load", async () => {
    offersListMock.mockReturnValue({ data: undefined });

    renderPage();

    expect(await screen.findByText("Leeks")).toBeInTheDocument();
    expect(screen.queryByText("customer.other_articles")).not.toBeInTheDocument();
  });
});

// ── Render-loop smoke ───────────────────────────────────────────────────────

describe("render-loop smoke", () => {
  it("settles under a loose upper bound (catches setState-in-render loops)", async () => {
    const profiler = profileRenders();
    render(
      <QueryClientProvider client={makeQueryClient()}>
        <MemoryRouter initialEntries={["/customer/r-1"]}>
          <Routes>
            <Route
              path="/customer/:resellerId"
              element={profiler.wrap(<CustomerOrderPage />)}
            />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await screen.findByTestId("order-header");
    await flushMicrotasks();

    // Healthy baseline measured during authoring: well under 30. Bound
    // is loose — a real loop produces thousands of commits.
    expect(profiler.onRender.mock.calls.length).toBeLessThan(80);
  });
});
