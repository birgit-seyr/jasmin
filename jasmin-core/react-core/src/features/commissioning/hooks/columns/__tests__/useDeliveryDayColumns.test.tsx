/**
 * useDeliveryDayColumns: the planning grid's (delivery day × variation)
 * columns in the day-major and the "days together" layout, per planning mode
 * (basic, tours, stations), their amount cells and forecast highlight, the
 * per-day planned total and the stock available against it.
 */
import { renderHook, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ShareArticleOption } from "../../useShareArticles";
import {
  baseParams,
  carrotRow,
  friday,
  large,
  small,
  subscriberCounts,
  tuesday,
} from "./useDeliveryDayColumns.fixtures";
import {
  cellText,
  columnIds,
  findColumn,
  isDisabled,
  renderCell,
  titleText,
  type Column,
} from "./columnTestHelpers";

const translation = vi.hoisted(() => ({
  t: (key: string, fallback?: unknown) =>
    typeof fallback === "string" ? fallback : key,
  i18n: { language: "de", changeLanguage: () => Promise.resolve() },
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => translation,
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));

const tenantState = vi.hoisted(() => ({
  settings: {} as Record<string, unknown>,
}));

vi.mock("@hooks/configuration/useTenant", async () => {
  const { makeUseTenantMock } = await import("@/test/tenantMock");
  return {
    useTenant: () =>
      makeUseTenantMock({
        getSetting: (key: string, defaultValue?: unknown) =>
          key in tenantState.settings ? tenantState.settings[key] : defaultValue,
      }),
  };
});

import { textWidth } from "@shared/utils/nameColumnWidth";
import { useDeliveryDayColumns } from "../useDeliveryDayColumns";

type Params = Parameters<typeof useDeliveryDayColumns>[0];

const build = (overrides: Partial<Params> = {}): Column[] =>
  renderHook(() => useDeliveryDayColumns({ ...baseParams, ...overrides }))
    .result.current.deliveryDayColumns;

const cellKey = (variationId: string, tier = "") =>
  `day_day-tue_variation_${variationId}${tier}`;

beforeEach(() => {
  tenantState.settings = {};
});

describe("useDeliveryDayColumns day by day", () => {
  it("groups the columns by delivery day, titled by the day", () => {
    const columns = build();

    expect(columnIds(columns)).toEqual(["day_day-tue", "day_day-fri"]);
    expect(columns.map((column) => column.title)).toEqual(["Di", "Fr"]);
    expect(columns.every((c) => c.className === "column-group-start")).toBe(true);
  });

  it("gives each day a column per variation, then its planned total and available stock", () => {
    const tue = build()[0]!;

    expect(columnIds(tue.children ?? [])).toEqual([
      "day_day-tue_variation_var-s",
      "day_day-tue_variation_var-l",
      "day_day-tue_planned_amount",
      "day_day-tue_available_stock",
    ]);
  });

  it("titles each variation column by the variation's size", () => {
    const tue = build()[0]!;
    const [smallColumn, largeColumn] = tue.children ?? [];

    expect(smallColumn!.title).toBe("commissioning.S");
    expect(largeColumn!.title).toBe("commissioning.L");
  });

  it("titles a variation column by its size's name where it has one, day by day, days together and per week", () => {
    const named = { ...large, size_name: "Family box" };
    const titles = (columns: Column[]) => columns.map((column) => column.title);

    expect(titles(build({ shareTypeVariations: [small, named] })[0]!.children ?? [])).toEqual(
      expect.arrayContaining(["commissioning.S", "Family box"]),
    );
    expect(titles(build({ shareTypeVariations: [small, named], showDaysTogether: true }))).toEqual([
      "commissioning.S",
      "Family box",
    ]);
    const week = build({ shareTypeVariations: [small, named], planningMode: "weeks" })[0]!;
    expect(titles(week.children ?? [])).toEqual(["commissioning.S", "Family box"]);
  });

  it("starts the day's first column a group and each further variation a new variation", () => {
    const [smallColumn, largeColumn, planned] = build()[0]!.children ?? [];

    expect(smallColumn!.className).toBe("column-group-start");
    expect(largeColumn!.className).toBe("column-variation-start");
    expect(planned!.className).toBeUndefined();
  });

  it("takes amounts per share at three decimals", () => {
    const column = findColumn(build(), cellKey("var-s"));

    expect(column.inputType).toBe("positive_decimal3");
    expect(column.children).toBeUndefined();
  });

  it("builds no day without delivery days, and empty days without variations", () => {
    expect(build({ shareDeliveryDays: [] })).toEqual([]);
    expect(
      columnIds(build({ shareTypeVariations: [] })[0]!.children ?? []),
    ).toEqual(["day_day-tue_planned_amount", "day_day-tue_available_stock"]);
  });
});

describe("useDeliveryDayColumns tours and stations", () => {
  it("splits a variation into the day's tours by tour number", () => {
    const column = findColumn(build({ planningMode: "tours", shareDeliveryDays: [tuesday] }), cellKey("var-s"));

    expect((column.children ?? []).map((c) => c.title)).toEqual(["T1", "T3"]);
    expect(columnIds(column.children ?? [])).toEqual([
      cellKey("var-s", "_tour_1"),
      cellKey("var-s", "_tour_3"),
    ]);
  });

  it("splits a variation into the day's stations by short name", () => {
    const column = findColumn(
      build({ planningMode: "stations", shareDeliveryDays: [tuesday] }),
      cellKey("var-s"),
    );

    expect((column.children ?? []).map((c) => c.title)).toEqual(["Hof", "Markt"]);
    expect(columnIds(column.children ?? [])).toEqual([
      cellKey("var-s", "_station_st-hof"),
      cellKey("var-s", "_station_st-markt"),
    ]);
    expect(column.children![0]!.width).toBe("8em");
  });

  it("plans a day without tours or stations as a whole day", () => {
    for (const planningMode of ["tours", "stations"]) {
      const fri = build({
        planningMode,
        shareDeliveryDays: [friday],
        shareTypeVariations: [small],
      })[0]!;
      const smallColumn = (fri.children ?? [])[0]!;
      expect(smallColumn.children).toBeUndefined();
      expect(smallColumn.dataIndex).toBe("day_day-fri_variation_var-s");
      expect(smallColumn.title).toBe("commissioning.S");
      expect(smallColumn.inputType).toBe("positive_decimal3");
    }
  });

  it("builds a tour-planning week holding a day whose stations carry no tour number", () => {
    for (const used_tours of [null, []]) {
      const columns = build({
        planningMode: "tours",
        shareDeliveryDays: [tuesday, { ...friday, used_tours } as typeof friday],
      });

      const [smallColumn, largeColumn] = findColumn(columns, "day_day-fri").children ?? [];
      expect(smallColumn!.children).toBeUndefined();
      expect(largeColumn!.children).toBeUndefined();
      expect(largeColumn!.className).toBe("column-variation-start");
      expect(
        findColumn(columns, "day_day-tue_variation_var-l").children,
      ).toHaveLength(2);
    }
  });

  it("starts the first tour of a further variation a new variation", () => {
    const largeColumn = (build({ planningMode: "tours", shareDeliveryDays: [tuesday] })[0]!.children ?? [])[1]!;

    expect(largeColumn.className).toBe("column-variation-start");
    expect(largeColumn.children![0]!.className).toBe("column-variation-start");
    expect(largeColumn.children![1]!.className).toBeUndefined();
  });

  it("starts the first tour of the day a group", () => {
    const smallColumn = (build({ planningMode: "tours", shareDeliveryDays: [tuesday] })[0]!.children ?? [])[0]!;

    expect(smallColumn.className).toBe("column-group-start");
    expect(smallColumn.children![0]!.className).toBe("column-group-start");
  });
});

describe("useDeliveryDayColumns days together", () => {
  it("groups the columns by variation, titled by its size", () => {
    const columns = build({ showDaysTogether: true });

    expect(columnIds(columns)).toEqual(["variation_var-s", "variation_var-l"]);
    expect(columns.map((column) => column.title)).toEqual([
      "commissioning.S",
      "commissioning.L",
    ]);
  });

  it("starts each variation a group and every further one a new variation", () => {
    const [first, second] = build({ showDaysTogether: true });

    expect(first!.className).toBe("column-group-start");
    expect(second!.className).toBe("column-group-start column-variation-start");
  });

  it("gives each variation a column per day, titled by the day, without totals", () => {
    const first = build({ showDaysTogether: true })[0]!;

    expect(columnIds(first.children ?? [])).toEqual([
      "day_day-tue_variation_var-s",
      "day_day-fri_variation_var-s",
    ]);
    expect((first.children ?? []).map((c) => c.title)).toEqual(["Di", "Fr"]);
    expect(first.children![0]!.className).toBe("column-group-start");
    expect(first.children![0]!.inputType).toBe("positive_decimal3");
  });

  it("splits each day into its tours", () => {
    const first = build({ showDaysTogether: true, planningMode: "tours" })[0]!;
    const tue = (first.children ?? [])[0]!;

    expect(tue.title).toBe("Di");
    expect((tue.children ?? []).map((c) => c.title)).toEqual(["T1", "T3"]);
    expect(tue.children![0]!.className).toBe("column-group-start");
    // Friday runs no tour, so it is planned as a whole day.
    expect(first.children![1]!.children).toBeUndefined();
    expect(first.children![1]!.title).toBe("Fr");
    expect(first.children![1]!.dataIndex).toBe("day_day-fri_variation_var-s");
  });

  it("splits each day into its stations", () => {
    const first = build({ showDaysTogether: true, planningMode: "stations" })[0]!;

    expect(
      (first.children![0]!.children ?? []).map((c) => c.title),
    ).toEqual(["Hof", "Markt"]);
  });
});

describe("useDeliveryDayColumns widths under a size's name", () => {
  const LONG_NAME = "mittelmittelmittel";
  const variations = [small, { ...large, size_name: LONG_NAME }];

  const leavesOf = (column: Column): Column[] =>
    column.children?.length ? column.children.flatMap(leavesOf) : [column];

  /** The widths of a size's amount columns, across all the days. */
  const widths = (variationId: string, overrides: Partial<Params>) =>
    build({ shareTypeVariations: variations, ...overrides })
      .flatMap(leavesOf)
      .filter((leaf) => String(leaf.key).includes(`_variation_${variationId}`))
      .map((leaf) => parseFloat(String(leaf.width)));

  it.each([
    { planningMode: "basic", expected: [5.5] },
    { planningMode: "tours", expected: [5.5] },
    // The day without stations has one plain amount column.
    { planningMode: "stations", expected: [8, 5.5] },
    { planningMode: "weeks", expected: [5.5] },
  ])(
    "keeps the amount columns of a size without a name in $planningMode planning",
    ({ planningMode, expected }) => {
      expect(new Set(widths("var-s", { planningMode }))).toEqual(new Set(expected));
      expect(new Set(widths("var-s", { planningMode, showDaysTogether: true }))).toEqual(
        new Set(expected),
      );
    },
  );

  it("widens the one column a name heads, per day and per week", () => {
    const perDay = widths("var-l", { planningMode: "basic" });

    expect(perDay).toHaveLength(2);
    perDay.forEach((width) => expect(width).toBeGreaterThan(textWidth(LONG_NAME)));
    expect(widths("var-l", { planningMode: "weeks" })).toEqual([perDay[0]]);
  });

  it("shares the name's width among the days standing under it", () => {
    const together = widths("var-l", { planningMode: "basic", showDaysTogether: true });

    expect(together).toHaveLength(2);
    expect(together[0]! + together[1]!).toBeGreaterThan(textWidth(LONG_NAME));
    expect(together[0]).toBeLessThan(textWidth(LONG_NAME));
  });
});

describe("useDeliveryDayColumns amount cells", () => {
  it("shows a kilo amount in the farm's format, with its third decimal where that isn't zero", () => {
    const column = findColumn(build(), cellKey("var-l"));

    expect(cellText(column, 0.075, carrotRow)).toBe("0,075");
    expect(cellText(column, "1234.5", carrotRow)).toBe("1.234,50");
  });

  it("shows a piece amount at one decimal", () => {
    const column = findColumn(build(), cellKey("var-l"));

    expect(cellText(column, 2, { key: "r", unit: "PCS" })).toBe("2,0");
  });

  it("shows an amount without a unit as a kilo amount", () => {
    const column = findColumn(build(), cellKey("var-l"));

    expect(cellText(column, 2, { key: "r" })).toBe("2,00");
  });

  it("follows the farm's number locale", () => {
    tenantState.settings = { number_locale: "en-US" };
    const column = findColumn(build(), cellKey("var-l"));

    expect(cellText(column, 1234.5, carrotRow)).toBe("1,234.50");
  });

  it("marks an amount the packing step doesn't divide, a third of a lettuce", () => {
    const column = findColumn(build(), cellKey("var-l"));
    const lettuce = { key: "r", unit: "PCS", share_article: "art-lettuce" };
    const mark = { name: "commissioning.packing_step.off_step" };

    expect(within(renderCell(column, 1.33, lettuce)).getByRole("img", mark)).toBeInTheDocument();
    expect(within(renderCell(column, 2, lettuce)).queryByRole("img", mark)).toBeNull();
  });

  it("takes the article's own packing step, halves of a pumpkin", () => {
    const pumpkin = {
      value: "art-pumpkin",
      label: "Pumpkin",
      packing_step_pieces: "0.500",
    } as unknown as ShareArticleOption;
    const column = findColumn(build({ shareArticles: [pumpkin] }), cellKey("var-l"));
    const row = { key: "r", unit: "PCS", share_article: "art-pumpkin" };
    const mark = { name: "commissioning.packing_step.off_step" };

    expect(within(renderCell(column, 1.5, row)).queryByRole("img", mark)).toBeNull();
    expect(within(renderCell(column, 1.25, row)).getByRole("img", mark)).toBeInTheDocument();
  });

  it.each([0, "0.00", null, undefined, "", "n/a"])(
    "leaves an amount of %s blank",
    (value) => {
      const column = findColumn(build(), cellKey("var-s"));

      expect(renderCell(column, value, carrotRow)).toBeEmptyDOMElement();
    },
  );

  it("renders the same cell in tour, station and days-together leaves", () => {
    const leaves = [
      findColumn(build({ planningMode: "tours", shareDeliveryDays: [tuesday] }), cellKey("var-s", "_tour_3")),
      findColumn(
        build({ planningMode: "stations", shareDeliveryDays: [tuesday] }),
        cellKey("var-s", "_station_st-hof"),
      ),
      findColumn(build({ showDaysTogether: true }), cellKey("var-s")),
    ];

    for (const leaf of leaves) {
      expect(cellText(leaf, 0.25, carrotRow)).toBe("0,25");
      expect(leaf.inputType).toBe("positive_decimal3");
    }
  });

  it("highlights an empty cell of a variation the forecast names", () => {
    const column = findColumn(
      build({ showForecastClassification: true }),
      cellKey("var-l"),
    );

    const cell = renderCell(column, 0, carrotRow).firstElementChild as HTMLElement;

    expect(cell.textContent).toBe("");
    expect(cell).toHaveClass("planning-variation-cell-highlight");
  });

  it("does not highlight a filled cell of a forecast variation", () => {
    const column = findColumn(
      build({ showForecastClassification: true }),
      cellKey("var-l"),
    );

    const cell = renderCell(column, 0.75, carrotRow).firstElementChild as HTMLElement;

    expect(cell.textContent).toBe("0,75");
    expect(cell).toHaveClass("planning-variation-cell");
    expect(cell).not.toHaveClass("planning-variation-cell-highlight");
  });

  it("does not highlight a variation the forecast leaves out", () => {
    const column = findColumn(
      build({ showForecastClassification: true }),
      cellKey("var-s"),
    );

    expect(renderCell(column, 0, carrotRow)).toBeEmptyDOMElement();
  });

  it("does not highlight a row without a forecast", () => {
    const column = findColumn(
      build({ showForecastClassification: true }),
      cellKey("var-l"),
    );

    expect(renderCell(column, 0, { key: "r", unit: "KG" })).toBeEmptyDOMElement();
  });

  it("does not highlight while the forecast classification is off", () => {
    const column = findColumn(build(), cellKey("var-l"));

    expect(renderCell(column, 0, carrotRow)).toBeEmptyDOMElement();
  });

  it("highlights a forecast variation's empty tour leaf too", () => {
    const column = findColumn(
      build({ showForecastClassification: true, planningMode: "tours", shareDeliveryDays: [tuesday] }),
      `day_day-tue_variation_var-l_tour_1`,
    );

    const cell = renderCell(column, null, carrotRow).firstElementChild as HTMLElement;
    expect(cell).toHaveClass("planning-variation-cell-highlight");
  });
});

describe("useDeliveryDayColumns day totals", () => {
  const planned = (overrides: Partial<Params> = {}) =>
    findColumn(build(overrides), "day_day-tue_planned_amount");
  const available = (overrides: Partial<Params> = {}) =>
    findColumn(build(overrides), "day_day-tue_available_stock");

  it("locks both totals and titles them", () => {
    expect(isDisabled(planned(), carrotRow)).toBe(true);
    expect(isDisabled(available(), carrotRow)).toBe(true);
    expect(titleText(planned().title)).toBe("commissioning.total_planned_amount");
    expect(titleText(available().title)).toBe(
      "commissioning.available_amount_harvest",
    );
  });

  it("hides both totals unless the detailed columns are on", () => {
    expect(planned().hidden).toBe(false);
    expect(available().hidden).toBe(false);
    expect(planned({ showDetailedColumns: false }).hidden).toBe(true);
    expect(available({ showDetailedColumns: false }).hidden).toBe(true);
  });

  it("totals the day live from the per-share amounts times the subscribers", () => {
    const column = planned({ shareTypeVariationAmountsSummary: subscriberCounts });

    // 13 × 0.50 + 2 × 0.75
    expect(cellText(column, 12, carrotRow)).toBe("8,00");
  });

  it("totals the day per tour in tour planning", () => {
    const column = planned({
      planningMode: "tours", shareDeliveryDays: [tuesday],
      shareTypeVariationAmountsSummary: subscriberCounts,
    });

    // 10 × 0.5 + 4 × 0.25
    expect(cellText(column, 12, carrotRow)).toBe("6,00");
  });

  it("totals the day per station in station planning", () => {
    const column = planned({
      planningMode: "stations", shareDeliveryDays: [tuesday],
      shareTypeVariationAmountsSummary: subscriberCounts,
    });

    // 8 × 0.5 + 5 × 0
    expect(cellText(column, 12, carrotRow)).toBe("4,00");
  });

  it("leaves the total blank when nothing is planned", () => {
    const column = planned({ shareTypeVariationAmountsSummary: subscriberCounts });

    expect(cellText(column, 12, { key: "r", unit: "KG" })).toBe("");
  });

  it("shows the saved total without subscriber counts", () => {
    const column = planned();

    expect(cellText(column, 1200, carrotRow)).toBe("1.200,00");
    expect(cellText(column, null, carrotRow)).toBe("");
    expect(cellText(column, "n/a", carrotRow)).toBe("");
  });

  it("shows a kilo total at the unit's precision", () => {
    const column = planned({ shareTypeVariationAmountsSummary: subscriberCounts });

    // 13 × 0.5 kg = 6.5 kg
    expect(
      cellText(column, 0, { key: "r", unit: "KG", [cellKey("var-s")]: 0.5 }),
    ).toBe("6,50");
  });

  it("shows a piece total at one decimal", () => {
    const column = planned({ shareTypeVariationAmountsSummary: subscriberCounts });

    // 13 × 2 pieces
    expect(
      cellText(column, 0, { key: "r", unit: "PCS", [cellKey("var-s")]: 2 }),
    ).toBe("26,0");
  });

  it("totals a whole-day planned day in tour planning", () => {
    const column = findColumn(
      build({
        planningMode: "tours",
        shareDeliveryDays: [friday],
        shareTypeVariationAmountsSummary: { "day_day-fri_variation_var-s": "6" },
      }),
      "day_day-fri_planned_amount",
    );

    // 6 × 0.5 kg
    expect(
      cellText(column, 0, { key: "r", unit: "KG", "day_day-fri_variation_var-s": 0.5 }),
    ).toBe("3,00");
  });

  it("shows the stock in green where it covers the day's planned total", () => {
    // 13 × 0.50 + 2 × 0.75 = 8 kg planned.
    const column = available({ shareTypeVariationAmountsSummary: subscriberCounts });

    const cell = renderCell(column, 10, carrotRow);
    expect(cell.textContent).toBe("10,00");
    expect(cell.firstElementChild).toHaveClass("available-stock-enough");
    expect(renderCell(column, 8, carrotRow).firstElementChild).toHaveClass(
      "available-stock-enough",
    );
  });

  it("shows the stock in red with the shortfall where it falls short", () => {
    const shortfall = vi.spyOn(translation, "t");
    const column = available({ shareTypeVariationAmountsSummary: subscriberCounts });

    const cell = renderCell(column, 5, carrotRow);
    expect(cell.firstElementChild).toHaveClass("available-stock-short");
    expect(cell.textContent).toBe("5,00 commissioning.available_stock_shortfall");
    expect(shortfall).toHaveBeenCalledWith("commissioning.available_stock_shortfall", {
      diff: "3,00",
    });
    // Short of the planned total, an empty stock still shows its 0.
    expect(cellText(column, 0, carrotRow)).toBe(
      "0,00 commissioning.available_stock_shortfall",
    );
    shortfall.mockRestore();
  });

  it("counts a shortfall smaller than the unit shows as enough", () => {
    const column = available({ shareTypeVariationAmountsSummary: subscriberCounts });

    expect(
      renderCell(column, 7.996, carrotRow).firstElementChild,
    ).toHaveClass("available-stock-enough");
    // 13 × 2 = 26 pieces planned, shown at one decimal.
    const pieces = { key: "r", unit: "PCS", [cellKey("var-s")]: 2 };
    expect(renderCell(column, 25.97, pieces).firstElementChild).toHaveClass(
      "available-stock-enough",
    );
    expect(renderCell(column, 25.9, pieces).firstElementChild).toHaveClass(
      "available-stock-short",
    );
  });

  it("shows the stock without a colour where nothing is planned for the day", () => {
    const column = available({ shareTypeVariationAmountsSummary: subscriberCounts });
    const nothingPlanned = { key: "r", unit: "KG" };

    const cell = renderCell(column, 4, nothingPlanned);
    expect(cell.textContent).toBe("4,00");
    expect(cell.firstElementChild).not.toHaveClass("available-stock-enough");
    expect(cell.firstElementChild).not.toHaveClass("available-stock-short");
    expect(cellText(column, 0, nothingPlanned)).toBe("");
  });

  it("compares with the saved planned total without subscriber counts", () => {
    // The carrot row saves 12 kg planned for Tuesday.
    expect(
      renderCell(available(), 10, carrotRow).firstElementChild,
    ).toHaveClass("available-stock-short");
  });

  it("shows nothing for a row without a stock reading", () => {
    expect(cellText(available(), undefined, carrotRow)).toBe("");
  });

  it("gives every day its own totals", () => {
    const columns = build({ shareTypeVariationAmountsSummary: subscriberCounts });

    expect(
      cellText(findColumn(columns, "day_day-fri_planned_amount"), 0, carrotRow),
    ).toBe("");
  });
});

describe("useDeliveryDayColumns per week", () => {
  const weekly = (overrides: Partial<Params> = {}) =>
    build({ planningMode: "weeks", ...overrides });

  it("plans one cell per size for the week, in the first day's whole-day cells", () => {
    const week = weekly()[0]!;

    expect(week.title).toBe("commissioning.planning_week_column");
    expect(columnIds(week.children ?? [])).toEqual([
      "day_day-tue_variation_var-s",
      "day_day-tue_variation_var-l",
    ]);
  });

  it("keeps each day's planned total and stock after the week", () => {
    const [, tue, fri] = weekly();

    expect(columnIds(tue!.children ?? [])).toEqual([
      "day_day-tue_planned_amount",
      "day_day-tue_available_stock",
    ]);
    expect(columnIds(fri!.children ?? [])).toEqual([
      "day_day-fri_planned_amount",
      "day_day-fri_available_stock",
    ]);
  });

  it("shows only the week without the detailed columns", () => {
    expect(columnIds(weekly({ showDetailedColumns: false }))).toEqual(["week"]);
  });

  it("totals every day from the week's amounts", () => {
    const columns = weekly({
      shareTypeVariationAmountsSummary: {
        ...subscriberCounts,
        "day_day-fri_variation_var-s": "4",
      },
    });

    // Friday has no cell of its own: 4 × the week's 0.50.
    expect(
      cellText(findColumn(columns, "day_day-fri_planned_amount"), 0, carrotRow),
    ).toBe("2,00");
  });
});
