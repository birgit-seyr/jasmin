import type { TFunction } from "i18next";
import { describe, expect, it } from "vitest";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";
import { formatNumber } from "@shared/utils/numberFormat";
import { buildHarvestSheetRows, groupHarvestSheetByPlot } from "../harvestSheet";

const german = {
  format: (value: number, decimals: number) =>
    formatNumber(value, decimals, "de-DE"),
  decimalChar: ",",
  roundUpToFullPU: false,
};

const t = ((key: string) => `farm:${key}`) as unknown as TFunction;

/** A harvest list row as ``useHarvestingListData`` computes it. */
const record = (fields: Partial<TableRecord> = {}): TableRecord => ({
  key: "row",
  id: "row",
  share_article_name: "Carrots",
  size: "M",
  forecast_plot_name: null,
  forecast_bed_number: null,
  unit: "KG",
  computed_total_amount_share_content: 0,
  computed_amount_pu_share_content: 0,
  computed_total_amount_order_content: 0,
  computed_amount_pu_order_content: 0,
  computed_amount_per_pu: 0,
  harvesting_crate_name: null,
  computed_note_line: "",
  ...fields,
});

describe("groupHarvestSheetByPlot", () => {
  it("groups the rows by plot, the plots and their rows in the order the rows come", () => {
    const rows = buildHarvestSheetRows(
      [
        record({ id: "parsley" }),
        record({ id: "kale", forecast_plot_name: "Field 10", forecast_bed_number: 1 }),
        record({ id: "leeks", forecast_plot_name: "Field 2", forecast_bed_number: 10 }),
        record({ id: "beans", forecast_plot_name: "Field 2" }),
        record({ id: "chard", forecast_plot_name: "Field 2", forecast_bed_number: 2 }),
      ],
      german,
      t,
    );

    expect(
      groupHarvestSheetByPlot(rows).map(({ plot, rows: plotRows }) => [
        plot,
        plotRows.map((row) => row.key),
      ]),
    ).toEqual([
      ["", ["parsley"]],
      ["Field 10", ["kale"]],
      ["Field 2", ["leeks", "beans", "chard"]],
    ]);
  });
});

describe("buildHarvestSheetRows", () => {
  it("keeps the rows in their order, each with its plot and bed, empty where the forecast names none", () => {
    const rows = buildHarvestSheetRows(
      [
        record({ id: "parsley" }),
        record({ id: "lettuce", forecast_plot_name: "Field A", forecast_bed_number: 1 }),
        record({ id: "carrots", forecast_plot_name: "Field A", forecast_bed_number: 3 }),
        record({ id: "leeks", forecast_plot_name: "Field B" }),
      ],
      german,
      t,
    );

    expect(rows.map(({ key, plot, bed }) => [key, plot, bed])).toEqual([
      ["parsley", "", ""],
      ["lettuce", "Field A", "1"],
      ["carrots", "Field A", "3"],
      ["leeks", "Field B", ""],
    ]);
  });

  it("writes the shares' and the resellers' amounts at the unit's precision, cut at the decimal mark, with their PUs", () => {
    const rows = buildHarvestSheetRows(
      [
        record({
          computed_total_amount_share_content: 1250.5,
          computed_amount_pu_share_content: 125.1,
          computed_total_amount_order_content: 20,
          computed_amount_pu_order_content: 2,
          computed_amount_per_pu: 10,
        }),
        record({
          id: "radishes",
          unit: "BUNCH",
          computed_total_amount_share_content: 15,
        }),
      ],
      german,
      t,
    );

    expect(rows[0]).toMatchObject({
      unitLabel: "farm:commissioning.units.kg",
      shares: { amount: { whole: "1.250", fraction: ",50" }, packagingUnits: "125,1" },
      resellers: { amount: { whole: "20", fraction: ",00" }, packagingUnits: "2,0" },
      amountPerPu: { whole: "10", fraction: ",00" },
    });
    // Without a PU there is no PU count and no amount per PU; nothing for the
    // resellers is no amount.
    expect(rows[1]).toMatchObject({
      unitLabel: "farm:commissioning.units.bunch",
      shares: { amount: { whole: "15", fraction: ",0" }, packagingUnits: "" },
      resellers: null,
      amountPerPu: null,
    });
  });

  it("writes the PUs whole once the list rounds up to full PUs", () => {
    const rows = buildHarvestSheetRows(
      [
        record({
          computed_total_amount_share_content: 30,
          computed_amount_pu_share_content: 3,
          computed_amount_per_pu: 10,
        }),
      ],
      { ...german, roundUpToFullPU: true },
      t,
    );

    expect(rows[0]!.shares).toEqual({
      amount: { whole: "30", fraction: ",00" },
      packagingUnits: "3",
    });
  });

  it("cuts at the tenant's own decimal mark", () => {
    const rows = buildHarvestSheetRows(
      [record({ computed_total_amount_share_content: 1250.5 })],
      {
        format: (value, decimals) => formatNumber(value, decimals, "en-US"),
        decimalChar: ".",
        roundUpToFullPU: false,
      },
      t,
    );

    expect(rows[0]!.shares?.amount).toEqual({ whole: "1,250", fraction: ".50" });
  });

  it("carries the article with a size other than medium in the sheet's language, the crate and the note, empty where the row has none", () => {
    const rows = buildHarvestSheetRows(
      [
        record({
          share_article_name: "Lettuce",
          size: "L",
          harvesting_crate_name: "E1",
          computed_note_line: "Pull by hand, Early variety",
        }),
        record({ id: "bare" }),
      ],
      german,
      t,
    );

    expect(rows[0]).toMatchObject({
      article: "Lettuce (farm:commissioning.large)",
      crate: "E1",
      note: "Pull by hand, Early variety",
    });
    expect(rows[1]).toMatchObject({ article: "Carrots", crate: "", note: "" });
  });
});
