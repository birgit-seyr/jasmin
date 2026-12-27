import { nodeText } from "@shared/utils/nodeText";
import type { EditableColumnConfig, TableRecord } from "./types";

// Programmatic accessible name for the inline-edit control: a SR user tabbing
// into the cell otherwise hears an unlabeled "edit text" with no column
// context. The column's own name first, then its title's text, and the
// dataIndex only for a title without any text.
export const inputAriaLabel = <T extends TableRecord>(
  columnConfig: EditableColumnConfig<T> | null,
  dataIndex: string,
): string =>
  columnConfig?.ariaLabel || nodeText(columnConfig?.title) || dataIndex;
