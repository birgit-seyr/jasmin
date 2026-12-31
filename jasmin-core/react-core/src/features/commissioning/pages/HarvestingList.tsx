/**
 * Harvesting list page. Deliberately thin: UI state (selected
 * year/week/day, office/gardener view) and layout live here; the data
 * pipeline is ``useHarvestingListData``, every column shape is
 * ``useHarvestingListColumns``, and the larger UI sections are
 * components under ``./components/``.
 */

import type { FormInstance } from "antd";
import dayjs from "dayjs";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningDocumentationSummaryAddAdditionalTheoreticalAmountCreate,
  commissioningDocumentationSummaryUpdateAdditionalTheoreticalAmountPartialUpdate,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningDocumentationSummaryAddAdditionalTheoreticalAmountCreateBody,
} from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import {
  HarvestConfirmationModal,
  HarvestingMobileCard,
  useHarvestConfirmation,
} from "@features/commissioning/components/mobileCards";
// Typed wrapper that internally lazy-imports the PDF template + the
// @react-pdf/renderer library. The library only loads when the user
// clicks Download — see HarvestingListPDFGenerator / ListPDFGenerator
// for the click-to-load architecture.
import HarvestingListPDFGenerator from "@features/commissioning/pdfs/exports/HarvestingListPDFGenerator";
import { DaySelector, WeekSelector } from "@shared/selectors";
import { EditableTable, wrapApiFunctions, isNewRow } from "@shared/tables";
import type {
  ApiFunctions,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  ExplainerText,
  MobileStack,
  PastWarningMessage,
  PageHeader,
} from "@shared/ui";
import {
  RelatedDayInfo,
  VariationsTotalsCard,
} from "@features/commissioning/components";
import {
  useDateFormat,
  useIsMobile,
  useTenant,
  useTenantSettingToggle,
  useYearWeekState,
} from "@hooks/index";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import {
  useHarvestingListColumns,
  useHarvestingListData,
} from "@features/commissioning/hooks";
import {
  formatDayLabel,
  formatWeekLabel,
  generatePdfFilename,
  getDayName,
  isDayInPast,
  isWeekInPast,
  toDayNumber,
} from "@shared/utils";
import HarvestingCrateSummary from "@features/commissioning/components/HarvestingCrateSummary";
import HarvestingListControls from "@features/commissioning/components/HarvestingListControls";

export default function HarvestingList() {
  const {
    selectedYear,
    setSelectedYear,
    selectedWeek,
    setSelectedWeek,
  } = useYearWeekState();
  const [selectedDay, setSelectedDay] = useState(() =>
    toDayNumber(dayjs().isoWeekday() - 1),
  );
  const isPast = useMemo(
    () => isWeekInPast(selectedYear, selectedWeek),
    [selectedYear, selectedWeek],
  );
  // A day before today keeps its additional amounts: its harvest is done.
  const isPastDay = isDayInPast(selectedYear, selectedWeek, selectedDay);
  const isMobile = useIsMobile();
  const { canEdit, isOffice } = useRoles();
  const { dateFormat } = useDateFormat();
  const { tenantName, logoUrl, getSetting } = useTenant();
  const sellsToResellers = Boolean(getSetting("sells_to_resellers", true));
  const [isGardenerView, setIsGardenerView] = useState(isMobile);
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();

  const { value: roundUpToFullPU, onChange: handleRoundUpToFullVPEChange } =
    useTenantSettingToggle("round_up_to_full_pu_harvesting", false);

  // Force gardener view on mobile
  const [wasMobile, setWasMobile] = useState(isMobile);
  if (isMobile !== wasMobile) {
    setWasMobile(isMobile);
    if (isMobile) setIsGardenerView(true);
  }

  const {
    loading,
    isFetching,
    isError,
    filteredData,
    sheetRows,
    plotGroupFirstIds,
    crateSummary,
    deliveryDaysForHarvesting,
    deliveryDateOf,
    deliveryDaysFailed,
    retryDeliveryDays,
    variationsTotalsFilters,
    harvestedShareOptions,
    variationsTotals,
    variationsTotalsReady,
    invalidateData,
    onSaveSuccess,
    onDeleteSuccess,
  } = useHarvestingListData({
    selectedYear,
    selectedWeek,
    selectedDay,
    isPast,
    isGardenerView,
    roundUpToFullPU,
  });

  const { columns } = useHarvestingListColumns({
    isMobile,
    isGardenerView,
    isPastDay,
    showsResellers: sellsToResellers,
    showsPlot: filteredData.some((record) => record.forecast_plot_name),
    showsBed: filteredData.some((record) => record.forecast_bed_number != null),
    plotGroupFirstIds,
  });

  const harvestConfirmation = useHarvestConfirmation({
    selectedYear,
    selectedWeek,
    selectedDay,
    onSaved: invalidateData,
  });

  const customSave = useCallback(
    (transformedData: Record<string, unknown>) => {
      return {
        ...transformedData,
        year: selectedYear,
        delivery_week: selectedWeek,
        day_number: selectedDay,
        model: "harvest",
      };
    },
    [selectedYear, selectedWeek, selectedDay],
  );

  const customEdit = useCallback((record: TableRecord, form: FormInstance) => {
    if (isNewRow(record)) {
      const defaultValues = {
        size: "M",
      };

      form.setFieldsValue(defaultValues);

      return { ...record, ...defaultValues } as TableRecord;
    }

    const updatedRecord = {
      ...record,
      amount_share_content:
        (record.additional_theoretical_harvest_amount_share_content as number) ||
        0,
      amount_order_content:
        (record.additional_theoretical_harvest_amount_order_content as number) ||
        0,
    };

    form.setFieldsValue(updatedRecord);

    return updatedRecord as TableRecord;
  }, []);

  const generateFilename = useMemo(() => {
    return generatePdfFilename([
      tenantT("commissioning.harvesting_list"),
      selectedYear,
      formatWeekLabel(selectedWeek, tenantT),
      formatDayLabel(selectedDay, tenantT),
    ]);
  }, [selectedYear, selectedWeek, selectedDay, tenantT]);

  // No ``list`` here: the page owns the data (``useHarvestingListData``
  // → ``initialData``), so the table must never fetch it itself.
  const apiFunctions = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<
        CommissioningDocumentationSummaryAddAdditionalTheoreticalAmountCreateBody &
          TableRecord
      >({
        create: (payload) =>
          commissioningDocumentationSummaryAddAdditionalTheoreticalAmountCreate(
            payload,
          ),
        update: (id, payload) =>
          commissioningDocumentationSummaryUpdateAdditionalTheoreticalAmountPartialUpdate(
            id,
            payload,
          ),
      }),
    [],
  );

  // Harvesting: add is hidden in the gardener/mobile views; edit + add both
  // require a non-past week and edit permission, add also a day from today
  // on; rows are never deleted here.
  const permissions = useMemo(
    () => ({
      canAdd: !isPast && !isPastDay && !isGardenerView && !isMobile && canEdit,
      canEdit: !isPast && !isMobile && canEdit,
      canDelete: false,
    }),
    [isPast, isPastDay, isGardenerView, isMobile, canEdit],
  );

  return (
    <div>
      <PageHeader title={t("commissioning.harvesting_list")} />
      <MobileStack>
        <WeekSelector
          selectedYear={selectedYear}
          setSelectedYear={setSelectedYear}
          selectedWeek={selectedWeek}
          setSelectedWeek={setSelectedWeek}
        />

        <DaySelector
          selectedDay={selectedDay}
          setSelectedDay={setSelectedDay}
          selectedWeek={selectedWeek}
          selectedYear={selectedYear}
          days={[0, 1, 2, 3, 4, 5, 6]}
          suffix={t("commissioning.harvesting_day")}
        />
      </MobileStack>

      {!isMobile && (
        <RelatedDayInfo
          label={t("commissioning.delivery_day_shares")}
          relatedDayNumbers={deliveryDaysForHarvesting}
          selectedWeek={selectedWeek}
          selectedYear={selectedYear}
          formatDate={(day) =>
            deliveryDateOf(day).format(`dddd, ${dateFormat}`)
          }
        />
      )}

      <HarvestingListControls
        isMobile={isMobile}
        isGardenerView={isGardenerView}
        onViewChange={setIsGardenerView}
        roundUpToFullPU={roundUpToFullPU}
        onRoundUpChange={handleRoundUpToFullVPEChange}
        canChangeRoundUp={isOffice}
      />

      {!isMobile && (
        <HarvestingListPDFGenerator
          rows={sheetRows}
          variationsTotals={variationsTotals}
          crates={crateSummary}
          showsResellers={sellsToResellers}
          tenant={{ name: tenantName, logoUrl }}
          year={selectedYear}
          week={selectedWeek}
          dayName={getDayName(selectedDay, tenantT)}
          filename={generateFilename}
          buttonText={t("download.harvesting_list")}
          isReady={variationsTotalsReady}
          t={tenantT}
        />
      )}
      {isPast && (
        <PastWarningMessage>{t("table.past_week_readonly")}</PastWarningMessage>
      )}

      {/* A phone stacks the crates over the boxes, and shows them only once
          there is something to harvest. */}
      <div className={isMobile ? undefined : "harvesting-list-summaries"}>
        {(!isMobile || (!loading && filteredData.length > 0)) && (
          <HarvestingCrateSummary crateSummary={crateSummary} />
        )}
        <VariationsTotalsCard
          filters={variationsTotalsFilters}
          loadError={deliveryDaysFailed}
          onRetry={retryDeliveryDays}
          shareOptions={harvestedShareOptions}
          tooltip={t("tooltip.variations_totals_packing_list_boxes")}
        />
      </div>

      <EditableTable
        key={`${selectedYear}-${selectedWeek}-${selectedDay}`}
        columns={columns}
        apiFunctions={apiFunctions}
        focusIndex="share_article_name"
        initialData={filteredData}
        loading={isFetching}
        loadError={isError}
        onRetry={invalidateData}
        onSaveSuccess={onSaveSuccess}
        onDeleteSuccess={onDeleteSuccess}
        customSave={customSave}
        customEdit={customEdit}
        permissions={permissions}
        className={
          isGardenerView ? "w-max custom-jasmin-table" : "custom-jasmin-table"
        }
        uniqueCheck={["share_article", "size", "unit"]}
        uniqueCheckMessage={t(
          "validation.unique.share_article_unit_size_must_be_unique",
        )}
        keyboardAddShortcut={true}
        renderMobileCard={(
          record: TableRecord,
          onEdit: ((r: TableRecord) => void) | undefined,
        ) => (
          <HarvestingMobileCard
            key={String(record.key)}
            record={record}
            onEdit={onEdit}
            onConfirmHarvest={harvestConfirmation.open}
            showPlotHeader={plotGroupFirstIds.has(record.key)}
            isConfirmed={harvestConfirmation.isConfirmed(record)}
            isPast={isPast}
          />
        )}
      />

      <HarvestConfirmationModal
        record={harvestConfirmation.record}
        amount={harvestConfirmation.amount}
        saving={harvestConfirmation.saving}
        onChangeAmount={harvestConfirmation.setAmount}
        onCancel={harvestConfirmation.close}
        onConfirm={harvestConfirmation.confirm}
      />

      {!isMobile && (
        <ExplainerText>
          {t("explainers.harvesting_list")}
        </ExplainerText>
      )}
    </div>
  );
}
