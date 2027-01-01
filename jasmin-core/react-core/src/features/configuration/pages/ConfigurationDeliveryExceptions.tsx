import dayjs from "dayjs";
import { useCallback, useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningDeliveryExceptionPeriodsCreate,
  commissioningDeliveryExceptionPeriodsDestroy,
  commissioningDeliveryExceptionPeriodsPartialUpdate,
  useCommissioningDeliveryExceptionPeriodsList,
} from "@shared/api/generated/commissioning/commissioning";
import type { DeliveryExceptionPeriod } from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import {
  EditableTable,
  isUnprotectedRow,
  permissionsWithDeletable,
  wrapApiFunctions,
} from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  SelectOption,
  TablePermissions,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { DateRangeStatusLegend, ExplainerText, PageHeader } from "@shared/ui";
import {
  useInvalidateAfterTableMutation,
  useNoteColumn,
  useShareTypeVariationSizeOptions,
  useVariationLabel,
} from "@hooks/index";
import { useActiveStatusColumn } from "@hooks/columns/useActiveStatusColumn";
import { useTimeBoundColumns } from "@hooks/columns/useTimeBoundColumns";
import OpenShareTypeVariationsButton from "@features/commissioning/components/OpenShareTypeVariationsButton";
import { useShareTypeVariations } from "@features/commissioning/hooks";
import { isoWeekRangeLabel } from "@shared/utils";
import { widthForNames, withSizeName } from "@shared/utils/nameColumnWidth";

/**
 * "Lieferpausen" — per-ShareTypeVariation delivery-exception periods. During a
 * pause no ShareDelivery is materialised (hence no production demand and, since
 * billing is delivery-driven, no billing). Creating / editing / deleting a
 * period resyncs already-confirmed subscriptions' future deliveries backend-side.
 *
 * Reuses the shared TimeBound columns (valid_from Monday-only / valid_until
 * Sunday-only) + the active-status indicator, so the whole-week bounds and the
 * active/upcoming/expired badge behave exactly like every other TimeBound table.
 */
export default function ConfigurationDeliveryExceptions() {
  const { t } = useTranslation();
  const variationLabel = useVariationLabel();
  const { getShareTypeVariationSizeLabel } = useShareTypeVariationSizeOptions();
  const { isOffice } = useRoles();
  // A started (active/past) pause is frozen — the backend rejects edit/delete
  // (is_locked), so grey out the row's edit + delete affordances here too.
  const permissions = useMemo<TablePermissions>(
    () => ({
      ...permissionsWithDeletable(isOffice),
      canEditRecord: (record) => !record.is_locked,
      canDeleteRecord: (record) =>
        isUnprotectedRow(record) && !record.is_locked,
    }),
    [isOffice],
  );

  const activeStatusColumn = useActiveStatusColumn();
  const { validFromColumn, validUntilColumn } = useTimeBoundColumns({
    overlapGroup: ["share_type_variation"],
    validFromRequired: true,
    validUntilRequired: true,
    // A delivery pause can only be scheduled going forward — the backend
    // rejects a past valid_from; this aligns the picker with that rule.
    validFromFutureOnly: true,
    // Once valid_from is picked, valid_until may only be a Sunday in the future
    // relative to it — the earliest being that week's Sunday (a one-week pause).
    // Evaluated live against the in-edit valid_from; the backend enforces the
    // same "valid_until on or after valid_from" rule.
    validUntilFloor: (record) => {
      const validFrom = record.valid_from
        ? dayjs(record.valid_from as string)
        : null;
      return validFrom ? { minDate: validFrom.add(6, "day") } : {};
    },
  });
  const { noteColumn } = useNoteColumn();

  const { shareTypeVariations } = useShareTypeVariations();
  const variationOptions = useMemo<SelectOption[]>(
    () =>
      shareTypeVariations.map((variation) => ({
        value: String(variation.value),
        label: `${variation.share_type_name ?? ""} ${getShareTypeVariationSizeLabel(variation.size, variation.size_name)}`,
      })),
    [shareTypeVariations, getShareTypeVariationSizeLabel],
  );
  const variationById = useMemo(
    () =>
      new Map(
        shareTypeVariations.map((variation) => [variation.value, variation]),
      ),
    [shareTypeVariations],
  );

  // Saves don't refetch; deletes do.
  const {
    data: periodsData,
    refetch,
    isLoading,
    isError,
  } = useCommissioningDeliveryExceptionPeriodsList();
  const data = useMemo<TableRecord[]>(
    () => (periodsData ?? []) as unknown as TableRecord[],
    [periodsData],
  );

  // The names of the pauses' sizes and of those a new pause can pick, beside
  // the button to the size or the select's arrow.
  const variationColumnWidth = useMemo(
    () =>
      widthForNames(
        "14em",
        [
          ...withSizeName(
            (periodsData ?? []).map((period) => period.share_type_variation_string),
          ),
          ...variationOptions
            .filter((option) => variationById.get(String(option.value))?.size_name)
            .map((option) => String(option.label)),
        ],
        { besideName: 3 },
      ),
    [periodsData, variationOptions, variationById],
  );

  const invalidateData = useCallback(() => {
    void refetch();
  }, [refetch]);
  const { onSaveSuccess, onDeleteSuccess } =
    useInvalidateAfterTableMutation(invalidateData);

  const apiFunctions = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<DeliveryExceptionPeriod & TableRecord>({
        create: (payload) =>
          commissioningDeliveryExceptionPeriodsCreate(payload),
        update: (id, payload) =>
          commissioningDeliveryExceptionPeriodsPartialUpdate(id, payload),
        delete: (id) => commissioningDeliveryExceptionPeriodsDestroy(id),
      }),
    [],
  );

  const columns = useMemo<EditableColumnConfig<TableRecord>[]>(
    () => [
      activeStatusColumn,
      validFromColumn,
      validUntilColumn,
      {
        // Read-only summary of which ISO weeks the valid_from/valid_until range
        // covers (bounds are whole weeks — Monday → Sunday).
        title: <>{t("commissioning.KW")}</>,
        dataIndex: "iso_weeks_covered",
        key: "iso_weeks_covered",
        width: "9em",
        align: "center",
        readOnly: true,
        hideInModal: true,
        render: (_: unknown, record: TableRecord) =>
          isoWeekRangeLabel(
            record.valid_from as string,
            record.valid_until as string,
            t("commissioning.KW"),
          ),
      },
      {
        title: <>{t("commissioning.share_type_variation")}</>,
        dataIndex: "share_type_variation_string",
        key: "share_type_variation_string",
        inputType: "select",
        required: true,
        width: variationColumnWidth,
        align: "left",
        options: variationOptions,
        foreignKey: {
          valueField: "share_type_variation",
          displayField: "share_type_variation_string",
        },
        sortable: true,
        render: (value: unknown, record: TableRecord) => {
          const variation = variationById.get(
            record.share_type_variation as string,
          );
          return (
            <>
              {variationLabel(value as string)}
              <OpenShareTypeVariationsButton
                shareTypeId={variation?.share_type}
                shareTypeName={variation?.share_type_name ?? ""}
              />
            </>
          );
        },
      },

      noteColumn,
    ],
    [
      t,
      activeStatusColumn,
      validFromColumn,
      validUntilColumn,
      variationOptions,
      variationById,
      variationColumnWidth,
      noteColumn,
      variationLabel,
    ],
  );

  return (
    <div>
      <PageHeader title={t("commissioning.delivery_exceptions")} />

      <EditableTable
        columns={columns}
        apiFunctions={apiFunctions}
        focusIndex="share_type_variation_string"
        initialData={data}
        loading={isLoading}
        loadError={isError}
        onRetry={invalidateData}
        onSaveSuccess={onSaveSuccess}
        onDeleteSuccess={onDeleteSuccess}
        permissions={permissions}
        className="custom-jasmin-table delivery-exceptions-table"
      />
      <DateRangeStatusLegend />

      <ExplainerText>
        {t("explainers.delivery_exceptions")}
      </ExplainerText>
    </div>
  );
}
