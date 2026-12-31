import { useMemo } from "react";
import { useCommissioningShareTypeVariationsList } from "@shared/api/generated/commissioning/commissioning";
import type { ShareTypeVariation, CommissioningShareTypeVariationsListParams } from "@shared/api/generated/models";
import { toOptions, type Option } from "@hooks/internal/toOptions";

export type ShareTypeVariationOption = Option<ShareTypeVariation>;

export const useShareTypeVariations = (params: CommissioningShareTypeVariationsListParams | null = {}) => {
  const { data, isLoading, isSuccess, isError, error, refetch } = useCommissioningShareTypeVariationsList(
    params ?? {},
    { query: { enabled: params !== null } },
  );

  const shareTypeVariations: ShareTypeVariationOption[] = useMemo(
    () => toOptions(data, (variation) => variation.size!),
    [data],
  );

  return {
    shareTypeVariations,
    shareTypeVariationsCount: shareTypeVariations.length,
    loading: isLoading,
    loaded: isSuccess,
    error,
    // The list failed to load; a failed refetch keeps the list it has.
    failed: isError && data === undefined,
    refetch,
  };
};
