import { useCommissioningGranularityRetrieve } from "@shared/api/generated/commissioning/commissioning";
import type { CommissioningGranularityRetrieveParams } from "@shared/api/generated/models";

/** How finely a week is planned. ``share_option`` scopes the check to one
 *  share: a simple one (honey) can be day-consistent while a complex harvest
 *  share in the same week is not. ``day_number`` scopes it to one delivery
 *  day; without it the check covers all of them. */
export const useShareContentGranularity = (
  params: Partial<CommissioningGranularityRetrieveParams> = {},
) => {
  const enabled = !!params.year && !!params.delivery_week;

  const { data, isLoading, error, refetch } = useCommissioningGranularityRetrieve(
    // Year and week may still be missing; ``enabled`` holds the request back
    // until both are there.
    params as CommissioningGranularityRetrieveParams,
    { query: { enabled } },
  );

  return {
    weeksOk: data?.weeks_ok,
    daysOk: data?.days_ok,
    toursOk: data?.tours_ok,
    loading: isLoading,
    error,
    refetch,
  };
};
