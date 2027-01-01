/**
 * At a glance shows what the member gets, where they pick it up, when the
 * next packed delivery comes and what they pay next — and a plain line in
 * each tile when there is none.
 */
import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import dayjs from "dayjs";
import type { ShareDelivery, Subscription } from "@shared/api/generated/models";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/index", () => ({
  useDateFormat: () => ({
    formatDate: (v: unknown) =>
      v ? dayjs(v as dayjs.ConfigType).format("DD.MM.YYYY") : null,
  }),
  useCurrency: () => ({ formatCurrency: (n: number) => `${n.toFixed(2)} €` }),
  useShareTypeVariationSizeOptions: () => ({
    getShareTypeVariationSizeLabel: (size: string, sizeName?: string | null) =>
      sizeName || size,
  }),
}));

const api = vi.hoisted(() => ({
  stationDays: [] as unknown,
  charges: [] as unknown,
  failed: false,
}));
vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningDeliveryStationsDaysList: () => ({
    data: api.stationDays,
    isError: api.failed,
  }),
}));
vi.mock(
  "@shared/api/generated/payments-—-charge-schedule/payments-—-charge-schedule",
  () => ({
    usePaymentsChargeSchedulesList: () => ({
      data: api.charges,
      isError: api.failed,
    }),
  }),
);
vi.mock("../../modals/DeliveryStationMemberModal", () => ({
  default: () => null,
}));

import type { LoadState } from "../../utils/loadState";
import MemberAtAGlance from "../MemberAtAGlance";

const subscription = (over: Partial<Subscription>): Subscription =>
  ({
    id: "s",
    admin_confirmed: true,
    valid_from: "2020-01-06",
    valid_until: "2099-04-04",
    quantity: 1,
    share_type_name: "Veg",
    share_type_variation_size: "L",
    ...over,
  }) as unknown as Subscription;

const delivery = (over: Partial<ShareDelivery>): ShareDelivery =>
  ({
    id: "d",
    year: 2099,
    delivery_week: 10,
    delivery_day_number: 2,
    requires_optin: false,
    joker_taken: false,
    donation_joker_taken: false,
    ...over,
  }) as unknown as ShareDelivery;

function renderGlance(
  subscriptions: Subscription[],
  deliveries: ShareDelivery[],
  loadStates: { subscriptions?: LoadState; deliveries?: LoadState } = {},
) {
  render(
    <MemberAtAGlance
      memberId="m1"
      subscriptions={subscriptions}
      subscriptionsLoadState={loadStates.subscriptions ?? "loaded"}
      deliveries={deliveries}
      deliveriesLoadState={loadStates.deliveries ?? "loaded"}
      currentYear={2099}
      currentWeek={9}
    />,
  );
}

beforeEach(() => {
  api.stationDays = [];
  api.charges = [];
  api.failed = false;
});

const NONE_TEXTS = [
  "members.no_active_subscriptions",
  "members.no_delivery_stations",
  "members.at_a_glance.no_delivery",
  "members.no_payment_due",
];

describe("MemberAtAGlance", () => {
  it("shows the running subscription, the pickup, the next delivery and the next payment", () => {
    api.stationDays = [
      {
        id: "sd",
        delivery_station: "st",
        delivery_station_short_name: "Church lane",
        delivery_day_number: 2,
        valid_from: "2020-01-06",
        valid_until: null,
      },
    ];
    api.charges = [
      { due_date: "2099-03-01", expected_amount: "68.00", status: "PLANNED" },
      { due_date: "2099-03-01", expected_amount: "9.00", status: "WAIVED" },
      { due_date: "2099-04-01", expected_amount: "68.00", status: "PLANNED" },
    ];
    renderGlance(
      [subscription({ quantity: 2 })],
      [
        // Under a joker: not the next delivery.
        delivery({ id: "joker", delivery_week: 10, joker_taken: true }),
        delivery({ id: "next", delivery_week: 11 }),
      ],
    );

    expect(screen.getByText("Veg L · 2×")).toBeInTheDocument();
    expect(screen.getByText("members.until_date")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Church lane/ }),
    ).toBeInTheDocument();
    // Week 11 of 2099 is not next week (10), so only the week is named.
    expect(screen.getByText(/^commissioning\.KW 11$/)).toBeInTheDocument();
    expect(screen.getByText("68.00 €")).toBeInTheDocument();
  });

  it("names a subscription's size by its name where it has one", () => {
    renderGlance(
      [
        subscription({ id: "named", share_type_variation_size_name: "Family box" }),
        subscription({ id: "unnamed", share_type_name: "Fruit", share_type_variation_size_name: "" }),
      ],
      [],
    );
    expect(screen.getByText("Veg Family box")).toBeInTheDocument();
    expect(screen.getByText("Fruit L")).toBeInTheDocument();
  });

  it("names next week for a delivery in the week after this one", () => {
    renderGlance([], [delivery({ delivery_week: 10 })]);
    expect(
      screen.getByText(
        "commissioning.KW 10 · members.at_a_glance.next_week",
      ),
    ).toBeInTheDocument();
  });

  it("says when a subscription is still to start", () => {
    renderGlance(
      [subscription({ valid_from: "2099-01-05", valid_until: null })],
      [],
    );
    expect(screen.getByText("members.from_date")).toBeInTheDocument();
    expect(screen.queryByText("members.until_date")).not.toBeInTheDocument();
  });

  it("says plainly when there is no subscription, station, delivery or payment", () => {
    renderGlance([], []);
    for (const none of NONE_TEXTS) {
      expect(screen.getByText(none)).toBeInTheDocument();
    }
  });

  it.each([
    ["is loading", "loading", "common.loading"],
    ["couldn't be loaded", "failed", "table.load_failed_title"],
  ] as const)("says in every tile that it %s instead of that there is none", (_case, state, text) => {
    api.stationDays = undefined;
    api.charges = undefined;
    api.failed = state === "failed";
    renderGlance([], [], { subscriptions: state, deliveries: state });

    expect(screen.getAllByText(text)).toHaveLength(4);
    for (const none of NONE_TEXTS) {
      expect(screen.queryByText(none)).not.toBeInTheDocument();
    }
  });

  it("names no next delivery while an earlier one may be missing", () => {
    renderGlance([], [delivery({ delivery_week: 10 })], { deliveries: "failed" });

    expect(screen.getByText("table.load_failed_title")).toBeInTheDocument();
    expect(screen.queryByText(/commissioning\.KW 10/)).not.toBeInTheDocument();
  });
});
