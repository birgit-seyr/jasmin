import { Alert, Button, Drawer, Progress, Space, Tag, Typography } from "antd";
import type { FC, ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { useJob, type BackgroundJob } from "@hooks/useJob";
import { LoadingIcon } from "@shared/icons";
import ReadOnlyReportTable from "@shared/tables/ReadOnlyReportTable";
import { messageForErrorCode } from "@shared/utils/apiError";
import LoadingState from "./LoadingState";
import StatusTag from "./StatusTag";

const { Title, Paragraph, Text } = Typography;

interface PerItemResult {
  success: boolean;
  reseller_id?: string;
  reseller_name?: string;
  order_id?: string;
  order_number?: string | null;
  invoice_id?: string;
  invoice_number?: string;
  document_number?: string;
  already_sent?: boolean;
  error?: string;
  /** Names a known reason, so it can be shown in the reader's language. */
  error_code?: string;
}

interface JobResult {
  total_processed?: number;
  successful?: number;
  failed?: number;
  results?: PerItemResult[];
  errors?: PerItemResult[];
}

/** Every per-item row of a finished job. The per-order jobs (invoice
 * reminders, invoices and delivery notes by email) and the payment receipts
 * report their failures in a separate ``errors`` list; the offers job keeps
 * them in ``results``. */
const perItemRows = (result: JobResult): PerItemResult[] => [
  ...(result.results ?? []),
  ...(result.errors ?? []),
];

interface ProgressShape {
  processed?: number;
  successful?: number;
  failed?: number;
  total?: number;
}

/** The numbers of the counter line: the progress a job reports along the way,
 * else those of its result. */
const countersOf = (progress: ProgressShape, result: JobResult) => ({
  processed: progress.processed ?? result.successful ?? 0,
  total: progress.total ?? result.total_processed ?? 0,
  successful: progress.successful ?? result.successful ?? 0,
  failed: progress.failed ?? result.failed ?? 0,
});

/** What the drawer shows of a job. */
export type FollowedJob = Pick<
  BackgroundJob,
  "status" | "progress" | "result" | "error"
> &
  Partial<Pick<BackgroundJob, "error_code" | "error_details">>;

/** A failed job's reason, in the reader's language where its code has one,
 * else in the server's own text. */
function JobFailure({ job }: { job: FollowedJob }) {
  const { t } = useTranslation();
  if (job.status !== "failed") return null;
  const details =
    job.error_details && typeof job.error_details === "object"
      ? (job.error_details as Record<string, unknown>)
      : undefined;
  const reason =
    (job.error_code && messageForErrorCode(job.error_code, details)) || job.error;
  if (!reason) return null;
  return (
    <Alert type="error" showIcon title={t("job_progress.failed")} description={reason} />
  );
}

interface JobProgressDrawerProps {
  /** Job to poll. ``null`` without a ``job`` → drawer is closed. */
  jobId: string | null;
  /** Work the page itself carries on, request by request, shown instead of a
   * polled job. It ends with the drawer, which says so while it runs. */
  job?: FollowedJob | null;
  /** Optional explicit close trigger; falls back to the drawer's own X. */
  onClose: () => void;
  /**
   * Overrides the drawer title. Defaults to the job kind translated
   * via ``job_progress.kind.<kind>`` (e.g.
   * ``job_progress.kind.offer.bulk_send``).
   */
  title?: ReactNode;
}

/**
 * Generic polling drawer for any ``BackgroundJob``. Shows a progress
 * bar in flight and a per-item result table once there are results: a
 * worker writes them when it is done, a ``job`` of the page's own brings
 * them along as it goes.
 *
 * Designed to be kind-agnostic — the drawer reads ``result.results`` and
 * ``result.errors`` and renders a small set of columns it knows how to format
 * (reseller name, document or order number, success / error). When a new kind
 * lands and needs different columns, extend the table render block
 * in this file rather than forking the drawer.
 */
export const JobProgressDrawer: FC<JobProgressDrawerProps> = ({
  jobId,
  job: ownJob,
  onClose,
  title,
}) => {
  const { t } = useTranslation();
  const { data: polledJob, isLoading } = useJob(jobId);
  const job = ownJob ?? polledJob;
  // Closing ends such a send, so only the X closes it, not a stray click.
  const pageIsSending = ownJob?.status === "running";

  const progress: ProgressShape = (job?.progress ?? {}) as ProgressShape;
  const result = (job?.result ?? {}) as JobResult;
  const rows = perItemRows(result);

  const percent =
    progress.total && progress.total > 0
      ? Math.round(((progress.processed ?? 0) / progress.total) * 100)
      : job?.status === "done"
        ? 100
        : 0;

  const statusTag = (() => {
    if (!job) return null;
    if (job.status === "queued")
      return <StatusTag state="pending">{t("job_progress.queued")}</StatusTag>;
    // Running: the pending look with a spinner, since the job moves while
    // the drawer is open.
    if (job.status === "running")
      return (
        <Tag
          color="processing"
          icon={<LoadingIcon className="app-icon--spin" />}
        >
          {t("job_progress.running")}
        </Tag>
      );
    if (job.status === "done")
      return <StatusTag state="success">{t("job_progress.done")}</StatusTag>;
    return <StatusTag state="failed">{t("job_progress.failed")}</StatusTag>;
  })();

  return (
    <Drawer
      open={!!jobId || !!ownJob}
      onClose={onClose}
      mask={{ closable: !pageIsSending }}
      keyboard={!pageIsSending}
      size={640}
      destroyOnHidden
      title={
        <Space>
          {title ??
            t("job_progress.title")}
          {statusTag}
        </Space>
      }
      footer={
        job?.status === "done" || job?.status === "failed" ? (
          <Button onClick={onClose}>
            {t("common.close")}
          </Button>
        ) : null
      }
    >
      {isLoading || !job ? (
        <LoadingState />
      ) : (
        <Space orientation="vertical" size="medium" className="w-full">
          <Progress
            percent={percent}
            status={
              job.status === "failed"
                ? "exception"
                : job.status === "done"
                  ? "success"
                  : "active"
            }
          />

          <div role="status" aria-live="polite" aria-atomic="true">
            <Paragraph type="secondary" className="mb-0">
              {t("job_progress.counters", countersOf(progress, result))}
            </Paragraph>
          </div>

          {/* Assertive completion announcement: AntD's <Progress> and the
              failure <Alert> already carry live semantics, but the SUCCESS
              ("done") case and a failure WITHOUT job.error have none. A
              visually-hidden assertive region fills both gaps. */}
          {(job.status === "done" || job.status === "failed") && (
            <span className="sr-only" role="alert">
              {job.status === "done"
                ? t("job_progress.announce_done")
                : t("job_progress.announce_failed")}
            </span>
          )}

          {pageIsSending && (
            <Alert
              type="info"
              showIcon
              title={t("job_progress.keep_open")}
            />
          )}

          <JobFailure job={job} />

          {rows.length > 0 && (
            <>
              <Title level={5} className="mb-0">
                {t("job_progress.per_item_results")}
              </Title>
              <ReadOnlyReportTable<PerItemResult>
                rowKey={(row) =>
                  row.reseller_id ?? row.order_id ?? row.invoice_id ?? ""
                }
                pagination={false}
                dataSource={rows}
                columns={[
                  {
                    title: t("job_progress.col_target"),
                    render: (_v, row) =>
                      row.reseller_name ??
                      row.invoice_number ??
                      row.document_number ??
                      row.order_number ??
                      row.order_id ??
                      "—",
                  },
                  {
                    title: t("job_progress.col_outcome"),
                    width: 140,
                    render: (_v, row) => {
                      if (row.already_sent) {
                        return (
                          <StatusTag state="neutral">
                            {t("job_progress.already_sent")}
                          </StatusTag>
                        );
                      }
                      if (row.success) {
                        return (
                          <StatusTag state="success">
                            {t("job_progress.success")}
                          </StatusTag>
                        );
                      }
                      return (
                        <StatusTag state="failed">
                          {t("job_progress.failure")}
                        </StatusTag>
                      );
                    },
                  },
                  {
                    title: t("job_progress.col_detail"),
                    render: (_v, row) =>
                      row.error ? (
                        <Text type="danger">
                          {row.error_code
                            ? t(`job_progress.reasons.${row.error_code}`, {
                                // A backend newer than this tab may know more.
                                defaultValue: row.error,
                              })
                            : row.error}
                        </Text>
                      ) : null,
                  },
                ]}
              />
            </>
          )}
        </Space>
      )}
    </Drawer>
  );
};
