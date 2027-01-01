import { useQueryClient } from "@tanstack/react-query";
import { Button, Card, Flex, Select } from "antd";
import dayjs from "dayjs";
import { Plus } from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningShareTypesCreate,
  commissioningShareTypesDestroy,
  commissioningShareTypesPartialUpdate,
  getCommissioningShareTypesListQueryKey,
  useCommissioningShareTypesList,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningShareTypesListParams,
  ShareSize,
  ShareType,
} from "@shared/api/generated/models";
import { ShareTypeEnum } from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { EditIcon } from "@shared/icons";
import { ShareTypeVariationModal } from "@features/commissioning/modals";
import {
  EditableTable,
  gatedByPermissionOnlyEdit,
  permissionsWithDeletable,
  wrapApiFunctions,
  isNewRow,
} from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  DateRangeStatusLegend,
  ExplainerText,
  LoadFailedAlert,
  LoadingState,
  PageHeader,
  ToolTipIcon,
} from "@shared/ui";
import {
  useActiveStatusColumn,
  useCapability,
  useInvalidateAfterTableMutation,
  useShareTypeVariationSizeOptions,
  useTenant,
  useTimeBoundColumns,
  useUnassignedShareTypes,
} from "@hooks/index";
import UnassignedShareTypesCard from "@features/configuration/components/UnassignedShareTypesCard";
import { isFieldDisabled, notify } from "@shared/utils";
import { widthForNames } from "@shared/utils/nameColumnWidth";

type ShareOption = ShareTypeEnum;

type ShareTypeRecord = ShareType & TableRecord;

/** Saves a share type and answers without the fields only the list works out:
 *  an update's response holds them empty, and the table lays it over the row. */
async function updateShareType(id: string, changes: ShareTypeRecord) {
  const {
    active_sizes: _activeSizes,
    share_type_variation_sizes_in_use: _sizesInUse,
    variations_valid_until_max: _validUntilMax,
    has_open_ended_variation: _hasOpenEndedVariation,
    ...saved
  } = await commissioningShareTypesPartialUpdate(id, changes);
  return saved;
}

interface ShareTypeTableProps {
  shareOption: ShareOption;
  columns: EditableColumnConfig<TableRecord>[];
}

function ShareTypeTable({ shareOption, columns }: ShareTypeTableProps) {
  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const queryClient = useQueryClient();
  const offersShareTypes = useCapability("share_types");

  // ``permissionsWithDeletable`` gates the delete button on ``can_be_deleted``
  // (false when the ShareType has share-type variations — the PROTECT FK from
  // ShareTypeVariation). Where a host syncs the share types in, the office
  // edits them but adds and deletes none.
  const permissions = useMemo(
    () =>
      offersShareTypes
        ? permissionsWithDeletable(isOffice)
        : gatedByPermissionOnlyEdit(isOffice),
    [isOffice, offersShareTypes],
  );

  const listParams = useMemo<CommissioningShareTypesListParams>(
    () => ({ share_option: shareOption }),
    [shareOption],
  );

  const {
    data: rawData,
    isLoading,
    isError,
  } = useCommissioningShareTypesList(listParams);
  // Directional cast at the orval boundary: rows gain the table-only
  // ``key`` field.
  const data = useMemo(() => (rawData ?? []) as ShareTypeRecord[], [rawData]);

  const apiFunctions: ApiFunctions = useMemo(
    () =>
      wrapApiFunctions<ShareTypeRecord>({
        create: (data) => commissioningShareTypesCreate(data),
        update: updateShareType,
        delete: (id) => commissioningShareTypesDestroy(id),
      }),
    [],
  );

  const invalidateShareTypesList = useCallback(() => {
    void queryClient.invalidateQueries({
      queryKey: getCommissioningShareTypesListQueryKey(listParams),
    });
  }, [queryClient, listParams]);

  const { onDeleteSuccess } = useInvalidateAfterTableMutation(
    invalidateShareTypesList,
  );

  // Reload the WHOLE table on save (not just the optimistic add): creating a
  // ShareType auto-closes the open predecessor in the same share_option (sets
  // its ``valid_until`` via TimeBoundMixin succession), so a create mutates
  // ANOTHER row that the optimistic insert never reflects. Mirrors the
  // child-relations carve-out in ``useInvalidateAfterTableMutation``'s
  // docstring.
  const onSaveSuccess = invalidateShareTypesList;

  // A new share type starts with the farm's default jokers (and donation
  // jokers, where it gives them); a farm that imports its weekly share amounts
  // runs no subscriptions to skip weeks of.
  const { getSetting } = useTenant();
  const customEdit = useCallback(
    (
      record: TableRecord,
      form: { setFieldsValue: (values: Record<string, unknown>) => void },
    ) => {
      if (!isNewRow(record)) return record;
      const usesJokers =
        Boolean(getSetting("uses_jokers", true)) &&
        !getSetting("uploads_weekly_share_amount", false);
      const usesDonationJokers =
        usesJokers && Boolean(getSetting("uses_donation_jokers", false));
      const defaultValues = {
        amount_of_jokers: usesJokers
          ? Number(getSetting("default_amount_of_jokers", 4))
          : 0,
        amount_of_donation_jokers: usesDonationJokers
          ? Number(getSetting("default_amount_of_additional_donation_jokers", 3))
          : 0,
      };
      form.setFieldsValue(defaultValues);
      return { ...record, ...defaultValues };
    },
    [getSetting],
  );

  const customSave = useCallback(
    (saveData: Record<string, unknown>) => {
      // Client-side joker floor: once a share type is in use
      // (``can_be_deleted === false``) its joker / donation-joker counts may
      // only be RAISED, never lowered — members already have the current count
      // allocated. Mirror the backend rejection BEFORE the request (like the
      // station-day capacity floor) so the office sees it while the row is
      // still in edit mode.
      const original = saveData.id
        ? data.find((row) => String(row.id) === String(saveData.id))
        : undefined;
      if (original?.can_be_deleted === false) {
        for (const field of [
          "amount_of_jokers",
          "amount_of_donation_jokers",
        ] as const) {
          const next = saveData[field];
          if (next == null || next === "") continue;
          if (Number(next) < Number(original[field] ?? 0)) {
            const message = t(
              "validation.amount_cannot_be_reduced_while_in_use",
            );
            notify.validationError(message);
            // Throwing aborts the save; EditableTable keeps the row in edit
            // mode so the office can pick a valid value.
            throw new Error(message);
          }
        }
      }
      return {
        ...saveData,
        share_option: shareOption,
      };
    },
    [shareOption, data, t],
  );

  // HARVEST_SHARE and HARVEST_SHARE_FRUIT are the primary harvest shares — they
  // can never be an "additional" share type (an add-on like eggs/bread), so lock
  // that checkbox in those two tables (for existing AND new rows). Every other
  // share_option keeps the normal row-status gate (``isFieldDisabled``).
  const effectiveColumns = useMemo(() => {
    const lockAdditional =
      shareOption === ShareTypeEnum.HARVEST_SHARE ||
      shareOption === ShareTypeEnum.HARVEST_SHARE_FRUIT;
    return columns.map((col) => {
      if (col.key === "is_additional_share_type" && lockAdditional) {
        return { ...col, disabled: true };
      }
      if (col.key === "active_sizes") {
        const names = data.flatMap((shareType) =>
          (shareType.active_sizes ?? []).map(({ size_name }) => size_name),
        );
        // The edit button stands beside the names.
        return {
          ...col,
          width: widthForNames(String(col.width), names, { besideName: 3 }),
        };
      }
      return col;
    });
  }, [columns, shareOption, data]);

  return (
    <>
      <EditableTable
        columns={effectiveColumns}
        apiFunctions={apiFunctions}
        initialData={data}
        loading={isLoading}
        loadError={isError}
        onRetry={invalidateShareTypesList}
        onSaveSuccess={onSaveSuccess}
        onDeleteSuccess={onDeleteSuccess}
        permissions={permissions}
        uniqueCheck={["name"]}
        uniqueCheckMessage={t("validation.unique.name")}
        customEdit={customEdit}
        customSave={customSave}
        forceInlineMode={true}
      />
      <DateRangeStatusLegend />
    </>
  );
}

interface ShareTypeVariationModalState {
  visible: boolean;
  shareType: string | null;
  shareTypeName: string;
}

export default function ConfigurationShareTypeVariations() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();

  const { getShareTypeVariationSizeLabel } = useShareTypeVariationSizeOptions();

  const { validFromColumn, validUntilColumn } = useTimeBoundColumns({
    overlapGroup: ["share_option"],
    // A share type can't end before its latest variation, and can't be closed
    // at all while a variation is open-ended (backend stranding guard).
    validUntilFloor: (record) => ({
      minDate: record.variations_valid_until_max
        ? dayjs(record.variations_valid_until_max as string)
        : null,
      blockAll: Boolean(record.has_open_ended_variation),
    }),
  });

  const getShareOptionLabel = useCallback(
    (value: string) => t(`commissioning.share_option.${value}`),
    [t],
  );

  const [shareTypeVariationModal, setShareTypeVariationModal] =
    useState<ShareTypeVariationModalState>({
      visible: false,
      shareType: null,
      shareTypeName: "",
    });

  const openShareTypeVariationModal = useCallback(
    (shareTypeId: string, shareTypeName: string) => {
      setShareTypeVariationModal({
        visible: true,
        shareType: shareTypeId,
        shareTypeName,
      });
    },
    [],
  );

  const closeShareTypeVariationModal = useCallback(() => {
    setShareTypeVariationModal({
      visible: false,
      shareType: null,
      shareTypeName: "",
    });
    // Reload the share-types table(s) on close — editing a share type's
    // variations in the modal can change what the parent table derives (e.g.
    // the "active sizes" / sizes-in-use column). The base key prefix-matches
    // every per-share_option ShareTypeTable list query.
    void queryClient.invalidateQueries({
      queryKey: getCommissioningShareTypesListQueryKey(),
    });
  }, [queryClient]);

  const handleSaveShareTypeVariations = useCallback(() => {
    closeShareTypeVariationModal();
  }, [closeShareTypeVariationModal]);

  const activeStatusColumn = useActiveStatusColumn({
    defaultSortOrder: "descend",
  });
  const { getSetting } = useTenant();
  const weeklyUpload = getSetting(
    "uploads_weekly_share_amount",
    false,
  ) as boolean;
  // Where a host syncs the share types in, it recognises them by their names,
  // sets their validity and adds none here: names and dates stay as synced, and
  // a share option without any has nothing to show.
  const offersShareTypes = useCapability("share_types");

  const shareTypeColumns = useMemo(
    () =>
      [
        activeStatusColumn,
        offersShareTypes ? validFromColumn : { ...validFromColumn, disabled: true },
        offersShareTypes ? validUntilColumn : { ...validUntilColumn, disabled: true },
        {
          title: (
            <>
              {t("commissioning.short_name")}
              <ToolTipIcon title={t("tooltip.short_name_share_type")} />
            </>
          ),
          dataIndex: "short_name",
          key: "short_name",
          inputType: "text",
          required: true,
          align: "left",
          width: "6em",
        },
        {
          title: (
            <>
              {t("commissioning.name")}
              <ToolTipIcon
                title={t(
                  offersShareTypes
                    ? "tooltip.name_share_type"
                    : "tooltip.name_share_type_synced",
                )}
              />
            </>
          ),
          dataIndex: "name",
          key: "name",
          inputType: "text",
          required: true,
          align: "left",
          width: "13em",
          disabled: !offersShareTypes,
        },
        {
          title: (
            <>
              {t("commissioning.delivery_cycle")}
              <ToolTipIcon title={t("tooltip.delivery_cycle")} />
            </>
          ),
          dataIndex: "delivery_cycle",
          key: "delivery_cycle",
          inputType: "select",
          align: "center",
          required: true,
          width: "10em",
          disabled: isFieldDisabled,
          options: [
            { label: t("commissioning.weekly"), value: "WEEKLY" },
            { label: t("commissioning.odd_weeks"), value: "ODD_WEEKS" },
            { label: t("commissioning.even_weeks"), value: "EVEN_WEEKS" },
            {
              label: t("commissioning.all_three_weeks"),
              value: "ALL_THREE_WEEKS",
            },
            {
              label: t("commissioning.all_four_weeks"),
              value: "ALL_FOUR_WEEKS",
            },
          ],
          render: (value: unknown) => {
            const option: Record<string, string> = {
              WEEKLY: t("commissioning.weekly"),
              ODD_WEEKS: t("commissioning.odd_weeks"),
              EVEN_WEEKS: t("commissioning.even_weeks"),
              ALL_THREE_WEEKS: t("commissioning.all_three_weeks"),
              ALL_FOUR_WEEKS: t("commissioning.all_four_weeks"),
            };
            const cycle = String(value ?? "");
            return option[cycle] || cycle;
          },
        },
        // Jokers are a subscription's skipped weeks; a tenant that uploads
        // its weekly share amounts runs no subscriptions.
        ...(weeklyUpload
          ? []
          : ([
              {
                title: (
                  <div className="checkbox-column-title">
                    {t("commissioning.amount_of_jokers")}
                    <ToolTipIcon title={t("tooltip.amount_of_jokers")} />
                  </div>
                ),
                dataIndex: "amount_of_jokers",
                key: "amount_of_jokers",
                inputType: "integer",
                width: "3em",
                align: "center",
                // Always editable; the "may only increase while in use" floor
                // is enforced in ``customSave`` (mirrors the capacity floor).
                render: (_: unknown, record: TableRecord) =>
                  record.amount_of_jokers == 0
                    ? "-"
                    : String(record.amount_of_jokers ?? ""),
              },
              {
                title: (
                  <div className="checkbox-column-title">
                    {t("commissioning.amount_of_donation_jokers")}
                  </div>
                ),
                dataIndex: "amount_of_donation_jokers",
                key: "amount_of_donation_jokers",
                inputType: "integer",
                align: "center",
                width: "3em",
                // Always editable; the "may only increase while in use" floor
                // is enforced in ``customSave`` (mirrors the capacity floor).
                render: (_: unknown, record: TableRecord) =>
                  record.amount_of_donation_jokers == 0
                    ? "-"
                    : String(record.amount_of_donation_jokers ?? ""),
              },
            ] satisfies EditableColumnConfig<TableRecord>[])),
        {
          title: (
            <>
              {t("commissioning.is_additional_share_type")}{" "}
              {!weeklyUpload && (
                <ToolTipIcon title={t("tooltip.is_additional_share_type")} />
              )}
            </>
          ),
          dataIndex: "is_additional_share_type",
          key: "is_additional_share_type",
          inputType: "checkbox",
          align: "center",
          // Locked once subscriptions hold the type's sizes, as the backend
          // refuses the change then; sizes alone don't lock it.
          disabled: (record: TableRecord) => Boolean(record.has_subscriptions),
        },
        {
          title: (
            <>
              {t("commissioning.needs_complex_planning")}{" "}
              <ToolTipIcon title={t("tooltip.needs_complex_planning")} />
            </>
          ),
          dataIndex: "needs_complex_planning",
          key: "needs_complex_planning",
          inputType: "checkbox",
          align: "center",
        },
        {
          title: t("commissioning.share_type_variation_sizes_in_use"),
          dataIndex: "active_sizes",
          key: "active_sizes",
          inputType: "text",
          disabled: true,
          readOnly: true,
          width: "14em",
          align: "left",
          render: (value: unknown, record: TableRecord) => {
            // A share type has sizes only once it is saved.
            if (isNewRow(record)) return null;
            const activeSizes = (value ?? []) as ShareSize[];
            return (
              <Flex justify="space-between" align="center" gap="small">
                <div>
                  {activeSizes.map(({ size, size_name }) => (
                    <div key={size}>
                      {getShareTypeVariationSizeLabel(size, size_name)}
                    </div>
                  ))}
                </div>
                <Button
                  type="primary"
                  size="small"
                  icon={<EditIcon />}
                  title={t("commissioning.configure_variations")}
                  aria-label={t("commissioning.configure_variations")}
                  onClick={() =>
                    openShareTypeVariationModal(
                      String(record.id),
                      String(
                        record.name ||
                          record.description ||
                          record.valid_from ||
                          "",
                      ),
                    )
                  }
                />
              </Flex>
            );
          },
        },
      ] satisfies EditableColumnConfig<TableRecord>[],
    [
      openShareTypeVariationModal,
      activeStatusColumn,
      validFromColumn,
      validUntilColumn,
      getShareTypeVariationSizeLabel,
      t,
      weeklyUpload,
      offersShareTypes,
    ],
  );

  const {
    data: allShareTypes,
    isError: shareTypesFailed,
    refetch: refetchShareTypes,
  } = useCommissioningShareTypesList();
  const unassignedShareTypes = useUnassignedShareTypes();
  // A share option the office starts in this visit, before its first share
  // type is saved.
  const [addedShareOptions, setAddedShareOptions] = useState<ShareOption[]>([]);
  // In the order of the generated ``ShareTypeEnum`` (the backend's
  // ShareType.share_option choices): the options with share types, and those
  // added in this visit.
  const shownShareOptions = useMemo(() => {
    const withShareTypes = new Set(
      allShareTypes?.map((shareType) => shareType.share_option),
    );
    return Object.values(ShareTypeEnum).filter(
      (option) =>
        withShareTypes.has(option) || addedShareOptions.includes(option),
    );
  }, [allShareTypes, addedShareOptions]);
  // Until the share types are known, an option may already have some.
  const addableShareOptions = offersShareTypes && allShareTypes
    ? Object.values(ShareTypeEnum).filter(
        (option) => !shownShareOptions.includes(option),
      )
    : [];

  return (
    <div>
      <PageHeader title={t("configuration.share_type_variations")} />
      <div className="mt-4em"></div>

      {unassignedShareTypes.length > 0 && (
        <UnassignedShareTypesCard shareTypes={unassignedShareTypes} />
      )}
      {addableShareOptions.length > 0 && (
        <Select
          aria-label={t("configuration.add_share_option")}
          placeholder={t("configuration.add_share_option")}
          prefix={<Plus size={16} />}
          className="add-share-option-select mb-16"
          value={null}
          options={addableShareOptions.map((option) => ({
            value: option,
            label: getShareOptionLabel(option),
          }))}
          onChange={(option: ShareOption) =>
            setAddedShareOptions((previous) => [...previous, option])
          }
        />
      )}
      {allShareTypes ? (
        shownShareOptions.map((option) => (
          <Card
            key={option}
            title={getShareOptionLabel(option)}
            className="settings-card-header mb-16"
            styles={{ body: { padding: "16px" } }}
          >
            <ShareTypeTable shareOption={option} columns={shareTypeColumns} />
          </Card>
        ))
      ) : shareTypesFailed ? (
        <LoadFailedAlert onRetry={() => void refetchShareTypes()} />
      ) : (
        <LoadingState />
      )}

      <ShareTypeVariationModal
        open={shareTypeVariationModal.visible}
        share_type={shareTypeVariationModal.shareType}
        share_type_name={shareTypeVariationModal.shareTypeName}
        onClose={closeShareTypeVariationModal}
        onSave={handleSaveShareTypeVariations}
      />
      <ExplainerText>
        {t(
          offersShareTypes
            ? "explainers.share_type_variations"
            : "explainers.share_type_variations_synced",
        )}
      </ExplainerText>
    </div>
  );
}
