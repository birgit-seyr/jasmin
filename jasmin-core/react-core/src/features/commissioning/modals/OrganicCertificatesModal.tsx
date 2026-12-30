import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningOrganicCertificatesCreate,
  commissioningOrganicCertificatesDestroy,
  commissioningOrganicCertificatesPartialUpdate,
  getCommissioningOrganicCertificatesListQueryKey,
  useCommissioningOrganicCertificatesList,
} from "@shared/api/generated/commissioning/commissioning";
import type { OrganicCertificate } from "@shared/api/generated/models";
import type { EditableColumnConfig, TableRecord } from "@shared/tables/BasicEditableTable/types";
import { useTimeBoundColumns } from "@hooks/index";
import TimeBoundEditorModal from "./TimeBoundEditorModal";

interface OrganicCertificatesModalProps {
  open: boolean;
  onClose: () => void;
  reseller: string | null;
  reseller_name: string;
}

/**
 * Manage a seller's time-bound organic certificates. Reuses the generic
 * `TimeBoundEditorModal` (a single-FK time-bound editor) + `useTimeBoundColumns`,
 * so it inherits the succession-aware save/refetch, delete gating and the
 * valid-from/until pickers unchanged.
 */
export default function OrganicCertificatesModal({
  open,
  onClose,
  reseller,
  reseller_name,
}: OrganicCertificatesModalProps) {
  const { t } = useTranslation();
  const { validFromColumn, validUntilColumn } = useTimeBoundColumns({
    overlapGroup: ["reseller"],
  });

  const columns = useMemo<EditableColumnConfig<TableRecord>[]>(
    () =>
      [
        validFromColumn,
        validUntilColumn,
        {
          title: <>{t("resellers.organic_certificate_number")}</>,
          dataIndex: "certificate_number",
          key: "certificate_number",
          inputType: "text",
          required: false,
          width: "10em",
        },
        {
          title: <>{t("resellers.organic_certificate_link")}</>,
          dataIndex: "link",
          key: "link",
          inputType: "text",
          required: false,
          width: "16em",
          render: (value: unknown) =>
            value ? (
              <a
                href={value as string}
                target="_blank"
                rel="noreferrer noopener"
              >
                {value as string}
              </a>
            ) : (
              ""
            ),
        },
      ],
    [t, validFromColumn, validUntilColumn],
  );

  return (
    <TimeBoundEditorModal<OrganicCertificate, OrganicCertificate>
      open={open}
      onClose={onClose}
      title={
        <div>
          {t("resellers.organic_certificates_for")} {reseller_name}
        </div>
      }
      width={800}
      fkField="reseller"
      fkValue={reseller}
      pagination={false}
      columns={columns}
      listHook={useCommissioningOrganicCertificatesList}
      getListQueryKey={getCommissioningOrganicCertificatesListQueryKey}
      api={{
        create: commissioningOrganicCertificatesCreate,
        partialUpdate: commissioningOrganicCertificatesPartialUpdate,
        destroy: commissioningOrganicCertificatesDestroy,
      }}
    />
  );
}
