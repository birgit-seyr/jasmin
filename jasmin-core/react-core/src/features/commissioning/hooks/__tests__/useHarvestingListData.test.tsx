/**
 * useHarvestingListData: the harvesting list's rows, as the table, the phone
 * cards and the printed sheet show them.
 *
 * The Total cell writes an amount at its unit's precision — kilograms at two
 * decimals, every other unit at one — followed by the packaging units it
 * fills. Rounded up to full PUs, the amount is the full PUs times the amount
 * per PU, and the PU count is a whole number that binary floating-point noise
 * in that division must not push one PU higher.
 *
 * The generated summary query is the mocking boundary; the days, delivery days
 * and variation totals around it are stubbed out, since the rows don't read
 * them. Numbers are formatted in the default German format.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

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
  const { makeUseTenantMock } = await import("../../../../test/tenantMock");
  const tenant = makeUseTenantMock();
  return { useTenant: () => tenant };
});

const summaryRows = vi.hoisted(() => ({ current: [] as unknown[] }));

vi.mock("@shared/api/generated/commissioning/commissioning", () => ({
  getCommissioningDocumentationSummarySummaryRetrieveQueryKey: () => [
    "summary",
  ],
  useCommissioningDocumentationSummarySummaryRetrieve: () => ({
    data: summaryRows.current,
    isLoading: false,
    isFetching: false,
  }),
}));

vi.mock("../useCurrentDays", () => ({
  useCurrentDays: () => ({ getRelatedDays: {}, isLoaded: false }),
}));
vi.mock("../useShareDeliveryDays", () => ({
  useShareDeliveryDays: () => ({ shareDeliveryDays: [] }),
}));
vi.mock("../useAggregatedVariationsTotals", () => ({
  useAggregatedVariationsTotals: () => ({ entries: [] }),
}));

import { useHarvestingListData } from "../useHarvestingListData";

const KG = "commissioning.units.kg";
const PCS = "commissioning.units.pcs";
const PU = "commissioning.pu";

function summaryRow(
  id: string,
  unit: string,
  planned: string,
  amountPerPu: string,
) {
  return {
    id,
    share_article_name: id,
    unit,
    amount_per_pu: amountPerPu,
    theoretical_harvest_amount: planned,
    theoretical_current_stock: "0",
    additional_theoretical_harvest_amount: "0",
    theoretical_harvest_amount_share_content: planned,
    theoretical_current_stock_share_content: "0",
    additional_theoretical_harvest_amount_share_content: "0",
    harvesting_crate_name: "E2",
  };
}

/** Carrots at 10 kg a PU, planned for the shares and the resellers' orders. */
const carrotsFor = (shares: string, orders: string, total: string) => ({
  ...summaryRow("carrots", "KG", total, "10"),
  theoretical_harvest_amount_share_content: shares,
  theoretical_harvest_amount_order_content: orders,
});

function renderRows(
  rows: unknown[],
  roundUpToFullPU: boolean,
  isGardenerView = false,
) {
  summaryRows.current = rows;
  const queryClient = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
  const { result } = renderHook(
    () =>
      useHarvestingListData({
        selectedYear: 2026,
        selectedWeek: 41,
        selectedDay: 2,
        isPast: false,
        isGardenerView,
        roundUpToFullPU,
      }),
    { wrapper },
  );
  return result.current;
}

const totalOf = (rows: Record<string, unknown>[], id: string, suffix = "") =>
  rows.find((row) => row.id === id)?.[`computed_amount_combined${suffix}`];

describe("useHarvestingListData — the Total cell", () => {
  it("writes the total at the unit's precision, next to its PUs", () => {
    const { filteredData } = renderRows(
      [
        summaryRow("carrots", "KG", "20.3", "5"),
        summaryRow("pumpkins", "PCS", "12.5", "4"),
      ],
      false,
    );

    expect(totalOf(filteredData, "carrots")).toBe(`20,30 ${KG} - 4,06 ${PU}`);
    expect(totalOf(filteredData, "carrots", "_share_content")).toBe(
      `20,30 ${KG} - 4,06 ${PU}`,
    );
    expect(totalOf(filteredData, "pumpkins")).toBe(`12,5 ${PCS} - 3,13 ${PU}`);
  });

  it("writes the rounded-up total at the unit's precision and the PUs whole", () => {
    const { filteredData, sheetRows } = renderRows(
      [
        summaryRow("carrots", "KG", "20.3", "4.5"),
        summaryRow("pumpkins", "PCS", "12.5", "2.5"),
      ],
      true,
    );

    expect(totalOf(filteredData, "carrots")).toBe(`22,50 ${KG} - 5 ${PU}`);
    expect(totalOf(filteredData, "pumpkins")).toBe(`12,5 ${PCS} - 5 ${PU}`);
    // The printed sheet carries the same numbers the table shows.
    const carrots = sheetRows.find((row) => row.key === "carrots");
    expect(carrots).toMatchObject({
      unitLabel: KG,
      shares: { amount: { whole: "22", fraction: ",50" }, packagingUnits: "5" },
      resellers: null,
      amountPerPu: { whole: "4", fraction: ",50" },
      crate: "E2",
    });
  });

  it("doesn't let floating-point noise round a full PU up to one more", () => {
    // 2.1 / 0.3 is 7.000000000000001 in binary floating point, and 3 PUs of
    // 0.1 come to 0.30000000000000004, which divides back into 3.0000000000000004.
    const { filteredData, crateSummary } = renderRows(
      [
        summaryRow("herbs", "KG", "2.1", "0.3"),
        summaryRow("cress", "KG", "0.25", "0.1"),
      ],
      true,
    );

    expect(totalOf(filteredData, "herbs")).toBe(`2,10 ${KG} - 7 ${PU}`);
    expect(totalOf(filteredData, "cress")).toBe(`0,30 ${KG} - 3 ${PU}`);
    expect(filteredData.find((row) => row.id === "cress")).toMatchObject({
      computed_total_amount: 0.3,
      computed_amount_pu: 3,
    });
    expect(crateSummary).toEqual([
      { key: "E2", crate_name: "E2", quantity: 10 },
    ]);
  });
});

describe("useHarvestingListData — the total beside the shares and the resellers", () => {
  const crates = (quantity: number) => [
    { key: "E2", crate_name: "E2", quantity },
  ];

  it("takes both sides' full PUs into the rounded-up total and the crates", () => {
    const { filteredData, crateSummary } = renderRows(
      [carrotsFor("15", "15", "30")],
      true,
    );

    for (const side of ["_share_content", "_order_content"]) {
      expect(totalOf(filteredData, "carrots", side)).toBe(
        `20,00 ${KG} - 2 ${PU}`,
      );
    }
    expect(totalOf(filteredData, "carrots")).toBe(`40,00 ${KG} - 4 ${PU}`);
    expect(crateSummary).toEqual(crates(4));
  });

  it("keeps the exact total without rounding up", () => {
    const { filteredData, crateSummary } = renderRows(
      [carrotsFor("15", "15", "30")],
      false,
    );

    expect(totalOf(filteredData, "carrots")).toBe(`30,00 ${KG} - 3,0 ${PU}`);
    expect(crateSummary).toEqual(crates(3));
  });

  it("rounds like the shares when there are no orders", () => {
    const { filteredData, crateSummary } = renderRows(
      [carrotsFor("15", "0", "15")],
      true,
    );

    expect(totalOf(filteredData, "carrots")).toBe(`20,00 ${KG} - 2 ${PU}`);
    expect(totalOf(filteredData, "carrots", "_order_content")).toBe("");
    expect(crateSummary).toEqual(crates(2));
  });

  it("keeps a total that needs more PUs than both sides together", () => {
    const { filteredData, crateSummary } = renderRows(
      // 15 KG more, entered for neither the shares nor the orders.
      [
        {
          ...carrotsFor("15", "15", "30"),
          additional_theoretical_harvest_amount: "15",
        },
      ],
      true,
    );

    expect(totalOf(filteredData, "carrots")).toBe(`50,00 ${KG} - 5 ${PU}`);
    expect(crateSummary).toEqual(crates(5));
  });

  it("counts the orders' crates when the stock covers the plan as a whole", () => {
    const { filteredData, crateSummary } = renderRows(
      [
        {
          ...carrotsFor("10", "30", "40"),
          theoretical_current_stock: "45",
          theoretical_current_stock_share_content: "45",
        },
      ],
      true,
    );

    expect(totalOf(filteredData, "carrots", "_share_content")).toBe("");
    expect(totalOf(filteredData, "carrots")).toBe(`30,00 ${KG} - 3 ${PU}`);
    expect(crateSummary).toEqual(crates(3));
  });

  it("keeps the orders' amount in the total when only the shares have stock", () => {
    const { filteredData, crateSummary } = renderRows(
      [
        {
          ...carrotsFor("10", "20", "30"),
          theoretical_current_stock: "25",
          theoretical_current_stock_share_content: "25",
        },
      ],
      false,
    );

    expect(totalOf(filteredData, "carrots", "_share_content")).toBe("");
    expect(totalOf(filteredData, "carrots", "_order_content")).toBe(
      `20,00 ${KG} - 2,0 ${PU}`,
    );
    expect(totalOf(filteredData, "carrots")).toBe(`20,00 ${KG} - 2,0 ${PU}`);
    expect(crateSummary).toEqual(crates(2));
  });

  it("leaves an amount out of the total that one side's correction takes back", () => {
    const { filteredData } = renderRows(
      [
        {
          ...carrotsFor("10", "20", "30"),
          additional_theoretical_harvest_amount: "-15",
          additional_theoretical_harvest_amount_share_content: "-15",
        },
      ],
      false,
    );

    expect(totalOf(filteredData, "carrots", "_share_content")).toBe("");
    expect(totalOf(filteredData, "carrots")).toBe(`20,00 ${KG} - 2,0 ${PU}`);
  });

  it("leaves an article without an amount per PU as it is", () => {
    const { filteredData, crateSummary } = renderRows(
      [{ ...carrotsFor("15", "15", "30"), amount_per_pu: null }],
      true,
    );

    expect(totalOf(filteredData, "carrots")).toBe(`30,00 ${KG}`);
    expect(crateSummary).toEqual([]);
  });
});

describe("useHarvestingListData — an amount the stock covers", () => {
  // 4.4 - 1.4 is 3.0000000000000004 in binary floating point.
  const lessAdditional = (additional: string) => ({
    ...summaryRow("carrots", "KG", "4.4", "10"),
    theoretical_current_stock: "1.4",
    theoretical_current_stock_share_content: "1.4",
    additional_theoretical_harvest_amount: additional,
    additional_theoretical_harvest_amount_share_content: additional,
  });

  it("writes no amount, and the team view and the printed sheet leave the row out", () => {
    const office = renderRows([lessAdditional("-3")], false);

    expect(office.filteredData).toHaveLength(1);
    expect(totalOf(office.filteredData, "carrots")).toBe("");
    expect(office.sheetRows).toEqual([]);
    expect(renderRows([lessAdditional("-3")], false, true).filteredData).toEqual([]);
  });

  it("keeps a real remainder", () => {
    const { filteredData, sheetRows } = renderRows(
      [{ ...lessAdditional("-2.99"), amount_per_pu: null }],
      false,
      true,
    );

    expect(totalOf(filteredData, "carrots")).toBe(`0,01 ${KG}`);
    expect(sheetRows.map((row) => row.key)).toEqual(["carrots"]);
  });
});

describe("useHarvestingListData — the per-PU hint", () => {
  it("writes the amount per PU at its unit's precision", () => {
    const { filteredData } = renderRows(
      [
        summaryRow("carrots", "KG", "20.3", "4.5"),
        summaryRow("pumpkins", "PCS", "12.5", "2.5"),
      ],
      false,
    );
    const hintOf = (id: string) =>
      filteredData.find((row) => row.id === id)?.computed_amount_per_pu_text;

    expect(hintOf("carrots")).toBe(`4,50 ${KG}/${PU}`);
    expect(hintOf("pumpkins")).toBe(`2,5 ${PCS}/${PU}`);
  });
});

describe("useHarvestingListData — the printed sheet's order", () => {
  it("lists the rows by plot, Field 2 before Field 10, then by bed, those without a bed or a plot last", () => {
    const onPlot = (id: string, plot: string | null, bed: number | null) => ({
      ...summaryRow(id, "KG", "5", "1"),
      forecast_plot_name: plot,
      forecast_bed_number: bed,
    });
    const { sheetRows } = renderRows(
      [
        onPlot("parsley", null, null),
        onPlot("kale", "Field 10", 1),
        onPlot("beans", "Field 2", null),
        onPlot("leeks", "Field 2", 10),
        onPlot("chard", "Field 2", 2),
      ],
      false,
    );

    expect(sheetRows.map((row) => [row.key, row.plot])).toEqual([
      ["chard", "Field 2"],
      ["leeks", "Field 2"],
      ["beans", "Field 2"],
      ["kale", "Field 10"],
      ["parsley", ""],
    ]);
  });
});
