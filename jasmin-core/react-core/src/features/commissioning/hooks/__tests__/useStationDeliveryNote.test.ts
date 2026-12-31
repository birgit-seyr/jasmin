import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useStationDeliveryNote } from "../useStationDeliveryNote";

const farm = vi.hoisted(() => ({
  settings: {} as Record<string, unknown>,
  variations: [] as { id: string; used_crate: string | null }[],
  variationsLoading: false,
  crates: [] as { id: string; name: string; short_name: string }[] | undefined,
  cratesFailed: false,
  cratesEnabled: [] as boolean[],
  variationParams: [] as unknown[],
  variationsFailed: false,
  refetchVariations: vi.fn(),
  refetchCrates: vi.fn(),
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  const tenant = makeUseTenantMock({
    tenantName: "Green Acres",
    tenant: {
      address: "Field Lane 3",
      zip_code: "04109",
      city: "Leipzig",
      organic_control_number: " DE-ÖKO-006 ",
    },
    getSetting: (key: string, defaultValue?: unknown) =>
      key in farm.settings ? farm.settings[key] : defaultValue,
  });
  return { useTenant: () => tenant };
});

vi.mock("../useShareTypeVariations", () => ({
  useShareTypeVariations: (params: unknown) => {
    farm.variationParams.push(params);
    return {
      shareTypeVariations: params ? farm.variations : [],
      loading: Boolean(params) && farm.variationsLoading,
      failed: Boolean(params) && farm.variationsFailed,
      refetch: farm.refetchVariations,
    };
  },
}));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  useCommissioningCratesList: (
    _params: unknown,
    options: { query: { enabled: boolean } },
  ) => {
    farm.cratesEnabled.push(options.query.enabled);
    return {
      data: options.query.enabled ? farm.crates : undefined,
      isLoading: options.query.enabled && farm.crates === undefined && !farm.cratesFailed,
      isError: options.query.enabled && farm.cratesFailed,
      refetch: farm.refetchCrates,
    };
  },
}));

beforeEach(() => {
  farm.settings = {};
  farm.variations = [];
  farm.variationsLoading = false;
  farm.crates = [];
  farm.cratesFailed = false;
  farm.cratesEnabled = [];
  farm.variationParams = [];
  farm.variationsFailed = false;
  farm.refetchVariations.mockReset();
  farm.refetchCrates.mockReset();
});

describe("useStationDeliveryNote", () => {
  it("names the farm as the sender and the crate each size of the week is packed in", () => {
    farm.variations = [
      { id: "veg-M", used_crate: "crate-e2" },
      { id: "veg-L", used_crate: "crate-big" },
      { id: "bread", used_crate: null },
    ];
    farm.crates = [
      { id: "crate-e2", name: "Euro crate", short_name: "E2" },
      { id: "crate-big", name: "Large crate", short_name: "" },
    ];

    const { result } = renderHook(() => useStationDeliveryNote("2026-10-05"));

    expect(farm.variationParams).toContainEqual({ active_at_date: "2026-10-05" });
    expect(result.current.deliveryNote).toEqual({
      sender: ["Green Acres", "Field Lane 3", "04109 Leipzig"],
      organicControlNumber: "DE-ÖKO-006",
      crateNameOfVariation: { "veg-M": "E2", "veg-L": "Large crate" },
    });
  });

  it("holds a download's pages back until the sizes and crates are loaded", () => {
    farm.variationsLoading = true;
    const pages = [{ stationName: "Farm shop" }];

    const { result, rerender } = renderHook(() => useStationDeliveryNote("2026-10-05"));
    expect(result.current.withDeliveryNote(pages)).toBeNull();

    farm.variationsLoading = false;
    rerender();
    expect(result.current.withDeliveryNote(pages)).toBe(pages);
  });

  it("holds the downloads back when the crates fail to load, rather than print notes without them", () => {
    farm.crates = undefined;
    farm.cratesFailed = true;

    const { result } = renderHook(() => useStationDeliveryNote("2026-10-05"));

    expect(result.current.withDeliveryNote([{ stationName: "Farm shop" }])).toBeNull();
    expect(result.current.failed).toBe(true);

    result.current.retry();
    expect(farm.refetchCrates).toHaveBeenCalledTimes(1);
    expect(farm.refetchVariations).not.toHaveBeenCalled();
  });

  it("says when the sizes failed to load and loads only them again", () => {
    farm.variationsFailed = true;

    const { result } = renderHook(() => useStationDeliveryNote("2026-10-05"));

    expect(result.current.withDeliveryNote([{ stationName: "Farm shop" }])).toBeNull();
    expect(result.current.failed).toBe(true);
    result.current.retry();
    expect(farm.refetchVariations).toHaveBeenCalledTimes(1);
    expect(farm.refetchCrates).not.toHaveBeenCalled();
  });

  it("keeps the downloads when only a refresh of the loaded crates fails", () => {
    farm.cratesFailed = true;
    const pages = [{ stationName: "Farm shop" }];

    const { result } = renderHook(() => useStationDeliveryNote("2026-10-05"));

    expect(result.current.failed).toBe(false);
    expect(result.current.withDeliveryNote(pages)).toBe(pages);
  });

  it("loads nothing and lets every download through while the farm prints no notes", () => {
    farm.settings = { pickup_lists_include_delivery_note: false };
    farm.variationsLoading = true;
    farm.crates = undefined;
    const pages = [{ stationName: "Farm shop" }];

    const { result } = renderHook(() => useStationDeliveryNote("2026-10-05"));

    expect(result.current.deliveryNote).toBeUndefined();
    expect(result.current.withDeliveryNote(pages)).toBe(pages);
    expect(farm.variationParams.every((params) => params === null)).toBe(true);
    expect(farm.cratesEnabled.every((enabled) => !enabled)).toBe(true);
  });
});
