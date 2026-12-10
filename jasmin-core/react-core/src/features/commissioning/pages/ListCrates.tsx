import { Button } from "antd";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningCratesCreate,
  commissioningCratesDestroy,
  commissioningCratesPartialUpdate,
  getCommissioningCratesListQueryKey,
  useCommissioningCratesList,
} from "@shared/api/generated/commissioning/commissioning";
import type { Crate } from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { DownloadIcon } from "@shared/icons";
import {
  CratePriceModal,
  ExportCsv,
  ExportCsvPricesCrate,
} from "@features/commissioning/modals";
import {
  EditableTable,
  type CrudResource,
  permissionsWithDeletable,
  useCrudListPage,
} from "@shared/tables";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";
import {
  ExplainerText,
  HideInactiveSwitch,
  PageHeader,
  ToolTipIcon,
} from "@shared/ui";
import { isLockedWhileInUse } from "@shared/utils";
import { useIsActiveColumn, useNoteColumn, useTenant } from "@hooks/index";
import {
  useNumberColumn,
  useShareArticlePriceColumn,
} from "@features/commissioning/hooks";

type CrateRow = Crate & TableRecord;

const cratesResource: CrudResource<CrateRow> = {
  useList: useCommissioningCratesList,
  create: commissioningCratesCreate,
  update: commissioningCratesPartialUpdate,
  delete: commissioningCratesDestroy,
  getListQueryKey: getCommissioningCratesListQueryKey,
};

export default function ListCrates() {
  const { t } = useTranslation();
  const { canEdit } = useRoles();
  const { noteColumn } = useNoteColumn({ fillRow: true });
  const isActiveColumn = useIsActiveColumn();
  const numberColumn = useNumberColumn();
  const { getSetting } = useTenant();
  // A crate's price is charged to resellers only.
  const sellsToResellers = Boolean(getSetting("sells_to_resellers", true));
  const permissions = useMemo(
    () => permissionsWithDeletable(canEdit),
    [canEdit],
  );

  const [modalVisible, setModalVisible] = useState(false);
  const [selectedCrateId, setSelectedCrateId] = useState<string | null>(null);
  const [selectedCrateName, setSelectedCrateName] = useState("");
  const [csvModalVisible, setCsvModalVisible] = useState(false);
  const [priceExportVisible, setPriceExportVisible] = useState(false);

  // Everything below the columns/modals is the shared CRUD boilerplate.
  const list = useCrudListPage<CrateRow>({
    resource: cratesResource,
    permissions,
  });

  const handleOpenModal = useCallback((record: Record<string, unknown>) => {
    setSelectedCrateId(record.id as string);
    setSelectedCrateName(record.name as string);
    setModalVisible(true);
  }, []);

  const handleCloseModal = useCallback(() => {
    setModalVisible(false);
    setSelectedCrateId(null);
    setSelectedCrateName("");
  }, []);

  const priceModalColumn = useShareArticlePriceColumn(handleOpenModal);

  const columns = useMemo<any[]>(
    () => [
      isActiveColumn,
      numberColumn,
      {
        title: <>{t("commissioning.name")}</>,
        dataIndex: "name",
        key: "name",
        inputType: "text",
        required: true,
        width: "16em",
        align: "left",
        sortable: true,
        // Delivery notes and invoices read the name from the crate.
        disabled: isLockedWhileInUse,
      },
      {
        title: (
          <>
            {t("resellers.short_name")}
            <ToolTipIcon title={t("tooltip.crate_short_name")} />
          </>
        ),
        dataIndex: "short_name",
        key: "short_name",
        inputType: "text",
        required: false,
        width: "12em",
        align: "left",
      },
      ...(sellsToResellers ? [priceModalColumn] : []),
      noteColumn,
    ],
    [
      isActiveColumn,
      numberColumn,
      t,
      priceModalColumn,
      noteColumn,
      sellsToResellers,
    ],
  );

  return (
    <div>
      <PageHeader
        title={t("commissioning.list_crates")}
        actions={
          <>
            {sellsToResellers && (
              <Button
                className="download-button"
                icon={<DownloadIcon />}
                onClick={() => setPriceExportVisible(true)}
              >
                {t("commissioning.export_prices")}
              </Button>
            )}
            <Button
              className="download-button"
              icon={<DownloadIcon />}
              onClick={() => setCsvModalVisible(true)}
            >
              {t("commissioning.csv_export_crates")}
            </Button>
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
        focusIndex="number"
        initialData={list.filteredData}
        loading={list.isLoading}
        onSaveSuccess={list.onSaveSuccess}
        onDeleteSuccess={list.onDeleteSuccess}
        customEdit={list.customEdit}
        permissions={list.permissions}
        keyboardAddShortcut={true}
      />
      <ExplainerText title={t("common.info")}>
        {t("explainers.list_crates")}
      </ExplainerText>

      <ExportCsv
        open={csvModalVisible}
        onClose={() => setCsvModalVisible(false)}
        columns={columns}
        data={list.data}
        filename={t("commissioning.list_crates")}
      />

      <ExportCsvPricesCrate
        open={priceExportVisible}
        onClose={() => setPriceExportVisible(false)}
      />

      <CratePriceModal
        visible={modalVisible}
        onClose={handleCloseModal}
        crate={selectedCrateId}
        crate_name={selectedCrateName}
        onSave={list.invalidate}
      />
    </div>
  );
}
