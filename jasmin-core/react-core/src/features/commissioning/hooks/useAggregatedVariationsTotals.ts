import { useQueries } from "@tanstack/react-query";
import { useMemo } from "react";
import { getCommissioningShareTypeVariationsTotalsRetrieveQueryOptions } from "@shared/api/generated/commissioning/commissioning";
import type { CommissioningShareTypeVariationsTotalsRetrieveParams } from "@shared/api/generated/models";
import { useShareTypes } from "@hooks/useShareTypes";
import { useShareTypeVariations } from "./useShareTypeVariations";

export interface VariationsTotalEntry {
  id: string | number;
  size: string;
  /** The size's name, "" where it has none. */
  sizeName: string;
  /** The share type the size belongs to; "" while the variations load. */
  shareTypeName: string;
  totalQuantity: number;
}

/**
 * A delivery day in a week other than the filters' own — a harvest on Saturday
 * serves Monday's delivery of the next week.
 */
export interface VariationsTotalsDeliveryDay {
  id: number | string;
  year: number;
  delivery_week: number;
}

export interface VariationsTotalsFilters {
  year?: number | null;
  delivery_week?: number | null;
  /**
   * sharesdeliveryday ID, or an array of them to aggregate across. An array
   * entry may carry its own year and week, which then replace the filters'.
   */
  delivery_day?:
    | number
    | string
    | (number | string | VariationsTotalsDeliveryDay)[]
    | null;
  tour?: number | string | null;
  delivery_station?: number | string | null;
  share_type?: number | string | null;
  sending_share_type_id?: boolean;
  physical_share_type_variations?: boolean;
}

/**
 * Fetch share-type-variation totals for one or more delivery days and
 * sum them per variation id, each with its share type's name, ordered by
 * share type and then by the sizes' configured order. Used by
 * ``VariationsTotalsCard`` for the on-screen summary, and by the
 * HarvestingList for the box counts on its printed sheet — so both display
 * identical numbers in the same order.
 *
 * Accepts ``delivery_day`` either as a scalar (single day) or an array of
 * day IDs (e.g. when one harvest day serves multiple delivery days), each
 * optionally in a week of its own; issues one query per day via
 * ``useQueries`` and aggregates client-side.
 *
 * ``shareOptions``, where given, keeps only the sizes of share types in those
 * options — the harvest list's, for instance, counts only the harvest shares.
 *
 * The entries are complete only once ``loaded``; before that, and after a
 * day's totals ``failed`` to load, they may miss a day.
 */
export function useAggregatedVariationsTotals(
  filters?: VariationsTotalsFilters,
  shareOptions?: ReadonlySet<string> | null,
): {
  entries: VariationsTotalEntry[];
  loaded: boolean;
  failed: boolean;
  retry: () => void;
} {
  const deliveryDays = useMemo(() => {
    const raw = filters?.delivery_day;
    if (raw == null) return [];
    const arr = Array.isArray(raw) ? raw : [raw];
    return arr.map((day) =>
      typeof day === "object"
        ? { id: String(day.id), year: day.year, week: day.delivery_week }
        : { id: String(day), year: filters?.year, week: filters?.delivery_week },
    );
  }, [filters?.delivery_day, filters?.year, filters?.delivery_week]);

  const canFetch =
    !!filters &&
    deliveryDays.length > 0 &&
    deliveryDays.every((day) => day.year && day.week);

  const queries = useQueries({
    queries: canFetch
      ? deliveryDays.map((day) => {
          const params: CommissioningShareTypeVariationsTotalsRetrieveParams = {
            year: day.year as number,
            delivery_week: day.week as number,
            delivery_day: day.id,
            ...(filters.tour != null && { tour: Number(filters.tour) }),
            ...(filters.delivery_station != null && {
              delivery_station: String(filters.delivery_station),
            }),
            ...(filters.share_type != null && {
              share_type: String(filters.share_type),
            }),
            ...(filters.physical_share_type_variations != null && {
              physical_share_type_variations:
                filters.physical_share_type_variations,
            }),
          };
          return getCommissioningShareTypeVariationsTotalsRetrieveQueryOptions(
            params,
          );
        })
      : [],
  });

  // The totals carry only the variation's id, size and name; its share type's name
  // and the size's place among the type's sizes come from the variations.
  const {
    shareTypeVariations,
    error: variationsError,
    refetch: refetchVariations,
  } = useShareTypeVariations({});
  const {
    shareTypes,
    error: shareTypesError,
    refetch: refetchShareTypes,
  } = useShareTypes();
  const variationMeta = useMemo(() => {
    const optionOfShareType = new Map(
      shareTypes.map((shareType) => [shareType.value, shareType.share_option]),
    );
    return new Map(
      shareTypeVariations.map((variation) => [
        String(variation.id),
        {
          shareTypeName: variation.share_type_name ?? "",
          shareOption: optionOfShareType.get(variation.share_type),
          sortOrder: variation.sort_order ?? 0,
        },
      ]),
    );
  }, [shareTypeVariations, shareTypes]);

  const entries = useMemo<VariationsTotalEntry[]>(() => {
    const byId = new Map<string, VariationsTotalEntry>();
    queries.forEach((q) => {
      const variations = q.data?.variations;
      if (!variations) return;
      variations.forEach((v) => {
        const id = v.share__share_type_variation_id;
        const size = v.share__share_type_variation__size;
        const sizeName = v.share__share_type_variation__size_name ?? "";
        const qty = v.total_quantity;
        const existing = byId.get(id);
        if (existing) {
          existing.totalQuantity += qty;
        } else {
          const shareTypeName = variationMeta.get(String(id))?.shareTypeName ?? "";
          byId.set(id, { id, size, sizeName, shareTypeName, totalQuantity: qty });
        }
      });
    });
    const sortOrder = (entry: VariationsTotalEntry) =>
      variationMeta.get(String(entry.id))?.sortOrder ?? 0;
    // A size whose share type isn't known yet stays until it is.
    const inShareOptions = (entry: VariationsTotalEntry) => {
      const option = variationMeta.get(String(entry.id))?.shareOption;
      return !shareOptions || !option || shareOptions.has(option);
    };
    return Array.from(byId.values())
      .filter(inShareOptions)
      .sort(
        (a, b) =>
          a.shareTypeName.localeCompare(b.shareTypeName) ||
          sortOrder(a) - sortOrder(b),
      );
  }, [queries, variationMeta, shareOptions]);

  // A size in the totals belongs to a variation and a share type, so either
  // list being empty means that it isn't in. Without them the sizes of every
  // share option stay in the entries.
  const lacksVariations = entries.length > 0 && shareTypeVariations.length === 0;
  const lacksShareTypes = entries.length > 0 && shareTypes.length === 0;

  return {
    entries,
    loaded:
      queries.every((q) => q.data !== undefined) &&
      !lacksVariations &&
      !lacksShareTypes,
    failed:
      queries.some((q) => q.isError && q.data === undefined) ||
      (lacksVariations && !!variationsError) ||
      (lacksShareTypes && !!shareTypesError),
    retry: () => {
      queries.forEach((q) => {
        if (q.isError) void q.refetch();
      });
      if (variationsError) void refetchVariations();
      if (shareTypesError) void refetchShareTypes();
    },
  };
}
