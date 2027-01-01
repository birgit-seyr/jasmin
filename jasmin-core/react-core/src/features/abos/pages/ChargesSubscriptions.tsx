import { useQueryClient } from "@tanstack/react-query";
import { Button, Pagination, Popconfirm, Space } from "antd";
import { ReadOnlyReportTable } from "@shared/tables";
import dayjs from "dayjs";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  getPaymentsChargeSchedulesListQueryKey,
  paymentsChargeSchedulesRegenerateCreate,
  usePaymentsChargeSchedulesList,
} from "@shared/api/generated/payments-—-charge-schedule/payments-—-charge-schedule";
import type {
  ChargeSchedule,
  PaymentsChargeSchedulesListParams,
} from "@shared/api/generated/models";
import { MemberSelector, MonthSelector, YearSelector } from "@shared/selectors";
import { ExplainerText, PageHeader, StatusTag, ToolTipIcon } from "@shared/ui";
import type { StatusTagState } from "@shared/ui";
import OpenMemberButton from "@features/members/components/OpenMemberButton";
import { useCurrency, useDateFormat, useVariationLabel } from "@hooks/index";
import { notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";

const CHARGE_TAG_STATE: Record<string, StatusTagState> = {
  PLANNED: "neutral",
  ISSUED: "pending",
  PAID: "success",
  PARTIAL: "warning",
  FAILED: "failed",
  WAIVED: "cancelled",
};

// Display / summary order (logical lifecycle), not alphabetical.
const CHARGE_STATUS_ORDER = Object.keys(CHARGE_TAG_STATE);

interface MemberGroup {
  memberId: string;
  memberLabel: string;
  rows: ChargeSchedule[];
  total: number;
}

interface DisplayRowBase {
  key: string;
  memberLabel?: string;
  memberRowSpan?: number;
  subtotal?: number;
  rowCount?: number;
}

// A charge row always carries its charge; a subtotal row has none.
type DisplayRow =
  | (DisplayRowBase & { type: "charge"; charge: ChargeSchedule })
  | (DisplayRowBase & { type: "subtotal"; charge?: undefined });

export default function ChargesSubscriptions() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { formatDate } = useDateFormat();
  const { formatCurrency, currencySymbol } = useCurrency();
  const variationLabel = useVariationLabel();

  const [selectedMember, setSelectedMember] = useState<string | null>(null);
  const [selectedYear, setSelectedYear] = useState<number>(dayjs().year());
  const [selectedMonth, setSelectedMonth] = useState<number | "all">(
    dayjs().month() + 1,
  );
  const [selectedStatus, setSelectedStatus] = useState<string | null>(null);
  const [regenerating, setRegenerating] = useState(false);
  // Paged by member, not by row, so a page never cuts a member's charges off
  // from their name cell and subtotal.
  const [page, setPage] = useState(1);
  const [membersPerPage, setMembersPerPage] = useState(50);
  const filterKey = JSON.stringify([
    selectedYear,
    selectedMonth,
    selectedMember,
    selectedStatus,
  ]);
  const [pagedFilterKey, setPagedFilterKey] = useState(filterKey);
  if (filterKey !== pagedFilterKey) {
    setPagedFilterKey(filterKey);
    setPage(1);
  }

  // Status is filtered CLIENT-side (see ``filteredRows``) — NOT sent to the API —
  // so a single load carries every status and the per-status totals below stay
  // visible all at once instead of collapsing to the one the server filtered to.
  const params = useMemo<PaymentsChargeSchedulesListParams>(() => {
    const p: PaymentsChargeSchedulesListParams = { year: selectedYear };
    if (selectedMonth !== "all") p.month = selectedMonth;
    if (selectedMember) p.member = selectedMember;
    return p;
  }, [selectedYear, selectedMonth, selectedMember]);

  // Filter-driven table — use isFetching (not isLoading) so revisiting a
  // previously-loaded year/month (cached, staleTime:0) still shows the spinner
  // while it refetches.
  const { data, isFetching, isError, refetch } =
    usePaymentsChargeSchedulesList(params);
  const rows = useMemo<ChargeSchedule[]>(() => data ?? [], [data]);

  // Per-status totals (amount + count) across the whole loaded set.
  const statusTotals = useMemo(() => {
    const map = new Map<string, { total: number; count: number }>();
    for (const r of rows) {
      const status = r.status ?? "?";
      const statusTotal = map.get(status) ?? { total: 0, count: 0 };
      statusTotal.total += Number.parseFloat(r.expected_amount);
      statusTotal.count += 1;
      map.set(status, statusTotal);
    }
    return [...map.entries()].sort(
      (a, b) =>
        CHARGE_STATUS_ORDER.indexOf(a[0]) - CHARGE_STATUS_ORDER.indexOf(b[0]),
    );
  }, [rows]);

  const filteredRows = useMemo(
    () =>
      selectedStatus ? rows.filter((r) => r.status === selectedStatus) : rows,
    [rows, selectedStatus],
  );

  // Group by member; within a group sort by due_date.
  const grouped: MemberGroup[] = useMemo(() => {
    const map = new Map<string, MemberGroup>();
    for (const r of filteredRows) {
      const key = r.member;
      const memberNumberPrefix = r.member_number
        ? `#${r.member_number} `
        : "";
      const label = r.member_name
        ? `${memberNumberPrefix}${r.member_name}`
        : key;
      if (!map.has(key)) {
        map.set(key, {
          memberId: key,
          memberLabel: label,
          rows: [],
          total: 0,
        });
      }
      const g = map.get(key)!;
      g.rows.push(r);
      g.total += Number.parseFloat(r.expected_amount);
    }
    for (const g of map.values()) {
      g.rows.sort((a, b) => a.due_date.localeCompare(b.due_date));
    }
    return [...map.values()].sort((a, b) =>
      a.memberLabel.localeCompare(b.memberLabel),
    );
  }, [filteredRows]);

  const pageCount = Math.max(1, Math.ceil(grouped.length / membersPerPage));
  const currentPage = Math.min(page, pageCount);

  // Flatten the page's groups → list of charge rows + a subtotal row per group.
  // The first charge of each block carries memberRowSpan so AntD merges
  // the member-name cell visually, over the subtotal row too.
  const displayRows: DisplayRow[] = useMemo(() => {
    const out: DisplayRow[] = [];
    const pageGroups = grouped.slice(
      (currentPage - 1) * membersPerPage,
      currentPage * membersPerPage,
    );
    for (const g of pageGroups) {
      g.rows.forEach((charge, idx) => {
        out.push({
          key: charge.id ?? `${g.memberId}-${idx}`,
          type: "charge",
          charge,
          memberLabel: idx === 0 ? g.memberLabel : "",
          memberRowSpan: idx === 0 ? g.rows.length + 1 : 0, // +1 for subtotal
        });
      });
      out.push({
        key: `subtotal-${g.memberId}`,
        type: "subtotal",
        memberLabel: g.memberLabel,
        memberRowSpan: 0, // covered by the first charge's member cell
        subtotal: g.total,
        rowCount: g.rows.length,
      });
    }
    return out;
  }, [grouped, currentPage, membersPerPage]);

  const handleRegenerate = useCallback(async () => {
    setRegenerating(true);
    try {
      const res = await paymentsChargeSchedulesRegenerateCreate();
      const created = Object.values(res.details).reduce(
        (a: number, b) => a + Number(b),
        0,
      );
      notify.success(
        t("abos.charges_regenerated", {
          subscriptions: res.regenerated_subscriptions,
          rows: created,
        }),
      );
    } catch (error) {
      notify.error(getErrorMessage(error, t("abos.charges_regenerate_error")));
    } finally {
      setRegenerating(false);
      // After an error too: the subscriptions before it are re-planned.
      void queryClient.invalidateQueries({
        queryKey: getPaymentsChargeSchedulesListQueryKey(params),
      });
      void refetch();
    }
  }, [t, queryClient, params, refetch]);

  const columns = useMemo(
    () => [
      {
        title: t("abos.charges_col_member"),
        key: "memberLabel",
        width: "18em",
        onCell: (r: DisplayRow) => ({ rowSpan: r.memberRowSpan ?? 1 }),
        render: (_v: unknown, r: DisplayRow) =>
          r.memberLabel ? (
            <>
              <strong>{r.memberLabel}</strong>
              <OpenMemberButton memberId={r.charge?.member} />
            </>
          ) : null,
      },
      {
        title: t("abos.charges_col_subscription"),
        key: "subscription_label",
        className: "text-nowrap",
        onCell: (r: DisplayRow) =>
          r.type === "subtotal" ? { colSpan: 4 } : {},
        render: (_v: unknown, r: DisplayRow) => {
          if (r.type === "subtotal") {
            return (
              <span className="charges-subtotal-label">
                {t("abos.charges_subtotal_label", {
                  count: r.rowCount,
                })}
              </span>
            );
          }
          return variationLabel(r.charge.subscription_label);
        },
      },
      {
        title: t("abos.charges_col_period"),
        key: "period",
        onCell: (r: DisplayRow) =>
          r.type === "subtotal" ? { colSpan: 0 } : {},
        render: (_v: unknown, r: DisplayRow) =>
          r.charge
            ? `${formatDate(r.charge.period_start)} – ${formatDate(r.charge.period_end)}`
            : null,
      },
      {
        title: t("abos.charges_col_due_date"),
        key: "due_date",
        align: "center" as const,
        width: "8em",
        onCell: (r: DisplayRow) =>
          r.type === "subtotal" ? { colSpan: 0 } : {},
        render: (_v: unknown, r: DisplayRow) =>
          r.charge ? formatDate(r.charge.due_date) : null,
      },
      {
        title: t("abos.charges_col_status"),
        key: "status",
        align: "center" as const,
        width: "7em",
        onCell: (r: DisplayRow) =>
          r.type === "subtotal" ? { colSpan: 0 } : {},
        render: (_v: unknown, r: DisplayRow) =>
          r.charge?.status ? (
            <StatusTag
              state={CHARGE_TAG_STATE[r.charge.status] ?? "neutral"}
              // AntD Tag is a plain span; these props make the status filter
              // toggle operable by keyboard/SR. aria-pressed reflects the
              // active filter (otherwise signalled only visually).
              role="button"
              tabIndex={0}
              aria-pressed={selectedStatus === r.charge.status}
              className="charges-status-filter"
              onClick={(e) => {
                e.stopPropagation();
                setSelectedStatus((s) =>
                  s === r.charge?.status ? null : (r.charge?.status ?? null),
                );
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  setSelectedStatus((s) =>
                    s === r.charge?.status ? null : (r.charge?.status ?? null),
                  );
                }
              }}
            >
              {t(`abos.charge_status.${r.charge.status}`)}
            </StatusTag>
          ) : null,
      },
      {
        title: t("abos.charges_col_amount"),
        key: "expected_amount",
        align: "right" as const,
        width: "9em",
        render: (_v: unknown, r: DisplayRow) => {
          if (r.type === "subtotal") {
            return <strong>{formatCurrency(r.subtotal ?? 0)}</strong>;
          }
          return formatCurrency(Number.parseFloat(r.charge.expected_amount));
        },
      },
    ],
    // ``selectedStatus`` drives the row status-tag's aria-pressed state.
    [t, formatDate, formatCurrency, variationLabel, selectedStatus],
  );

  return (
    <div>
      <PageHeader title={t("abos.charges")} />

      <YearSelector
        selectedYear={selectedYear}
        setSelectedYear={setSelectedYear}
      />
      <MonthSelector
        selectedMonth={selectedMonth}
        setSelectedMonth={setSelectedMonth}
        selectedYear={selectedYear}
        include_all_option
      />
      <MemberSelector
        selectedMember={selectedMember}
        setSelectedMember={setSelectedMember}
        include_null_option
      />
      <div className="charges-regenerate">
        <Popconfirm
          title={t("abos.charges_regenerate_confirm")}
          onConfirm={handleRegenerate}
          okText={t("common.yes")}
          cancelText={t("common.no")}
        >
          <Button type="primary" loading={regenerating}>
            {t("abos.charges_regenerate")}
          </Button>
        </Popconfirm>
        <ToolTipIcon title={t("abos.charges_regenerate_tooltip")} />
      </div>

      {statusTotals.length > 0 && (
        <div className="charges-status-totals">
          <span className="charges-status-totals-label">
            {t("abos.charges_status_totals")}
          </span>
          <Space wrap>
            {statusTotals.map(([st, agg]) => (
              <StatusTag
                key={st}
                state={CHARGE_TAG_STATE[st] ?? "neutral"}
                // Keyboard/SR-operable filter chip; aria-pressed conveys the
                // active filter (otherwise only the bold font-weight does).
                role="button"
                tabIndex={0}
                aria-pressed={selectedStatus === st}
                className={
                  selectedStatus === st
                    ? "charges-status-filter charges-status-filter--active"
                    : "charges-status-filter"
                }
                onClick={() => setSelectedStatus((s) => (s === st ? null : st))}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setSelectedStatus((s) => (s === st ? null : st));
                  }
                }}
              >
                {t(`abos.charge_status.${st}`)}: {formatCurrency(agg.total)} (
                {agg.count})
              </StatusTag>
            ))}
          </Space>
        </div>
      )}

      <ReadOnlyReportTable<DisplayRow>
        rowKey="key"
        loading={isFetching}
        loadError={isError}
        onRetry={() => void refetch()}
        dataSource={displayRows}
        columns={columns}
        pagination={false}
        rowClassName={(r) =>
          r.type === "subtotal" ? "charges-subtotal-row" : ""
        }
      />
      <Pagination
        className="charges-pager"
        current={currentPage}
        pageSize={membersPerPage}
        total={grouped.length}
        showSizeChanger
        pageSizeOptions={[25, 50, 100, 200]}
        hideOnSinglePage
        showTotal={(total) => t("abos.charges_members_total", { count: total })}
        onChange={(nextPage, nextSize) => {
          setPage(nextSize === membersPerPage ? nextPage : 1);
          setMembersPerPage(nextSize);
        }}
      />

      <ExplainerText>
        {t("explainers.charges_overview", {
          currency: currencySymbol,
        })}
      </ExplainerText>
    </div>
  );
}
