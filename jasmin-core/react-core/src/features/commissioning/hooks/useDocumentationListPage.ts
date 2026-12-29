/**
 * The data/state scaffold every documentation page shares: the
 * year/week/[day] selectors and ``is_past``, one list query off them, the
 * invalidate-on-mutation wiring and the table's remount key. Which endpoint the
 * list comes from is the caller's: the documentation summary for most pages
 * ({@link useDocumentationSummaryPage}), a plain list endpoint for waste.
 */

import { useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { useCallback, useMemo, useState } from "react";
import { isWeekInPast } from "@shared/utils";
import { useInvalidateAfterTableMutation } from "@hooks/useInvalidateAfterTableMutation";
import { useYearWeekState } from "@hooks/useYearWeekState";

/**
 * A documentation list endpoint of the generated client: its query hook and
 * its query key. Keep it module-level, so its identity is stable.
 */
export interface DocumentationListQuery {
  // `any` params, as in `CrudResource`: each generated hook takes its own
  // `*Params` type, which an `unknown` parameter would not accept.
  useList: (
    params: any,
    options: { query: { enabled: boolean } },
  ) => { data?: unknown; isFetching: boolean; isError: boolean };
  getQueryKey: (params: any) => readonly unknown[];
}

interface UseDocumentationListPageOptions {
  listQuery: DocumentationListQuery;
  /**
   * Whether the page is day-scoped. When true (default) ``day_number`` is
   * part of the params and the remount key.
   */
  withDay?: boolean;
  /**
   * Extra params merged into the list query. MUST be referentially stable
   * (memoize at the call site) — it feeds the query key.
   */
  extraListParams?: Record<string, unknown>;
  /** Gate the list query (e.g. until a storage is selected). */
  queryEnabled?: boolean;
}

export function useDocumentationListPage({
  listQuery,
  withDay = true,
  extraListParams,
  queryEnabled = true,
}: UseDocumentationListPageOptions) {
  const {
    selectedYear,
    setSelectedYear,
    selectedWeek,
    setSelectedWeek,
    currentWeek,
  } = useYearWeekState();
  // Backend day numbers run 0 = Monday … 6 = Sunday.
  const [selectedDay, setSelectedDay] = useState<number | null>(() =>
    withDay ? dayjs().isoWeekday() - 1 : null,
  );
  const isPast = useMemo(
    () => isWeekInPast(selectedYear, selectedWeek),
    [selectedYear, selectedWeek],
  );
  const queryClient = useQueryClient();

  const listParams = useMemo(
    () => ({
      year: selectedYear,
      delivery_week: selectedWeek,
      is_past: isPast,
      ...(withDay ? { day_number: selectedDay! } : {}),
      ...extraListParams,
    }),
    [selectedYear, selectedWeek, selectedDay, isPast, withDay, extraListParams],
  );

  // ``isFetching`` (not ``isLoading``) so a revisited cached year/week/day
  // key still shows the grid overlay on refetch — with the global
  // ``staleTime: 0`` a cached remount has ``isLoading === false``.
  const { data: rawData, isFetching, isError } = listQuery.useList(listParams, {
    query: { enabled: queryEnabled },
  });

  const invalidateData = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: listQuery.getQueryKey(listParams),
    });
  }, [queryClient, listQuery, listParams]);

  const { onSaveSuccess, onDeleteSuccess } =
    useInvalidateAfterTableMutation(invalidateData);

  const tableKey = withDay
    ? `${selectedYear}-${selectedWeek}-${selectedDay}`
    : `${selectedYear}-${selectedWeek}`;

  return {
    selectedYear,
    setSelectedYear,
    selectedWeek,
    setSelectedWeek,
    currentWeek,
    selectedDay,
    setSelectedDay,
    isPast,
    listParams,
    rawData,
    isFetching,
    // A query that is switched off still reports the failure its key had,
    // and a retry would not run it.
    isError: isError && queryEnabled,
    invalidateData,
    onSaveSuccess,
    onDeleteSuccess,
    tableKey,
  };
}
