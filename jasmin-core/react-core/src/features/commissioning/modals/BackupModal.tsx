import { Modal } from "antd";
import ModalCloseFooter from "@shared/modals/ModalCloseFooter";
import type { Key, ReactNode } from "react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { commissioningHarvestSharePlanningBackupUpdate } from "@shared/api/generated/commissioning/commissioning";
import type { HarvestSharePlanningBackupRequest } from "@shared/api/generated/models/harvestSharePlanningBackupRequest";
import { useRoles } from "@shared/auth";
import {
  useNumberFormat,
  useVegetableSizeOptions,
  useUnitOptions,
  getShareTypeVariationSizeLabelPure,
} from "@hooks/index";
import { formatShareAmount } from "@shared/utils";
import { widthForNames } from "@shared/utils/nameColumnWidth";
import {
  amountColumnCount,
  dayCellKeys,
  dayCellTier,
  dayVariationKey,
  parseDayVariationKey,
  spreadWeekAmounts,
  useShareArticles,
  usePlanningAxes,
  variationColumnKey,
  WEEK_PLANNING_MODE,
  weekCellKey,
} from "@features/commissioning/hooks";
import type { DeliveryDay } from "@features/commissioning/hooks/columns/useDeliveryDayColumns";
import { backupPlanningMode } from "@features/commissioning/utils/backupPlanningMode";
import { gatedByPermissionOnlyEdit } from "@shared/tables/tablePermissions";
import type { ShareTypeVariationOption } from "@features/commissioning/hooks/useShareTypeVariations";
import { EditableTable, wrapApiFunctions } from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  SelectOption,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { LoadingState } from "@shared/ui";

interface BackupDataRecord extends TableRecord {
  share_article_name?: string;
  unit?: string;
  size?: string;
  [key: string]: unknown;
}

interface BackupModalProps {
  open: boolean;
  onClose: () => void;
  data: BackupDataRecord | null;
  year: number;
  delivery_week: number;
  shareOption: string;
  onSave?: () => void;
  // Mirror the base planning table's day/variation nesting: true =
  // variation-major (size group, day children), false = day-major.
  showDaysTogether?: boolean;
  /** The planning page's mode; the backup is edited in it, or in a finer one
   *  where its amounts already differ below it (`backupPlanningMode`). */
  planningMode?: string;
  /** A past week's backup can be looked at, not changed. */
  readOnly?: boolean;
}

export default function BackupModal({
  open,
  onClose,
  data,
  year,
  delivery_week,
  shareOption,
  onSave,
  showDaysTogether = false,
  planningMode = "basic",
  readOnly = false,
}: BackupModalProps) {
  const [backupData, setBackupData] = useState<BackupDataRecord[] | null>(null);
  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const { format } = useNumberFormat();
  const { unitOptions, getUnitLabel } = useUnitOptions();
  const { vegetableSizeOptions, getVegetableSizeLabel } =
    useVegetableSizeOptions();

  const { shareArticles } = useShareArticles({
    is_harvest_share_article: true,
    is_active: true,
    is_purchased: false,
  });

  // Single source of truth for the day/variation axes — the same hook the base
  // planning page uses, so the backup grid's day and variation sets can never
  // drift from the base table (requireStations mirrors the base page's
  // get_delivery_stations:true, which drops station-less days).
  const { shareDeliveryDays, shareTypeVariations, daysLoading, variationsLoading } =
    usePlanningAxes({
      year,
      week: delivery_week,
      shareOption,
      requireStations: true,
      needTours: true,
    });

  const mode = useMemo(
    () =>
      data
        ? backupPlanningMode(planningMode, data, shareDeliveryDays, shareTypeVariations)
        : planningMode,
    [planningMode, data, shareDeliveryDays, shareTypeVariations],
  );
  const weekMode = mode === WEEK_PLANNING_MODE;

  // The editable amount cells, unprefixed: one per size for the whole week,
  // or the mode's cells of every day and size (``dayCellKeys``).
  const amountKeys = useMemo(
    () =>
      weekMode
        ? shareTypeVariations.flatMap((variation) => {
            const key = weekCellKey(shareDeliveryDays, variation.id!);
            return key === null ? [] : [key];
          })
        : shareDeliveryDays.flatMap((deliveryDay) =>
            shareTypeVariations.flatMap((variation) =>
              dayCellKeys(deliveryDay, variation.id!, mode),
            ),
          ),
    [weekMode, mode, shareDeliveryDays, shareTypeVariations],
  );
  // Read-only until the days and sizes are in, as the amounts belong to them.
  const permissions = useMemo(
    () =>
      gatedByPermissionOnlyEdit(
        isOffice && !readOnly && !daysLoading && !variationsLoading,
      ),
    [isOffice, readOnly, daysLoading, variationsLoading],
  );

  // Build the editable row ONCE per open (keyed on the backup's id), not on
  // every dependency change. `data` is a frozen snapshot from the parent
  // (setSelectedBackupData) that is never refreshed after a save; the
  // share-day / variation queries refetch under the global staleTime=0 (e.g.
  // the save invalidates them), and re-running this effect on those refetches
  // would overwrite the just-saved edit with the stale `data`. Guarding on
  // data.id keeps the in-table (onDataChange) values authoritative until the
  // modal is actually reopened. The axes load on their own, though, so an
  // amount whose day and size arrive after the row was built is filled in
  // from `data` then, leaving the amounts the row already holds alone.
  const builtForIdRef = useRef<Key | null>(null);
  useEffect(() => {
    if (!open) {
      builtForIdRef.current = null; // reset so a reopen rebuilds from fresh data
      return;
    }
    if (!data) return;

    const amounts: Record<string, unknown> = {};
    amountKeys.forEach((key) => {
      const backupKey = `backup_${key}`;
      amounts[backupKey] = data[backupKey] || 0;
    });

    if (builtForIdRef.current === (data.id as Key)) {
      setBackupData((rows) =>
        rows?.some((row) => Object.keys(amounts).some((key) => !(key in row)))
          ? rows.map((row) => ({ ...amounts, ...row }))
          : rows,
      );
      return;
    }
    builtForIdRef.current = data.id as Key;

    setBackupData([
      {
        id: data.id,
        key: data.id as Key,
        backup_share_article: data.backup_share_article,
        backup_share_article_name: data.backup_share_article_name,
        backup_unit: data.backup_unit,
        backup_size: data.backup_size,
        ...amounts,
      },
    ]);
  }, [open, data, amountKeys]);

  const handleDataChange = useCallback((newData: TableRecord[]) => {
    setBackupData(newData as BackupDataRecord[]);
  }, []);

  const columns = useMemo(() => {
    const baseColumns: EditableColumnConfig<TableRecord>[] = [
      {
        title: t("commissioning.vegetable"),
        dataIndex: "backup_share_article_name",
        key: "backup_share_article_name",
        inputType: "select",
        width: "15em",
        options: shareArticles as unknown as SelectOption[],
        foreignKey: {
          valueField: "backup_share_article",
          displayField: "backup_share_article_name",
        },
        // The unit so far belongs to the article picked before, so an article
        // without a default unit empties it.
        onFieldChange: (articleId) => ({
          backup_unit:
            shareArticles.find((article) => article.value === articleId)
              ?.default_movement_unit ?? null,
        }),
      },
      {
        title: t("commissioning.unit"),
        dataIndex: "backup_unit",
        key: "backup_unit",
        inputType: "select",
        required: false,
        align: "center",
        fixed: true,
        options: unitOptions,
        render: (value: unknown) => getUnitLabel(value as string),
      },
      {
        title: t("commissioning.size"),
        dataIndex: "backup_size",
        key: "backup_size",
        inputType: "select",
        required: false,
        width: "7em",
        align: "center",
        fixed: true,
        options: vegetableSizeOptions,
        render: (value: unknown) => getVegetableSizeLabel(value as string),
      },
    ];

    // The amounts are counted in the backup's unit; a backup without its own
    // unit takes the planned one.
    const renderBackupCell = (value: unknown, record: TableRecord) => {
      const numValue = Number(value);
      if (isNaN(numValue) || numValue === 0) return "";
      const unit = (record.backup_unit as string | null | undefined) || data?.unit;
      return formatShareAmount(numValue, unit, format);
    };
    // Match the base table's size label.
    const variationTitle = (variation: ShareTypeVariationOption): ReactNode =>
      getShareTypeVariationSizeLabelPure(variation.size, t, variation.size_name);

    // ``columnsPerSize`` is how many amount columns the size's header spans.
    const amountColumn = (
      key: string,
      title: ReactNode,
      variation: ShareTypeVariationOption,
      columnsPerSize = 1,
    ): EditableColumnConfig<TableRecord> => ({
      title,
      dataIndex: `backup_${key}`,
      key: `backup_${key}`,
      inputType: "positive_decimal3",
      align: "center",
      width: widthForNames("6em", [variation.size_name], {
        columns: columnsPerSize,
      }),
      render: renderBackupCell,
    });

    // One (day, size) cell: a leaf, or a group of the day's tour or station
    // leaves where the mode plans the day per tour or station.
    const dayVariationColumn = (
      deliveryDay: DeliveryDay,
      variation: ShareTypeVariationOption,
      title: ReactNode,
    ): EditableColumnConfig<TableRecord> => {
      const dayId = deliveryDay.id!;
      const variationId = variation.id!;
      const tier = dayCellTier(deliveryDay, mode);
      const columnsPerSize = amountColumnCount(
        showDaysTogether ? shareDeliveryDays : [deliveryDay],
        variationId,
        mode,
      );
      if (tier === "bare") {
        return amountColumn(
          dayVariationKey({ dayId, variationId }),
          title,
          variation,
          columnsPerSize,
        );
      }
      return {
        title,
        dataIndex: dayVariationKey({ dayId, variationId, prefix: "backup_" }),
        key: dayVariationKey({ dayId, variationId, prefix: "backup_" }),
        align: "center",
        children:
          tier === "tour"
            ? (deliveryDay.used_tours ?? []).map((tour) =>
                amountColumn(
                  dayVariationKey({ dayId, variationId, tour }),
                  `T${tour}`,
                  variation,
                  columnsPerSize,
                ),
              )
            : (deliveryDay.delivery_stations ?? []).map((station) =>
                amountColumn(
                  dayVariationKey({ dayId, variationId, station: station.id }),
                  station.short_name,
                  variation,
                  columnsPerSize,
                ),
              ),
      };
    };

    // Mirror the base planning table's layout so the backup grid matches it
    // column-for-column: one cell per size for the whole week, or the days
    // grouped under each size (``showDaysTogether``) or the sizes under each
    // day.
    const amountColumns: EditableColumnConfig<TableRecord>[] = weekMode
      ? shareTypeVariations.flatMap((variation) => {
          const key = weekCellKey(shareDeliveryDays, variation.id!);
          return key === null ? [] : [amountColumn(key, variationTitle(variation), variation)];
        })
      : showDaysTogether
        ? shareTypeVariations.map(
            (variation): EditableColumnConfig<TableRecord> => ({
              title: variationTitle(variation),
              dataIndex: variationColumnKey(variation.id!, "backup_"),
              key: `backup_variation_group_${variation.id}`,
              align: "center",
              children: shareDeliveryDays.map((deliveryDay) =>
                dayVariationColumn(deliveryDay, variation, deliveryDay.label as ReactNode),
              ),
            }),
          )
        : shareDeliveryDays.map(
            (deliveryDay): EditableColumnConfig<TableRecord> => ({
              title: deliveryDay.label as ReactNode,
              dataIndex: `backup_day_${deliveryDay.id}`,
              key: `backup_day_${deliveryDay.id}`,
              align: "center",
              children: shareTypeVariations.map((variation) =>
                dayVariationColumn(deliveryDay, variation, variationTitle(variation)),
              ),
            }),
          );

    return [...baseColumns, ...amountColumns];
  }, [
    shareDeliveryDays,
    shareTypeVariations,
    shareArticles,
    unitOptions,
    vegetableSizeOptions,
    data,
    t,
    format,
    getUnitLabel,
    getVegetableSizeLabel,
    showDaysTogether,
    mode,
    weekMode,
  ]);

  const customSave = useCallback(
    (transformedData: Record<string, unknown>, record: TableRecord) => {
      const payload: Record<string, unknown> = {};

      Object.keys(transformedData).forEach((key) => {
        const parsed = parseDayVariationKey(key);
        if (parsed?.prefix === "backup_") {
          // Rebuild WITHOUT the "backup_" prefix so the backend gets the plain
          // "day_{id}_variation_{id}" (+ tour/station tier) key it stores under.
          const strippedKey = dayVariationKey({
            dayId: parsed.dayId,
            variationId: parsed.variationId,
            tour: parsed.tour,
            station: parsed.station,
          });
          // An amount the form never held — its column came after the edit
          // began — keeps the row's; a cleared one is 0.
          const amount =
            transformedData[key] === undefined ? record[key] : transformedData[key];
          payload[strippedKey] = amount || 0;
        } else if (
          key === "backup_share_article" ||
          key === "backup_unit" ||
          key === "backup_size"
        ) {
          payload[key] = transformedData[key];
        }
      });

      // A week's amount goes to every delivery day, as the planning's does.
      return weekMode
        ? spreadWeekAmounts(payload, shareDeliveryDays, shareTypeVariations)
        : payload;
    },
    [weekMode, shareDeliveryDays, shareTypeVariations],
  );

  const apiFunctions = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<HarvestSharePlanningBackupRequest & TableRecord>({
        update: (id, payload) =>
          commissioningHarvestSharePlanningBackupUpdate(id, payload),
      }),
    [],
  );

  return (
    <Modal
      title={
        data ? (
          <div>
            <div>
              {t("commissioning.backup_planning")}
              {data.share_article_name || ""} -{" "}
              {getVegetableSizeLabel(data.size as string) || ""} (
              {getUnitLabel(data.unit as string) || ""})
            </div>
          </div>
        ) : (
          ""
        )
      }
      open={open}
      onCancel={onClose}
      width={800}
      destroyOnHidden
      footer={[<ModalCloseFooter key="close" onClose={onClose} />]}
    >
      <p className="modal-intro">
        {t("commissioning.backup_modal_info")}
      </p>
      {data && backupData ? (
        <div>
          <EditableTable
            key={data.id as string}
            columns={columns}
            apiFunctions={apiFunctions}
            initialData={backupData}
            onDataChange={handleDataChange}
            customSave={customSave}
            onSaveSuccess={onSave}
            permissions={permissions}
            forceInlineMode={true}
          />
        </div>
      ) : (
        <LoadingState />
      )}
    </Modal>
  );
}
