import {
  useAmountUnitSizeColumns,
  useShareArticleColumn,
} from "@features/commissioning/hooks";
import { ShareArticleSelector } from "@features/commissioning/selectors";
import { useCommissioningDocumentationOverviewList } from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningDocumentationOverviewListParams,
  CommissioningDocumentationOverviewListSource,
  DocumentationAggregationItem,
} from "@shared/api/generated/models";
import { DaySelector, WeekSelector } from "@shared/selectors";
import { EditableTable, READ_ONLY_PERMISSION } from "@shared/tables";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { ExplainerText, PageHeader } from "@shared/ui";
import { Select } from "antd";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { useTenant, useYearWeekState } from "@hooks/index";

// The aggregation rows carry no server id (grouped by article/size/unit), so a
// stable synthetic key is minted per row for the table.
type DocumentationRow = DocumentationAggregationItem & TableRecord;

export default function DocumentationOverview() {
  const {
    selectedYear,
    setSelectedYear,
    selectedWeek,
    setSelectedWeek,
    currentWeek,
  } = useYearWeekState({ allWeeks: true });
  const [selectedDay, setSelectedDay] = useState<number | null>(null);
  const [selectedShareArticle, setSelectedShareArticle] = useState<
    string | null
  >(null);
  const [selectedSource, setSelectedSource] =
    useState<CommissioningDocumentationOverviewListSource>("HARVEST");

  const { shareArticleColumn } = useShareArticleColumn();
  const { amountUnitSizeColumns } = useAmountUnitSizeColumns({
    showAmount: true,
  });

  const { t } = useTranslation();

  // Purchases are week-scoped on the backend — an office-entered purchase has
  // no weekday at all — so the day filter is offered, and sent, only for the
  // sources that actually have a day dimension.
  const supportsDayFilter = selectedSource !== "PURCHASE";
  const dayFilter = supportsDayFilter ? selectedDay : null;

  const params: CommissioningDocumentationOverviewListParams = {
    year: selectedYear,
    delivery_week: selectedWeek ?? undefined,
    share_article: selectedShareArticle ?? "",
    source: selectedSource,
    ...(dayFilter != null ? { day_number: dayFilter } : {}),
  };

  const { data: rawData, isFetching, isError, refetch } =
    useCommissioningDocumentationOverviewList(params, {
      query: { enabled: !!selectedShareArticle },
    });

  const data = useMemo<DocumentationRow[]>(
    () =>
      (rawData ?? []).map((item, index) => ({
        ...item,
        id: String(index),
        key: String(index),
      })),
    [rawData],
  );

  const columns: EditableColumnConfig<TableRecord>[] = [
    shareArticleColumn,
    ...amountUnitSizeColumns,
  ];

  // A farm that buys nothing in has no purchases to look at.
  const hasPurchases = useTenant().getSetting("has_purchases", true) !== false;
  const sourceOptions = [
    { value: "HARVEST", label: t("commissioning.harvest_select") },
    ...(hasPurchases
      ? [{ value: "PURCHASE", label: t("commissioning.purchase_select") }]
      : []),
    { value: "WASTE", label: t("commissioning.waste_select") },
  ];

  return (
    <div>
      <PageHeader title={t("commissioning.documentation_overview")} />

      <WeekSelector
        selectedYear={selectedYear}
        setSelectedYear={setSelectedYear}
        selectedWeek={selectedWeek}
        setSelectedWeek={setSelectedWeek}
        include_null_option={true}
      />
      {supportsDayFilter && (
        <DaySelector
          selectedDay={selectedDay}
          setSelectedDay={setSelectedDay}
          selectedWeek={selectedWeek ?? currentWeek}
          selectedYear={selectedYear}
          days={[0, 1, 2, 3, 4, 5, 6]}
          include_null_option={true}
        />
      )}
      <div className="mt-1em mb-1em">
        <ShareArticleSelector
          selectedShareArticle={selectedShareArticle}
          setSelectedShareArticle={setSelectedShareArticle}
          preserveSelection={true}
        />
      </div>
      <div className="mt-1em mb-1em">
        <Select
          value={selectedSource}
          size="small"
          onChange={(val) =>
            setSelectedSource(
              val as CommissioningDocumentationOverviewListSource,
            )
          }
          options={sourceOptions}
          className="bold-select documentation-source-select"
        />
      </div>
      <EditableTable
        columns={columns}
        initialData={data}
        loading={isFetching}
        loadError={isError && !!selectedShareArticle}
        onRetry={() => void refetch()}
        permissions={READ_ONLY_PERMISSION}
        pagination={false}
        className="custom-jasmin-table w-max"
      />

      <ExplainerText title={t("common.info")}>
        {t("explainers.documentation_overview")}
      </ExplainerText>
    </div>
  );
}
