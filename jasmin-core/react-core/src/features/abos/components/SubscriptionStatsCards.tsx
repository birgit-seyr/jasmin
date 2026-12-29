import { SummaryStatsCard, type SummaryStat } from "@shared/ui";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  useCommissioningAbosList,
  useCommissioningShareTypeVariationsList,
} from "@shared/api/generated/commissioning/commissioning";
import { SUBSCRIPTION_LIST_PARAMS } from "@features/abos/hooks/useSubscriptionListData";
import {
  useSubscriptionVariationStats,
  type StatusSummary,
} from "@features/abos/hooks/useSubscriptionVariationStats";
import { useTenant } from "@hooks/index";

/**
 * The "totals at a glance" strip above the subscriptions table: one compact row
 * of three tiles — Active / Future / Waiting-list — each showing its total with
 * the per-variation split as small colour-dotted rows beneath. Renders nothing
 * until the catalogue has variations.
 *
 * Self-contained on purpose:
 * - Reads the table's own query for the active and future tiles and the
 *   waiting-list query for the waiting tile: the table's rows leave the waiting
 *   list out, and the rows it leaves out besides are unconfirmed drafts, which
 *   count in no tile.
 * - Fetches the canonical variation catalogue through the SAME query the
 *   dashboard graph uses, so a variation keeps the same colour across both views.
 */
export default function SubscriptionStatsCards() {
  const { t } = useTranslation();
  const { getSetting } = useTenant();
  const allowsWaitingList = Boolean(
    getSetting("allows_waiting_list_for_subscriptions", true),
  );
  const { data: listed } = useCommissioningAbosList(SUBSCRIPTION_LIST_PARAMS);
  const { data: waiting } = useCommissioningAbosList(
    { on_waiting_list: true },
    { query: { enabled: allowsWaitingList } },
  );
  const subscriptions = useMemo(
    () => [...(listed ?? []), ...(waiting ?? [])],
    [listed, waiting],
  );
  // Every physical size, ended ones too — the catalogue the dashboard reads,
  // so both give each size the same colour.
  const { data: variations } = useCommissioningShareTypeVariationsList({
    physical: true,
  });
  const { variationLegendById, snapshot } = useSubscriptionVariationStats(
    subscriptions,
    variations,
  );

  const subscriptionTiles = useMemo<SummaryStat[]>(() => {
    const breakdown = (summary: StatusSummary) => {
      const rows = [...variationLegendById.values()]
        .map((info) => ({ info, qty: summary.byVariation.get(info.id) ?? 0 }))
        .filter((r) => r.qty > 0);
      if (rows.length === 0) return null;
      return (
        <div className="summary-stats-card__breakdown">
          {rows.map(({ info, qty }) => (
            <div
              key={info.id}
              className="summary-stats-card__subvalue summary-stats-card__breakdown-row"
            >
              <span className="summary-stats-card__breakdown-label">
                <span
                  style={{
                    width: 7,
                    height: 7,
                    borderRadius: "50%",
                    background: info.color,
                    flex: "0 0 auto",
                  }}
                />
                <span className="summary-stats-card__breakdown-name">
                  {info.label}
                </span>
              </span>
              <span>{qty}</span>
            </div>
          ))}
        </div>
      );
    };
    const cell = (summary: StatusSummary) => (
      <>
        {summary.total}
        {breakdown(summary)}
      </>
    );
    return [
      {
        label: t("statistics.kpi_active_subscriptions"),
        value: cell(snapshot.active),
      },
      {
        label: t("statistics.kpi_future_subscriptions"),
        value: cell(snapshot.future),
      },
      // Waiting-list tile only when the tenant has the waiting list on.
      ...(allowsWaitingList
        ? [
            {
              label: t("statistics.kpi_waiting_list"),
              value: cell(snapshot.waiting),
            },
          ]
        : []),
    ];
  }, [snapshot, variationLegendById, t, allowsWaitingList]);

  if (variationLegendById.size === 0) return null;

  return (
    <div className="mb-12">
      <SummaryStatsCard stats={subscriptionTiles} equalWidth />
    </div>
  );
}
