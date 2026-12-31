import type { FormInstance } from "antd";
import type { Dayjs } from "dayjs";
import type { CSSProperties, FocusEvent, KeyboardEvent, ReactNode, Key } from "react";

// ─── Input Types ────────────────────────────────────────────────────────────
export type InputType =
  | "text"
  | "select"
  | "checkbox"
  | "date"
  | "datepicker"
  | "time"
  | "integer"
  | "positive_integer"
  | "negative_integer"
  | "positive_decimal2"
  | "positive_decimal3"
  | "decimal2"
  | "decimal3"
  | "kw";

// ─── Select Option ──────────────────────────────────────────────────────────
export interface SelectOption {
  label: ReactNode;
  value: string | number | null;
  // Greyed-out / non-selectable option (forwarded to AntD Select). Used e.g.
  // for full delivery-station-days in the capacity-aware pickers.
  disabled?: boolean;
}

// ─── Foreign Key ────────────────────────────────────────────────────────────
export interface ForeignKeyConfig {
  valueField: string;
  displayField: string;
}

// ─── Column Definition ──────────────────────────────────────────────────────
export interface EditableColumnConfig<T extends Record<string, unknown> = Record<string, unknown>> {
  title: ReactNode;
  /** The accessible name of the cell's input where the title alone says too
   *  little, e.g. a unit as the title. The title's text otherwise. */
  ariaLabel?: string;
  dataIndex: string;
  key?: string;
  inputType?: InputType;
  required?: boolean;
  editable?: boolean;
  readOnly?: boolean;
  /**
   * Opt a `readOnly` / always-`disabled` column back INTO the CSV import
   * template (`DownloadCsvTemplateButton`). Those flags normally mean
   * "server-managed, not a serializer input", which is also the right
   * default for the template — but a few columns are locked in the office
   * grid only because editing a LIVE row would falsify history, while the
   * same field is a legitimate input when ONBOARDING existing records
   * (e.g. `member_number`, carried over from the tenant's previous system).
   * Affects the template only; the grid cell stays locked.
   */
  importable?: boolean;
  hideInModal?: boolean;
  /** The heading the edit dialog sets above this field: the name of the
   *  group of columns it starts, which the table only marks with a line. */
  modalSection?: ReactNode;
  excludeFromSave?: boolean;
  hidden?: boolean;
  width?: string | number;
  minWidth?: string | number;
  maxWidth?: string | number;
  align?: "left" | "center" | "right";
  fixed?: boolean | "left" | "right";
  sorter?: boolean | ((a: T, b: T) => number);
  /**
   * Opt in to an automatic sorter inferred from `inputType`
   * (string for text/select, number for numeric inputs, boolean for
   * checkbox/switch, date for date inputs). Ignored when an explicit
   * `sorter` is provided.
   */
  sortable?: boolean;
  options?: SelectOption[] | ((record: T) => SelectOption[]);
  foreignKey?: ForeignKeyConfig;
  disabled?: boolean | ((record: T) => boolean);
  suffix?: string;
  prefix?: string;
  className?: string;
  // ``record`` is the LIVE row (current form values merged) while editing, so
  // a date constraint can depend on a sibling field the user just picked
  // (e.g. valid_from bounded by the selected variation's own valid_from).
  disabledDate?: (current: Dayjs, record?: T) => boolean;
  onFieldChange?: (
    value: unknown,
    record: T,
    form: FormInstance,
    dataIndex: string,
  ) => Record<string, unknown> | undefined;
  render?: (value: unknown, record: T, index: number) => ReactNode;
  rules?: Array<Record<string, unknown>>;
  /**
   * On the `valid_from` column of a time-bound table (`useTimeBoundColumns`
   * sets it): the fields whose values form a row's overlap group, the
   * backend's `overlap_unique_fields`. The table refuses a save whose period
   * the backend would refuse, in its words (`periodErrors`).
   */
  overlapGroup?: readonly string[] | null;
  style?: CSSProperties;
  showSorterTooltip?: boolean;
  /**
   * Initial (uncontrolled) sort direction, forwarded to the AntD column.
   * Only takes effect when the column also defines a `sorter`.
   */
  defaultSortOrder?: "ascend" | "descend";
  onCell?: (record: T, index?: number) => Record<string, unknown>;
  children?: EditableColumnConfig<T>[];
}

// ─── API Functions ──────────────────────────────────────────────────────────
/**
 * The adapted endpoint set EditableTable consumes. Kept deliberately LOOSE
 * (envelopes of `unknown`): the table feeds raw form values in and a few call
 * sites build this object directly from Orval responses that lack the
 * table-only `key` field, so a typed envelope here would reject them for no
 * benefit. The typed, cast-eliminating surface lives on
 * {@link wrapApiFunctions} / `RawApiFunctions` (call-site facing) and on the
 * already-generic `EditableColumnConfig<T>` + `initialData: T[]`.
 */
export interface ApiFunctions {
  create?: (data: Record<string, unknown>) => Promise<{ data: unknown }>;
  update?: (id: string, data: Record<string, unknown>) => Promise<{ data: unknown }>;
  delete?: (id: string, data?: Record<string, unknown>) => Promise<unknown>;
}

// ─── Permissions ────────────────────────────────────────────────────────────
export interface TablePermissions<T extends Record<string, unknown> = Record<string, unknown>> {
  canAdd?: boolean;
  canEdit?: boolean;
  canDelete?: boolean;
  canDeleteRecord?: boolean | ((record: T) => boolean);
  canEditRecord?: boolean | ((record: T) => boolean);
}

// ─── Summary Row ────────────────────────────────────────────────────────────
export interface SummaryRow {
  label: string;
  /** Explains the row in a tooltip beside its label. */
  labelTooltip?: string;
  subLabel?: string;
  columns: string[];
  data: Record<string, number | string>;
  subData?: Record<string, number | string>;
  subSuffix?: string;
  suffix?: string;
  summaryLabelColSpan?: number;
  style?: CSSProperties & {
    backgroundColor?: string;
    fontWeight?: string;
    borderTop?: string;
    borderBottom?: string;
    fontSize?: string;
    color?: string;
  };
}

// ─── Row Selection ──────────────────────────────────────────────────────────
export interface RowSelectionConfig<T extends Record<string, unknown> = Record<string, unknown>> {
  type?: "checkbox" | "radio";
  onSelect?: (record: T, selected: boolean, selectedRows: T[]) => void;
  onSelectAll?: (selected: boolean, selectedRows: T[], changeRows: T[]) => void;
  getCheckboxProps?: (record: T) => Record<string, unknown>;
  [key: string]: unknown;
}

// ─── Table Record ───────────────────────────────────────────────────────────
export interface TableRecord extends Record<string, unknown> {
  key: Key;
  id?: string | number;
}

// ─── customSave Result ──────────────────────────────────────────────────────
/**
 * Return shape of {@link EditableTableProps.customSave}. A plain object is the
 * (possibly rewritten) payload to persist; `null` aborts the save silently.
 * Setting the `__deleteOnSave` sentinel routes the row through the DELETE path
 * instead of saving — e.g. clearing an order's amount removes the OrderContent
 * row entirely rather than persisting a null-amount row.
 */
export interface CustomSaveResult extends Record<string, unknown> {
  __deleteOnSave?: boolean;
}

// ─── EditableTable Props ────────────────────────────────────────────────────
export interface EditableTableProps<T extends TableRecord = TableRecord> {
  columns: EditableColumnConfig<T>[];
  apiFunctions?: ApiFunctions;
  /** The rows, from the page's own query. */
  initialData?: T[];
  /**
   * The page query's loading flag, shown as the grid's spinner overlay
   * (OR-ed with the table's own save/delete loading).
   *
   * Pass `isFetching` for filter-driven tables (a spinner on every
   * week/year/filter change, even when the new key is cached) or `isLoading`
   * for plain lists (a spinner only on the genuine first load). This is the
   * single supported way to drive the overlay — `loading` is not forwarded
   * to the inner AntD Table via prop spread.
   */
  loading?: boolean;
  /**
   * The page query's `isError` and its retry. The table then shows the
   * load-failed banner above the grid, so a failed load never reads as an
   * empty list.
   */
  loadError?: boolean;
  onRetry?: () => void;
  onDataChange?: (data: T[]) => void;
  permissions?: TablePermissions<T>;
  size?: "small" | "medium" | "large";
  customSave?: ((data: Record<string, unknown>, record: T) => CustomSaveResult | null) | null;
  customEdit?: ((record: T, form: FormInstance) => T) | null;
  customDelete?: ((record: T) => Record<string, unknown> | null) | null;
  customUpdate?: ((key: Key, data: Record<string, unknown>) => Promise<T>) | null;
  focusIndex?: string;
  rowSelection?: RowSelectionConfig<T> | null;
  onSelectedRowsChange?: ((keys: Key[], rows: T[]) => void) | null;
  selectedRowKeys?: Key[];
  summaryRows?: SummaryRow[];
  summaryLabelColumnIndex?: number;
  summaryPosition?: "top" | "bottom";
  pagination?: boolean;
  showSearchBar?: boolean;
  /** The search, where the page keeps it (to export what the table shows);
   *  set both or neither. Without them the table keeps its own. */
  searchText?: string;
  onSearchTextChange?: (searchText: string) => void;
  forceInlineMode?: boolean;
  uniqueCheck?: string | string[] | null;
  uniqueCheckMessage?: string | null;
  /**
   * Rows `uniqueCheck` and a column's `overlapGroup` compare against besides
   * the table's own — the full list when the page passes only part of it as
   * `initialData` (e.g. with inactive rows hidden), so a value or a period a
   * hidden row holds still counts.
   */
  uniqueCheckRows?: T[];
  onSaveSuccess?: ((record: T, type: "create" | "update") => void) | null;
  onDeleteSuccess?: ((key: Key) => void) | null;
  /**
   * True for a saved row the page's list leaves out, such as a subscription the
   * save put on the waiting list. The table then drops the row instead of
   * keeping it until a refetch, or pinning it as a new row for good.
   */
  savedRowLeavesList?: ((record: T) => boolean) | null;
  /**
   * The question asked before a row is deleted, where deleting it means more
   * than losing the row. Undefined for a row asks the usual one.
   */
  deleteConfirmMessage?: (record: T) => string | undefined;
  /**
   * A page's own phone card for a row. `onEdit` opens the row's edit dialog;
   * it is undefined where the table's permissions refuse editing the row, and
   * the card then must not offer it.
   */
  renderMobileCard?: (
    record: T,
    onEdit: ((record: T) => void) | undefined,
  ) => ReactNode;
  /**
   * If true, pressing "+" on the keyboard triggers the same logic as the add button.
   * Ignored while focus is inside an input, textarea, contenteditable element, or while a modal is open.
   */
  keyboardAddShortcut?: boolean;
  className?: string;
  /**
   * Overrides the scroll width the table computes from its column widths
   * (`calculateTableScrollWidth`).
   */
  scroll?: { x?: string | number; y?: string | number };
  /**
   * AntD ``Table`` pass-through props, forwarded via the internal prop spread.
   * Declared EXPLICITLY (rather than relying on a `[key: string]: unknown`
   * index signature) so prop typos are caught at the call site. These three —
   * `rowClassName`, `style`, `bordered` — are the only pass-throughs any call
   * site actually uses; add more here deliberately if a new one is needed.
   */
  rowClassName?: string | ((record: T, index: number) => string);
  style?: CSSProperties;
  bordered?: boolean;
}

// ─── useEditableTable Options ───────────────────────────────────────────────
export interface UseEditableTableOptions<T extends TableRecord = TableRecord> {
  apiFunctions?: ApiFunctions;
  onDataChange?: (data: T[]) => void;
  focusIndex?: string;
  columns?: EditableColumnConfig<T>[];
  customSave?: EditableTableProps<T>["customSave"];
  customEdit?: EditableTableProps<T>["customEdit"];
  customDelete?: EditableTableProps<T>["customDelete"];
  customUpdate?: EditableTableProps<T>["customUpdate"];
  uniqueCheck?: string | string[] | null;
  uniqueCheckMessage?: string | null;
  uniqueCheckRows?: T[];
  onSaveSuccess?: EditableTableProps<T>["onSaveSuccess"];
  onDeleteSuccess?: EditableTableProps<T>["onDeleteSuccess"];
  savedRowLeavesList?: EditableTableProps<T>["savedRowLeavesList"];
  /** Called with the row as the table holds it after a successful update. */
  onRowUpdated?: (row: T) => void;
}

// ─── useEditableTable Return ────────────────────────────────────────────────
export interface UseEditableTableReturn<T extends TableRecord = TableRecord> {
  form: FormInstance;
  data: T[];
  setDataWithTransform: (data: T[] | ((prev: T[]) => T[])) => void;
  loading: boolean;
  setLoading: (loading: boolean) => void;
  editingKey: Key | "";
  formErrors: Record<string, string>;
  /** Single human-readable message shown as a banner above the table after a
   * failed save (unique-check rejection or backend validation error). */
  saveErrorMessage: string | null;
  setSaveErrorMessage: (message: string | null) => void;
  /** The reason a delete was refused, shown as a banner above the table. */
  deleteErrorMessage: string | null;
  setDeleteErrorMessage: (message: string | null) => void;
  clickedDataIndex: string | undefined;
  setClickedDataIndex: (index: string | undefined) => void;
  isEditing: (record: T) => boolean;
  edit: (record: T) => void;
  cancel: () => void;
  /** Resolves to false when the row stays unsaved — refused, aborted by
   *  `customSave` or failed — and to true otherwise. */
  save: (key: Key, formValues?: Record<string, unknown>) => Promise<boolean>;
  add: () => Promise<T | undefined>;
  deleteRecord: (key: Key) => Promise<void>;
  /** IDs created during this mount, newest first. The table pins these to the
   * top across refetches so a freshly-saved row stays visible instead of
   * disappearing into an alphabetically-distant page. */
  recentlyAddedIds: string[];
  /** IDs deleted during this mount. The table filters these out of every
   * refetch so a just-deleted row can't briefly reappear (flicker) when a
   * stale refetch — one that raced ahead of the backend delete — still
   * contains it. IDs are unique nanoids that never recur, so this is harmless
   * once the backend catches up. */
  recentlyDeletedIds: string[];
}

// ─── EditableModal Props ────────────────────────────────────────────────────
export interface EditableModalProps<T extends TableRecord = TableRecord> {
  open: boolean;
  onCancel: () => void;
  onSave: (values: Record<string, unknown>) => Promise<void>;
  record: T | null;
  columns: EditableColumnConfig<T>[];
  loading: boolean;
  /** Why the last save was refused, shown in the dialog, which stays open. */
  errorMessage?: string | null;
  customEdit?: EditableTableProps<T>["customEdit"];
  focusIndex?: string;
  uniqueCheck?: string | string[] | null;
  uniqueCheckMessage?: string | null;
  data?: T[];
  /** Shown above the form: what the record's list page offers beside its
   *  fields, such as a supplier's certificates. A function gets the record
   *  with the values as typed, not yet saved. */
  extra?: ReactNode | ((values: T) => ReactNode);
}

// ─── EditableCell Props ─────────────────────────────────────────────────────
export interface EditableCellProps<T extends TableRecord = TableRecord> {
  editing: boolean;
  dataIndex: string;
  title: ReactNode;
  record: T;
  index: number;
  children: ReactNode;
  inputType?: InputType;
  required?: boolean;
  options?: SelectOption[] | ((record: T) => SelectOption[]);
  formErrors?: Record<string, string>;
  onCellClick?: (record: T, dataIndex: string) => void;
  columns?: EditableColumnConfig<T>[];
  form?: FormInstance;
  shouldFocus?: boolean;
  disabled?: boolean;
  save?: (key: Key) => void;
  style?: CSSProperties;
}

// ─── FormInput Props ────────────────────────────────────────────────────────
export interface FormInputProps {
  inputType?: InputType;
  options?: SelectOption[];
  /**
   * The column's `required` flag. For selects it is the single source of truth
   * for clearability: any select that is not `required: true` gets a leading
   * blank option auto-prepended so the value can be cleared (see FormInput).
   */
  required?: boolean;
  size?: "small" | "medium" | "large";
  placeholder?: string;
  title?: ReactNode;
  isModal?: boolean;
  onKeyDown?: (e: KeyboardEvent) => void;
  onFieldChange?: (
    value: unknown,
    record: Record<string, unknown>,
    form: FormInstance,
  ) => Record<string, unknown> | undefined;
  record?: Record<string, unknown>;
  form?: FormInstance;
  suffix?: string;
  className?: string;
  disabledDate?: (current: Dayjs) => boolean;
  value?: unknown;
  checked?: boolean;
  onChange?: (value: unknown) => void;
  onFocus?: (e: FocusEvent) => void;
  disabled?: boolean;
  prefix?: string;
  style?: CSSProperties;
  "aria-label"?: string;
  "aria-describedby"?: string;
  "aria-invalid"?: boolean;
}
