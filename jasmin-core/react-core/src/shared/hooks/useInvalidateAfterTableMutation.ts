import { useMemo } from "react";

/** Saves need no refetch: ``EditableTable`` already holds the saved row. */
const keepTableRows = () => {};

/**
 * Returns a pair of ``EditableTable`` callbacks that invalidate the
 * underlying list query ONLY on delete. Saves — both CREATE and
 * UPDATE — leave the local state ``EditableTable`` already maintains
 * untouched.
 *
 * Mutation policy:
 *
 *   * CREATE → no invalidate. The API response carries the saved
 *     row; ``EditableTable`` inserts it at the top (where the "+ Add
 *     row" placeholder sat) and pins it there across refetches. For
 *     large list pages (Members, Subscriptions, ListShareArticles, ...) a
 *     per-save full refetch is expensive — and unnecessary, because
 *     the local-state update already shows the office what they just
 *     created.
 *   * UPDATE → no invalidate. Same as CREATE: the API response is
 *     the truth for that row, ``EditableTable`` replaces it in-place
 *     in local state. A refetch here would re-apply the backend's
 *     default ordering and yank the just-edited row out from under
 *     the office mid-flow ("rows spring around").
 *   * DELETE → invalidate. The row needs to disappear from the
 *     table and from pagination totals; refetch is the safe default.
 *
 * **Modals or small forms where a saved row's child relations also
 * change** (e.g. ``ShareTypeVariationModal`` showing prices that
 * live on a separate query) need a refetch on create to see those
 * downstream effects. Those callers provide their own
 * ``onSaveSuccess`` that invalidates on ``action === "create"``. See
 * ``InvoiceModal``, ``DeliveryNoteModal`` and ``ShareTypeVariationModal``
 * for the canonical pattern.
 *
 * Wire it on a page::
 *
 *     const invalidate = useCallback(() => {
 *       queryClient.invalidateQueries({ queryKey: listQueryKey });
 *     }, [queryClient, listQueryKey]);
 *     const { onSaveSuccess, onDeleteSuccess } =
 *       useInvalidateAfterTableMutation(invalidate);
 *     <EditableTable
 *       onSaveSuccess={onSaveSuccess}
 *       onDeleteSuccess={onDeleteSuccess}
 *       ...
 *     />
 *
 * **Do not** also pass ``onDataChange={invalidate}`` — that fires
 * after every local-state change (every keystroke during inline
 * edit) inside ``EditableTable`` and produces a refetch storm. The
 * save / delete success callbacks are the right level of
 * granularity.
 *
 * If a page needs to do something extra on save (e.g. refetch a
 * sibling query that this list doesn't cover, or deliberately
 * SKIP invalidation for an interactive grid where mid-flow
 * reordering would break the planner's flow), provide a custom
 * ``onSaveSuccess`` — see ``PlanningShareContentBase`` for an
 * example that does NOT invalidate on normal saves (only on the
 * cleared-placeholder edge case).
 */
export function useInvalidateAfterTableMutation(invalidate: () => void) {
  return useMemo(
    () => ({ onSaveSuccess: keepTableRows, onDeleteSuccess: () => invalidate() }),
    [invalidate],
  );
}
