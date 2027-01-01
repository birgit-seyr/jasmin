/**
 * ShareDeliveries: the list is asked for the selected week, and every row
 * brings its subscription's joker counts for the orange mark. The station
 * picker's capacity comes from one station-day window covering the selected
 * year, so a 53-week year must ask for 53 weeks.
 * The generated client, the data hooks and the selectors are the mocking
 * boundary.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { flushMicrotasks, profileRenders } from "@/test/profileRenders";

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

const stationDayParams = vi.hoisted(() => [] as Record<string, unknown>[]);
vi.mock("@hooks/index", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@hooks/index")>()),
  useDeliveryStationDays: (params: Record<string, unknown>) => {
    stationDayParams.push(params);
    return { deliveryStationDays: [] };
  },
}));

const listCalls = vi.hoisted(() => [] as unknown[]);
const listState = vi.hoisted(() => ({ isError: false, refetch: vi.fn() }));
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  getCommissioningShareDeliveryOverviewListQueryKey: (params?: unknown) => [
    "share-delivery-overview",
    params,
  ],
  getCommissioningDeliveryStationsDaysListQueryKey: () => ["station-days"],
  getCommissioningShareTypeVariationsListQueryKey: () => ["variations"],
  useCommissioningShareDeliveryOverviewList: (params: unknown) => {
    listCalls.push(params);
    return { data: [], isFetching: false, ...listState };
  },
  commissioningShareDeliveryOverviewCreate: vi.fn(),
  commissioningShareDeliveryOverviewPartialUpdate: vi.fn(),
  commissioningShareDeliveryOverviewDestroy: vi.fn(),
}));

vi.mock("@shared/selectors", () => ({
  WeekSelector: ({
    setSelectedYear,
    setSelectedWeek,
  }: {
    setSelectedYear: (year: number) => void;
    setSelectedWeek: (week: number | null) => void;
  }) => (
    <>
      <button type="button" onClick={() => setSelectedYear(2027)}>
        pick 2027
      </button>
      <button type="button" onClick={() => setSelectedWeek(null)}>
        all weeks
      </button>
    </>
  ),
  MemberSelector: ({
    setSelectedMember,
    include_null_option,
  }: {
    setSelectedMember: (member: string | null) => void;
    include_null_option?: boolean;
  }) => (
    <>
      <button type="button" onClick={() => setSelectedMember("m-1")}>
        pick member
      </button>
      {include_null_option && (
        <button type="button" onClick={() => setSelectedMember(null)}>
          all members
        </button>
      )}
    </>
  ),
}));

vi.mock("@features/commissioning/selectors", () => ({
  DeliveryStationSelector: () => null,
}));

const table = vi.hoisted(() => ({
  columns: [] as {
    key?: string;
    render?: (value: unknown, record: Record<string, unknown>) => React.ReactNode;
  }[],
  onSaveSuccess: undefined as
    | ((
        saved: Record<string, unknown> & { key: string; id: string },
        action: "create" | "update",
      ) => void)
    | undefined,
  onDeleteSuccess: undefined as (() => void) | undefined,
  loadError: undefined as boolean | undefined,
  onRetry: undefined as (() => void) | undefined,
}));
vi.mock("@shared/tables", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@shared/tables")>()),
  EditableTable: (props: typeof table) => {
    table.columns = props.columns;
    table.onSaveSuccess = props.onSaveSuccess;
    table.onDeleteSuccess = props.onDeleteSuccess;
    table.loadError = props.loadError;
    table.onRetry = props.onRetry;
    return null;
  },
}));

import ShareDeliveries from "../ShareDeliveries";

function renderPage(
  wrap: (node: React.ReactNode) => React.ReactNode = (node) => node,
) {
  const queryClient = new QueryClient();
  render(
    wrap(
      <QueryClientProvider client={queryClient}>
        <ShareDeliveries />
      </QueryClientProvider>,
    ),
  );
  return queryClient;
}

describe("ShareDeliveries", () => {
  beforeEach(() => {
    stationDayParams.length = 0;
    listCalls.length = 0;
    listState.isError = false;
    listState.refetch.mockReset();
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 5, 15, 12));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("does not re-render in a loop on mount", async () => {
    const profiler = profileRenders();

    renderPage((node) => profiler.wrap(node));
    await screen.findByRole("button", { name: "pick 2027" });
    await flushMicrotasks();

    expect(profiler.onRender).toHaveBeenCalled();
    expect(profiler.onRender.mock.calls.length).toBeLessThan(80);
  });

  it("opens on the current week and asks the server for it", () => {
    renderPage();

    expect(listCalls.at(-1)).toEqual({ year: 2026, delivery_week: 25 });
  });

  it("asks for the whole year once all weeks is picked", () => {
    renderPage();

    fireEvent.click(screen.getByRole("button", { name: "all weeks" }));

    expect(listCalls.at(-1)).toEqual({ year: 2026 });
  });

  it("goes back from one member to all of them", () => {
    renderPage();

    fireEvent.click(screen.getByRole("button", { name: "pick member" }));
    expect(listCalls.at(-1)).toEqual({
      year: 2026,
      delivery_week: 25,
      member: "m-1",
    });

    fireEvent.click(screen.getByRole("button", { name: "all members" }));
    expect(listCalls.at(-1)).toEqual({ year: 2026, delivery_week: 25 });
  });

  it("tells the table about a failed load and loads again on retry", () => {
    listState.isError = true;
    renderPage();

    expect(table.loadError).toBe(true);
    table.onRetry!();
    expect(listState.refetch).toHaveBeenCalledOnce();
  });

  it("writes an edited delivery's joker counts onto its subscription's other rows", () => {
    const queryClient = renderPage();
    const key = ["share-delivery-overview", { year: 2026, delivery_week: 25 }];
    queryClient.setQueryData(key, [
      { id: "d-1", subscription: "s-1", joker_taken: false, jokers_taken: 1 },
      { id: "d-2", subscription: "s-1", joker_taken: true, jokers_taken: 1 },
      { id: "d-3", subscription: "s-2", joker_taken: false, jokers_taken: 0 },
    ]);

    table.onSaveSuccess!(
      {
        key: "d-1",
        id: "d-1",
        subscription: "s-1",
        joker_taken: true,
        jokers_taken: 2,
        donation_jokers_taken: 0,
      },
      "update",
    );

    expect(queryClient.getQueryData(key)).toEqual([
      expect.objectContaining({ id: "d-1", joker_taken: true, jokers_taken: 2 }),
      expect.objectContaining({ id: "d-2", jokers_taken: 2 }),
      expect.objectContaining({ id: "d-3", jokers_taken: 0 }),
    ]);
  });

  it.each([
    [3, true],
    [2, false],
  ])(
    "marks a taken joker as over the allowance when the subscription took %i of 2",
    (taken, flagged) => {
      renderPage();
      const column = table.columns.find((c) => c.key === "joker_taken")!;

      const { container } = render(
        <>
          {column.render!(true, {
            key: "d-1",
            id: "d-1",
            subscription: "s-1",
            joker_taken: true,
            jokers_taken: taken,
            amount_of_jokers: 2,
          })}
        </>,
      );

      expect(container.querySelector(".over-limit-checkbox") !== null).toBe(
        flagged,
      );
    },
  );

  it("asks for the capacity of every week of the year, week 53 included", () => {
    renderPage();
    expect(stationDayParams.at(-1)).toEqual({
      year: 2026,
      delivery_week: 1,
      num_weeks: 53,
    });

    fireEvent.click(screen.getByRole("button", { name: "pick 2027" }));
    expect(stationDayParams.at(-1)).toEqual({
      year: 2027,
      delivery_week: 1,
      num_weeks: 52,
    });
  });

  it.each([
    [
      "changed",
      () => table.onSaveSuccess!({ key: "d-1", id: "d-1" }, "update"),
    ],
    ["deleted", () => table.onDeleteSuccess!()],
  ])("refetches the stations' free places after a delivery was %s", (_, act) => {
    const invalidate = vi.spyOn(renderPage(), "invalidateQueries");

    act();

    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["station-days"] });
  });
});
