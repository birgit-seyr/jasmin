import type { TFunction } from "i18next";
import { describe, expect, it } from "vitest";
import {
  missingOrderDays,
  orderDayConfigs,
  orderDaysPayload,
} from "../orderDays";

const t = ((key: string) => key) as unknown as TFunction;
const days = orderDayConfigs(t, { showsWashing: true, showsCleaning: true });
const ALL_DAYS = {
  harvesting_day: 1,
  packing_day: 3,
  washing_day: 2,
  cleaning_day: 2,
};

describe("missingOrderDays", () => {
  it("names the days a new order lacks", () => {
    expect(
      missingOrderDays(
        days,
        { ...ALL_DAYS, washing_day: null, packing_day: null },
        null,
      ).map(({ field }) => field),
    ).toEqual(["washing_day", "packing_day"]);
  });

  it("finds none once every day is picked", () => {
    expect(missingOrderDays(days, ALL_DAYS, null)).toEqual([]);
  });

  it("finds none for an existing order, which keeps its own days", () => {
    expect(
      missingOrderDays(days, { ...ALL_DAYS, harvesting_day: null }, "order-1"),
    ).toEqual([]);
  });
});

describe("orderDaysPayload", () => {
  it("sends every day the page shows, an empty one as null", () => {
    expect(
      orderDaysPayload(
        { ...ALL_DAYS, cleaning_day: null },
        { showsWashing: true, showsCleaning: true },
      ),
    ).toStrictEqual({ ...ALL_DAYS, cleaning_day: null });
  });

  it("leaves a hidden day out of the body, whatever it holds", () => {
    const payload = orderDaysPayload(ALL_DAYS, {
      showsWashing: false,
      showsCleaning: false,
    });
    expect(payload).toStrictEqual({
      harvesting_day: 1,
      packing_day: 3,
      washing_day: undefined,
      cleaning_day: undefined,
    });
    expect(JSON.parse(JSON.stringify(payload))).toStrictEqual({
      harvesting_day: 1,
      packing_day: 3,
    });
  });
});

describe("orderDayConfigs", () => {
  it("asks for every work day in the order the page shows them", () => {
    expect(days.map(({ field }) => field)).toEqual([
      "harvesting_day",
      "washing_day",
      "cleaning_day",
      "packing_day",
    ]);
  });

  it("leaves out washing and cleaning where the farm hides them", () => {
    const shown = orderDayConfigs(t, { showsWashing: false, showsCleaning: false });
    expect(shown.map(({ field }) => field)).toEqual(["harvesting_day", "packing_day"]);
    expect(
      missingOrderDays(
        shown,
        { ...ALL_DAYS, washing_day: null, cleaning_day: null },
        null,
      ),
    ).toEqual([]);
  });
});
