/**
 * Data pipeline for the HarvestingList page.
 *
 * Owns everything between the API and the table rows:
 *
 *   summary query → row filter → computed amount fields (total /
 *   share_content / order_content variants) → optional round-up to
 *   full VPE → gardener filter+sort → crate summary aggregation and the
 *   printed sheet's rows
 *
 * plus the related-days / variations-totals wiring for the selected
 * harvest day. The page component only holds UI state (selected
 * year/week/day, view toggle) and rendering.
 */

import { useQueryClient } from "@tanstack/react-query";
import {
  activeAtDateForWeek,
  dateForWeekDayNumber,
  formatAmountForUnit,
  nextIsoWeek,
} from "@shared/utils";
import {
  formatPuCount,
  fullPuCount,
  withoutFloatNoise,
} from "@shared/utils/amountFormat";
import { useCallback, useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  getCommissioningDocumentationSummarySummaryRetrieveQueryKey,
  useCommissioningDocumentationSummarySummaryRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import { ShareTypeEnum } from "@shared/api/generated/models";
import type {
  CommissioningDocumentationSummarySummaryRetrieveParams,
  CommissioningSharesDeliveryDaysListParams,
} from "@shared/api/generated/models";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";
import { buildHarvestSheetRows } from "../utils/harvestSheet";
import { useAggregatedVariationsTotals } from "./useAggregatedVariationsTotals";
import type { DocumentationSummaryRecord } from "./useDocumentationSummaryPage";
import { useCurrentDays } from "./useCurrentDays";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import { useInvalidateAfterTableMutation } from "@hooks/useInvalidateAfterTableMutation";
import { useNumberFormat } from "@hooks/useNumberFormat";
import { useVegetableSizeOptions } from "@hooks/useVegetableSizeOptions";
import { useUnitOptions } from "@hooks/useUnitOptions";
import type { ShareDeliveryDayOption } from "./useShareDeliveryDays";
import { useShareDeliveryDays } from "./useShareDeliveryDays";

// "Field 2" before "Field 10".
const byPlotName = new Intl.Collator(undefined, { numeric: true }).compare;

const harvestedShareOptions: ReadonlySet<string> = new Set([
  ShareTypeEnum.HARVEST_SHARE,
  ShareTypeEnum.HARVEST_SHARE_FRUIT,
]);

function parseNumber(value: unknown): number {
  const num = parseFloat(value as string);
  return isNaN(num) ? 0 : num;
}

// Variants of the same calculation: share_content / order_content / total.
// Each variant has its own set of fields on the API record (suffixed) and
// its own set of computed fields. Looping over them keeps the math defined
// once instead of 3× copy/paste. The total comes last, as it adds up the
// other two.
const AMOUNT_VARIANTS = [
  { suffix: "_share_content", computedSuffix: "_share_content" },
  { suffix: "_order_content", computedSuffix: "_order_content" },
  { suffix: "", computedSuffix: "" },
] as const;

export interface CrateSummaryEntry {
  key: string;
  crate_name: string;
  quantity: number;
}

export function useHarvestingListData({
  selectedYear,
  selectedWeek,
  selectedDay,
  isPast,
  isGardenerView,
  roundUpToFullPU,
}: {
  selectedYear: number;
  selectedWeek: number;
  selectedDay: number | null;
  isPast: boolean;
  isGardenerView: boolean;
  roundUpToFullPU: boolean;
}) {
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const queryClient = useQueryClient();
  const { getUnitLabel } = useUnitOptions();
  const { format, separators } = useNumberFormat();
  const { getVegetableSizeLabel } = useVegetableSizeOptions();

  // ── Related days + variations totals for the selected harvest day ──

  // The selected week is the harvest's week.
  const harvestWeek = selectedWeek;
  const {
    getRelatedDays,
    isLoaded: daysLoaded,
    error: relatedDaysError,
    failed: relatedDaysFailed,
    refetch: refetchRelatedDays,
  } = useCurrentDays(harvestWeek, selectedYear);

  const deliveryDaysForHarvesting = useMemo(() => {
    if (!daysLoaded || selectedDay === null) {
      return [];
    }
    return getRelatedDays.getDeliveryDaysForHarvesting(selectedDay);
  }, [daysLoaded, getRelatedDays, selectedDay]);

  // A harvest on a later weekday than its delivery serves the next week's
  // delivery — Saturday's harvest for Monday — the rule by which the server
  // files such a harvest in the week before its delivery.
  const nextWeek = useMemo(
    () => nextIsoWeek(selectedYear, harvestWeek),
    [selectedYear, harvestWeek],
  );
  const deliveryWeekOf = useCallback(
    (deliveryDay: number) =>
      selectedDay !== null && selectedDay > deliveryDay
        ? nextWeek
        : { year: selectedYear, week: harvestWeek },
    [selectedDay, nextWeek, selectedYear, harvestWeek],
  );
  const deliveryDateOf = useCallback(
    (deliveryDay: number) => {
      const { year, week } = deliveryWeekOf(deliveryDay);
      return dateForWeekDayNumber(year, week, deliveryDay);
    },
    [deliveryWeekOf],
  );

  // Resolve all delivery_days for the selected harvest day to their DB ids,
  // each against the delivery days of its own week, so VariationsTotalsCard
  // can fetch & aggregate totals across them.
  const shareDeliveryDaysParams =
    useMemo<CommissioningSharesDeliveryDaysListParams>(
      () => ({ active_at_date: activeAtDateForWeek(selectedYear, harvestWeek) }),
      [selectedYear, harvestWeek],
    );
  const nextWeekShareDeliveryDaysParams =
    useMemo<CommissioningSharesDeliveryDaysListParams>(
      () => ({
        active_at_date: activeAtDateForWeek(nextWeek.year, nextWeek.week),
      }),
      [nextWeek],
    );
  const {
    shareDeliveryDays,
    pending: shareDeliveryDaysPending,
    error: shareDeliveryDaysError,
    failed: shareDeliveryDaysFailed,
    refetch: refetchShareDeliveryDays,
  } = useShareDeliveryDays(shareDeliveryDaysParams);
  const {
    shareDeliveryDays: nextWeekShareDeliveryDays,
    pending: nextWeekShareDeliveryDaysPending,
    error: nextWeekShareDeliveryDaysError,
    failed: nextWeekShareDeliveryDaysFailed,
    refetch: refetchNextWeekShareDeliveryDays,
  } = useShareDeliveryDays(nextWeekShareDeliveryDaysParams);
  const variationsTotalsFilters = useMemo(() => {
    if (deliveryDaysForHarvesting.length === 0) return undefined;
    const deliveryDays = deliveryDaysForHarvesting.flatMap((dayNumber) => {
      const { year, week } = deliveryWeekOf(dayNumber);
      const daysOfWeek =
        week === nextWeek.week && year === nextWeek.year
          ? nextWeekShareDeliveryDays
          : shareDeliveryDays;
      const match = daysOfWeek.find(
        (d: ShareDeliveryDayOption) =>
          Number(d.day_number) === Number(dayNumber),
      );
      return match?.id ? [{ id: match.id, year, delivery_week: week }] : [];
    });
    if (deliveryDays.length === 0) return undefined;
    return {
      year: selectedYear,
      delivery_week: harvestWeek,
      delivery_day: deliveryDays,
      sending_share_type_id: true,
      physical_share_type_variations: true,
    };
  }, [
    deliveryDaysForHarvesting,
    deliveryWeekOf,
    nextWeek,
    shareDeliveryDays,
    nextWeekShareDeliveryDays,
    selectedYear,
    harvestWeek,
  ]);

  // Same totals the on-screen ``VariationsTotalsCard`` shows; pulled here
  // raw (and filtered to non-zero, matching the card's hideZero default)
  // so the printed sheet's box counts are identical numbers. Both count only
  // the harvest shares (vegetables and fruit).
  const { entries: aggregatedVariationsTotals, loaded: totalsLoaded } =
    useAggregatedVariationsTotals(
      variationsTotalsFilters,
      harvestedShareOptions,
    );
  const variationsTotals = useMemo(
    () => aggregatedVariationsTotals.filter((v) => v.totalQuantity > 0),
    [aggregatedVariationsTotals],
  );

  // Without the related days or a week's delivery days the filters above lack
  // a delivery, which the totals can't tell from one that isn't there.
  const deliveryDaysFailed =
    relatedDaysFailed ||
    shareDeliveryDaysFailed ||
    nextWeekShareDeliveryDaysFailed;
  const retryDeliveryDays = () => {
    if (relatedDaysError) refetchRelatedDays();
    if (shareDeliveryDaysError) void refetchShareDeliveryDays();
    if (nextWeekShareDeliveryDaysError) void refetchNextWeekShareDeliveryDays();
  };
  const variationsTotalsReady =
    daysLoaded &&
    !shareDeliveryDaysPending &&
    !nextWeekShareDeliveryDaysPending &&
    !deliveryDaysFailed &&
    totalsLoaded;

  // ── Summary query + row pipeline ──

  const listParams =
    useMemo<CommissioningDocumentationSummarySummaryRetrieveParams>(
      () => ({
        year: selectedYear,
        delivery_week: selectedWeek,
        day_number: selectedDay!,
        is_past: isPast,
        model: "harvest",
        is_preparation_lists: true,
      }),
      [selectedYear, selectedWeek, isPast, selectedDay],
    );

  // ``isFetching`` drives the grid spinner: with the global
  // ``staleTime: 0`` a revisited year/week/day key has
  // ``isLoading === false``, so a refetch would otherwise render
  // stale rows with no indicator. ``loading`` (initial load only)
  // still gates the mobile card.
  const {
    data: rawData,
    isLoading: loading,
    isFetching,
    isError,
  } = useCommissioningDocumentationSummarySummaryRetrieve(listParams);

  const data = useMemo(() => {
    // Directional cast at the orval boundary: raw rows lack the table-only
    // ``key`` (EditableTable derives it from ``id``).
    const items = (rawData ?? []) as DocumentationSummaryRecord[];
    return items.filter(
      (item) =>
        !!(
          item.theoretical_harvest_amount ||
          item.additional_theoretical_harvest_amount ||
          item.harvest_amount
        ),
    );
  }, [rawData]);

  const invalidateData = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey:
        getCommissioningDocumentationSummarySummaryRetrieveQueryKey(listParams),
    });
  }, [queryClient, listParams]);
  const { onDeleteSuccess } = useInvalidateAfterTableMutation(invalidateData);

  // Save returns an ``AdditionalTheoretical*`` row; the list is the
  // joined summary shape. The optimistic-add can't reconcile that —
  // explicit invalidate so the new row appears in the right shape.
  // See CleaningList.tsx for the same rationale.
  const onSaveSuccess = useCallback(() => {
    invalidateData();
  }, [invalidateData]);

  const processedData = useMemo(() => {
    return data.map((record) => {
      const unitLabel = getUnitLabel(record.unit as string);
      const puLabel = t("commissioning.pu");
      const amountPerPu = parseNumber(record.amount_per_pu);
      const computed: Record<string, unknown> = {};
      // What the stock of one side leaves over doesn't serve the other, so the
      // total adds up both sides instead of taking off the whole stock.
      const bothSides = { toHarvest: 0, additional: 0, total: 0 };

      for (const { suffix, computedSuffix } of AMOUNT_VARIANTS) {
        const theoretical = parseNumber(
          record[`theoretical_harvest_amount${suffix}`],
        );
        const inStock = parseNumber(
          record[`theoretical_current_stock${suffix}`],
        );
        const additional = parseNumber(
          record[`additional_theoretical_harvest_amount${suffix}`],
        );

        const stillInStock = Math.max(inStock, 0);
        const isTotal = suffix === "";
        const toHarvest = isTotal
          ? withoutFloatNoise(bothSides.toHarvest)
          : Math.max(withoutFloatNoise(theoretical - stillInStock), 0);
        // A correction that belongs to neither side counts in the total only.
        const beforeCorrection = isTotal
          ? bothSides.total - bothSides.additional
          : toHarvest;
        const total = Math.max(
          withoutFloatNoise(beforeCorrection + additional),
          0,
        );
        bothSides.toHarvest += toHarvest;
        bothSides.additional += additional;
        bothSides.total += total;

        const amountPu =
          amountPerPu > 0 && total > 0
            ? withoutFloatNoise(total / amountPerPu)
            : 0;

        const totalText = total
          ? `${formatAmountForUnit(total, record.unit as string, format)} ${unitLabel}`
          : "";
        const amountPuText =
          amountPu > 0 ? `${formatPuCount(amountPu, format)} ${puLabel}` : "";
        const combined = [totalText, amountPuText].filter(Boolean).join(" - ");

        computed[`computed_still_in_stock${computedSuffix}`] = stillInStock;
        computed[`computed_to_harvest${computedSuffix}`] = toHarvest;
        computed[`computed_total_amount${computedSuffix}`] = total;
        computed[`computed_amount_pu${computedSuffix}`] = amountPu;
        computed[`computed_amount_combined${computedSuffix}`] = combined;
        computed[`computed_total_amount_text${computedSuffix}`] = totalText;
        computed[`computed_amount_pu_text${computedSuffix}`] = amountPuText;
      }

      const amountPerPuText =
        amountPerPu > 0
          ? `${formatAmountForUnit(amountPerPu, record.unit as string, format)} ${unitLabel}/${puLabel}`
          : "";

      const noteParts: string[] = [];
      if (record.note) noteParts.push(record.note as string);
      if (record.forecast_note) noteParts.push(record.forecast_note as string);

      const sizeLabel =
        record.size && record.size !== "M"
          ? ` (${getVegetableSizeLabel(record.size as string)})`
          : "";

      return {
        ...record,
        ...computed,
        computed_amount_per_pu: amountPerPu,
        computed_amount_per_pu_text: amountPerPuText,
        computed_article_with_size: `${record.share_article_name}${sizeLabel}`,
        computed_note_line: noteParts.join(", "),
        computed_unit_label: unitLabel,
      } as TableRecord;
    });
  }, [data, getUnitLabel, getVegetableSizeLabel, t, format]);

  const roundedData = useMemo(() => {
    if (!roundUpToFullPU) return processedData;
    const puLabel = t("commissioning.pu");
    return processedData.map((record) => {
      const amountPerPu = record.computed_amount_per_pu as number;
      if (!(amountPerPu > 0)) return record;
      const unitLabel = record.computed_unit_label as string;
      const unit = record.unit as string;
      const updates: Record<string, unknown> = {};
      // The boxes and the shops fill their last crate separately, so the total
      // takes at least both sides' crates.
      let sidesPu = 0;
      for (const suffix of ["_share_content", "_order_content", ""] as const) {
        const total = record[`computed_total_amount${suffix}`] as number;
        const fullPu = total > 0 ? fullPuCount(total, amountPerPu) : 0;
        const roundedPu = suffix === "" ? Math.max(fullPu, sidesPu) : fullPu;
        if (roundedPu === 0) continue;
        if (suffix !== "") sidesPu += fullPu;
        const roundedTotal = withoutFloatNoise(roundedPu * amountPerPu);
        const totalText = `${formatAmountForUnit(roundedTotal, unit, format)} ${unitLabel}`;
        const puText = `${format(roundedPu, 0)} ${puLabel}`;
        updates[`computed_total_amount${suffix}`] = roundedTotal;
        updates[`computed_amount_pu${suffix}`] = roundedPu;
        updates[`computed_total_amount_text${suffix}`] = totalText;
        updates[`computed_amount_pu_text${suffix}`] = puText;
        updates[`computed_amount_combined${suffix}`] =
          `${totalText} - ${puText}`;
      }
      return { ...record, ...updates } as TableRecord;
    });
  }, [processedData, roundUpToFullPU, t, format]);

  // Filter + sort used by the gardener view AND by the printed sheet. Drops
  // rows where there's nothing to harvest so the gardener doesn't see a wall
  // of empty "—" cells.
  const applyGardenerFilter = useCallback(
    (rows: TableRecord[]): TableRecord[] => {
      const filtered = rows.filter((record) => {
        const shareContentAmount =
          record.computed_amount_combined_share_content;
        const orderContentAmount =
          record.computed_amount_combined_order_content;
        const combinedAmount = record.computed_amount_combined;

        const hasShareContent = !!shareContentAmount;
        const hasOrderContent = !!orderContentAmount;
        const hasCombinedAmount = !!combinedAmount;

        return hasShareContent || hasOrderContent || hasCombinedAmount;
      });

      // By plot name, the rows without a plot last; within a plot by bed, the
      // rows without a bed last.
      return [...filtered].sort((a, b) => {
        const plotA = (a.forecast_plot_name as string) || "";
        const plotB = (b.forecast_plot_name as string) || "";
        const byPlot =
          Number(plotA === "") - Number(plotB === "") ||
          byPlotName(plotA, plotB);
        if (byPlot !== 0) return byPlot;
        const bedA = (a.forecast_bed_number as number | null) ?? Infinity;
        const bedB = (b.forecast_bed_number as number | null) ?? Infinity;
        return bedA === bedB ? 0 : bedA < bedB ? -1 : 1;
      });
    },
    [],
  );

  const filteredData = useMemo(() => {
    return isGardenerView ? applyGardenerFilter(roundedData) : roundedData;
  }, [roundedData, isGardenerView, applyGardenerFilter]);

  // The printed sheet lists what there is to harvest in the gardener view's
  // order — by plot, then bed — whichever view is on screen.
  const sheetRows = useMemo(
    () =>
      buildHarvestSheetRows(
        applyGardenerFilter(roundedData),
        { format, decimalChar: separators.decimalChar, roundUpToFullPU },
        tenantT,
      ),
    [
      roundedData,
      applyGardenerFilter,
      format,
      separators.decimalChar,
      roundUpToFullPU,
      tenantT,
    ],
  );

  // Pre-compute which record IDs start a new plot group (for mobile headers)
  // Uses record.id because EditableTable remaps key to id internally
  // A list without any plot has no groups to head.
  const plotGroupFirstIds = useMemo(() => {
    const ids = new Set<unknown>();
    if (!filteredData.some((record) => record.forecast_plot_name)) return ids;
    let lastPlot: string | null = null;
    for (const record of filteredData) {
      const plot = (record.forecast_plot_name as string) || "";
      if (plot !== lastPlot) {
        ids.add(record.id);
        lastPlot = plot;
      }
    }
    return ids;
  }, [filteredData]);

  const crateSummary = useMemo<CrateSummaryEntry[]>(() => {
    const crateMap = new Map<string, number>();

    roundedData.forEach((record) => {
      if (
        (record.computed_total_amount as number) > 0 &&
        (record.computed_amount_per_pu as number) > 0 &&
        record.harvesting_crate_name &&
        record.harvesting_crate_name !== "-"
      ) {
        const amountPu = fullPuCount(
          record.computed_total_amount as number,
          record.computed_amount_per_pu as number,
        );
        const crateName = record.harvesting_crate_name as string;
        crateMap.set(crateName, (crateMap.get(crateName) ?? 0) + amountPu);
      }
    });

    return Array.from(crateMap.entries())
      .map(([crateName, quantity]) => ({
        key: crateName,
        crate_name: crateName,
        quantity: quantity,
      }))
      .sort((a, b) => a.crate_name.localeCompare(b.crate_name));
  }, [roundedData]);

  return {
    loading,
    isFetching,
    isError,
    filteredData,
    sheetRows,
    plotGroupFirstIds,
    crateSummary,
    deliveryDaysForHarvesting,
    deliveryDateOf,
    deliveryDaysFailed,
    retryDeliveryDays,
    variationsTotalsFilters,
    harvestedShareOptions,
    variationsTotals,
    variationsTotalsReady,
    invalidateData,
    onSaveSuccess,
    onDeleteSuccess,
  };
}
