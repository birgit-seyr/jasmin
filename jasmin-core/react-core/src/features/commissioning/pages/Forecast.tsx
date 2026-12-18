import { AddShareArticleEntry } from "@features/commissioning/components";
import { ForecastMobileCard } from "@features/commissioning/components/mobileCards";
import {
  useAmountUnitSizeColumns,
  useFinalColumn,
  useForecastColumns,
  useOfferGroups,
  usePlots,
  useShareArticleColumn,
  useShareArticles,
  useShareTypeVariations,
  variationColumnKey,
} from "@features/commissioning/hooks";
import {
  useInvalidateAfterTableMutation,
  useIsMobile,
  useNoteColumn,
  useShareTypeVariationSizeOptions,
  useTableRowSelection,
  useTenant,
  useYearWeekState,
} from "@hooks/index";
import {
  commissioningBulkFinalizeCreate,
  commissioningForecastBulkCopyToNextWeekCreate,
  commissioningForecastCreate,
  commissioningForecastDestroy,
  commissioningForecastPartialUpdate,
  getCommissioningForecastListQueryKey,
  useCommissioningForecastList,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  BulkFinalizeRequest,
  CommissioningForecastListParams,
  Forecast as ForecastModel,
} from "@shared/api/generated/models";
import { ShareTypeEnum } from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { WeekSelector } from "@shared/selectors";
import {
  EditableTable,
  gatedByPermission,
  wrapApiFunctions,
} from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  BulkActionButton,
  ExplainerText,
  PastWarningMessage,
  ToolTipIcon,
  PageHeader,
} from "@shared/ui";
import {
  activeAtDateForWeek,
  isWeekInPast,
  mondayOfIsoWeek,
  notify,
} from "@shared/utils";
import { getErrorMessage, messageForErrorCode } from "@shared/utils/apiError";
import { useQueryClient } from "@tanstack/react-query";
import type { FormInstance } from "antd";
import { Button, Popconfirm } from "antd";
import { useCallback, useMemo } from "react";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";

const shareArticleFilters = {
  is_harvest_share_article: true,
  is_active: true,
  is_purchased: false,
};

/**
 * Copies the forecasts to the next week. The copy succeeds with a list of the
 * forecasts it skipped (already planned, or a read-only next week), so those
 * are named rather than lost behind a plain success. False when it failed.
 */
async function copyForecastsToNextWeek(
  ids: string[],
  t: TFunction,
): Promise<boolean> {
  try {
    const { errors } = await commissioningForecastBulkCopyToNextWeekCreate({
      ids,
    });
    const [firstSkip] = errors;
    if (firstSkip) {
      notify.warning(
        t("table.bulk_partial_skipped", {
          skipped: errors.length,
          total: ids.length,
          reason:
            (firstSkip.code && messageForErrorCode(firstSkip.code)) ||
            firstSkip.error,
        }),
      );
    }
    return true;
  } catch (error) {
    notify.error(getErrorMessage(error, t("commissioning.copy_failed")));
    return false;
  }
}

export default function Forecast() {
  const { selectedYear, setSelectedYear, selectedWeek, setSelectedWeek } =
    useYearWeekState();
  const isPast = useMemo(
    () => isWeekInPast(selectedYear, selectedWeek),
    [selectedYear, selectedWeek],
  );

  const queryClient = useQueryClient();
  const { t } = useTranslation();
  const { getShareTypeVariationSizeLabel } = useShareTypeVariationSizeOptions();
  const { canEdit } = useRoles();
  const permissions = useMemo(
    () => gatedByPermission(!isPast && canEdit),
    [isPast, canEdit],
  );
  const { getSetting } = useTenant();
  const isMobile = useIsMobile();

  const has_markets = getSetting("has_markets", true);
  const sells_to_resellers = getSetting("sells_to_resellers", true);

  const { shareArticles, refetch: refetchShareArticles } =
    useShareArticles(shareArticleFilters);
  const { plots, countPlots, loading: plotsLoading } = usePlots();
  const {
    offerGroups,
    offerGroupsCount,
    loading: offerGroupsLoading,
  } = useOfferGroups();

  const shareTypeVariationFilters = useMemo(() => {
    return {
      physical: true,
      active_at_date: activeAtDateForWeek(selectedYear, selectedWeek),
      // Forecast is a HARVEST forecast — ALWAYS scope to harvest-share
      // variations. The fruit-share variations are fetched separately
      // (``shareTypeVariationFiltersFruits``); the week has a fruit share of
      // its own when both lists have sizes. Without ``share_option`` the query
      // returns EVERY share option (egg / chicken / …).
      share_option: ShareTypeEnum.HARVEST_SHARE,
    };
  }, [selectedYear, selectedWeek]);
  const {
    shareTypeVariations,
    shareTypeVariationsCount,
    loading: shareTypeVariationsLoading,
  } = useShareTypeVariations(shareTypeVariationFilters);

  const shareTypeVariationFiltersFruits = useMemo(
    () => ({
      physical: true,
      active_at_date: activeAtDateForWeek(selectedYear, selectedWeek),
      share_option: ShareTypeEnum.HARVEST_SHARE_FRUIT,
    }),
    [selectedYear, selectedWeek],
  );

  const {
    shareTypeVariations: shareTypeVariationsFruits,
    shareTypeVariationsCount: shareTypeVariationsFruitsCount,
    loading: shareTypeVariationsFruitsLoading,
  } = useShareTypeVariations(shareTypeVariationFiltersFruits);
  // Fruit is a share of its own in the weeks it has sizes of its own next to
  // the harvest share's, so the selected week decides.
  const fruit_and_veg_shares_are_separate =
    shareTypeVariationsCount > 0 && shareTypeVariationsFruitsCount > 0;

  const { finalColumn } = useFinalColumn();
  const { noteColumn } = useNoteColumn({ titleKey: "commissioning.note_forecast" });

  const { amountUnitSizeColumns } = useAmountUnitSizeColumns({
    overrides: {
      unit: {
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

  const { shareArticleColumn } = useShareArticleColumn({
    filters: shareArticleFilters,
    showFruitsAndVegs: true,
    // Auto-fills ``unit`` from
    // ``share_article.default_movement_unit`` on share-article change.
    // Forecast has no amount_per_pu / crate / description columns, so the
    // other patch fields written by the "harvest" context are ignored by
    // DRF's ``ForecastSerializer`` (unknown keys are silently dropped).
    autofillContext: "harvest",
  });

  const isResellerDisabled = useCallback(
    (record: Record<string, unknown>) => {
      const article = shareArticles.find(
        (a) => a.value === record.share_article,
      );
      return (
        "is_sold_to_resellers" in (article ?? {}) &&
        (article as { is_sold_to_resellers?: boolean }).is_sold_to_resellers ===
          false
      );
    },
    [shareArticles],
  );

  // The variation, offer-group and plot columns are built from these lists, so
  // the rows wait for them too: the columns can't appear after the rows. (The
  // lists are ``[]``, never undefined, while they load.)
  const columnsReady =
    !shareTypeVariationsLoading &&
    !shareTypeVariationsFruitsLoading &&
    !offerGroupsLoading &&
    !plotsLoading;

  const {
    selectedRowKeys,
    setSelectedRowKeys,
    onSelectedRowsChange: handleRowSelectionChange,
    rowSelection: rowSelectionConfig,
  } = useTableRowSelection(
    (record: TableRecord) => record.key === -1 || isPast,
  );

  const listParams = useMemo<CommissioningForecastListParams>(
    () => ({
      year: selectedYear,
      delivery_week: selectedWeek,
      is_past: isPast,
    }),
    [selectedYear, selectedWeek, isPast],
  );

  const { data: rawData, isFetching } = useCommissioningForecastList(
    listParams,
    { query: { enabled: columnsReady } },
  );
  const data = useMemo<TableRecord[]>(
    () => (rawData ?? []).map((item) => ({ ...item, key: item.id })),
    [rawData],
  );
  const invalidateData = useCallback(() => {
    setSelectedRowKeys([]);
    void queryClient.invalidateQueries({
      queryKey: getCommissioningForecastListQueryKey(listParams),
    });
  }, [queryClient, listParams, setSelectedRowKeys]);
  const { onSaveSuccess, onDeleteSuccess } =
    useInvalidateAfterTableMutation(invalidateData);

  const customSave = useCallback(
    (transformedData: Record<string, unknown>) => {
      return {
        ...transformedData,
        year: selectedYear,
        delivery_week: selectedWeek,
      };
    },
    [selectedYear, selectedWeek],
  );

  const customEdit = useCallback(
    (record: TableRecord, form: FormInstance) => {
      if (record.key === -1) {
        const defaultValues: Record<string, unknown> = {
          size: "M",
          // New rows default to "for all"; tick the per-variation boxes too
          // (when they're shown, i.e. >1 variation) so the grid never shows a
          // ticked master over unticked variations.
          for_all_harvest_shares: true,
          ...(shareTypeVariationsCount > 1 &&
            Object.fromEntries(
              shareTypeVariations.map((v) => [
                variationColumnKey(v.id!),
                true,
              ]),
            )),
          ...(fruit_and_veg_shares_are_separate && {
            for_all_harvest_shares_fruit: true,
            ...(shareTypeVariationsFruitsCount > 1 &&
              Object.fromEntries(
                shareTypeVariationsFruits.map((v) => [
                  variationColumnKey(v.id!),
                  true,
                ]),
              )),
          }),
        };

        form.setFieldsValue(defaultValues);
        return { ...record, ...defaultValues } as TableRecord;
      }

      return record;
    },
    [
      fruit_and_veg_shares_are_separate,
      shareTypeVariations,
      shareTypeVariationsCount,
      shareTypeVariationsFruits,
      shareTypeVariationsFruitsCount,
    ],
  );

  // ── "For all" master ⇄ per-variation checkbox sync ──────────────────────
  // ``for_all_harvest_shares`` (and the fruit variant) make the backend link
  // EVERY active variation, UNION-ed with the explicit ``variation_<id>``
  // flags — so the master box and the per-variation boxes must agree, or
  // unticking a variation while "for all" stays on would still save it. Sync is
  // two-way: ticking the master ticks every variation (and unticking it unticks
  // them); unticking any variation unticks the master; re-ticking the last
  // variation re-ticks the master. (``setFieldsValue`` doesn't fire onChange,
  // so these can't loop.)
  const vegVariationKeys = useMemo(
    () => shareTypeVariations.map((v) => variationColumnKey(v.id!)),
    [shareTypeVariations],
  );
  const fruitVariationKeys = useMemo(
    () => shareTypeVariationsFruits.map((v) => variationColumnKey(v.id!)),
    [shareTypeVariationsFruits],
  );

  const onForAllVegChange = useCallback(
    (value: unknown): Record<string, unknown> =>
      Object.fromEntries(vegVariationKeys.map((key) => [key, value === true])),
    [vegVariationKeys],
  );
  const onForAllFruitChange = useCallback(
    (value: unknown): Record<string, unknown> =>
      Object.fromEntries(
        fruitVariationKeys.map((key) => [key, value === true]),
      ),
    [fruitVariationKeys],
  );
  const onVegVariationChange = useCallback(
    (
      value: unknown,
      _record: TableRecord,
      form: FormInstance,
      dataIndex: string,
    ): Record<string, unknown> | undefined => {
      if (value !== true) return { for_all_harvest_shares: false };
      const allTicked = vegVariationKeys.every((key) =>
        key === dataIndex ? true : form.getFieldValue(key) === true,
      );
      return allTicked ? { for_all_harvest_shares: true } : undefined;
    },
    [vegVariationKeys],
  );
  const onFruitVariationChange = useCallback(
    (
      value: unknown,
      _record: TableRecord,
      form: FormInstance,
      dataIndex: string,
    ): Record<string, unknown> | undefined => {
      if (value !== true) return { for_all_harvest_shares_fruit: false };
      const allTicked = fruitVariationKeys.every((key) =>
        key === dataIndex ? true : form.getFieldValue(key) === true,
      );
      return allTicked ? { for_all_harvest_shares_fruit: true } : undefined;
    },
    [fruitVariationKeys],
  );

  const shareTypeVariationColumns = useMemo<EditableColumnConfig<TableRecord>[]>(() => {
    return shareTypeVariations.map((variation) => ({
      title: (
        <>
          {t("commissioning.for_size", {
            size: getShareTypeVariationSizeLabel(variation.size, variation.size_name),
          })}
        </>
      ),
      dataIndex: variationColumnKey(variation.id!),
      inputType: "checkbox",
      key: variationColumnKey(variation.id!),
      align: "center",
      onFieldChange: onVegVariationChange,
    }));
  }, [
    shareTypeVariations,
    t,
    onVegVariationChange,
    getShareTypeVariationSizeLabel,
  ]);

  const shareTypeVariationFruitsColumns = useMemo<EditableColumnConfig<TableRecord>[]>(() => {
    return shareTypeVariationsFruits.map((variation) => ({
      title: (
        <>
          {t("commissioning.for_size", {
            size: getShareTypeVariationSizeLabel(variation.size, variation.size_name),
          })}
        </>
      ),
      dataIndex: variationColumnKey(variation.id!),
      inputType: "checkbox",
      key: variationColumnKey(variation.id!),
      align: "center",
      onFieldChange: onFruitVariationChange,
    }));
  }, [
    shareTypeVariationsFruits,
    t,
    onFruitVariationChange,
    getShareTypeVariationSizeLabel,
  ]);

  const offerGroupColumns = useMemo<EditableColumnConfig<TableRecord>[]>(() => {
    return offerGroups.map((group) => ({
      title: (
        <>
          {t("commissioning.for_offer_group", {
            offer_group_number: group.number,
          })}
        </>
      ),
      dataIndex: `offer_group_${group.id}`,
      inputType: "checkbox",
      key: `offer_group_${group.id}`,
      align: "center",
      disabled: isResellerDisabled,
    }));
  }, [offerGroups, isResellerDisabled, t]);

  const columns = useForecastColumns({
    columnsReady,
    finalColumn,
    shareArticleColumn,
    amountUnitSizeColumns,
    noteColumn,
    fruit_and_veg_shares_are_separate,
    shareTypeVariationsCount,
    shareTypeVariationColumns,
    shareTypeVariationsFruitsCount,
    shareTypeVariationFruitsColumns,
    onForAllVegChange,
    onForAllFruitChange,
    sells_to_resellers: Boolean(sells_to_resellers),
    offerGroupsCount,
    offerGroupColumns,
    isResellerDisabled,
    has_markets: Boolean(has_markets),
    countPlots,
    plots,
  });

  const nextWeekInfo = useMemo(() => {
    const nextWeekDate = mondayOfIsoWeek(
      selectedYear,
      selectedWeek,
    ).add(1, "week");
    return {
      week: nextWeekDate.isoWeek(),
      year: nextWeekDate.isoWeekYear(),
    };
  }, [selectedYear, selectedWeek]);

  const apiFunctions = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<ForecastModel & TableRecord>({
        create: (payload) => commissioningForecastCreate(payload),
        update: (id, payload) =>
          commissioningForecastPartialUpdate(id, payload),
        delete: (id) => commissioningForecastDestroy(id),
      }),
    [],
  );

  return (
    <div>
      <PageHeader title={t("commissioning.forecast")} />

      <WeekSelector
        selectedYear={selectedYear}
        setSelectedYear={setSelectedYear}
        selectedWeek={selectedWeek}
        setSelectedWeek={setSelectedWeek}
      />
      {!isPast && !isMobile && (
        <div className="bulk-actions-header">
          <strong>{t("commissioning.for_selected")}</strong>
        </div>
      )}

      {!isPast && !isMobile && (
        <div className="button-row-spaced">
          <BulkActionButton
            selectedIds={selectedRowKeys}
            apiFunction={(payload) => {
              const body: BulkFinalizeRequest = {
                model: "forecast",
                app_label: "commissioning",
                ids: payload.ids,
              };
              return commissioningBulkFinalizeCreate(body);
            }}
            buttonText={t("commissioning.finalize")}
            buttonProps={{ type: "primary" }}
            disabled={selectedRowKeys.length === 0}
            onSuccess={invalidateData}
          />
          <ToolTipIcon
            title={t("tooltip.finalize")}
            className="tooltip-icon-bulk-action"
          />
          <Popconfirm
            title={t("commissioning.confirm_forecast_copy_title")}
            description={t("commissioning.confirm_forecast_copy_message", {
              count: selectedRowKeys.length,
              nextWeek: nextWeekInfo.week,
            })}
            icon={null}
            onConfirm={async () => {
              const ids = selectedRowKeys.map(String);
              if (await copyForecastsToNextWeek(ids, t)) setSelectedRowKeys([]);
            }}
            okText={t("common.yes")}
            cancelText={t("common.cancel")}
            disabled={selectedRowKeys.length === 0}
          >
            <Button
              disabled={selectedRowKeys.length === 0}
              className="selected-rows-action-button"
              type="primary"
            >
              {t("commissioning.copy_selected_to_next_week")}
            </Button>
          </Popconfirm>
        </div>
      )}

      {isPast && (
        <PastWarningMessage>{t("table.past_week_readonly")}</PastWarningMessage>
      )}

      <EditableTable
        key={`${selectedYear}-${selectedWeek}`}
        columns={columns}
        apiFunctions={apiFunctions}
        focusIndex="share_article_name"
        initialData={data}
        onSaveSuccess={onSaveSuccess}
        onDeleteSuccess={onDeleteSuccess}
        customSave={customSave}
        customEdit={customEdit}
        permissions={permissions}
        uniqueCheck={["share_article", "unit", "size"]}
        uniqueCheckMessage={t(
          "validation.unique.share_article_unit_size_must_be_unique",
        )}
        rowSelection={!isPast && !isMobile ? rowSelectionConfig : undefined}
        onSelectedRowsChange={handleRowSelectionChange}
        selectedRowKeys={selectedRowKeys}
        loading={isFetching || !columnsReady}
        keyboardAddShortcut={true}
        renderMobileCard={(
          record: TableRecord,
          onEdit: ((r: TableRecord) => void) | undefined,
        ) => (
          <ForecastMobileCard
            key={String(record.key)}
            record={record}
            onEdit={onEdit}
          />
        )}
      />
      <AddShareArticleEntry
        disabled={isPast}
        onSuccess={() => refetchShareArticles()}
      />

      {!isMobile && (
        <ExplainerText title={t("common.info")}>
          {t("explainers.forecast")}
        </ExplainerText>
      )}
    </div>
  );
}
