import {
  useBoxCombinationColumns,
  usePlanningAxes,
} from "@features/commissioning/hooks";
import {
  type BoxMatrixRow,
  useBoxMatrixLabelColumn,
} from "@features/commissioning/hooks/columns/useBoxMatrixLabelColumn";
import { useTenant, useYearWeekState } from "@hooks/index";
import { useCommissioningShareDeliveryBoxCombinationMatrixRetrieve } from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningShareDeliveryBoxCombinationMatrixRetrieveParams,
  PackingBoxesMatrixColumn,
} from "@shared/api/generated/models";
import { WeekSelector } from "@shared/selectors";
import {
  EmptyHint,
  ExplainerText,
  LabeledSwitch,
  PageHeader,
} from "@shared/ui";
import { ReadOnlyReportTable } from "@shared/tables";
import type { TableColumnsType } from "antd";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

interface AmountShareTypeVariationsProps {
  jokerMode?: boolean;
}

export default function AmountShareTypeVariations({
  jokerMode = false,
}: AmountShareTypeVariationsProps) {
  const {
    selectedYear,
    setSelectedYear,
    selectedWeek,
    setSelectedWeek,
  } = useYearWeekState();

  const [showTours, setShowTours] = useState(false);
  const [showDeliveryStations, setShowDeliveryStations] = useState(false);

  const { t } = useTranslation();
  // Where the share amounts are imported, the counts are the imported ones.
  const { getSetting } = useTenant();
  const importsShareAmounts = Boolean(
    getSetting("uploads_weekly_share_amount", false),
  );

  // Both the shipping and the joker view render the SAME whole-week box matrix
  // (``box_combination_matrix`` branches server-side: box combinations for
  // subscription tenants, flat per-variation columns for import tenants). The
  // joker view just adds ``joker: true`` so the backend counts the boxes skipped
  // via a taken joker instead of the shipping ones — same columns, same layout.

  // Only needed to decide whether the "show tours" switch is meaningful.
  const { toursExist, daysLoading } = usePlanningAxes({
    year: selectedYear,
    week: selectedWeek,
    requireStations: true,
    needTours: true,
  });

  const boxMatrixParams = useMemo<
    CommissioningShareDeliveryBoxCombinationMatrixRetrieveParams | undefined
  >(() => {
    if (selectedWeek == null) return undefined;
    const params: CommissioningShareDeliveryBoxCombinationMatrixRetrieveParams =
      {
        year: selectedYear,
        delivery_week: selectedWeek,
      };
    if (jokerMode) params.joker = true;
    if (showDeliveryStations) {
      params.for_stations = true;
    } else if (showTours && toursExist) {
      // The switch shows only in a week with a day of two tours; elsewhere it
      // keeps its position for the next such week but splits nothing.
      params.for_tours = true;
    }
    // Shows EVERYTHING, including bulk-packed variations (no is_packed_bulk
    // filter) — it's the full weekly overview.
    return params;
  }, [
    jokerMode,
    selectedYear,
    selectedWeek,
    showTours,
    toursExist,
    showDeliveryStations,
  ]);
  // With the tours shown, the matrix waits for the week's days to tell whether
  // it has tours, rather than loading whole days first.
  const awaitingTours = showTours && daysLoading;

  const {
    data: boxMatrix,
    isFetching: boxFetching,
    isError,
    refetch,
  } = useCommissioningShareDeliveryBoxCombinationMatrixRetrieve(
    boxMatrixParams as CommissioningShareDeliveryBoxCombinationMatrixRetrieveParams,
    { query: { enabled: !!boxMatrixParams && !awaitingTours } },
  );

  const matrixColumns = useMemo<PackingBoxesMatrixColumn[]>(
    () => boxMatrix?.columns ?? [],
    [boxMatrix],
  );
  const boxRows = useMemo<BoxMatrixRow[]>(
    () => (boxMatrix?.rows ?? []) as BoxMatrixRow[],
    [boxMatrix],
  );
  const labelColumn = useBoxMatrixLabelColumn();
  const comboColumns = useBoxCombinationColumns(matrixColumns);

  const boxColumns = useMemo<TableColumnsType<BoxMatrixRow>>(
    () => [
      labelColumn,
      ...(comboColumns as unknown as TableColumnsType<BoxMatrixRow>),
    ],
    [labelColumn, comboColumns],
  );

  // No box combinations this week (e.g. a past / empty week): surface the
  // read-only warning instead of an empty grid, and hide the grouping switches.
  // A failed load says nothing about the week: the table shows its banner.
  const matrixLoading = boxFetching || awaitingTours;
  const noColumns =
    selectedWeek != null &&
    !matrixLoading &&
    !isError &&
    matrixColumns.length === 0;

  return (
    <div>
      <PageHeader
        title={
          jokerMode
            ? t("abos.overview_jokers")
            : t("commissioning.amount_share_type_variations")
        }
      />

      <WeekSelector
        selectedYear={selectedYear}
        setSelectedYear={setSelectedYear}
        selectedWeek={selectedWeek}
        setSelectedWeek={setSelectedWeek}
      />

      {noColumns ? (
        <EmptyHint>{t("commissioning.packing_list_no_columns")}</EmptyHint>
      ) : (
        <>
          {toursExist && (
            <div className="section-divider">
              <LabeledSwitch
                value={showTours}
                onChange={(checked: boolean) => {
                  setShowTours(checked);
                  if (checked) {
                    setShowDeliveryStations(false);
                  }
                }}
                label={t("commissioning.show_tours")}
                withEyeIcons
              />
            </div>
          )}
          <div className={`${toursExist ? "mt-0-5em" : "mt-2em"} mb-3em`}>
            <LabeledSwitch
              value={showDeliveryStations}
              onChange={(checked: boolean) => {
                setShowDeliveryStations(checked);
                if (checked) {
                  setShowTours(false);
                }
              }}
              label={t("commissioning.show_delivery_stations")}
              withEyeIcons
            />
          </div>
          <ReadOnlyReportTable
            columns={boxColumns}
            dataSource={boxRows}
            pagination={false}
            loading={matrixLoading}
            loadError={isError}
            onRetry={() => void refetch()}
            className="custom-jasmin-table w-max"
            rowKey="id"
            bordered
          />
        </>
      )}

      <ExplainerText>
        {jokerMode
          ? t("explainers.amount_jokers")
          : t(
              importsShareAmounts
                ? "explainers.amount_share_type_variations_imported"
                : "explainers.amount_share_type_variations",
            )}
      </ExplainerText>
    </div>
  );
}
