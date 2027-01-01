/**
 * Render-loop SMOKE test for the resellers ``Orders`` page.
 *
 * ``Orders`` is a heavy page: it composes ``useOrdersData`` (4 mount
 * queries + a pile of derived useMemo/useState) and ``useOrderColumns``
 * (more queries for offers / articles / crates), renders three eagerly-
 * mounted AntD ``Tabs`` each carrying an ``EditableTable``, plus the
 * week/day/reseller selectors, the OrderInfoPanel and two modals.
 *
 * Per CLAUDE.md heavy pages carry a Profiler-based render-loop smoke
 * test. Rather than wiring every underlying generated hook + PDF helper,
 * we mock the two orchestration hooks (``useOrdersData`` +
 * ``useOrderColumns``) wholesale and stub every heavy child — the test
 * stays focused on "does the page mount and settle without a
 * setState-in-render loop", which is all a smoke test owns.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { RowSaveRefused } from "@shared/tables/BasicEditableTable/RowSaveRefused";
import type { EditableTableProps } from "@shared/tables/BasicEditableTable/types";
import { profileRenders, flushMicrotasks } from "@/test/profileRenders";

// ── Mocks ────────────────────────────────────────────────────────────────────

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (k: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : k,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@shared/auth", () => ({
  useRoles: () => ({ isOffice: true, isMember: false, isAdmin: false }),
}));

// ``useTenant().getSetting`` gates the crates tab; every other setting takes
// the caller's fallback.
vi.mock("@hooks/index", () => ({
  useTenant: () => ({
    getSetting: (key: string, fallback?: unknown) =>
      key === "crates_should_be_on_documents"
        ? ordersState.cratesOnDocuments
        : fallback,
  }),
  useWashingCleaningVisibility: () => ({
    showsWashing: ordersState.showsWashing,
    showsCleaning: true,
  }),
}));

// ── Orchestration hooks (mocked wholesale) ──────────────────────────────────
//
// ``useOrdersData`` owns the page's 4 mount queries + all derived state;
// ``useOrderColumns`` owns the offers/articles/crates column queries.
// Mocking both wholesale keeps the generated API + @react-pdf helpers out
// of the picture entirely — the page just reads the returned fields.

// The tab on screen, the order's crate lines and what is being read, per test.
const ordersState = vi.hoisted(() => ({
  cratesOnDocuments: true,
  showsWashing: true,
  orderId: null as string | null,
  fixedDaysOrderId: null as string | null,
  filteredDataOffers: [] as Record<string, unknown>[],
  activeTab: "offers",
  dataCrates: [] as Record<string, unknown>[],
  loading: false,
  loadFailed: false,
  cratesLoading: false,
  selectedReseller: null as string | null,
  fetchData: vi.fn(),
  orderDays: {
    harvesting_day: null,
    packing_day: null,
    washing_day: null,
    cleaning_day: null,
  } as Record<string, number | null>,
}));

vi.mock("@features/commissioning/hooks/useOrdersData", () => ({
  useOrdersData: () => ({
    // Selection state
    selectedYear: 2026,
    setSelectedYear: vi.fn(),
    selectedWeek: 24,
    setSelectedWeek: vi.fn(),
    selectedDay: 0,
    setSelectedDay: vi.fn(),
    selectedReseller: ordersState.selectedReseller,
    setSelectedReseller: vi.fn(),
    activeTab: ordersState.activeTab,
    setActiveTab: vi.fn(),
    showOnlyOrderedOffers: false,
    setShowOnlyOrderedOffers: vi.fn(),

    // Data
    data: [],
    filteredDataOffers: ordersState.filteredDataOffers,
    filteredDataArticles: [],
    filteredDataArticlesCount: 0,
    filteredDataOffersCount: 0,
    dataCrates: ordersState.dataCrates,
    dataCratesCount: ordersState.dataCrates.length,
    daysWithOrders: [],
    loading: ordersState.loading,
    loadFailed: ordersState.loadFailed,
    cratesLoading: ordersState.cratesLoading,

    // Order state
    orderState: {
      orderId: ordersState.orderId,
      orderNumber: null,
      usedOrderNumberPrefix: null,
      isOrderFinalized: false,
      deliveryNoteId: null,
      deliveryNoteNumber: null,
      deliveryNotePrefix: null,
      isDeliveryNoteFinalized: false,
      invoiceId: null,
      invoiceNumber: null,
      invoicePrefix: null,
      hasInvoice: false,
      hasFinalizedInvoice: false,
    },
    orderDays: ordersState.orderDays,
    setOrderDays: vi.fn(),
    fixedDaysOrderId: ordersState.fixedDaysOrderId,
    oddDefaults: {
      default_harvesting_day: null,
      default_packing_day: null,
      default_washing_day: null,
    },
    orderNote: "",
    setOrderNote: vi.fn(),
    totalSum: "---",

    // API
    apiFunctions: { create: vi.fn(), update: vi.fn(), delete: vi.fn() },
    apiFunctionsCrates: { create: vi.fn(), update: vi.fn(), delete: vi.fn() },
    listParams: { year: 2026, delivery_week: 24, day_number: 0, reseller: null },

    // Callbacks
    fetchData: ordersState.fetchData,
    handleDataChange: { offers: vi.fn(), articles: vi.fn() },
    handleCratesDataChange: vi.fn(),
    handleSaveSuccess: vi.fn(),
    handleFinalizeInvoicesSuccess: vi.fn(),
    handleFinalizeDeliveryNotesSuccess: vi.fn(),
    handleCreateInvoiceSuccess: vi.fn(),

    // Summary
    summaryDataOffers: {},
    summaryDataArticles: {},
    summaryDataCrates: {},

    // Settings
    defaultTaxRateArticles: 7,
  }),
}));

vi.mock("@features/commissioning/hooks", () => ({
  useOrderColumns: () => ({
    columnsOffers: [],
    columnsArticles: [],
    filteredColumnsCrates: [],
    createCustomSave: () => vi.fn(),
    createCustomSaveOffers: () => vi.fn(),
  }),
}));

// ── Child component / selector / modal / table stubs ─────────────────────────

vi.mock("@features/commissioning/modals", () => ({
  DeliveryNoteModal: ({ open }: { open: boolean }) =>
    open ? <div data-testid="delivery-note-modal" /> : null,
  InvoiceModal: ({ open }: { open: boolean }) =>
    open ? <div data-testid="invoice-modal" /> : null,
}));

vi.mock("@shared/selectors", () => ({
  WeekSelector: () => <div data-testid="week-selector" />,
  DaySelector: () => <div data-testid="day-selector" />,
  ResellerSelector: () => <div data-testid="reseller-selector" />,
}));

// EditableTable (one inside the Tabs pane on screen) → tiny stub that keeps
// the props of the crate table, the one focusing the crate type, and of the
// order-line table on screen. Re-export the permission gate helpers the page
// imports from this barrel.
const tables = vi.hoisted(() => ({
  crates: null as unknown,
  orderLines: null as unknown,
}));
vi.mock("@shared/tables", async () => ({
  ...(await vi.importActual<typeof import("@shared/tables/newRow")>(
    "@shared/tables/newRow",
  )),
  EditableTable: (props: { focusIndex?: string }) => {
    if (props.focusIndex === "crate_type_name") tables.crates = props;
    else tables.orderLines = props;
    return <div data-testid="editable-table" />;
  },
  gatedByPermission: (canModify: boolean) => ({ canModify }),
  gatedByPermissionOnlyEdit: (canModify: boolean) => ({ canModify }),
  SUMMARY_ROW_STYLE: {},
}));

vi.mock("@features/commissioning/components/OrderInfoPanel", () => ({
  OrderInfoPanel: () => <div data-testid="order-info-panel" />,
}));

vi.mock("@features/commissioning/selectors/OrderDaySelectors", () => ({
  OrderDaySelectors: ({ orderId }: { orderId: string | null }) => (
    <div data-testid="order-day-selectors">{orderId ?? "open"}</div>
  ),
}));

// ── Import under test (AFTER the mocks) ──────────────────────────────────────

import Orders from "../Orders";

// ── Helpers ──────────────────────────────────────────────────────────────────

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  });
}

function renderOrders() {
  return render(
    <QueryClientProvider client={makeQueryClient()}>
      <Orders />
    </QueryClientProvider>,
  );
}

function crateTable(): EditableTableProps {
  if (!tables.crates) throw new Error("The crate table never rendered");
  return tables.crates as EditableTableProps;
}

beforeEach(() => {
  ordersState.cratesOnDocuments = true;
  ordersState.showsWashing = true;
  ordersState.orderId = null;
  ordersState.fixedDaysOrderId = null;
  ordersState.filteredDataOffers = [];
  ordersState.activeTab = "offers";
  ordersState.dataCrates = [];
  ordersState.loading = false;
  ordersState.loadFailed = false;
  ordersState.cratesLoading = false;
  ordersState.selectedReseller = null;
  ordersState.orderDays = {
    harvesting_day: null,
    packing_day: null,
    washing_day: null,
    cleaning_day: null,
  };
  tables.crates = null;
  tables.orderLines = null;
});

// ── Tests ────────────────────────────────────────────────────────────────────

describe("Orders crate lines", () => {
  // Small crates ordered at two prices: two lines of one crate type, each
  // named by a crate row of its own.
  const SMALL_CRATES_AT_125 = {
    id: "ct-small_row-1",
    crate_type: "ct-small",
    crate_type_name: "Small",
    amount: 4,
    price_per_unit: "1.25",
    rabatt: 0,
    tax_rate: 19,
  };
  const SMALL_CRATES_AT_150 = {
    ...SMALL_CRATES_AT_125,
    id: "ct-small_row-4",
    amount: 2,
    price_per_unit: "1.50",
  };

  it("refuses a new crate line of a crate type the order lists, while each line of that type saves on its own", async () => {
    ordersState.activeTab = "crates";
    ordersState.dataCrates = [SMALL_CRATES_AT_125, SMALL_CRATES_AT_150];
    renderOrders();
    await screen.findByText("commissioning.orders");
    const crates = crateTable();

    let refusal: unknown;
    try {
      crates.customSave!({ crate_type: "ct-small", amount: 3 }, { key: -1 });
    } catch (error) {
      refusal = error;
    }
    expect(refusal).toBeInstanceOf(RowSaveRefused);
    expect(refusal).toMatchObject({
      message: "validation.unique.crate_type",
      fieldErrors: { crate_type_name: "validation.unique.crate_type" },
    });

    // The table holds no crate-type uniqueness of its own, which would refuse
    // either line of the type.
    expect(crates.uniqueCheck).toBeUndefined();
    expect(
      crates.customSave!(
        { crate_type: "ct-small", amount: 3 },
        { ...SMALL_CRATES_AT_150, key: "ct-small_row-4" },
      ),
    ).toEqual({
      crate_type: "ct-small",
      amount: 3,
      year: 2026,
      delivery_week: 24,
      day_number: 0,
      reseller: null,
    });
  });

  it("sends the order's days with a new crate line, which may begin the order, and not with an edited one", async () => {
    ordersState.activeTab = "crates";
    ordersState.dataCrates = [SMALL_CRATES_AT_125];
    ordersState.orderDays = {
      harvesting_day: 1,
      packing_day: 3,
      washing_day: 2,
      cleaning_day: 0,
    };
    renderOrders();
    await screen.findByText("commissioning.orders");
    const { customSave } = crateTable();

    expect(customSave!({ crate_type: "ct-euro", amount: 3 }, { key: -1 })).toEqual({
      crate_type: "ct-euro",
      amount: 3,
      year: 2026,
      delivery_week: 24,
      day_number: 0,
      reseller: null,
      harvesting_day: 1,
      packing_day: 3,
      washing_day: 2,
      cleaning_day: 0,
    });
    expect(
      customSave!(
        { crate_type: "ct-small", amount: 5 },
        { ...SMALL_CRATES_AT_125, key: "ct-small_row-1" },
      ),
    ).not.toHaveProperty("harvesting_day");
  });

  it("leaves a hidden washing day undefined on a new crate line", async () => {
    ordersState.activeTab = "crates";
    ordersState.showsWashing = false;
    ordersState.orderDays = {
      harvesting_day: 1,
      packing_day: 3,
      washing_day: null,
      cleaning_day: 0,
    };
    renderOrders();
    await screen.findByText("commissioning.orders");

    const line = crateTable().customSave!(
      { crate_type: "ct-euro", amount: 3 },
      { key: -1 },
    );
    expect(line).toMatchObject({ harvesting_day: 1, packing_day: 3, cleaning_day: 0 });
    expect(line!.washing_day).toBeUndefined();
  });

  it("reads the order again after a crate line is deleted, as the order goes with its last line", async () => {
    ordersState.activeTab = "crates";
    ordersState.dataCrates = [SMALL_CRATES_AT_125];
    renderOrders();
    await screen.findByText("commissioning.orders");

    expect(crateTable().onDeleteSuccess).toBe(ordersState.fetchData);
  });

  it("spins only the crate table while only the crate list is read again", async () => {
    ordersState.cratesLoading = true;
    ordersState.activeTab = "articles";
    const articlesTab = renderOrders();
    await screen.findByText("commissioning.orders");
    // A spinner over the order lines would catch the click on the next line.
    expect(tables.orderLines).toMatchObject({ loading: false });
    articlesTab.unmount();

    ordersState.activeTab = "crates";
    renderOrders();
    await screen.findByText("commissioning.orders");
    expect(crateTable().loading).toBe(true);
  });
});

describe("Orders sum row", () => {
  const summedColumns = (table: unknown) =>
    (table as EditableTableProps).summaryRows?.map((row) => row.columns);

  it.each(["offers", "articles"])(
    "sums only the net amounts on the %s tab, whose lines mix units",
    async (tab) => {
      ordersState.filteredDataOffers = [{ id: "offer-1", key: "offer-1" }];
      ordersState.activeTab = tab;
      renderOrders();
      await screen.findByText("commissioning.orders");

      expect(summedColumns(tables.orderLines)).toEqual([["line_netto"]]);
    },
  );

  it("sums the crates and their net amounts on the crates tab", async () => {
    ordersState.activeTab = "crates";
    renderOrders();
    await screen.findByText("commissioning.orders");

    expect(summedColumns(crateTable())).toEqual([["amount", "line_netto"]]);
  });
});

describe("Orders load failure", () => {
  const NO_OFFERS_HINT = "commissioning.no_released_offers_for_reseller";

  it("says that no offers are released when the load found none", async () => {
    renderOrders();
    await screen.findByText("commissioning.orders");

    expect(screen.getByText(NO_OFFERS_HINT)).toBeInTheDocument();
    expect(screen.queryByText("table.load_failed_title")).not.toBeInTheDocument();
  });

  it("shows the retry banner for a failed load, not the no-offers hint", async () => {
    ordersState.loadFailed = true;
    renderOrders();
    await screen.findByText("commissioning.orders");

    expect(screen.getByText("table.load_failed_title")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "table.retry" })).toBeInTheDocument();
    expect(screen.queryByText(NO_OFFERS_HINT)).not.toBeInTheDocument();
  });
});

describe("Orders empties hints", () => {
  // The offers tab shows its table, and the hint above it, once there are offers.
  beforeEach(() => {
    ordersState.filteredDataOffers = [{ id: "offer-1", key: "offer-1" }];
  });

  it.each(["offers", "articles"])(
    "says on the %s tab how empties get onto the order",
    async (tab) => {
      ordersState.activeTab = tab;
      renderOrders();
      await screen.findByText("commissioning.orders");

      expect(
        screen.getByText(`commissioning.setting_crates_from_ordered_${tab}`),
      ).toBeInTheDocument();
    },
  );

  it.each(["offers", "articles"])(
    "leaves the hint off the %s tab of a farm without crates on its documents",
    async (tab) => {
      ordersState.cratesOnDocuments = false;
      ordersState.activeTab = tab;
      renderOrders();
      await screen.findByText("commissioning.orders");

      expect(
        screen.queryByText(`commissioning.setting_crates_from_ordered_${tab}`),
      ).not.toBeInTheDocument();
      expect(screen.queryByText(/commissioning.crates_in_orders/)).not.toBeInTheDocument();
    },
  );

  it("keeps the hint where crates already exist this week", async () => {
    ordersState.cratesOnDocuments = false;
    ordersState.dataCrates = [{ id: "ct-small_row-1", crate_type: "ct-small" }];
    ordersState.activeTab = "articles";
    renderOrders();
    await screen.findByText("commissioning.orders");

    expect(
      screen.getByText("commissioning.setting_crates_from_ordered_articles"),
    ).toBeInTheDocument();
  });
});

describe("Orders without the days a new order needs", () => {
  it("adds and edits no line of a new order while one of its days is missing", async () => {
    ordersState.activeTab = "articles";
    ordersState.selectedReseller = "reseller-1";
    ordersState.orderDays = {
      harvesting_day: 1,
      packing_day: 3,
      washing_day: null,
      cleaning_day: 2,
    };
    renderOrders();
    await screen.findByText("commissioning.orders");

    expect(tables.orderLines).toMatchObject({
      permissions: { canModify: false },
    });
  });

  it("lets the office add lines once every day is picked", async () => {
    ordersState.activeTab = "articles";
    ordersState.selectedReseller = "reseller-1";
    ordersState.orderDays = {
      harvesting_day: 1,
      packing_day: 3,
      washing_day: 2,
      cleaning_day: 2,
    };
    renderOrders();
    await screen.findByText("commissioning.orders");

    expect(tables.orderLines).toMatchObject({
      permissions: { canModify: true },
    });
  });

  it("keeps the day selectors open and asks for a missing day on an order without goods", async () => {
    ordersState.activeTab = "articles";
    ordersState.selectedReseller = "reseller-1";
    ordersState.orderId = "order-1";
    renderOrders();
    await screen.findByText("commissioning.orders");

    expect(screen.getByTestId("order-day-selectors")).toHaveTextContent("open");
    expect(tables.orderLines).toMatchObject({
      permissions: { canModify: false },
    });
  });

  it("locks the day selectors of an order whose days are fixed and lets its empty days be", async () => {
    ordersState.activeTab = "articles";
    ordersState.selectedReseller = "reseller-1";
    ordersState.orderId = "order-1";
    ordersState.fixedDaysOrderId = "order-1";
    renderOrders();
    await screen.findByText("commissioning.orders");

    expect(screen.getByTestId("order-day-selectors")).toHaveTextContent("order-1");
    expect(tables.orderLines).toMatchObject({
      permissions: { canModify: true },
    });
  });
});

describe("Orders (render-loop smoke)", () => {
  it("renders without crashing", async () => {
    const client = makeQueryClient();
    render(
      <QueryClientProvider client={client}>
        <Orders />
      </QueryClientProvider>,
    );

    expect(
      await screen.findByText("commissioning.orders"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("week-selector")).toBeInTheDocument();
    expect(screen.getByTestId("order-info-panel")).toBeInTheDocument();
  });

  it("does not re-render in a loop on initial mount (Profiler smoke test)", async () => {
    const profiler = profileRenders();
    const client = makeQueryClient();

    render(
      <QueryClientProvider client={client}>
        {profiler.wrap(<Orders />, "orders")}
      </QueryClientProvider>,
    );

    await screen.findByText("commissioning.orders");
    await flushMicrotasks(50);

    // Healthy mount commits a handful of times (initial + memo settling).
    // A real setState-in-render loop would be in the thousands; 80 is a
    // generous ceiling that still catches the bug.
    expect(profiler.onRender.mock.calls.length).toBeLessThan(80);
  });
});
