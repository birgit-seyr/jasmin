/**
 * Data sources for the Offers page.
 *
 * Owns the offers list + sending-status queries (and their
 * invalidation), the share-article option source (price info pinned
 * to the selected week's Monday), the offer-group lookups, and the
 * derived flags the page renders from (``allFinalized``,
 * ``resellersForPdf``). The page component only holds UI state
 * (selectors, modals, row selection) and rendering.
 */

import { useQueryClient } from "@tanstack/react-query";
import { mondayOfIsoWeek, toApiDate } from "@shared/utils";
import { useCallback, useMemo } from "react";
import {
  getCommissioningOfferSendingStatusListQueryKey,
  getCommissioningOffersListQueryKey,
  useCommissioningOfferSendingStatusList,
  useCommissioningOffersList,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningOfferSendingStatusListParams,
  CommissioningOffersListParams,
} from "@shared/api/generated/models";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";
import { writeIntoQuery } from "@shared/utils/writeIntoQuery";
import { useInvalidateAfterTableMutation } from "@hooks/useInvalidateAfterTableMutation";
import { offerResellerInfo } from "@features/commissioning/pdfs/forResellers/resellerPdfData";
import { useOfferGroups } from "./useOfferGroups";
import { useShareArticles } from "./useShareArticles";

export function useOffersData({
  selectedYear,
  selectedWeek,
  selectedOfferGroup,
  usePersonalizedOffers,
}: {
  selectedYear: number;
  selectedWeek: number;
  selectedOfferGroup: string | null;
  usePersonalizedOffers: boolean;
}) {
  const queryClient = useQueryClient();

  const mondayOfSelectedWeek = useMemo(() => {
    return toApiDate(mondayOfIsoWeek(selectedYear, selectedWeek))!;
  }, [selectedYear, selectedWeek]);

  const shareArticleFilters = useMemo(
    () => ({
      is_active: true,
      is_sold_to_resellers: true,
      get_price_info: true,
      price_date: mondayOfSelectedWeek,
    }),
    [mondayOfSelectedWeek],
  );

  const { shareArticles, refetch: refetchShareArticles } =
    useShareArticles(shareArticleFilters);

  const { offerGroupsCount, offerGroups } = useOfferGroups();

  const currentOfferGroup = offerGroups.find(
    (og) => og.id === selectedOfferGroup,
  );

  const otherOfferGroups = useMemo(() => {
    if (!selectedOfferGroup) return [];
    return offerGroups.filter((og) => og.id !== selectedOfferGroup);
  }, [selectedOfferGroup, offerGroups]);

  const offersListParams = useMemo<CommissioningOffersListParams>(
    () => ({
      year: selectedYear,
      delivery_week: selectedWeek,
      offer_group: selectedOfferGroup!,
    }),
    [selectedYear, selectedWeek, selectedOfferGroup],
  );

  // ``isFetching`` (not ``isLoading``) so the grid overlay shows on
  // every refetch — with the global ``staleTime: 0`` a revisited
  // year/week/offer-group key has ``isLoading === false``.
  const { data: offersData, isFetching, isError } = useCommissioningOffersList(
    offersListParams,
    {
      query: { enabled: !!selectedOfferGroup },
    },
  );

  // Derive table rows directly from the query result. No local mirror —
  // the table is read-only via permissions below; any "data change" path
  // goes through invalidateData() which refetches.
  const data = useMemo<TableRecord[]>(
    () => (offersData ?? []) as unknown as TableRecord[],
    [offersData],
  );

  const invalidateData = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getCommissioningOffersListQueryKey(offersListParams),
    });
  }, [queryClient, offersListParams]);
  const { onDeleteSuccess } = useInvalidateAfterTableMutation(invalidateData);
  // A save doesn't refetch the list, but ``allFinalized`` reads it: an offer added
  // after finalizing has to close the sending and printing again.
  const onSaveSuccess = useCallback(
    (saved: TableRecord, action: "create" | "update") => {
      writeIntoQuery<TableRecord[]>(
        queryClient,
        getCommissioningOffersListQueryKey(offersListParams),
        (cached) =>
          action === "create"
            ? cached && [saved, ...cached]
            : cached?.map((row) =>
                row.id === saved.id ? { ...row, ...saved } : row,
              ),
      );
    },
    [queryClient, offersListParams],
  );

  // `offer_group` is required by the type; we placeholder `""` when not
  // picked and rely on `enabled: !!selectedOfferGroup` below to avoid
  // firing the request. (Not `String(selectedOfferGroup)`: that serializes
  // `null` to the string "null".)
  const sendingStatusParams =
    useMemo<CommissioningOfferSendingStatusListParams>(
      () => ({
        year: selectedYear,
        delivery_week: selectedWeek,
        offer_group: selectedOfferGroup ?? "",
      }),
      [selectedYear, selectedWeek, selectedOfferGroup],
    );

  // ``isFetching`` for the same reason as the offers list above: this
  // table is the post-send verification surface, so a refetch must
  // show a spinner instead of stale sent/unsent markers.
  const { data: sendingStatusData, isFetching: statusLoading } =
    useCommissioningOfferSendingStatusList(sendingStatusParams, {
      query: {
        enabled: !!selectedOfferGroup,
      },
    });

  const sendingStatus = useMemo(
    () => sendingStatusData ?? [],
    [sendingStatusData],
  );

  const invalidateSendingStatus = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey:
        getCommissioningOfferSendingStatusListQueryKey(sendingStatusParams),
    });
  }, [queryClient, sendingStatusParams]);

  const resellersForPdf = useMemo(() => {
    if (!usePersonalizedOffers || sendingStatus.length === 0) return undefined;
    return sendingStatus.map(offerResellerInfo);
  }, [usePersonalizedOffers, sendingStatus]);

  const allFinalized = useMemo(() => {
    if (data.length === 0) return false;
    return data.every((record) => record.is_finalized === true);
  }, [data]);

  return {
    shareArticleFilters,
    shareArticles,
    refetchShareArticles,
    offerGroupsCount,
    currentOfferGroup,
    otherOfferGroups,
    data,
    isFetching,
    // A query that is switched off still reports the failure its key had,
    // and a retry would not run it.
    isError: isError && !!selectedOfferGroup,
    invalidateData,
    onSaveSuccess,
    onDeleteSuccess,
    sendingStatus,
    statusLoading,
    invalidateSendingStatus,
    resellersForPdf,
    allFinalized,
  };
}
