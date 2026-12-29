import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningWasteCreate,
  commissioningWasteDestroy,
  commissioningWastePartialUpdate,
  getCommissioningWasteListQueryKey,
  useCommissioningWasteList,
} from "@shared/api/generated/commissioning/commissioning";
import type { Waste } from "@shared/api/generated/models";
import { DaySelector, WeekSelector } from "@shared/selectors";
import { StorageSelector } from "@features/commissioning/selectors";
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
  ExplainerText,
  MobileStack,
  PastWarningMessage,
  PageHeader,
} from "@shared/ui";
import { AddShareArticleEntry } from "@features/commissioning/components";
import { useRoles } from "@shared/auth";
import { useNoteColumn } from "@hooks/index";
import {
  useAmountUnitSizeColumns,
  useShareArticleColumn,
  useShareArticles,
  useStorageDocumentationPage,
} from "@features/commissioning/hooks";
import type { DocumentationListQuery } from "@features/commissioning/hooks/useDocumentationListPage";
import { unitAndSizeLockedOnceSaved } from "@features/commissioning/hooks/useStorageDocumentationPage";
import { editableOnlyOnCreate } from "@shared/utils";

type WasteRow = Waste & TableRecord;

const shareArticleFilters = {
  is_active: true,
};

const wasteListQuery: DocumentationListQuery = {
  useList: useCommissioningWasteList,
  getQueryKey: getCommissioningWasteListQueryKey,
};

const columnOverrides = {
  ...unitAndSizeLockedOnceSaved,
  // A waste is stored with two decimals, so it is typed and shown with them.
  amount: { inputType: "positive_decimal2" },
};

export default function DocumentationWaste() {
  const { isStaff } = useRoles();
  const { t } = useTranslation();

  // Shared year/week/day/is_past + waste list query + storage selector/filter +
  // storage-stamped customSave + customEdit + remount key. The query is gated
  // until a storage is picked.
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
    data,
    tableKey,
    customSave,
    customEdit,
  } = useStorageDocumentationPage<WasteRow>({ listQuery: wasteListQuery });

  const permissions = useMemo(
    () => ({
      ...gatedByPermission(isStaff && !isPast),
      // A new row needs a storage to stamp on it.
      canAdd: isStaff && !isPast && selectedStorage !== null,
    }),
    [isStaff, isPast, selectedStorage],
  );

  const { noteColumn } = useNoteColumn();
  const { shareArticleColumn } = useShareArticleColumn({
    filters: shareArticleFilters,
    showFruitsAndVegs: true,
    autofillContext: "harvest",
  });

  const { amountUnitSizeColumns } = useAmountUnitSizeColumns({
    overrides: columnOverrides,
  });

  const { refetch: refetchShareArticles } =
    useShareArticles(shareArticleFilters);

  const columns = useMemo<EditableColumnConfig<TableRecord>[]>(
    () => [
      { ...shareArticleColumn, disabled: editableOnlyOnCreate },
      ...amountUnitSizeColumns,
      noteColumn,
    ],
    [shareArticleColumn, amountUnitSizeColumns, noteColumn],
  );

  const apiFunctions = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<WasteRow>({
        create: (payload) => commissioningWasteCreate(payload),
        update: (id, payload) => commissioningWastePartialUpdate(id, payload),
        delete: (id) => commissioningWasteDestroy(id),
      }),
    [],
  );

  return (
    <div>
      <PageHeader title={t("commissioning.documentation_waste")} />

      <MobileStack>
        <WeekSelector
          selectedYear={selectedYear}
          setSelectedYear={setSelectedYear}
          selectedWeek={selectedWeek}
          setSelectedWeek={setSelectedWeek}
        />
        <DaySelector
          selectedYear={selectedYear}
          selectedWeek={selectedWeek}
          selectedDay={selectedDay}
          setSelectedDay={setSelectedDay}
          days={[0, 1, 2, 3, 4, 5, 6]}
        />
        <StorageSelector
          selectedStorage={selectedStorage}
          setSelectedStorage={setSelectedStorage}
        />
      </MobileStack>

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
        permissions={permissions}
        // The rows are all of the selected storage, so the check needs no storage.
        uniqueCheck={["share_article", "unit", "size"]}
        uniqueCheckMessage={t(
          "validation.unique.share_article_unit_size_must_be_unique",
        )}
        keyboardAddShortcut={true}
      />
      <AddShareArticleEntry
        disabled={isPast}
        onSuccess={() => refetchShareArticles()}
      />
      <ExplainerText title={t("common.info")}>
        {t("explainers.waste")}
      </ExplainerText>
    </div>
  );
}
