import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import type { Reseller } from "@shared/api/generated/models";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  useCapability,
  useContactColumns,
  useIsActiveColumn,
  useNoteColumn,
  useTenant,
} from "@hooks/index";
import { isFieldDisabled } from "@shared/utils";
import { useOfferGroups } from "../useOfferGroups";

export type ResellerRow = Reseller & TableRecord;

/** Every row saved from the reseller list or dialog is a reseller. */
export const saveAsReseller = (transformedData: Record<string, unknown>) => ({
  ...transformedData,
  is_reseller: true,
});

interface ResellerListPageColumns {
  /** The list's buttons before the active flag (orders link, invoice settings). */
  leading: EditableColumnConfig<ResellerRow>[];
  /** The login status button after the active flag; null leaves it out. */
  userStatus: EditableColumnConfig<ResellerRow> | null;
}

const NO_PAGE_COLUMNS: ResellerListPageColumns = {
  leading: [],
  userStatus: null,
};

/**
 * The columns of the reseller list, also used by a reseller's edit dialog
 * elsewhere. The list adds its own buttons; the dialog leaves them out.
 */
export function useResellerListColumns(
  pageColumns: ResellerListPageColumns = NO_PAGE_COLUMNS,
): EditableColumnConfig<ResellerRow>[] {
  const { t } = useTranslation();
  const { getSetting } = useTenant();
  const { noteColumn } = useNoteColumn();
  const isActiveOptions = useMemo(
    () => ({
      dataIndex: "is_active_reseller",
      key: "is_active_reseller",
      tooltipTitle: t("tooltip.is_active_resellers"),
    }),
    [t],
  );
  const isActiveColumn = useIsActiveColumn(isActiveOptions);
  const { offerGroups, offerGroupsCount } = useOfferGroups();
  const hasDifferentOfferGroups = offerGroupsCount > 0;
  const offersDeliveryStations = useCapability("delivery_stations");
  // A farm that buys nothing in has no supplier among its resellers.
  const hasPurchases = getSetting("has_purchases", true) !== false;

  const contactColumns = useContactColumns({
    translationPrefix: "resellers",
    overrides: {
      companyName: { disabled: isFieldDisabled },
      firstName: { disabled: isFieldDisabled },
      lastName: { disabled: isFieldDisabled },
      address: { inputType: "text", required: true, disabled: isFieldDisabled },
      zipCode: { inputType: "text", required: true, disabled: isFieldDisabled },
      city: { inputType: "text", required: true, disabled: isFieldDisabled },
    },
  });

  return useMemo<EditableColumnConfig<ResellerRow>[]>(
    () => [
      ...pageColumns.leading,
      isActiveColumn,
      ...(pageColumns.userStatus ? [pageColumns.userStatus] : []),
      ...(offersDeliveryStations
        ? ([
            {
              title: <>{t("resellers.is_also_delivery_station")}</>,
              dataIndex: "is_also_delivery_station",
              key: "is_also_delivery_station",
              inputType: "checkbox",
              required: false,
              sortable: true,
              // Disable unticking when the linked DS has dependants and can't be deleted.
              disabled: (record: TableRecord) =>
                !!record.is_also_delivery_station &&
                record.linked_delivery_station_can_be_deleted === false,
            },
          ] satisfies EditableColumnConfig<ResellerRow>[])
        : []),
      {
        title: <>{t("resellers.is_seller")}</>,
        dataIndex: "is_seller",
        key: "is_seller",
        inputType: "checkbox",
        required: false,
        sortable: true,
        hidden: !hasPurchases,
        hideInModal: !hasPurchases,
      },
      contactColumns.companyName,
      contactColumns.firstName,
      contactColumns.lastName,
      contactColumns.address,
      contactColumns.zipCode,
      contactColumns.city,
      contactColumns.country,
      contactColumns.email,
      contactColumns.phone,
      contactColumns.phone2,
      ...(hasDifferentOfferGroups
        ? ([
            {
              title: <>{t("resellers.offer_group")}</>,
              dataIndex: "offer_group_name",
              key: "offer_group",
              inputType: "select",
              required: true,
              width: "12em",
              options: offerGroups,
              sortable: true,
              foreignKey: {
                valueField: "offer_group",
                displayField: "offer_group_name",
              },
            },
          ] satisfies EditableColumnConfig<ResellerRow>[])
        : []),
      noteColumn,
    ],
    [
      pageColumns,
      contactColumns,
      hasDifferentOfferGroups,
      hasPurchases,
      isActiveColumn,
      noteColumn,
      offerGroups,
      offersDeliveryStations,
      t,
    ],
  );
}
