import type { FormInstance } from "antd";
import { useCallback, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { useInvalidateAfterTableMutation } from "@hooks/index";

import type {
  ApiFunctions,
  EditableTableProps,
  TablePermissions,
  TableRecord,
} from "./BasicEditableTable/types";
import { writeSavedRowIntoQuery } from "@shared/utils/writeIntoQuery";
import { wrapApiFunctions } from "./BasicEditableTable/wrapApiFunctions";
import { withNewRowDefaults } from "./newRowDefaults";

/** Minimal slice of an Orval `useQuery` result the CRUD list page reads. */
interface ListQueryResult {
  data?: unknown;
  isLoading: boolean;
  isFetching: boolean;
  isError: boolean;
}

/**
 * The generated API surface for one CRUD resource: the list hook, the three
 * mutation fns, and the list query key (for invalidation). This is the ONE
 * genuinely per-resource bit that can't be derived — bundle the Orval symbols
 * here (ideally as a module-level const so its identity is stable).
 *
 * `TPayload` is what a save sends: the generated request type where it differs
 * from the row, as it does for a picture, which is read as a URL but uploaded
 * as a file.
 */
export interface CrudResource<
  TRow extends TableRecord,
  TPayload extends TableRecord = TRow,
> {
  // `any[]` (not `unknown[]`) so the heterogeneous Orval hook/query-key
  // signatures (each with its own typed `*ListParams`) stay assignable — a
  // rest of `unknown` would fail param contravariance against them.
  useList: (...args: any[]) => ListQueryResult;
  create: (payload: TPayload) => Promise<unknown>;
  update: (id: string, payload: TPayload) => Promise<unknown>;
  // Only the id: a generated destroy's second argument is its AbortSignal, or
  // the query params where the endpoint takes some — bind those in a closure.
  delete: (id: string) => Promise<unknown>;
  getListQueryKey: (...args: any[]) => readonly unknown[];
}

export interface UseCrudListPageOptions<
  TRow extends TableRecord,
  TPayload extends TableRecord = TRow,
> {
  /** The generated list hook + CRUD fns + query key. */
  resource: CrudResource<TRow, TPayload>;
  /** Table permissions (caller picks the helper — `permissionsWithDeletable`,
   *  `gatedByPermissionOnlyEdit`, …; the choice legitimately varies per page). */
  permissions: TablePermissions<TRow>;
  /** Render + wire the "hide inactive" switch and active filter. Default
   *  true; pass false for resources without an active flag (e.g. Storages). */
  withHideInactive?: boolean;
  /** The boolean row field the hide-inactive filter reads. Default
   *  `"is_active"`; some resources use a scoped flag (e.g. `"is_active_seller"`). */
  activeField?: string;
  /** Values stamped onto the new row (`customEdit` for the `key === -1` draft).
   *  Default `{ is_active: true }`. Pass a stable object or omit. */
  newRowDefaults?: Record<string, unknown>;
  /** Optional params forwarded to the list hook (which cached query to fetch).
   *  Invalidation always targets the resource's BASE list key, which
   *  prefix-matches this params query too — so a scoped list still refreshes. */
  listParams?: unknown;
}

/** Everything {@link useCrudListPage} returns — also the shape handed to the
 *  render-prop slots of {@link import("./CrudListPage").CrudListPage}. */
export interface CrudListPageApi<TRow extends TableRecord> {
  permissions: TablePermissions<TRow>;
  /** Unfiltered rows (for a unique check across inactive rows too). */
  data: TRow[];
  /** Rows after the active filter — feed this to `initialData`. */
  filteredData: TRow[];
  /** The table's search, kept here so an export can apply it — hand both to
   *  `EditableTable`'s `searchText` / `onSearchTextChange`. */
  searchText: string;
  setSearchText: (searchText: string) => void;
  isLoading: boolean;
  isFetching: boolean;
  /** The list couldn't be loaded, and no retry is running. Hand it to
   *  `EditableTable`, with `invalidate` as its `onRetry`. */
  loadError: boolean;
  apiFunctions: ApiFunctions;
  onSaveSuccess: EditableTableProps<TRow>["onSaveSuccess"];
  onDeleteSuccess: EditableTableProps<TRow>["onDeleteSuccess"];
  /** Hand it to `EditableTable`: a row saved as inactive leaves the list while
   *  the inactive ones are hidden. */
  savedRowLeavesList: (row: TRow) => boolean;
  invalidate: () => void;
  customEdit: (record: TRow, form: FormInstance) => TRow;
  /** Whether the page should render the hide-inactive switch. */
  showHideInactive: boolean;
  hideInactive: boolean;
  setHideInactive: (value: boolean) => void;
}

const NEW_ROW_DEFAULTS: Record<string, unknown> = { is_active: true };

/**
 * Owns the boilerplate every commissioning `List*` page repeats verbatim:
 * page-owned data (list hook → `initialData`), the `is_active` hide-inactive
 * filter, the cached list kept current after a save or delete,
 * `wrapApiFunctions` CRUD, and the `customEdit` new-row defaults.
 * Returns everything the page hands to `EditableTable`; the page keeps only its
 * columns and any page-specific extras (modals, CSV, header actions).
 *
 * See {@link CrudListPage} for the thin component wrapper (pure-skeleton pages);
 * complex pages call this hook directly and render their own JSX.
 */
export function useCrudListPage<
  TRow extends TableRecord,
  TPayload extends TableRecord = TRow,
>({
  resource,
  permissions,
  withHideInactive = true,
  activeField = "is_active",
  newRowDefaults = NEW_ROW_DEFAULTS,
  listParams,
}: UseCrudListPageOptions<TRow, TPayload>): CrudListPageApi<TRow> {
  const queryClient = useQueryClient();
  const [hideInactive, setHideInactive] = useState(true);
  const [searchText, setSearchText] = useState("");

  const query = resource.useList(listParams);
  const isLoading = query.isLoading;
  const isFetching = query.isFetching;

  const data = useMemo(
    () => (query.data ?? []) as unknown as TRow[],
    [query.data],
  );
  const savedRowLeavesList = useCallback(
    (row: TRow) =>
      withHideInactive &&
      hideInactive &&
      !(row as Record<string, unknown>)[activeField],
    [hideInactive, withHideInactive, activeField],
  );
  const filteredData = useMemo(
    () =>
      withHideInactive && hideInactive
        ? data.filter((row) => !savedRowLeavesList(row))
        : data,
    [data, hideInactive, withHideInactive, savedRowLeavesList],
  );

  const invalidate = useCallback(() => {
    // Base list key (no params) — invalidateQueries prefix-matches, so a
    // params-scoped list (e.g. { is_seller: true }) still refreshes, and any
    // sibling scope on the same endpoint is refreshed too rather than left stale.
    void queryClient.invalidateQueries({ queryKey: resource.getListQueryKey() });
  }, [queryClient, resource]);
  const { onDeleteSuccess } = useInvalidateAfterTableMutation(invalidate);
  // A save doesn't refetch the list, but the filters and the CSV export read
  // it, so the saved row is written into it.
  const onSaveSuccess = useCallback(
    (saved: TRow, action: "create" | "update") =>
      writeSavedRowIntoQuery(
        queryClient,
        resource.getListQueryKey(listParams),
        saved,
        action,
      ),
    [queryClient, resource, listParams],
  );

  const apiFunctions = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<TPayload>({
        create: (payload) => resource.create(payload),
        update: (id, payload) => resource.update(id, payload),
        delete: (id) => resource.delete(id),
      }),
    [resource],
  );

  const customEdit = useMemo(
    () => withNewRowDefaults<TRow>(newRowDefaults),
    [newRowDefaults],
  );

  return {
    permissions,
    data,
    filteredData,
    searchText,
    setSearchText,
    isLoading,
    isFetching,
    loadError: query.isError && !isFetching,
    apiFunctions,
    onSaveSuccess,
    onDeleteSuccess,
    savedRowLeavesList,
    invalidate,
    customEdit,
    /** Whether the page should render the hide-inactive switch. */
    showHideInactive: withHideInactive,
    hideInactive,
    setHideInactive,
  };
}
