import { useQueryClient, type QueryKey } from "@tanstack/react-query";
import { Modal } from "antd";
import ModalCloseFooter from "@shared/modals/ModalCloseFooter";
import {
  useCallback,
  useMemo,
  type CSSProperties,
  type ReactNode,
} from "react";
import {
  EditableTable,
  gatedByPermission,
  gatedByPermissionOnlyEdit,
  wrapApiFunctions,
  isNewRow,
} from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  DateRangeStatusLegend,
  LoadFailedAlert,
  LoadingState,
} from "@shared/ui";
import { useRoles } from "@shared/auth";

type ListHookResult<T> = {
  data: T[] | undefined;
  isLoading: boolean;
  isFetching: boolean;
  isError: boolean;
  /** The load failed and no rows were ever loaded. */
  isLoadingError: boolean;
  refetch: () => unknown;
};

type ListHook<T, P extends Record<string, string>> = (
  params: P,
  options: { query: { enabled: boolean } },
) => ListHookResult<T>;

type GetListQueryKey<P extends Record<string, string>> = (
  params: P,
) => QueryKey;

export interface TimeBoundModalApi<TCreate, TUpdate = TCreate> {
  create: (data: TCreate) => Promise<unknown>;
  partialUpdate: (id: string, data: TUpdate) => Promise<unknown>;
  destroy: (id: string) => Promise<unknown>;
}

export interface TimeBoundEditorModalProps<T, TCreate = T, TUpdate = TCreate> {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  width?: number | string;
  style?: CSSProperties;
  /** These modals are always opened from inside a parent config modal
   *  (sibling modals get no AntD nesting auto-lift), so default above 1000. */
  zIndex?: number;

  /** Foreign-key field name (e.g. "crate", "share_article"). */
  fkField: string;
  /** Foreign-key value passed to list hook + injected on save. */
  fkValue: string | null;

  /** Values a new row (key === -1) starts with, e.g. a default tax rate. */
  newRowDefaults?: Record<string, unknown>;

  /** Rendered above the table. */
  intro?: ReactNode;

  /** Show the table's pager. Defaults to true; pass false for short
   *  time-bound lists that never overflow a page. */
  pagination?: boolean;

  columns: EditableColumnConfig<TableRecord>[];
  /** The rows come from elsewhere: they can be edited, but not added or
   *  deleted. */
  editOnly?: boolean;

  listHook: ListHook<T, Record<string, string>>;
  getListQueryKey: GetListQueryKey<Record<string, string>>;
  api: TimeBoundModalApi<TCreate, TUpdate>;
  /** Called after a record is created, updated or deleted, for the page
   *  behind the modal. */
  onSave?: () => void;
}

/**
 * Editor modal for time-bound records keyed by a single FK: the price modals
 * (crate, share article, extra article, share type variation), the organic
 * certificates and the target weights.
 */
export default function TimeBoundEditorModal<T, TCreate = T, TUpdate = TCreate>({
  open,
  onClose,
  title,
  // Fixed default (NOT ``max-content``): an AntD Modal sized to content
  // feedback-loops with the inner table's ResizeObserver and creeps ever
  // wider. Callers pass their own fixed width; this is the fallback.
  width = 700,
  style,
  zIndex = 1100,
  fkField,
  fkValue,
  newRowDefaults,
  intro,
  pagination = true,
  columns,
  editOnly = false,
  listHook,
  getListQueryKey,
  api,
  onSave,
}: TimeBoundEditorModalProps<T, TCreate, TUpdate>) {
  const queryClient = useQueryClient();
  const { isOffice } = useRoles();
  const permissions = useMemo(
    () => ({
      ...(editOnly ? gatedByPermissionOnlyEdit : gatedByPermission)(isOffice),
      // A row may say it is past changing, as a price that has ended does.
      canEditRecord: (record: TableRecord) =>
        (record as Record<string, unknown>).can_be_edited !== false,
      canDeleteRecord: (record: TableRecord) => {
        if (isNewRow(record) || !record.id) return true;
        return (record as Record<string, unknown>).can_be_deleted !== false;
      },
    }),
    [editOnly, isOffice],
  );

  const listParams = useMemo(
    () => ({ [fkField]: fkValue ?? "" }) as Record<string, string>,
    [fkField, fkValue],
  );

  // Outer Spin uses ``loading`` (isLoading → first paint only); the table's
  // ``loading`` uses ``isFetching`` so reopening for a previously-viewed FK
  // (cached under the global staleTime:0) shows a grid refresh spinner while
  // the list refetches, instead of silently swapping the rows.
  const {
    data: rawData,
    isLoading: loading,
    isFetching,
    isError,
    isLoadingError,
    refetch,
  } = listHook(listParams, {
    query: { enabled: open && !!fkValue },
  });
  const retryLoad = () => void refetch();

  const data = useMemo(
    () => (rawData ?? []) as unknown as TableRecord[],
    [rawData],
  );

  // A save shifts the TimeBoundMixin succession: creating a record (or moving
  // an existing one's valid_from) re-closes the NEIGHBOURING record's
  // valid_until. That downstream change lives on the same list query but a
  // DIFFERENT row than the one EditableTable inserts locally, so we must refetch
  // to surface it — otherwise the predecessor keeps its old (open) valid_until
  // until a manual reopen. ``useInvalidateAfterTableMutation`` deliberately
  // skips create/update invalidation for big list pages; small time-bound
  // modals are the documented carve-out. A delete refetches too, and every
  // change tells the page behind the modal.
  const refetchAfterChange = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: getListQueryKey(listParams) });
    onSave?.();
  }, [queryClient, getListQueryKey, listParams, onSave]);

  const customEdit = useCallback(
    (record: TableRecord) =>
      isNewRow(record) && newRowDefaults ? { ...record, ...newRowDefaults } : record,
    [newRowDefaults],
  );

  const customSave = useCallback(
    (transformedData: Record<string, unknown>) => ({
      ...transformedData,
      [fkField]: fkValue,
    }),
    [fkField, fkValue],
  );

  const apiFunctions = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions({
        create: (d) => api.create(d as unknown as TCreate),
        update: (id, d) => api.partialUpdate(id, d as unknown as TUpdate),
        delete: (id) => api.destroy(id),
      }),
    [api],
  );

  return (
    <Modal
      title={title}
      open={open}
      onCancel={onClose}
      width={width}
      zIndex={zIndex}
      style={style}
      // Unmount the table on close so reopening for a DIFFERENT variation
      // starts fresh — no carry-over of the previous variation's rows, draft
      // or pinned new rows.
      destroyOnHidden
      footer={[
        <ModalCloseFooter key="close" onClose={onClose} />,
      ]}
    >
      {loading ? (
        <LoadingState />
      ) : isLoadingError ? (
        <LoadFailedAlert onRetry={retryLoad} />
      ) : (
        <>
          {intro}
          <EditableTable
            columns={columns}
            apiFunctions={apiFunctions}
            initialData={data}
            loading={isFetching}
            loadError={isError}
            onRetry={retryLoad}
            onSaveSuccess={refetchAfterChange}
            onDeleteSuccess={refetchAfterChange}
            permissions={permissions}
            customSave={customSave}
            customEdit={customEdit}
            forceInlineMode={true}
            pagination={pagination}
            scroll={{ x: "max-content" }}
          />
          <DateRangeStatusLegend />
        </>
      )}
    </Modal>
  );
}
