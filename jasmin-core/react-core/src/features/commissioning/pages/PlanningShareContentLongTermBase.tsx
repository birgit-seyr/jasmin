import {
  AddShareArticleEntry,
  OffStepAmount,
} from "@features/commissioning/components";
import {
  useAmountUnitSizeColumns,
  useSellerColumn,
  useSellers,
  useShareArticleColumn,
  useShareArticles,
  useYearShareTypeVariations,
  variationAmountKey,
} from "@features/commissioning/hooks";
import type { ShareArticleOption } from "@features/commissioning/hooks/useShareArticles";
import type { YearShareTypeVariation } from "@features/commissioning/hooks/useYearShareTypeVariations";
import {
  getShareTypeVariationSizeLabelPure,
  useInvalidateAfterTableMutation,
  useNoteColumn,
  useNumberFormat,
  useTenant,
  useUnitOptions,
} from "@hooks/index";
import {
  commissioningDefaultShareContentsBulkCreateCreate,
  commissioningDefaultShareContentsBulkDeleteDestroy,
  commissioningDefaultShareContentsBulkUpdatePartialUpdate,
  getCommissioningDefaultShareContentsBulkListListQueryKey,
  useCommissioningDefaultShareContentsBulkListList,
  useCommissioningDefaultShareContentsSubscriberCountsRetrieve,
  useCommissioningShareTypeVariationTargetWeightsList,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningDefaultShareContentsBulkListListParams,
  CommissioningDefaultShareContentsSubscriberCountsRetrieveParams,
  CommissioningShareTypeVariationTargetWeightsListParams,
  DefaultShareContentRequest,
  ShareTypeVariationTargetWeight,
} from "@shared/api/generated/models";
import { ShareTypeEnum } from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { YearSelector } from "@shared/selectors";
import {
  EditableTable,
  gatedByPermission,
  RowSaveRefused,
  wrapApiFunctions,
  isNewRow,
} from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable";
import {
  ExplainerText,
  PageHeader,
  PastWarningMessage,
  ToolTipIcon,
  ViewToggle,
} from "@shared/ui";
import {
  editableOnlyOnCreate,
  formatShareAmount,
  isYearInPast,
  mondayOfIsoWeek,
  toApiDate,
} from "@shared/utils";
import { widthForNames } from "@shared/utils/nameColumnWidth";
import { useQueryClient } from "@tanstack/react-query";
import type { FormInstance } from "antd";
import dayjs from "dayjs";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { fitsPackingStep, packingStep } from "../utils/packingStep";
import {
  deliveryWeekNumbers,
  suggestPerShareAmounts,
  type VariationWeightCount,
} from "../utils/planningWeightSplit";

/** A row's delivery weeks as blocks on a line of the year's weeks. */
function DeliveryWeeksTimeline({ record }: { record: TableRecord }) {
  if (!record.range_1 || !record.range_2) return null;

  const startWeek = parseInt(String(record.range_1));
  const endWeek = parseInt(String(record.range_2));

  if (isNaN(startWeek) || isNaN(endWeek)) return null;

  const actualWeeks = deliveryWeekNumbers(startWeek, endWeek, {
    onlyOdd: Boolean(record.only_odd_weeks),
    onlyEven: Boolean(record.only_even_weeks),
    onlyEveryThree: Boolean(record.only_every_three_weeks),
  });

  const weekWidth = 10;
  const padding = 4;

  return (
    <div className="delivery-weeks-timeline">
      {actualWeeks.map((week) => {
        const position = (week - 1) * weekWidth + padding / 2;
        return (
          <div
            key={week}
            style={{
              position: "absolute",
              left: `${position}px`,
              width: `${weekWidth}px`,
              height: "8px",
              top: "1px",
              backgroundColor: "var(--color-success)",
              borderRadius: "1px",
            }}
          />
        );
      })}
    </div>
  );
}

/** Long-term planning input direction: enter the per-share amount and read the
 *  total (``per_share``, the classic view), or enter a target total + weeks and
 *  get a suggested per-share split (``total``, the reverse view). */
type PlanningMode = "per_share" | "total";

interface PlanningShareContentLongTermBaseProps {
  shareOption: ShareTypeEnum;
  // Boolean article-list flags (e.g. ``is_active``, ``get_price_info``), typed
  // like ``PlanningShareContentBase`` so both can share a dispatcher.
  shareArticleFilters: Record<string, boolean>;
  pageTitle: string;
  explainerKey: string;
  /** Title the article column generically ("Artikel") instead of
   *  "Gemüse / Obst" — used by the additional-share planners (honey, etc.),
   *  where the harvest framing doesn't fit. */
  genericArticleColumn?: boolean;
  /** Whether the reverse total-amount input mode
   *  (``commissioning.planning_long_term.mode_total``) — target total →
   *  suggested per-share split — is offered. Only share types that plan
   *  complexly (``needs_complex_planning``) get the toggle; simple ones show
   *  the classic per-share view only. Defaults to off. */
  allowTotalMode?: boolean;
}

/** A size's target weight from one week to another. */
interface TargetWeightWindow {
  validFrom: string;
  validUntil: string | null;
  weight: number;
}

type SizeWeightCount = Omit<VariationWeightCount, "targetWeight"> & {
  validFrom: string;
  validUntil: string | null;
  targetWeights: TargetWeightWindow[];
};

/** The target weight windows of one size, from a share option's list. */
function targetWeightWindows(
  rows: ShareTypeVariationTargetWeight[] | undefined,
  variationId: string,
): TargetWeightWindow[] {
  return (rows ?? [])
    .filter((row) => row.share_type_variation === variationId)
    .map((row) => ({
      validFrom: row.valid_from,
      validUntil: row.valid_until ?? null,
      weight: Number(row.target_weight),
    }));
}

/** A row's delivery weeks, and each size's weight-split input with the weeks of
 *  them it runs in — a size replaced during the year shares the row's weeks
 *  with its successor — and its mean target weight in those weeks. */
function weightCountsForRow(
  row: Record<string, unknown>,
  year: number,
  sizes: SizeWeightCount[],
): { weeks: number; sizes: (VariationWeightCount & { weeks: number })[] } {
  const weeks = deliveryWeekNumbers(row.range_1 as number, row.range_2 as number, {
    onlyOdd: Boolean(row.only_odd_weeks),
    onlyEven: Boolean(row.only_even_weeks),
    onlyEveryThree: Boolean(row.only_every_three_weeks),
  });
  const mondays = weeks.map((week) => toApiDate(mondayOfIsoWeek(year, week))!);
  // ISO dates compare as strings.
  const holdsOn = (window: { validFrom: string; validUntil: string | null }, monday: string) =>
    window.validFrom <= monday && (!window.validUntil || window.validUntil >= monday);
  return {
    weeks: weeks.length,
    sizes: sizes.map(({ targetWeights, ...size }) => {
      const sizeMondays = mondays.filter((monday) => holdsOn(size, monday));
      // The mean runs over the weeks with a target, so a week without one
      // counts at the others' mean; the weeks count stays every week.
      const weights = sizeMondays.flatMap((monday) =>
        targetWeights.filter((window) => holdsOn(window, monday)).map((window) => window.weight),
      );
      return {
        ...size,
        weeks: sizeMondays.length,
        targetWeight: weights.length
          ? weights.reduce((sum, weight) => sum + weight, 0) / weights.length
          : null,
      };
    }),
  };
}

/** What a row's per-share amounts add up to over its delivery weeks. */
function totalOfAmounts(
  row: Record<string, unknown>,
  year: number,
  sizes: SizeWeightCount[],
): number {
  return weightCountsForRow(row, year, sizes).sizes.reduce((total, size) => {
    const amount = Number(row[variationAmountKey(size.variationId)] ?? 0);
    return Number.isFinite(amount)
      ? total + size.subscriberCount * amount * size.weeks
      : total;
  }, 0);
}

/** Whether a row names a total and the weeks to split it over. A half-typed
 *  row doesn't, so its amounts stay while the office types. */
function hasSplitInput(row: Record<string, unknown>): boolean {
  const firstWeek = Number(row.range_1);
  return (
    Number(row._target_total) > 0 &&
    firstWeek > 0 &&
    Number(row.range_2) >= firstWeek
  );
}

/** Refuses a row without an amount above 0 for any size: saving it would
 *  delete the plan stored for the article. */
function refuseRowWithoutAmounts(row: Record<string, unknown>, message: string) {
  const hasAmount = Object.entries(row).some(
    ([key, value]) => key.startsWith("amount_") && Number(value) > 0,
  );
  if (!hasAmount) throw new RowSaveRefused(message, { _target_total: message });
}

/** Stands in for the total of a row whose target total hands out nothing. */
function CannotSplitHint() {
  const { t } = useTranslation();
  return (
    <>
      <span className="text-hint">
        {t("commissioning.planning_long_term.cannot_split")}
      </span>{" "}
      <ToolTipIcon title={t("commissioning.planning_long_term.cannot_split_hint")} />
    </>
  );
}

/** One amount column per size running in the planned year, headed by the size
 *  and, when it runs only part of the year, by its weeks. An amount the
 *  article's packing step doesn't divide is marked. */
function useSizeAmountColumns(
  yearShareTypeVariations: YearShareTypeVariation[],
  shareArticles: ShareArticleOption[],
): EditableColumnConfig<TableRecord>[] {
  const { t } = useTranslation();
  const { format } = useNumberFormat();
  return useMemo(() => {
    const articleById = new Map(
      shareArticles.map((article) => [article.value, article]),
    );
    return yearShareTypeVariations.map(
      ({ variation, weeksLabel }): EditableColumnConfig<TableRecord> => ({
        title: (
          <>
            {getShareTypeVariationSizeLabelPure(
              variation.size,
              t,
              variation.size_name,
            )}
            {/* The space keeps the size and its weeks apart in the
                column's accessible name and its inputs' labels. */}
            {weeksLabel && " "}
            {weeksLabel && <div className="text-xs">{weeksLabel}</div>}
          </>
        ),
        // dataIndex AND key must be the SAME wire field. The default-share
        // backend keys amounts by variation id as `amount_<id>` (there is no
        // day axis here).
        dataIndex: variationAmountKey(variation.id!),
        inputType: "positive_decimal3",
        key: variationAmountKey(variation.id!),
        align: "center",
        width: widthForNames("5em", [variation.size_name]),
        className: "column-group-start",

        render: (value: unknown, record: TableRecord) => {
          if (value === null || value === undefined || value === "")
            return "";

          const numValue = parseFloat(String(value));
          if (isNaN(numValue)) return String(value);

          const unit = record.unit as string;
          const shown = formatShareAmount(numValue, unit, format);
          const step = packingStep(
            articleById.get(String(record.share_article)),
            unit,
          );

          return fitsPackingStep(numValue, step) ? (
            shown
          ) : (
            <OffStepAmount step={step} unit={unit}>
              {shown}
            </OffStepAmount>
          );
        },
      }),
    );
  }, [yearShareTypeVariations, shareArticles, t, format]);
}

export default function PlanningShareContentLongTermBase({
  shareOption,
  shareArticleFilters,
  pageTitle,
  explainerKey,
  genericArticleColumn = false,
  allowTotalMode = false,
}: PlanningShareContentLongTermBaseProps) {
  // The plan is kept by ISO year: on 1 January 2027, week 53 of 2026 still runs.
  const [selectedYear, setSelectedYear] = useState(() => dayjs().isoWeekYear());
  const [mode, setMode] = useState<PlanningMode>("per_share");
  // The toggle can be hidden (simple share types); force per-share then, so a
  // stale "total" can never leak the reverse columns when it's not offered.
  const effectiveMode: PlanningMode = allowTotalMode ? mode : "per_share";
  const isPast = useMemo(() => isYearInPast(selectedYear), [selectedYear]);
  const queryClient = useQueryClient();

  const { t } = useTranslation();
  const { format } = useNumberFormat();
  const { isOffice } = useRoles();
  const permissions = useMemo(
    () => gatedByPermission(!isPast && isOffice),
    [isPast, isOffice],
  );
  const { getUnitLabel } = useUnitOptions();

  const { shareArticles } = useShareArticles(shareArticleFilters);
  const { noteColumn } = useNoteColumn();
  // The seller only applies to purchased articles, so the column is editable
  // only when the row's currently-selected share_article is_purchased.
  const purchasedArticleIds = useMemo(
    () =>
      new Set(
        shareArticles
          .filter((article) => article.is_purchased)
          .map((article) => String(article.value)),
      ),
    [shareArticles],
  );
  const sellerColumnOverrides = useMemo(
    () => ({
      disabled: (record: TableRecord) =>
        !purchasedArticleIds.has(String(record.share_article)),
    }),
    [purchasedArticleIds],
  );
  const sellerColumn = useSellerColumn({
    overrides: sellerColumnOverrides,
  });
  // A farm that buys nothing in has no seller to name.
  const hasPurchases = useTenant().getSetting("has_purchases", true) !== false;

  const listParams = useMemo(
    (): CommissioningDefaultShareContentsBulkListListParams => ({
      year: selectedYear,
      share_option: shareOption,
    }),
    [selectedYear, shareOption],
  );

  const { data: rawData, isFetching, isError } =
    useCommissioningDefaultShareContentsBulkListList(listParams);
  const data = useMemo(
    () => (rawData ?? []) as unknown as TableRecord[],
    [rawData],
  );

  const invalidateData = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey:
        getCommissioningDefaultShareContentsBulkListListQueryKey(listParams),
    });
  }, [queryClient, listParams]);

  // Stop reorder-on-save — see ``useInvalidateAfterTableMutation``.
  const { onSaveSuccess, onDeleteSuccess } =
    useInvalidateAfterTableMutation(invalidateData);

  // A save leaves the list as it was, so switching the mode reads it again.
  const switchMode = (nextMode: PlanningMode) => {
    setMode(nextMode);
    invalidateData();
  };

  const customSave = useCallback(
    (transformedData: Record<string, unknown>) => {
      if (effectiveMode === "total") {
        refuseRowWithoutAmounts(transformedData, t("errors.default_share_content.no_amounts"));
      }
      // ``_target_total`` is a UI-only field driving the total-amount mode's
      // (``commissioning.planning_long_term.mode_total``) suggestion — never
      // persisted. The backend keys amounts by variation id (``amount_<id>``),
      // so strip it from the payload rather than let it ride along. (The
      // resulting total is derived for display only, not stored.)
      const { _target_total, ...rest } = transformedData;
      void _target_total;

      return {
        ...rest,
        year: selectedYear,
        share_option: shareOption,
      };
    },
    [selectedYear, shareOption, effectiveMode, t],
  );

  const customEdit = useCallback((record: TableRecord, form: FormInstance) => {
    if (isNewRow(record)) {
      const defaultValues = {
        size: "M",
        note: "",
        only_odd_weeks: false,
        only_even_weeks: false,
        only_every_three_weeks: false,
      };

      form.setFieldsValue(defaultValues);
      return { ...record, ...defaultValues };
    }

    return record;
  }, []);

  const yearShareTypeVariations = useYearShareTypeVariations(
    selectedYear,
    shareOption,
  );
  const shareTypeVariations = useMemo(
    () => yearShareTypeVariations.map(({ variation }) => variation),
    [yearShareTypeVariations],
  );

  // Reverse total-amount mode
  // (``commissioning.planning_long_term.mode_total``) only: the per-variation
  // active-subscriber snapshot the forward ``needed_amount`` uses, fetched once
  // so the split can run entirely client-side. Skipped in the forward view.
  const { data: subscriberCounts, isLoading: countsLoading, isLoadingError: countsFailed, refetch: refetchCounts } =
    useCommissioningDefaultShareContentsSubscriberCountsRetrieve(
      {
        year: selectedYear,
        share_option: shareOption,
      } as CommissioningDefaultShareContentsSubscriberCountsRetrieveParams,
      { query: { enabled: effectiveMode === "total" } },
    );
  const { data: targetWeights, isLoading: weightsLoading, isLoadingError: weightsFailed, refetch: refetchWeights } =
    useCommissioningShareTypeVariationTargetWeightsList(
      { share_option: shareOption } as CommissioningShareTypeVariationTargetWeightsListParams,
      { query: { enabled: effectiveMode === "total" } },
    );
  // A query switched off with the mode keeps the error of its last load.
  const splitInputsFailed = effectiveMode === "total" && (countsFailed || weightsFailed);
  const retryFailedLoads = () => {
    if (isError) invalidateData();
    if (countsFailed) void refetchCounts();
    if (weightsFailed) void refetchWeights();
  };
  // Without either, as after a failed request, nothing says whether a total
  // can be split.
  const splitInputsLoaded = Boolean(subscriberCounts && targetWeights);

  // The target weights and subscriber count per size: the weight split's inputs.
  const variationWeightCounts = useMemo<SizeWeightCount[]>(
    () =>
      shareTypeVariations.map((variation) => ({
        variationId: String(variation.id),
        targetWeights: targetWeightWindows(targetWeights, String(variation.id)),
        subscriberCount: Number(subscriberCounts?.[String(variation.id)] ?? 0),
        validFrom: variation.valid_from,
        validUntil: variation.valid_until ?? null,
      })),
    [shareTypeVariations, subscriberCounts, targetWeights],
  );

  // Given the currently-edited row's target total + week range + parity, seed
  // the per-share amount cells with the weight-split suggestion and the live
  // "≈ tatsächlich" preview. The office can still tweak any cell before saving.
  const recomputeSuggestion = useCallback(
    (form: FormInstance) => {
      const values = form.getFieldsValue(true) as Record<string, unknown>;
      if (!splitInputsLoaded || !hasSplitInput(values)) return;
      const { weeks, sizes } = weightCountsForRow(
        values,
        selectedYear,
        variationWeightCounts,
      );
      // A picked article sits in the select's field until the row is saved.
      const articleId = values.share_article ?? values.share_article_name;
      const article = shareArticles.find(
        (option) => option.value === articleId,
      );
      const result = suggestPerShareAmounts(
        Number(values._target_total),
        weeks,
        sizes,
        { floorStep: packingStep(article, values.unit as string) },
      );

      // Fill the per-share amount cells with the suggestion. The "≈ tatsächlich"
      // total is derived live in the needed_amount column's render from these
      // (registered) fields — not stored here — so it also reflects manual
      // tweaks and survives ``Form.useWatch`` (which only sees registered
      // fields, so an ad-hoc ``_actual_total`` would never propagate). A total
      // that can't be split empties every cell, or the amounts of the split
      // before would pass for its own.
      const patch: Record<string, unknown> = {};
      for (const { variationId } of variationWeightCounts) {
        if (!result.distributable) {
          patch[variationAmountKey(variationId)] = null;
        } else if (variationId in result.amountsByVariation) {
          patch[variationAmountKey(variationId)] = result.amountsByVariation[variationId];
        }
      }
      form.setFieldsValue(patch);
    },
    [variationWeightCounts, splitInputsLoaded, selectedYear, shareArticles],
  );

  const { sellers } = useSellers();

  // Picking an article seeds its unit, and the article's packing step in that
  // unit is the step of the split, so the target total is split again whenever
  // either changes.
  const splitAgainForUnit = useCallback(
    (_articleId: string, _unit: string, form: unknown) => {
      if (effectiveMode === "total") recomputeSuggestion(form as FormInstance);
    },
    [effectiveMode, recomputeSuggestion],
  );

  const { shareArticleColumn, handleUnitChange } = useShareArticleColumn({
    // Restrict selectable articles to those assigned to this share option.
    filters: { ...shareArticleFilters, share_option: shareOption },
    showFruitsAndVegs: !genericArticleColumn,
    tooltip: false,
    // Seed only the unit and the supplier on article select — no crate /
    // amount_per_pu, which would otherwise leak into the default-content
    // payload (the backend reads every ``amount_*`` key as a
    // share_type_variation id).
    autofillContext: "longtermplanning",
    sellers,
    onDefaultsApplied: splitAgainForUnit,
  });

  const { amountUnitSizeColumns } = useAmountUnitSizeColumns({
    showAmount: false,
    // A saved row's unit and size belong to its slot, as its article does: the
    // backend reads them from the slot id, so another unit is another row.
    overrides: {
      unit: { onFieldChange: handleUnitChange, disabled: editableOnlyOnCreate },
      size: { disabled: editableOnlyOnCreate },
    },
  });

  const shareTypeVariationColumns = useSizeAmountColumns(
    yearShareTypeVariations,
    shareArticles,
  );

  const columns = useMemo<EditableColumnConfig<TableRecord>[]>(
    () => [
      { ...shareArticleColumn, disabled: editableOnlyOnCreate },
      ...amountUnitSizeColumns,

      ...(effectiveMode === "total"
        ? ([
            {
              title: <>{t("commissioning.planning_long_term.target_total")}</>,
              dataIndex: "_target_total",
              key: "_target_total",
              inputType: "positive_decimal2",
              align: "center",
              width: "9em",
              className: "column-group-start",
              // Locale-format the displayed value (never leak the canonical
              // "." separator). Transient/UI-only, so usually blank outside
              // the active edit.
              render: (value: unknown) => {
                if (value == null || value === "") return "";
                const numeric = Number(value);
                return Number.isFinite(numeric) ? format(numeric, 2) : "";
              },
              // Re-run the weight-split whenever the target total is edited.
              onFieldChange: (
                _value: unknown,
                _record: TableRecord,
                form: FormInstance,
              ) => {
                recomputeSuggestion(form);
                return undefined;
              },
            },
          ] satisfies EditableColumnConfig<TableRecord>[])
        : []),
      {
        title: <>{t("commissioning.KW")}</>,
        dataIndex: "kw",
        key: "kw",
        width: "8em",
        className: "column-group-start",
        children: [
          {
            title: <>{t("commissioning.from")}</>,
            dataIndex: "range_1",
            key: "range_1",
            inputType: "kw",
            required: true,
            align: "center",
            className: "column-group-start",

            width: "4.5em",
            onFieldChange:
              effectiveMode === "total"
                ? (
                    _value: unknown,
                    _record: TableRecord,
                    form: FormInstance,
                  ) => {
                    recomputeSuggestion(form);
                    return undefined;
                  }
                : undefined,
          },
          {
            title: <>{t("commissioning.until")}</>,
            dataIndex: "range_2",
            key: "range_2",
            inputType: "kw",
            required: true,
            align: "center",
            width: "4.5em",
            onFieldChange:
              effectiveMode === "total"
                ? (
                    _value: unknown,
                    _record: TableRecord,
                    form: FormInstance,
                  ) => {
                    recomputeSuggestion(form);
                    return undefined;
                  }
                : undefined,
          },
        ],
      },
      {
        title: <>{t("commissioning.only_odd_weeks")}</>,
        dataIndex: "only_odd_weeks",
        key: "only_odd_weeks",
        inputType: "checkbox",
        required: false,
        align: "center",
        onFieldChange: (
          checked: unknown,
          _record: TableRecord,
          form: FormInstance,
        ) => {
          if (checked) {
            form.setFieldsValue({
              only_even_weeks: false,
              only_every_three_weeks: false,
            });
          }
          if (effectiveMode === "total") recomputeSuggestion(form);
          return undefined;
        },
      },
      {
        title: <>{t("commissioning.only_even_weeks")}</>,
        dataIndex: "only_even_weeks",
        key: "only_even_weeks",
        inputType: "checkbox",
        required: false,
        align: "center",
        onFieldChange: (
          checked: unknown,
          _record: TableRecord,
          form: FormInstance,
        ) => {
          if (checked) {
            form.setFieldsValue({
              only_odd_weeks: false,
              only_every_three_weeks: false,
            });
          }
          if (effectiveMode === "total") recomputeSuggestion(form);
          return undefined;
        },
      },
      {
        title: <>{t("commissioning.only_every_three_weeks")}</>,
        dataIndex: "only_every_three_weeks",
        key: "only_every_three_weeks",
        inputType: "checkbox",
        required: false,
        align: "center",
        onFieldChange: (
          checked: unknown,
          _record: TableRecord,
          form: FormInstance,
        ) => {
          if (checked) {
            form.setFieldsValue({
              only_odd_weeks: false,
              only_even_weeks: false,
            });
          }
          if (effectiveMode === "total") recomputeSuggestion(form);
          return undefined;
        },
      },
      {
        title: <>{t("commissioning.amount")}</>,
        dataIndex: "_amount_group",
        key: "amount",
        width: "8em",
        className: "column-group-start",

        children: [...shareTypeVariationColumns],
      },

      {
        // While a row is edited in "total" mode, ``render`` computes what the
        // per-share amounts add up to. The suggestion alone never exceeds the
        // target, because the split floors. For a saved row / the classic view
        // it shows the backend-computed ``needed_amount``.
        title: (
          <>
            {t(
              effectiveMode === "total"
                ? "commissioning.planning_long_term.actual_total"
                : "commissioning.needed_amount",
            )}
          </>
        ),
        dataIndex: "needed_amount",
        key: "needed_amount",
        inputType: "positive_integer",
        className: "column-group-start",

        required: false,
        disabled: true,
        readOnly: true,
        align: "center",
        width: "10em",
        render: (_, record) => {
          const rec = record as Record<string, unknown>;
          // While a row is edited in total mode (it carries the UI-only
          // ``_target_total``), compute the resulting total LIVE from the
          // current per-share amounts × subscribers × weeks — so it reflects
          // the suggestion AND any manual tweak. Otherwise show the
          // backend-computed ``needed_amount``.
          const isEditingTotal =
            effectiveMode === "total" &&
            rec._target_total != null &&
            rec._target_total !== "";
          if (isEditingTotal) {
            const total = totalOfAmounts(rec, selectedYear, variationWeightCounts);
            if (total <= 0) {
              return splitInputsLoaded && hasSplitInput(rec) ? <CannotSplitHint /> : "";
            }
            return (
              <>
                {format(total, 0)} {getUnitLabel(record.unit as string)}
              </>
            );
          }
          const value = Number(record.needed_amount);
          if (!Number.isFinite(value)) return "";
          return (
            <>
              {format(value, 0)} {getUnitLabel(record.unit as string)}
            </>
          );
        },
      },
      ...(hasPurchases ? [sellerColumn] : []),

      {
        title: "",
        dataIndex: "timeline",
        key: "timeline",
        align: "center",
        width: "40em",
        disabled: true,
        readOnly: true,
        render: (_: unknown, record: TableRecord) => (
          <DeliveryWeeksTimeline record={record} />
        ),
      },
      noteColumn,
    ],
    [
      shareArticleColumn,
      amountUnitSizeColumns,
      shareTypeVariationColumns,
      sellerColumn,
      hasPurchases,
      noteColumn,
      t,
      format,
      getUnitLabel,
      effectiveMode,
      recomputeSuggestion,
      variationWeightCounts,
      splitInputsLoaded,
      selectedYear,
    ],
  );

  const apiFunctions = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<DefaultShareContentRequest & TableRecord>({
        create: (data) => commissioningDefaultShareContentsBulkCreateCreate(data),
        update: (id, data) =>
          commissioningDefaultShareContentsBulkUpdatePartialUpdate(id, data),
        delete: (id) => commissioningDefaultShareContentsBulkDeleteDestroy(id),
      }),
    [],
  );

  return (
    <div>
      <PageHeader title={pageTitle} />
      <YearSelector
        selectedYear={selectedYear}
        setSelectedYear={setSelectedYear}
      />
      <div className="mt-2em">
        {allowTotalMode && (
          <ViewToggle
            aria-label={t("commissioning.planning_long_term.mode_label")}
            value={mode}
            onChange={switchMode}
            options={[
              {
                value: "per_share",
                label: t("commissioning.planning_long_term.mode_per_share"),
              },
              {
                value: "total",
                label: t("commissioning.planning_long_term.mode_total"),
              },
            ]}
          />
        )}
      </div>

      {isPast && (
        <PastWarningMessage>{t("table.past_week_readonly")}</PastWarningMessage>
      )}

      <EditableTable
        // The route keeps this page mounted across share options.
        key={`${shareOption}-${selectedYear}-${effectiveMode}`}
        columns={columns}
        apiFunctions={apiFunctions}
        focusIndex="share_article_name"
        initialData={data}
        // A total typed before the split's inputs are there would stay unsplit.
        loading={isFetching || countsLoading || weightsLoading}
        loadError={isError || splitInputsFailed}
        onRetry={retryFailedLoads}
        onSaveSuccess={onSaveSuccess}
        onDeleteSuccess={onDeleteSuccess}
        customSave={customSave}
        customEdit={customEdit}
        keyboardAddShortcut={true}
        uniqueCheck={["share_article", "unit", "size"]}
        uniqueCheckMessage={t(
          "validation.unique.share_article_unit_size_must_be_unique",
        )}
        permissions={permissions}
      />

      <AddShareArticleEntry
        disabled={isPast}
        // Additional shares such as bread or honey are mostly bought in.
        defaultValues={genericArticleColumn ? { is_purchased: true } : undefined}
      />

      <ExplainerText>{t(explainerKey)}</ExplainerText>
    </div>
  );
}
