/**
 * SubscriptionStatsCards: the tiles above the subscriptions table count from
 * the table's own list query and from the waiting-list query.
 *
 * Boundary mocked: the two generated list hooks and the tenant settings.
 */

import type { ReactNode } from "react";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { CommissioningAbosListParams } from "@shared/api/generated/models";

const state = vi.hoisted(() => ({
  allowsWaitingList: true,
  listed: [] as Record<string, unknown>[],
  waiting: [] as Record<string, unknown>[],
  variations: [{ id: "v1", share_type_name: "Veg", size: "FULL" }],
}));
const abosList = vi.hoisted(() =>
  vi.fn<
    (
      params?: CommissioningAbosListParams,
      options?: { query: { enabled: boolean } },
    ) => { data: Record<string, unknown>[] }
  >(),
);

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/index", async (importOriginal) => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    getSetting: (key: string, defaultValue?: unknown) =>
      key === "allows_waiting_list_for_subscriptions"
        ? state.allowsWaitingList
        : defaultValue,
  });
  const sizeOptions = {
    getShareTypeVariationSizeLabel: (size: string, sizeName?: string | null) =>
      sizeName || size || "",
  };
  return {
    ...(await importOriginal<Record<string, unknown>>()),
    useTenant: () => tenant,
    useShareTypeVariationSizeOptions: () => sizeOptions,
  };
});

vi.mock(
  "@shared/api/generated/commissioning/commissioning",
  async (importOriginal) => ({
    ...(await importOriginal<
      typeof import("@shared/api/generated/commissioning/commissioning")
    >()),
    useCommissioningAbosList: abosList,
    useCommissioningShareTypeVariationsList: () => ({ data: state.variations }),
  }),
);

import SubscriptionStatsCards from "../SubscriptionStatsCards";

/** The tile's total: the first text of its value cell, above the split by size. */
function tileTotal(labelKey: string) {
  return screen.getByText(labelKey).nextElementSibling?.firstChild?.textContent;
}

function requestedParams() {
  return abosList.mock.calls.map(([params]) => params);
}

beforeEach(() => {
  state.allowsWaitingList = true;
  state.listed = [];
  state.waiting = [];
  abosList.mockReset();
  abosList.mockImplementation((params) => ({
    data: params?.on_waiting_list ? state.waiting : state.listed,
  }));
});

describe("SubscriptionStatsCards", () => {
  it("reads the table's query and the waiting list, never the unfiltered table", () => {
    render(<SubscriptionStatsCards />);

    expect(requestedParams()).toContainEqual({
      on_waiting_list: false,
      waiting_list_offer_declined_or_expired: false,
    });
    expect(requestedParams()).toContainEqual({ on_waiting_list: true });
    expect(requestedParams()).not.toContainEqual({});
  });

  it("counts active from the listed rows and waiting from the waiting rows", () => {
    state.listed = [
      {
        id: "sub-1",
        share_type_variation: "v1",
        quantity: 2,
        admin_confirmed: true,
        on_waiting_list: false,
        valid_from: "2020-01-06",
        valid_until: null,
      },
    ];
    state.waiting = [
      {
        id: "sub-2",
        share_type_variation: "v1",
        quantity: 1,
        admin_confirmed: false,
        on_waiting_list: true,
      },
    ];

    render(<SubscriptionStatsCards />);

    expect(tileTotal("statistics.kpi_active_subscriptions")).toBe("2");
    expect(tileTotal("statistics.kpi_future_subscriptions")).toBe("0");
    expect(tileTotal("statistics.kpi_waiting_list")).toBe("1");
  });

  it("does not fetch the waiting list while the tenant has it off", () => {
    state.allowsWaitingList = false;

    render(<SubscriptionStatsCards />);

    expect(abosList).toHaveBeenCalledWith(
      { on_waiting_list: true },
      { query: { enabled: false } },
    );
    expect(screen.queryByText("statistics.kpi_waiting_list")).toBeNull();
  });
});
