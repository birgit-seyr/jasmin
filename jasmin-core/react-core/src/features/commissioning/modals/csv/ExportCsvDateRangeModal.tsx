import { downloadCsvBlob } from "@shared/utils";
import DateRangeExportModal, {
  type DateRangeExportOption,
  type DateRangeParams,
} from "../DateRangeExportModal";

export interface ExportCsvDateRangeOption extends DateRangeExportOption {
  /** When checked, this string is appended to the filename. */
  filenameSuffix?: string;
}

export interface ExportCsvDateRangeModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  /** Filename prefix (date range will be appended). */
  filenamePrefix: string;
  /**
   * Function that fetches the raw CSV string from the backend given the
   * date range and any toggled boolean options.
   */
  fetchCsv: (params: DateRangeParams) => Promise<unknown>;
  /** Optional list of boolean checkboxes shown below the date picker. */
  options?: ExportCsvDateRangeOption[];
  /** Modal width. Defaults to 450. */
  width?: number;
}

/**
 * Generic CSV export modal for endpoints that accept a date range
 * and produce a CSV string server-side. The backend honors the tenant's
 * ``csv_format`` static setting (delimiter, decimal separator, date format).
 */
export default function ExportCsvDateRangeModal({
  open,
  onClose,
  title,
  filenamePrefix,
  fetchCsv,
  options = [],
  width,
}: ExportCsvDateRangeModalProps) {
  const saveCsv = async (params: DateRangeParams) => {
    const csvData = await fetchCsv(params);
    const suffix = options
      .map(({ key, filenameSuffix }) =>
        params[key] ? (filenameSuffix ?? "") : "",
      )
      .join("");
    await downloadCsvBlob(
      csvData as BlobPart,
      `${filenamePrefix}_${params.date_from}_${params.date_to}${suffix}`,
    );
  };

  return (
    <DateRangeExportModal
      open={open}
      onClose={onClose}
      title={title}
      onExport={saveCsv}
      options={options}
      width={width}
    />
  );
}
