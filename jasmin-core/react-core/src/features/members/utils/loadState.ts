export type LoadState = "loaded" | "loading" | "failed";

/** Where the queries a card reads together stand, so that it says "none" only
 *  once it knows. A failed refetch keeps the data it has and counts as loaded. */
export function loadStateOf(
  ...queries: { data: unknown; isError: boolean }[]
): LoadState {
  const missing = queries.filter((query) => query.data === undefined);
  if (missing.some((query) => query.isError)) return "failed";
  return missing.length > 0 ? "loading" : "loaded";
}
