import { useCallback, useMemo } from "react";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  useActiveShareOptions,
  useIsActiveColumn,
  useNumberFormat,
  useTenant,
  useTenantLanguageT,
  useUnitOptions,
} from "@hooks/index";
import { syncPurchasedName } from "@shared/utils";
import { useCrates } from "../useCrates";
import { usePackingStationCount } from "../usePackingStationCount";
import { useSellers } from "../useSellers";
import { useShareOptions } from "../useShareOptions";
import { useShareArticleListColumns } from "./useShareArticleListColumns";
import { isNewRow } from "@shared/tables";

// Pure row predicates — a row is harvest-only or purchase-only based on
// ``is_purchased``. Module-level so they're stable references.
const isHarvestDisabled = (record: TableRecord) => record.is_purchased === true;
const isPurchaseDisabled = (record: TableRecord) =>
  record.is_purchased === false;

const IS_ACTIVE_COLUMN_OPTIONS = { fixed: true };

interface UseShareArticleEditingArgs {
  /** The share option the list is narrowed to, or "all". */
  activeFilter: string;
  /** The prices button column; null leaves it out. */
  priceModalColumn: EditableColumnConfig<TableRecord> | null;
}

/**
 * How a share article is edited, on its list and in its edit dialog elsewhere:
 * the list's columns for the tenant's settings, and the save that turns the
 * share-option ticks into ``share_option_list`` and keeps a purchased
 * article's name in step.
 */
export function useShareArticleEditing({
  activeFilter,
  priceModalColumn,
}: UseShareArticleEditingArgs) {
  const tenantT = useTenantLanguageT();
  const { getSetting } = useTenant();
  const { format } = useNumberFormat();
  const { unitOptions, getUnitLabel } = useUnitOptions();
  const { crates } = useCrates();
  const { sellers } = useSellers();
  const { shareOptions } = useShareOptions();
  const { activeShareOptions } = useActiveShareOptions();
  const number_packing_stations = usePackingStationCount();
  const isActiveColumn = useIsActiveColumn(IS_ACTIVE_COLUMN_OPTIONS);

  const packing_mode = getSetting("packing_mode", "BOXES") as
    | "BOXES"
    | "BULK"
    | "MIXED";

  // The irrelevant side of the harvest/purchase split renders an empty cell
  // (disabled → grey background is the only cue; no "—" placeholder leaks into
  // the save payload).
  const renderHarvestNumber = useCallback(
    (decimals: number) => (value: unknown, record: TableRecord) =>
      isHarvestDisabled(record)
        ? null
        : value
          ? format(Number(value), decimals)
          : null,
    [format],
  );
  const renderPurchaseNumber = useCallback(
    (decimals: number) => (value: unknown, record: TableRecord) =>
      isPurchaseDisabled(record)
        ? null
        : value
          ? format(Number(value), decimals)
          : null,
    [format],
  );

  const visibleShareOptions = useMemo(
    () =>
      shareOptions.filter(
        (opt) =>
          (activeShareOptions as unknown as Record<string, boolean>)[
            opt.value
          ] === true,
      ),
    [shareOptions, activeShareOptions],
  );

  const customSave = useCallback(
    (transformedData: Record<string, unknown>, record: TableRecord) => {
      const share_option_list = shareOptions
        .map((opt: { value: string }) => opt.value.toLowerCase())
        .filter((key: string) => transformedData[key])
        .map((key: string) => key.toUpperCase());

      // Only a new name or bought-in flag is synced: an article in use refuses
      // any change to either, and its stored name may lack the suffix in the
      // tenant's current language.
      const isNew = isNewRow(record) || !record.id;
      const nameOrFlagChanged =
        transformedData.name !== record.name ||
        !!transformedData.is_purchased !== !!record.is_purchased;
      if (!isNew && !nameOrFlagChanged) {
        return { ...transformedData, share_option_list };
      }
      const synced = syncPurchasedName(
        (transformedData.name as string) || "",
        !!transformedData.is_purchased,
        tenantT,
      );

      return {
        ...transformedData,
        name: synced.name,
        is_purchased: synced.is_purchased,
        // Only a purchased article shows its supplier, who can't be deleted
        // while an article names them.
        ...(synced.is_purchased ? {} : { seller_1: null }),
        share_option_list,
      };
    },
    [shareOptions, tenantT],
  );

  const columns = useShareArticleListColumns({
    isActiveColumn,
    priceModalColumn,
    unitOptions,
    getUnitLabel,
    crates,
    sellers,
    visibleShareOptions,
    activeFilter,
    sells_to_resellers: getSetting("sells_to_resellers", true) as boolean,
    has_purchases: getSetting("has_purchases", true) as boolean,
    show_size_column: getSetting("show_size_column", true) as boolean,
    number_packing_stations,
    packingBulk: packing_mode === "BULK" || packing_mode === "MIXED",
    distributes_forecast_by_weight:
      getSetting("distribute_forecast_by_weight", false) === true,
    renderHarvestNumber,
    renderPurchaseNumber,
  });

  return { columns, customSave, visibleShareOptions };
}
