import { useCallback, useEffect, useMemo, useRef } from "react";
import type { Dispatch, SetStateAction } from "react";

type OrderTable = "offers" | "articles";
type Row = { id?: unknown };

interface UseOrderTableRowsOptions<T extends Row> {
  setData: Dispatch<SetStateAction<T[]>>;
  /** The rows each table shows right now, filters applied. */
  shownOffers: T[];
  shownArticles: T[];
  /** Brings a row the table hands back into the shape ``data`` holds. */
  toDataRow: (row: Record<string, unknown>) => T;
  /** Called with the first row of a change, which carries the order's metadata. */
  onOrderRow: (row: Record<string, unknown>) => void;
}

/**
 * The ``onDataChange`` handlers of the Orders page's offers and articles
 * tables. Each table shows a slice of one ``data`` list (the offers table
 * hides unordered offers on request), so a table's rows are merged into it
 * rather than replacing it: a row the table showed and no longer hands back
 * was deleted, a row ``data`` doesn't hold yet is new and goes on top.
 */
export function useOrderTableRows<T extends Row>({
  setData,
  shownOffers,
  shownArticles,
  toDataRow,
  onOrderRow,
}: UseOrderTableRowsOptions<T>) {
  const shownIds = useRef<Record<OrderTable, Set<string>>>({
    offers: new Set(),
    articles: new Set(),
  });
  useEffect(() => {
    shownIds.current = {
      offers: new Set(shownOffers.map((row) => String(row.id))),
      articles: new Set(shownArticles.map((row) => String(row.id))),
    };
  }, [shownOffers, shownArticles]);

  const merge = useCallback(
    (table: OrderTable, newData: Record<string, unknown>[]) => {
      const tableRows = newData.map(toDataRow);
      const tableRowsById = new Map(tableRows.map((row) => [String(row.id), row]));
      const removedIds = new Set(
        [...shownIds.current[table]].filter((id) => !tableRowsById.has(id)),
      );
      setData((previous) => {
        const previousIds = new Set(previous.map((row) => String(row.id)));
        const added = tableRows.filter((row) => !previousIds.has(String(row.id)));
        const kept = previous
          .filter((row) => !removedIds.has(String(row.id)))
          .map((row) => tableRowsById.get(String(row.id)) ?? row);
        return [...added, ...kept];
      });
      const [firstRow] = newData;
      if (firstRow?.order_number) onOrderRow(firstRow);
    },
    [setData, toDataRow, onOrderRow],
  );

  return useMemo(
    () => ({
      offers: (newData: Record<string, unknown>[]) => merge("offers", newData),
      articles: (newData: Record<string, unknown>[]) => merge("articles", newData),
    }),
    [merge],
  );
}
