import type { TFunction } from "i18next";

import type { PackingBackup, PackingBulkBackup } from "@shared/api/generated/models";

/** An article planned to replace a packing-list row's own: on the boxes list
 *  with its amount per column, on the loose list with its total. The labels and
 *  the total's text are what the page adds for the printed list. */
export type RowBackup = Pick<PackingBackup, "share_article_name" | "unit" | "size"> &
  Partial<Pick<PackingBackup, "amounts">> &
  Partial<Pick<PackingBulkBackup, "total_amount">> & {
    unit_label?: string;
    size_label?: string;
    total_amount_text?: string;
  };

/** The backups of a packing-list row. */
export const rowBackups = (row: object): RowBackup[] =>
  (row as { backups?: RowBackup[] }).backups ?? [];

/** A backup's amount in one column of the boxes list, which says so where the
 *  delivery stations get different amounts. */
export const backupCellText = (
  backup: RowBackup,
  columnKey: string,
  amountText: (value: unknown, backup: RowBackup) => string,
  t: TFunction,
): string => {
  const amount = backup.amounts?.[columnKey];
  return amount === null
    ? t("commissioning.backup_amount_varies")
    : amountText(amount, backup);
};
