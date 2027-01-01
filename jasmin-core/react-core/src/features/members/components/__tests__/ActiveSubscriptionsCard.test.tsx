// ActiveSubscriptionsCard sorts a member's subscriptions into active /
// coming / pending (not-yet-confirmed) / past, tags each row with its state,
// and shows an empty state when there are none. These tests lock that
// bucketing + the empty-state.

import React from "react";
import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import type { Subscription } from "@shared/api/generated/models";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (k: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : k,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/index", () => ({
  useDateFormat: () => ({ formatDate: (d: unknown) => String(d) }),
  useCurrency: () => ({ currencySymbol: "€" }),
}));

vi.mock("@shared/ui", async () => ({
  StatusTag: (
    await vi.importActual<typeof import("@shared/ui/StatusTag")>(
      "@shared/ui/StatusTag",
    )
  ).default,
  EmptyHint: ({ children }: { children?: React.ReactNode }) => (
    <div>{children}</div>
  ),
  LoadingState: () => <div>loading</div>,
  LoadFailedAlert: ({ onRetry }: { onRetry: () => void }) => (
    <button type="button" onClick={onRetry}>
      retry
    </button>
  ),
}));

vi.mock("../../modals/PastSubscriptionsModal", () => ({ default: () => null }));
vi.mock("../../modals/SubscriptionDetailModal", () => ({ default: () => null }));

import type { LoadState } from "../../utils/loadState";
import ActiveSubscriptionsCard from "../ActiveSubscriptionsCard";

function renderCard(
  subscriptions: Subscription[],
  loadState: LoadState = "loaded",
  onRetry = vi.fn(),
) {
  render(
    <ActiveSubscriptionsCard
      subscriptions={subscriptions}
      loadState={loadState}
      onRetry={onRetry}
    />,
  );
}

const sub = (over: Partial<Subscription>): Subscription =>
  ({
    id: "x",
    admin_confirmed: true,
    valid_from: "2020-01-01",
    valid_until: null,
    quantity: 1,
    share_type_name: "Share",
    share_type_variation_size: "M",
    ...over,
  }) as unknown as Subscription;

describe("ActiveSubscriptionsCard", () => {
  it("shows the empty state when the member has no subscriptions", () => {
    renderCard([]);
    expect(
      screen.getByText("members.no_active_subscriptions"),
    ).toBeInTheDocument();
  });

  it("doesn't say there are none while they are loading", () => {
    renderCard([], "loading");

    expect(screen.getByText("loading")).toBeInTheDocument();
    expect(
      screen.queryByText("members.no_active_subscriptions"),
    ).not.toBeInTheDocument();
  });

  it("offers to try again, and doesn't say there are none, after a failed load", () => {
    const onRetry = vi.fn();
    renderCard([], "failed", onRetry);

    expect(
      screen.queryByText("members.no_active_subscriptions"),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "retry" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("tags active and coming subscriptions and keeps past ones behind a link", () => {
    renderCard([
      sub({
        id: "a",
        valid_from: "2020-01-01",
        share_type_name: "HarvestShare",
      }),
      sub({
        id: "c",
        valid_from: "2099-01-01",
        share_type_name: "EggShare",
      }),
      sub({
        id: "p",
        valid_from: "2019-01-01",
        valid_until: "2019-12-31",
        share_type_name: "OldShare",
      }),
    ]);

    expect(
      screen.getByText("members.subscription_status.active"),
    ).toBeInTheDocument();
    expect(screen.getByText(/HarvestShare/)).toBeInTheDocument();
    expect(
      screen.getByText("members.subscription_status.starts"),
    ).toBeInTheDocument();
    expect(screen.getByText(/EggShare/)).toBeInTheDocument();
    // The past one is behind the "show past" link, not inline.
    expect(
      screen.getByText("members.show_past_subscriptions"),
    ).toBeInTheDocument();
    expect(screen.queryByText(/OldShare/)).not.toBeInTheDocument();
    expect(
      screen.queryByText("members.no_active_subscriptions"),
    ).not.toBeInTheDocument();
  });

  it("tags an unconfirmed, not-yet-past subscription as awaiting confirmation", () => {
    renderCard([
      sub({
        id: "u",
        admin_confirmed: false,
        valid_from: "2020-01-01",
        share_type_name: "PendingShare",
      }),
    ]);
    expect(
      screen.getByText("members.subscription_status.awaiting_confirmation"),
    ).toBeInTheDocument();
    expect(screen.getByText(/PendingShare/)).toBeInTheDocument();
  });

  it("tags a waiting-list subscription as on the waiting list", () => {
    renderCard([
      sub({
        id: "w",
        admin_confirmed: false,
        on_waiting_list: true,
        share_type_name: "WaitingShare",
      }),
    ]);
    expect(screen.getByText("members.on_waiting_list")).toBeInTheDocument();
    // What happens next is on the page itself, not behind a hover.
    expect(screen.getByText("members.waiting_list_tooltip")).toBeInTheDocument();
    expect(
      screen.queryByText("members.subscription_status.awaiting_confirmation"),
    ).not.toBeInTheDocument();
  });

  it("omits a rejected subscription", () => {
    renderCard([
      sub({
        id: "r",
        admin_confirmed: false,
        admin_rejected_at: "2020-02-01",
        valid_from: "2020-01-01",
        share_type_name: "RejectedShare",
      }),
    ]);
    expect(screen.queryByText(/RejectedShare/)).not.toBeInTheDocument();
    expect(
      screen.getByText("members.no_active_subscriptions"),
    ).toBeInTheDocument();
  });

  it("shows the jokers taken only where the subscription has jokers", () => {
    renderCard([
      sub({
        id: "j",
        share_type_name: "JokerShare",
        amount_of_jokers: 4,
        jokers_taken: 2,
      }),
      sub({ id: "n", share_type_name: "NoJokerShare", amount_of_jokers: 0 }),
    ]);
    expect(screen.getAllByText("members.jokers_taken")).toHaveLength(1);
  });

  it("names a subscription's size by its name where it has one, by its size otherwise", () => {
    renderCard([
      sub({ id: "n", share_type_name: "Veg", share_type_variation_size_name: "Family box" }),
      sub({ id: "u", share_type_name: "Fruit", share_type_variation_size_name: "" }),
    ]);
    expect(screen.getByText("Veg Family box")).toBeInTheDocument();
    expect(screen.getByText("Fruit commissioning.M")).toBeInTheDocument();
  });

  it("marks a trial subscription as such", () => {
    renderCard([
      sub({ id: "t", share_type_name: "TrialShare", is_trial: true }),
      sub({ id: "f", share_type_name: "FullShare", is_trial: false }),
    ]);
    expect(screen.getAllByText(/members\.trial_subscription/)).toHaveLength(1);
    expect(
      screen.getByText(/TrialShare/).closest(".subscription-row"),
    ).toHaveTextContent("members.trial_subscription");
  });
});
