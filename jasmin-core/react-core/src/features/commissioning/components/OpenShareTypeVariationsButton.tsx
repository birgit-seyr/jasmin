import { useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { useRoles } from "@shared/auth";
import { OpenRecordButton } from "@shared/ui";
import ShareTypeVariationModal from "../modals/ShareTypeVariationModal";

interface OpenShareTypeVariationsButtonProps {
  shareTypeId: string | null | undefined;
  shareTypeName: string;
}

/**
 * The arrow after a share type variation that opens the variations of its
 * share type, for the office. That dialog doesn't say whether anything
 * changed, so closing it reloads the page's data.
 */
export default function OpenShareTypeVariationsButton({
  shareTypeId,
  shareTypeName,
}: OpenShareTypeVariationsButtonProps) {
  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const queryClient = useQueryClient();
  if (!isOffice || !shareTypeId) return null;
  return (
    <OpenRecordButton
      label={t("commissioning.edit_share_type_variations")}
      renderDialog={(close) => (
        <ShareTypeVariationModal
          visible
          share_type={shareTypeId}
          share_type_name={shareTypeName}
          onClose={() => {
            void queryClient.invalidateQueries();
            close();
          }}
        />
      )}
    />
  );
}
