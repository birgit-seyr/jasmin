import { renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

// The hook's cross-module dependencies are the size-label helper and the theme;
// stub both so the test needs neither i18n, a tenant nor a provider. No JSX /
// react-i18next required — the hook doesn't call useTranslation.
vi.mock("@hooks/index", () => ({
  useShareTypeVariationSizeOptions: () => ({
    getShareTypeVariationSizeLabel: (size: string, sizeName?: string | null) =>
      sizeName || size || "",
  }),
}));
const theme = { isDark: false };
vi.mock("@shared/contexts/LocaleContext", () => ({
  useIsDarkTheme: () => theme.isDark,
}));

import dayjs from "dayjs";
import { VARIATION_PALETTE } from "@shared/utils/variationPalette";
import {
  buildMonthlyActiveByVariation,
  useSubscriptionVariationStats,
} from "../useSubscriptionVariationStats";

// Deliberately out of numeric order and with a two-digit id, to prove the
// palette order is by numeric id — not array order, not lexicographic.
const variations = [
  { id: "2", share_type_name: "Veg", size: "FULL" },
  { id: "10", share_type_name: "Veg", size: "HALF" },
  { id: "1", share_type_name: "Fruit", size: "FULL" },
];

describe("useSubscriptionVariationStats", () => {
  it("counts on_waiting_list subscriptions in the waiting snapshot", () => {
    const subs = [
      { share_type_variation: "1", quantity: 2, on_waiting_list: true },
      { share_type_variation: "2", quantity: 1, on_waiting_list: true },
      // Cancelled waiting-list entry — excluded.
      {
        share_type_variation: "2",
        quantity: 5,
        on_waiting_list: true,
        cancelled_at: "2026-01-01",
      },
      // Confirmed, open-ended term → active, NOT waiting.
      {
        share_type_variation: "1",
        quantity: 3,
        admin_confirmed: true,
        valid_from: "2000-01-03",
        valid_until: "2099-12-27",
      },
    ];
    const { result } = renderHook(() =>
      useSubscriptionVariationStats(subs, variations),
    );
    expect(result.current.snapshot.waiting.total).toBe(3); // 2 + 1
    expect(result.current.snapshot.waiting.byVariation.get("1")).toBe(2);
    expect(result.current.snapshot.waiting.byVariation.get("2")).toBe(1);
    // The active sub is not swept into the waiting tile.
    expect(result.current.snapshot.active.total).toBe(3);
  });

  it("counts a cancelled subscription as active until its term ends", () => {
    const confirmed = { share_type_variation: "1", admin_confirmed: true };
    const subs = [
      // Under notice: cancelled, still delivering.
      {
        ...confirmed,
        quantity: 1,
        valid_from: "2000-01-03",
        valid_until: "2099-12-27",
        cancelled_at: "2026-10-01T10:00:00Z",
        cancelled_effective_at: "2099-12-27",
      },
      // Ended by the member's exit: only the effective date says so.
      {
        ...confirmed,
        quantity: 2,
        valid_from: "2000-01-03",
        valid_until: "2099-12-27",
        cancelled_at: "2001-01-01T10:00:00Z",
        cancelled_effective_at: "2001-01-31",
      },
      // Withdrawn before its first day.
      {
        ...confirmed,
        quantity: 4,
        valid_from: "2099-01-05",
        valid_until: "2099-12-27",
        cancelled_at: "2026-10-01T10:00:00Z",
        cancelled_effective_at: "2099-01-04",
      },
    ];
    const { snapshot } = renderHook(() =>
      useSubscriptionVariationStats(subs, variations),
    ).result.current;

    expect(snapshot.active.total).toBe(1);
    expect(snapshot.future.total).toBe(0);
  });

  it("keeps a cancelled subscription in the months it ran", () => {
    const subs = [
      {
        share_type_variation: "1",
        admin_confirmed: true,
        quantity: 1,
        valid_from: "2026-01-05",
        valid_until: "2026-12-27",
        cancelled_at: "2026-03-10T10:00:00Z",
        cancelled_effective_at: "2026-04-05",
      },
    ];
    const legend = renderHook(() =>
      useSubscriptionVariationStats(subs, variations),
    ).result.current.variationLegendById;

    const { data } = buildMonthlyActiveByVariation(subs, legend, [
      dayjs("2026-01-01"),
      dayjs("2026-12-31"),
    ]);

    expect(data.map((point) => point["1"] ?? 0)).toEqual([
      1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0,
    ]);
  });

  it("gives each variation a stable colour regardless of catalogue order", () => {
    const forward = renderHook(() =>
      useSubscriptionVariationStats([], variations),
    ).result.current.variationLegendById;
    const reversed = renderHook(() =>
      useSubscriptionVariationStats([], [...variations].reverse()),
    ).result.current.variationLegendById;

    for (const id of ["1", "2", "10"]) {
      expect(forward.get(id)?.color).toBe(reversed.get(id)?.color);
    }
    // Numeric-aware id order → 1, 2, 10 map to palette 0, 1, 2 (a lexicographic
    // sort would put "10" before "2" and fail here).
    expect(forward.get("1")?.color).toBe(VARIATION_PALETTE[0]);
    expect(forward.get("2")?.color).toBe(VARIATION_PALETTE[1]);
    expect(forward.get("10")?.color).toBe(VARIATION_PALETTE[2]);
  });

  it("labels a variation by its share type and its size's name where it has one", () => {
    const legend = renderHook(() =>
      useSubscriptionVariationStats([], [
        { id: "1", share_type_name: "Veg", size: "FULL", size_name: "Family box" },
        { id: "2", share_type_name: "Veg", size: "HALF", size_name: "" },
      ]),
    ).result.current.variationLegendById;

    expect(legend.get("1")?.label).toBe("Veg · Family box");
    expect(legend.get("2")?.label).toBe("Veg · HALF");
  });

  it("draws the eighth variation white instead of black in the dark theme", () => {
    const eight = Array.from({ length: 8 }, (_, index) => ({
      id: String(index + 1),
      share_type_name: "Veg",
      size: "FULL",
    }));
    const lastColour = () =>
      renderHook(() => useSubscriptionVariationStats([], eight)).result.current
        .variationLegendById.get("8")?.color;

    expect(lastColour()).toBe("#000000");
    theme.isDark = true;
    try {
      expect(lastColour()).toBe("#FFFFFF");
    } finally {
      theme.isDark = false;
    }
  });
});
