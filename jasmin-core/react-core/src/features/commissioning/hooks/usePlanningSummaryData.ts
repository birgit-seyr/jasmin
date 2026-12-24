import { useCallback, useMemo } from "react";
import dayjs from "dayjs";
import type { TFunction } from "i18next";
import type { TargetWeightAverages } from "@shared/api/generated/models";
import type {
  SummaryRow,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  SUMMARY_ROW_STYLE,
  SUMMARY_ROW_STYLE_HIGHLIGHT,
} from "@shared/tables/summaryRowStyle";
import type { ShareArticleOption } from "./useShareArticles";
import type { ShareTypeVariationOption } from "./useShareTypeVariations";
import type { DeliveryDay } from "./columns/useDeliveryDayColumns";
import { kgPerRowUnit, pricePerRowUnit } from "../utils/planningRow";
import {
  dayCellKeys,
  dayVariationKey,
  WEEK_PLANNING_MODE,
  weekCellKey,
} from "./columns/columnKeys";

interface UsePlanningSummaryDataParams {
  shareDeliveryDays: DeliveryDay[];
  shareTypeVariations: ShareTypeVariationOption[];
  planningMode: string;
  data: TableRecord[];
  vegetables_and_fruits: ShareArticleOption[] | undefined;
  shareTypeVariationAmounts: Record<string, unknown> | null;
  // Passed in so the hook can assemble the ready-to-render ``summaryRows`` (kept
  // out of the page): translations, the currency suffix, and the averages
  // since each size's target weight.
  t: TFunction;
  currencySymbol: string;
  targetWeightAverages: TargetWeightAverages | null | undefined;
}

/**
 * Live total amount needed for a single delivery day on a single share-article row.
 *
 * Formula: Σ over variations of (subscribers in that variation × amount per subscriber).
 * Mirrors the backend's planned-amount calculation but runs against the
 * in-edit values from `Form.useWatch` (passed in as `record`), so the
 * display updates as the user types without waiting for save.
 *
 * Handles basic / tours / stations by iterating the right subkey shape for
 * each. Per week, every day of `shareDeliveryDays` takes the size's one week
 * amount (`weekCellKey`), which the other days' cells get only on save.
 */
export function computePlannedAmountForDay(
  record: Record<string, unknown>,
  deliveryDay: DeliveryDay,
  shareTypeVariations: ShareTypeVariationOption[],
  shareTypeVariationAmountsSummary: Record<string, string>,
  planningMode: string,
  shareDeliveryDays: DeliveryDay[],
): number {
  let total = 0;
  for (const variation of shareTypeVariations) {
    const weekKey =
      planningMode === WEEK_PLANNING_MODE
        ? weekCellKey(shareDeliveryDays, variation.id!)
        : null;
    for (const key of dayCellKeys(deliveryDay, variation.id!, planningMode)) {
      const count = Number(shareTypeVariationAmountsSummary[key]) || 0;
      const perShare = Number(record[weekKey ?? key]) || 0;
      total += count * perShare;
    }
  }
  return total;
}

export function usePlanningSummaryData({
  shareDeliveryDays,
  shareTypeVariations,
  planningMode,
  data,
  vegetables_and_fruits,
  shareTypeVariationAmounts,
  t,
  currencySymbol,
  targetWeightAverages,
}: UsePlanningSummaryDataParams) {
  const weekMode = planningMode === WEEK_PLANNING_MODE;
  // The (day, variation) cells the active planning mode edits, in column
  // order, each with its variation — the cells every summary row fills. Per
  // week, that is one cell per size (``weekCellKey``).
  const activeCells = useMemo(
    () =>
      weekMode
        ? shareTypeVariations.flatMap((variation: ShareTypeVariationOption) => {
            const key = weekCellKey(shareDeliveryDays, variation.id!);
            return key === null ? [] : [{ key, variation }];
          })
        : shareDeliveryDays.flatMap((deliveryDay) =>
            shareTypeVariations.flatMap((variation: ShareTypeVariationOption) =>
              dayCellKeys(deliveryDay, variation.id!, planningMode).map(
                (key) => ({ key, variation }),
              ),
            ),
          ),
    [shareDeliveryDays, shareTypeVariations, planningMode, weekMode],
  );

  const summaryColumns = useMemo(
    () => activeCells.map(({ key }) => key),
    [activeCells],
  );

  // Null until the counts have loaded, so nobody reads a missing count as no
  // shares.
  const shareTypeVariationAmountsSummary = useMemo(() => {
    if (!shareTypeVariationAmounts) {
      return null;
    }

    // Keyed by each day's own cells, which the days' planned totals count by;
    // per week those are the whole-day cells.
    const summary: Record<string, string> = {};
    shareDeliveryDays.forEach((deliveryDay) =>
      shareTypeVariations.forEach((variation) =>
        dayCellKeys(deliveryDay, variation.id!, planningMode).forEach((key) => {
          summary[key] = String(
            Math.round((shareTypeVariationAmounts[key] as number) || 0),
          );
        }),
      ),
    );
    return summary;
  }, [
    shareTypeVariationAmounts,
    shareDeliveryDays,
    shareTypeVariations,
    planningMode,
  ]);

  // The count row: per week, a size's cell counts its boxes of every day.
  const countRowData = useMemo(() => {
    if (!shareTypeVariationAmountsSummary) return {};
    if (!weekMode) return shareTypeVariationAmountsSummary;
    const counts: Record<string, string> = {};
    activeCells.forEach(({ key, variation }) => {
      counts[key] = String(
        shareDeliveryDays.reduce(
          (sum, deliveryDay) =>
            sum +
            Number(
              shareTypeVariationAmountsSummary[
                dayVariationKey({
                  dayId: deliveryDay.id!,
                  variationId: variation.id!,
                })
              ] ?? 0,
            ),
          0,
        ),
      );
    });
    return counts;
  }, [
    weekMode,
    activeCells,
    shareDeliveryDays,
    shareTypeVariationAmountsSummary,
  ]);

  const calculateDayVariationSums = useCallback(
    (tableData: TableRecord[]) => {
      const sums: Record<string, number> = {};

      // Only the active mode's own cells that some row carries: a row also
      // carries the other tiers and the `backup_…` cells that seed the
      // BackupModal.
      summaryColumns.forEach((dayVariationKey) => {
        if (!tableData.some((item) => dayVariationKey in item)) return;
        let sum = 0;

        tableData.forEach((item) => {
          const amount = parseFloat(String(item[dayVariationKey])) || 0;
          if (amount === 0) return;
          sum += amount * kgPerRowUnit(item);
        });

        sums[dayVariationKey] = sum;
      });

      return sums;
    },
    [summaryColumns],
  );

  const calculateDayVariationCounts = useCallback(
    (tableData: TableRecord[]) => {
      const totals: Record<string, number> = {};

      const priceMap = new Map(
        vegetables_and_fruits?.map((article: ShareArticleOption) => [
          article.id,
          article,
        ]) || [],
      );

      // Only the active mode's own cells that some row carries: a row also
      // carries the other tiers and the `backup_…` cells that seed the
      // BackupModal.
      summaryColumns.forEach((dayVariationKey) => {
        if (!tableData.some((item) => dayVariationKey in item)) return;
        let total = 0;

        tableData.forEach((item) => {
          const amount = parseFloat(String(item[dayVariationKey])) || 0;
          if (amount === 0) return;

          const article =
            typeof item.share_article === "string"
              ? priceMap.get(item.share_article)
              : undefined;
          const price = pricePerRowUnit(item, article);

          total += amount * price;
        });

        totals[dayVariationKey] = total;
      });

      return totals;
    },
    [summaryColumns, vegetables_and_fruits],
  );

  const dayVariationSums = useMemo(() => {
    return calculateDayVariationSums(data);
  }, [data, calculateDayVariationSums]);

  const dayVariationCounts = useMemo(() => {
    return calculateDayVariationCounts(data);
  }, [data, calculateDayVariationCounts]);

  const targetWeightSubData = useMemo(() => {
    const subData: Record<string, number> = {};
    activeCells.forEach(({ key, variation }) => {
      const targetWeight = parseFloat(variation.active_target_weight ?? "");
      if (targetWeight) subData[key] = targetWeight;
    });
    return subData;
  }, [activeCells]);

  // A size without a sum of article prices is compared with its net price
  // per delivery instead: the rows are priced net, too.
  const priceSumArticlesSubData = useMemo(() => {
    const subData: Record<string, number> = {};
    activeCells.forEach(({ key, variation }) => {
      const comparisonPrice = parseFloat(
        variation.active_price_sum_articles ?? variation.active_net_price_per_delivery ?? "",
      );
      if (comparisonPrice) subData[key] = comparisonPrice;
    });
    return subData;
  }, [activeCells]);

  // Under each size's average since its target weight: the ISO week that
  // weight began and the weeks averaged.
  const targetWeightSinceSubData = useMemo(() => {
    const subData: Record<string, string> = {};
    const periods = new Map(
      targetWeightAverages?.periods.map((period) => [
        period.share_type_variation,
        period,
      ]) ?? [],
    );
    activeCells.forEach(({ key, variation }) => {
      const period = periods.get(variation.id!);
      if (!period) return;
      const since = dayjs(period.since);
      subData[key] = t("commissioning.target_weight_average_since", {
        week: since.isoWeek(),
        year: since.isoWeekYear(),
        count: period.weeks,
      });
    });
    return subData;
  }, [activeCells, targetWeightAverages, t]);

  // Ready-to-render summary rows — assembled here (not in the page) so the two
  // amount rows, the price row and the average row share one definition and
  // one style source (SUMMARY_ROW_STYLE / _HIGHLIGHT). The page just gates them
  // behind its "show summary rows" toggle.
  const summaryRows = useMemo<SummaryRow[]>(
    () => [
      {
        columns: summaryColumns,
        label: t("commissioning.share_type_variation_amounts"),
        data: countRowData,
        style: SUMMARY_ROW_STYLE,
      },
      {
        columns: summaryColumns,
        label: t("commissioning.summary_label_harvest_share_planning"),
        subLabel: t("commissioning.predetermined_value"),
        data: dayVariationSums,
        suffix: "kg",
        subData: targetWeightSubData,
        subSuffix: "kg",
        style: SUMMARY_ROW_STYLE,
      },
      {
        columns: summaryColumns,
        label: t("commissioning.second_summary_label_harvest_share_planning"),
        subLabel: t("commissioning.predetermined_value"),
        data: dayVariationCounts,
        suffix: currencySymbol,
        subData: priceSumArticlesSubData,
        subSuffix: currencySymbol,
        style: SUMMARY_ROW_STYLE,
      },
      {
        columns: summaryColumns,
        label: t("commissioning.target_weight_average"),
        labelTooltip: t("tooltip.target_weight_average"),
        data: targetWeightAverages?.averages ?? {},
        suffix: "kg",
        subData: targetWeightSinceSubData,
        style: SUMMARY_ROW_STYLE_HIGHLIGHT,
      },
    ],
    [
      summaryColumns,
      countRowData,
      dayVariationSums,
      targetWeightSubData,
      dayVariationCounts,
      priceSumArticlesSubData,
      targetWeightAverages,
      targetWeightSinceSubData,
      currencySymbol,
      t,
    ],
  );

  return {
    shareTypeVariationAmountsSummary,
    dayVariationSums,
    dayVariationCounts,
    targetWeightSubData,
    priceSumArticlesSubData,
    summaryColumns,
    summaryRows,
  };
}
