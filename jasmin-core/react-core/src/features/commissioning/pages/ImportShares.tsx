import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  Alert,
  Button,
  Card,
  Flex,
  Space,
  Spin,
  Upload,
} from "antd";
import type { UploadFile } from "antd";

import { UploadFileIcon } from "@shared/icons";
import { WeekSelector } from "@shared/selectors";
import { useYearWeekState } from "@hooks/useYearWeekState";
import {
  deliveryDayLabel,
  useTimeFormat,
  useVariationLabel,
} from "@hooks/index";
import {
  ExplainerText,
  PageHeader,
  PastWarningMessage,
  StatusTag,
} from "@shared/ui";
import type { StatusTagState } from "@shared/ui";
import { ReadOnlyReportTable } from "@shared/tables";
import { ExternalCodeMappingsModal } from "@features/commissioning/modals";
import {
  commissioningShareImportBatchesApplyCreate,
  commissioningShareImportBatchesPreviewCreate,
  commissioningShareImportBatchesUploadCreate,
  getCommissioningShareImportBatchesOverviewListQueryKey,
  getCommissioningShareImportBatchesRetrieveQueryKey,
  useCommissioningShareImportBatchesOverviewList,
  useCommissioningShareImportBatchesRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  ShareImportBatch,
  ShareImportBatchOverview,
  ShareImportBatchStatusEnum,
  ShareImportRowError,
  ShareImportUploadRequest,
} from "@shared/api/generated/models";
import { isWeekInPast, notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import { withSizeName } from "@shared/utils/nameColumnWidth";
import { writeIntoQuery } from "@shared/utils/writeIntoQuery";

/** A diff row as the batch stores it. The rows of older batches carry only
 *  the ids, without the labels. */
interface DiffRow {
  variation_id: string;
  delivery_station_day_id: string;
  variation_label?: string;
  station_name?: string;
  delivery_day_number?: number;
  quantity?: number;
  old_quantity?: number;
  new_quantity?: number;
}

interface DiffReport {
  added?: DiffRow[];
  updated?: DiffRow[];
  removed?: DiffRow[];
  totals?: { added: number; updated: number; removed: number };
}

type OpenedBatch = Omit<ShareImportBatch, "diff_report"> & {
  diff_report: DiffReport;
};

const BATCH_STATE: Record<ShareImportBatchStatusEnum, StatusTagState> = {
  uploaded: "neutral",
  validated: "pending",
  preview_ready: "pending",
  applied: "success",
  failed: "failed",
  superseded: "neutral",
};

/**
 * The batch a validation-failed 400 carries: apply nests it under `batch`,
 * preview returns its fields at the top level. Anything else — a network blip,
 * a coded refusal with no batch — yields null, so the batch already on screen
 * stays put.
 */
function failedBatchFromError(err: unknown): ShareImportBatch | null {
  const body = (err as { response?: { data?: unknown } })?.response?.data;
  if (!body || typeof body !== "object") return null;
  const nested = (body as { batch?: unknown }).batch;
  const candidate = nested && typeof nested === "object" ? nested : body;
  const { id, validation_errors: errors } = candidate as {
    id?: unknown;
    validation_errors?: unknown;
  };
  if (typeof id !== "string" || typeof errors !== "object" || errors === null) {
    return null;
  }
  return candidate as ShareImportBatch;
}

interface OpenBatchButtonProps {
  batch: ShareImportBatchOverview;
  onOpen: (batchId: string) => void;
}

/** The file name in the history, which opens the import from the keyboard too. */
function OpenBatchButton({ batch, onOpen }: OpenBatchButtonProps) {
  const { t } = useTranslation();
  return (
    <Button type="link" size="small" onClick={() => onOpen(batch.id)}>
      {batch.original_filename ?? t("import_shares.batch")}
    </Button>
  );
}

interface DiffSectionProps {
  title: string;
  rows: DiffRow[] | undefined;
}

/** One kind of change an import makes; nothing when it makes none. */
function DiffSection({ title, rows }: DiffSectionProps) {
  const { t } = useTranslation();
  const variationLabel = useVariationLabel();
  const firstRow = rows?.[0];
  if (!rows || !firstRow) return null;
  const cols = [
    {
      title: t("import_shares.columns.variation"),
      key: "variation",
      className: withSizeName(rows.map((row) => row.variation_label)).length
        ? "text-nowrap" : undefined,
      render: (_: unknown, row: DiffRow) =>
        row.variation_label ? variationLabel(row.variation_label) : row.variation_id,
    },
    {
      title: t("import_shares.columns.station_day"),
      key: "station_day",
      render: (_: unknown, row: DiffRow) =>
        row.station_name != null && row.delivery_day_number != null
          ? `${deliveryDayLabel(t, row.delivery_day_number)} - ${row.station_name}`
          : row.delivery_station_day_id,
    },
    ...(firstRow.quantity !== undefined
      ? [{ title: t("import_shares.columns.qty"), dataIndex: "quantity" }]
      : []),
    ...(firstRow.old_quantity !== undefined
      ? [
          {
            title: t("import_shares.columns.old"),
            dataIndex: "old_quantity",
          },
          {
            title: t("import_shares.columns.new"),
            dataIndex: "new_quantity",
          },
        ]
      : []),
  ];
  return (
    <Card
      size="small"
      title={`${title} (${rows.length})`}
      className="mt-12"
    >
      <ReadOnlyReportTable
        rowKey={(r) => `${r.variation_id}|${r.delivery_station_day_id}`}
        columns={cols}
        dataSource={rows}
        pagination={{ pageSize: 10 }}
      />
    </Card>
  );
}

export default function ImportShares() {
  const { t } = useTranslation();
  const { formatDateTime } = useTimeFormat();

  const { selectedYear, setSelectedYear, selectedWeek, setSelectedWeek } =
    useYearWeekState();

  const [fileList, setFileList] = useState<UploadFile[]>([]);
  const [activeBatchId, setActiveBatchId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [mappingsOpen, setMappingsOpen] = useState(false);
  const selectedWeekIsPast = isWeekInPast(selectedYear, selectedWeek);

  // React Query — failures route through the global queryCache.onError
  // toast. Writes call `fetchBatches()` to invalidate and refetch.
  const queryClient = useQueryClient();
  const { data: batches = [], isFetching: loading } =
    useCommissioningShareImportBatchesOverviewList();
  const fetchBatches = useCallback(async () => {
    await queryClient.invalidateQueries({
      queryKey: getCommissioningShareImportBatchesOverviewListQueryKey(),
    });
  }, [queryClient]);
  // The history lists the batches without their reports; the open one is
  // loaded with them.
  const { data: rawActiveBatch, isLoading: activeBatchLoading } =
    useCommissioningShareImportBatchesRetrieve(activeBatchId ?? "", {
      query: { enabled: activeBatchId !== null },
    });
  const activeBatch = rawActiveBatch as OpenedBatch | undefined;
  /** Shows a batch as an upload, preview or apply answered it. */
  const showBatch = (batch: ShareImportBatch) => {
    writeIntoQuery<ShareImportBatch>(
      queryClient,
      getCommissioningShareImportBatchesRetrieveQueryKey(batch.id),
      () => batch,
    );
    setActiveBatchId(batch.id);
  };

  const handleUpload = async () => {
    if (!selectedWeek) {
      notify.error(t("import_shares.select_week"));
      return;
    }
    const file = fileList[0]?.originFileObj;
    if (!file) {
      notify.error(t("import_shares.no_file"));
      return;
    }
    setBusy(true);
    try {
      const upload: ShareImportUploadRequest = {
        file,
        year: selectedYear,
        delivery_week: selectedWeek,
      };
      const data = await commissioningShareImportBatchesUploadCreate(upload);
      showBatch(data);
      setFileList([]);
      await fetchBatches();
      notify.success(
        t("import_shares.uploaded", {
          status: t(`import_shares.status.${data.status}`),
        }),
      );
    } catch (err: unknown) {
      // Routed through the shared extractor so a coded refusal — a file whose
      // batch already decided this week, say — reaches the office as its
      // localized text rather than a generic "upload failed".
      notify.error(getErrorMessage(err, t("import_shares.upload_failed")));
    } finally {
      setBusy(false);
    }
  };

  const runAction = async (batchId: string, action: "preview" | "apply") => {
    setBusy(true);
    try {
      const data =
        action === "preview"
          ? await commissioningShareImportBatchesPreviewCreate(batchId)
          : await commissioningShareImportBatchesApplyCreate(batchId);
      showBatch(data);
      await fetchBatches();
      notify.success(
        action === "preview"
          ? t("import_shares.preview_done")
          : t("import_shares.apply_done"),
      );
    } catch (err: unknown) {
      // A validation failure answers 400 with the batch that failed. Showing
      // it keeps the per-row report in step with the file just rejected; the
      // batch from the last successful action would otherwise stay on screen.
      // The backend persists that failure before answering, so the history
      // list is refreshed too — its cached row would otherwise keep the
      // pre-failure status.
      const failedBatch = failedBatchFromError(err);
      if (failedBatch) {
        showBatch(failedBatch);
        await fetchBatches();
      }
      notify.error(getErrorMessage(err, t("import_shares.action_failed")));
    } finally {
      setBusy(false);
    }
  };

  const errorRows = useMemo(() => {
    if (!activeBatch) return [];
    // A code without a text of its own, or a reason stored as plain text,
    // shows the server's English message.
    const errorText = (error: ShareImportRowError) => {
      if (!error.code) return error.message;
      const key = `import_shares.row_errors.${error.code}`;
      const text = t(key, error.params);
      return text === key ? error.message : text;
    };
    return Object.entries(activeBatch.validation_errors).map(
      ([row, errors]) => ({
        key: row,
        row: row === "file" ? t("import_shares.columns.file") : row,
        errors: errors.map(errorText).join("; "),
      }),
    );
  }, [activeBatch, t]);

  return (
    <div>
      <div>
        <PageHeader
          title={t("import_shares.title")}
          subtitle={t("import_shares.subtitle")}
        />

        <WeekSelector
          selectedYear={selectedYear}
          setSelectedYear={setSelectedYear}
          selectedWeek={selectedWeek}
          setSelectedWeek={setSelectedWeek}
        />
        {selectedWeekIsPast && (
          <PastWarningMessage>{t("table.past_week_readonly")}</PastWarningMessage>
        )}
      </div>

      <Upload.Dragger
        accept=".csv,text/csv"
        beforeUpload={(file) => {
          setFileList([{ uid: file.uid, name: file.name, originFileObj: file }]);
          return false; // prevent auto-upload
        }}
        fileList={fileList}
        onRemove={() => setFileList([])}
        maxCount={1}
        style={{ width: "30%", marginTop: 16 }}
      >
        <p className="ant-upload-drag-icon">
          <UploadFileIcon className="import-shares__drop-icon" />
        </p>
        <p className="ant-upload-text">{t("import_shares.drop_hint")}</p>
      </Upload.Dragger>

      <Button
        type="primary"
        loading={busy}
        onClick={handleUpload}
        className="mt-12"
        disabled={fileList.length === 0 || !selectedWeek || selectedWeekIsPast}
      >
        {t("import_shares.upload_btn")}
      </Button>

      {activeBatchLoading && <Card loading className="mt-16" />}
      {activeBatch && (
        <Card
          title={
            <Space>
              {t("import_shares.batch_title", {
                file: activeBatch.original_filename ?? t("import_shares.batch"),
                week: activeBatch.delivery_week,
                year: activeBatch.year,
              })}
              <StatusTag state={BATCH_STATE[activeBatch.status]}>
                {t(`import_shares.status.${activeBatch.status}`)}
              </StatusTag>
            </Space>
          }
          className="mt-16"
          extra={
            <Space>
              <Button
                onClick={() => runAction(activeBatch.id, "preview")}
                disabled={
                  activeBatch.status === "applied" ||
                  activeBatch.status === "superseded"
                }
                loading={busy}
              >
                {t("import_shares.preview_btn")}
              </Button>
              <Button
                type="primary"
                danger
                onClick={() => runAction(activeBatch.id, "apply")}
                // An applied or superseded batch is refused by the backend —
                // the same statuses that grey out Preview.
                disabled={
                  activeBatch.status === "applied" ||
                  activeBatch.status === "superseded" ||
                  activeBatch.error_count > 0 ||
                  isWeekInPast(activeBatch.year, activeBatch.delivery_week)
                }
                loading={busy}
              >
                {t("import_shares.apply_btn")}
              </Button>
            </Space>
          }
        >
          {activeBatch.error_count > 0 && (
            <Alert
              type="error"
              showIcon
              title={t("import_shares.has_errors", {
                n: activeBatch.error_count,
              })}
              className="mb-12"
            />
          )}

          {errorRows.length > 0 && (
            <Card
              size="small"
              title={
                errorRows.length < activeBatch.error_count
                  ? t("import_shares.errors_first_rows", {
                      shown: errorRows.length,
                      n: activeBatch.error_count,
                    })
                  : t("import_shares.errors")
              }
            >
              <ReadOnlyReportTable
                rowKey="row"
                columns={[
                  {
                    title: t("import_shares.columns.row"),
                    dataIndex: "row",
                    width: 80,
                  },
                  {
                    title: t("import_shares.columns.errors"),
                    dataIndex: "errors",
                  },
                ]}
                dataSource={errorRows}
                pagination={{ pageSize: 10 }}
              />
            </Card>
          )}

          {activeBatch.diff_report.totals && (
            <Alert
              type="info"
              showIcon
              title={t("import_shares.diff_summary", {
                a: activeBatch.diff_report.totals.added,
                u: activeBatch.diff_report.totals.updated,
                r: activeBatch.diff_report.totals.removed,
              })}
              className="mt-12"
            />
          )}
          <DiffSection
            title={t("import_shares.added")}
            rows={activeBatch.diff_report.added}
          />
          <DiffSection
            title={t("import_shares.updated")}
            rows={activeBatch.diff_report.updated}
          />
          <DiffSection
            title={t("import_shares.removed")}
            rows={activeBatch.diff_report.removed}
          />
        </Card>
      )}

      <Card title={t("import_shares.history")} className="mt-16">
        <Spin spinning={loading}>
          <ReadOnlyReportTable
            rowKey="id"
            dataSource={batches}
            onRow={(record) => ({
              onClick: () => setActiveBatchId(record.id),
              style: { cursor: "pointer" },
            })}
            columns={[
              {
                title: t("import_shares.columns.year"),
                dataIndex: "year",
                width: 80,
              },
              {
                title: t("import_shares.columns.week"),
                dataIndex: "delivery_week",
                width: 80,
              },
              {
                title: t("import_shares.columns.status"),
                dataIndex: "status",
                width: 130,
                render: (s: ShareImportBatchStatusEnum) => (
                  <StatusTag state={BATCH_STATE[s]}>
                    {t(`import_shares.status.${s}`)}
                  </StatusTag>
                ),
              },
              {
                title: t("import_shares.columns.rows"),
                dataIndex: "row_count",
                width: 80,
              },
              {
                title: t("import_shares.columns.errors_count"),
                dataIndex: "error_count",
                width: 80,
              },
              {
                title: t("import_shares.columns.file"),
                dataIndex: "original_filename",
                render: (_: unknown, batch) => <OpenBatchButton batch={batch} onOpen={setActiveBatchId} />,
              },
              {
                title: t("import_shares.columns.created"),
                dataIndex: "created_at",
                render: (v: string) => formatDateTime(v),
              },
            ]}
          />
        </Spin>
      </Card>

      <ExplainerText title={t("common.info")} maxWidth="75%">
        <Flex vertical gap="1em">
          <div>
            <strong>{t("import_shares.explainer.apply_heading")}</strong>
            <div>{t("import_shares.explainer.apply_body")}</div>
          </div>

          <div>
            <strong>{t("import_shares.explainer.reimport_heading")}</strong>
            <div>{t("import_shares.explainer.reimport_body")}</div>
          </div>

          <div>
            <strong>{t("import_shares.explainer.csv_heading")}</strong>
            <div className="mt-4">
              {t("import_shares.explainer.csv_intro")}
            </div>
            <div className="mt-4">
              <strong>{t("import_shares.explainer.csv_required")}:</strong>{" "}
              <code>year</code>, <code>delivery_week</code>,{" "}
              <code>delivery_station_code</code>, <code>delivery_day_code</code>
              , <code>variation_code</code>, <code>quantity</code>
            </div>
            <div className="mt-4">
              <strong>{t("import_shares.explainer.csv_optional")}:</strong>{" "}
              <code>external_ref</code>, <code>note</code>
            </div>
            <div className="mt-8 font-medium">
              {t("import_shares.explainer.csv_example")}:
            </div>
            <pre className="import-shares__csv-example">
              {`year,delivery_week,delivery_station_code,delivery_day_code,variation_code,quantity
${selectedYear},${selectedWeek ?? 14},STN-001,WED,VEG-S,12
${selectedYear},${selectedWeek ?? 14},STN-001,WED,VEG-M,18
${selectedYear},${selectedWeek ?? 14},STN-002,THU,VEG-L,7`}
            </pre>
            <div>
              {t("import_shares.explainer.csv_codes_hint")}
              {/* A real <button> (not an href-less <a>) so it's keyboard-
                  activable; type="link" + zero padding keeps it inline in text. */}
              <Button
                type="link"
                onClick={() => setMappingsOpen(true)}
                className="import-shares__codes-link"
              >
                {t("import_shares.explainer.csv_codes_link")}
              </Button>
              {t("import_shares.explainer.csv_codes_hint_end")}
            </div>
          </div>
        </Flex>
      </ExplainerText>

      <ExternalCodeMappingsModal
        open={mappingsOpen}
        onClose={() => setMappingsOpen(false)}
      />
    </div>
  );
}
