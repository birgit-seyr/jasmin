import { useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import type { MemberRecord } from "@features/members/pages/types";
import {
  getCommissioningMemberDashboardStatisticsRetrieveQueryKey,
  getCommissioningMembersListQueryKey,
} from "@shared/api/generated/commissioning/commissioning";
import { writeSavedRowIntoQuery } from "@shared/utils/writeIntoQuery";

/**
 * Keeps the members page's cached list current without a refetch, which would
 * re-sort and re-page the table: the "needs attention" counts read that list,
 * and a status action patches the member's row in it.
 */
export function useMemberListCache() {
  const queryClient = useQueryClient();

  /** Reloads the tiles above the list, which the server counts. */
  const refreshStatistics = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getCommissioningMemberDashboardStatisticsRetrieveQueryKey(),
    });
  }, [queryClient]);

  /** The table's `onSaveSuccess`. A member added in the table has to be in the
   *  list, or a later status action finds no row to patch. */
  const writeSavedMember = useCallback(
    (saved: MemberRecord, action: "create" | "update") => {
      writeSavedRowIntoQuery(
        queryClient,
        getCommissioningMembersListQueryKey(),
        saved,
        action,
      );
      refreshStatistics();
    },
    [queryClient, refreshStatistics],
  );

  /** Merges `patch` into the member's row. */
  const patchRowById = useCallback(
    (id: unknown, patch: Record<string, unknown>) => {
      queryClient.setQueriesData<MemberRecord[]>(
        { queryKey: getCommissioningMembersListQueryKey() },
        (cached) =>
          Array.isArray(cached)
            ? cached.map((row) => (row.id === id ? { ...row, ...patch } : row))
            : cached,
      );
    },
    [queryClient],
  );

  return { writeSavedMember, patchRowById, refreshStatistics };
}
