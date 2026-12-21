import OpenShareArticleButton from "@features/commissioning/components/OpenShareArticleButton";
import { useAmountUnitSizeColumns } from "@features/commissioning/hooks";
import {
  ShareArticleSelector,
  StorageSelector,
} from "@features/commissioning/selectors";
import {
  useDateFormat,
  useDateRangePresets,
  useNumberFormat,
  useTenant,
  useWashingCleaningVisibility,
} from "@hooks/index";
import {
  useCommissioningStorageLoggingList,
  useCommissioningTheoreticalCleanAmountsList,
  useCommissioningTheoreticalHarvestsList,
  useCommissioningTheoreticalPurchaseAmountsList,
  useCommissioningTheoreticalWashAmountsList,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningStorageLoggingListParams,
  StorageLoggingEntry,
  TheoreticalCleanAmount,
  TheoreticalHarvest,
  TheoreticalPurchase,
  TheoreticalWashAmount,
} from "@shared/api/generated/models";
import { YearSelector } from "@shared/selectors";
import { ExplainerText, PageHeader } from "@shared/ui";
import { ReadOnlyReportTable } from "@shared/tables";
import type { TablePaginationConfig } from "antd";
import { DatePicker, Divider, Switch, Tag } from "antd";
import type { TableColumnsType } from "antd";
import dayjs from "dayjs";
import { dateForWeekDayNumber, toApiDate } from "@shared/utils";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

const { RangePicker } = DatePicker;

/** One row of the internal-workflow table — whichever theoretical model the
 *  selected source tab queried. */
type WorkflowEntry =
  | TheoreticalHarvest
  | TheoreticalCleanAmount
  | TheoreticalWashAmount
  | TheoreticalPurchase;

// Every kind of theoretical amount the workflow view can list.
const WORKFLOW_SOURCES = [
  { value: "HARVEST", label: "HARVEST", color: "green" },
  { value: "CLEAN", label: "CLEAN", color: "magenta" },
  { value: "WASH", label: "WASH", color: "purple" },
  { value: "PURCHASE", label: "PURCHASE", color: "cyan" },
];

const renderArticle = (name: string, row: { share_article: string }) => (
  <>
    {name}
    <OpenShareArticleButton shareArticleId={row.share_article} />
  </>
);

export default function LoggingStorage() {
  // Storage Logging State
  const [selectedStorage, setSelectedStorage] = useState<string | null>(null);
  const [selectedShareArticle, setSelectedShareArticle] = useState<
    string | null
  >(null);
  const [dateRange, setDateRange] = useState<[dayjs.Dayjs, dayjs.Dayjs] | null>(
    null,
  );

  // Workflow State
  const [selectedYear, setSelectedYear] = useState(() => dayjs().year());
  const [selectedWorkflowShareArticle, setSelectedWorkflowShareArticle] =
    useState<string | null>(null);
  const [selectedSource, setSelectedSource] = useState("HARVEST");
  const shownWorkDays = useWashingCleaningVisibility();
  // A farm that buys nothing in has no purchases in its stores.
  const hasPurchases = useTenant().getSetting("has_purchases", true) !== false;

  // Hide rows with amount = 0 (default on). One toggle per table — independent.
  const [hideInactiveStorage, setHideInactiveStorage] = useState(true);
  const [hideInactiveWorkflow, setHideInactiveWorkflow] = useState(true);

  const { t } = useTranslation();
  const { dateFormat, formatDate } = useDateFormat();
  const { format } = useNumberFormat();
  const presets = useDateRangePresets();

  const { amountUnitSizeColumns } = useAmountUnitSizeColumns({
    showAmount: false,
    overrides: {
      unit: { width: "5em", align: "center", fixed: false },
      size: { width: "5em", align: "center", fixed: false },
    },
  });

  // Storage Logging via RQ
  const storageLoggingParams: CommissioningStorageLoggingListParams = useMemo(
    () => ({
      storage: selectedStorage ?? "",
      ...(dateRange && {
        start_date: toApiDate(dateRange[0])!,
        end_date: toApiDate(dateRange[1])!,
      }),
      ...(selectedShareArticle && {
        share_article: selectedShareArticle,
      }),
    }),
    [selectedStorage, dateRange, selectedShareArticle],
  );

  const { data: rawData, isLoading: loading } =
    useCommissioningStorageLoggingList(storageLoggingParams, {
      query: { enabled: !!selectedStorage },
    });
  const data = useMemo(() => {
    const rows: StorageLoggingEntry[] = rawData ?? [];
    if (!hideInactiveStorage) return rows;
    return rows.filter((r) => r.amount !== 0);
  }, [rawData, hideInactiveStorage]);

  // Workflow via RQ
  const workflowParams = useMemo(
    () => ({
      year: selectedYear,
      ...(selectedWorkflowShareArticle && {
        share_article: selectedWorkflowShareArticle,
      }),
    }),
    [selectedYear, selectedWorkflowShareArticle],
  );

  const { data: harvestData, isLoading: harvestLoading } =
    useCommissioningTheoreticalHarvestsList(workflowParams, {
      query: { enabled: selectedSource === "HARVEST" },
    });
  const { data: cleanData, isLoading: cleanLoading } =
    useCommissioningTheoreticalCleanAmountsList(workflowParams, {
      query: { enabled: selectedSource === "CLEAN" },
    });
  const { data: washData, isLoading: washLoading } =
    useCommissioningTheoreticalWashAmountsList(workflowParams, {
      query: { enabled: selectedSource === "WASH" },
    });
  const { data: purchaseData, isLoading: purchaseLoading } =
    useCommissioningTheoreticalPurchaseAmountsList(workflowParams, {
      query: { enabled: selectedSource === "PURCHASE" },
    });

  // Directional casts at the orval boundary: these endpoints use optional
  // limit/offset pagination — without a ``limit`` param (as here) they return
  // a plain array, not the generated paginated envelope.
  const workflowData = useMemo(() => {
    let rows: WorkflowEntry[];
    switch (selectedSource) {
      case "HARVEST":
        rows = (harvestData ?? []) as unknown as TheoreticalHarvest[];
        break;
      case "CLEAN":
        rows = (cleanData ?? []) as unknown as TheoreticalCleanAmount[];
        break;
      case "WASH":
        rows = (washData ?? []) as unknown as TheoreticalWashAmount[];
        break;
      case "PURCHASE":
        rows = (purchaseData ?? []) as unknown as TheoreticalPurchase[];
        break;
      default:
        rows = [];
    }
    if (hideInactiveWorkflow) {
      rows = rows.filter((r) => {
        if (r.amount === null || r.amount === undefined) return true;
        return parseFloat(String(r.amount)) !== 0;
      });
    }
    return rows;
  }, [
    selectedSource,
    harvestData,
    cleanData,
    washData,
    purchaseData,
    hideInactiveWorkflow,
  ]);

  const workflowLoading =
    selectedSource === "HARVEST"
      ? harvestLoading
      : selectedSource === "CLEAN"
        ? cleanLoading
        : selectedSource === "WASH"
          ? washLoading
          : purchaseLoading;

  const getTypeColor = (type: string) => {
    switch (type) {
      case "INVENTORY":
        return "blue";
      case "HARVEST":
        return "green";
      case "PURCHASE":
        return "cyan";
      case "SHARECONTENT":
        return "red";
      case "ORDERCONTENT":
        return "orange";
      case "WASTE":
        return "volcano";
      case "WASH":
        return "purple";
      case "CLEAN":
        return "magenta";
      default:
        return "default";
    }
  };

  const getTypeLabel = (type: string) => {
    switch (type) {
      case "HARVEST":
        return t("common.harvest");
      case "PURCHASE":
        return t("common.purchase");
      case "SHARECONTENT":
        return t("common.share_content");
      case "ORDERCONTENT":
        return t("common.order_content");
      case "WASTE":
        return t("common.waste");
      case "WASH":
        return t("commissioning.washed");
      case "INVENTORY":
        return t("common.inventory");
      case "CLEAN":
        return t("commissioning.cleaned");
      default:
        return type;
    }
  };

  const getWorkflowSourceLabel = (source: string) => {
    switch (source) {
      case "HARVEST":
        return t("commissioning.theoretical_harvests");
      case "CLEAN":
        return t("commissioning.theoretical_clean_amounts");
      case "WASH":
        return t("commissioning.theoretical_wash_amounts");
      case "PURCHASE":
        return t("commissioning.theoretical_purchase_amounts");
      default:
        return source;
    }
  };

  const columns: TableColumnsType<StorageLoggingEntry> = [
    {
      title: t("commissioning.date"),
      dataIndex: "date",
      key: "date",
      width: "10em",
      render: (_: unknown, record: StorageLoggingEntry) =>
        formatDate(
          dateForWeekDayNumber(record.year, record.delivery_week, record.day_number),
        ),
      sorter: (a: StorageLoggingEntry, b: StorageLoggingEntry) =>
        dateForWeekDayNumber(a.year, a.delivery_week, a.day_number).unix() -
        dateForWeekDayNumber(b.year, b.delivery_week, b.day_number).unix(),
      defaultSortOrder: "descend",
    },
    {
      title: "",
      dataIndex: "type",
      key: "type",
      width: "9em",
      render: (type: string) => (
        <Tag color={getTypeColor(type)} className="logging-storage-type-tag">
          {getTypeLabel(type)}
        </Tag>
      ),
      filters: [
        { text: t("common.inventory"), value: "INVENTORY" },
        { text: t("common.harvest"), value: "HARVEST" },
        ...(hasPurchases ? [{ text: t("common.purchase"), value: "PURCHASE" }] : []),
        { text: t("common.share_content"), value: "SHARECONTENT" },
        { text: t("common.order_content"), value: "ORDERCONTENT" },
        { text: t("common.waste"), value: "WASTE" },
        { text: t("common.washing"), value: "WASH" },
        { text: t("commissioning.cleaned"), value: "CLEAN" },
      ],
      onFilter: (value, record) => record.type === value,
    },
    {
      title: t("commissioning.share_article"),
      dataIndex: "share_article_name",
      key: "share_article_name",
      width: "14em",
      render: renderArticle,
    },
    {
      title: t("commissioning.amount"),
      dataIndex: "amount",
      key: "amount",
      width: "7em",
      align: "right",
      render: (amount: number) => (
        <span className={amount < 0 ? "text-error" : "text-success"}>
          {amount > 0 ? "+" : ""}
          {format(amount, 2)}
        </span>
      ),
    },
    {
      title: t("commissioning.balance"),
      dataIndex: "running_balance",
      key: "running_balance",
      width: "8em",
      align: "right",
      render: (balance: number) => (
        <span className={balance < 0 ? "text-error" : undefined}>
          {format(balance, 2)}
        </span>
      ),
    },
    // EditableColumnConfig-based unit/size columns reused inside a plain AntD
    // table — structurally compatible cells, widened once at the spread.
    ...(amountUnitSizeColumns as unknown as TableColumnsType<StorageLoggingEntry>),
  ];

  const workflowColumns: TableColumnsType<WorkflowEntry> = [
    {
      title: t("commissioning.date"),
      dataIndex: "date",
      key: "date",
      width: "12em",
      render: (_: unknown, record: WorkflowEntry) => {
        const day = record.day_number != null ? record.day_number : 1;

        const date = dateForWeekDayNumber(record.year, record.delivery_week, day);

        return formatDate(date);
      },
      sorter: (a: WorkflowEntry, b: WorkflowEntry) => {
        const dayA = a.day_number != null ? a.day_number : 1;
        const dayB = b.day_number != null ? b.day_number : 1;
        const dateA = dateForWeekDayNumber(a.year, a.delivery_week, dayA);
        const dateB = dateForWeekDayNumber(b.year, b.delivery_week, dayB);
        return dateA.unix() - dateB.unix();
      },
      defaultSortOrder: "descend",
    },
    {
      title: "",
      dataIndex: "type",
      key: "type",
      width: "9em",
      render: (_: unknown, record: WorkflowEntry) => {
        // The theoretical models carry no ``type`` field — the tag is only
        // derivable from a linked share/order content, or for a harvest from
        // its order flag, which it keeps once a past day's line is deleted.
        // Rows without either get no tag.
        const type = record.share_content
          ? "SHARECONTENT"
          : record.order_content || ("for_order_content" in record && record.for_order_content)
            ? "ORDERCONTENT"
            : null;
        if (!type) return null;
        return (
          <Tag color={getTypeColor(type)} className="logging-storage-type-tag">
            {getTypeLabel(type)}
          </Tag>
        );
      },
    },
    {
      title: t("commissioning.share_article"),
      dataIndex: "share_article_name",
      key: "share_article_name",
      width: "14em",
      render: renderArticle,
    },
    {
      title: t("commissioning.amount"),
      dataIndex: "amount",
      key: "amount",
      width: "7em",
      align: "right",
      // ``amount`` is a DecimalField — a decimal string on the wire.
      render: (amount: string | null | undefined) => {
        if (amount === null || amount === undefined) return "-";
        return format(parseFloat(amount), 2);
      },
    },
    // EditableColumnConfig-based unit/size columns reused inside a plain AntD
    // table — structurally compatible cells, widened once at the spread.
    ...(amountUnitSizeColumns as unknown as TableColumnsType<WorkflowEntry>),
  ];

  const sourceOptions = WORKFLOW_SOURCES.filter(
    ({ value }) =>
      (shownWorkDays.showsCleaning || value !== "CLEAN") &&
      (shownWorkDays.showsWashing || value !== "WASH") &&
      (hasPurchases || value !== "PURCHASE"),
  );

  const [pageSize, setPageSize] = useState(10);
  const paginationConfig: TablePaginationConfig = {
    pageSize: pageSize,
    showSizeChanger: true,
    pageSizeOptions: ["10", "20", "50", "100", "500"],
    onChange: (_page: number, newPageSize: number) => {
      setPageSize(newPageSize);
    },
    locale: { items_per_page: t("table.items_per_page") },
    placement: ["topEnd", "bottomEnd"],
  };

  const [workflowPageSize, setWorkflowPageSize] = useState(10);
  const workflowPaginationConfig: TablePaginationConfig = {
    pageSize: workflowPageSize,
    showSizeChanger: true,
    pageSizeOptions: ["10", "20", "50", "100", "500"],
    onChange: (_page: number, newPageSize: number) => {
      setWorkflowPageSize(newPageSize);
    },
    locale: { items_per_page: t("table.items_per_page") },
    placement: ["topEnd", "bottomEnd"],
  };

  return (
    <div>
      <PageHeader
        title={t("commissioning.storage_logging")}
        subtitle={t("commissioning.storage_logging_explanation")}
      />

      <div className="logging-storage-filters">
        <StorageSelector
          selectedStorage={selectedStorage}
          setSelectedStorage={setSelectedStorage}
        />

        <ShareArticleSelector
          selectedShareArticle={selectedShareArticle}
          setSelectedShareArticle={setSelectedShareArticle}
          include_null_option={true}
        />
        <div className="logging-storage-date-row">
          <RangePicker
            value={dateRange}
            onChange={(dates) => {
              if (dates && dates[0] && dates[1]) {
                setDateRange([dates[0], dates[1]]);
              } else {
                setDateRange(null);
              }
            }}
            format={dateFormat}
            presets={presets}
            size="small"
            placeholder={[t("common.start_date"), t("common.end_date")]}
            className="logging-storage-range-picker"
          />
          <span className="logging-storage-hide-inactive">
            <Switch
              size="small"
              aria-label={t("commissioning.hide_inactive_rows")}
              checked={hideInactiveStorage}
              onChange={setHideInactiveStorage}
            />
            <span className="logging-storage-hide-inactive__label">
              {t("commissioning.hide_inactive_rows")}
            </span>
          </span>
        </div>
      </div>

      {selectedStorage && (
        <div>
          <ReadOnlyReportTable
            columns={columns}
            dataSource={data}
            pagination={paginationConfig}
            loading={loading}
            rowKey="id"
            className="w-max custom-jasmin-table"
          />
        </div>
      )}

      <Divider className="logging-storage-divider" />

      <h2>{t("commissioning.internal_workflow")}</h2>
      <p className="page-subtitle">{t("commissioning.workflow_explanation")}</p>

      <div className="mb-1em">
        <YearSelector
          selectedYear={selectedYear}
          setSelectedYear={setSelectedYear}
        />

        <ShareArticleSelector
          selectedShareArticle={selectedWorkflowShareArticle}
          setSelectedShareArticle={setSelectedWorkflowShareArticle}
          include_null_option={true}
          preserveSelection={true}
        />
      </div>

      <div className="mb-1em">
        {sourceOptions.map((option) => (
          <Tag
            key={option.value}
            color={selectedSource === option.value ? option.color : "default"}
            // AntD Tag is a plain span; make the source filter keyboard/SR
            // operable. aria-pressed conveys the active selection (otherwise
            // colour-only).
            role="button"
            tabIndex={0}
            aria-pressed={selectedSource === option.value}
            className="logging-storage-source-tag"
            onClick={() => setSelectedSource(option.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                setSelectedSource(option.value);
              }
            }}
          >
            {getWorkflowSourceLabel(option.value)}
          </Tag>
        ))}
        <span className="logging-storage-hide-inactive">
          <Switch
            size="small"
            aria-label={t("commissioning.hide_inactive_rows")}
            checked={hideInactiveWorkflow}
            onChange={setHideInactiveWorkflow}
          />
          <span className="logging-storage-hide-inactive__label">
            {t("commissioning.hide_inactive_rows")}
          </span>
        </span>
      </div>

      <div>
        <ReadOnlyReportTable
          columns={workflowColumns}
          dataSource={workflowData}
          pagination={workflowPaginationConfig}
          loading={workflowLoading}
          rowKey="id"
          className="w-max custom-jasmin-table"
        />
      </div>

      <ExplainerText title={t("common.info")}>
        {t("explainers.logging_storage")}
      </ExplainerText>
    </div>
  );
}
