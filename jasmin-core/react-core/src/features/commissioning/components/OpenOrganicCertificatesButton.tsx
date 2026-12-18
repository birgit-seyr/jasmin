import { useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { useRoles } from "@shared/auth";
import { OpenRecordButton } from "@shared/ui";
import OrganicCertificatesModal from "../modals/OrganicCertificatesModal";

interface OpenOrganicCertificatesButtonProps {
  sellerId: string | null | undefined;
  sellerName: string;
}

/**
 * The arrow after a purchase's organic status that opens its supplier's
 * organic certificates, for the office. That dialog doesn't say whether
 * anything changed, so closing it reloads the page's data.
 */
export default function OpenOrganicCertificatesButton({
  sellerId,
  sellerName,
}: OpenOrganicCertificatesButtonProps) {
  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const queryClient = useQueryClient();
  if (!isOffice || !sellerId) return null;
  return (
    <OpenRecordButton
      label={t("resellers.organic_certificates")}
      renderDialog={(close) => (
        <OrganicCertificatesModal
          visible
          reseller={sellerId}
          reseller_name={sellerName}
          onClose={() => {
            void queryClient.invalidateQueries();
            close();
          }}
        />
      )}
    />
  );
}
