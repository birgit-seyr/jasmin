/**
 * Data sources for the Subscriptions page.
 *
 * Owns the subscriptions list query + invalidation and every select-
 * option source the columns need (members, payment cycles, share type
 * variations, delivery-station days), including the per-row station-
 * day option computation (validity window + capacity greying). The
 * page component only holds UI state (modals, row selection) and
 * rendering.
 */

import { useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { toApiDate } from "@shared/utils";
import { parseDateLoose } from "@shared/utils/endOfTerm";
import { useCallback, useMemo, useState, type Key } from "react";
import {
  getCommissioningAbosListQueryKey,
  useCommissioningAbosList,
} from "@shared/api/generated/commissioning/commissioning";
import { useRefreshCapacity } from "./useRefreshCapacity";
import type { SubscriptionRecord } from "@features/abos/pages/types";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";
import {
  capacityWindowParams,
  stationDayTermCapacity,
  termCapacity,
} from "@features/abos/utils/stationCapacity";
import { termWeekKeys } from "@shared/utils/weekRange";
import { writeSavedRowIntoQuery } from "@shared/utils/writeIntoQuery";
import { useAllShareTypeVariations } from "@hooks/useAllShareTypeVariations";
import { useDateFormat } from "@hooks/configuration/useDateFormat";
import { useDeliveryStationDays } from "@hooks/useDeliveryStationDays";
import { useInvalidateAfterTableMutation } from "@hooks/useInvalidateAfterTableMutation";
import { useMembers } from "@hooks/useMembers";
import { usePaymentCycles } from "@hooks/usePaymentCycles";
import { useShareTypes } from "@hooks/useShareTypes";

// WaitingListed drafts are excluded — they live on the WaitingListSubscriptions page
// until the office promotes them via confirm — and so are the drafts of
// offers declined or expired, which that page shows below its queue.
export const SUBSCRIPTION_LIST_PARAMS = {
  on_waiting_list: false,
  waiting_list_offer_declined_or_expired: false,
};

export function useSubscriptionListData() {
  const queryClient = useQueryClient();
  const { dateFormat } = useDateFormat();

  const { members } = useMembers();

  const { paymentCycles } = usePaymentCycles();

  const shareTypeParams = useMemo(
    () => ({
      active_at_date: toApiDate(dayjs())!,
      include_future: true,
    }),
    [],
  );
  const { shareTypes } = useShareTypes(shareTypeParams);
  // Fetch capacity for a wide window (this year + next) so each row can grey
  // out station-days that are full anywhere in its subscription period. Weeks
  // outside the window read as available; the backend save is the authority.
  const deliveryStationDayParams = useMemo(() => capacityWindowParams(), []);
  const { deliveryStationDays: allDeliveryStationDays } =
    useDeliveryStationDays(deliveryStationDayParams);

  // Literal-typed alias: the interface-based ``ShareTypeOption`` has no
  // implicit index signature, which the hook's index-signed ``ShareTypeRef``
  // parameter requires — this bridges the two without a cast.
  const shareTypeRefs: { id?: string | null }[] = shareTypes;
  // Variations additionally carry the wide capacity window so each option's
  // ``capacity_by_week`` is populated for term-aware fullness — the SAME window
  // the station-days fetch uses, so both capacity axes share one contract.
  const variationParams = useMemo(
    () => ({ ...shareTypeParams, ...capacityWindowParams() }),
    [shareTypeParams],
  );
  const { shareTypeVariations: allShareTypeVariations } =
    useAllShareTypeVariations(shareTypeRefs, variationParams);

  // ``variation.share_type`` is the FK id; ``shareTypes`` carries
  // the ``delivery_cycle`` we need for cycle-aware trial-term math.
  // Build it once per render-of-inputs as a flat ``{ variationId →
  // delivery_cycle }`` map so the field-change handlers can read it
  // without a nested ``find()`` per keystroke. Unknown variation
  // (legacy row, race with refetch) falls back to WEEKLY via
  // ``weeksPerDelivery``.
  const variationDeliveryCycleById = useMemo(() => {
    const cycleByShareType = new Map<string, string | null | undefined>();
    for (const shareType of shareTypes) {
      cycleByShareType.set(
        String(shareType.value),
        shareType.delivery_cycle ?? null,
      );
    }
    const out = new Map<string, string | null | undefined>();
    for (const variation of allShareTypeVariations) {
      const shareTypeId = variation.share_type;
      out.set(
        String(variation.value),
        cycleByShareType.get(String(shareTypeId)),
      );
    }
    return out;
  }, [shareTypes, allShareTypeVariations]);

  // Fetch abos data using Orval-generated hook. ``isFetching`` (not
  // ``isLoading``) so the grid overlay shows on every refetch — with the
  // global ``staleTime: 0`` a cached remount has ``isLoading === false``.
  const {
    data: subscriptionsData,
    isFetching,
    isError,
  } = useCommissioningAbosList(SUBSCRIPTION_LIST_PARAMS);

  const data = useMemo(
    () => (subscriptionsData ?? []) as unknown as SubscriptionRecord[],
    [subscriptionsData],
  );

  // A subscription takes or frees a slot, so the occupancy in the station-day
  // and size labels ("(peak/total)") changes with every save.
  const refreshCapacity = useRefreshCapacity();
  const invalidateData = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getCommissioningAbosListQueryKey(),
    });
    refreshCapacity();
  }, [queryClient, refreshCapacity]);
  const { onDeleteSuccess: invalidateOnDelete } =
    useInvalidateAfterTableMutation(invalidateData);

  // The subscriptions created on this visit. The admin-status column sorts
  // them to the top: Ant Design's column sorter reorders the rows on every
  // render, overriding the pin EditableTable keeps itself.
  const [recentlyAddedIds, setRecentlyAddedIds] = useState<Set<string>>(
    () => new Set(),
  );
  const onSaveSuccess = useCallback(
    (record: TableRecord, action: "create" | "update") => {
      refreshCapacity();
      const queryKey = getCommissioningAbosListQueryKey(SUBSCRIPTION_LIST_PARAMS);
      // A save doesn't refetch the list, but the "needs attention" count reads
      // it. A row the save put on the waiting list isn't part of it.
      if (!record.on_waiting_list) {
        writeSavedRowIntoQuery(queryClient, queryKey, record, action);
      }
      // Creating a member's next term clears the declined renewal on the term
      // before it, a row the save doesn't answer with.
      if (action === "create" && record.previous_subscription) {
        void queryClient.invalidateQueries({ queryKey });
      }
      if (action !== "create" || record.id == null) return;
      const id = String(record.id);
      setRecentlyAddedIds((prev) => (prev.has(id) ? prev : new Set(prev).add(id)));
    },
    [queryClient, refreshCapacity],
  );
  const onDeleteSuccess = useCallback(
    (key: Key) => {
      const id = String(key);
      setRecentlyAddedIds((prev) => {
        if (!prev.has(id)) return prev;
        const next = new Set(prev);
        next.delete(id);
        return next;
      });
      invalidateOnDelete();
    },
    [invalidateOnDelete],
  );

  // Parse the station days' validity windows once per change of
  // ``allDeliveryStationDays`` rather than per row, per render: the list
  // rarely changes inside an edit flow, so re-parsing the ``valid_from`` /
  // ``valid_until`` strings for every row is wasted work. The original option
  // object is kept as ``ref`` so the consumer (``EditableTable``'s select
  // column) still gets the unmodified SelectOption shape (``label`` /
  // ``value`` + window fields).
  type DeliveryStationDayOption = (typeof allDeliveryStationDays)[number];
  const parsedDeliveryStationDays = useMemo(() => {
    interface ParsedDeliveryStationDay {
      ref: DeliveryStationDayOption;
      from: number;
      // ``Number.POSITIVE_INFINITY`` when valid_until is null —
      // turns the upper-bound check into a single ``rowMs <= until``
      // numeric compare instead of a null-guard branch.
      until: number;
    }
    const out: ParsedDeliveryStationDay[] = [];
    for (const stationDay of allDeliveryStationDays) {
      const fromDay = dayjs(stationDay.valid_from);
      if (!fromDay.isValid()) continue;
      out.push({
        ref: stationDay,
        from: fromDay.startOf("day").valueOf(),
        until: stationDay.valid_until
          ? dayjs(stationDay.valid_until).endOf("day").valueOf()
          : Number.POSITIVE_INFINITY,
      });
    }
    return out;
  }, [allDeliveryStationDays]);

  const getDeliveryStationDaysForRow = useCallback(
    (record: SubscriptionRecord) => {
      if (!record.valid_from) return allDeliveryStationDays;

      const rowDate = parseDateLoose(record.valid_from, dateFormat);
      if (!rowDate) return allDeliveryStationDays;

      // Single numeric comparison per station day against its pre-parsed
      // window (~1 µs per row, against ~50 µs for parsing the dates here).
      const rowMs = rowDate.startOf("day").valueOf();
      const result: DeliveryStationDayOption[] = [];
      for (const p of parsedDeliveryStationDays) {
        if (rowMs >= p.from && rowMs <= p.until) {
          result.push(p.ref);
        }
      }

      // Grey out station-days that are full in ANY week of this row's period
      // (valid_from → valid_until, year-rollover correct via isoWeekYear). The
      // currently-assigned one stays selectable so an edit isn't blocked.
      // ``termWeekKeys`` is the SHARED term→weeks expansion (variation options
      // use it too) — open-ended terms fall back to a one-year window.
      const endDate = parseDateLoose(record.valid_until, dateFormat);
      const periodWeekKeys = termWeekKeys(rowDate, endDate);

      return result.map((stationDay) => {
        const isAssigned =
          stationDay.value === record.default_delivery_station_day;
        // Peak occupancy across the row's period — the binding constraint and
        // what the greying (full in ANY week) keys off. Shown as (peak/total),
        // mirroring the per-week (occupied/total) label in ShareDeliveries.
        // SAME evaluator as the NewSubscriptionModal tag/waiting_list flag — one
        // source of truth for "full for this term".
        const { total, peakOccupied, isFull } = stationDayTermCapacity(
          stationDay.capacity,
          stationDay.capacity_by_week,
          periodWeekKeys,
          Number(record.quantity) || 1,
        );

        const label =
          total != null
            ? `${stationDay.label} (${peakOccupied}/${total})`
            : stationDay.label;

        return {
          ...stationDay,
          label,
          // The currently-assigned station-day stays selectable even when full
          // so editing other fields on the row isn't blocked.
          disabled: isFull && !isAssigned,
        };
      });
    },
    [allDeliveryStationDays, parsedDeliveryStationDays, dateFormat],
  );

  // Per-row, term-aware variation options: a variation is "sold out" for a row
  // when the busiest ("peak") ISO week across the row's term has no free slot —
  // the SAME per-week ``capacity_by_week`` + ``termCapacity`` evaluator the
  // station-day options, the new-subscription modal and the office capacity
  // overview all read (one source of truth). Sold-out variations are marked
  // ``disabled``; the shared column un-greys + tags them "sold out".
  const getShareTypeVariationsForRow = useCallback(
    (record: SubscriptionRecord) => {
      // Default to a "subscribe now, run a year" window when the row has no
      // term yet (a fresh add-row) so fullness shows BEFORE valid_from is set.
      const parsedFrom = parseDateLoose(record.valid_from, dateFormat);
      const rowStart = parsedFrom ?? dayjs().startOf("day");
      const parsedUntil = parseDateLoose(record.valid_until, dateFormat);
      const weekKeys = termWeekKeys(rowStart, parsedUntil);

      return allShareTypeVariations.map((v) => {
        const isAssigned = v.value === record.share_type_variation;
        const { total, peakOccupied, isFull } = termCapacity(
          v.capacity,
          v.capacity_by_week,
          weekKeys,
          Number(record.quantity) || 1,
        );
        const label =
          total != null ? `${v.label} (${peakOccupied}/${total})` : v.label;
        return {
          ...v,
          label,
          // The currently-assigned variation stays selectable even when full so
          // editing other fields on the row isn't blocked.
          disabled: isFull && !isAssigned,
        };
      });
    },
    [allShareTypeVariations, dateFormat],
  );

  return {
    data,
    isFetching,
    isError,
    invalidateData,
    onSaveSuccess,
    onDeleteSuccess,
    recentlyAddedIds,
    members,
    paymentCycles,
    allShareTypeVariations,
    variationDeliveryCycleById,
    getDeliveryStationDaysForRow,
    getShareTypeVariationsForRow,
  };
}
