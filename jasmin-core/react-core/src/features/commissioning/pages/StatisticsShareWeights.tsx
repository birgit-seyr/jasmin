import { Card, Spin, Typography } from "antd";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  useCommissioningShareWeightsByWeekList,
  useCommissioningShareWeightsSummaryList,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  ShareWeightsByWeek,
  ShareWeightsSummary,
} from "@shared/api/generated/models";
import { useIsDarkTheme } from "@shared/contexts/LocaleContext";
import { loadStateOf } from "@features/members/utils/loadState";
import { ExplainerText, LoadFailedAlert, PageHeader } from "@shared/ui";
import StatsBarChart from "@shared/ui/StatsBarChart";
import type { StatsBarSeries } from "@shared/ui/StatsBarChart";
import {
  colorRamp,
  formatWeekKey,
  termWeekKeys,
  VARIATION_PALETTE,
  VARIATION_PALETTE_DARK,
  variationLabel,
} from "@shared/utils";
import {
  useNumberFormat,
  useShareTypeVariationSizeOptions,
} from "@hooks/index";
import ShareWeightsSummaryTable from "../components/ShareWeightsSummaryTable";
import StatisticsRangePicker from "../components/StatisticsRangePicker";
import { useStatisticsRange } from "../hooks/useStatisticsRange";

const { Text } = Typography;

/** One line of the chart: a size of a share type. A variation succeeding
 *  another of the same size within the range continues its line, as the
 *  share-weights CSV export keeps one column per share type and size. */
interface SizeSeries {
  /** The size's first variation in the server's order, which places the line
   *  and gives it its id. */
  first: ShareWeightsByWeek;
  /** The size's last delivery in the range, whose name the line goes by. */
  last: ShareWeightsByWeek;
  pointsByWeek: Map<string, ShareWeightsByWeek[]>;
}

/** Share types are told apart by name, as in the export; by id where a share
 *  type has none. */
const shareTypeKey = (point: ShareWeightsByWeek) =>
  point.share_type_name || point.share_type;

/** The sizes the range delivered, in the server's order (``variation_rank``). */
function sizeSeriesOf(points: ShareWeightsByWeek[]): SizeSeries[] {
  const bySize = new Map<string, SizeSeries>();
  const ordered = [...points].sort((a, b) => a.variation_rank - b.variation_rank);
  for (const point of ordered) {
    const key = `${shareTypeKey(point)}\u0000${point.size}`;
    const size = bySize.get(key) ?? {
      first: point,
      last: point,
      pointsByWeek: new Map(),
    };
    bySize.set(key, size);
    if (
      point.year > size.last.year ||
      (point.year === size.last.year && point.week > size.last.week)
    ) {
      size.last = point;
    }
    const weekKey = `${point.year}-${point.week}`;
    size.pointsByWeek.set(weekKey, [
      ...(size.pointsByWeek.get(weekKey) ?? []),
      point,
    ]);
  }
  return [...bySize.values()];
}

/** A size's average in a week: the mean over the weighed shares of its
 *  variations delivered that week; null when none was weighed. */
function weekAverage(points: ShareWeightsByWeek[] | undefined): number | null {
  let total = 0;
  let weighed = 0;
  for (const point of points ?? []) {
    if (point.average_weight === null) continue;
    total += Number(point.average_weight) * point.weighed_shares;
    weighed += point.weighed_shares;
  }
  return weighed > 0 ? total / weighed : null;
}

/** A size's target in every week of the range: that week's variation's, and
 *  in a week without a delivery the one before (before the first delivery,
 *  the first one). The line so runs through the whole range, a size delivered
 *  in one week alone included, and steps where the target or a successor
 *  variation changes it. */
function weekTargets(size: SizeSeries, weekKeys: string[]): (number | null)[] {
  const delivered = weekKeys.map((weekKey) => {
    const point = size.pointsByWeek.get(weekKey)?.[0];
    if (point === undefined) return undefined;
    return point.target_weight === null ? null : Number(point.target_weight);
  });
  let carried = delivered.find((target) => target !== undefined) ?? null;
  return delivered.map((target) => {
    if (target !== undefined) carried = target;
    return carried;
  });
}

/**
 * Office overview of the share weights: per ISO week over a date range, the
 * average weight of the weighed shares of each size of a share type packed in
 * boxes as a bar, with the size's target weight as a dashed line in the bar's
 * colour across the whole range. Each share type takes one hue of the
 * variation palette, its sizes shades of it; bars and legend follow the
 * server's order (``share_type_rank``, ``variation_rank``). Laid out like
 * the purchase statistics; the averages come from the weights recorded under
 * the boxes packing list, aggregated server-side (``share_weights_by_week``).
 * Below the chart, each size's figures for the whole range: its weighed
 * boxes, their average and spread, and how far they were over or under their
 * targets in sum (``share_weights_summary``).
 */
export default function StatisticsShareWeights() {
  const { t } = useTranslation();
  const { format } = useNumberFormat();
  const { getShareTypeVariationSizeLabel } = useShareTypeVariationSizeOptions();
  const isDark = useIsDarkTheme();
  const { range, setRange, params } = useStatisticsRange();

  // Gated on ``range`` so we never fire with empty date params.
  const byWeekQuery = useCommissioningShareWeightsByWeekList(params, {
    query: { enabled: !!range },
  });
  const summaryQuery = useCommissioningShareWeightsSummaryList(params, {
    query: { enabled: !!range },
  });
  const { data: rawData } = byWeekQuery;
  const { data: summary } = summaryQuery;
  const queries = [byWeekQuery, summaryQuery];
  const retryLoad = () => {
    for (const query of queries) if (query.isError) void query.refetch();
  };

  const { chartData, series, colorByVariation } = useMemo(() => {
    const sizes = sizeSeriesOf((rawData ?? []) as ShareWeightsByWeek[]);

    // Each share type takes one hue of the palette, its sizes shades of it.
    const palette = isDark ? VARIATION_PALETTE_DARK : VARIATION_PALETTE;
    const sizesByShareType = new Map<string, SizeSeries[]>();
    for (const size of sizes) {
      const key = shareTypeKey(size.first);
      sizesByShareType.set(key, [...(sizesByShareType.get(key) ?? []), size]);
    }
    const colorOf = new Map<SizeSeries, string>();
    for (const group of sizesByShareType.values()) {
      const [firstSize] = group;
      if (!firstSize) continue;
      const base = palette[firstSize.first.share_type_rank % palette.length]!;
      colorRamp(base, group.length, isDark).forEach((color, index) => {
        const size = group[index];
        if (size) colorOf.set(size, color);
      });
    }

    // Bare ISO week number on the x-axis — "week/year" once the range spans
    // years, so the two weeks numbered 1 around a New Year stay apart. A week
    // nobody weighed, or that delivered nothing, holds a null average and
    // draws no bar.
    const weekKeys = range ? termWeekKeys(range[0], range[1]) : [];
    const spansYears =
      new Set(weekKeys.map((weekKey) => weekKey.split("-")[0])).size > 1;
    const weekRows = weekKeys.map((weekKey) => ({
      weekKey,
      row: {
        key: weekKey,
        label: spansYears
          ? formatWeekKey(weekKey)
          : Number(weekKey.split("-")[1]),
      } as Record<string, string | number | null>,
    }));
    const chartData = weekRows.map(({ row }) => row);

    const series: StatsBarSeries[] = sizes.flatMap((size) => {
      const id = size.first.share_type_variation;
      const targets = weekTargets(size, weekKeys);
      weekRows.forEach(({ weekKey, row }, index) => {
        row[`average_${id}`] = weekAverage(size.pointsByWeek.get(weekKey));
        row[`target_${id}`] = targets[index] ?? null;
      });
      const label = variationLabel(
        size.first.share_type_name,
        getShareTypeVariationSizeLabel(size.first.size, size.last.size_name),
      );
      const color = colorOf.get(size) ?? palette[0];
      return [
        { id: `average_${id}`, label, color },
        {
          id: `target_${id}`,
          label: t("commissioning.statistics_share_weights_target_of", {
            label,
          }),
          color,
          reference: true,
        },
      ];
    });
    // The summary table's rows carry the id of each size's first variation,
    // as the chart's series do.
    const colorByVariation = new Map(
      sizes.map((size) => [
        size.first.share_type_variation,
        colorOf.get(size) ?? palette[0],
      ]),
    );
    return { chartData, series, colorByVariation };
  }, [rawData, range, isDark, getShareTypeVariationSizeLabel, t]);

  return (
    <div>
      <PageHeader title={t("commissioning.statistics_share_weights")} />

      <Spin spinning={queries.some((query) => query.isLoading)}>
        <StatisticsRangePicker
          value={range}
          onChange={setRange}
          ariaLabel={t("commissioning.statistics_share_weights_date_range")}
        />

        {loadStateOf(...queries) === "failed" ? (
          <div className="mt-1em">
            <LoadFailedAlert onRetry={retryLoad} />
          </div>
        ) : (
          <>
            <Card
              className="dark-green-border mt-1em"
              title={t("commissioning.statistics_share_weights_chart_title")}
            >
              <Text type="secondary">
                {t("commissioning.statistics_share_weights_target_hint")}
              </Text>
              <StatsBarChart
                data={chartData}
                series={series}
                height={320}
                emptyText={t("commissioning.statistics_share_weights_no_data")}
                // Each variation is named in the legend, even when it is the
                // only one.
                showLegend
                valueFormatter={(value) => `${format(value, 3)} kg`}
                axisFormatter={(value) => format(value, 1)}
                // Several thin bars share a week.
                maxBarSize={12}
                ariaLabel={t(
                  "commissioning.statistics_share_weights_chart_title",
                )}
                xHeader={t("commissioning.KW")}
                rowKey="key"
                showAllXLabels
              />
            </Card>

            {/* A range in which nothing was weighed says so in the chart
                alone. */}
            {(summary ?? []).some((row) => row.weighed_boxes > 0) && (
              <Card
                className="dark-green-border mt-1em"
                title={t(
                  "commissioning.statistics_share_weights_summary_title",
                )}
              >
                <ShareWeightsSummaryTable
                  rows={(summary ?? []) as ShareWeightsSummary[]}
                  colorByVariation={colorByVariation}
                />
              </Card>
            )}
          </>
        )}
      </Spin>

      <ExplainerText>
        {t("explainers.statistics_share_weights")}
      </ExplainerText>
    </div>
  );
}
