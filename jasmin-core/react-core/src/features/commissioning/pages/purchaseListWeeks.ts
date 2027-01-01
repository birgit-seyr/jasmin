import type { DocumentationSummaryRecord } from "@features/commissioning/hooks/useDocumentationSummaryPage";
import { fullPuCount, withoutFloatNoise } from "@shared/utils/amountFormat";

// Server ids are alphanumeric, so none can start with this prefix.
const NEXT_WEEK_ONLY_ID_PREFIX = "next_week_only:";

/**
 * Whether a table key names a row of an article only next week needs. Such a
 * row has no entry in the selected week yet, so its save creates one. The
 * table keeps the key after that save brings back the new entry's id, until
 * the refetch replaces the row, so the decision goes by key, never by id.
 */
export const isNextWeekOnlyRowKey = (key: unknown): boolean =>
  typeof key === "string" && key.startsWith(NEXT_WEEK_ONLY_ID_PREFIX);

const articleLine = (row: DocumentationSummaryRecord) =>
  `${row.share_article}_${row.unit}_${row.size}`;

const hasAmounts = (row: DocumentationSummaryRecord) =>
  !!(
    row.theoretical_purchase_amount ||
    row.additional_theoretical_purchase_amount ||
    row.purchase_amount
  );

/**
 * A supplier's row for an article line only next week needs, built from next
 * week's row. It keeps next week's PU, stock and seller, but takes an id of
 * its own and this week's amounts and note, which are empty, so a save cannot
 * reach next week's entry.
 */
function nextWeekOnlyRow(
  nextWeekRow: DocumentationSummaryRecord,
  id: string,
): DocumentationSummaryRecord {
  return {
    ...nextWeekRow,
    id,
    theoretical_id: null,
    additional_id: null,
    theoretical_purchase_amount: 0,
    additional_theoretical_purchase_amount: 0,
    purchase_amount: null,
    note: "",
  };
}

const rowsByLine = (rows: DocumentationSummaryRecord[]) => {
  const byLine = new Map<string, DocumentationSummaryRecord[]>();
  for (const row of rows) {
    byLine.set(articleLine(row), [...(byLine.get(articleLine(row)) ?? []), row]);
  }
  return byLine;
};

/**
 * How much of its line's stock each row takes off its need, this week's and
 * next week's planned amounts, so the stock comes off a line once however many
 * suppliers' rows show its plans. The rows take it in turn, each up to its
 * need, and the line's last row shows what is left. A negative stock counts as
 * none.
 */
export function stockTakenByRow(
  rows: DocumentationSummaryRecord[],
): Map<DocumentationSummaryRecord, number> {
  const taken = new Map<DocumentationSummaryRecord, number>();
  for (const lineRows of rowsByLine(rows).values()) {
    let left = Math.max(Number(lineRows[0]?.theoretical_current_stock) || 0, 0);
    lineRows.forEach((row, index) => {
      const need =
        Number(row.theoretical_purchase_amount ?? 0) +
        (row.next_week_theoretical ?? 0);
      const share = index === lineRows.length - 1 ? left : Math.min(left, need);
      taken.set(row, share);
      left -= share;
    });
  }
  return taken;
}

/**
 * The purchase list's rows, each article line's together: the selected week's
 * rows with an amount, and a row for each of next week's planned amounts, so
 * the list asks for it once and from its supplier. That is the supplier's row
 * of the selected week, an amount-less one included, so a save updates that
 * entry; a supplier without one gets a next-week-only row. Every row takes its
 * part of its line's stock (`stock_taken`), shared out over all suppliers'
 * rows before a picked `seller` keeps its own. `nextWeekRows` is undefined
 * when next week isn't included. Every row is a new object, so the query's
 * cached rows stay as the server sent them.
 */
export function mergePurchaseListRows(
  currentWeekRows: DocumentationSummaryRecord[] | undefined,
  nextWeekRows: DocumentationSummaryRecord[] | undefined,
  seller?: string | null,
): DocumentationSummaryRecord[] {
  const currentRows = currentWeekRows ?? [];
  const currentByLine = rowsByLine(currentRows);
  const onlyNextWeek = new Map<string, DocumentationSummaryRecord>();
  const onlyNextWeekRow = (nextWeekRow: DocumentationSummaryRecord) => {
    const id = `${NEXT_WEEK_ONLY_ID_PREFIX}${articleLine(nextWeekRow)}_${nextWeekRow.seller ?? ""}`;
    const row = onlyNextWeek.get(id) ?? nextWeekOnlyRow(nextWeekRow, id);
    onlyNextWeek.set(id, row);
    return row;
  };

  const nextWeekByRow = new Map<DocumentationSummaryRecord, number>();
  for (const nextWeekRow of nextWeekRows ?? []) {
    const theoretical = Number(nextWeekRow.theoretical_purchase_amount ?? 0);
    if (!theoretical) continue;
    const row =
      currentByLine
        .get(articleLine(nextWeekRow))
        ?.find((current) => current.seller === nextWeekRow.seller) ??
      onlyNextWeekRow(nextWeekRow);
    nextWeekByRow.set(row, (nextWeekByRow.get(row) ?? 0) + theoretical);
  }
  const listed = [
    ...currentRows.filter((row) => hasAmounts(row) || nextWeekByRow.has(row)),
    ...onlyNextWeek.values(),
  ];
  const rows = [...rowsByLine(listed).values()]
    .flat()
    .map((row) => ({ ...row, next_week_theoretical: nextWeekByRow.get(row) ?? 0 }));
  for (const [row, taken] of stockTakenByRow(rows)) row.stock_taken = taken;
  return seller ? rows.filter((row) => row.seller === seller) : rows;
}

/** An amount as a number, 0 for none. */
export function parseNumber(value: unknown): number {
  const num = parseFloat(value as string);
  return isNaN(num) ? 0 : num;
}

/**
 * What a row still has to buy: its need less its part of the line's stock, for
 * the selected week alone and with next week's, and the packaging units that
 * takes together with the office's additional ones.
 */
export function purchaseAmounts(row: DocumentationSummaryRecord) {
  const theoretical = parseNumber(row.theoretical_purchase_amount);
  const nextWeekTheoretical = parseNumber(row.next_week_theoretical);
  const amountPerPu = parseNumber(row.amount_per_pu);
  const additionalPurchase = parseNumber(
    row.additional_theoretical_purchase_amount,
  );
  const stillInStockAmount = row.stock_taken ?? 0;
  const lessStock = (need: number) =>
    Math.max(withoutFloatNoise(need - stillInStockAmount), 0);
  const toPurchaseAmount = lessStock(theoretical);
  const combinedToPurchase = lessStock(theoretical + nextWeekTheoretical);

  const effectiveToPurchase =
    nextWeekTheoretical > 0 ? combinedToPurchase : toPurchaseAmount;
  const theoreticalPurchaseInPu =
    amountPerPu > 0 ? fullPuCount(effectiveToPurchase, amountPerPu) : 0;
  const additionalPurchaseInPu =
    amountPerPu > 0 ? withoutFloatNoise(additionalPurchase / amountPerPu) : 0;

  return {
    amountPerPu,
    nextWeekTheoretical,
    stillInStockAmount,
    toPurchaseAmount,
    combinedToPurchase,
    theoreticalPurchaseInPu,
    additionalPurchaseInPu,
    totalPurchaseListAmount: theoreticalPurchaseInPu + additionalPurchaseInPu,
  };
}

/** Whether a row shows a planned amount or a manual correction. */
export const carriesPlan = (row: DocumentationSummaryRecord) =>
  !!row.theoretical_purchase_amount ||
  !!row.additional_theoretical_purchase_amount;

/**
 * The amount the purchase list asks for on each of one storage's rows, by row
 * id, without next week's amounts: in full packaging units where the row has
 * an amount per PU. 0 where the stock covers the whole plan; a row nothing is
 * planned on has no entry.
 */
export function expectedPurchases(
  rows: DocumentationSummaryRecord[],
): Map<unknown, number> {
  const expected = new Map<unknown, number>();
  for (const row of mergePurchaseListRows(rows, undefined)) {
    if (!carriesPlan(row)) continue;
    const { amountPerPu, theoreticalPurchaseInPu, toPurchaseAmount } =
      purchaseAmounts(row);
    const toBuy =
      amountPerPu > 0 ? theoreticalPurchaseInPu * amountPerPu : toPurchaseAmount;
    const additional = parseNumber(row.additional_theoretical_purchase_amount);
    expected.set(row.id, Math.max(withoutFloatNoise(toBuy + additional), 0));
  }
  return expected;
}
