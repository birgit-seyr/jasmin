import { Alert, Card, Modal, Space, Typography } from "antd";
import type { ComponentProps, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import CsvColumnsTable from "@shared/ui/CsvColumnsTable";
import DownloadCsvTemplateButton from "@shared/ui/DownloadCsvTemplateButton";
import { isTemplateColumn } from "@shared/utils/csvTemplateColumns";

const { Paragraph, Text } = Typography;

type TemplateColumns = ComponentProps<
  typeof DownloadCsvTemplateButton
>["columns"];

export interface CsvImportModalProps {
  open: boolean;
  onClose: () => void;
  /**
   * The SAME column array the page's table uses — it generates the downloadable
   * template, so its `dataIndex` values ARE the wire schema. The docs table
   * below is derived from this one array on purpose: a hand-written doc list
   * drifts from it and documents column names the importer rejects.
   */
  columns: TemplateColumns;
  filename: string;
  /** Registry key from the backend `MODEL_IMPORT_REGISTRY`. */
  modelName: string;
  onUploadSuccess?: () => void;
  /** Overrides the title's entity label (defaults to `csv_upload.model.<modelName>`). */
  entityLabel?: string;
  /** Extra explanation under the intro — e.g. a create-only caveat. */
  notice?: ReactNode;
  /** Per-field help, keyed by `dataIndex`. Omit to hide the columns table. */
  help?: Record<string, string>;
  /** Field values the backend sets on every row, over the file's own cells. */
  fixedValues?: Record<string, unknown>;
}

/**
 * Generic "import this list from CSV" modal: template download → validate
 * (dry run) → upload, plus an optional per-column reference table.
 *
 * Lives in `shared/` because several unrelated features use it.
 */
export default function CsvImportModal({
  open,
  onClose,
  columns,
  filename,
  modelName,
  onUploadSuccess,
  entityLabel,
  notice,
  help,
  fixedValues,
}: CsvImportModalProps) {
  const { t } = useTranslation();
  const entity = entityLabel ?? t(`csv_upload.model.${modelName}`);

  const showHelpTable = Boolean(help) && columns.some(isTemplateColumn);

  return (
    <Modal
      open={open}
      onCancel={onClose}
      title={t("csv_upload.import_title", { entity })}
      footer={null}
      width={720}
      destroyOnHidden
    >
      <Space orientation="vertical" size="medium" className="w-full">
        <Paragraph type="secondary">{t("csv_upload.intro")}</Paragraph>

        {notice ? <Alert type="info" showIcon title={notice} /> : null}

        <Card size="small" title={t("csv_upload.columns_title")}>
          {showHelpTable ? (
            <CsvColumnsTable
              columns={columns.map((col) => ({
                ...col,
                help: help?.[String(col.dataIndex)],
              }))}
            />
          ) : (
            <Text type="secondary">
              {t("csv_upload.columns_from_template")}
            </Text>
          )}

          <div className="mt-12">
            <DownloadCsvTemplateButton
              columns={columns}
              filename={filename}
              modelName={modelName}
              fixedValues={fixedValues}
              onUploadSuccess={onUploadSuccess}
              onImported={onClose}
            />
          </div>
        </Card>
      </Space>
    </Modal>
  );
}
