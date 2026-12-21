import type { Key } from "react";

/** The ``key`` of the unsaved row a table opens for a new record. */
export const NEW_ROW_KEY = -1;

/** Whether ``record`` is the unsaved row a table opens for a new record. */
export function isNewRow(record: { key?: Key | null } | null | undefined): boolean {
  return record?.key === NEW_ROW_KEY;
}
