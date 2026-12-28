import dayjs, { type Dayjs } from "dayjs";
import { useMemo } from "react";
import { useIsDarkTheme } from "@shared/contexts/LocaleContext";
import {
  buildMonthAxis,
  VARIATION_PALETTE,
  VARIATION_PALETTE_DARK,
  variationLabel,
} from "@shared/utils";
import { useShareTypeVariationSizeOptions } from "@hooks/index";
import { endsBeforeItStarts, subscriptionTermEnd } from "../utils/subscriptionTerm";

export interface VariationLegendEntry {
  id: string;
  label: string;
  color: string;
}

/**
 * Deterministic, id-based order for palette assignment. Numeric-aware (so
 * "2" sorts before "10"), lexicographic fallback for non-numeric ids. Keyed on
 * the stable variation id — NOT the incoming array order — so a variation keeps
 * its colour regardless of which query (and thus which ordering) a page fetched
 * the catalogue through.
 */
function compareVariationId(a: string, b: string): number {
  const na = Number(a);
  const nb = Number(b);
  if (Number.isFinite(na) && Number.isFinite(nb) && na !== nb) return na - nb;
  return a < b ? -1 : a > b ? 1 : 0;
}

interface SubRow {
  // Optional to match the loose read-view row types (SubscriptionRecord / generated
  // Subscription) — a row without a variation is skipped in the per-variation
  // breakdown but still counts toward the status total.
  share_type_variation?: string;
  share_type_variation_string?: string | null;
  quantity?: number;
  valid_from?: string | null;
  valid_until?: string | null;
  on_waiting_list?: boolean | null;
  admin_confirmed?: boolean | null;
  cancelled_at?: string | null;
  cancelled_effective_at?: string | null;
}

interface VariationOption {
  id?: string;
  share_type_name?: string | null;
  size?: string | null;
  size_name?: string | null;
}

/** Per-status, per-variation summed quantity (a subscription can be >1 share). */
export interface StatusSummary {
  total: number;
  byVariation: Map<string, number>;
}

/**
 * Shared subscription aggregation for the abos list + dashboard: stable
 * per-variation metadata (label + colour) and today's per-status quantities,
 * summed per variation.
 */
export function useSubscriptionVariationStats(
  subscriptions: SubRow[] | undefined,
  variations: VariationOption[] | undefined,
) {
  const { getShareTypeVariationSizeLabel } = useShareTypeVariationSizeOptions();
  const palette = useIsDarkTheme() ? VARIATION_PALETTE_DARK : VARIATION_PALETTE;

  // Ordered variation metadata taken from the CATALOGUE (not the subscriptions)
  // so ordering + colour stay stable regardless of which subs exist. The
  // backend ``share_type_variation_string`` bakes in the raw size enum ("FULL")
  // and can't be localized client-side, hence rebuilding the label here.
  const variationLegendById = useMemo(() => {
    const map = new Map<string, VariationLegendEntry>();
    // Assign palette colours by the stable id order (not the array order), so
    // the abos stats strip and the dashboard graph agree on every variation's
    // colour even though each page fetches the catalogue through a different
    // query.
    const ordered = [...(variations ?? [])]
      .filter((v): v is VariationOption & { id: string } => !!v.id)
      .sort((a, b) => compareVariationId(a.id, b.id));
    ordered.forEach((v, i) => {
      const label =
        variationLabel(
          v.share_type_name,
          getShareTypeVariationSizeLabel(v.size ?? "", v.size_name),
        ) || v.id;
      map.set(v.id, {
        id: v.id,
        label,
        color: palette[i % palette.length]!,
      });
    });
    return map;
  }, [variations, getShareTypeVariationSizeLabel, palette]);

  const snapshot = useMemo(() => {
    const rows = subscriptions ?? [];
    const today = dayjs();
    // A cancelled subscription keeps delivering until its term ends, so it
    // counts until then.
    const eligible = (s: SubRow) =>
      s.admin_confirmed === true && !s.on_waiting_list && !endsBeforeItStarts(s);
    const isActive = (s: SubRow) => {
      const end = subscriptionTermEnd(s);
      return (
        eligible(s) &&
        (!s.valid_from || !dayjs(s.valid_from).isAfter(today, "day")) &&
        (!end || !dayjs(end).isBefore(today, "day"))
      );
    };
    const isFuture = (s: SubRow) =>
      eligible(s) && !!s.valid_from && dayjs(s.valid_from).isAfter(today, "day");
    const isWaiting = (s: SubRow) => !!s.on_waiting_list && !s.cancelled_at;

    const summarize = (subs: SubRow[]): StatusSummary => {
      const byVariation = new Map<string, number>();
      let total = 0;
      for (const s of subs) {
        const q = s.quantity || 0;
        total += q;
        const id = s.share_type_variation;
        if (id) byVariation.set(id, (byVariation.get(id) ?? 0) + q);
      }
      return { total, byVariation };
    };

    return {
      active: summarize(rows.filter(isActive)),
      future: summarize(rows.filter(isFuture)),
      waiting: summarize(rows.filter(isWaiting)),
    };
  }, [subscriptions]);

  return { variationLegendById, snapshot };
}

/**
 * Monthly active subscription QUANTITY per variation across the window — one
 * data key per variation, for the dashboard's multi-line chart. Always spans at
 * least 12 months (zero-filled) so the graph never looks sparse. A variation
 * only gets a series if it was active at some point in the window.
 */
export function buildMonthlyActiveByVariation(
  subscriptions: SubRow[] | undefined,
  variationLegendById: Map<string, VariationLegendEntry>,
  range: [Dayjs, Dayjs] | null,
) {
  const rows = subscriptions ?? [];
  const { months, labelOf } = buildMonthAxis(range);

  // Eligible = confirmed, not waiting, and with a term of at least a day. A
  // cancelled subscription stays in the months it ran.
  const eligible = rows.filter(
    (s) =>
      s.admin_confirmed === true &&
      !s.on_waiting_list &&
      !!s.valid_from &&
      !endsBeforeItStarts(s),
  );

  const data: Array<Record<string, number | string>> = [];
  const usedVariationIds = new Set<string>();
  for (const cursor of months) {
    const monthStart = cursor.startOf("month");
    const monthEnd = cursor.endOf("month");
    const point: Record<string, number | string> = {
      label: labelOf(cursor),
    };
    for (const s of eligible) {
      const id = s.share_type_variation;
      if (!id) continue;
      if (dayjs(s.valid_from as string).isAfter(monthEnd)) continue; // not yet
      const end = subscriptionTermEnd(s);
      if (end && dayjs(end).isBefore(monthStart)) continue; // ended
      point[id] = ((point[id] as number) ?? 0) + (s.quantity || 0);
      usedVariationIds.add(id);
    }
    data.push(point);
  }

  const series = [...variationLegendById.values()].filter((v) =>
    usedVariationIds.has(v.id),
  );
  return { data, series };
}
