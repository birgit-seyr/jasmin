import { useQueryClient } from "@tanstack/react-query";
import { Button } from "antd";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  authAdminUsersPartialUpdate,
  authAdminUsersResendInvitationCreate,
} from "@shared/api/generated/auth/auth";
import {
  commissioningResellersCreate,
  commissioningResellersDestroy,
  commissioningResellersPartialUpdate,
  getCommissioningResellersListQueryKey,
  useCommissioningResellersList,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningResellersListParams,
  Reseller,
} from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { ROLES } from "@shared/auth/roles";
import { DownloadIcon } from "@shared/icons";
import { ResellerDataProtection } from "@features/members/components/GdprSubjectActions";
import { InviteUserModal, UserInfoModal } from "@shared/modals";
import { ExportCsv } from "@features/commissioning/modals";
import { ResellerInvoiceSettingsModal } from "@features/commissioning/modals/ResellerInvoiceSettingsModal";
import {
  EditableTable,
  type CrudResource,
  permissionsWithDeletable,
  useCrudListPage,
  userStatusColumn,
} from "@shared/tables";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  ExplainerText,
  HideInactiveSwitch,
  LinkButton,
  PageHeader,
} from "@shared/ui";
import { CsvImportButton } from "@shared/modals";
import { useCapability, useTenant, useUserInfoModal } from "@hooks/index";
import { useOfferGroups } from "@features/commissioning/hooks";
import {
  type ResellerRow,
  saveAsReseller,
  useResellerListColumns,
} from "@features/commissioning/hooks/columns/useResellerListColumns";
import type { OfferGroupOption } from "@features/commissioning/hooks/useOfferGroups";
import { notify } from "@shared/utils";
import { getErrorMessage, getServerErrorMessage } from "@shared/utils/apiError";

const RESELLER_LIST_PARAMS: CommissioningResellersListParams = {
  is_reseller: true,
};

const resellersResource: CrudResource<ResellerRow> = {
  useList: useCommissioningResellersList,
  create: commissioningResellersCreate,
  update: commissioningResellersPartialUpdate,
  delete: (id) =>
    commissioningResellersDestroy(id, { delete_context: "resellers" }),
  getListQueryKey: getCommissioningResellersListQueryKey,
};

/** A row added in the table but not yet saved: it has no orders and no
 *  reseller to invite a login for. */
const isUnsavedNewRow = (record: TableRecord): boolean =>
  record.key === -1 || !record.id;

/** The id of the login linked to a reseller row, if it has one. */
const linkedUserIdOf = (record: Record<string, unknown>): string | undefined =>
  (record.linked_user_info as { id?: string } | null | undefined)?.id;

/** The rows as the API sends them carry only the offer group's id; the table
 *  resolves its name, so the CSV export gets it the same way. */
function useRowsWithOfferGroupName(
  rows: TableRecord[],
  offerGroups: OfferGroupOption[],
): TableRecord[] {
  return useMemo(() => {
    const offerGroupNames = new Map(
      offerGroups.map((group) => [group.value, group.label]),
    );
    return rows.map((row) => ({
      ...row,
      offer_group_name: offerGroupNames.get(row.offer_group as string) ?? "",
    }));
  }, [rows, offerGroups]);
}

export default function ListResellers() {
  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const { getSetting } = useTenant();
  // Where a host keeps the logins, a reseller has none in jasmin.
  const offersUserAccounts = useCapability("user_accounts");
  const queryClient = useQueryClient();
  const permissions = useMemo(
    () => permissionsWithDeletable(isOffice),
    [isOffice],
  );

  const [csvModalVisible, setCsvModalVisible] = useState(false);
  const [invoiceDrawerReseller, setInvoiceDrawerReseller] =
    useState<Reseller | null>(null);
  const [inviteForReseller, setInviteForReseller] =
    useState<TableRecord | null>(null);

  const uploadAllowed =
    (getSetting("allow_upload_for_data_lists", false) as boolean) === true;

  // The tenant's payment terms — customEdit pre-fills them on new rows.
  const defaultPaymentTermsDays =
    (getSetting("payment_terms_reseller_in_days") as number | undefined) ?? 14;

  const list = useCrudListPage<ResellerRow>({
    resource: resellersResource,
    permissions,
    activeField: "is_active_reseller",
    listParams: RESELLER_LIST_PARAMS,
  });

  const { offerGroups, defaultOfferGroupId } = useOfferGroups();

  const {
    isUserInfoModalOpen,
    selectedUserRecord,
    handleOpenUserInfoModal,
    handleCloseUserInfoModal,
    getUserStatus,
    getUserStatusSorter,
  } = useUserInfoModal();

  // Patch a single reseller row directly in the query cache. Avoids a full
  // re-fetch (which would re-sort/re-filter the table and lose scroll). Targets
  // the params-scoped key the list hook populated.
  const patchRowById = useCallback(
    (id: unknown, patch: Record<string, unknown>) => {
      queryClient.setQueryData(
        getCommissioningResellersListQueryKey(RESELLER_LIST_PARAMS),
        (old) =>
          old?.map((row) => (row.id === id ? { ...row, ...patch } : row)),
      );
    },
    [queryClient],
  );

  const handleSendInvitation = useCallback(
    (record: Record<string, unknown>) => {
      handleCloseUserInfoModal();
      setInviteForReseller(record as TableRecord);
    },
    [handleCloseUserInfoModal],
  );

  const handleResendInvitation = useCallback(
    async (record: Record<string, unknown>) => {
      const linkedUserId = linkedUserIdOf(record);
      if (!linkedUserId) return;
      try {
        const updatedUser = await authAdminUsersResendInvitationCreate(linkedUserId);
        notify.success(t("users.invitation_resent"));
        handleCloseUserInfoModal();
        // Patch only this row so we don't lose sort/scroll position.
        patchRowById((record as TableRecord).id, {
          linked_user_info: updatedUser,
        });
      } catch (err) {
        notify.error(getServerErrorMessage(err) ?? t("users.resend_failed"));
      }
    },
    [t, handleCloseUserInfoModal, patchRowById],
  );

  const setActive = useCallback(
    async (record: Record<string, unknown>, next: "active" | "inactive") => {
      const linkedUserId = linkedUserIdOf(record);
      if (!linkedUserId) return;
      try {
        const updatedUser = await authAdminUsersPartialUpdate(linkedUserId, {
          account_status: next,
        });
        notify.success(
          next === "inactive" ? t("users.deactivated") : t("users.activated"),
        );
        handleCloseUserInfoModal();
        patchRowById((record as TableRecord).id, {
          linked_user_info: updatedUser,
        });
      } catch (err: unknown) {
        notify.error(getErrorMessage(err, t("users.toggle_active_failed")));
      }
    },
    [t, handleCloseUserInfoModal, patchRowById],
  );

  const handleActivateUser = useCallback(
    (record: Record<string, unknown>) => setActive(record, "active"),
    [setActive],
  );
  const handleDeactivateUser = useCallback(
    (record: Record<string, unknown>) => setActive(record, "inactive"),
    [setActive],
  );

  const customEdit = useCallback(
    (
      record: ResellerRow,
      form: { setFieldsValue: (values: Record<string, unknown>) => void },
    ) => {
      if (record.key === -1) {
        const defaultValues: Record<string, unknown> = {
          is_active_reseller: true,
          // Pre-fill the tenant's payment terms so the office only edits them
          // for resellers with custom terms.
          payment_terms_in_days: defaultPaymentTermsDays,
        };
        // Pre-select the protected default offer group for new resellers.
        if (defaultOfferGroupId) {
          defaultValues.offer_group_name = defaultOfferGroupId;
          defaultValues.offer_group = defaultOfferGroupId;
        }
        form.setFieldsValue(defaultValues);
        return { ...record, ...defaultValues };
      }
      return record;
    },
    [defaultPaymentTermsDays, defaultOfferGroupId],
  );

  const leadingColumns = useMemo<EditableColumnConfig<ResellerRow>[]>(
    () => [
      {
        title: <div className="checkbox-column-title">Link</div>,
        dataIndex: "link",
        key: "link",
        align: "center",
        disabled: true,
        width: "4em",
        render: (_: unknown, record: TableRecord) =>
          isUnsavedNewRow(record) ? null : (
            <LinkButton
              variant="view"
              to={`/commissioning/customer-orders/${record.id}`}
              tooltip={t("resellers.go_to_orders")}
            />
          ),
      },
      {
        // Per-row entry-point to ResellerInvoiceSettingsModal.
        title: "",
        dataIndex: "invoice_settings",
        key: "invoice_settings",
        align: "center",
        disabled: true,
        width: "10em",
        render: (_: unknown, record: TableRecord) => {
          if (isUnsavedNewRow(record)) return null;
          return (
            <Button
              size="small"
              type="primary"
              className="primary-hover-shade-button"
              onClick={() =>
                setInvoiceDrawerReseller(record as unknown as Reseller)
              }
            >
              {t("resellers.invoice_settings_title")}
            </Button>
          );
        },
      },
    ],
    [t],
  );

  const pageColumns = useMemo(
    () => ({
      leading: leadingColumns,
      userStatus: offersUserAccounts
        ? userStatusColumn<ResellerRow>({
            t,
            getUserStatus,
            onOpen: handleOpenUserInfoModal,
            sorter: getUserStatusSorter,
          })
        : null,
    }),
    [
      leadingColumns,
      offersUserAccounts,
      t,
      getUserStatus,
      handleOpenUserInfoModal,
      getUserStatusSorter,
    ],
  );
  const columns = useResellerListColumns(pageColumns);

  const exportRows = useRowsWithOfferGroupName(list.data, offerGroups);

  return (
    <div>
      <PageHeader
        title={t("resellers.list_resellers")}
        actions={
          <Button
            className="download-button"
            icon={<DownloadIcon />}
            onClick={() => setCsvModalVisible(true)}
          >
            {t("commissioning.csv_export_resellers")}
          </Button>
        }
      />

      <HideInactiveSwitch
        value={list.hideInactive}
        onChange={list.setHideInactive}
      />

      <EditableTable<ResellerRow>
        columns={columns}
        apiFunctions={list.apiFunctions}
        initialData={list.filteredData}
        loading={list.isLoading}
        onSaveSuccess={list.onSaveSuccess}
        onDeleteSuccess={list.onDeleteSuccess}
        customSave={saveAsReseller}
        customEdit={customEdit}
        permissions={list.permissions}
        pagination={true}
        showSearchBar={true}
        keyboardAddShortcut={true}
      />

      {/* Even closed, the login dialog loads the mail server's settings. */}
      {offersUserAccounts && (
        <>
          <UserInfoModal
            isOpen={isUserInfoModalOpen}
            onClose={handleCloseUserInfoModal}
            record={selectedUserRecord}
            onSendInvitation={handleSendInvitation}
            onResendInvitation={handleResendInvitation}
            onActivateUser={handleActivateUser}
            onDeactivateUser={handleDeactivateUser}
            extra={<ResellerDataProtection reseller={selectedUserRecord} />}
          />

          <InviteUserModal
            open={!!inviteForReseller}
            onClose={() => setInviteForReseller(null)}
            onCreated={() => {
              setInviteForReseller(null);
              list.invalidate();
            }}
            title={t("users.invite_title")}
            defaultRoles={[ROLES.CUSTOMER]}
            lockedRoles={[ROLES.CUSTOMER]}
            allowedRoles={[ROLES.CUSTOMER]}
            initialValues={
              inviteForReseller
                ? {
                    first_name:
                      (inviteForReseller.first_name as string | undefined) ?? "",
                    last_name:
                      (inviteForReseller.last_name as string | undefined) ?? "",
                    email: (inviteForReseller.email as string | undefined) ?? "",
                    reseller_id:
                      (inviteForReseller.id as string | undefined) ?? null,
                  }
                : undefined
            }
          />
        </>
      )}
      <ExportCsv
        open={csvModalVisible}
        onClose={() => setCsvModalVisible(false)}
        columns={
          columns as unknown as Parameters<typeof ExportCsv>[0]["columns"]
        }
        data={exportRows}
        filename={t("resellers.list_resellers")}
      />
      <ExplainerText title={t("common.info")}>
        {t(
          offersUserAccounts
            ? "explainers.list_resellers"
            : "explainers.list_resellers_without_logins",
        )}
      </ExplainerText>

      <CsvImportButton
        uploadAllowed={uploadAllowed}
        columns={columns}
        filename={t("commissioning.resellers_template.csv")}
        modelName="reseller"
        // The template has no is_reseller column: every imported row becomes a reseller.
        fixedValues={{ is_reseller: true }}
        onUploadSuccess={list.invalidate}
      />

      <ResellerInvoiceSettingsModal
        open={!!invoiceDrawerReseller}
        reseller={invoiceDrawerReseller}
        onClose={() => setInvoiceDrawerReseller(null)}
        onSaved={(updated: Reseller) => {
          // Patch the matching row in the cache so the table doesn't need a
          // full refetch — keeps scroll position + search intact.
          patchRowById(
            updated.id,
            updated as unknown as Record<string, unknown>,
          );
        }}
      />
    </div>
  );
}
