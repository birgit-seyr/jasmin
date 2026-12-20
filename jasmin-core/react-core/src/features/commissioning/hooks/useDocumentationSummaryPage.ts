/**
 * Shared data/state scaffold for the documentation-summary pages
 * (washing, cleaning, harvest, purchase preparation lists).
 *
 * Every one of those pages drives the SAME summary endpoint
 * (``commissioningDocumentationSummarySummaryRetrieve``) through
 * {@link useDocumentationListPage}; only the ``model`` discriminator and a
 * couple of optional extra params differ. This hook binds that endpoint and
 * adds the summary rows and the save body every page builds on.
 *
 * What stays in the PAGE (deliberately not here): the mutation
 * ``apiFunctions`` (harvest/purchase use model-specific CRUD endpoints
 * while washing/cleaning use the shared add-additional-amount endpoint),
 * the ``customSave`` body (it diverges per page — harvest omits ``model``
 * and coerces amount, purchase validates storage), the columns, and any
 * page-specific row filtering / computed fields.
 */

import { useMemo } from "react";
import {
  getCommissioningDocumentationSummarySummaryRetrieveQueryKey,
  useCommissioningDocumentationSummarySummaryRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningDocumentationSummarySummaryRetrieveModel,
  DocumentationSummaryRow,
} from "@shared/api/generated/models";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";

import {
  type DocumentationListQuery,
  useDocumentationListPage,
} from "./useDocumentationListPage";

/**
 * A documentation-summary row as the pages consume it: the API row plus the
 * EditableTable bookkeeping fields (``key``) and the client-side
 * ``next_week_theoretical`` and ``stock_taken`` augmentations (purchase
 * preparation list only).
 */
export type DocumentationSummaryRecord = DocumentationSummaryRow &
  TableRecord & { next_week_theoretical?: number; stock_taken?: number };

export type DocumentationModel =
  CommissioningDocumentationSummarySummaryRetrieveModel;

// Wrapped rather than referenced, so loading this module reads nothing from the
// generated client: the hooks barrel loads it for every page, and a page test
// that mocks the client without the summary query would fail on the read.
export const documentationSummaryQuery: DocumentationListQuery = {
  useList: (params, options) =>
    useCommissioningDocumentationSummarySummaryRetrieve(params, options),
  getQueryKey: (params) =>
    getCommissioningDocumentationSummarySummaryRetrieveQueryKey(params),
};

interface UseDocumentationSummaryPageOptions {
  /** The documentation model the summary query reports on. */
  model: DocumentationModel;
  /**
   * Whether the page is day-scoped. When true (default) ``day_number`` is
   * part of the params, the customSaveBase, and the remount key; purchase
   * preparation lists pass ``false``.
   */
  withDay?: boolean;
  /**
   * Extra params merged into the summary query (e.g. ``seller``,
   * ``is_preparation_lists``). MUST be referentially stable (memoize at the
   * call site) — it feeds the query key.
   */
  extraListParams?: Record<string, unknown>;
  /** Gate the summary query (e.g. until a storage is selected). */
  queryEnabled?: boolean;
}

export function useDocumentationSummaryPage({
  model,
  withDay = true,
  extraListParams,
  queryEnabled = true,
}: UseDocumentationSummaryPageOptions) {
  const summaryParams = useMemo(
    () => ({ model, ...extraListParams }),
    [model, extraListParams],
  );
  const page = useDocumentationListPage({
    listQuery: documentationSummaryQuery,
    withDay,
    extraListParams: summaryParams,
    queryEnabled,
  });
  const { rawData, selectedYear, selectedWeek, selectedDay } = page;

  // Directional cast at the orval boundary: the raw rows don't carry the
  // table-only ``key`` yet (EditableTable derives it from ``id``).
  const rows = useMemo<DocumentationSummaryRecord[]>(
    () => (rawData ?? []) as DocumentationSummaryRecord[],
    [rawData],
  );

  // Composable base for a page's ``customSave`` — pages spread this and add
  // their own fields (storage, coerced amount, …). NOT a complete payload.
  const customSaveBase = useMemo<Record<string, unknown>>(
    () => ({
      year: selectedYear,
      delivery_week: selectedWeek,
      ...(withDay ? { day_number: selectedDay } : {}),
      model,
    }),
    [selectedYear, selectedWeek, selectedDay, model, withDay],
  );

  return { ...page, rows, customSaveBase };
}
