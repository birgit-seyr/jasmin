/**
 * The delivery-station-day cell renders ``"<short weekday> - <station>"`` from
 * the annotated ``delivery_day_number`` / ``delivery_station_name`` pair, via
 * the shared ``DELIVERY_DAY_SHORT_KEYS`` map (0 = Monday … 6 = Sunday). Monday
 * is 0, so the render must null-check rather than test truthiness, and a
 * day_number outside the map falls back to the backend's annotated string.
 *
 * The per-index cases pin the map's order: a reordered or 1-based
 * ``DELIVERY_DAY_SHORT_KEYS`` would label every row with the wrong weekday.
 * ``useSubscriptionListColumns.test.tsx`` deliberately stubs this module out, so these are
 * the only cases that execute the real render.
 *
 * Boundary mocked: react-i18next (echoes the key back) and the hooks barrel.
 * The weekday map itself is the real module — it is what these cases pin.
 */
import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render as renderCell, renderHook } from "@testing-library/react";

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
  useTenant: () => ({
    getSetting: (_key: string, defaultValue?: unknown) => defaultValue,
  }),
  useVariationLabel: () => (value?: string | null) => value ?? "",
}));

// The office's edit arrows after the labels are covered with their components.
vi.mock("@features/commissioning/components/OpenDeliveryStationButton", () => ({ default: () => null }));
vi.mock("@features/commissioning/components/OpenShareTypeVariationsButton", () => ({ default: () => null }));
vi.mock("@features/members/components/OpenMemberButton", () => ({ default: () => null }));

import type { SubscriptionRecord } from "@features/abos/pages/types";
import { textWidth } from "@shared/utils/nameColumnWidth";
import { useSharedSubscriptionColumns } from "../columns/useSharedSubscriptionColumns";

// What the backend annotates onto the row; the render falls back to it whenever
// it cannot build a translated label.
const ANNOTATED_STRING = "Mo - Station A";

function aboRecord(overrides: Partial<SubscriptionRecord>): SubscriptionRecord {
  return {
    key: "abo-1",
    default_delivery_station_day_string: ANNOTATED_STRING,
    delivery_station_name: "Station A",
    ...overrides,
  };
}

function renderColumns(
  sources: Partial<Parameters<typeof useSharedSubscriptionColumns>[0]> = {},
) {
  const { result } = renderHook(() =>
    useSharedSubscriptionColumns({
      disabled: false,
      memberOptions: [],
      memberWidth: "12em",
      shareTypeVariationOptions: [],
      shareTypeVariationWidth: "12em",
      subscriptions: [],
      shareTypeVariations: [],
      onShareTypeVariationChange: undefined,
      deliveryStationDayOptions: [],
      deliveryStationDayAlign: "left",
      ...sources,
    }),
  );
  return result.current;
}

function renderStationDayCell(record: SubscriptionRecord) {
  const { render } = renderColumns().deliveryStationDayColumn;
  expect(render).toBeDefined();
  const { container } = renderCell(
    <>{render?.(record.default_delivery_station_day_string, record, 0)}</>,
  );
  return container.textContent;
}

describe("useSharedSubscriptionColumns delivery-station-day render", () => {
  it.each([
    [0, "delivery.mo"],
    [1, "delivery.di"],
    [2, "delivery.mi"],
    [3, "delivery.do"],
    [4, "delivery.fr"],
    [5, "delivery.sa"],
    [6, "delivery.su"],
  ])("labels day_number %i with %s", (dayNumber, expectedKey) => {
    expect(
      renderStationDayCell(aboRecord({ delivery_day_number: dayNumber })),
    ).toBe(`${expectedKey} - Station A`);
  });

  it("falls back to the annotated string for an out-of-range day_number", () => {
    expect(
      renderStationDayCell(aboRecord({ delivery_day_number: 9 })),
    ).toBe(ANNOTATED_STRING);
  });

  it("falls back to the annotated string when day_number is null", () => {
    expect(
      renderStationDayCell(aboRecord({ delivery_day_number: null })),
    ).toBe(ANNOTATED_STRING);
  });

  it("falls back to the annotated string when the station name is missing", () => {
    expect(
      renderStationDayCell(
        aboRecord({ delivery_day_number: 0, delivery_station_name: undefined }),
      ),
    ).toBe(ANNOTATED_STRING);
  });
});

describe("useSharedSubscriptionColumns inactive station", () => {
  const TAG = "abos.station_inactive_tag";

  it.each([
    ["an inactive station", false, `delivery.mo - Station A${TAG}`],
    ["an active station", true, "delivery.mo - Station A"],
    ["a row without a station day", null, "delivery.mo - Station A"],
  ])("marks %s only when it is one", (_case, active, text) => {
    expect(
      renderStationDayCell(
        aboRecord({ delivery_day_number: 0, delivery_station_is_active: active }),
      ),
    ).toBe(text);
  });

  it("keeps an inactive station selectable, with the word on it", () => {
    const deliveryStationDayOptions = [
      { value: "day-1", label: "Station A", delivery_station_is_active: true },
      { value: "day-2", label: "Station B", delivery_station_is_active: false },
    ];
    const { options } = renderColumns({
      deliveryStationDayOptions,
    }).deliveryStationDayColumn;

    expect(options).toMatchObject([
      { value: "day-1", label: "Station A" },
      { value: "day-2", label: `Station B — ${TAG}` },
    ]);
    expect(options).not.toContainEqual(expect.objectContaining({ disabled: true }));
  });
});

describe("useSharedSubscriptionColumns size column width", () => {
  const widthOf = (sources: Parameters<typeof renderColumns>[0]) =>
    renderColumns(sources).shareTypeVariationColumn.width;

  it("keeps the table's width where only size codes show", () => {
    expect(
      widthOf({
        subscriptions: [
          aboRecord({ share_type_variation_string: "Saisonales Gemüse und Obst M" }),
        ],
        shareTypeVariations: [
          { label: "Saisonales Gemüse und Obst M", size_name: "", capacity: 120 },
        ],
      }),
    ).toBe("12em");
  });

  it("grows with the longest size name of a row or an offered size", () => {
    const named = "Gemüse mittelmittelmittel";
    const shown = widthOf({
      subscriptions: [aboRecord({ share_type_variation_string: named })],
    });
    const offered = widthOf({
      shareTypeVariations: [
        { label: "Gemüse mittelmittelmittel", size_name: "mittelmittelmittel", capacity: 120 },
      ],
    });

    expect(parseFloat(String(shown))).toBeGreaterThan(textWidth(named));
    expect(parseFloat(String(offered))).toBeGreaterThan(textWidth("Gemüse mittelmittelmittel (120/120)"));
  });

  it("stops growing where a very long name would leave the table no room", () => {
    const named = "Saisonales Gemüse und Obst Kleiner Anteil ohne Kartoffeln";

    expect(
      widthOf({ subscriptions: [aboRecord({ share_type_variation_string: named })] }),
    ).toBe("27em");
  });
});
