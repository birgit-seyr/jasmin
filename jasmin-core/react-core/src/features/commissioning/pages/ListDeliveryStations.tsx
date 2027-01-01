import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningDeliveryStationsCreate,
  commissioningDeliveryStationsDestroy,
  commissioningDeliveryStationsPartialUpdate,
  getCommissioningDeliveryStationsListQueryKey,
  useCommissioningDeliveryStationsList,
} from "@shared/api/generated/commissioning/commissioning";
import type { DeliveryStationRequest } from "@shared/api/generated/models";
import {
  DeliveryStationDetailModal,
  DeliveryStationFeeModal,
  DeliveryStationInfoModal,
} from "@features/commissioning/modals";
import ListCsvExport from "@features/commissioning/components/ListCsvExport";
import { EditIcon, FeeIcon, LocationIcon } from "@shared/icons";
import {
  EditableTable,
  type CrudResource,
  permissionsWithDeletable,
  useCrudListPage,
  isNewRow,
} from "@shared/tables";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  ExplainerText,
  HideInactiveSwitch,
  IconActionButton,
  PageHeader,
} from "@shared/ui";
import { CsvImportButton } from "@shared/modals";
import { useRoles } from "@shared/auth";
import { useTenant } from "@hooks/index";
import {
  type DeliveryStationRow,
  useDeliveryStationListColumns,
} from "@features/commissioning/hooks/columns/useDeliveryStationListColumns";

type DeliveryStationPayload = DeliveryStationRequest & TableRecord;

const deliveryStationsResource: CrudResource<
  DeliveryStationRow,
  DeliveryStationPayload
> = {
  useList: useCommissioningDeliveryStationsList,
  create: commissioningDeliveryStationsCreate,
  update: commissioningDeliveryStationsPartialUpdate,
  delete: commissioningDeliveryStationsDestroy,
  getListQueryKey: getCommissioningDeliveryStationsListQueryKey,
};

export default function ListDeliveryStations() {
  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const { getSetting } = useTenant();
  const permissions = useMemo(
    () => permissionsWithDeletable(isOffice),
    [isOffice],
  );
  const uploadAllowed =
    (getSetting("allow_upload_for_data_lists", false) as boolean) === true;

  const [
    isDeliveryStationDetailModalOpen,
    setIsDeliveryStationDetailModalOpen,
  ] = useState(false);
  const [
    selectedDeliveryStationDetailData,
    setSelectedDeliveryStationDetailData,
  ] = useState<Record<string, unknown> | null>(null);
  const [infoModalStation, setInfoModalStation] = useState<Record<
    string,
    unknown
  > | null>(null);
  const [feeModalStation, setFeeModalStation] = useState<Record<
    string,
    unknown
  > | null>(null);

  const list = useCrudListPage<DeliveryStationRow, DeliveryStationPayload>({
    resource: deliveryStationsResource,
    permissions,
  });

  const actionColumns = useMemo<EditableColumnConfig<DeliveryStationRow>[]>(
    () => [
      {
        title: <>{t("delivery_stations.delivery_days")}</>,
        dataIndex: "action_delivery_days",
        key: "action_delivery_days",
        inputType: "text",
        required: false,
        disabled: true,
        width: "8em",
        render: (_: unknown, record: TableRecord) => {
          // The unsaved new row (key === -1, no id) has no days to open yet.
          if (isNewRow(record) || !record.id) return null;
          return (
            <div className="flex-center w-full gap-4">
              <IconActionButton
                icon={<EditIcon />}
                label={t("delivery_stations.delivery_days")}
                className="long-squared-button"
                onClick={() => {
                  setIsDeliveryStationDetailModalOpen(true);
                  setSelectedDeliveryStationDetailData(record);
                }}
              />
            </div>
          );
        },
      },
      {
        title: <>{t("delivery_stations.infos")}</>,
        dataIndex: "action_station_settings",
        key: "action_station_settings",
        inputType: "text",
        required: false,
        disabled: true,
        width: "7em",
        render: (_: unknown, record: TableRecord) => {
          // Office-only, and only for persisted rows (the "add new" draft row
          // has key === -1 and no id yet).
          if (!isOffice || isNewRow(record) || !record.id) return null;
          return (
            <div className="flex-center w-full gap-4">
              <IconActionButton
                icon={<LocationIcon />}
                label={t("delivery_stations.member_info_title")}
                onClick={() => setInfoModalStation(record)}
              />
              <IconActionButton
                icon={<FeeIcon />}
                label={t("delivery_stations.fee_title")}
                onClick={() => setFeeModalStation(record)}
              />
            </div>
          );
        },
      },
    ],
    [t, isOffice],
  );
  const columns = useDeliveryStationListColumns(actionColumns);

  return (
    <div>
      <PageHeader
        title={t("delivery_stations.list_delivery_stations")}
        actions={
          <ListCsvExport
            label={t("commissioning.csv_export_delivery_stations")}
            filename={t("delivery_stations.list_delivery_stations")}
            columns={columns}
            rows={list.filteredData}
            searchText={list.searchText}
          />
        }
      />

      <HideInactiveSwitch
        value={list.hideInactive}
        onChange={list.setHideInactive}
      />

      <EditableTable
        columns={columns}
        apiFunctions={list.apiFunctions}
        initialData={list.filteredData}
        savedRowLeavesList={list.savedRowLeavesList}
        uniqueCheckRows={list.data}
        loading={list.isLoading}
        loadError={list.loadError}
        onRetry={list.invalidate}
        onSaveSuccess={list.onSaveSuccess}
        onDeleteSuccess={list.onDeleteSuccess}
        customEdit={list.customEdit}
        permissions={list.permissions}
        uniqueCheck={["number"]}
        uniqueCheckMessage={t("validation.unique.number")}
        pagination={true}
        showSearchBar={true}
        searchText={list.searchText}
        onSearchTextChange={list.setSearchText}
        keyboardAddShortcut={true}
      />

      <DeliveryStationDetailModal
        open={isDeliveryStationDetailModalOpen}
        onClose={() => {
          setIsDeliveryStationDetailModalOpen(false);
          setSelectedDeliveryStationDetailData(null);
        }}
        deliveryStation={selectedDeliveryStationDetailData as never}
        onSave={() => {
          list.invalidate();
          setIsDeliveryStationDetailModalOpen(false);
          setSelectedDeliveryStationDetailData(null);
        }}
      />
      <DeliveryStationInfoModal
        open={!!infoModalStation}
        deliveryStation={infoModalStation as never}
        onClose={() => setInfoModalStation(null)}
        onSaved={() => setInfoModalStation(null)}
      />
      <DeliveryStationFeeModal
        open={!!feeModalStation}
        deliveryStation={feeModalStation as never}
        onClose={() => setFeeModalStation(null)}
        onSaved={() => setFeeModalStation(null)}
      />
      <ExplainerText>
        {t("explainers.list_delivery_stations")}
      </ExplainerText>
      <CsvImportButton
        uploadAllowed={uploadAllowed}
        columns={columns}
        filename={t("commissioning.delivery_stations_template.csv")}
        modelName="delivery_station"
        onUploadSuccess={list.invalidate}
      />
    </div>
  );
}
