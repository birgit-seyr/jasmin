import { Alert } from "antd";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import { useRoles } from "@shared/auth";
import { useUnassignedShareTypes } from "@hooks/index";

/**
 * Banner over the planning pages while share types a host synced in wait for
 * their share option: until the office picks one, a share type shows on no
 * planning page, so its deliveries go unplanned.
 */
export default function UnassignedShareTypesBanner() {
  const { t } = useTranslation();
  const { isAdmin } = useRoles();
  const unassignedShareTypes = useUnassignedShareTypes();

  if (unassignedShareTypes.length === 0) return null;

  return (
    <Alert
      type="warning"
      banner
      showIcon
      title={t("commissioning.unassigned_share_types.title", {
        count: unassignedShareTypes.length,
      })}
      description={
        <>
          {unassignedShareTypes.map((shareType) => shareType.name).join(", ")}.{" "}
          {t("commissioning.unassigned_share_types.consequence", {
            count: unassignedShareTypes.length,
          })}{" "}
          {isAdmin ? (
            <Link to="/configuration/share-type-variations">
              {t("commissioning.unassigned_share_types.link")}
            </Link>
          ) : (
            t("commissioning.unassigned_share_types.ask_admin")
          )}
        </>
      }
    />
  );
}
