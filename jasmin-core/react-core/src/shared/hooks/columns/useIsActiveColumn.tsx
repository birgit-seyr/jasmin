import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import ToolTipIcon from "@shared/ui/ToolTipIcon";

/** Column overrides, plus the tooltip for a list where switching an entry off
 *  does more than hide it. */
type IsActiveColumnOptions = Partial<EditableColumnConfig<TableRecord>> & {
  tooltipTitle?: string;
};

// A single stable reference for the no-args case. Without this, `options = {}`
// allocates a fresh object on every call, which would invalidate the inner
// useMemo and hand callers a brand-new column each render.
const EMPTY_OPTIONS: IsActiveColumnOptions = {};

export const useIsActiveColumn = (
  options: IsActiveColumnOptions = EMPTY_OPTIONS,
) => {
  const { t } = useTranslation();

  const isActiveColumn = useMemo<EditableColumnConfig<TableRecord>>(() => {
    const { tooltipTitle, ...overrides } = options;
    return {
      title: (
        <>
          {t("commissioning.is_active")}
          <ToolTipIcon
            title={tooltipTitle ?? t("tooltip.is_active_description")}
          />
        </>
      ),
      dataIndex: "is_active",
      key: "is_active",
      inputType: "checkbox",
      required: false,
      sortable: true,
      ...overrides,
    };
  }, [t, options]);

  return isActiveColumn;
};
