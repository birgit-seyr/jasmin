import type { QueryClient, QueryKey } from "@tanstack/react-query";

/**
 * Writes what a save answered into a cached query. A request for the same query
 * that is still running may have been read before the save, so it is replaced by
 * a new one: its older answer would undo the write.
 */
export function writeIntoQuery<TData>(
  queryClient: QueryClient,
  queryKey: QueryKey,
  update: (cached: TData | undefined) => TData | undefined,
): void {
  queryClient.setQueryData<TData>(queryKey, update);
  if (queryClient.isFetching({ queryKey, exact: true }) > 0) {
    void queryClient.invalidateQueries({ queryKey, exact: true });
  }
}

/** Writes a row a table saved into the cached list: a new one first, an edited
 *  one in its place. */
export function writeSavedRowIntoQuery<TRow extends { id?: unknown }>(
  queryClient: QueryClient,
  queryKey: QueryKey,
  saved: TRow,
  action: "create" | "update",
): void {
  writeIntoQuery<TRow[]>(queryClient, queryKey, (cached) =>
    action === "create"
      ? cached && [saved, ...cached]
      : cached?.map((row) => (row.id === saved.id ? { ...row, ...saved } : row)),
  );
}
