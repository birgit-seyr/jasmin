/**
 * Storage-scoped documentation page scaffold.
 *
 * Wraps {@link useDocumentationListPage} and owns what DocumentationHarvest,
 * DocumentationPurchase and DocumentationWaste share: the ``selectedStorage``
 * selector state, the storage-gated list query, the storage-filtered grid rows,
 * the storage-stamped ``customSave``, the storage-aware table remount key, and
 * the ``customEdit`` that opens a new row as medium-sized. A saved row keeps
 * the article, unit and size it was documented with: {@link isSavedRow} and
 * {@link unitAndSizeLockedOnceSaved} lock those columns.
 *
 * Each page keeps only what genuinely differs: its columns, mutation
 * ``apiFunctions``, bulk actions, and JSX. The per-page knobs here are where
 * the rows come from (the summary for a ``model``, or a ``listQuery`` of its
 * own), ``withDay`` (harvest and waste are day-scoped, purchase week-scoped),
 * a ``rowHasData`` predicate and the ``amountField`` a saved row is edited
 * from.
 */

import { useQueryClient } from "@tanstack/react-query";
import type { FormInstance } from "antd";
import { useCallback, useMemo, useState } from "react";
import { withNewRowDefaults } from "@shared/tables/newRowDefaults";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";
import { writeIntoQuery } from "@shared/utils/writeIntoQuery";

import {
  type DocumentationListQuery,
  useDocumentationListPage,
} from "./useDocumentationListPage";
import {
  documentationSummaryQuery,
  type DocumentationModel,
  type DocumentationSummaryRecord,
} from "./useDocumentationSummaryPage";
import { useReloadOnStorageChange } from "./useReloadOnStorageChange";
import { useStorages } from "./useStorages";
import { isNewRow } from "@shared/tables";

/** A row the table holds from the server, as opposed to the new row being
 *  added. */
export const isSavedRow = (record: Record<string, unknown>) =>
  !isNewRow(record);

/** ``useAmountUnitSizeColumns`` overrides that leave the unit and size to pick
 *  on a new row only. */
export const unitAndSizeLockedOnceSaved = {
  unit: { disabled: isSavedRow },
  size: { disabled: isSavedRow },
};

const NEW_ROW_DEFAULTS = { size: "M" };

type UseStorageDocumentationPageOptions<TRow extends TableRecord> = (
  | {
      /** The documentation model the summary query reports on. */
      model: DocumentationModel;
      listQuery?: never;
    }
  | {
      model?: never;
      /** A list endpoint of the page's own, queried instead of the summary. */
      listQuery: DocumentationListQuery;
    }
) & {
  /** Day-scoped (harvest, waste) vs week-scoped (purchase). Default true. */
  withDay?: boolean;
  /**
   * Does a storage-matched row carry real data worth showing? Runs AFTER the
   * storage filter; without one, every row of the storage shows. MUST be
   * referentially stable (useCallback at the call site) — it feeds the
   * ``data`` memo.
   */
  rowHasData?: (row: TRow) => boolean;
  /**
   * The field a saved row carries its documented amount in, where it isn't
   * ``amount`` (a summary row's ``harvest_amount``): editing the row puts it
   * into the ``amount`` field.
   */
  amountField?: string;
};

export function useStorageDocumentationPage<
  TRow extends TableRecord = DocumentationSummaryRecord,
>({
  model,
  listQuery,
  withDay = true,
  rowHasData,
  amountField,
}: UseStorageDocumentationPageOptions<TRow>) {
  const [selectedStorage, setSelectedStorage] = useState<string | null>(null);
  const { storages } = useStorages();

  const modelParams = useMemo(() => (model ? { model } : undefined), [model]);
  const page = useDocumentationListPage({
    listQuery: listQuery ?? documentationSummaryQuery,
    withDay,
    extraListParams: modelParams,
    queryEnabled: !!selectedStorage,
  });

  const {
    rawData,
    listParams,
    selectedYear,
    selectedWeek,
    selectedDay,
    invalidateData,
  } = page;
  const queryClient = useQueryClient();

  const { onSaveSuccess: reloadOnNextStorage, selectStorage } =
    useReloadOnStorageChange(invalidateData, setSelectedStorage);

  // The saved amount goes into the loaded rows, which the bulk buttons read: a
  // row with an amount is not offered to "set as expected", which would
  // overwrite it.
  const { getQueryKey } = listQuery ?? documentationSummaryQuery;
  const onSaveSuccess = useCallback(
    (saved: TableRecord) => {
      reloadOnNextStorage();
      const queryKey = getQueryKey(listParams);
      const rows = queryClient.getQueryData<TableRecord[]>(queryKey);
      if (!saved.id || !Array.isArray(rows)) {
        invalidateData();
        return;
      }
      writeIntoQuery<TableRecord[]>(queryClient, queryKey, () =>
        rows.some((row) => row.id === saved.id)
          ? rows.map((row) => (row.id === saved.id ? { ...row, ...saved } : row))
          : [...rows, saved],
      );
    },
    [reloadOnNextStorage, getQueryKey, listParams, queryClient, invalidateData],
  );

  const data = useMemo<TRow[]>(() => {
    // Directional cast at the orval boundary: raw rows lack the table-only
    // ``key`` until the map below adds it.
    const items = (rawData ?? []) as TRow[];
    return items
      .filter((item) => {
        // Only rows for the page-level selected storage, then the page's own
        // "has real data" predicate.
        if (!item[`storage_${selectedStorage}`]) return false;
        return rowHasData ? rowHasData(item) : true;
      })
      .map((item) => ({ ...item, key: item.id ?? "" }));
  }, [rawData, selectedStorage, rowHasData]);

  // The whole grid is scoped to one page-level storage; stamp it (and the
  // year/week/[day] context) on every create/update.
  const customSave = useCallback(
    (transformedData: Record<string, unknown>) => ({
      ...transformedData,
      storage: selectedStorage,
      year: selectedYear,
      delivery_week: selectedWeek,
      ...(withDay ? { day_number: selectedDay ?? 0 } : {}),
    }),
    [
      selectedStorage,
      selectedYear,
      selectedWeek,
      selectedDay,
      withDay,
    ],
  );

  const customEdit = useMemo(() => {
    const openNewRow = withNewRowDefaults<TableRecord>(NEW_ROW_DEFAULTS);
    return (record: TableRecord, form: FormInstance): TableRecord => {
      if (!isSavedRow(record)) return openNewRow(record, form);
      const amount = amountField ? record[amountField] : undefined;
      if (amount == null) return record;
      form.setFieldsValue({ amount });
      return { ...record, amount };
    };
  }, [amountField]);

  return {
    ...page,
    onSaveSuccess,
    selectedStorage,
    setSelectedStorage: selectStorage,
    storages,
    data,
    tableKey: `${page.tableKey}-${selectedStorage}`,
    customSave,
    customEdit,
  };
}
