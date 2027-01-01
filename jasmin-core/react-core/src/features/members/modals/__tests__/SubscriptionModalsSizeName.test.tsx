/**
 * The member's subscription detail and past subscriptions name a size by its
 * name where it has one, and by its translated size otherwise. The detail shows
 * the term up to the day the subscription really ends.
 */
import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import type { Subscription } from "@shared/api/generated/models";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

vi.mock("@hooks/index", async () => {
  const { useShareTypeVariationSizeOptions } = await vi.importActual<
    typeof import("@hooks/useShareTypeVariationSizeOptions")
  >("@hooks/useShareTypeVariationSizeOptions");
  return {
    useDateFormat: () => ({ formatDate: (value: unknown) => String(value) }),
    useCurrency: () => ({ formatCurrency: (amount: number) => `${amount} €` }),
    useShareTypeVariationSizeOptions,
  };
});

vi.mock("../DeliveryStationMemberModal", () => ({ default: () => null }));

import PastSubscriptionsModal from "../PastSubscriptionsModal";
import SubscriptionDetailModal from "../SubscriptionDetailModal";

const subscription = (over: Partial<Subscription>): Subscription =>
  ({
    id: "s",
    admin_confirmed: true,
    valid_from: "2025-01-06",
    valid_until: "2025-12-28",
    quantity: 1,
    share_type_name: "Veg",
    share_type_variation_size: "M",
    share_type_variation_size_name: "",
    ...over,
  }) as unknown as Subscription;

describe("SubscriptionDetailModal", () => {
  it.each([
    ["Family box", "Veg Family box"],
    ["", "Veg commissioning.M"],
  ])("names the share type and the size named %j as %j", (sizeName, shown) => {
    render(
      <SubscriptionDetailModal
        subscription={subscription({ share_type_variation_size_name: sizeName })}
        onClose={vi.fn()}
      />,
    );

    expect(screen.getByText(shown)).toBeInTheDocument();
  });

  it.each([
    [
      "the day an exit ended it",
      { cancelled_effective_at: "2025-06-29" },
      "2025-01-06 – 2025-06-29",
    ],
    ["its own end without an exit", {}, "2025-01-06 – 2025-12-28"],
    ["only the start while it is open-ended", { valid_until: null }, "2025-01-06"],
  ])("shows %s", (_what, over, term) => {
    render(
      <SubscriptionDetailModal
        subscription={subscription(over as Partial<Subscription>)}
        onClose={vi.fn()}
      />,
    );

    expect(screen.getByText(term)).toBeInTheDocument();
  });
});

describe("PastSubscriptionsModal", () => {
  it("names each past subscription's size by the name it had, by its size otherwise", () => {
    render(
      <PastSubscriptionsModal
        open
        subscriptions={[
          subscription({ id: "named", share_type_variation_size_name: "Family box" }),
          subscription({ id: "unnamed", share_type_name: "Fruit" }),
        ]}
        onClose={vi.fn()}
      />,
    );

    expect(screen.getByText("Veg Family box")).toBeInTheDocument();
    expect(screen.getByText("Fruit commissioning.M")).toBeInTheDocument();
  });
});
