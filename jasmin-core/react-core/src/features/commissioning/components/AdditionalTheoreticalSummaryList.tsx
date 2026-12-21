/**
 * Shared page body for the Washing and Cleaning lists. The two are the
 * same documentation-summary page end-to-end — same summary endpoint
 * (``model: "washamount" | "cleanamount"``), same processed-data math,
 * same add-additional-amount mutation endpoints, same columns, toggles and
 * mobile/PDF wiring. Only the ``model``, the i18n labels and the PDF/mobile
 * components differ; those are config props, as is who may edit.
 *
 * WashingList.tsx and CleaningList.tsx are thin shells that render this
 * with their own config. The data/state/invalidate boilerplate lives in
 * ``useDocumentationSummaryPage``.
 */

import type { FormInstance } from "antd";
import { Button, Space } from "antd";
import type { TFunction } from "i18next";
import { type ReactNode, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningDocumentationSummaryAddAdditionalTheoreticalAmountCreate,
  commissioningDocumentationSummaryUpdateAdditionalTheoreticalAmountPartialUpdate,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningDocumentationSummaryAddAdditionalTheoreticalAmountCreateBody,
} from "@shared/api/generated/models";
import { GridViewIcon, ListViewIcon } from "@shared/icons";
import { DaySelector, WeekSelector } from "@shared/selectors";
import { EditableTable, wrapApiFunctions, isNewRow } from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  ExplainerText,
  MobileStack,
  PastWarningMessage,
  ToolTipIcon,
  PageHeader,
} from "@shared/ui";
import {
  useIsMobile,
  useNoteColumn,
  useNumberFormat,
  useTenant,
  useUnitOptions,
} from "@hooks/index";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import { getUnitLabelPure } from "@hooks/useUnitOptions";
import { getVegetableSizeLabelPure } from "@hooks/useVegetableSizeOptions";
import type { TenantInfo } from "@features/commissioning/pdfs/exports/ListPDFSharedComponents";
import {
  useAmountUnitSizeColumns,
  useDocumentationSummaryPage,
  useShareArticleColumn,
} from "@features/commissioning/hooks";
import {
  amountCellText,
  formatAmountForUnit,
  formatDayLabel,
  formatWeekLabel,
  generatePdfFilename,
  getDayName,
  isDayInPast,
} from "@shared/utils";

const shareArticleFilters = {
  is_harvest_share_article: true,
  is_active: true,
  is_purchased: false,
};

export interface AdditionalTheoreticalSummaryListConfig {
  /** ``washamount`` or ``cleanamount`` — drives the field names + endpoints. */
  model: "washamount" | "cleanamount";
  /**
   * Whether the caller may add/edit rows, which each shell decides from the
   * roles; both lists are the office's to edit.
   */
  canEdit: boolean;
  titleKey: string;
  daySuffixKey: string;
  teamViewLabelKey: string;
  explainerKey: string;
  theoreticalColumnTitleKey: string;
  toProcessColumnTitleKey: string;
  additionalColumnTitleKey: string;
  additionalTooltipKey: string;
  amountColumnTitleKey: string;
  /**
   * dataIndex for the computed total-amount text column. The page-specific
   * PDF reads this exact key (``computed_total_wash_amount_text`` /
   * ``computed_total_clean_amount_text``), so it stays configurable.
   */
  totalAmountTextField: string;
  /** Render the page-specific PDF download button. */
  renderPdf: (
    data: TableRecord[] | null,
    ctx: {
      year: number;
      week: number;
      dayName: string;
      /** The farm, for the printed list's head. */
      tenant: TenantInfo;
      /** The tenant's decimal mark, at which the printed amounts line up. */
      decimalChar: string;
      filename: string;
      /** In the farm's language, which the list is printed in. */
      t: TFunction;
    },
  ) => ReactNode;
  /** Optional mobile card (washing has one; cleaning doesn't). */
  renderMobileCard?: (
    record: TableRecord,
    onEdit: ((r: TableRecord) => void) | undefined,
  ) => ReactNode;
}

export default function AdditionalTheoreticalSummaryList(
  config: AdditionalTheoreticalSummaryListConfig,
) {
  const {
    model,
    canEdit,
    titleKey,
    daySuffixKey,
    teamViewLabelKey,
    explainerKey,
    theoreticalColumnTitleKey,
    toProcessColumnTitleKey,
    additionalColumnTitleKey,
    additionalTooltipKey,
    amountColumnTitleKey,
    totalAmountTextField,
    renderPdf,
    renderMobileCard,
  } = config;

  const theoreticalField = `theoretical_${model}_amount`;
  const additionalField = `additional_theoretical_${model}_amount`;

  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const isMobile = useIsMobile();
  const [isGardenerView, setIsGardenerView] = useState(isMobile);
  const [wasMobile, setWasMobile] = useState(isMobile);
  if (isMobile !== wasMobile) {
    setWasMobile(isMobile);
    if (isMobile) setIsGardenerView(true);
  }

  const {
    selectedYear,
    setSelectedYear,
    selectedWeek,
    setSelectedWeek,
    selectedDay,
    setSelectedDay,
    isPast,
    rows,
    isFetching,
    invalidateData,
    onDeleteSuccess,
    customSaveBase,
    tableKey,
  } = useDocumentationSummaryPage({ model });
  // A day before today keeps its additional amounts: its work is done.
  const isPastDay = isDayInPast(selectedYear, selectedWeek, selectedDay);

  // The summary list and the add/update endpoints return DIFFERENT row
  // shapes (summary = joined Theoretical + Additional + Actual; create =
  // bare AdditionalTheoretical*). The optimistic-add path can't reconcile
  // that — the saved row's id doesn't match any summary-row id — so on
  // save we just invalidate and let the list refetch in the summary shape.
  const onSaveSuccess = invalidateData;

  const { shareArticleColumn } = useShareArticleColumn({
    filters: shareArticleFilters,
    showFruitsAndVegs: true,
    autofillContext: "harvest",
  });
  const { getUnitLabel } = useUnitOptions();
  const { format, separators } = useNumberFormat();
  const { tenantName, logoUrl } = useTenant();
  const { noteColumn } = useNoteColumn({ disabled: isMobile || isGardenerView });
  const { amountUnitSizeColumns } = useAmountUnitSizeColumns({
    showAmount: false,
    overrides: {
      unit: {
        disabled: (record: Record<string, unknown>) => {
          if (record.key != -1) return true;
        },
        hidden: isMobile || isGardenerView,
      },
      size: {
        disabled: (record: Record<string, unknown>) => {
          if (record.key != -1) return true;
        },
        hidden: isMobile || isGardenerView,
      },
    },
  });

  const data = useMemo(
    () =>
      rows.filter((item) => {
        const theoreticalAmount = item[theoreticalField] as number | null;
        const additionalAmount = item[additionalField] as number | null;
        const actualAmount = item.amount as number | null;
        return !!(theoreticalAmount || additionalAmount || actualAmount);
      }) as unknown as TableRecord[],
    [rows, theoreticalField, additionalField],
  );

  const processedData = useMemo(() => {
    return data.map((record) => {
      const theoretical = parseNumber(record[theoreticalField]);
      const inStock = parseNumber(record.theoretical_current_stock);
      const additional = parseNumber(record[additionalField]);

      const stillInStockAmount = Math.max(inStock, 0);
      const toProcessAmount = Math.max(theoretical - stillInStockAmount, 0);
      const totalAmount = Math.max(toProcessAmount + additional, 0);

      const unit = record.unit as string;
      const unitLabel = getUnitLabel(unit);
      // Formatting at the unit's precision also drops float noise such as
      // 0.1 + 0.3 = 0.4000000000000001.
      const totalAmountFigures = totalAmount
        ? formatAmountForUnit(totalAmount, unit, format)
        : "";
      const totalAmountText = totalAmountFigures
        ? // lint-allow: no-raw-decimal -- formatted by formatAmountForUnit above
          `${totalAmountFigures} ${unitLabel}`
        : "";

      // The printed list's wording, in the farm's language.
      const sizeLabel =
        record.size && record.size !== "M"
          ? ` (${getVegetableSizeLabelPure(record.size as string, tenantT)})`
          : "";
      const articleWithSize = `${record.share_article_name}${sizeLabel}`;

      return {
        ...record,
        computed_still_in_stock: stillInStockAmount,
        computed_to_process: toProcessAmount,
        computed_article_with_size: articleWithSize,
        [totalAmountTextField]: totalAmountText,
        // The total without its unit, which the printed list sets apart.
        computed_total_amount_text: totalAmountFigures,
        computed_unit_label: getUnitLabelPure(unit, tenantT),
      } as TableRecord;
    });
  }, [
    data,
    theoreticalField,
    additionalField,
    totalAmountTextField,
    getUnitLabel,
    tenantT,
    format,
  ]);

  // An amount cell at its unit's precision; a zero still shows, an absent
  // amount stays blank.
  const renderAmount = useMemo(
    () => (value: unknown, record: TableRecord) =>
      value == null || value === "" || !Number.isFinite(Number(value))
        ? ""
        : formatAmountForUnit(Number(value), record.unit as string, format),
    [format],
  );

  const customSave = useMemo(
    () => (transformedData: Record<string, unknown>) => ({
      ...transformedData,
      ...customSaveBase,
    }),
    [customSaveBase],
  );

  const customEdit = useMemo(
    () => (record: TableRecord, form: FormInstance) => {
      if (isNewRow(record)) {
        const defaultValues = { size: "M" };
        form.setFieldsValue(defaultValues);
        return { ...record, ...defaultValues } as TableRecord;
      }
      const updatedRecord = { ...record, amount: record[additionalField] };
      form.setFieldsValue(updatedRecord);
      return updatedRecord as TableRecord;
    },
    [additionalField],
  );

  const columns: EditableColumnConfig<TableRecord>[] = useMemo(
    () => [
      {
        ...shareArticleColumn,
        disabled: (record: TableRecord) => record.key != -1,
      },
      ...amountUnitSizeColumns,
      {
        title: <>{t(theoreticalColumnTitleKey)}</>,
        dataIndex: theoreticalField,
        key: theoreticalField,
        inputType: "text",
        required: false,
        width: "9em",
        align: "center",
        disabled: true,
        hideInModal: true,
        hidden: isMobile || isGardenerView,
        render: renderAmount,
      },
      {
        title: <>{t("commissioning.still_in_stock")}</>,
        dataIndex: "computed_still_in_stock",
        key: "computed_still_in_stock",
        inputType: "text",
        required: false,
        width: "8em",
        align: "center",
        disabled: true,
        hidden: isMobile || isGardenerView,
        readOnly: true,
        hideInModal: true,
        render: renderAmount,
      },
      {
        title: <>{t(toProcessColumnTitleKey)}</>,
        dataIndex: "computed_to_process",
        key: "computed_to_process",
        inputType: "text",
        required: false,
        width: "9em",
        align: "center",
        disabled: true,
        hidden: isMobile || isGardenerView,
        readOnly: true,
        render: renderAmount,
      },
      {
        title: (
          <>
            {t(additionalColumnTitleKey)}
            <ToolTipIcon title={t(additionalTooltipKey)} />
          </>
        ),
        dataIndex: "amount",
        key: "amount",
        inputType: "negative_integer",
        required: false,
        align: "center",
        width: "8em",
        disabled: isPastDay,
        hidden: isMobile || isGardenerView,
        render: (_: unknown, record: TableRecord) =>
          amountCellText(record[additionalField], record.unit as string, format),
      },
      {
        title: <>{t(amountColumnTitleKey)}</>,
        dataIndex: totalAmountTextField,
        key: totalAmountTextField,
        inputType: "text",
        required: false,
        width: "8em",
        align: "center",
        disabled: true,
        readOnly: true,
      },
      noteColumn,
    ],
    [
      shareArticleColumn,
      amountUnitSizeColumns,
      noteColumn,
      isMobile,
      isGardenerView,
      t,
      theoreticalField,
      additionalField,
      totalAmountTextField,
      theoreticalColumnTitleKey,
      toProcessColumnTitleKey,
      additionalColumnTitleKey,
      additionalTooltipKey,
      amountColumnTitleKey,
      renderAmount,
      format,
      isPastDay,
    ],
  );

  const generateFilename = useMemo(() => {
    return generatePdfFilename([
      tenantT(titleKey),
      selectedYear,
      formatWeekLabel(selectedWeek, tenantT),
      formatDayLabel(selectedDay, tenantT),
    ]);
  }, [titleKey, selectedYear, selectedWeek, selectedDay, tenantT]);

  // Page owns the data (initialData) — no ``list`` here, so the table
  // never fetches it itself.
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

  // Add is hidden in the gardener/mobile views; add + edit both require a
  // non-past week and edit permission, add also a day from today on; rows are
  // never deleted here.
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
      <PageHeader title={t(titleKey)} />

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
          suffix={t(daySuffixKey)}
        />
      </MobileStack>
      {!isMobile && (
        <div className="team-view-toggle-row">
          <Space.Compact>
            <Button
              type={isGardenerView ? "default" : "primary"}
              icon={<ListViewIcon />}
              onClick={() => setIsGardenerView(false)}
            >
              {t("commissioning.office_view")}
            </Button>
            <Button
              type={isGardenerView ? "primary" : "default"}
              icon={<GridViewIcon />}
              onClick={() => setIsGardenerView(true)}
            >
              {t(teamViewLabelKey)}
            </Button>
          </Space.Compact>
        </div>
      )}
      {!isMobile &&
        renderPdf(processedData.length > 0 ? processedData : null, {
          year: selectedYear,
          week: selectedWeek,
          dayName: getDayName(selectedDay, tenantT),
          tenant: { name: tenantName, logoUrl },
          decimalChar: separators.decimalChar,
          filename: generateFilename,
          t: tenantT,
        })}

      {isPast && (
        <PastWarningMessage>{t("table.past_week_readonly")}</PastWarningMessage>
      )}

      <EditableTable
        key={tableKey}
        columns={columns}
        apiFunctions={apiFunctions}
        focusIndex="share_article_name"
        initialData={processedData}
        loading={isFetching}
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
        renderMobileCard={renderMobileCard}
        keyboardAddShortcut={true}
      />
      {!isMobile && (
        <ExplainerText title={t("common.info")}>
          {t(explainerKey)}
        </ExplainerText>
      )}
    </div>
  );
}

function parseNumber(value: unknown): number {
  const num = parseFloat(value as string);
  return isNaN(num) ? 0 : num;
}
