import { renderHook } from "@testing-library/react";
import type { TFunction } from "i18next";
import { describe, expect, it } from "vitest";
import type { TargetWeightAverages } from "@shared/api/generated/models";

import { makeShareArticle } from "@/test/modelFixtures";

import { usePlanningSummaryData } from "../usePlanningSummaryData";
import type { ShareArticleOption } from "../useShareArticles";
import {
  friday,
  large,
  tuesday,
} from "../columns/__tests__/useDeliveryDayColumns.fixtures";

const cell = "day_day-tue_variation_var-l";

const summaryFor = (
  data: Record<string, unknown>[],
  articles: ShareArticleOption[] = [],
  targetWeightAverages: TargetWeightAverages | null = null,
) =>
  renderHook(() =>
    usePlanningSummaryData({
      shareDeliveryDays: [tuesday],
      shareTypeVariations: [large],
      planningMode: "basic",
      data: data.map((row, index) => ({ key: `row-${index}`, ...row })),
      vegetables_and_fruits: articles,
      shareTypeVariationAmounts: null,
      t: ((key: string, options?: Record<string, unknown>) =>
        options ? `${key} ${JSON.stringify(options)}` : key) as unknown as TFunction,
      currencySymbol: "€",
      targetWeightAverages,
    }),
  ).result.current;

const sumsFor = (data: Record<string, unknown>[]) =>
  summaryFor(data).dayVariationSums[cell];

const carrots: ShareArticleOption = {
  ...makeShareArticle({
    id: "carrots",
    name: "Carrots",
    default_movement_unit: "KG",
    net_price_for_boxes_kg: "2.50",
    net_price_for_boxes_pieces: "0.80",
    net_price_for_boxes_bunch: "1.20",
  }),
  value: "carrots",
  label: "Carrots",
};

const pricesFor = (data: Record<string, unknown>[]) =>
  summaryFor(data, [carrots]).dayVariationCounts[cell];

describe("usePlanningSummaryData share counts", () => {
  it("has no counts, rather than zero shares, until they have loaded", () => {
    const summary = summaryFor([{ unit: "KG", size: "M", [cell]: 2 }]);

    expect(summary.shareTypeVariationAmountsSummary).toBeNull();
    expect(summary.summaryRows[0]?.data).toEqual({});
  });
});

describe("usePlanningSummaryData kilo sums", () => {
  it("adds kilos as they are and weighs pieces and bunches by size", () => {
    expect(
      sumsFor([
        { unit: "KG", size: "M", [cell]: 2 },
        { unit: "PCS", size: "S", kg_per_piece_S: "0.100", [cell]: 3 },
        { unit: "PCS", size: "L", kg_per_piece_L: "0.300", [cell]: 1 },
        { unit: "BUNCH", size: "M", kg_per_bunch_M: "0.500", [cell]: 2 },
      ]),
    ).toBeCloseTo(2 + 0.3 + 0.3 + 1);
  });

  it("weighs by the row's own weight before the article's", () => {
    expect(
      sumsFor([
        {
          unit: "PCS",
          size: "M",
          kg_per_piece: "0.250",
          kg_per_piece_M: "0.200",
          [cell]: 4,
        },
      ]),
    ).toBe(1);
  });

  it("leaves out a row whose weight is unknown", () => {
    expect(sumsFor([{ unit: "BUNCH", size: "M", [cell]: 4 }])).toBe(0);
  });
});

describe("usePlanningSummaryData average since the target weight", () => {
  const rowOf = (targetWeightAverages: TargetWeightAverages | null) =>
    summaryFor([], [], targetWeightAverages).summaryRows.find(
      (row) => row.label === "commissioning.target_weight_average",
    )!;

  it("shows each size's average with the week its weight began", () => {
    const row = rowOf({
      averages: { [cell]: 5.25 },
      periods: [
        {
          share_type_variation: "var-l",
          target_weight: "3.000",
          since: "2025-03-31",
          weeks: 12,
        },
      ],
    });

    expect(row.labelTooltip).toBe("tooltip.target_weight_average");
    expect(row.data[cell]).toBe(5.25);
    expect(row.subData?.[cell]).toBe(
      'commissioning.target_weight_average_since {"week":14,"year":2025,"count":12}',
    );
  });

  it("leaves a size without a target weight empty", () => {
    const row = rowOf({ averages: {}, periods: [] });

    expect(row.data[cell]).toBeUndefined();
    expect(row.subData?.[cell]).toBeUndefined();
  });
});

describe("usePlanningSummaryData prices", () => {
  it("prices each unit by the article's net box price for it", () => {
    expect(
      pricesFor([
        { share_article: "carrots", unit: "KG", [cell]: 2 },
        { share_article: "carrots", unit: "PCS", [cell]: 5 },
        { share_article: "carrots", unit: "BUNCH", [cell]: 1 },
      ]),
    ).toBeCloseTo(2 * 2.5 + 5 * 0.8 + 1.2);
  });

  it("prices by the row's own price before the article's", () => {
    expect(
      pricesFor([
        { share_article: "carrots", unit: "KG", price_per_unit: "4.00", [cell]: 2 },
        { share_article: "unknown", unit: "KG", price_per_unit: "1.50", [cell]: 2 },
      ]),
    ).toBe(11);
  });

  it("leaves out a row without a known article or a priced unit", () => {
    expect(
      pricesFor([
        { share_article: "unknown", unit: "KG", [cell]: 2 },
        { share_article: "carrots", unit: "L", [cell]: 3 },
      ]),
    ).toBe(0);
  });
});

describe("usePlanningSummaryData per week", () => {
  it("counts every day's boxes of a size in its week cell", () => {
    const { summaryRows } = renderHook(() =>
      usePlanningSummaryData({
        shareDeliveryDays: [tuesday, friday],
        shareTypeVariations: [large],
        planningMode: "weeks",
        data: [],
        vegetables_and_fruits: [],
        shareTypeVariationAmounts: {
          [cell]: 3,
          "day_day-fri_variation_var-l": 4,
        },
        t: ((key: string) => key) as unknown as TFunction,
        currencySymbol: "€",
        targetWeightAverages: null,
      }),
    ).result.current;

    const countRow = summaryRows.find(
      (row) => row.label === "commissioning.share_type_variation_amounts",
    )!;
    expect(countRow.data).toEqual({ [cell]: "7" });
  });
});

describe("usePlanningSummaryData comparison price", () => {
  const comparisonPriceFor = (prices: {
    active_price_sum_articles: string | null;
    active_net_price_per_delivery: string | null;
  }) =>
    renderHook(() =>
      usePlanningSummaryData({
        shareDeliveryDays: [tuesday],
        shareTypeVariations: [{ ...large, ...prices }],
        planningMode: "basic",
        data: [],
        vegetables_and_fruits: [],
        shareTypeVariationAmounts: null,
        t: ((key: string) => key) as unknown as TFunction,
        currencySymbol: "€",
        targetWeightAverages: null,
      }),
    ).result.current.priceSumArticlesSubData[cell];

  it("compares with the sum of article prices", () => {
    expect(
      comparisonPriceFor({
        active_price_sum_articles: "18.50",
        active_net_price_per_delivery: "20.56",
      }),
    ).toBe(18.5);
  });

  it("compares with the net price per delivery where the sum is missing", () => {
    expect(
      comparisonPriceFor({
        active_price_sum_articles: null,
        active_net_price_per_delivery: "20.56",
      }),
    ).toBe(20.56);
  });

  it("keeps a sum of article prices of zero rather than falling back", () => {
    expect(
      comparisonPriceFor({
        active_price_sum_articles: "0.00",
        active_net_price_per_delivery: "20.56",
      }),
    ).toBeUndefined();
  });

  it("leaves a size without either price empty", () => {
    expect(
      comparisonPriceFor({
        active_price_sum_articles: null,
        active_net_price_per_delivery: null,
      }),
    ).toBeUndefined();
  });
});
