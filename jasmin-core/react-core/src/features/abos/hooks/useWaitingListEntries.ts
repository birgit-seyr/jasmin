import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo } from "react";
import {
  getCommissioningAbosListQueryKey,
  useCommissioningAbosList,
} from "@shared/api/generated/commissioning/commissioning";
import type { CommissioningAbosListParams } from "@shared/api/generated/models";
import type { SubscriptionRecord } from "@features/abos/pages/types";
import { useRefreshCapacity } from "./useRefreshCapacity";

const QUEUED_PARAMS: CommissioningAbosListParams = { on_waiting_list: true };
// An offer the member declined or let expire takes its draft off the list;
// the waiting list shows the draft below the queue for the office to delete.
const DECLINED_OR_EXPIRED_PARAMS: CommissioningAbosListParams = {
  waiting_list_offer_declined_or_expired: true,
};

/**
 * The waiting list's rows: the queued entries, then the drafts whose offer was
 * declined or expired, with one refresh for both.
 */
export function useWaitingListEntries() {
  const queryClient = useQueryClient();
  const refreshCapacity = useRefreshCapacity();
  const queued = useCommissioningAbosList(QUEUED_PARAMS);
  const declinedOrExpired = useCommissioningAbosList(DECLINED_OR_EXPIRED_PARAMS);

  const data = useMemo(
    () =>
      [
        ...(queued.data ?? []),
        ...(declinedOrExpired.data ?? []),
      ] as unknown as SubscriptionRecord[],
    [queued.data, declinedOrExpired.data],
  );

  const invalidateData = useCallback(() => {
    for (const params of [QUEUED_PARAMS, DECLINED_OR_EXPIRED_PARAMS]) {
      void queryClient.invalidateQueries({
        queryKey: getCommissioningAbosListQueryKey(params),
      });
    }
    // An offer holds a place, a confirm takes it and a deletion can free it.
    refreshCapacity();
  }, [queryClient, refreshCapacity]);

  return {
    data,
    isLoading: queued.isLoading || declinedOrExpired.isLoading,
    invalidateData,
  };
}
