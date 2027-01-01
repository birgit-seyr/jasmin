import { Card, DatePicker, Spin } from "antd";
import dayjs from "dayjs";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { useCommissioningMemberGrowthStatisticsList } from "@shared/api/generated/commissioning/commissioning";
import { ExplainerText, LoadFailedAlert, PageHeader } from "@shared/ui";
import StatsAreaChart, { type StatsAreaSeries } from "@shared/ui/StatsAreaChart";
import { buildMonthAxis } from "@shared/utils";
import {
  useDateFormat,
  useDateRangePresets,
  useFiscalYearRangeState,
} from "@hooks/index";
import { loadStateOf } from "../utils/loadState";

const { RangePicker } = DatePicker;

export default function DashboardMembers() {
  const { t } = useTranslation();
  const { dateFormat } = useDateFormat();
  const presets = useDateRangePresets();

  // Default window: the tenant's current fiscal year (1st of
  // ``fiscal_year_start_month`` → one year).
  const [range, setRange] = useFiscalYearRangeState();

  const growthQuery = useCommissioningMemberGrowthStatisticsList({
    period: "month",
  });
  const { data: growth, isLoading: growthLoading } = growthQuery;

  const growthSeries = useMemo(() => {
    const raw = (growth ?? [])
      .map((row) => ({
        ms: dayjs(row.period).startOf("month").valueOf(),
        total: row.total_members,
      }))
      .sort((a, b) => a.ms - b.ms);

    // Continuous monthly buckets across the window, ALWAYS spanning at least
    // one year (12 months) ending at the range end. total_members is cumulative,
    // so months without a data point carry the previous total forward.
    const { months, labelOf } = buildMonthAxis(range);
    const windowStartMs = months[0]?.valueOf() ?? dayjs().valueOf();

    const byMonth = new Map(raw.map((r) => [r.ms, r.total]));
    // Baseline: the last known cumulative total at or before the window start.
    let running = 0;
    for (const r of raw) {
      if (r.ms <= windowStartMs) running = r.total;
      else break;
    }

    const out: Array<Record<string, string | number>> = [];
    for (const month of months) {
      const hit = byMonth.get(month.valueOf());
      if (hit !== undefined) running = hit;
      out.push({ label: labelOf(month), members: running });
    }
    return out;
  }, [growth, range]);

  const series: StatsAreaSeries[] = [
    {
      id: "members",
      label: t("statistics.series_members"),
      color: "var(--color-success)",
    },
  ];

  return (
    <div>
      <Spin spinning={growthLoading}>
        <PageHeader title={t("statistics.members_title")} />
        <RangePicker
          value={range}
          onChange={(v) => setRange(v && v[0] && v[1] ? [v[0], v[1]] : null)}
          presets={presets}
          format={dateFormat}
          allowClear={false}
        />
        {loadStateOf(growthQuery) === "failed" ? (
          <div className="mt-1em">
            <LoadFailedAlert onRetry={() => void growthQuery.refetch()} />
          </div>
        ) : (
          <Card
            className="dark-green-border mt-1em"
            title={t("statistics.chart_members_over_time")}
          >
            <StatsAreaChart
              data={growthSeries}
              series={series}
              emptyText={t("statistics.no_member_data")}
            />
          </Card>
        )}
      </Spin>
      <ExplainerText>
        {t("explainers.dashboard_members")}
      </ExplainerText>
    </div>
  );
}
