import { Button } from "antd";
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
  ExportCsvPricesShareArticle,
  ShareArticleExtraPriceModal,
} from "@features/commissioning/modals";
import ListCsvExport from "@features/commissioning/components/ListCsvExport";
import {
  EditableTable,
  type CrudResource,
  permissionsToAddOrManage,
  useCrudListPage,
} from "@shared/tables";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";
import { ExplainerText, HideInactiveSwitch, PageHeader } from "@shared/ui";
import { CsvImportButton } from "@shared/modals";
import { useTenant } from "@hooks/index";
import { useShareArticlePriceColumn } from "@features/commissioning/hooks";
import {
  saveAsExtraArticle,
  useExtraArticleListColumns,
} from "@features/commissioning/hooks/columns/useExtraArticleListColumns";

type ShareArticleRow = ShareArticle & TableRecord;

// Extra articles are ShareArticles with is_extra=true; the list is scoped to
// extras and create forces the flag so rows added here never land in the
// regular share-article list.
const EXTRA_LIST_PARAMS: CommissioningShareArticlesListParams = {
  is_extra: true,
};

// Every uploaded row is an extra in pieces; the grid locks the unit and never
// shows the flag, so the template has neither column.
const EXTRA_IMPORT_VALUES = { is_extra: true, default_movement_unit: "PCS" };

const extraArticlesResource: CrudResource<ShareArticleRow> = {
  useList: useCommissioningShareArticlesList,
  create: (payload) =>
    commissioningShareArticlesCreate({ ...payload, is_extra: true }),
  update: commissioningShareArticlesPartialUpdate,
  delete: commissioningShareArticlesDestroy,
  getListQueryKey: getCommissioningShareArticlesListQueryKey,
};

export default function ListExtraArticles() {
  const { t } = useTranslation();
  const { canEdit, isOffice } = useRoles();
  const { getSetting } = useTenant();
  const permissions = useMemo(
    () => permissionsToAddOrManage(canEdit, isOffice),
    [canEdit, isOffice],
  );
  const uploadAllowed =
    (getSetting("allow_upload_for_data_lists", false) as boolean) === true;

  const [modalVisible, setModalVisible] = useState(false);
  const [selectedShareArticleId, setSelectedShareArticleId] = useState<
    string | null
  >(null);
  const [selectedShareArticleName, setSelectedShareArticleName] = useState("");
  const [priceExportVisible, setPriceExportVisible] = useState(false);

  const list = useCrudListPage<ShareArticleRow>({
    resource: extraArticlesResource,
    permissions,
    listParams: EXTRA_LIST_PARAMS,
  });

  const handleOpenModal = useCallback((record: Record<string, unknown>) => {
    setSelectedShareArticleId(String(record.id ?? ""));
    setSelectedShareArticleName(record.name as string);
    setModalVisible(true);
  }, []);

  const handleCloseModal = useCallback(() => {
    setModalVisible(false);
    setSelectedShareArticleId(null);
    setSelectedShareArticleName("");
  }, []);

  const priceColumn = useShareArticlePriceColumn(handleOpenModal);
  // The prices are the office's to manage, so only the office gets the button.
  const columns = useExtraArticleListColumns(isOffice ? priceColumn : null);

  return (
    <div>
      <PageHeader
        title={t("commissioning.extra_articles")}
        subtitle={t("commissioning.extra_articles_description")}
        actions={
          <>
            {isOffice && (
              <Button
                className="download-button"
                icon={<DownloadIcon />}
                onClick={() => setPriceExportVisible(true)}
              >
                {t("commissioning.export_prices")}
              </Button>
            )}
            <ListCsvExport
              label={t("commissioning.csv_export_extra_articles")}
              filename={t("commissioning.extra_articles")}
              columns={columns}
              rows={list.filteredData}
              searchText={list.searchText}
            />
          </>
        }
      />

      <HideInactiveSwitch
        value={list.hideInactive}
        onChange={list.setHideInactive}
      />

      <EditableTable
        columns={columns}
        apiFunctions={list.apiFunctions}
        focusIndex="name"
        initialData={list.filteredData}
        savedRowLeavesList={list.savedRowLeavesList}
        loading={list.isLoading}
        loadError={list.loadError}
        onRetry={list.invalidate}
        onSaveSuccess={list.onSaveSuccess}
        onDeleteSuccess={list.onDeleteSuccess}
        customEdit={list.customEdit}
        customSave={saveAsExtraArticle}
        permissions={list.permissions}
        pagination={true}
        showSearchBar={true}
        searchText={list.searchText}
        onSearchTextChange={list.setSearchText}
        keyboardAddShortcut={true}
      />
      <ExplainerText>
        {t("explainers.list_extra_articles")}
      </ExplainerText>

      <CsvImportButton
        uploadAllowed={uploadAllowed}
        columns={columns}
        filename={t("commissioning.extra_articles_template.csv")}
        modelName="share_article"
        entityLabel={t("commissioning.extra_articles")}
        fixedValues={EXTRA_IMPORT_VALUES}
        onUploadSuccess={list.invalidate}
      />

      <ExportCsvPricesShareArticle
        open={priceExportVisible}
        onClose={() => setPriceExportVisible(false)}
        extrasOnly
      />

      <ShareArticleExtraPriceModal
        open={modalVisible}
        onClose={handleCloseModal}
        share_article={selectedShareArticleId}
        share_article_name={selectedShareArticleName}
        onSave={list.invalidate}
      />
    </div>
  );
}
