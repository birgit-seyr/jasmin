import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { useRoles } from "@shared/auth";
import type {
  EditableColumnConfig,
  SelectOption,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { OpenRecordButton } from "@shared/ui";
import SellerEditModal from "../../modals/SellerEditModal";
import { useSellers } from "../useSellers";

// Stable reference for the no-overrides case so the inner useMemo isn't
// invalidated on every render (see useIsActiveColumn for the same guard).
const EMPTY_OVERRIDES: Partial<EditableColumnConfig<TableRecord>> = {};

interface UseSellerColumnOptions {
  /** i18n key for the column title. Defaults to "commissioning.seller". */
  titleKey?: string;
  /** Extra column props merged last (align, sortable, width overrides, …). */
  overrides?: Partial<EditableColumnConfig<TableRecord>>;
}

/**
 * The "seller" select column of the planning and purchase pages. Writes the
 * seller id to `seller` and displays `seller_name` (the row's derived label).
 * Sellers are loaded internally via useSellers, so callers only tweak
 * title/overrides.
 * For the office, an arrow after the name opens the supplier's edit dialog.
 */
export const useSellerColumn = ({
  titleKey = "commissioning.seller",
  overrides = EMPTY_OVERRIDES,
}: UseSellerColumnOptions = {}): EditableColumnConfig<TableRecord> => {
  const { t } = useTranslation();
  const { sellers } = useSellers();
  const { isOffice } = useRoles();

  return useMemo(() => {
    const sellerOptions = sellers as SelectOption[];
    return {
      title: <>{t(titleKey)}</>,
      dataIndex: "seller_name",
      key: "seller_name",
      inputType: "select",
      // Not required → EditableTable's FormInput auto-prepends a blank "clear"
      // option, so the seller can be reset to none without a per-column flag.
      required: false,
      width: "16em",
      options: sellerOptions,
      foreignKey: {
        valueField: "seller",
        displayField: "seller_name",
      },
      render: (value: unknown, record: TableRecord) => (
        <>
          {value as string}
          {isOffice && record.seller ? (
            <OpenRecordButton
              label={t("commissioning.edit_seller")}
              renderDialog={(close) => (
                <SellerEditModal
                  sellerId={String(record.seller)}
                  onClose={close}
                />
              )}
            />
          ) : null}
        </>
      ),
      ...overrides,
    };
  }, [t, titleKey, sellers, overrides, isOffice]);
};
