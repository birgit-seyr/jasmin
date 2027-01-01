import { useQueryClient } from "@tanstack/react-query";
import { Button, Space, Tag, Typography } from "antd";
import { ApproveIcon, RejectIcon } from "@shared/icons";
import { ReadOnlyReportTable } from "@shared/tables";
import { StatusTag, ToolTipIcon } from "@shared/ui";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  getGdprAdminDecidedDeletionsListQueryKey,
  getGdprAdminPendingDeletionsRetrieveQueryKey,
  useGdprAdminApproveDeletionCreate,
  useGdprAdminPendingDeletionsRetrieve,
} from "@shared/api/generated/gdpr/gdpr";
import type {
  AdminPendingDeletion,
  RetentionBlocker,
} from "@shared/api/generated/models";
import { useDateFormat, useTimeFormat } from "@hooks/index";
import { notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import { todayApiDate } from "@shared/utils/apiDate";

import ApproveDeletionModal from "../modals/ApproveDeletionModal";
import { retentionBlockerText } from "../utils/retentionBlockers";

const { Paragraph } = Typography;

interface PendingDeletionsTableProps {
  /** Opens the parent's reject-with-reason modal for the given row. */
  onRejectRequested: (row: AdminPendingDeletion) => void;
}

/**
 * The office's inbox of GDPR deletion requests in ``PENDING_ADMIN``.
 *
 * Owns its own query + approve mutation; Approve opens a modal showing what
 * the erasure would delete before it runs. The reject flow is parent-
 * driven because the reject reason modal is shared with potentially
 * other entry points later — this table just bubbles "user clicked
 * Ablehnen on this row" upward.
 */
export default function PendingDeletionsTable({
  onRejectRequested,
}: PendingDeletionsTableProps) {
  const { t } = useTranslation();
  const { formatDate } = useDateFormat();
  const { formatDateTime } = useTimeFormat();
  const queryClient = useQueryClient();

  const { data, isFetching, isError, refetch } =
    useGdprAdminPendingDeletionsRetrieve();
  const pending: AdminPendingDeletion[] = data?.pending ?? [];
  const [approveTarget, setApproveTarget] =
    useState<AdminPendingDeletion | null>(null);

  const { mutate: approveMutate, isPending: approving } =
    useGdprAdminApproveDeletionCreate({
      mutation: {
        meta: { silent: true },
        onSuccess: () => {
          notify.success(t("gdpr.approved"));
          setApproveTarget(null);
          // Both lists are now stale: the approved row leaves pending
          // and shows up in decided.
          void queryClient.invalidateQueries({
            queryKey: getGdprAdminPendingDeletionsRetrieveQueryKey(),
          });
          void queryClient.invalidateQueries({
            queryKey: getGdprAdminDecidedDeletionsListQueryKey(),
          });
        },
        onError: (error) => {
          notify.error(getErrorMessage(error, t("common.action_failed")));
        },
      },
    });

  const columns = useMemo(
    () => [
      {
        title: t("gdpr.subject"),
        dataIndex: "subject_label",
        key: "subject_label",
        render: (label: string, row: AdminPendingDeletion) => (
          <Space orientation="vertical" size={0}>
            <span>{label}</span>
            {row.channel !== "self_service" && (
              <Tag>
                {t("gdpr.filed_by_office", {
                  channel: t(`gdpr.channel.${row.channel}`),
                })}
              </Tag>
            )}
            {row.current_user_email &&
              row.current_user_email !== row.requested_email && (
                <StatusTag state="warning">
                  {t("gdpr.email_changed_since", {
                    email: row.current_user_email,
                  })}
                </StatusTag>
              )}
          </Space>
        ),
      },
      {
        title: t("gdpr.requested_at"),
        dataIndex: "requested_at",
        key: "requested_at",
        render: (val: string) => formatDateTime(val) ?? "—",
      },
      {
        title: t("gdpr.due_on"),
        dataIndex: "due_on",
        key: "due_on",
        render: (dueOn: string) => (
          <Space orientation="vertical" size={0}>
            <span>{formatDate(dueOn)}</span>
            {dueOn < todayApiDate() && (
              <StatusTag state="failed">{t("gdpr.overdue")}</StatusTag>
            )}
          </Space>
        ),
      },
      {
        title: t("gdpr.email_confirmed_at"),
        dataIndex: "email_confirmed_at",
        key: "email_confirmed_at",
        render: (val: string | null) =>
          val ? (formatDateTime(val) ?? "—") : "—",
      },
      {
        title: t("gdpr.blockers"),
        dataIndex: "blocker_codes",
        key: "blockers",
        render: (blockers: RetentionBlocker[]) => {
          return blockers.length === 0 ? (
            <StatusTag state="success">{t("gdpr.ready")}</StatusTag>
          ) : (
            <Space orientation="vertical" size={2}>
              {blockers.map((blocker) => (
                <StatusTag
                  key={blocker.code}
                  state="warning"
                  className="deletion-blocker-tag"
                >
                  {retentionBlockerText(t, blocker)}
                </StatusTag>
              ))}
            </Space>
          );
        },
      },
      {
        title: "",
        key: "actions",
        align: "right" as const,
        render: (_: unknown, row: AdminPendingDeletion) => {
          const blocked = row.blocker_codes.length > 0;
          return (
            <Space>
              <span>
                <Button
                  type="primary"
                  icon={<ApproveIcon />}
                  disabled={blocked}
                  onClick={() => setApproveTarget(row)}
                  aria-describedby={
                    blocked ? `approve-blocked-${row.id}` : undefined
                  }
                >
                  {t("gdpr.approve")}
                </Button>
                {blocked && (
                  <>
                    <span id={`approve-blocked-${row.id}`} className="sr-only">
                      {t("gdpr.approve_blocked_tooltip")}
                    </span>
                    <ToolTipIcon title={t("gdpr.approve_blocked_tooltip")} />
                  </>
                )}
              </span>
              <Button
                danger
                icon={<RejectIcon />}
                onClick={() => onRejectRequested(row)}
              >
                {t("gdpr.reject")}
              </Button>
            </Space>
          );
        },
      },
    ],
    [t, formatDate, formatDateTime, onRejectRequested],
  );

  return (
    <div>
      <div className="flex-between deletions-table-header">
        <h3>
          <Space>
            {t("gdpr.pending_deletions")}
            {pending.length > 0 && <Tag color="orange">{pending.length}</Tag>}
          </Space>
        </h3>
      </div>
      <Paragraph type="secondary">
        {t("gdpr.pending_deletions_description")}
      </Paragraph>

      <ReadOnlyReportTable<AdminPendingDeletion>
        columns={columns}
        dataSource={pending}
        rowKey="id"
        pagination={false}
        loading={isFetching}
        loadError={isError}
        onRetry={() => void refetch()}
        emptyText={t("gdpr.no_pending")}
      />

      <ApproveDeletionModal
        request={approveTarget}
        approving={approving}
        onApprove={(row) => approveMutate({ requestId: row.id })}
        onCancel={() => setApproveTarget(null)}
      />
    </div>
  );
}
