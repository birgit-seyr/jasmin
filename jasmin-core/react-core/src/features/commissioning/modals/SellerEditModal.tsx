import { useQueryClient } from "@tanstack/react-query";
import { Button } from "antd";
import { useCallback, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  commissioningResellersPartialUpdate,
  useCommissioningResellersRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import { CertificateIcon } from "@shared/icons";
import { RecordEditModal, wrapApiFunctions } from "@shared/tables";
import { useOrganicGate } from "@hooks/index";
import { sellerLabel } from "@features/commissioning/hooks/useSellers";
import {
  type SellerRow,
  useSellerListColumns,
} from "@features/commissioning/hooks/columns/useSellerListColumns";
import OrganicCertificatesModal from "./OrganicCertificatesModal";

interface SellerEditModalProps {
  sellerId: string;
  onClose: () => void;
}

/**
 * A supplier's edit dialog, as on the supplier list, opened from a page that
 * shows the supplier, with its organic certificates a click away. A change
 * reloads the page's data, which carries the supplier's name and whether its
 * certificate covers a purchase.
 */
export default function SellerEditModal({
  sellerId,
  onClose,
}: SellerEditModalProps) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { enabled: tenantHasOrganicNumber } = useOrganicGate();
  const { data: seller } = useCommissioningResellersRetrieve(sellerId);
  const [certificatesOpen, setCertificatesOpen] = useState(false);
  const changed = useRef(false);

  const openCertificates = useCallback(() => setCertificatesOpen(true), []);
  const columns = useSellerListColumns(openCertificates);
  const apiFunctions = useMemo(
    () =>
      wrapApiFunctions<SellerRow>({
        update: (id, payload) => commissioningResellersPartialUpdate(id, payload),
      }),
    [],
  );

  const close = () => {
    if (changed.current) void queryClient.invalidateQueries();
    onClose();
  };

  return (
    <>
      <RecordEditModal<SellerRow>
        record={seller as SellerRow | undefined}
        columns={columns}
        apiFunctions={apiFunctions}
        onClose={close}
        onSaveSuccess={() => {
          changed.current = true;
        }}
        extra={(values) =>
          tenantHasOrganicNumber && values.organic_control_number?.trim() ? (
            <Button
              block
              icon={<CertificateIcon />}
              className="record-modal-action"
              onClick={openCertificates}
            >
              {t("resellers.organic_certificates")}
            </Button>
          ) : null
        }
      />
      {certificatesOpen && (
        <OrganicCertificatesModal
          visible
          onClose={() => {
            changed.current = true;
            setCertificatesOpen(false);
          }}
          reseller={sellerId}
          reseller_name={seller ? sellerLabel(seller) : ""}
        />
      )}
    </>
  );
}
