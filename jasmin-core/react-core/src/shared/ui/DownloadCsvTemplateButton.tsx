import { Alert, Button, Modal, Upload } from "antd";
import type { GetProp, UploadProps } from "antd";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { commissioningDataImportCreate } from "@shared/api/generated/commissioning/commissioning";
import { DownloadIcon, UploadIcon } from "@shared/icons";
import { getErrorMessage, messageForErrorCode } from "@shared/utils/apiError";
import {
  isTemplateColumn,
  type CsvTemplateColumn,
} from "@shared/utils/csvTemplateColumns";
import { nodeText } from "@shared/utils/nodeText";
import {
  buildCsvString,
  downloadCsvBlob,
  notify,
  resolveCsvDialect,
} from "@shared/utils";
import type {
  DataImportErrorItem,
  DataImportResponse,
} from "@shared/api/generated/models";
import ReadOnlyReportTable from "@shared/tables/ReadOnlyReportTable";
import { columnTitle } from "@shared/tables/BasicEditableTable/saveFailure";
import ToolTipIcon from "./ToolTipIcon";

type RcFile = Parameters<GetProp<UploadProps, "beforeUpload">>[0];

interface DownloadCsvTemplateButtonProps {
  /** Source columns to derive header names from — same array the table uses. */
  columns: CsvTemplateColumn[];
  /** File saved on disk (no path, with `.csv`). */
  filename: string;
  /**
   * Registry key matching the backend ``MODEL_IMPORT_REGISTRY`` (e.g.
   * ``"share_article"``, ``"crate"``), which the validate and upload buttons
   * post to. Whether the office may upload at all (the tenant's
   * ``allow_upload_for_data_lists``) the caller decides.
   */
  modelName: string;
  /** Refetch / state-refresh hook called after a successful import. */
  onUploadSuccess?: () => void;
  /**
   * Called after a FULLY successful real import (every row imported, none
   * failed). The onboarding modals wire this to close themselves so the office
   * returns to the freshly-refetched page. NOT called for dry runs or partial
   * imports — those keep the result modal open so any failures stay visible.
   */
  onImported?: () => void;
  /**
   * Field values the backend sets on every imported row, over the file's own
   * cells — for a page whose rows all share values its template leaves out.
   */
  fixedValues?: Record<string, unknown>;
}

// A failed row in the office's language when its code has a translation,
// otherwise in the server's words. A taken value's message doesn't say which
// value, so it is led by the title of the column, as the grid's save banner is.
function rowErrorMessage(
  rowError: DataImportErrorItem,
  columns: CsvTemplateColumn[],
): string {
  const translated = rowError.code
    ? messageForErrorCode(rowError.code, rowError.details)
    : undefined;
  if (!translated) return rowError.error;
  return rowError.code === "data.value_taken" && rowError.field
    ? `${columnTitle(columns, rowError.field)}: ${translated}`
    : translated;
}

// Maps an EditableColumnConfig `inputType` to the i18n key of a short,
// comma-free type hint for the template's third row. The importer skips that
// row by position, so the hint is written in the office's language.
const TYPE_HINT_KEYS: Record<string, string> = {
  text: "csv_upload.type_hint.text",
  optional: "csv_upload.type_hint.text",
  select: "csv_upload.type_hint.text",
  checkbox: "csv_upload.type_hint.true_false",
  date: "csv_upload.type_hint.date",
  datepicker: "csv_upload.type_hint.date",
  time: "csv_upload.type_hint.time",
  integer: "csv_upload.type_hint.integer",
  positive_integer: "csv_upload.type_hint.integer_non_negative",
  negative_integer: "csv_upload.type_hint.integer_non_positive",
  decimal2: "csv_upload.type_hint.decimal_2dp",
  decimal3: "csv_upload.type_hint.decimal_3dp",
  positive_decimal2: "csv_upload.type_hint.decimal_non_negative_2dp",
  positive_decimal3: "csv_upload.type_hint.decimal_non_negative_3dp",
  kw: "csv_upload.type_hint.week_number",
};

function typeHintKeyFor(col: CsvTemplateColumn): string {
  return (
    (col.inputType && TYPE_HINT_KEYS[col.inputType]) ||
    "csv_upload.type_hint.text"
  );
}

function selectValuesHint(col: CsvTemplateColumn): string | undefined {
  // A select with a static option list lists its values, so the user can
  // copy them verbatim into the cell; a "none" option (a null value) is an
  // empty cell and isn't listed. Per-row option functions have no record to
  // evaluate against at download time and fall back to the text hint.
  const values = Array.isArray(col.options)
    ? col.options.flatMap((opt) => (opt.value == null ? [] : [String(opt.value)]))
    : [];
  if (col.inputType === "select" && values.length > 0) {
    return values.join("|");
  }
  return undefined;
}


/**
 * "Download empty CSV template" affordance.
 *
 * Generates a single-line CSV (just the header row, no data) from the table
 * columns the page already defines. Computed / hidden / always-disabled
 * columns are filtered out so the file only contains fields the user would
 * actually fill in when uploading. The placement is meant to be a quiet
 * link-style button under the page's ExplainerText.
 */
export default function DownloadCsvTemplateButton({
  columns,
  filename,
  modelName,
  onUploadSuccess,
  onImported,
  fixedValues,
}: DownloadCsvTemplateButtonProps) {
  const { t } = useTranslation();

  const [uploading, setUploading] = useState(false);
  const [result, setResult] = useState<DataImportResponse | null>(null);
  const [resultOpen, setResultOpen] = useState(false);
  const [wasDryRun, setWasDryRun] = useState(false);

  const handleUpload = async (file: RcFile, dryRun: boolean): Promise<void> => {
    setUploading(true);
    try {
      const imported = await commissioningDataImportCreate({
        model_name: modelName,
        file,
        ...(dryRun ? { dry_run: true } : {}),
        ...(fixedValues ? { fixed_values: JSON.stringify(fixedValues) } : {}),
      });
      setResult(imported);
      setWasDryRun(dryRun);
      const { successful, failed } = imported;
      // A dry run persists nothing, so never trigger a data refetch for it.
      if (!dryRun && successful > 0) {
        onUploadSuccess?.();
      }
      // A fully successful real import needs no summary to act on: confirm with
      // a toast and let the parent close so the office lands back on the
      // freshly-refetched page. Dry runs and partial imports (some rows failed)
      // still open the result modal so the outcome / failures stay visible.
      if (!dryRun && successful > 0 && failed === 0) {
        notify.success(t("csv_upload.import_success", { count: successful }));
        onImported?.();
      } else {
        setResultOpen(true);
      }
    } catch (err) {
      notify.error(getErrorMessage(err, t("csv_upload.failed")));
    } finally {
      setUploading(false);
    }
  };

  // handleUpload reports its own failures, so nothing is left to await here.
  // Returning false stops antd's Upload from posting the file itself.
  const startUpload = (file: RcFile, dryRun = false): false => {
    void handleUpload(file, dryRun);
    return false;
  };

  const handleClick = () => {
    const usableColumns = columns.filter(isTemplateColumn);
    const headerRow = usableColumns.map((col) => String(col.dataIndex));
    if (headerRow.length === 0) return;

    // Three rows:
    //   row 0: translated, human-readable titles (for the user reading in Excel)
    //   row 1: machine-readable dataIndex names (the actual upload schema)
    //   row 2: short, comma-free type hint per column
    const titleRow = usableColumns.map(
      (col) => nodeText(col.title) || String(col.dataIndex),
    );
    const typeRow = usableColumns.map(
      (col) => selectValuesHint(col) ?? t(typeHintKeyFor(col)),
    );

    // The generic importer reads commas (``csv.reader``'s default) whatever
    // the tenant's CSV format, so the template is written with them.
    const csv = buildCsvString(
      titleRow,
      [headerRow, typeRow],
      resolveCsvDialect("en"),
    );
    void downloadCsvBlob(csv, filename);
  };

  return (
    <>
      <div className="mb-1em">
        <Button
          className="csv-template-button"
          icon={<DownloadIcon />}
          onClick={handleClick}
        >
          {t("download.csv_template")}
        </Button>
        <ToolTipIcon title={t("tooltip.explainer_csv_template")} />
      </div>
      <div className="mb-1em">
        <Upload
          accept=".csv,text/csv"
          showUploadList={false}
          beforeUpload={(file) => startUpload(file, true)}
          disabled={uploading}
        >
          <Button
            className="csv-template-button"
            icon={<UploadIcon />}
            loading={uploading}
          >
            {t("csv_upload.validate")}
          </Button>
        </Upload>
        <ToolTipIcon title={t("tooltip.explainer_csv_validate")} />
      </div>
      <div>
        <Upload
          accept=".csv,text/csv"
          showUploadList={false}
          beforeUpload={(file) => startUpload(file)}
          disabled={uploading}
        >
          <Button
            className="csv-template-button"
            icon={<UploadIcon />}
            loading={uploading}
          >
            {t("csv_upload.button")}
          </Button>
        </Upload>
        <ToolTipIcon title={t("tooltip.explainer_csv_upload")} />
      </div>

      <Modal
        open={resultOpen}
        title={t("csv_upload.result_title")}
        onCancel={() => setResultOpen(false)}
        onOk={() => setResultOpen(false)}
        width={720}
      >
        {result && (
          <div>
            <p>
              <strong>{t(`csv_upload.model.${result.model_name}`)}</strong> —{" "}
              {t("csv_upload.summary", {
                total: result.total_rows,
                successful: result.successful,
                failed: result.failed,
              })}
            </p>
            {wasDryRun && (
              <p className="csv-import-result__dry-run">
                {t("csv_upload.dry_run_notice")}
              </p>
            )}
            {result.total_rows === 0 ? (
              <Alert
                type="warning"
                showIcon
                className="mt-1em"
                title={t("csv_upload.no_rows")}
              />
            ) : result.errors.length === 0 ? (
              <Alert
                type="success"
                showIcon
                className="mt-1em"
                title={t("csv_upload.all_ok")}
              />
            ) : (
              <>
                <p className="csv-import-result__errors-heading">
                  {t("csv_upload.errors_heading")}
                </p>
                <ReadOnlyReportTable<DataImportErrorItem>
                  rowKey="row"
                  pagination={false}
                  scroll={{ y: 320 }}
                  dataSource={result.errors}
                  columns={[
                    {
                      title: t("csv_upload.col_row"),
                      dataIndex: "row",
                      width: 80,
                    },
                    {
                      title: t("csv_upload.col_error"),
                      key: "error",
                      render: (_, rowError) =>
                        rowErrorMessage(rowError, columns),
                    },
                  ]}
                />
              </>
            )}
          </div>
        )}
      </Modal>
    </>
  );
}
