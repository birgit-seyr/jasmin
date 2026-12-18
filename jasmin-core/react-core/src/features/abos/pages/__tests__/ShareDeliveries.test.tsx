/**
 * ShareDeliveries: the station picker's capacity comes from one station-day
 * window covering the selected year, so a 53-week year must ask for 53 weeks.
 * The generated client, the data hooks and the selectors are the mocking
 * boundary.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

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

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  getCommissioningShareDeliveryOverviewListQueryKey: (params?: unknown) => [
    "share-delivery-overview",
    params,
  ],
  useCommissioningShareDeliveryOverviewList: () => ({
    data: [],
    isFetching: false,
  }),
  commissioningShareDeliveryOverviewCreate: vi.fn(),
  commissioningShareDeliveryOverviewPartialUpdate: vi.fn(),
  commissioningShareDeliveryOverviewDestroy: vi.fn(),
}));

vi.mock("@shared/selectors", () => ({
  WeekSelector: ({ setSelectedYear }: { setSelectedYear: (year: number) => void }) => (
    <button type="button" onClick={() => setSelectedYear(2027)}>
      pick 2027
    </button>
  ),
  MemberSelector: () => null,
}));

vi.mock("@features/commissioning/selectors", () => ({
  DeliveryStationSelector: () => null,
}));

import ShareDeliveries from "../ShareDeliveries";

function renderPage() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ShareDeliveries />
    </QueryClientProvider>,
  );
}

describe("ShareDeliveries", () => {
  beforeEach(() => {
    stationDayParams.length = 0;
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 5, 15, 12));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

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
});
