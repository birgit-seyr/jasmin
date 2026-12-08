import { useCallback, useMemo } from "react";
import { useTranslation } from "react-i18next";
import DiffCell from "@shared/ui/DiffCell";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { editableOnlyOnCreate } from "@shared/utils";
import type { CrateOption } from "../useCrates";
import { useCrates } from "../useCrates";
import { useNoteColumn } from "@hooks/columns/useNoteColumn";
import { useLinePriceColumns } from "./useLinePriceColumns";

/**
 * The fields the crate columns read. An order's crate lines and a delivery
 * note's or an invoice's both carry them; the diff fields only a document's.
 */
export interface CrateColumnRow extends TableRecord {
  crate_type?: string;
  crate_type_name?: string | null;
  amount?: number | string | null;
  price_per_unit?: number | string | null;
  rabatt?: number | null;
  tax_rate?: number | string | null;
  line_netto?: number | string | null;
  note?: string | null;
  amount_differs?: boolean;
  original_amount?: string;
  price_per_unit_differs?: boolean;
  original_price_per_unit?: string;
  rabatt_differs?: boolean;
  original_rabatt?: string;
}

interface CratesColumnOptions {
  disableCrateType?: (record: Record<string, unknown>) => boolean;
  columnsPrices?: unknown[];
  without_price?: boolean;
  /** The date a picked crate's price and VAT rate are those of — the
   *  document's delivery or invoice date; today when left out. */
  priceDate?: string | null;
  [key: string]: unknown;
}

export const useCratesColumns = (options: CratesColumnOptions = { without_price: false }) => {
  const { t } = useTranslation();
  const {
    disableCrateType = editableOnlyOnCreate,
    without_price = false,
    priceDate,
    ...columnOverrides
  } = options;
  const { crates } = useCrates({
    includeNullOption: false,
    get_price_info: true,
    price_date: priceDate ?? undefined,
  });
  const { noteColumn } = useNoteColumn();
  // A crate line on a document shows what it had before; the crate's VAT
  // rate is set with the crate (handleCrateChange) and counts as it is.
  const linePriceColumns = useLinePriceColumns({
    withDiffs: true,
    taxRateLocked: true,
  });

  const handleCrateChange = useCallback(
    (crateValue: unknown, record: Record<string, unknown>, form: { setFieldsValue: (values: Record<string, unknown>) => void }) => {
      const selectedCrate = crates.find((c) => c.value === crateValue);
      if (!selectedCrate || !("id" in selectedCrate)) return {};

      const crateData = selectedCrate as CrateOption & { price?: number; tax_rate?: number };
      const price = Number(crateData.price) || 0;
      const taxRate = crateData.tax_rate;

      // The crate selection changed, so always overwrite price + tax with the
      // NEW crate's values — clearing them when the new crate has none. Don't
      // guard on `!record.price_per_unit`: that leaves a prior crate's price in
      // place, so switching crates would show a stale price.
      form.setFieldsValue({
        price_per_unit: price > 0 ? price : null,
        tax_rate: taxRate !== undefined && taxRate !== null ? taxRate : null,
      });
      return {};
    },
    [crates],
  );

  const cratesColumns = useMemo<EditableColumnConfig<CrateColumnRow>[]>(() => {
    const baseColumns: EditableColumnConfig<CrateColumnRow>[] = [
      {
        title: t("commissioning.crate_type_name"),
        dataIndex: "crate_type_name",
        key: "crate_type_name",
        inputType: "select",
        required: true,
        align: "left",
        width: "16em",
        options: crates,
        disabled: disableCrateType,
        onFieldChange: handleCrateChange,
        foreignKey: {
          valueField: "crate_type",
          displayField: "crate_type_name",
        },
        render: (_: unknown, record) => (
          <div>
            <span>{record.crate_type_name}</span>
          </div>
        ),
      },
      {
        title: t("commissioning.amount"),
        dataIndex: "amount",
        key: "amount",
        inputType: "negative_integer",
        required: true,
        align: "center",
        width: "8em",
        render: (_: unknown, record) => (
          <DiffCell
            value={record.amount}
            differs={record.amount_differs}
            original={record.original_amount}
          />
        ),
      },
    ];

    if (!without_price) {
      baseColumns.push(
        linePriceColumns.pricePerUnit,
        linePriceColumns.rabatt,
        linePriceColumns.lineNetto,
        linePriceColumns.taxRate,
      );
    }

    baseColumns.push(noteColumn);

    return baseColumns.map((col) => ({
      ...col,
      ...(columnOverrides[col.key ?? ""] as
        | Partial<EditableColumnConfig<CrateColumnRow>>
        | undefined),
    }));
  }, [
    crates,
    t,
    disableCrateType,
    noteColumn,
    columnOverrides,
    linePriceColumns,
    handleCrateChange,
    without_price,
  ]);

  return {
    cratesColumns,
    crates,
  };
};
