import { useCallback, useRef } from "react";
import { useIsMutating, useQueryClient } from "@tanstack/react-query";
import type { Mutation } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import {
  getCommissioningDeliveryToursListQueryKey,
  getCommissioningDeliveryToursUpdateToursCreateMutationKey,
  useCommissioningDeliveryToursUpdateToursCreate,
} from "@shared/api/generated/commissioning/commissioning";
import type { CommissioningDeliveryToursUpdateToursCreateMutationVariables } from "@shared/api/generated/commissioning/commissioning";
import type {
  DeliveryTourResponse,
  DeliveryTourUpdateRequest,
} from "@shared/api/generated/models";
import { notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";

/** The running saves of one day's plan, whichever visit to the page started them. */
const savesOfDay = (deliveryDay: string | null) => ({
  mutationKey: getCommissioningDeliveryToursUpdateToursCreateMutationKey(),
  predicate: (mutation: Mutation) => {
    const saved = mutation.state.variables as
      | CommissioningDeliveryToursUpdateToursCreateMutationVariables
      | undefined;
    return saved?.data.delivery_day === deliveryDay;
  },
});

/** A saved plan as the list query holds it. The names and station-day ids, which
 *  the tour page doesn't read, come with the fetch after the save. */
const asListedPlan = (
  tours: DeliveryTourUpdateRequest[],
): DeliveryTourResponse[] =>
  tours.map((tour) => ({
    tour_number: tour.tour_number,
    positions: tour.positions.map((stop) => ({
      ...stop,
      delivery_station_name: "",
      delivery_station_day_id: "",
    })),
  }));

/**
 * Saves a delivery day's tour plan as a whole. The cached plan takes each edit
 * at once and loses it again when the server refuses it.
 */
export function useSaveTourPlan(deliveryDay: string | null) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  // Each day's plan as the server last confirmed it, for a refused save to put
  // back.
  const confirmedPlansRef = useRef(new Map<string, DeliveryTourResponse[]>());
  // Counts the saves started, so only the newest edit is written to the cache.
  const saveCountRef = useRef(0);

  // A refused save is reported here, so the app-wide mutation toast stays
  // silent. Each save sends the whole plan, so they run one after the other: an
  // earlier one must never land last.
  const {
    mutate,
    isPending: isSaving,
    isError: saveFailed,
  } = useCommissioningDeliveryToursUpdateToursCreate({
    mutation: {
      scope: { id: "delivery-tours-save" },
      meta: { silent: true },
      onSuccess: (_response, { data }) => {
        confirmedPlansRef.current.set(
          data.delivery_day,
          asListedPlan(data.tours),
        );
      },
      onError: (error, { data }) => {
        // Keyed, so queued saves refused in turn show one toast.
        notify.error(
          getErrorMessage(error, t("commissioning.tour_save_failed")),
          "delivery-tours-save",
        );
        // A newer save of the day replaces the plan as a whole, so only the
        // last one puts it back. The failing save still counts as running here.
        if (queryClient.isMutating(savesOfDay(data.delivery_day)) > 1) return;
        const queryKey = getCommissioningDeliveryToursListQueryKey({
          delivery_day: data.delivery_day,
        });
        const confirmed = confirmedPlansRef.current.get(data.delivery_day);
        if (confirmed) queryClient.setQueryData(queryKey, confirmed);
        void queryClient.invalidateQueries({ queryKey, exact: true });
      },
    },
  });

  const savePlan = useCallback(
    (tours: DeliveryTourUpdateRequest[]) => {
      if (deliveryDay === null) return;
      const queryKey = getCommissioningDeliveryToursListQueryKey({
        delivery_day: deliveryDay,
      });
      const cachedPlan =
        queryClient.getQueryData<DeliveryTourResponse[]>(queryKey);
      if (cachedPlan && !queryClient.isMutating(savesOfDay(deliveryDay))) {
        confirmedPlansRef.current.set(deliveryDay, cachedPlan);
      }
      const saveNumber = ++saveCountRef.current;
      // Each save replaces the day's whole plan, so the cached plan has to hold
      // this edit: coming back to the day, the next save would delete it
      // otherwise. A fetch still running read the plan before the edit. Written
      // once the fetch is cancelled, which puts back what was cached when it
      // started.
      void queryClient.cancelQueries({ queryKey, exact: true }).then(() => {
        if (saveNumber !== saveCountRef.current) return;
        queryClient.setQueryData<DeliveryTourResponse[]>(
          queryKey,
          (cached) => cached && asListedPlan(tours),
        );
      });
      mutate({ data: { delivery_day: deliveryDay, tours } });
    },
    [queryClient, mutate, deliveryDay],
  );

  const isSavingDay = useIsMutating(savesOfDay(deliveryDay)) > 0;
  return { savePlan, isSaving, isSavingDay, saveFailed };
}
