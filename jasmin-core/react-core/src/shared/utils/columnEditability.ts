import type { Key } from "react";
import { DATE_RANGE_STATUS_COLOR, getDateRangeStatus } from "./dateRangeStatus";
import { isNewRow } from "@shared/tables/newRow";

interface FieldDisabledRecord {
  key?: Key | null;
  can_be_deleted?: boolean | null;
}

export const isFieldDisabled = (record: FieldDisabledRecord): boolean => {
  // A new row (key -1) is always editable.
  if (isNewRow(record)) {
    return false;
  }

  // If can_be_deleted is undefined or null, allow editing
  if (record.can_be_deleted === undefined || record.can_be_deleted === null) {
    return false;
  }

  // Disable if record cannot be deleted
  return !record.can_be_deleted;
};

/**
 * Locks a cell the server refuses to change while rows outside the record use
 * it, by the record's `in_use` flag, the server's own rule. Unlike
 * {@link isFieldDisabled} it leaves a record whose only rows go with it, such
 * as its prices, editable. A new row is always editable.
 */
export const isLockedWhileInUse = (record: {
  key?: Key | null;
  in_use?: boolean | null;
}): boolean => !isNewRow(record) && record.in_use === true;

/**
 * "Editable only on a new row" predicate. New rows carry the sentinel key
 * `-1`; every persisted row has a real key, so its cell stays locked. This is
 * a DIFFERENT rule from {@link isFieldDisabled} (which keys off
 * `can_be_deleted`) — it's purely new-vs-existing, so a column using it locks
 * the cell on every saved row.
 */
export const editableOnlyOnCreate = (
  record: Record<string, unknown>,
): boolean => !isNewRow(record);

export const getStatusColor = (
  validFrom: unknown,
  validUntil: unknown,
): string => DATE_RANGE_STATUS_COLOR[getDateRangeStatus(validFrom, validUntil)];
