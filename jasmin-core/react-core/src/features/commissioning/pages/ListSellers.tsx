import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningResellersCreate,
  commissioningResellersDestroy,
  commissioningResellersPartialUpdate,
  getCommissioningResellersListQueryKey,
  useCommissioningResellersList,
} from "@shared/api/generated/commissioning/commissioning";
import type { CommissioningResellersListParams } from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import {
  CrudListPage,
  type CrudResource,
  permissionsWithDeletable,
} from "@shared/tables";
import { CsvImportButton } from "@shared/modals";
import { useOrganicGate, useTenant } from "@hooks/index";
import ListCsvExport from "@features/commissioning/components/ListCsvExport";
import SellerCertificatesPrint from "@features/commissioning/components/SellerCertificatesPrint";
import { sellerLabel } from "@features/commissioning/hooks/useSellers";
import {
  type SellerRow,
  useSellerListColumns,
} from "@features/commissioning/hooks/columns/useSellerListColumns";
import OrganicCertificatesModal from "../modals/OrganicCertificatesModal";

// Sellers are Resellers scoped to ``is_seller`` — the list hook AND the query
// key take this so invalidation targets the same cached query.
const SELLER_LIST_PARAMS: CommissioningResellersListParams = {
  is_seller: true,
};
const NEW_SELLER_DEFAULTS = { is_active_seller: true };

const sellersResource: CrudResource<SellerRow> = {
  useList: useCommissioningResellersList,
  create: commissioningResellersCreate,
  update: commissioningResellersPartialUpdate,
  // A Reseller can be seller AND reseller, so a seller-page delete is a scoped
  // unset-of-role (soft), not a hard delete — hence the fixed delete_context.
  delete: (id) =>
    commissioningResellersDestroy(id, { delete_context: "sellers" }),
  getListQueryKey: getCommissioningResellersListQueryKey,
};

export default function ListSellers() {
  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const { getSetting } = useTenant();
  const permissions = useMemo(
    () => permissionsWithDeletable(isOffice),
    [isOffice],
  );
  const uploadAllowed =
    (getSetting("allow_upload_for_data_lists", false) as boolean) === true;

  const { enabled: tenantHasOrganicNumber } = useOrganicGate();
  const [certReseller, setCertReseller] = useState<{
    id: string;
    name: string;
  } | null>(null);
  const openCertModal = useCallback((record: SellerRow) => {
    setCertReseller({
      id: String(record.id ?? ""),
      name: sellerLabel(record),
    });
  }, []);
  const columns = useSellerListColumns(openCertModal);

  const customSave = useCallback(
    (transformedData: Record<string, unknown>) => ({
      ...transformedData,
      is_seller: true,
    }),
    [],
  );

  return (
    <>
      <CrudListPage<SellerRow>
        titleKey="resellers.list_sellers"
        explainerKey={
          tenantHasOrganicNumber
            ? "explainers.list_sellers_organic"
            : "explainers.list_sellers"
        }
        resource={sellersResource}
        permissions={permissions}
        listParams={SELLER_LIST_PARAMS}
        activeField="is_active_seller"
        newRowDefaults={NEW_SELLER_DEFAULTS}
        columns={columns}
        customSave={customSave}
        pagination
        showSearchBar
        headerActions={(list) => (
          <>
            <SellerCertificatesPrint
              rows={list.filteredData}
              columns={columns}
              searchText={list.searchText}
            />
            <ListCsvExport
              label={t("commissioning.csv_export_sellers")}
              filename={t("resellers.list_sellers")}
              columns={columns}
              rows={list.filteredData}
              searchText={list.searchText}
            />
          </>
        )}
      >
        {(list) =>
          uploadAllowed ? (
            <CsvImportButton
              uploadAllowed={uploadAllowed}
              columns={columns}
              filename={t("commissioning.sellers_template.csv")}
              modelName="reseller"
              // The template has no is_seller column: every imported row becomes a seller.
              fixedValues={{ is_seller: true }}
              onUploadSuccess={list.invalidate}
            />
          ) : null
        }
      </CrudListPage>
      <OrganicCertificatesModal
        open={!!certReseller}
        onClose={() => setCertReseller(null)}
        reseller={certReseller?.id ?? null}
        reseller_name={certReseller?.name ?? ""}
      />
    </>
  );
}
