import type { TFunction } from "i18next";
import { StatusButton } from "@shared/ui";
import type { EditableColumnConfig, TableRecord } from "./BasicEditableTable/types";
import { isNewRow } from "./newRow";

interface UserStatusColumnOptions<T> {
  t: TFunction;
  /** The row's login status, as ``useUserInfoModal`` reads it. */
  getUserStatus: (record: T) => { variant: string };
  /** Open the login dialog for the clicked row. */
  onOpen: (record: T) => void;
  sorter: (a: T, b: T) => number;
}

/**
 * Shared "login status" column of the members and resellers tables: a rotated
 * ``checkbox-column-title`` header and a {@link StatusButton} whose icon shows
 * whether the row has a login and in which state; clicking it opens the login
 * dialog. A row not saved yet has no login, so it shows no button.
 */
export function userStatusColumn<T extends TableRecord>({
  t,
  getUserStatus,
  onOpen,
  sorter,
}: UserStatusColumnOptions<T>): EditableColumnConfig<T> {
  return {
    title: <div className="checkbox-column-title">{t("members.user_status")}</div>,
    dataIndex: "user_status",
    key: "user_status",
    align: "center",
    width: "4em",
    disabled: true,
    render: (_value: unknown, record: T) =>
      isNewRow(record) || !record.id ? null : (
        <StatusButton
          variant={getUserStatus(record).variant}
          onClick={() => onOpen(record)}
        />
      ),
    sorter,
    showSorterTooltip: false,
  };
}
