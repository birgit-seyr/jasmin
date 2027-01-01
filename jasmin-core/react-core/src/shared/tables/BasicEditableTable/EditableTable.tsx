import { ToolTipIcon } from "@/shared/ui";
import { useIsMobile, useNumberFormat } from "@hooks/index";
import { useModal } from "@shared/contexts/ModalContext";
import {
  AddIcon,
  CloseIcon,
  DeleteIcon,
  EditIcon,
  SaveIcon,
} from "@shared/icons";
import {
  calculateTableScrollWidth,
  createBooleanSorter,
  createDateSorter,
  createNumberSorter,
  createStringSorter,
} from "@shared/utils";
import {
  Alert,
  Button,
  Checkbox,
  Form,
  Popconfirm,
  Space,
  Table,
} from "antd";
import type { TableColumnsType } from "antd";
import type {
  ChangeEvent,
  ComponentProps,
  CSSProperties,
  FC,
  Key,
  ReactElement,
  ReactNode,
} from "react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import EditableCell from "./EditableCell";
import { inputAriaLabel } from "./inputAriaLabel";
import EditableModal from "./EditableModal";
import MobileCardList from "./MobileCardList";
import TableLoadFailed from "./TableLoadFailed";
import TableNoData from "./TableNoData";
import TableSearchInput from "./TableSearchInput";
import {
  allowsRow,
  canDeleteRow,
  canEditRow,
  hasRowActions,
} from "./rowPermissions";
import { rowsMatchingSearch } from "./rowsMatchingSearch";
import type {
  EditableColumnConfig,
  EditableTableProps,
  InputType,
  SummaryRow,
  TableRecord,
} from "./types";
import { useAddShortcut } from "./useAddShortcut";
import { useEditableTable } from "./useEditableTable";
import { useInitialDataSync, useUpdatedRows } from "./useInitialDataSync";
import { useRowSelectionState } from "./useRowSelectionState";
import { NEW_ROW_KEY, isNewRow } from "../newRow";

// The default for `initialData`. The row-sync effect depends on it, so it has to
// be the same array on every render: a fresh `[]` would re-run the effect, whose
// new rows render the table again, without end.
const NO_ROWS: TableRecord[] = [];

// Table.Summary.Cell doesn't expose style prop in its types but it works at runtime
const StyledSummaryCell = Table.Summary.Cell as unknown as FC<
  ComponentProps<typeof Table.Summary.Cell> & { style?: CSSProperties }
>;

/**
 * Maps an `InputType` to a default sorter for the given dataIndex.
 * Returns `undefined` for input types that have no obvious sort order;
 * inputs with no inputType are skipped by the caller.
 */
const inferSorterForInputType = <T extends Record<string, unknown>>(
  inputType: InputType | undefined,
  dataIndex: string,
): ((a: T, b: T) => number) | undefined => {
  switch (inputType) {
    case "text":
    case "select":
    case "time":
      return createStringSorter(dataIndex) as (a: T, b: T) => number;
    case "checkbox":
      return createBooleanSorter(dataIndex) as (a: T, b: T) => number;
    case "date":
    case "datepicker":
      return createDateSorter(dataIndex) as (a: T, b: T) => number;
    case "integer":
    case "positive_integer":
    case "negative_integer":
    case "decimal2":
    case "decimal3":
    case "positive_decimal2":
    case "positive_decimal3":
    case "kw":
      return createNumberSorter(dataIndex) as (a: T, b: T) => number;
    default:
      return undefined;
  }
};

// Pure column transforms — module-scope so they're stable references and can
// stay out of the enhancedColumns useMemo deps.
function getEnhancedColumnWidth<T extends TableRecord>(
  column: EditableColumnConfig<T>,
): string | undefined {
  if (column.width) return column.width as string;
  if (column.dataIndex && column.dataIndex.endsWith("unit")) return "8em";
  return undefined;
}

function enhanceCheckboxColumns<T extends TableRecord>(
  cols: EditableColumnConfig<T>[],
): EditableColumnConfig<T>[] {
  return cols.map((col) => {
    if (col.children && Array.isArray(col.children)) {
      return {
        ...col,
        children: enhanceCheckboxColumns(col.children),
      };
    }
    if (col.inputType === "checkbox") {
      return {
        ...col,
        width: col.width || (col.sorter ? "4em" : "2.5em"),
        align: col.align || "center",
        title: (col.title as ReactElement<{ className?: string }>)?.props
          ?.className ? (
          col.title
        ) : (
          <span className="checkbox-column-title">{col.title}</span>
        ),
        render:
          col.render ||
          ((_: unknown, record: T) => {
            if (record.key === "summary-row") return null;
            return (
              <Checkbox
                checked={Boolean(
                  (record as Record<string, unknown>)[col.dataIndex],
                )}
                disabled
                className="green-checkbox"
                aria-label={inputAriaLabel(col, col.dataIndex)}
              />
            );
          }),
      };
    }
    if (col.dataIndex && col.dataIndex.endsWith("unit")) {
      return { ...col, width: getEnhancedColumnWidth(col) };
    }
    return col;
  });
}

function withAutoSorter<T extends TableRecord>(
  col: EditableColumnConfig<T>,
): EditableColumnConfig<T> {
  if (
    col.sorter !== undefined ||
    col.sortable !== true ||
    col.children ||
    !col.dataIndex
  ) {
    return col;
  }
  const sorter = inferSorterForInputType<T>(col.inputType, col.dataIndex);
  return sorter ? { ...col, sorter } : col;
}

/** A summary row's label, with its tooltip icon and its smaller second line. */
function SummaryRowLabel({ row }: { row: SummaryRow }) {
  return (
    <>
      {row.label}
      {row.labelTooltip && (
        <>
          {" "}
          <ToolTipIcon title={row.labelTooltip} />
        </>
      )}
      {row.subLabel && (
        <div className="text-2xs font-normal">
          {row.subLabel}
        </div>
      )}
    </>
  );
}

/** While a row saves: a save takes the values as they were when it started, so
 *  what is typed into the row or its dialog meanwhile would be lost without a
 *  word. */
function holdKeys(event: React.KeyboardEvent) {
  if (event.key === "Tab") return;
  event.preventDefault();
  event.stopPropagation();
}

const EditableTable = <T extends TableRecord = TableRecord>({
  columns,
  apiFunctions,
  initialData = NO_ROWS as T[],
  // Destructured (not left to fall into `...tableProps`) so the caller's
  // data-fetch loading is OR-ed with the table's own save/delete loading
  // below, instead of silently overriding it via the prop spread.
  loading: loadingProp = false,
  loadError,
  onRetry,
  onDataChange,
  permissions = {},
  size = "small",
  customSave = null,
  customEdit = null,
  customDelete = null,
  customUpdate = null,
  focusIndex,
  rowSelection = null,
  onSelectedRowsChange = null,
  selectedRowKeys,
  summaryRows = [],
  summaryLabelColumnIndex = 0,
  summaryPosition = "bottom",
  pagination = false,
  showSearchBar = false,
  searchText: pageSearchText,
  onSearchTextChange,
  forceInlineMode = false,
  uniqueCheck = null,
  uniqueCheckMessage = null,
  uniqueCheckRows,
  onSaveSuccess = null,
  onDeleteSuccess = null,
  savedRowLeavesList = null,
  deleteConfirmMessage,
  renderMobileCard,
  keyboardAddShortcut = false,
  className = "custom-jasmin-table",
  ...tableProps
}: EditableTableProps<T>) => {
  // Dev-only guard: a `focusIndex` that isn't a real column silently does
  // nothing. Warns once per mount; stripped from production by
  // `drop_console` + `import.meta.env.DEV`.
  const contractWarnedRef = useRef(false);
  useEffect(() => {
    if (!import.meta.env.DEV || contractWarnedRef.current) return;
    contractWarnedRef.current = true;
    if (
      focusIndex &&
      !columns.some((column) => column.dataIndex === focusIndex)
    ) {
      console.warn(
        `[EditableTable] focusIndex "${focusIndex}" is not a column dataIndex — it will silently no-op.`,
      );
    }
  }, [focusIndex, columns]);

  const { t } = useTranslation();
  const isMobile = useIsMobile();
  const { format } = useNumberFormat();
  const { isModalMode: contextModalMode } = useModal();
  const isModalMode = isMobile
    ? true
    : forceInlineMode
      ? false
      : contextModalMode;

  // The action column (edit / delete buttons) shows when the permissions
  // allow a row action.
  const showActions = hasRowActions(permissions);

  const [isModalVisible, setIsModalVisible] = useState(false);
  const [modalRecord, setModalRecord] = useState<T | null>(null);

  const [pageSize, setPageSize] = useState(10);
  const paginationConfig = pagination
    ? {
        pageSize,
        showSizeChanger: true,
        pageSizeOptions: ["10", "20", "50", "100", "500"],
        onChange: (_page: number, newPageSize: number) => {
          setPageSize(newPageSize);
        },
        locale: { items_per_page: t("table.items_per_page") },
        placement: ["topEnd" as const, "bottomEnd" as const],
      }
    : false;

  const { updatedRowsRef, rememberUpdatedRow } = useUpdatedRows(initialData);

  const {
    form,
    data,
    setDataWithTransform,
    loading,
    editingKey,
    formErrors,
    saveErrorMessage,
    setSaveErrorMessage,
    deleteErrorMessage,
    setDeleteErrorMessage,
    clickedDataIndex,
    setClickedDataIndex,
    isEditing,
    edit,
    cancel,
    save,
    add,
    deleteRecord,
    recentlyAddedIds,
    recentlyDeletedIds,
  } = useEditableTable<T>({
    apiFunctions,
    onDataChange,
    focusIndex,
    columns,
    customSave,
    customEdit,
    customDelete,
    customUpdate,
    uniqueCheck,
    uniqueCheckMessage,
    uniqueCheckRows,
    onSaveSuccess,
    onDeleteSuccess,
    savedRowLeavesList,
    onRowUpdated: rememberUpdatedRow,
  });

  // Spinner on the data grid reflects BOTH the table's own save/delete work
  // (`loading`) and an externally-owned fetch (`loadingProp`). The edit modal's
  // save button keeps using `loading` only — a parent refetch shouldn't spin
  // the modal's submit.
  const tableLoading = loading || loadingProp;

  const [ownSearchText, setOwnSearchText] = useState("");
  const searchText = pageSearchText ?? ownSearchText;
  const setSearchText = onSearchTextChange ?? setOwnSearchText;

  const handleSearch = useCallback(
    (event: ChangeEvent<HTMLInputElement>) => setSearchText(event.target.value),
    [setSearchText],
  );

  const filteredData = useMemo(
    () => (showSearchBar ? rowsMatchingSearch(data, columns, searchText) : data),
    [data, searchText, showSearchBar, columns],
  );

  const tableSummary = useCallback(() => {
    if (!summaryRows.length) {
      return null;
    }

    const summaryContent = summaryRows.map(
      (summaryRow: SummaryRow, rowIndex: number) => {
        const rowStyle = summaryRow.style
          ? {
              ...summaryRow.style,
              backgroundColor: `${summaryRow.style.backgroundColor} !important`,
            }
          : {
              backgroundColor:
                rowIndex % 2 === 0
                  ? "var(--color-bg-elevated)"
                  : "var(--color-bg-hover)",
              fontWeight: "bold" as const,
              borderTop:
                rowIndex === 0
                  ? "2px solid var(--color-border)"
                  : "1px solid var(--color-border-subtle)",
            };

        const cellBackgroundColor =
          summaryRow.style?.backgroundColor || rowStyle.backgroundColor;

        return (
          <Table.Summary.Row key={`summary-${rowIndex}`} style={rowStyle}>
            {rowSelection && (
              <StyledSummaryCell
                index={0}
                style={{ backgroundColor: cellBackgroundColor }}
              />
            )}
            {showActions && (
              <StyledSummaryCell
                index={rowSelection ? 1 : 0}
                style={{ backgroundColor: cellBackgroundColor }}
              />
            )}

            {(() => {
              let cellIndex =
                (rowSelection ? 1 : 0) + (showActions ? 1 : 0);
              const summaryCells: ReactNode[] = [];

              const labelColSpan = summaryRow.summaryLabelColSpan || 1;
              let columnsToSkip = 0;

              const processColumns = (
                cols: EditableColumnConfig<T>[],
                depth = 0,
              ) => {
                cols.forEach((column, columnIndex) => {
                  if (column.dataIndex === "actions") return;
                  if (column.hidden === true) return;

                  if (columnsToSkip > 0) {
                    if (column.children && Array.isArray(column.children)) {
                      columnsToSkip -= column.children.length;
                    } else if (column.dataIndex) {
                      columnsToSkip--;
                    }
                    return;
                  }

                  if (depth === 0 && columnIndex < summaryLabelColumnIndex) {
                    if (column.children && Array.isArray(column.children)) {
                      column.children.forEach(() => {
                        summaryCells.push(
                          <StyledSummaryCell
                            key={`${rowIndex}-empty-${cellIndex}`}
                            index={cellIndex}
                            style={{
                              backgroundColor: cellBackgroundColor,
                            }}
                          />,
                        );
                        cellIndex++;
                      });
                    } else if (column.dataIndex) {
                      summaryCells.push(
                        <StyledSummaryCell
                          key={`${rowIndex}-empty-${cellIndex}`}
                          index={cellIndex}
                          style={{
                            backgroundColor: cellBackgroundColor,
                          }}
                        />,
                      );
                      cellIndex++;
                    }
                    return;
                  }

                  if (column.children && Array.isArray(column.children)) {
                    processColumns(column.children, depth + 1);
                  } else if (column.dataIndex) {
                    const isLabelColumn =
                      depth === 0 && columnIndex === summaryLabelColumnIndex;

                    const shouldShowValue = summaryRow.columns.includes(
                      column.dataIndex,
                    );
                    const value = shouldShowValue
                      ? summaryRow.data[column.dataIndex]
                      : "";

                    const subValue =
                      shouldShowValue && summaryRow.subData
                        ? summaryRow.subData[column.dataIndex]
                        : undefined;

                    const displayValue =
                      value !== undefined && value !== null && value !== ""
                        ? typeof value === "number"
                          ? `${format(value, 2)}${
                              summaryRow.suffix ? ` ${summaryRow.suffix}` : ""
                            }`
                          : `${value}${
                              summaryRow.suffix ? ` ${summaryRow.suffix}` : ""
                            }`
                        : "";

                    const subDisplayValue =
                      subValue !== undefined &&
                      subValue !== null &&
                      subValue !== ""
                        ? typeof subValue === "number"
                          ? `${format(subValue, 2)}${summaryRow.subSuffix ? ` ${summaryRow.subSuffix}` : ""}`
                          : `${subValue}${summaryRow.subSuffix ? ` ${summaryRow.subSuffix}` : ""}`
                        : "";

                    const cellColSpan =
                      isLabelColumn && labelColSpan > 1
                        ? labelColSpan
                        : undefined;

                    summaryCells.push(
                      <StyledSummaryCell
                        key={`${rowIndex}-${column.dataIndex}`}
                        index={cellIndex}
                        colSpan={cellColSpan}
                        style={{
                          textAlign: isLabelColumn
                            ? "left"
                            : column.align || "center",
                          paddingLeft: "8px",
                          paddingRight: "8px",
                          backgroundColor: cellBackgroundColor,
                          fontWeight: summaryRow.style?.fontWeight || "bold",
                          borderTop: summaryRow.style?.borderTop,
                          borderBottom: summaryRow.style?.borderBottom,
                          fontSize: summaryRow.style?.fontSize || "1em",
                          ...column.style,
                        }}
                      >
                        <div
                          style={{
                            textAlign: isLabelColumn
                              ? "left"
                              : column.align || "center",
                            color: summaryRow.style?.color,
                          }}
                        >
                          {isLabelColumn ? (
                            <SummaryRowLabel row={summaryRow} />
                          ) : (
                            displayValue
                          )}
                          {subDisplayValue && (
                            <div className="text-2xs font-normal">
                              {subDisplayValue}
                            </div>
                          )}
                        </div>
                      </StyledSummaryCell>,
                    );

                    if (isLabelColumn && labelColSpan > 1) {
                      columnsToSkip = labelColSpan - 1;
                    }

                    cellIndex++;
                  }
                });
              };

              processColumns(columns);
              return summaryCells;
            })()}
          </Table.Summary.Row>
        );
      },
    );

    if (summaryPosition === "top") {
      return <Table.Summary fixed="top">{summaryContent}</Table.Summary>;
    }

    return <>{summaryContent}</>;
  }, [
    summaryRows,
    columns,
    showActions,
    summaryLabelColumnIndex,
    summaryPosition,
    format,
    rowSelection,
  ]);

  useInitialDataSync({
    initialData,
    setDataWithTransform,
    recentlyAddedIds,
    recentlyDeletedIds,
    updatedRowsRef,
  });

  const handleModalEdit = useCallback(
    (record: T) => {
      if (!canEditRow(permissions, record)) return;
      setModalRecord(record);
      setIsModalVisible(true);
      edit(record);
    },
    [edit, permissions],
  );

  const handleModalAdd = useCallback(async () => {
    const newRecord = await add();
    if (newRecord) {
      setModalRecord(newRecord);
      setIsModalVisible(true);
    }
  }, [add]);

  const handleModalSave = useCallback(
    async (formValues: Record<string, unknown>) => {
      if (!(await save(modalRecord!.key, formValues))) return;
      setIsModalVisible(false);
      setModalRecord(null);
    },
    [save, modalRecord],
  );

  const handleModalCancel = useCallback(() => {
    cancel();
    setIsModalVisible(false);
    setModalRecord(null);
  }, [cancel]);

  const handleAddClick = useCallback(() => {
    if (isModalMode) {
      void handleModalAdd();
    } else {
      void add();
    }
  }, [isModalMode, handleModalAdd, add]);

  useAddShortcut(
    Boolean(keyboardAddShortcut && permissions.canAdd),
    isModalVisible ||
      (editingKey !== "" && editingKey !== undefined && editingKey !== null),
    handleAddClick,
  );

  const handleCellClick = useCallback(
    (record: T, dataIndex: string | undefined) => {
      if (record.key === "summary-row") return;
      if (!allowsRow(permissions.canEditRecord, record)) return;
      if (isModalMode) {
        handleModalEdit(record);
        return;
      }
      if (permissions.canEdit === false) return;
      if (record.key === editingKey) return;

      if (!isNewRow(record)) {
        setDataWithTransform((currentData) =>
          currentData.filter((item) => !isNewRow(item)),
        );
      }
      void save(editingKey as Key).then((saved) => {
        // A row whose save failed stays open with its error, or a refused
        // change would look saved; a new row that didn't save is dropped.
        if (!saved && editingKey !== NEW_ROW_KEY) return;
        edit(record);
        setClickedDataIndex(dataIndex);
      });
    },
    [
      permissions,
      isModalMode,
      handleModalEdit,
      editingKey,
      setDataWithTransform,
      save,
      edit,
      setClickedDataIndex,
    ],
  );

  const actionColumn = useMemo(
    () => ({
      title: <span className="sr-only">{t("table.actions")}</span>,
      dataIndex: "actions",
      key: "actions",
      align: "center" as const,
      width: "5em",
      fixed: true as const,
      render: (_: unknown, record: T) => {
        if (record.key === "summary-row") return null;

        const editable = isEditing(record);

        const canEditThisRow = canEditRow(permissions, record);
        const canDeleteRecord = canDeleteRow(permissions, record);

        if (isModalMode) {
          return (
            <Space>
              <Button
                size="small"
                icon={<EditIcon />}
                onClick={() => handleModalEdit(record)}
                disabled={!canEditThisRow}
                aria-label={t("table.edit")}
              />
              {canDeleteRecord && (
                <Popconfirm
                  title={deleteConfirmMessage?.(record) ?? t("table.delete_confirm")}
                  onConfirm={() => deleteRecord(record.key)}
                  okText={t("table.yes")}
                  cancelText={t("table.no")}
                  icon={null}
                >
                  <Button
                    size="small"
                    icon={<DeleteIcon />}
                    aria-label={t("table.delete")}
                  />
                </Popconfirm>
              )}
            </Space>
          );
        }

        return editable ? (
          <Space>
            <Button
              size="small"
              icon={<SaveIcon />}
              onClick={() => save(record.key)}
              aria-label={t("table.save")}
            />
            <Popconfirm
              title={t("table.cancel_confirm")}
              onConfirm={cancel}
              okText={t("table.yes")}
              cancelText={t("table.no")}
              icon={null}
            >
              <Button
                size="small"
                icon={<CloseIcon />}
                aria-label={t("table.cancel")}
              />
            </Popconfirm>
          </Space>
        ) : (
          <Space>
            <Button
              size="small"
              icon={<EditIcon />}
              onClick={() => handleCellClick(record, columns[0]?.dataIndex)}
              disabled={!canEditThisRow}
              aria-label={t("table.edit")}
            />
            {canDeleteRecord && (
              <Popconfirm
                title={deleteConfirmMessage?.(record) ?? t("table.delete_confirm")}
                onConfirm={() => deleteRecord(record.key)}
                okText={t("table.yes")}
                cancelText={t("table.no")}
                icon={null}
              >
                <Button
                  size="small"
                  icon={<DeleteIcon />}
                  aria-label={t("table.delete")}
                />
              </Popconfirm>
            )}
          </Space>
        );
      },
    }),
    [
      isEditing,
      permissions,
      isModalMode,
      handleModalEdit,
      deleteRecord,
      deleteConfirmMessage,
      t,
      save,
      cancel,
      handleCellClick,
      columns,
    ],
  );

  const enhancedColumns = useMemo(
    () => [
      ...(showActions ? [actionColumn] : []),
      ...enhanceCheckboxColumns(columns).map((col) => {
        const processColumn = (
          column: EditableColumnConfig<T>,
        ): EditableColumnConfig<T> => {
          if (column.children && Array.isArray(column.children)) {
            return {
              ...column,
              render:
                column.render ||
                (column.foreignKey ? undefined : column.render),
              children: column.children.map(processColumn),
            };
          }

          const withSorter = withAutoSorter(column);
          return {
            ...withSorter,
            showSorterTooltip: withSorter.showSorterTooltip ?? false,
            onCell: (record: T) => {
              // A FUNCTION `disabled` is re-evaluated LIVE inside EditableCell
              // (reactiveDisabled, against the in-edit form values) so it can
              // react to a sibling cell changing mid-edit — e.g. a seller cell
              // that unlocks once a purchased share_article is picked. Baking
              // the static (saved-record) result into the `disabled` prop here
              // would OR with the live one and pin the cell disabled. Only a
              // boolean `disabled` is genuinely static.
              const isDisabled =
                typeof column.disabled === "function" ? false : column.disabled;

              return {
                record,
                dataIndex: column.dataIndex,
                title: column.title,
                editing: isModalMode
                  ? false
                  : isEditing(record) &&
                    column.editable !== false &&
                    permissions.canEdit !== false,
                inputType: column.inputType,
                options: column.options,
                suffix: column.suffix,
                formErrors,
                onCellClick: handleCellClick,
                columns,
                form,
                shouldFocus:
                  column.dataIndex === (clickedDataIndex || focusIndex),
                disabled: isDisabled || permissions.canEdit === false,
                required: column.required,
                save,
              };
            },
          };
        };

        return processColumn(col);
      }),
    ],
    [
      showActions,
      actionColumn,
      columns,
      isModalMode,
      isEditing,
      permissions,
      formErrors,
      handleCellClick,
      form,
      clickedDataIndex,
      focusIndex,
      save,
    ],
  );

  const { selectedKeys, changeSelection } = useRowSelectionState({
    rows: data,
    selectedRowKeys,
    onSelectedRowsChange,
  });

  const tableRowSelection = rowSelection
    ? {
        type: (rowSelection.type || "checkbox") as "checkbox" | "radio",
        selectedRowKeys: selectedKeys,
        onChange: changeSelection,
        onSelect: rowSelection.onSelect,
        onSelectAll: rowSelection.onSelectAll,
        getCheckboxProps:
          rowSelection.getCheckboxProps ||
          ((record: T) => ({
            disabled: isNewRow(record) || record.key === "summary-row",
          })),
        ...rowSelection,
      }
    : undefined;

  const { scroll: propsScroll, ...otherTableProps } = tableProps;

  const propsScrollX = propsScroll?.x;
  const computedScrollX = useMemo(() => {
    if (propsScrollX !== undefined) return propsScrollX;
    return calculateTableScrollWidth(columns);
  }, [propsScrollX, columns]);

  return (
    <div>
      <TableLoadFailed failed={loadError} loading={loadingProp} onRetry={onRetry} />
      {saveErrorMessage && (
        // Banner shown when a save was rejected by a unique-check or by the
        // backend. Sticks until the user starts editing again, cancels, or
        // saves successfully; can also be dismissed with the × icon. The
        // per-cell red borders come from `formErrors` and are unrelated.
        <Alert
          type="error"
          showIcon
          closable={{ onClose: () => setSaveErrorMessage(null) }}
          title={t("table.save_failed_title")}
          description={`${saveErrorMessage} — ${t("table.save_failed_hint")}`}
          className="editable-table-banner"
        />
      )}
      {deleteErrorMessage && (
        <Alert
          type="error"
          showIcon
          closable={{ onClose: () => setDeleteErrorMessage(null) }}
          title={t("table.delete_failed_title")}
          description={deleteErrorMessage}
          className="editable-table-banner"
        />
      )}
      {isMobile ? (
        <>
          {showSearchBar && (
            <TableSearchInput value={searchText} onChange={handleSearch} mobile />
          )}
          <MobileCardList
            data={filteredData}
            columns={columns}
            // Not while saving: the spinner replaces the cards, and the page
            // would jump to the top.
            loading={loadingProp}
            loadError={loadError}
            permissions={permissions}
            onEdit={handleModalEdit}
            onAdd={handleModalAdd}
            onDelete={deleteRecord}
            deleteConfirmMessage={deleteConfirmMessage}
            renderMobileCard={renderMobileCard}
          />
        </>
      ) : (
        <>
          <div className="flex-between mb-8 mt-24">
            <div>
              {permissions.canAdd && (
                <Button
                  size="small"
                  icon={<AddIcon />}
                  aria-label={t("table.add_record")}
                  title={t("table.add_record")}
                  onClick={handleAddClick}
                  className="editable-table-add-button"
                />
              )}
            </div>
            <div>
              {showSearchBar && (
                <TableSearchInput value={searchText} onChange={handleSearch} />
              )}
            </div>
          </div>

          <div onKeyDownCapture={loading ? holdKeys : undefined}>
            <Form form={form} component={false}>
              <Table
                components={{
                  body: {
                    cell: EditableCell,
                  },
                }}
                columns={enhancedColumns as TableColumnsType<T>}
                dataSource={filteredData}
                loading={tableLoading}
                size={size}
                pagination={paginationConfig}
                rowSelection={tableRowSelection}
                summary={tableSummary}
                locale={{ emptyText: <TableNoData failed={loadError} loading={loadingProp} /> }}
                scroll={{ x: computedScrollX }}
                // AntD renders a summary above the rows only under a sticky or
                // fixed header; without one, ``fixed="top"`` lands at the bottom.
                sticky={summaryPosition === "top" && summaryRows.length > 0}
                className={className}
                {...otherTableProps}
              />
            </Form>
          </div>
        </>
      )}

      <div onKeyDownCapture={loading ? holdKeys : undefined}>
        <EditableModal
          open={isModalVisible}
          onCancel={handleModalCancel}
          onSave={handleModalSave}
          record={modalRecord}
          columns={columns}
          loading={loading}
          errorMessage={saveErrorMessage}
          customEdit={customEdit}
          focusIndex={focusIndex}
          uniqueCheck={uniqueCheck}
          uniqueCheckMessage={uniqueCheckMessage}
          data={data}
        />
      </div>
    </div>
  );
};

export default EditableTable;
