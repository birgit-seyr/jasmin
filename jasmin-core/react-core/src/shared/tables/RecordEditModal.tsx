import { useEffect } from "react";

import EditableModal from "./BasicEditableTable/EditableModal";
import type {
  ApiFunctions,
  EditableColumnConfig,
  EditableModalProps,
  EditableTableProps,
  TableRecord,
} from "./BasicEditableTable/types";
import { useEditableTable } from "./BasicEditableTable/useEditableTable";

export interface RecordEditModalProps<T extends TableRecord> {
  /** The record as the API returns it; the dialog opens once it is there. */
  record: T | undefined;
  /** The columns of the record's list page. */
  columns: EditableColumnConfig<T>[];
  apiFunctions: ApiFunctions;
  onClose: () => void;
  onSaveSuccess?: EditableTableProps<T>["onSaveSuccess"];
  /** The list's own ``customSave``, so the dialog saves as the list does. */
  customSave?: EditableTableProps<T>["customSave"];
  extra?: EditableModalProps<T>["extra"];
}

/**
 * One record's edit dialog away from its list page: the dialog the list's
 * table opens, built from the same columns and saved the same way.
 */
export default function RecordEditModal<T extends TableRecord>({
  record,
  columns,
  apiFunctions,
  onClose,
  onSaveSuccess,
  customSave,
  extra,
}: RecordEditModalProps<T>) {
  const { data, setDataWithTransform, save, cancel, loading, saveErrorMessage } =
    useEditableTable<T>({ columns, apiFunctions, onSaveSuccess, customSave });

  useEffect(() => {
    setDataWithTransform(record ? [{ ...record, key: record.id }] : []);
  }, [record, setDataWithTransform]);

  const row = data[0] ?? null;
  return (
    <EditableModal<T>
      visible={row !== null}
      record={row}
      columns={columns}
      loading={loading}
      errorMessage={saveErrorMessage}
      onCancel={() => {
        cancel();
        onClose();
      }}
      onSave={async (values) => {
        if (row && (await save(row.key, values))) onClose();
      }}
      extra={extra}
    />
  );
}
