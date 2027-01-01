import type { FormInstance } from "antd";
import { sameCellValue } from "@shared/tables/BasicEditableTable/duplicateErrors";
import { RowSaveRefused } from "@shared/tables/BasicEditableTable/RowSaveRefused";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";
import { isNewRow } from "@shared/tables";

/**
 * Shared `customEdit` seed for the reseller content tables (InvoiceModal +
 * DeliveryNoteModal). A brand-new row (`key === -1`) is pre-filled with the
 * default size / unit and the tenant's default article tax rate, so the
 * `OrderableItem` NOT NULL `tax_rate` constraint is satisfied even before a
 * share article is picked (the on-change handler overrides the rate with the
 * picked article's own when one is selected).
 *
 * The Invoice and DeliveryNote documents stay distinct — this only shares the
 * byte-for-byte identical new-line seed, not the documents themselves.
 */
export function makeContentCustomEdit<T extends TableRecord = TableRecord>(
  defaultTaxRateArticles: number,
) {
  return (record: T, form: FormInstance): T => {
    if (isNewRow(record)) {
      const defaultValues = {
        size: "M",
        unit: "KG",
        tax_rate: defaultTaxRateArticles,
      };
      form.setFieldsValue(defaultValues);
      return { ...record, ...defaultValues };
    }
    return record;
  };
}

/**
 * Shared `customSave` that stamps the parent-document FK onto every content
 * row before it is persisted (the two documents differ only in the FK field
 * name, `invoice` / `delivery_note`).
 *
 * A new line whose article, size and unit `rows` already list is refused with
 * `repeatedLineMessage` on the article: the office changes that line instead.
 * Saved lines may share all three, each with its own price, discount or VAT
 * rate, so they aren't checked.
 */
export function makeLineCustomSave(
  fkField: string,
  fkValue: unknown,
  rows: readonly TableRecord[],
  repeatedLineMessage: string,
) {
  return (
    transformedData: Record<string, unknown>,
    record: TableRecord,
  ): Record<string, unknown> => {
    const isRepeated = (row: TableRecord) =>
      !isNewRow(row) &&
      ["share_article", "size", "unit"].every((field) =>
        sameCellValue(row[field], transformedData[field]),
      );
    if (isNewRow(record) && rows.some(isRepeated)) {
      throw new RowSaveRefused(repeatedLineMessage, {
        share_article_name: repeatedLineMessage,
      });
    }
    return { ...transformedData, [fkField]: fkValue };
  };
}
