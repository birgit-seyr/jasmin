import { useMemo } from "react";
import { useTranslation } from "react-i18next";

import type { Reseller } from "@shared/api/generated/models";
import { CertificateIcon } from "@shared/icons";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { IconActionButton, ToolTipIcon } from "@shared/ui";
import { isFieldDisabled } from "@shared/utils";
import {
  useCapability,
  useContactColumns,
  useIsActiveColumn,
  useOrganicGate,
} from "@hooks/index";

export type SellerRow = Reseller & TableRecord;

/**
 * The columns of the supplier list, which the supplier's edit dialog opened
 * from another page uses too. `openCertificates` opens a supplier's organic
 * certificates.
 */
export function useSellerListColumns(
  openCertificates: (record: SellerRow) => void,
): EditableColumnConfig<SellerRow>[] {
  const { t } = useTranslation();

  // The tenant's OWN organic control number gates both organic columns; the
  // per-row certificate button additionally requires the seller to have one.
  const { enabled: tenantHasOrganicNumber } = useOrganicGate();
  const offersDeliveryStations = useCapability("delivery_stations");
  const isActiveOptions = useMemo(
    () => ({
      dataIndex: "is_active_seller",
      key: "is_active_seller",
      tooltipTitle: t("tooltip.is_active_sellers"),
    }),
    [t],
  );
  const isActiveColumn = useIsActiveColumn(isActiveOptions);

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

  return useMemo<EditableColumnConfig<SellerRow>[]>(
    () => [
      isActiveColumn,
      ...(offersDeliveryStations
        ? [
            {
              title: <>{t("resellers.is_also_delivery_station")}</>,
              dataIndex: "is_also_delivery_station",
              key: "is_also_delivery_station",
              inputType: "checkbox" as const,
              required: false,
              sortable: true,
              // A linked station still in use can't be unlinked: the server
              // keeps it, so the box would only tick itself again.
              disabled: (record: SellerRow) =>
                !!record.is_also_delivery_station &&
                record.linked_delivery_station_can_be_deleted === false,
            },
          ]
        : []),
      {
        title: <>{t("resellers.is_reseller")}</>,
        dataIndex: "is_reseller",
        key: "is_reseller",
        inputType: "checkbox",
        required: false,
        sortable: true,
      },
      {
        title: (
          <>
            {t("resellers.name_for_member_pages")}
            <ToolTipIcon title={t("tooltip.name_for_member_pages")} />
          </>
        ),
        dataIndex: "name_for_member_pages",
        key: "name_for_member_pages",
        inputType: "text",
        width: "10em",
        required: false,
      },
      contactColumns.companyName,
      ...(tenantHasOrganicNumber
        ? [
            {
              title: <>{t("resellers.organic_control_number")}</>,
              dataIndex: "organic_control_number",
              key: "organic_control_number",
              inputType: "text" as const,
              required: false,
              width: "10em",
            },
            {
              title: <>{t("resellers.organic_certificates")}</>,
              dataIndex: "organic_certificates",
              key: "organic_certificates",
              // A button column, not a field: kept out of edits and the import template.
              disabled: true,
              align: "center" as const,
              width: "9em",
              // The button only appears when THIS seller has an organic control
              // number of its own (certificates presuppose it).
              render: (_value: unknown, record: SellerRow) =>
                record.organic_control_number ? (
                  <IconActionButton
                    icon={<CertificateIcon />}
                    label={
                      record.has_active_organic_certificate
                        ? t("resellers.organic_certificates_button.valid")
                        : t("resellers.organic_certificates_button.missing")
                    }
                    // Dark green when a certificate is valid TODAY, red when the
                    // seller has an organic number but no currently-valid cert.
                    className={
                      record.has_active_organic_certificate
                        ? "has-certificate"
                        : "missing-certificate"
                    }
                    onClick={() => openCertificates(record)}
                  />
                ) : null,
            },
          ]
        : []),
      contactColumns.firstName,
      contactColumns.lastName,
      contactColumns.address,
      contactColumns.zipCode,
      contactColumns.city,
      contactColumns.email,
      contactColumns.phone,
      contactColumns.phone2,
    ],
    [
      t,
      isActiveColumn,
      contactColumns,
      tenantHasOrganicNumber,
      openCertificates,
      offersDeliveryStations,
    ],
  );
}
