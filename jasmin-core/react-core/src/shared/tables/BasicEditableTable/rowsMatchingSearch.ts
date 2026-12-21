import type { TableRecord } from "./types";
import { isNewRow } from "../newRow";

/**
 * The rows a table search for ``searchText`` keeps: those with a value under
 * one of the columns that contains it, case ignored. The new row and the
 * summary row always stay, and an empty search keeps every row.
 */
export function rowsMatchingSearch<T extends TableRecord>(
  rows: T[],
  columns: readonly { dataIndex?: unknown }[],
  searchText: string,
): T[] {
  if (!searchText.trim()) return rows;
  const lower = searchText.toLowerCase();
  return rows.filter((record) => {
    if (isNewRow(record) || record.key === "summary-row") return true;
    return columns.some((col) => {
      const val = (record as Record<string, unknown>)[col.dataIndex as string];
      if (val == null) return false;
      return String(val).toLowerCase().includes(lower);
    });
  });
}
