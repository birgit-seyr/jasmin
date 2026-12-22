import { useQueryClient } from "@tanstack/react-query";
import { Button, Flex, Radio } from "antd";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningShareArticlesCreate,
  commissioningShareArticlesDestroy,
  commissioningShareArticlesPartialUpdate,
  getCommissioningShareArticlesListQueryKey,
  useCommissioningShareArticlesList,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningShareArticlesListParams,
  ShareArticle,
} from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { DownloadIcon } from "@shared/icons";
import {
  ExportCsvAllArticles,
  ExportCsvPricesShareArticle,
  ShareArticlePriceModal,
} from "@features/commissioning/modals";
import ListCsvExport from "@features/commissioning/components/ListCsvExport";
import {
  EditableTable,
  type CrudResource,
  permissionsWithDeletable,
  useCrudListPage,
  isNewRow,
} from "@shared/tables";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";
import { ExplainerText, HideInactiveSwitch, PageHeader } from "@shared/ui";
import { CsvImportButton } from "@shared/modals";
import { useOrganicGate, useTenant } from "@hooks/index";
import { useShareArticlePriceColumn } from "@features/commissioning/hooks";
import { useShareArticleEditing } from "@features/commissioning/hooks/columns/useShareArticleEditing";
import { getShareOptionLabel } from "@shared/utils";
import { newShareArticleShareFlag } from "@features/commissioning/utils/newShareArticleShare";

const SHARE_ARTICLE_LIST_PARAMS: CommissioningShareArticlesListParams = {
  is_data_list: true,
};

type ShareArticleRow = ShareArticle & TableRecord;

const shareArticlesResource: CrudResource<ShareArticleRow> = {
  useList: useCommissioningShareArticlesList,
  create: commissioningShareArticlesCreate,
  update: commissioningShareArticlesPartialUpdate,
  delete: commissioningShareArticlesDestroy,
  getListQueryKey: getCommissioningShareArticlesListQueryKey,
};

export default function ListShareArticles() {
  const { t } = useTranslation();
  const { getSetting } = useTenant();
  const { canEdit, isOffice: canManagePrices } = useRoles();
  const { enabled: organicGateEnabled } = useOrganicGate();

  const [modalVisible, setModalVisible] = useState(false);
  const [selectedShareArticleId, setSelectedShareArticleId] = useState<
    string | null
  >(null);
  const [selectedShareArticleName, setSelectedShareArticleName] = useState("");
  const [activeFilter, setActiveFilter] = useState("all");
  const [priceExportVisible, setPriceExportVisible] = useState(false);
  const [allArticlesExportVisible, setAllArticlesExportVisible] =
    useState(false);

  const permissions = useMemo(
    () => permissionsWithDeletable(canEdit),
    [canEdit],
  );

  const list = useCrudListPage<ShareArticleRow>({
    resource: shareArticlesResource,
    permissions,
    listParams: SHARE_ARTICLE_LIST_PARAMS,
  });

  const sells_to_resellers = getSetting("sells_to_resellers", true) as boolean;
  const has_purchases = getSetting("has_purchases", true) as boolean;
  const uploadAllowed =
    (getSetting("allow_upload_for_data_lists", false) as boolean) === true;
  const defaultPercentageBulk = getSetting(
    "percentage_added_to_bulk_packing_list",
  ) as number;

  const handleOpenModal = useCallback(
    (record: Record<string, unknown>) => {
      setSelectedShareArticleId(String(record.id ?? ""));
      setSelectedShareArticleName(record.name as string);
      setModalVisible(true);
    },
    [],
  );

  const handleCloseModal = useCallback(() => {
    setModalVisible(false);
    setSelectedShareArticleId(null);
    setSelectedShareArticleName("");
  }, []);

  const priceColumn = useShareArticlePriceColumn(handleOpenModal);
  // The prices are the office's to manage, so only the office gets the button.
  const priceModalColumn = canManagePrices ? priceColumn : null;

  const { columns, customSave, visibleShareOptions } = useShareArticleEditing({
    activeFilter,
    priceModalColumn,
  });

  const customEdit = useCallback(
    (
      record: ShareArticleRow,
      form: { setFieldsValue: (values: Record<string, unknown>) => void },
    ) => {
      if (isNewRow(record)) {
        // customSave turns every ticked per-option flag into share_option_list,
        // so a new article ticks only an option whose column the office sees.
        const preselectedShareOption = newShareArticleShareFlag(
          activeFilter !== "all" ? activeFilter : null,
          visibleShareOptions.some((opt) => opt.value === "HARVEST_SHARE"),
        );
        const defaultValues: Record<string, unknown> = {
          is_active: true,
          ...(preselectedShareOption && { [preselectedShareOption]: true }),
          percentage_added_to_bulk_packing_list: defaultPercentageBulk,
          default_packing_station: 1,
          is_sold_to_resellers: true,
          // For a certified-organic tenant, new articles are overwhelmingly
          // Bio — preselect that.
          ...(organicGateEnabled && { organic_status: "organic" }),
        };
        form.setFieldsValue(defaultValues);
        return { ...record, ...defaultValues };
      }
      return record;
    },
    [activeFilter, visibleShareOptions, defaultPercentageBulk, organicGateEnabled],
  );

  // A save doesn't refetch the list, but the share-option filter and the CSV
  // export read it, so the saved article is written into it.
  const queryClient = useQueryClient();
  const { onSaveSuccess } = list;
  const handleSaveSuccess = useCallback(
    (saved: ShareArticleRow, action: "create" | "update") => {
      queryClient.setQueryData<ShareArticle[]>(
        getCommissioningShareArticlesListQueryKey(SHARE_ARTICLE_LIST_PARAMS),
        (cached) =>
          action === "create"
            ? cached && [saved, ...cached]
            : cached?.map((article) =>
                article.id === saved.id ? { ...article, ...saved } : article,
              ),
      );
      onSaveSuccess?.(saved, action);
    },
    [queryClient, onSaveSuccess],
  );

  // Layer the share-option radio filter on top of the hook's hide-inactive
  // filter (`list.filteredData` already dropped inactive rows).
  const filteredData = useMemo(
    () =>
      activeFilter !== "all"
        ? list.filteredData.filter(
            (record) => record[activeFilter as keyof typeof record],
          )
        : list.filteredData,
    [list.filteredData, activeFilter],
  );

  return (
    <div>
      <PageHeader
        title={t("commissioning.share_articles")}
        subtitle={t("commissioning.share_articles_description")}
        actions={
          canManagePrices && (
            <>
              <Button
                className="download-button"
                icon={<DownloadIcon />}
                onClick={() => setPriceExportVisible(true)}
              >
                {t("commissioning.export_prices")}
              </Button>
              <ListCsvExport
                label={t("commissioning.share_article_list_csv_export")}
                filename={t("commissioning.share_articles")}
                columns={columns}
                rows={filteredData}
                searchText={list.searchText}
              />
              <Button
                className="download-button"
                icon={<DownloadIcon />}
                onClick={() => setAllArticlesExportVisible(true)}
              >
                {t("commissioning.export_all_articles_combined")}
              </Button>
            </>
          )
        }
      />

      <div className="flex-center-y gap-16 mb-16">
        <Radio.Group
          value={activeFilter}
          onChange={(e) => setActiveFilter(e.target.value)}
          optionType="button"
          buttonStyle="solid"
        >
          <Radio.Button value="all">{t("common.all")}</Radio.Button>
          {visibleShareOptions.map((opt: { value: string; label: string }) => (
            <Radio.Button key={opt.value} value={opt.value.toLowerCase()}>
              {getShareOptionLabel(opt.value, t)}
            </Radio.Button>
          ))}
        </Radio.Group>
      </div>
      <Flex align="center" gap={8}>
        <HideInactiveSwitch
          value={list.hideInactive}
          onChange={list.setHideInactive}
        />
      </Flex>

      <EditableTable<ShareArticleRow>
        key={activeFilter}
        columns={columns}
        apiFunctions={list.apiFunctions}
        focusIndex="name"
        initialData={filteredData}
        loading={list.isLoading}
        onSaveSuccess={handleSaveSuccess}
        onDeleteSuccess={list.onDeleteSuccess}
        customSave={customSave}
        customEdit={customEdit}
        permissions={list.permissions}
        pagination={true}
        showSearchBar={true}
        searchText={list.searchText}
        onSearchTextChange={list.setSearchText}
        keyboardAddShortcut={true}
      />
      <ExplainerText title={t("common.info")}>
        {t("explainers.list_share_articles")}
        {sells_to_resellers &&
          ` ${t("explainers.list_share_articles_resellers")}`}
        {has_purchases && ` ${t("explainers.list_share_articles_purchased")}`}
      </ExplainerText>

      <CsvImportButton
        uploadAllowed={uploadAllowed}
        // The import ignores the names of linked rows (crates, supplier).
        columns={columns.filter((column) => !column.foreignKey)}
        filename={t("commissioning.share_articles_template.csv")}
        modelName="share_article"
        onUploadSuccess={list.invalidate}
      />
      <ExportCsvPricesShareArticle
        open={priceExportVisible}
        onClose={() => setPriceExportVisible(false)}
      />

      <ExportCsvAllArticles
        open={allArticlesExportVisible}
        onClose={() => setAllArticlesExportVisible(false)}
      />

      <ShareArticlePriceModal
        visible={modalVisible}
        onClose={handleCloseModal}
        share_article={selectedShareArticleId}
        share_article_name={selectedShareArticleName}
        onSave={list.invalidate}
      />
    </div>
  );
}
