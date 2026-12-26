import { Form } from "antd";
import dayjs from "dayjs";
import { toApiDate } from "@shared/utils/apiDate";
import type { Key } from "react";
import { useCallback, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useDateFormat } from "@hooks/configuration/useDateFormat";
import { getErrorMessage } from "@shared/utils/apiError";
import { buildLiveRecord } from "./buildLiveRecord";
import { blankOptionalNumbersToNull } from "./blankNumbers";
import { duplicateErrors } from "./duplicateErrors";
import { periodErrors } from "./periodErrors";
import { RowSaveRefused } from "./RowSaveRefused";
import { describeSaveFailure } from "./saveFailure";
import type {
  EditableColumnConfig,
  SelectOption,
  TableRecord,
  UseEditableTableOptions,
  UseEditableTableReturn,
} from "./types";
import { NEW_ROW_KEY, isNewRow } from "../newRow";

// SelectOptions built by FK call sites often carry the full backend entity
// alongside `label`/`value` (e.g. the raw id under `valueField`). One
// documented intersection cast here keeps those dynamic-field reads in a
// single place instead of scattering `as unknown as Record<string, unknown>`
// at every lookup.
const readOptionField = (option: SelectOption, field: string): unknown =>
  (option as SelectOption & Record<string, unknown>)[field];

// The rows re-resolve whenever the columns change identity, so a fresh `[]`
// default would re-render without end.
const NO_COLUMNS: EditableColumnConfig[] = [];

const sameFields = (a: TableRecord, b: TableRecord): boolean => {
  const keys = Object.keys(a);
  return (
    keys.length === Object.keys(b).length &&
    keys.every((key) => Object.is(a[key], b[key]))
  );
};

/** `rows` run through `resolve` again, the very array when nothing changed. */
const resolvedAgain = <T extends TableRecord>(
  rows: T[],
  resolve: (rows: T[]) => T[],
): T[] => {
  const resolved = resolve(rows);
  return resolved.every((row, index) => {
    const before = rows[index];
    return before !== undefined && sameFields(row, before);
  })
    ? rows
    : resolved;
};

/**
 * Shows a row `customSave` refused: the message above the table and, for a
 * `RowSaveRefused`, a mark on each field it names.
 */
const showRefusal = (
  error: unknown,
  setFormErrors: (errors: Record<string, string>) => void,
  setSaveErrorMessage: (message: string) => void,
): void => {
  if (error instanceof RowSaveRefused) setFormErrors(error.fieldErrors);
  setSaveErrorMessage((error as Error).message);
};

/**
 * The field errors of a row about to be saved: a repeat of another row's
 * `uniqueCheck` values, then a period the backend would refuse in the
 * `overlapGroup` a column names.
 */
const ruleErrors = <T extends TableRecord>({
  uniqueCheck,
  uniqueCheckMessage,
  ...check
}: Parameters<typeof periodErrors<T>>[0] & {
  uniqueCheck: string | string[] | null;
  uniqueCheckMessage: string | null;
}): Record<string, string> => ({
  ...(uniqueCheck
    ? duplicateErrors({ uniqueCheck, uniqueCheckMessage, ...check })
    : {}),
  ...periodErrors(check),
});

/**
 * Where a saved row goes: a new one to the top, with its id to pin as new; an
 * updated one in its place, the response merged over it, since a
 * partial-update endpoint (set-invoice-note, say) answers with the changed
 * fields only; one the page's list leaves out, nowhere.
 */
const placeSavedRow = <T extends TableRecord>({
  key,
  saved,
  current,
  rows,
  fromApi,
  leavesList,
}: {
  key: Key;
  saved: T;
  current: T;
  rows: T[];
  fromApi: (rows: unknown[]) => T[];
  leavesList: boolean;
}): { rows: T[]; newId?: string; updated?: T } => {
  if (leavesList) return { rows: rows.filter((row) => row.key !== key) };
  if (key === NEW_ROW_KEY) {
    const created = fromApi([saved]).map((row) => ({ ...row, key: saved.id }) as T);
    return {
      rows: [...created, ...rows.filter((row) => !isNewRow(row))],
      newId: typeof saved.id === "string" && saved.id ? saved.id : undefined,
    };
  }
  const updated = { ...current, ...fromApi([saved])[0], key } as T;
  return { rows: rows.map((row) => (row.key === key ? updated : row)), updated };
};

type SaveRow = (key: Key, formValues?: Record<string, unknown>) => Promise<boolean>;

/** One save at a time: a second click on the same row waits for the first
 *  instead of creating the record twice. */
function useOneSaveAtATime(persistRow: SaveRow): SaveRow {
  const runningSave = useRef<{ key: Key; saved: Promise<boolean> } | null>(null);
  return useCallback(
    async (key, formValues) => {
      if (runningSave.current) {
        return runningSave.current.key === key ? runningSave.current.saved : false;
      }
      const saved = persistRow(key, formValues);
      runningSave.current = { key, saved };
      try {
        return await saved;
      } finally {
        runningSave.current = null;
      }
    },
    [persistRow],
  );
}

export const useEditableTable = <T extends TableRecord = TableRecord>({
  apiFunctions,
  onDataChange,
  focusIndex,
  columns = NO_COLUMNS as EditableColumnConfig<T>[],
  customSave,
  customEdit,
  customDelete,
  customUpdate,
  uniqueCheck = null,
  uniqueCheckMessage = null,
  uniqueCheckRows,
  onSaveSuccess = null,
  onDeleteSuccess = null,
  savedRowLeavesList = null,
  onRowUpdated,
}: UseEditableTableOptions<T>): UseEditableTableReturn<T> => {
  const { t } = useTranslation();
  const [form] = Form.useForm();
  const [editingKey, setEditingKey] = useState<Key | "">("");
  const [data, setData] = useState<T[]>([]);
  const [loading, setLoading] = useState(false);
  // IDs created during this mount. Pinned to the top across refetches so a
  // freshly-saved row stays visible (otherwise an alphabetical sort can push
  // it onto a later page right after save).
  const [recentlyAddedIds, setRecentlyAddedIds] = useState<string[]>([]);
  const [recentlyDeletedIds, setRecentlyDeletedIds] = useState<string[]>([]);
  const [formErrors, setFormErrors] = useState<Record<string, string>>({});
  // Single human-readable message shown as a banner above the table after a
  // failed save (unique-check rejection or backend validation error). The
  // per-cell red border still comes from `formErrors`; this is the "what
  // actually happened" text the user reads to fix the row.
  const [saveErrorMessage, setSaveErrorMessage] = useState<string | null>(null);
  // The reason the server gave for refusing a delete, shown as its own banner.
  const [deleteErrorMessage, setDeleteErrorMessage] = useState<string | null>(
    null,
  );
  const [clickedDataIndex, setClickedDataIndex] = useState<string | undefined>(focusIndex);

  const { dateFormat } = useDateFormat();

  const getDateFields = useCallback((cols: EditableColumnConfig<T>[]): string[] => {
    const dateFields: string[] = [];

    const processColumns = (columns: EditableColumnConfig<T>[]) => {
      columns.forEach((column) => {
        if (column.inputType === "date" || column.inputType === "datepicker") {
          dateFields.push(column.dataIndex);
        }
        if (column.children) {
          processColumns(column.children);
        }
      });
    };

    processColumns(cols);
    return dateFields;
  }, []);

  const convertDateToISO = useCallback(
    (dateValue: unknown): unknown => {
      if (!dateValue || !dateFormat) return dateValue;

      if (dayjs.isDayjs(dateValue)) {
        return toApiDate(dateValue);
      }

      if (typeof dateValue === "string") {
        const trimmed = dateValue.trim();
        let parsed = dayjs(trimmed, dateFormat, true);

        if (!parsed.isValid()) {
          const commonFormats = [
            "DD.MM.YYYY", "D.M.YYYY", "DD.M.YYYY", "D.MM.YYYY",
            "YYYY-MM-DD", "MM/DD/YYYY", "DD/MM/YYYY",
          ];

          for (const format of commonFormats) {
            parsed = dayjs(trimmed, format, true);
            if (parsed.isValid()) break;
          }
        }

        return parsed.isValid() ? toApiDate(parsed) : dateValue;
      }

      return dateValue;
    },
    [dateFormat],
  );

  const convertISOToDisplayFormat = useCallback(
    (isoDateValue: unknown): unknown => {
      if (!isoDateValue || !dateFormat) return isoDateValue;

      if (dayjs.isDayjs(isoDateValue)) {
        return isoDateValue.format(dateFormat);
      }

      if (typeof isoDateValue === "string") {
        const parsed = dayjs(isoDateValue, "YYYY-MM-DD", true);
        return parsed.isValid() ? parsed.format(dateFormat) : isoDateValue;
      }

      return isoDateValue;
    },
    [dateFormat],
  );

  const transformRowForApi = useCallback(
    (formData: Record<string, unknown>): Record<string, unknown> => {
      const transformedData = { ...formData };

      columns.forEach((column) => {
        if (column.readOnly || column.excludeFromSave) {
          delete transformedData[column.dataIndex];
          return;
        }

        if (column.foreignKey && formData[column.dataIndex] !== undefined) {
          const { valueField } = column.foreignKey;
          const formValue = formData[column.dataIndex];

          // ``null`` is a valid "clear me" intent (e.g. picking the
          // ``{ value: null, label: "-" }`` placeholder in a select that
          // allows no selection). Pass it through to the FK column so the
          // backend sets the relation to NULL. Short-circuiting on
          // ``formValue !== null`` would leave the FK untouched, so clearing
          // a previously-set crate would never clear it.
          transformedData[valueField] = formValue;

          if (column.dataIndex !== valueField) {
            delete transformedData[column.dataIndex];
          }
        }

        if (column.inputType === "checkbox" && formData[column.dataIndex] !== undefined) {
          transformedData[column.dataIndex] = Boolean(formData[column.dataIndex]);
        }
      });

      return transformedData;
    },
    [columns],
  );

  const transformRowsFromApi = useCallback(
    (apiData: unknown[]): T[] => {
      if (!Array.isArray(apiData)) return [];

      return apiData.map((record) => {
        const transformedRecord = { ...(record as Record<string, unknown>) };

        columns.forEach((column) => {
          if (column.foreignKey) {
            const { valueField } = column.foreignKey;
            const idValue = (record as Record<string, unknown>)[valueField];

            if (idValue !== undefined) {
              const resolvedOptions: SelectOption[] =
                typeof column.options === "function"
                  ? column.options(record as T)
                  : column.options ?? [];

              const matchingOption = resolvedOptions.find(
                (option) =>
                  option.value === idValue ||
                  readOptionField(option, valueField) === idValue,
              );

              if (matchingOption) {
                transformedRecord[column.dataIndex] = matchingOption.label;
                transformedRecord[valueField] = idValue;
                transformedRecord[`${column.dataIndex}_id`] = idValue;
              }
            }
          }
          if (
            column.inputType === "checkbox" &&
            (record as Record<string, unknown>)[column.dataIndex] !== undefined
          ) {
            transformedRecord[column.dataIndex] = Boolean(
              (record as Record<string, unknown>)[column.dataIndex],
            );
          }
        });

        return transformedRecord as T;
      });
    },
    [columns],
  );

  // Select labels resolve through the columns' options, which can arrive after
  // the rows. A new column set re-resolves the rows held here instead of
  // reloading them, so the values saved since they were loaded stay.
  const [resolvedWith, setResolvedWith] = useState(() => transformRowsFromApi);
  if (resolvedWith !== transformRowsFromApi) {
    setResolvedWith(() => transformRowsFromApi);
    setData((rows) => resolvedAgain(rows, transformRowsFromApi));
  }

  const isEditing = useCallback(
    (record: T): boolean => {
      return record.key === editingKey;
    },
    [editingKey],
  );

  const edit = useCallback(
    (record: T) => {
      if (record.key === editingKey) return;

      form.resetFields();

      let formValues: Record<string, unknown> = { ...record };

      // Set of inputTypes that represent whole numbers. The backend's Decimal
      // serializer returns a stored 8 as "8.00", which looks wrong in an
      // integer-typed cell, so a whole value opens as a clean "8". A value
      // with a fraction stays as stored: a save sends every field, so a cut
      // value would be written back even when only another field changed.
      // Decimal-typed columns are left alone: "8.00" in a price is correct.
      const integerInputTypes = new Set([
        "integer",
        "positive_integer",
        "negative_integer",
      ]);

      columns.forEach((column) => {
        if (column.foreignKey) {
          const { valueField } = column.foreignKey;
          const idValue =
            (record as Record<string, unknown>)[`${column.dataIndex}_id`] ??
            (record as Record<string, unknown>)[valueField];

          if (idValue !== undefined) {
            formValues[column.dataIndex] = idValue;
          }
        }
        if (column.inputType === "checkbox") {
          formValues[column.dataIndex] = Boolean(
            (record as Record<string, unknown>)[column.dataIndex],
          );
        }
        if (column.inputType && integerInputTypes.has(column.inputType)) {
          const raw = formValues[column.dataIndex];
          if (raw !== null && raw !== undefined && raw !== "") {
            const n = Number(raw);
            if (Number.isInteger(n)) {
              formValues[column.dataIndex] = String(Math.trunc(n));
            }
          }
        }
      });

      getDateFields(columns).forEach((field) => {
        if (formValues[field]) {
          formValues[field] = convertISOToDisplayFormat(formValues[field]);
        }
      });

      if (customEdit) {
        formValues = customEdit(formValues as T, form) as Record<string, unknown>;
      }

      form.setFieldsValue(formValues);
      setFormErrors({});
      setSaveErrorMessage(null);
      setEditingKey(record.key);
    },
    [editingKey, form, columns, getDateFields, convertISOToDisplayFormat, customEdit],
  );

  const cancel = useCallback(() => {
    setEditingKey("");
    setData((currentData) => currentData.filter((item) => !isNewRow(item)));
    setFormErrors({});
    setSaveErrorMessage(null);
  }, []);

  const persistRow = useCallback(
    async (key: Key, formValues?: Record<string, unknown>): Promise<boolean> => {
      if (!key) return true;

      try {
        // ``validateFields()`` only returns REGISTERED fields (those with a
        // mounted ``<Form.Item>``). When a column is ``hidden`` in inline
        // mode, Ant Table skips the cell entirely → no Form.Item → the
        // value sits in the form store (put there by ``customEdit`` via
        // ``setFieldsValue``) but is dropped from the validation result.
        // ``getFieldsValue(true)`` exposes the full store; merging it
        // under ``row`` lets validated values still win where they overlap
        // but rescues unregistered fields like ``size: "M"`` on planning
        // pages where the size column is hidden via tenant settings.
        let row: Record<string, unknown>;
        if (formValues) {
          row = formValues;
        } else {
          const validated = await form.validateFields();
          row = { ...form.getFieldsValue(true), ...validated };
        }

        const currentRecord = data.find((record) => record.key === key);

        if (!currentRecord) {
          throw new Error(`No record found with key: ${key}`);
        }

        const disabledFields: Record<string, unknown> = {};
        const mergedRecord = buildLiveRecord(currentRecord, row, columns) as T;

        columns.forEach((column) => {
          if (column.readOnly || column.excludeFromSave) return;

          let isDisabled = false;

          if (typeof column.disabled === "function") {
            isDisabled = column.disabled(mergedRecord);
          } else if (column.disabled === true) {
            isDisabled = true;
          }

          if (isDisabled) {
            if (column.foreignKey) {
              const { valueField } = column.foreignKey;
              // Only the canonical FK locations are valid as an id source.
              // Don't fall back to ``currentRecord[dataIndex]``: ``dataIndex``
              // carries the DISPLAY label string (rewritten by
              // ``transformRowsFromApi`` to the matching option's label for
              // select rendering), so using it as an FK id would push e.g.
              // ``"-"`` (the label of the null-option) into the save payload,
              // which the backend rejects as "Ungültiger pk".
              const valueFieldId = (currentRecord as Record<string, unknown>)[
                valueField
              ];
              const altId = (currentRecord as Record<string, unknown>)[
                `${column.dataIndex}_id`
              ];
              const idValue =
                valueFieldId !== undefined ? valueFieldId : altId ?? null;
              disabledFields[column.dataIndex] = idValue;
            } else {
              disabledFields[column.dataIndex] = (currentRecord as Record<string, unknown>)[
                column.dataIndex
              ];
            }
          }
        });

        const processedRow: Record<string, unknown> = { ...row, ...disabledFields };

        getDateFields(columns).forEach((field) => {
          if (processedRow[field]) {
            processedRow[field] = convertDateToISO(processedRow[field]);
          }
        });

        let transformedRow = transformRowForApi(processedRow);

        if (customSave) {
          try {
            const result = customSave(transformedRow, currentRecord);
            if (result === null) return false;
            // ``customSave`` may signal that the row should be DELETED rather
            // than saved — e.g. clearing an order's amount removes the
            // OrderContent entirely (offers with no order are placeholder
            // stubs, not null-amount rows). Route through the same delete
            // path as the per-row delete control.
            if (result.__deleteOnSave === true) {
              if (key !== NEW_ROW_KEY && apiFunctions?.delete) {
                setLoading(true);
                await apiFunctions.delete(String(key));
                const remaining = data.filter((item) => item.key !== key);
                setData(remaining);
                setEditingKey("");
                setFormErrors({});
                setSaveErrorMessage(null);
                if (onDataChange) onDataChange(remaining);
                if (onDeleteSuccess) onDeleteSuccess(key);
              } else {
                // New/placeholder draft — nothing persisted yet; just drop it.
                setEditingKey("");
                setFormErrors({});
              }
              return true;
            }
            transformedRow = result;
          } catch (customSaveError) {
            showRefusal(customSaveError, setFormErrors, setSaveErrorMessage);
            return false;
          }
        }
        transformedRow = blankOptionalNumbersToNull(transformedRow, columns);

        // Uniqueness and validity-period rules
        const errors = ruleErrors({
          columns,
          uniqueCheck,
          uniqueCheckMessage,
          rows: data,
          extraRows: uniqueCheckRows,
          key,
          row: transformedRow,
        });
        const [firstError] = Object.values(errors);
        if (firstError !== undefined) {
          // Both: mark the offending field with a red border via formErrors
          // AND surface the message in the banner above the table (no
          // toast) — the banner stays until the user fixes the row.
          setFormErrors(errors);
          setSaveErrorMessage(firstError);
          return false;
        }

        // API call
        setLoading(true);
        let savedRecord: unknown;

        if (customUpdate) {
          savedRecord = await customUpdate(key, transformedRow);
        } else {
          const response =
            key === NEW_ROW_KEY
              ? await apiFunctions?.create?.(transformedRow)
              : await apiFunctions?.update?.(String(key), transformedRow);
          if (!response) throw new Error("No create or update function configured");
          savedRecord =
            (response.data as Record<string, unknown>)?.grouped_data ?? response.data;
        }

        if (!savedRecord) {
          throw new Error("No data returned from server");
        }

        setEditingKey("");
        setFormErrors({});
        setSaveErrorMessage(null);

        const placed = placeSavedRow({
          key,
          saved: savedRecord as T,
          current: currentRecord,
          rows: data,
          fromApi: transformRowsFromApi,
          leavesList: savedRowLeavesList?.(savedRecord as T) ?? false,
        });
        setData(placed.rows);
        const { newId } = placed;
        if (newId) {
          setRecentlyAddedIds((prev) => (prev.includes(newId) ? prev : [newId, ...prev]));
        }
        if (placed.updated) onRowUpdated?.(placed.updated);
        onDataChange?.(placed.rows);
        onSaveSuccess?.(savedRecord as T, key === NEW_ROW_KEY ? "create" : "update");
        return true;
      } catch (error) {
        console.error("Save operation failed:", error);
        const failure = describeSaveFailure(error, columns, t);
        setFormErrors(failure.fieldErrors);
        setSaveErrorMessage(failure.message);
        return false;
      } finally {
        setLoading(false);
      }
    },
    [
      form,
      transformRowForApi,
      transformRowsFromApi,
      customSave,
      customUpdate,
      getDateFields,
      convertDateToISO,
      data,
      uniqueCheck,
      uniqueCheckMessage,
      uniqueCheckRows,
      columns,
      onDataChange,
      onSaveSuccess,
      onDeleteSuccess,
      savedRowLeavesList,
      onRowUpdated,
      apiFunctions,
      t,
    ],
  );

  const save = useOneSaveAtATime(persistRow);

  const add = useCallback(async (): Promise<T | undefined> => {
    const draftRowIndex = data.findIndex((item) => isNewRow(item));
    if (draftRowIndex > -1) return data[draftRowIndex];

    // A row whose save failed stays open with its error.
    if (!(await save(editingKey))) return undefined;

    const newEntry = { key: -1 } as T;
    form.resetFields();
    setFormErrors({});
    // On top of the rows as the save above left them.
    setData((rows) => (rows.some(isNewRow) ? rows : [newEntry, ...rows]));
    edit(newEntry);

    return newEntry;
  }, [data, form, save, editingKey, edit]);

  const deleteRecord = useCallback(
    async (key: Key) => {
      if (!key) return;
      setDeleteErrorMessage(null);

      try {
        const record = data.find((item) => item.key === key);

        if (!record) {
          throw new Error(`Record with key ${key} not found in data`);
        }

        if (!apiFunctions?.delete) throw new Error("No delete function configured");
        if (customDelete) {
          const deleteParams = customDelete(record);
          await apiFunctions.delete(String(key), deleteParams ?? undefined);
        } else {
          await apiFunctions.delete(String(key));
        }

        const newData = data.filter((item) => item.key !== key);
        setData(newData);
        // Remember the deleted id so the initialData-sync effect filters it out
        // of a stale refetch that raced ahead of the backend delete — otherwise
        // the row briefly reappears (flicker) before the next refetch settles.
        const deletedId = record.id;
        if (typeof deletedId === "string" && deletedId) {
          setRecentlyDeletedIds((prev) =>
            prev.includes(deletedId) ? prev : [deletedId, ...prev],
          );
        }
        if (onDataChange) {
          onDataChange(newData);
        }
        if (onDeleteSuccess) {
          onDeleteSuccess(key);
        }
      } catch (error) {
        console.error("Delete operation failed:", error);
        setDeleteErrorMessage(getErrorMessage(error, t("table.delete_failed_generic")));
      }
    },
    [data, onDataChange, customDelete, onDeleteSuccess, apiFunctions, t],
  );

  const setDataWithTransform = useCallback(
    (newData: T[] | ((prev: T[]) => T[])) => {
      if (typeof newData === "function") {
        setData((currentData) => {
          const result = newData(currentData);
          return Array.isArray(result) ? transformRowsFromApi(result) : result;
        });
      } else {
        setData(Array.isArray(newData) ? transformRowsFromApi(newData) : newData);
      }
    },
    [transformRowsFromApi],
  );

  return {
    form,
    data,
    setDataWithTransform,
    loading,
    setLoading,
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
  };
};
