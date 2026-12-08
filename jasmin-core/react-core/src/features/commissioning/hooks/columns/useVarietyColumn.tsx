import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";

interface VarietyColumnOptions {
  disabled?: EditableColumnConfig<TableRecord>["disabled"];
  readOnly?: boolean;
}

/** The variety a line or article names, as free text. */
export const useVarietyColumn = ({
  disabled,
  readOnly = false,
}: VarietyColumnOptions = {}) => {
  const { t } = useTranslation();

  return useMemo<EditableColumnConfig<TableRecord>>(
    () => ({
      title: t("commissioning.sort"),
      dataIndex: "sort",
      key: "sort",
      inputType: "text",
      required: false,
      ...(disabled !== undefined ? { disabled } : {}),
      ...(readOnly ? { readOnly } : {}),
      width: "10em",
      align: "left",
    }),
    [t, disabled, readOnly],
  );
};
