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
import { ExplainerText, LabeledSwitch, PageHeader } from "@shared/ui";
import { ReadOnlyReportTable } from "@shared/tables";
import type { TableColumnsType } from "antd";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Navigate } from "react-router";

/**
 * Jokers overview: two whole-week box matrices for the selected week — the
 * boxes SKIPPED via a taken joker, and the boxes DONATED via a donation joker.
 * Both are ALWAYS shown (an empty week just renders its "no data" state); they
 * reuse the SAME ``box_combination_matrix`` endpoint (``joker`` /
 * ``donation_joker`` flag), the box-combination columns, week selector and
 * tour/station switches — so one week selector drives both tables.
 */
export default function Jokers() {
  const { t } = useTranslation();
  const { getSetting } = useTenant();
  const usesJokers = getSetting("uses_jokers", true);

  const {
    selectedYear,
    setSelectedYear,
    selectedWeek,
    setSelectedWeek,
  } = useYearWeekState();

  const [showTours, setShowTours] = useState(false);
  const [showDeliveryStations, setShowDeliveryStations] = useState(false);

  // Only needed to decide whether the "show tours" switch is meaningful.
  const { toursExist } = usePlanningAxes({
    year: selectedYear,
    week: selectedWeek,
    requireStations: true,
    needTours: true,
  });

  const buildParams = useMemo(
    () =>
      (
        donationJoker: boolean,
      ): CommissioningShareDeliveryBoxCombinationMatrixRetrieveParams | undefined => {
        if (selectedWeek == null || !usesJokers) return undefined;
        const params: CommissioningShareDeliveryBoxCombinationMatrixRetrieveParams =
          {
            year: selectedYear,
            delivery_week: selectedWeek,
          };
        if (donationJoker) {
          params.donation_joker = true;
        } else {
          params.joker = true;
        }
        if (showDeliveryStations) {
          params.for_stations = true;
        } else if (showTours) {
          params.for_tours = true;
        }
        // Shows EVERYTHING, including bulk-packed variations (no is_packed_bulk
        // filter) — it's the full weekly overview.
        return params;
      },
    [usesJokers, selectedYear, selectedWeek, showTours, showDeliveryStations],
  );

  const jokerParams = useMemo(() => buildParams(false), [buildParams]);
  const donationParams = useMemo(() => buildParams(true), [buildParams]);

  const jokerQuery = useCommissioningShareDeliveryBoxCombinationMatrixRetrieve(
    jokerParams as CommissioningShareDeliveryBoxCombinationMatrixRetrieveParams,
    { query: { enabled: !!jokerParams } },
  );
  const jokerMatrix = jokerQuery.data;
  const donationQuery =
    useCommissioningShareDeliveryBoxCombinationMatrixRetrieve(
      donationParams as CommissioningShareDeliveryBoxCombinationMatrixRetrieveParams,
      { query: { enabled: !!donationParams } },
    );
  const donationMatrix = donationQuery.data;

  const jokerMatrixColumns = useMemo<PackingBoxesMatrixColumn[]>(
    () => jokerMatrix?.columns ?? [],
    [jokerMatrix],
  );
  const jokerRows = useMemo<BoxMatrixRow[]>(
    () => (jokerMatrix?.rows ?? []) as BoxMatrixRow[],
    [jokerMatrix],
  );
  // The joker and donation-joker tables share the label column, so both render
  // alike.
  const labelColumn = useBoxMatrixLabelColumn();
  const jokerComboColumns = useBoxCombinationColumns(jokerMatrixColumns);
  const jokerColumns = useMemo<TableColumnsType<BoxMatrixRow>>(
    () => [
      labelColumn,
      ...(jokerComboColumns as unknown as TableColumnsType<BoxMatrixRow>),
    ],
    [labelColumn, jokerComboColumns],
  );

  const donationMatrixColumns = useMemo<PackingBoxesMatrixColumn[]>(
    () => donationMatrix?.columns ?? [],
    [donationMatrix],
  );
  const donationRows = useMemo<BoxMatrixRow[]>(
    () => (donationMatrix?.rows ?? []) as BoxMatrixRow[],
    [donationMatrix],
  );
  const donationComboColumns = useBoxCombinationColumns(donationMatrixColumns);
  const donationColumns = useMemo<TableColumnsType<BoxMatrixRow>>(
    () => [
      labelColumn,
      ...(donationComboColumns as unknown as TableColumnsType<BoxMatrixRow>),
    ],
    [labelColumn, donationComboColumns],
  );

  const boxTable = (
    columns: TableColumnsType<BoxMatrixRow>,
    rows: BoxMatrixRow[],
    query: typeof jokerQuery,
  ) => (
    <ReadOnlyReportTable
      columns={columns}
      dataSource={rows}
      pagination={false}
      loading={query.isFetching}
      loadError={query.isError}
      onRetry={() => void query.refetch()}
      className="custom-jasmin-table w-max"
      rowKey="id"
      bordered
    />
  );

  // Direct URL or stale bookmark — bounce off the page when the tenant has
  // disabled jokers. Sidebar entry is hidden in the same condition by
  // ``SubscriptionSidebar``. All hooks above run first (rules of hooks); the joker
  // queries are additionally gated off via ``enabled`` when jokers are off.
  if (!usesJokers) {
    return <Navigate to="/abos/dashboard" replace />;
  }

  return (
    <div>
      <PageHeader title={t("abos.overview_jokers")} />

      <WeekSelector
        selectedYear={selectedYear}
        setSelectedYear={setSelectedYear}
        selectedWeek={selectedWeek}
        setSelectedWeek={setSelectedWeek}
      />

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
      <div
        style={{
          marginTop: toursExist ? "0.5em" : "2em",
          marginBottom: "1em",
        }}
      >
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

      <div className="jokers-spacer"></div>
      {/* Both tables are always shown; an empty one renders "no data". */}
      <h2>{t("abos.jokers")}</h2>
      {boxTable(jokerColumns, jokerRows, jokerQuery)}

      <h2 className="mt-2em">{t("abos.donation_jokers")}</h2>
      {boxTable(donationColumns, donationRows, donationQuery)}

      <ExplainerText>
        {t("explainers.amount_jokers")}
      </ExplainerText>
    </div>
  );
}
