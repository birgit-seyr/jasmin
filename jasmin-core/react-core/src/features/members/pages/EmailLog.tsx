import { Input, Select } from "antd";
import { ReadOnlyReportTable } from "@shared/tables";
import { ExplainerText, PageHeader } from "@shared/ui";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import type {
  EmailLog,
  NotificationsEmailLogsListParams,
  NotificationsEmailLogsListStatus,
} from "@shared/api/generated/models";
import {
  useNotificationsEmailLogsList,
  useNotificationsEmailLogsPurposes,
} from "@shared/api/generated/notifications/notifications";
import { useEmailLogColumns } from "../hooks/columns/useEmailLogColumns";
import { useEmailPurposeLabel } from "../hooks/useEmailPurposeLabel";

// The API closes this set: typing the list against the generated enum keeps a
// status the server no longer accepts from lingering in the filter.
const ALL_STATUSES: readonly NotificationsEmailLogsListStatus[] = [
  "pending",
  "sent",
  "failed",
  "suppressed",
  "rate_limited",
] as const;

export default function EmailLog() {
  const { t } = useTranslation();
  const purposeLabel = useEmailPurposeLabel();

  const [recipientFilter, setRecipientFilter] = useState("");
  const [purposeFilter, setPurposeFilter] = useState<string | undefined>(
    undefined,
  );
  const [statusFilter, setStatusFilter] = useState<
    NotificationsEmailLogsListStatus | undefined
  >(undefined);

  const params = useMemo<NotificationsEmailLogsListParams>(() => {
    const p: NotificationsEmailLogsListParams = {};
    if (recipientFilter.trim()) p.recipient = recipientFilter.trim();
    if (purposeFilter) p.purpose = purposeFilter;
    if (statusFilter) p.status = statusFilter;
    return p;
  }, [recipientFilter, purposeFilter, statusFilter]);

  // ``isFetching`` (not ``isLoading``): filter changes alter the query key,
  // and with the global ``staleTime: 0`` a revisited filter combination is
  // cached (``isLoading === false``) — only ``isFetching`` shows the spinner
  // while the refetch runs, instead of silently displaying stale rows.
  const { data, isFetching, isError, refetch } =
    useNotificationsEmailLogsList(params);

  const rows = useMemo<EmailLog[]>(
    () => (Array.isArray(data) ? data : []),
    [data],
  );

  // The purposes the log holds: most sends log their template slug, some a
  // purpose of their own (``invoice:reseller``, ``test:smtp``, …).
  const { data: loggedPurposes } = useNotificationsEmailLogsPurposes();
  const purposeOptions = useMemo(
    () =>
      (loggedPurposes?.purposes ?? [])
        .map((purpose) => ({ value: purpose, label: purposeLabel(purpose) }))
        .sort((a, b) => a.label.localeCompare(b.label)),
    [loggedPurposes, purposeLabel],
  );

  const columns = useEmailLogColumns<EmailLog>({ showRecipient: true });

  return (
    <div>
      <PageHeader title={t("members.title_email_log")} />
      <div className="filter-bar mb-2em">
        <Input
          placeholder={t("email_matrix.recipient")}
          aria-label={t("email_matrix.recipient")}
          value={recipientFilter}
          onChange={(e) => setRecipientFilter(e.target.value)}
          allowClear
          className="email-log-recipient-filter"
        />
        <Select
          placeholder={t("email_matrix.purpose")}
          aria-label={t("email_matrix.purpose")}
          value={purposeFilter}
          onChange={setPurposeFilter}
          allowClear
          className="email-log-purpose-filter"
          options={purposeOptions}
        />
        <Select
          placeholder={t("email_matrix.status_col")}
          aria-label={t("email_matrix.status_col")}
          value={statusFilter}
          onChange={setStatusFilter}
          allowClear
          className="email-log-status-filter"
          options={ALL_STATUSES.map((s) => ({
            value: s,
            label: t(`email_matrix.status.${s}`),
          }))}
        />
      </div>

      <ReadOnlyReportTable<EmailLog>
        columns={columns}
        dataSource={rows}
        rowKey="id"
        loading={isFetching}
        loadError={isError}
        onRetry={() => void refetch()}
        pagination={{ pageSize: 50, showSizeChanger: true }}
        emptyText={t("members.no_emails_sent")}
      />

      <ExplainerText>
        {t("explainers.email_log")}
      </ExplainerText>
    </div>
  );
}
