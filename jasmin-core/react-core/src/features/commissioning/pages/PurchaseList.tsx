import { useQueryClient } from "@tanstack/react-query";
import type { FormInstance } from "antd";
import { Checkbox, Flex } from "antd";
import { useCallback, useMemo, useState, type ReactNode } from "react";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";
import {
  commissioningDocumentationSummaryAddAdditionalTheoreticalAmountCreate,
  commissioningDocumentationSummaryUpdateAdditionalTheoreticalAmountPartialUpdate,
  getCommissioningDocumentationSummarySummaryRetrieveQueryKey,
  useCommissioningDocumentationSummarySummaryRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningDocumentationSummaryAddAdditionalTheoreticalAmountCreateBody,
  CommissioningDocumentationSummarySummaryRetrieveParams,
} from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { ResellerSelector, WeekSelector } from "@shared/selectors";
import { EditableTable, wrapApiFunctions, isNewRow } from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  ExplainerText,
  PastWarningMessage,
  ToolTipIcon,
  PageHeader,
} from "@shared/ui";
import { AddShareArticleEntry } from "@features/commissioning/components";
// Typed wrapper that internally lazy-imports the PDF template + the
// @react-pdf/renderer library. See PurchaseListPDFGenerator /
// ListPDFGenerator for the click-to-load architecture.
import PurchaseListPDFGenerator from "@features/commissioning/pdfs/exports/PurchaseListPDFGenerator";
import {
  useInvalidateAfterTableMutation,
  useIsMobile,
  useNoteColumn,
  useNumberFormat,
  useTenant,
  useUnitOptions,
  useYearWeekState,
} from "@hooks/index";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import { getUnitLabelPure } from "@hooks/useUnitOptions";
import { getVegetableSizeLabelPure } from "@hooks/useVegetableSizeOptions";
import {
  useAmountUnitSizeColumns,
  useSellerColumn,
  useSellers,
  useShareArticleColumn,
  useShareArticles,
} from "@features/commissioning/hooks";
import type { DocumentationSummaryRecord } from "@features/commissioning/hooks/useDocumentationSummaryPage";
import {
  editableOnlyOnCreate,
  formatWeekLabel,
  generatePdfFilename,
  isWeekInPast,
  nextIsoWeek,
} from "@shared/utils";
import { buildPurchaseSheetRows } from "@features/commissioning/utils/purchaseSheet";
import {
  isNextWeekOnlyRowKey,
  mergePurchaseListRows,
} from "./purchaseListWeeks";

const shareArticleFilters = {
  is_harvest_share_article: true,
  is_active: true,
  is_purchased: true,
};

/**
 * The PDF's file name for the selected week, and next week when it is included.
 * Next week goes by its own year when it lies in the next one, as week 1 does
 * after the last week of a year.
 */
function pdfFilename({
  title,
  resellerLabel,
  year,
  week,
  nextWeek,
  t,
}: {
  title: string;
  resellerLabel: string | null;
  year: number;
  week: number | null;
  nextWeek: { year: number; week: number } | null;
  t: TFunction;
}): string {
  let period = `${year}_${formatWeekLabel(week, t)}`;
  if (nextWeek && nextWeek.year !== year) {
    period += `+${nextWeek.year}_${formatWeekLabel(nextWeek.week, t)}`;
  } else if (nextWeek) {
    period += `+${nextWeek.week}`;
  }
  return generatePdfFilename([title, resellerLabel, period]);
}

export default function PurchaseList() {
  const { selectedYear, setSelectedYear, selectedWeek, setSelectedWeek } =
    useYearWeekState();
  const [selectedReseller, setSelectedReseller] = useState<string | null>(null);
  const isPast = useMemo(
    () => isWeekInPast(selectedYear, selectedWeek),
    [selectedYear, selectedWeek],
  );
  const [includeNextWeek, setIncludeNextWeek] = useState(false);

  const isMobile = useIsMobile();

  const { getUnitLabel } = useUnitOptions();
  const { format, separators } = useNumberFormat();
  const { tenantName, logoUrl } = useTenant();
  const { sellers } = useSellers();
  const { noteColumn } = useNoteColumn();
  const selectedResellerLabel = useMemo(() => {
    if (!selectedReseller) return null;
    const reseller = sellers.find(
      (seller: { value: string; label: string }) =>
        seller.value === selectedReseller,
    );
    return reseller?.label || selectedReseller;
  }, [selectedReseller, sellers]);

  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const queryClient = useQueryClient();
  const { isOffice } = useRoles();

  const { shareArticleColumn, handleUnitChange } = useShareArticleColumn({
    filters: shareArticleFilters,
    showFruitsAndVegs: true,
    autofillContext: "purchase",
    sellers,
  });
  const sellerColumn = useSellerColumn();

  const { refetch: refetchShareArticles } =
    useShareArticles(shareArticleFilters);

  const { amountUnitSizeColumns } = useAmountUnitSizeColumns({
    showAmount: false,
    overrides: {
      unit: {
        onFieldChange: handleUnitChange,
        disabled: (record: Record<string, unknown>) => {
          if (record.key != -1) return true;
        },
      },
      size: {
        disabled: (record: Record<string, unknown>) => {
          if (record.key != -1) return true;
        },
      },
    },
  });

  // Next week comes from a query of its own below, so ticking the box leaves
  // this one's key as it is. Both load every supplier's rows; the merge keeps
  // the picked supplier's.
  const listParams =
    useMemo<CommissioningDocumentationSummarySummaryRetrieveParams>(
      () => ({
        year: selectedYear,
        delivery_week: selectedWeek,
        is_past: isPast,
        model: "purchase",
        is_preparation_lists: true,
      }),
      [selectedYear, selectedWeek, isPast],
    );

  const nextWeekParams =
    useMemo<CommissioningDocumentationSummarySummaryRetrieveParams>(() => {
      const nextWeek = nextIsoWeek(selectedYear, selectedWeek);
      return {
        year: nextWeek.year,
        delivery_week: nextWeek.week,
        is_past: isWeekInPast(nextWeek.year, nextWeek.week),
        model: "purchase",
        is_preparation_lists: true,
      };
    }, [selectedYear, selectedWeek]);

  const { data: rawCurrentWeek, isFetching: currentWeekFetching } =
    useCommissioningDocumentationSummarySummaryRetrieve(listParams);

  const { data: rawNextWeek, isFetching: nextWeekFetching } =
    useCommissioningDocumentationSummarySummaryRetrieve(nextWeekParams, {
      query: { enabled: includeNextWeek },
    });

  // Both weeks feed the table; show the spinner while either is in flight.
  const isFetching = currentWeekFetching || nextWeekFetching;

  // Directional casts at the orval boundary: the raw rows don't carry the
  // table-only ``key`` yet (EditableTable derives it from ``id``).
  const data = useMemo(
    () =>
      mergePurchaseListRows(
        rawCurrentWeek as DocumentationSummaryRecord[] | undefined,
        includeNextWeek
          ? (rawNextWeek as DocumentationSummaryRecord[] | undefined)
          : undefined,
        selectedReseller,
      ),
    [rawCurrentWeek, rawNextWeek, includeNextWeek, selectedReseller],
  );

  // A purchase this week changes the stock next week starts from, so a save
  // refreshes both weeks; next week's query refetches only while it's shown.
  const invalidateData = useCallback(() => {
    for (const params of [listParams, nextWeekParams]) {
      void queryClient.invalidateQueries({
        queryKey:
          getCommissioningDocumentationSummarySummaryRetrieveQueryKey(params),
      });
    }
  }, [queryClient, listParams, nextWeekParams]);
  const { onDeleteSuccess } = useInvalidateAfterTableMutation(invalidateData);

  // Save returns an ``AdditionalTheoretical*`` row; the list is the
  // joined summary shape. The optimistic-add can't reconcile that —
  // explicit invalidate so the new row appears in the right shape.
  // See CleaningList.tsx for the same rationale.
  const onSaveSuccess = useCallback(() => {
    invalidateData();
  }, [invalidateData]);

  const parseNumber = useCallback((value: unknown): number => {
    const num = parseFloat(value as string);
    return isNaN(num) ? 0 : num;
  }, []);

  // Process data to add computed fields
  const processedData = useMemo(() => {
    return data.map((record) => {
      const theoretical = parseNumber(record.theoretical_purchase_amount);
      const nextWeekTheoretical = parseNumber(record.next_week_theoretical);
      const amountPerPu = parseNumber(record.amount_per_pu);
      const additionalPurchase = parseNumber(
        record.additional_theoretical_purchase_amount,
      );

      // The row's part of its line's stock, so the line's rows take it off once
      const stillInStockAmount = record.stock_taken ?? 0;
      const toPurchaseAmount = Math.max(theoretical - stillInStockAmount, 0);

      // Combined = current + next week
      const combinedTheoretical = theoretical + nextWeekTheoretical;
      const combinedToPurchase = Math.max(
        combinedTheoretical - stillInStockAmount,
        0,
      );

      // Calculate theoretical purchase in PU (using combined when next week included)
      const effectiveToPurchase =
        nextWeekTheoretical > 0 ? combinedToPurchase : toPurchaseAmount;
      let theoreticalPurchaseInPu = 0;
      if (amountPerPu > 0 && effectiveToPurchase > 0) {
        theoreticalPurchaseInPu = Math.ceil(effectiveToPurchase / amountPerPu);
      }

      // Calculate additional purchase in PU
      let additionalPurchaseInPu = 0;
      if (additionalPurchase && amountPerPu > 0) {
        additionalPurchaseInPu = additionalPurchase / amountPerPu;
      }

      // Calculate total purchase list amount
      const totalPurchaseListAmount =
        theoreticalPurchaseInPu + additionalPurchaseInPu;

      // The cells' text, in the tenant's number format ("2,34 KG/PU", not
      // "2.34 KG/PU").
      const amountPerPuText =
        amountPerPu > 0
          ? `${format(amountPerPu, 2)} ${getUnitLabel(record.unit as string)}/${t("commissioning.pu")}`
          : "";

      const theoreticalPurchaseInPuText =
        theoreticalPurchaseInPu > 0
          ? `${format(theoreticalPurchaseInPu, 0)} ${t("commissioning.pu")}`
          : "";

      const additionalPurchaseInPuText =
        additionalPurchaseInPu > 0
          ? `${format(additionalPurchaseInPu, 2)} ${t("commissioning.pu")}`
          : "";

      const totalPurchaseListAmountText =
        totalPurchaseListAmount > 0
          ? `${format(totalPurchaseListAmount, 2)} ${t("commissioning.pu")}`
          : "";

      // Article name with its size and the unit, for the PDF
      const sizeLabel =
        record.size && record.size !== "M"
          ? ` (${getVegetableSizeLabelPure(record.size as string, tenantT)})`
          : "";
      const articleWithSize = `${record.share_article_name}${sizeLabel}`;

      return {
        ...record,
        // Computed amounts
        computed_still_in_stock: stillInStockAmount,
        computed_to_purchase: toPurchaseAmount,
        computed_to_purchase_combined: combinedToPurchase,
        computed_theoretical_purchase_in_pu: theoreticalPurchaseInPu,
        computed_additional_purchase_in_pu: additionalPurchaseInPu,
        computed_total_purchase_list_amount: totalPurchaseListAmount,
        computed_next_week_theoretical: nextWeekTheoretical,

        // Formatted text
        computed_amount_per_pu_text: amountPerPuText,
        computed_theoretical_purchase_in_pu_text: theoreticalPurchaseInPuText,
        computed_additional_purchase_in_pu_text: additionalPurchaseInPuText,
        computed_total_purchase_list_amount_text: totalPurchaseListAmountText,
        computed_article_with_size: articleWithSize,
        computed_unit_label: getUnitLabelPure(record.unit as string, tenantT),
      };
    });
  }, [data, getUnitLabel, t, tenantT, parseNumber, format]);

  const customSave = useCallback(
    (transformedData: Record<string, unknown>, record: TableRecord) => {
      const parse = (value: unknown): number => {
        const num = parseFloat(value as string);
        return isNaN(num) ? 0 : num;
      };

      // Calculate amount based on additional_theoretical_purchase * amount_per_pu
      const manualAmountPu = parse(
        transformedData.additional_theoretical_purchase,
      );
      const amountPerPu = parse(transformedData.amount_per_pu);

      // Round to backend precision (DecimalField decimal_places=2). Without
      // this, `2.34 * 5` produces the IEEE-754 number 11.6999999...; JS's
      // shortest-roundtrip toString shows "11.7" so the JSON payload LOOKS
      // clean, but DRF parses it via Python float -> Decimal which
      // re-expands to 11.699999...928... — failing the decimal_places=2
      // validation. Rounding to 2 places here keeps the wire value canonical.
      const rawAmount = amountPerPu > 0 ? manualAmountPu * amountPerPu : 0;
      const calculatedAmount = Math.round(rawAmount * 100) / 100;

      const payload = {
        ...transformedData,
        amount: calculatedAmount,
        year: selectedYear,
        delivery_week: selectedWeek,
        size: transformedData.size || "M",
        model: "purchase",
        seller: selectedReseller ?? (transformedData.seller || null),
      };
      if (!isNextWeekOnlyRowKey(record.key)) return payload;
      // A next-week-only row creates the week's entry for its line. A blank
      // note goes as null, which leaves the line's notes alone: a blank string
      // would clear them.
      const note = transformedData.note;
      return {
        ...payload,
        note: typeof note === "string" && note.trim() ? note : null,
      };
    },
    [selectedYear, selectedWeek, selectedReseller],
  );

  const customEdit = useCallback((record: TableRecord, form: FormInstance) => {
    // If it's a new row (key === -1), set default values
    if (isNewRow(record)) {
      const defaultValues = {
        size: "M",
      };

      form.setFieldsValue(defaultValues);
      return { ...record, ...defaultValues };
    }

    const updatedRecord = {
      ...record,
      additional_theoretical_purchase: record.amount_per_pu
        ? Number(record.additional_theoretical_purchase_amount) /
          Number(record.amount_per_pu)
        : "",
    };

    form.setFieldsValue(updatedRecord);
    return updatedRecord;
  }, []);

  const columns: EditableColumnConfig<TableRecord>[] = [
    {
      ...shareArticleColumn,
      disabled: (record: Record<string, unknown>) => record.key != -1,
    },
    ...amountUnitSizeColumns,
    {
      // Every row is the picked supplier's, a new one too.
      ...sellerColumn,
      disabled: editableOnlyOnCreate,
      hidden: selectedReseller !== null,
      hideInModal: selectedReseller !== null,
    },
    {
      title: <>{t("commissioning.theoretical_purchase")}</>,
      dataIndex: "theoretical_purchase_amount",
      key: "theoretical_purchase_amount",
      required: false,
      width: "9em",
      align: "center",
      disabled: true,
      hideInModal: true,
      hidden: isMobile,
      render: (_: unknown, record: Record<string, unknown>) => {
        const current = parseNumber(record.theoretical_purchase_amount);
        const nextWeekAmount = parseNumber(record.computed_next_week_theoretical);
        if (!current && !nextWeekAmount) return "";
        return (
          <span>
            {current || ""}
            {nextWeekAmount > 0 && (
              <span className="text-purple-accent">
                {current ? ` + ${nextWeekAmount}` : nextWeekAmount}
              </span>
            )}
          </span>
        );
      },
    },
    {
      title: (
        <>
          {t("commissioning.still_in_stock")}
          <ToolTipIcon title={t("tooltip.still_in_stock_purchase")} />
        </>
      ),
      dataIndex: "computed_still_in_stock",
      key: "computed_still_in_stock",
      required: false,
      width: "9em",
      align: "center",
      disabled: true,
      hidden: isMobile,
      readOnly: true,
      hideInModal: true,
    },
    {
      title: <>{t("commissioning.to_purchase")}</>,
      dataIndex: "computed_to_purchase",
      key: "computed_to_purchase",
      required: false,
      width: "9em",
      align: "center",
      disabled: true,
      hidden: isMobile,
      readOnly: true,
      render: (_: unknown, record: Record<string, unknown>) => {
        const nextWeekAmount = parseNumber(record.computed_next_week_theoretical);
        if (nextWeekAmount > 0) {
          const combined = record.computed_to_purchase_combined as number;
          if (!combined) return "";
          return <span className="text-purple-accent">{combined}</span>;
        }
        const current = record.computed_to_purchase as number;
        return current || "";
      },
    },
    {
      title: <>{t("commissioning.amount_per_pu")}</>,
      dataIndex: "amount_per_pu",
      key: "amount_per_pu",
      inputType: "positive_decimal2",
      required: true,
      align: "center",
      width: "8em",
      render: (_: unknown, record: Record<string, unknown>) =>
        record.computed_amount_per_pu_text as ReactNode,
    },
    {
      title: <>{t("commissioning.theoretical_purchase_in_pu")}</>,
      dataIndex: "computed_theoretical_purchase_in_pu",
      key: "theoretical_purchase_in_pu",
      required: false,
      width: "9em",
      align: "center",
      disabled: true,
      hideInModal: true,
      hidden: isMobile,
      render: (_: unknown, record: Record<string, unknown>) =>
        record.computed_theoretical_purchase_in_pu_text as ReactNode,
    },
    {
      title: (
        <>
          {t("commissioning.additional_theoretical_purchase")}
          <ToolTipIcon title={t("tooltip.additional_theoretical_purchase")} />
        </>
      ),
      dataIndex: "additional_theoretical_purchase",
      key: "additional_theoretical_purchase",
      inputType: "negative_integer",
      required: false,
      align: "center",
      suffix: t("commissioning.pu"),
      width: "8em",
      render: (_: unknown, record: Record<string, unknown>) =>
        record.computed_additional_purchase_in_pu_text as ReactNode,
    },
    {
      title: <>{t("commissioning.amount_purchasing_list")}</>,
      dataIndex: "computed_total_purchase_list_amount_text",
      key: "amount_purchasing_list",
      required: false,
      width: "12em",
      align: "center",
      disabled: true,
    },
    noteColumn,
  ];

  const nextWeek = useMemo(
    () =>
      includeNextWeek
        ? { year: nextWeekParams.year, week: nextWeekParams.delivery_week }
        : null,
    [includeNextWeek, nextWeekParams.year, nextWeekParams.delivery_week],
  );
  const sheetRows = useMemo(
    () =>
      buildPurchaseSheetRows(processedData, {
        format,
        decimalChar: separators.decimalChar,
      }),
    [processedData, format, separators.decimalChar],
  );

  const generateFilename = useMemo(
    () =>
      pdfFilename({
        title: tenantT("commissioning.purchase_list"),
        resellerLabel: selectedResellerLabel,
        year: selectedYear,
        week: selectedWeek,
        nextWeek,
        t: tenantT,
      }),
    [selectedYear, selectedWeek, nextWeek, tenantT, selectedResellerLabel],
  );

  // The table saves a next-week-only row through ``update`` under its key. The
  // row has no entry yet, so it goes to the create endpoint, which upserts the
  // week's entry: a second save before the refetch updates the first one's.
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
          isNextWeekOnlyRowKey(id)
            ? commissioningDocumentationSummaryAddAdditionalTheoreticalAmountCreate(
                payload,
              )
            : commissioningDocumentationSummaryUpdateAdditionalTheoreticalAmountPartialUpdate(
                id,
                payload,
              ),
      }),
    [],
  );

  // Purchases: add + edit while the week isn't past and the user is office;
  // rows are never deleted here.
  const permissions = useMemo(
    () => ({
      canAdd: !isPast && isOffice,
      canEdit: !isPast && isOffice,
      canDelete: false,
    }),
    [isPast, isOffice],
  );

  return (
    <div>
      <PageHeader title={t("commissioning.purchase_list")} />

      <WeekSelector
        selectedYear={selectedYear}
        setSelectedYear={setSelectedYear}
        selectedWeek={selectedWeek}
        setSelectedWeek={setSelectedWeek}
      />
      <ResellerSelector
        selectedReseller={selectedReseller}
        setSelectedReseller={setSelectedReseller}
        userType="seller"
      />
      <div className="mt-16 mb-16">
        <Flex align="center" gap="8px" component="label">
          <Checkbox
            checked={includeNextWeek}
            onChange={(e) => setIncludeNextWeek(e.target.checked)}
            disabled={isPast}
          />
          <span>{t("commissioning.include_next_week")}</span>
        </Flex>
      </div>
      <PurchaseListPDFGenerator
        rows={sheetRows}
        tenant={{ name: tenantName, logoUrl }}
        year={selectedYear}
        week={selectedWeek}
        nextWeek={nextWeek}
        supplier={selectedResellerLabel}
        filename={generateFilename}
        buttonText={t("download.purchase_list")}
        t={tenantT}
      />

      {isPast && (
        <PastWarningMessage>{t("table.past_week_readonly")}</PastWarningMessage>
      )}
      <EditableTable
        key={`${selectedYear}-${selectedWeek}-${selectedReseller}-${includeNextWeek}`}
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
        uniqueCheck={["share_article", "unit", "size", "seller"]}
        uniqueCheckMessage={t("validation.unique.purchase_list")}
        keyboardAddShortcut={true}
      />
      <AddShareArticleEntry
        disabled={isPast}
        defaultValues={{ is_purchased: true }}
        onSuccess={() => refetchShareArticles()}
      />

      <ExplainerText title={t("common.info")}>
        {t("explainers.purchase_list")}
      </ExplainerText>
    </div>
  );
}
