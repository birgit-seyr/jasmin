import {
  formatAmountForUnit,
  withoutFloatNoise,
} from "@shared/utils/amountFormat";
import { splitAtDecimalMark, type SplitNumber } from "./splitNumber";

/**
 * The purchase list as its printed sheet lays it out: a row per article to
 * order, the amount per packaging unit and the packaging units to order each
 * cut at the decimal mark, so that the marks of a column stand one under
 * another.
 */

export interface PurchaseSheetRow {
  key: string;
  /** The article's name, with its size where that isn't medium. */
  article: string;
  unitLabel: string;
  /** null for an article without an amount per packaging unit. */
  amountPerPu: SplitNumber | null;
  /** The packaging units to order; null where there are none. */
  packagingUnits: SplitNumber | null;
  /** The amount to order in the article's unit, only on a row without an
   *  amount per packaging unit, which can't count it in packaging units. */
  amountInUnit?: SplitNumber | null;
  note: string;
}

interface SheetNumberFormat {
  format: (value: number, decimals: number) => string;
  decimalChar: string;
}

/** The sheet's rows from the purchase list's computed rows, in their order. */
export function buildPurchaseSheetRows(
  records: Record<string, unknown>[],
  numbers: SheetNumberFormat,
): PurchaseSheetRow[] {
  const split = (value: number) =>
    value > 0
      ? splitAtDecimalMark(numbers.format(value, 2), numbers.decimalChar)
      : null;
  // What the plan still needs, next week's part included where it is on the
  // list, with the office's correction.
  const amountInUnit = (record: Record<string, unknown>) => {
    const amount = withoutFloatNoise(
      Number(record.computed_to_purchase_combined ?? 0) +
        Number(record.additional_theoretical_purchase_amount ?? 0),
    );
    const text = formatAmountForUnit(amount, record.unit as string, numbers.format);
    return amount > 0 ? splitAtDecimalMark(text, numbers.decimalChar) : null;
  };
  return records.map((record, index) => {
    const amountPerPu = split(Number(record.amount_per_pu));
    return {
      key: String(record.id ?? record.key ?? index),
      article: String(record.computed_article_with_size ?? ""),
      unitLabel: String(record.computed_unit_label ?? ""),
      amountPerPu,
      packagingUnits: split(Number(record.computed_total_purchase_list_amount)),
      amountInUnit: amountPerPu ? undefined : amountInUnit(record),
      note: (record.note as string | null) ?? "",
    };
  });
}
