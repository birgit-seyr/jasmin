import { Space, Tag } from "antd";
import dayjs from "dayjs";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningAbosDestroy,
  useCommissioningAbosOfferSpotCreate,
} from "@shared/api/generated/commissioning/commissioning";
import type { Subscription } from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { CapacityOverview } from "@features/abos/components/CapacityOverview";
import { OfferSpotModal } from "@features/abos/modals/OfferSpotModal";
import { WaitingListOfferButton } from "@features/abos/components/WaitingListOfferButton";
import {
  capacityWindowParams,
  termCapacity,
} from "@features/abos/utils/stationCapacity";
import { remainingTermWeekKeys } from "@shared/utils/weekRange";
import { offerErrorMessage } from "@features/abos/utils/offerErrorMessage";
import { EditableTable, wrapApiFunctions } from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  DateRangeStatusLegend,
  ExplainerText,
  PageHeader,
  StatusTag,
} from "@shared/ui";
import {
  useAllShareTypeVariations,
  useDateFormat,
  useDeliveryStationDays,
  useInvalidateAfterTableMutation,
  useMembers,
  useShareTypes,
  useTenant,
} from "@hooks/index";
import { useWaitingListEntries } from "@features/abos/hooks/useWaitingListEntries";
import { useSharedSubscriptionColumns } from "@features/abos/hooks/columns/useSharedSubscriptionColumns";
import { notify, toApiDate } from "@shared/utils";
import { parseDateLoose } from "@shared/utils/endOfTerm";
import type { SubscriptionRecord } from "./types";

function offerDeclinedOrExpired(record: SubscriptionRecord): boolean {
  return (
    record.waiting_list_status === "declined" ||
    record.waiting_list_status === "expired"
  );
}

export default function WaitingListSubscriptions() {
  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const { getSetting } = useTenant();
  // Reachable by direct URL even when the sidebar entry is hidden — gate the
  // offer affordance so legacy queued rows can't be offered a spot when off.
  const allowsWaitingList = Boolean(
    getSetting("allows_waiting_list_for_subscriptions", true),
  );
  // Waiting-list entries are created by the subscribe flow (a full variation /
  // station routes the order here), never added by hand — so no add + no
  // inline edit. The office can only remove an entry (delete).
  const permissions = useMemo(
    () => ({ canAdd: false, canEdit: false, canDelete: isOffice }),
    [isOffice],
  );
  const { dateFormat, formatDate } = useDateFormat();

  const { members } = useMembers();

  const shareTypeParams = useMemo(
    () => ({ active_at_date: toApiDate(dayjs())! }),
    [],
  );
  // Share types + their variations include current AND upcoming ones, so an
  // entry queued for a size that hasn't started yet shows its name and
  // capacity (include_future only applies to the share-type endpoints).
  const shareParamsWithFuture = useMemo(
    () => ({ ...shareTypeParams, include_future: true }),
    [shareTypeParams],
  );
  const { shareTypes, ...shareTypesLoad } = useShareTypes(shareParamsWithFuture);
  // Wide fixed capacity window so both the variations and the station-days
  // carry ``capacity_by_week`` for the range-selectable capacity overview —
  // the SAME window the Subscriptions table + new-subscription modal use.
  const capacityWindow = useMemo(() => capacityWindowParams(), []);
  // ``active_at_date_or_future`` (not ``active_at_date``): a station-day that
  // only STARTS next week is still relevant to capacity planning, so include
  // current + upcoming ones — otherwise the overview is empty until every
  // station-day's valid_from has passed.
  const { deliveryStationDays, ...stationDaysLoad } = useDeliveryStationDays(
    useMemo(
      () => ({
        active_at_date_or_future: toApiDate(dayjs())!,
        ...capacityWindow,
      }),
      [capacityWindow],
    ),
  );

  // Literal-typed alias: the interface-based ``ShareTypeOption`` has no
  // implicit index signature, which the hook's index-signed ``ShareTypeRef``
  // parameter requires — this bridges the two without a cast.
  const shareTypeRefs: { id?: string | null }[] = shareTypes;
  const variationParams = useMemo(
    () => ({ ...shareParamsWithFuture, ...capacityWindow }),
    [shareParamsWithFuture, capacityWindow],
  );
  const { shareTypeVariations: allShareTypeVariations, ...variationsLoad } =
    useAllShareTypeVariations(shareTypeRefs, variationParams);
  const capacityLoads = [shareTypesLoad, variationsLoad, stationDaysLoad];

  const { data, isLoading, isError, invalidateData } = useWaitingListEntries();
  const { onDeleteSuccess } = useInvalidateAfterTableMutation(invalidateData);

  // ── Waiting-list offer: "is this row claimable now?" + the Notify button ──
  // A row is claimable when BOTH its variation (production cap) and its
  // station-day (logistics cap) have room for its term + quantity — the SAME
  // termCapacity evaluator the modal / abos-select / overview use. Offering
  // holds the slot, so an already-offered (SPOT_AVAILABLE) row reads as full
  // here and can't be double-offered.
  const offerMutation = useCommissioningAbosOfferSpotCreate({ mutation: { meta: { silent: true } } });

  const variationById = useMemo(() => {
    const map = new Map<string, (typeof allShareTypeVariations)[number]>();
    for (const v of allShareTypeVariations) map.set(String(v.value), v);
    return map;
  }, [allShareTypeVariations]);
  const stationDayById = useMemo(() => {
    const map = new Map<string, (typeof deliveryStationDays)[number]>();
    for (const d of deliveryStationDays) map.set(String(d.value), d);
    return map;
  }, [deliveryStationDays]);

  const rowAvailability = useCallback(
    (record: SubscriptionRecord) => {
      const from = parseDateLoose(record.valid_from, dateFormat);
      if (!from) {
        return {
          termOver: false,
          variationFull: false,
          stationFull: false,
          claimable: false,
        };
      }
      const until = parseDateLoose(record.valid_until, dateFormat);
      // An entry can wait past its requested start; what counts for an offer
      // is the room from now on.
      const weekKeys = remainingTermWeekKeys(from, until);
      const termOver = weekKeys.length === 0;
      const qty = Number(record.quantity) || 1;
      const variation = variationById.get(String(record.share_type_variation));
      const station = stationDayById.get(
        String(record.default_delivery_station_day),
      );
      const variationFull = variation
        ? termCapacity(
            variation.capacity,
            variation.capacity_by_week,
            weekKeys,
            qty,
          ).isFull
        : false;
      const stationFull = station
        ? termCapacity(
            station.capacity,
            station.capacity_by_week,
            weekKeys,
            qty,
          ).isFull
        : false;
      return {
        termOver,
        variationFull,
        stationFull,
        claimable: !termOver && !variationFull && !stationFull,
      };
    },
    [variationById, stationDayById, dateFormat],
  );

  // The Notify button opens a "Review & send" modal (price adjustment) rather
  // than firing immediately.
  const [offerRecord, setOfferRecord] = useState<SubscriptionRecord | null>(null);
  const offerSuggestedPrice = useMemo(() => {
    if (!offerRecord) return null;
    const variation = variationById.get(
      String(offerRecord.share_type_variation),
    );
    const price = variation?.active_price_per_delivery;
    return price != null ? Number(price) : null;
  }, [offerRecord, variationById]);

  const handleOffer = useCallback(
    (record: SubscriptionRecord, price: number | null) => {
      if (!record.id) return;
      offerMutation.mutate(
        {
          id: String(record.id),
          data: {
            price_per_delivery: price != null ? String(price) : null,
          },
        },
        {
          onSuccess: () => {
            notify.success(t("abos.offer_sent"));
            setOfferRecord(null);
            invalidateData();
          },
          onError: (error) => {
            notify.error(offerErrorMessage(error, t));
          },
        },
      );
    },
    [offerMutation, invalidateData, t],
  );

  const {
    memberColumn,
    shareTypeVariationColumn,
    quantityColumn,
    deliveryStationDayColumn,
  } = useSharedSubscriptionColumns({
    disabled: true,
    memberOptions: members,
    memberWidth: "18em",
    shareTypeVariationOptions: allShareTypeVariations,
    shareTypeVariationWidth: "14em",
    subscriptions: data,
    shareTypeVariations: allShareTypeVariations,
    deliveryStationDayOptions: deliveryStationDays,
    deliveryStationDayAlign: "center",
  });

  const columns: EditableColumnConfig<SubscriptionRecord>[] = useMemo(
    () => [
      {
        // FIFO queue position per station-day — informational; the office may
        // promote out of order via the normal confirm flow. A declined or
        // expired offer keeps its old position, but is no longer queued.
        title: <>{t("abos.waiting_list_position")}</>,
        dataIndex: "waiting_list_position",
        key: "waiting_list_position",
        inputType: "text",
        required: false,
        disabled: true,
        readOnly: true,
        align: "center",
        width: "5em",
        render: (value: unknown, record: SubscriptionRecord) =>
          offerDeclinedOrExpired(record) ? null : (value as number | null),
        sorter: (a: SubscriptionRecord, b: SubscriptionRecord) =>
          Number(offerDeclinedOrExpired(a)) - Number(offerDeclinedOrExpired(b)) ||
          Number(a.waiting_list_position ?? 0) -
            Number(b.waiting_list_position ?? 0),
        defaultSortOrder: "ascend" as const,
      },
      {
        // Server-inferred at enqueue: which capacity gate sent this to the
        // list (variation sold out / station full), or a manual office queue.
        title: <>{t("abos.waiting_list_reason")}</>,
        dataIndex: "waiting_list_reason",
        key: "waiting_list_reason",
        disabled: true,
        readOnly: true,
        align: "center",
        width: "9em",
        sortable: true,
        render: (value: unknown) => {
          const reason = (value as string | null) ?? null;
          if (!reason) return null;
          const color =
            reason === "variation_full"
              ? "orange"
              : reason === "delivery_station_full"
                ? "gold"
                : "default";
          return (
            <Tag color={color}>{t(`abos.waiting_list_reason_${reason}`)}</Tag>
          );
        },
      },
      {
        // "Can this row be given a spot now?" + the Notify button. Once offered
        // (SPOT_AVAILABLE) the row shows an awaiting-response tag instead. An
        // expired offer keeps its tag and can be sent again while there is room.
        title: <>{t("abos.availability")}</>,
        dataIndex: "waiting_list_status",
        key: "availability",
        disabled: true,
        readOnly: true,
        align: "left",
        width: "24em",
        render: (_value: unknown, record: SubscriptionRecord) => {
          // A declined offer stays declined, and the server offers nothing to an
          // entry whose subscription or member was cancelled or rejected.
          if (
            record.waiting_list_status === "declined" ||
            (record.waiting_list_status === "expired" &&
              (record.cancelled_at || record.admin_rejected_at))
          ) {
            return (
              <StatusTag state="cancelled">
                {t(`abos.offer_${record.waiting_list_status}`)}
              </StatusTag>
            );
          }
          if (record.waiting_list_status === "spot_available") {
            return (
              <StatusTag state="pending">
                {record.notification_expires_at
                  ? t("abos.offered_until", {
                      date: formatDate(record.notification_expires_at),
                    })
                  : t("abos.offered")}
              </StatusTag>
            );
          }
          const offerExpired = record.waiting_list_status === "expired";
          const { claimable, termOver, variationFull, stationFull } =
            rowAvailability(record);
          if (!claimable) {
            const reason = termOver
              ? t("abos.availability_term_over")
              : variationFull
                ? t("abos.availability_variation_full")
                : stationFull
                  ? t("abos.availability_station_full")
                  : t("abos.availability_waiting");
            return (
              <Space>
                {offerExpired && (
                  <StatusTag state="cancelled">{t("abos.offer_expired")}</StatusTag>
                )}
                <span className="color-text-tertiary">{reason}</span>
              </Space>
            );
          }
          return (
            <Space>
              {offerExpired ? (
                <StatusTag state="cancelled">{t("abos.offer_expired")}</StatusTag>
              ) : (
                <StatusTag state="success">{t("abos.available_now")}</StatusTag>
              )}
              {isOffice && allowsWaitingList && (
                <WaitingListOfferButton
                  offerAgain={offerExpired}
                  onClick={() => setOfferRecord(record)}
                />
              )}
            </Space>
          );
        },
      },
      {
        title: <>{t("members.created_at")}</>,
        dataIndex: "created_at",
        key: "created_at",
        inputType: "date",
        required: true,
        align: "center",
        width: "8em",
        disabled: true,
        render: (value: unknown) => formatDate(value as string),
      },
      memberColumn,
      shareTypeVariationColumn,
      quantityColumn,
      deliveryStationDayColumn,
    ],
    [
      t,
      formatDate,
      memberColumn,
      shareTypeVariationColumn,
      quantityColumn,
      deliveryStationDayColumn,
      rowAvailability,
      isOffice,
      allowsWaitingList,
    ],
  );

  // A removed entry refreshes the list through ``onDeleteSuccess``.
  const apiFunctions = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<Subscription & TableRecord>({
        delete: (id) => commissioningAbosDestroy(id),
      }),
    [],
  );

  // Deleting a renewal also keeps the nightly renewal from creating it again.
  const deleteConfirmMessage = useCallback(
    (record: TableRecord) =>
      (record as SubscriptionRecord).previous_subscription
        ? t("abos.renewal_delete_confirm")
        : undefined,
    [t],
  );

  return (
    <div>
      <PageHeader title={t("abos.waiting_list")} />

      <CapacityOverview
        variations={allShareTypeVariations}
        stationDays={deliveryStationDays}
        loading={capacityLoads.some(({ loading }) => loading)}
        loadFailed={capacityLoads.some(({ error }) => Boolean(error))}
        onRetry={() => {
          for (const { error, refetch } of capacityLoads) {
            if (error) void refetch();
          }
        }}
      />

      <EditableTable
        columns={columns}
        apiFunctions={apiFunctions}
        initialData={data}
        loading={isLoading}
        loadError={isError}
        onRetry={invalidateData}
        onDeleteSuccess={onDeleteSuccess}
        deleteConfirmMessage={deleteConfirmMessage}
        permissions={permissions}
        pagination={true}
        showSearchBar={true}
      />
      <DateRangeStatusLegend />

      <ExplainerText>
        {t("explainers.waiting_list")}
      </ExplainerText>

      <OfferSpotModal
        open={offerRecord !== null}
        record={offerRecord}
        suggestedPrice={offerSuggestedPrice}
        loading={offerMutation.isPending}
        onCancel={() => setOfferRecord(null)}
        onConfirm={(price) => {
          if (offerRecord) handleOffer(offerRecord, price);
        }}
      />
    </div>
  );
}
