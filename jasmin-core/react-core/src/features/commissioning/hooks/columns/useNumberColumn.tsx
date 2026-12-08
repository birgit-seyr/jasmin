import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";

interface NumberColumnOptions {
  /** The translated title; the article number's by default. */
  title?: string;
  dataIndex?: string;
  /** `text` where the number may hold letters, as an article number may. */
  inputType?: "positive_integer" | "text";
  required?: boolean;
  readOnly?: boolean;
  /** Keeps the number in view while a wide list scrolls sideways. */
  fixed?: boolean;
}

/**
 * A record's number: an article number, a list's `#` or a PLU. A whole
 * number sorts as one, 9 before 10.
 */
export const useNumberColumn = ({
  title,
  dataIndex = "number",
  inputType = "positive_integer",
  required = false,
  readOnly = false,
  fixed = false,
}: NumberColumnOptions = {}) => {
  const { t } = useTranslation();

  return useMemo<EditableColumnConfig<TableRecord>>(
    () => ({
      title: title ?? t("commissioning.article_number"),
      dataIndex,
      key: dataIndex,
      inputType,
      required,
      ...(readOnly ? { readOnly } : {}),
      ...(fixed ? { fixed } : {}),
      width: "6em",
      align: "left",
      sortable: true,
    }),
    [t, title, dataIndex, inputType, required, readOnly, fixed],
  );
};
