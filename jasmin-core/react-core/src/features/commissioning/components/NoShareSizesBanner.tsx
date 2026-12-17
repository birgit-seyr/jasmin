import { Alert } from "antd";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import { useRoles } from "@shared/auth";
import { useCapability } from "@hooks/index";

/**
 * Shown instead of the default quantities while no size runs today or later:
 * they are entered per size, so the table would have no column to fill in.
 * Where a host syncs the sizes in, they are added there and not in the
 * configuration.
 */
export default function NoShareSizesBanner() {
  const { t } = useTranslation();
  const { isAdmin } = useRoles();
  const offersShareTypes = useCapability("share_types");

  return (
    <Alert
      type="warning"
      banner
      showIcon
      message={t("commissioning.no_share_sizes.title")}
      description={
        <>
          {t("commissioning.no_share_sizes.consequence")}{" "}
          {!offersShareTypes && t("commissioning.no_share_sizes.synced")}
          {offersShareTypes && !isAdmin &&
            t("commissioning.no_share_sizes.ask_admin")}
          {offersShareTypes && isAdmin && (
            <Link to="/configuration/share-type-variations">
              {t("commissioning.no_share_sizes.link")}
            </Link>
          )}
        </>
      }
    />
  );
}
