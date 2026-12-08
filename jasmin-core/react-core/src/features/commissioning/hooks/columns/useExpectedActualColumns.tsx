import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { ToolTipIcon } from "@shared/ui";
import { formatAmountForUnit } from "@shared/utils";
import { useNumberFormat } from "@hooks/useNumberFormat";

interface ExpectedActualColumnsOptions {
  /** The expected column's key. */
  expectedKey: string;
  expectedTitleKey: string;
  /** A hint beside the expected column's title. */
  expectedTooltipKey?: string;
  /** What the plan expects for a row; null shows nothing. A stable function. */
  expectedAmount: (row: TableRecord) => unknown;
  actualTitleKey: string;
  /** What was recorded for a row; null shows nothing. A stable function. The
   *  cell edits the row's ``amount``. */
  actualAmount: (row: TableRecord) => unknown;
  /** A stock count: whole numbers, and "-" for a row not counted yet. */
  wholeNumbers?: boolean;
}

/**
 * The expected amount of a documentation row, shown only, beside the actual
 * amount the staff enter, both at the unit's precision.
 */
export function useExpectedActualColumns({
  expectedKey,
  expectedTitleKey,
  expectedTooltipKey,
  expectedAmount,
  actualTitleKey,
  actualAmount,
  wholeNumbers = false,
}: ExpectedActualColumnsOptions) {
  const { t } = useTranslation();
  const { format } = useNumberFormat();

  return useMemo(() => {
    const amountText = (value: unknown, row: TableRecord) => {
      if (value == null || value === "") return wholeNumbers ? "-" : "";
      const amount = Number(value);
      return wholeNumbers
        ? format(amount, 0)
        : formatAmountForUnit(amount, row.unit as string | undefined, format);
    };

    const expectedColumn: EditableColumnConfig<TableRecord> = {
      title: (
        <>
          {t(expectedTitleKey)}
          {expectedTooltipKey && <ToolTipIcon title={t(expectedTooltipKey)} />}
        </>
      ),
      dataIndex: expectedKey,
      key: expectedKey,
      width: "8em",
      align: "center",
      disabled: true,
      readOnly: true,
      render: (_: unknown, row: TableRecord) =>
        amountText(expectedAmount(row), row),
    };
    const actualColumn: EditableColumnConfig<TableRecord> = {
      title: t(actualTitleKey),
      dataIndex: "amount",
      key: "amount",
      inputType: wholeNumbers ? "positive_integer" : "positive_decimal2",
      required: false,
      width: "8em",
      align: "center",
      render: (_: unknown, row: TableRecord) =>
        amountText(actualAmount(row), row),
    };
    return { expectedColumn, actualColumn };
  }, [
    t,
    format,
    expectedKey,
    expectedTitleKey,
    expectedTooltipKey,
    expectedAmount,
    actualTitleKey,
    actualAmount,
    wholeNumbers,
  ]);
}
