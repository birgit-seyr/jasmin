/**
 * WaitingListSubscriptions: the queue of waiting-list entries, and below it the drafts
 * whose offer the member declined or let expire. Rendered through the real
 * EditableTable; the generated commissioning client, the data hooks and the
 * page's modals are the mocking boundary.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { flushMicrotasks, profileRenders } from "@/test/profileRenders";
import type { CommissioningAbosListParams } from "@shared/api/generated/models";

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
  const tenant = makeUseTenantMock();
  return { useTenant: () => tenant };
});

vi.mock("@shared/contexts/AuthContext", () => ({
  useAuth: () => ({ user: { id: "user-office", roles: ["office"] } }),
}));

vi.mock("@shared/contexts/ModalContext", () => ({
  useModal: () => ({ isModalMode: false }),
}));

vi.mock("@hooks/index", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@hooks/index")>()),
  useMembers: () => ({ members: [] }),
  useShareTypes: () => ({ shareTypes: [], ...LOADED, refetch: refetch.shareTypes }),
  useAllShareTypeVariations: () => ({
    shareTypeVariations: rows.variations,
    ...LOADED,
    refetch: refetch.variations,
  }),
  useDeliveryStationDays: () => ({
    deliveryStationDays: [],
    loading: false,
    error: rows.stationDaysError,
    refetch: refetch.stationDays,
  }),
}));

const { LOADED, refetch } = vi.hoisted(() => ({
  LOADED: { loading: false, error: null },
  refetch: { shareTypes: vi.fn(), variations: vi.fn(), stationDays: vi.fn() },
}));

const rows = vi.hoisted(() => ({
  queued: [] as Record<string, unknown>[],
  declinedOrExpired: [] as Record<string, unknown>[],
  declinedOrExpiredFailed: false,
  variations: [] as Record<string, unknown>[],
  stationDaysError: null as Error | null,
  params: [] as unknown[],
}));
const { offerSpot } = vi.hoisted(() => ({ offerSpot: vi.fn() }));
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  getCommissioningAbosListQueryKey: (params?: unknown) => ["abos", params],
  getCommissioningDeliveryStationsDaysListQueryKey: () => ["station-days"],
  getCommissioningShareTypeVariationsListQueryKey: () => ["variations"],
  useCommissioningAbosList: (params: CommissioningAbosListParams) => {
    rows.params.push(params);
    return {
      data: params.on_waiting_list ? rows.queued : rows.declinedOrExpired,
      isLoading: false,
      isError: !params.on_waiting_list && rows.declinedOrExpiredFailed,
    };
  },
  useCommissioningAbosOfferSpotCreate: () => ({
    mutate: offerSpot,
    isPending: false,
  }),
  commissioningAbosDestroy: vi.fn(),
}));

vi.mock("@features/abos/hooks/columns/useSharedSubscriptionColumns", () => ({
  useSharedSubscriptionColumns: () => ({
    memberColumn: {
      title: "member",
      dataIndex: "member_string",
      key: "member",
      readOnly: true,
    },
    shareTypeVariationColumn: {
      title: "size",
      dataIndex: "share_type_variation",
      key: "share_type_variation",
      readOnly: true,
    },
    quantityColumn: {
      title: "quantity",
      dataIndex: "quantity",
      key: "quantity",
      readOnly: true,
    },
    deliveryStationDayColumn: {
      title: "station day",
      dataIndex: "default_delivery_station_day",
      key: "default_delivery_station_day",
      readOnly: true,
    },
  }),
}));

vi.mock("@features/abos/components/CapacityOverview", () => ({
  CapacityOverview: (props: { loadFailed: boolean; onRetry: () => void }) =>
    props.loadFailed ? (
      <button onClick={props.onRetry}>load capacities again</button>
    ) : null,
}));
vi.mock("@features/abos/modals/OfferSpotModal", () => ({
  OfferSpotModal: ({
    record,
    onConfirm,
  }: {
    record: { id?: string } | null;
    onConfirm: (price: number | null) => void;
  }) =>
    record ? (
      <button onClick={() => onConfirm(12)}>send offer</button>
    ) : null,
}));

import WaitingListSubscriptions from "../WaitingListSubscriptions";

const entry = (over: Record<string, unknown>) => ({
  id: "x",
  member_string: "Member",
  created_at: "2026-11-02",
  valid_from: "2027-01-04",
  valid_until: "2027-12-26",
  quantity: 3,
  on_waiting_list: true,
  waiting_list_status: "pending",
  admin_confirmed: false,
  ...over,
});

function renderPage(
  wrap: (node: React.ReactNode) => React.ReactNode = (node) => node,
) {
  const queryClient = new QueryClient();
  render(
    wrap(
      <QueryClientProvider client={queryClient}>
        <WaitingListSubscriptions />
      </QueryClientProvider>,
    ),
  );
  return queryClient;
}

const expiredEntry = (over: Record<string, unknown> = {}) =>
  entry({
    id: "e",
    member_string: "Expired",
    on_waiting_list: false,
    waiting_list_status: "expired",
    waiting_list_position: 2,
    ...over,
  });

// The page reads whether an entry's term is over.
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 10, 16, 12));
  rows.queued = [];
  rows.declinedOrExpired = [];
  rows.declinedOrExpiredFailed = false;
  rows.variations = [];
  rows.stationDaysError = null;
  Object.values(refetch).forEach((spy) => spy.mockClear());
  offerSpot.mockClear();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("WaitingListSubscriptions", () => {
  it("does not re-render in a loop on mount", async () => {
    rows.queued = [
      entry({ id: "q1", member_string: "Queued first", waiting_list_position: 4 }),
    ];
    rows.declinedOrExpired = [];
    const profiler = profileRenders();

    renderPage((node) => profiler.wrap(node));
    await screen.findByText("Queued first");
    await flushMicrotasks();

    expect(profiler.onRender).toHaveBeenCalled();
    expect(profiler.onRender.mock.calls.length).toBeLessThan(80);
  });

  it("lists the declined and expired offers below the queue, without a position", () => {
    // The declined and expired offers held lower positions than the entries
    // still queued.
    rows.queued = [
      entry({ id: "q2", member_string: "Queued second", waiting_list_position: 5 }),
      entry({ id: "q1", member_string: "Queued first", waiting_list_position: 4 }),
    ];
    rows.declinedOrExpired = [
      entry({
        id: "d",
        member_string: "Declined",
        on_waiting_list: false,
        waiting_list_status: "declined",
        waiting_list_position: 1,
      }),
      entry({
        id: "e",
        member_string: "Expired",
        on_waiting_list: false,
        waiting_list_status: "expired",
        waiting_list_position: 2,
      }),
    ];
    renderPage();

    expect(rows.params).toContainEqual({ on_waiting_list: true });
    expect(rows.params).toContainEqual({
      waiting_list_offer_declined_or_expired: true,
    });

    const members = screen
      .getAllByText(/^(Queued first|Queued second|Declined|Expired)$/)
      .map((cell) => cell.textContent);
    expect(members.slice(0, 2)).toEqual(["Queued first", "Queued second"]);
    expect(members.slice(2).sort()).toEqual(["Declined", "Expired"]);

    const declinedRow = screen.getByText("Declined").closest("tr")!;
    expect(declinedRow).toHaveTextContent("abos.offer_declined");
    // The position it held in the queue is not shown.
    expect(within(declinedRow).queryByText("1")).not.toBeInTheDocument();
    expect(screen.getByText("Expired").closest("tr")).toHaveTextContent(
      "abos.offer_expired",
    );
  });

  it("has no checkboxes in front of the rows", () => {
    rows.queued = [entry({ id: "q1", member_string: "Queued first" })];
    renderPage();

    expect(screen.getByText("Queued first")).toBeInTheDocument();
    expect(document.querySelector(".ant-table-selection-column")).toBeNull();
  });

  it("says when one of its two lists failed to load, and loads both again", async () => {
    rows.queued = [entry({ id: "q1", member_string: "Queued first" })];
    rows.declinedOrExpiredFailed = true;
    const invalidate = vi.spyOn(renderPage(), "invalidateQueries");

    expect(screen.getByText("Queued first")).toBeInTheDocument();
    expect(screen.getByText("table.load_failed_title")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "table.retry" }));

    expect(invalidate).toHaveBeenCalledWith({
      queryKey: ["abos", { on_waiting_list: true }],
    });
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: ["abos", { waiting_list_offer_declined_or_expired: true }],
    });
  });

  it("loads only the capacities that failed again", async () => {
    rows.stationDaysError = new Error("offline");
    renderPage();

    await userEvent.click(
      screen.getByRole("button", { name: "load capacities again" }),
    );

    expect(refetch.stationDays).toHaveBeenCalledTimes(1);
    expect(refetch.shareTypes).not.toHaveBeenCalled();
    expect(refetch.variations).not.toHaveBeenCalled();
  });

  it("offers an expired entry again, a declined one not", async () => {
    rows.declinedOrExpired = [
      entry({
        id: "d",
        member_string: "Declined",
        on_waiting_list: false,
        waiting_list_status: "declined",
        waiting_list_position: 1,
      }),
      expiredEntry(),
    ];
    renderPage();

    const declinedRow = screen.getByText("Declined").closest("tr")!;
    expect(
      within(declinedRow).queryByRole("button", { name: "abos.offer_again" }),
    ).not.toBeInTheDocument();

    const expiredRow = screen.getByText("Expired").closest("tr")!;
    expect(expiredRow).toHaveTextContent("abos.offer_expired");
    await userEvent.click(
      within(expiredRow).getByRole("button", { name: "abos.offer_again" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "send offer" }));

    expect(offerSpot.mock.calls[0]![0]).toEqual({
      id: "e",
      data: { price_per_delivery: "12" },
    });
  });

  it.each([
    {
      why: "its size is full",
      over: { share_type_variation: "v1", quantity: 1 },
      reason: "abos.availability_variation_full",
    },
    {
      why: "its term is over",
      over: { valid_from: "2025-11-17", valid_until: "2026-11-15" },
      reason: "abos.availability_term_over",
    },
    {
      why: "it was rejected",
      over: { admin_rejected_at: "2026-11-10T10:00:00Z" },
      reason: null,
    },
    {
      why: "it was cancelled",
      over: { cancelled_at: "2026-11-10T10:00:00Z" },
      reason: null,
    },
  ])("does not offer an expired entry again when $why", ({ over, reason }) => {
    rows.variations = [
      {
        value: "v1",
        label: "M",
        capacity: 1,
        capacity_by_week: { "2027-1": { occupied: 1, free: 0 } },
      },
    ];
    rows.declinedOrExpired = [expiredEntry(over)];
    renderPage();

    const row = screen.getByText("Expired").closest("tr")!;
    expect(row).toHaveTextContent("abos.offer_expired");
    if (reason) expect(row).toHaveTextContent(reason);
    expect(
      within(row).queryByRole("button", { name: "abos.offer_again" }),
    ).not.toBeInTheDocument();
  });

  it("says what deleting a queued renewal means", async () => {
    rows.queued = [entry({ id: "q1", previous_subscription: "s-1" })];
    rows.declinedOrExpired = [];
    renderPage();

    await userEvent.click(
      await screen.findByRole("button", { name: "table.delete" }),
    );

    expect(
      await screen.findByText("abos.renewal_delete_confirm"),
    ).toBeInTheDocument();
  });
});
