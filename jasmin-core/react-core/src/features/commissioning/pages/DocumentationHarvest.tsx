import { Button } from "antd";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningBulkFinalizeCreate,
  commissioningHarvestBulkSetAsExpectedCreate,
  commissioningHarvestCreate,
  commissioningHarvestDestroy,
  commissioningHarvestPartialUpdate,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  Harvest,
} from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { DocumentationHarvestMobileCard } from "@features/commissioning/components/mobileCards";
import { ExportCsvHarvest } from "@features/commissioning/modals";
import { DownloadIcon } from "@shared/icons";
import { DaySelector, WeekSelector } from "@shared/selectors";
import { StorageSelector } from "@features/commissioning/selectors";
import { EditableTable, wrapApiFunctions, isNewRow } from "@shared/tables";
import type {
  ApiFunctions,
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  BulkActionButton,
  ExplainerText,
  MobileStack,
  PastWarningMessage,
  ToolTipIcon,
  PageHeader,
} from "@shared/ui";
import { AddShareArticleEntry } from "@features/commissioning/components";

import {
  useIsMobile,
  useNoteColumn,
  useTableRowSelection,
  useTenant,
} from "@hooks/index";
import {
  useAmountUnitSizeColumns,
  useExpectedActualColumns,
  useFinalColumn,
  useShareArticleColumn,
  useStorageDocumentationPage,
} from "@features/commissioning/hooks";
import type { DocumentationSummaryRecord } from "@features/commissioning/hooks/useDocumentationSummaryPage";
import { unitAndSizeLockedOnceSaved } from "@features/commissioning/hooks/useStorageDocumentationPage";
import { expectedHarvest } from "@features/commissioning/utils/harvestAmounts";
import { editableOnlyOnCreate } from "@shared/utils";
import { roundHalfUp } from "@shared/utils/lineNetto";

const shareArticleFilters = {
  is_active: true,
  is_purchased: false,
};

const recordedHarvest = (row: TableRecord) => row.harvest_amount;

export default function DocumentationHarvest() {
  const { isStaff } = useRoles();
  const [csvExportVisible, setCsvExportVisible] = useState(false);

  const { t } = useTranslation();
  const isMobile = useIsMobile();

  const { finalColumn } = useFinalColumn();
  const { noteColumn } = useNoteColumn();

  const { shareArticleColumn } = useShareArticleColumn({
    filters: shareArticleFilters,
    showFruitsAndVegs: true,
    autofillContext: "harvest",
  });

  const { amountUnitSizeColumns } = useAmountUnitSizeColumns({
    showAmount: false,
    overrides: unitAndSizeLockedOnceSaved,
  });

  // The harvest list rounds its amounts up to full packaging units under this
  // setting, and the expected harvest is the amount it asks for.
  const { getSetting } = useTenant();
  const roundUpToFullPU = getSetting(
    "round_up_to_full_pu_harvesting",
    false,
  ) as boolean;
  const expectedAmount = useCallback(
    (row: TableRecord) => expectedHarvest(row, roundUpToFullPU),
    [roundUpToFullPU],
  );

  const { expectedColumn, actualColumn } = useExpectedActualColumns({
    expectedKey: "theoretical_harvest",
    expectedTitleKey: "commissioning.expected_harvest",
    expectedAmount,
    actualTitleKey: "commissioning.actual_harvest",
    actualAmount: recordedHarvest,
  });

  const {
    selectedRowKeys: tickedRowKeys,
    onSelectedRowsChange: handleRowSelectionChange,
    rowSelection: rowSelectionConfig,
  } = useTableRowSelection((record: TableRecord) => isNewRow(record));

  // A storage-matched harvest row is worth showing only if it carries a plan
  // or a documented harvest. One documented as 0 counts: hidden, it would
  // still refuse a second entry of the same article that day.
  const rowHasData = useCallback(
    (item: DocumentationSummaryRecord) =>
      !!item.theoretical_harvest_amount ||
      !!item.additional_theoretical_harvest_amount ||
      item.harvest_amount != null,
    [],
  );

  // Shared year/week/day/is_past + summary query + storage selector/filter +
  // storage-stamped customSave + customEdit + remount key. Harvest-specific
  // bits (columns, mutation endpoints, bulk actions) stay below. The query is
  // gated until a storage is picked.
  const {
    selectedYear,
    setSelectedYear,
    selectedWeek,
    setSelectedWeek,
    selectedDay,
    setSelectedDay,
    isPast,
    isFetching,
    isError,
    invalidateData,
    onSaveSuccess,
    onDeleteSuccess,
    selectedStorage,
    setSelectedStorage,
    storages,
    data,
    tableKey,
    customSave,
    customEdit,
  } = useStorageDocumentationPage({
    model: "harvest",
    rowHasData,
    amountField: "harvest_amount",
  });

  // A tick outlives a change of day or storage; the buttons act only on the
  // harvests on screen.
  const selectedRowKeys = useMemo(
    () => tickedRowKeys.filter((key) => data.some((row) => row.id === key)),
    [tickedRowKeys, data],
  );

  const isLongTermStorage = useMemo(() => {
    const storage = storages.find((s) => s.id === selectedStorage);
    return storage?.is_long_term_harvest_storage ?? false;
  }, [storages, selectedStorage]);

  // Theoretical harvests are short-term-locked, so "set as expected" only makes
  // sense for the short-term harvest storage; it's disabled for any other.
  const isShortTermStorage = useMemo(() => {
    const storage = storages.find((s) => s.id === selectedStorage);
    return storage?.is_short_term_harvest_storage ?? false;
  }, [storages, selectedStorage]);

  const apiFunctions = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<Harvest & TableRecord>({
        create: (payload) => commissioningHarvestCreate(payload),
        update: (id, payload) => commissioningHarvestPartialUpdate(id, payload),
        delete: (id) => commissioningHarvestDestroy(id),
      }),
    [],
  );

  const columns = useMemo<EditableColumnConfig<TableRecord>[]>(
    () => [
      finalColumn,
      { ...shareArticleColumn, disabled: editableOnlyOnCreate },
      ...amountUnitSizeColumns,
      ...(!isLongTermStorage ? [expectedColumn] : []),
      { ...actualColumn, required: true },
      noteColumn,
    ],
    [
      finalColumn,
      shareArticleColumn,
      amountUnitSizeColumns,
      isLongTermStorage,
      expectedColumn,
      actualColumn,
      noteColumn,
    ],
  );

  // Staff can add + edit while the week isn't past; adding also needs a
  // storage to stamp on the row. Delete is additionally hidden on mobile, and
  // a row can only be deleted while it carries no recorded (or additional)
  // theoretical harvest amount.
  const permissions = useMemo(
    () => ({
      canAdd: isStaff && !isPast && selectedStorage !== null,
      canEdit: isStaff && !isPast,
      canDelete: isStaff && !isPast && !isMobile,
      canDeleteRecord: (record: TableRecord) => {
        if (isNewRow(record) || !record.id) {
          return true;
        }
        if (
          record.theoretical_harvest_amount != null &&
          record.theoretical_harvest_amount != 0
        ) {
          return false;
        }
        if (
          record.additional_theoretical_harvest_amount != null &&
          record.additional_theoretical_harvest_amount != 0
        ) {
          return false;
        }
        return true;
      },
    }),
    [isStaff, isPast, isMobile, selectedStorage],
  );

  return (
    <div>
      <PageHeader title={t("commissioning.documentation_harvest")} />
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
        />
        <StorageSelector
          selectedStorage={selectedStorage}
          setSelectedStorage={setSelectedStorage}
        />
      </MobileStack>
      {isStaff && !isPast && !isMobile && (
        <div className="bulk-actions-header">
          <strong>{t("commissioning.for_selected")}</strong>
        </div>
      )}
      {isStaff && !isPast && !isMobile && (
        <div className="button-row-spaced">
          <BulkActionButton
            selectedIds={selectedRowKeys}
            apiFunction={(payload) =>
              commissioningBulkFinalizeCreate({
                model: "harvest",
                app_label: "commissioning",
                ids: payload.ids,
              })
            }
            buttonText={t("commissioning.finalize")}
            buttonProps={{ type: "primary" }}
            disabled={selectedRowKeys.length === 0}
            onSuccess={invalidateData}
          />
          <ToolTipIcon
            title={t("tooltip.finalize")}
            className="tooltip-icon-bulk-action"
          />
          {/* The long-term storage has no expected amounts to take over. */}
          {selectedStorage && !isLongTermStorage && (
            <BulkActionButton
              selectedIds={selectedRowKeys}
              apiFunction={(payload) =>
                commissioningHarvestBulkSetAsExpectedCreate({
                  // A row without an article can't be set as expected — the
                  // button is enabled only for rows with an expected amount.
                  selectedData: payload.ids.flatMap((id) => {
                    const row = data.find((item) => item.id === id);
                    const amount = row && expectedAmount(row);
                    if (!row?.share_article || amount == null) return [];
                    return [
                      {
                        id: row.share_article,
                        // The harvested amount replaces the day's whole plan
                        // in the stock. A 0 therefore counts as well: without
                        // it, a plan the stock covers would stay in the stock
                        // as if it had been harvested.
                        theoretical_harvest_amount: roundHalfUp(
                          amount,
                          2,
                        ).toFixed(2),
                        theoretical_harvest_unit: row.unit,
                        theoretical_harvest_size: row.size,
                        year: selectedYear,
                        delivery_week: selectedWeek,
                        day_number: selectedDay ?? 0,
                        storage: selectedStorage,
                      },
                    ];
                  }),
                })
              }
              buttonText={t("commissioning.set_as_expected_harvest_for")}
              buttonProps={{ type: "primary" }}
              disabled={
                !isShortTermStorage ||
                selectedRowKeys.length === 0 ||
                selectedRowKeys.some((key) => {
                  const row = data.find((item) => item.id === key);
                  return (
                    !row ||
                    expectedAmount(row) === null ||
                    row.harvest_amount != null
                  );
                })
              }
              onSuccess={invalidateData}
              // A refusal means the list on screen is out of date.
              onError={invalidateData}
            />
          )}
        </div>
      )}
      {isPast && (
        <PastWarningMessage>{t("table.past_week_readonly")}</PastWarningMessage>
      )}
      <EditableTable
        key={tableKey}
        columns={columns}
        apiFunctions={apiFunctions}
        focusIndex="share_article_name"
        initialData={data}
        onSaveSuccess={onSaveSuccess}
        onDeleteSuccess={onDeleteSuccess}
        loading={isFetching}
        loadError={isError}
        onRetry={invalidateData}
        customSave={customSave}
        customEdit={customEdit}
        keyboardAddShortcut={true}
        permissions={permissions}
        rowSelection={
          isStaff && !isPast && !isMobile ? rowSelectionConfig : undefined
        }
        onSelectedRowsChange={handleRowSelectionChange}
        selectedRowKeys={selectedRowKeys}
        uniqueCheck={["share_article", "unit", "size"]}
        uniqueCheckMessage={t(
          "validation.unique.share_article_unit_size_must_be_unique",
        )}
        renderMobileCard={(
          record: TableRecord,
          onEdit: ((r: TableRecord) => void) | undefined,
        ) => (
          <DocumentationHarvestMobileCard
            key={String(record.key)}
            record={record}
            onEdit={onEdit}
            isLongTermStorage={isLongTermStorage}
            roundUpToFullPU={roundUpToFullPU}
          />
        )}
      />
      <ExportCsvHarvest
        open={csvExportVisible}
        onClose={() => setCsvExportVisible(false)}
      />
      <AddShareArticleEntry disabled={isPast} />{" "}
      {!isMobile && (
        <div>
          <Button
            onClick={() => setCsvExportVisible(true)}
            className="download-button"
            icon={<DownloadIcon />}
          >
            {t("commissioning.export_harvest_csv")}
          </Button>
          <ToolTipIcon title={t("tooltip.csv_export_harvest")} />
        </div>
      )}
      {!isMobile && (
        <ExplainerText>
          {t("explainers.documentationharvest")}
        </ExplainerText>
      )}
    </div>
  );
}
