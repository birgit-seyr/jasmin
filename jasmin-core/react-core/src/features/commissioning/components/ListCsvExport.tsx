import { Button } from "antd";
import { useMemo, useState } from "react";
import { ExportCsv } from "@features/commissioning/modals";
import { useRoles } from "@shared/auth";
import { DownloadIcon } from "@shared/icons";
import { rowsMatchingSearch } from "@shared/tables";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";

interface ListCsvExportProps<TRow extends TableRecord> {
  /** The button's text. */
  label: string;
  filename: string;
  columns: EditableColumnConfig<TRow>[];
  /** The rows the page hands its table, after the list's own filters. */
  rows: TRow[];
  /** The table's search. */
  searchText: string;
  /** Adds what a row lacks but the table shows, such as a name it resolves
   *  from an id. Runs after the search, which sees only what the table does. */
  completeRows?: (rows: TRow[]) => TRow[];
}

/**
 * A data list's CSV export: a button that opens the column picker for the rows
 * the list shows — its active filter, its other filters and its search applied.
 * Only the office gets it.
 */
export default function ListCsvExport<TRow extends TableRecord>({
  label,
  filename,
  columns,
  rows,
  searchText,
  completeRows,
}: ListCsvExportProps<TRow>) {
  const { isOffice } = useRoles();
  const [open, setOpen] = useState(false);
  const shownRows = useMemo(() => {
    const matching = rowsMatchingSearch(rows, columns, searchText);
    return completeRows ? completeRows(matching) : matching;
  }, [rows, columns, searchText, completeRows]);

  if (!isOffice) return null;

  return (
    <>
      <Button
        className="download-button"
        icon={<DownloadIcon />}
        onClick={() => setOpen(true)}
      >
        {label}
      </Button>
      <ExportCsv
        open={open}
        onClose={() => setOpen(false)}
        columns={
          columns as unknown as Parameters<typeof ExportCsv>[0]["columns"]
        }
        data={shownRows}
        filename={filename}
      />
    </>
  );
}
