import { useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import {
  getCommissioningDeliveryStationsDaysListQueryKey,
  getCommissioningShareTypeVariationsListQueryKey,
} from "@shared/api/generated/commissioning/commissioning";

/**
 * Refetches the free places of the stations and sizes. For everything that
 * takes or frees one: a subscription, a waiting-list offer, a delivery that
 * moves to another station or gets a joker.
 */
export function useRefreshCapacity(): () => void {
  const queryClient = useQueryClient();
  return useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getCommissioningDeliveryStationsDaysListQueryKey(),
    });
    void queryClient.invalidateQueries({
      queryKey: getCommissioningShareTypeVariationsListQueryKey(),
    });
  }, [queryClient]);
}
