import { useTranslation } from "react-i18next";
import { PlaceholderIcon } from "@shared/icons";
import { ExplainerText } from "@shared/ui";

const DashboardCommissioning = () => {
  const { t } = useTranslation();
  return (
    <div>
      <PlaceholderIcon />
      <ExplainerText>
        {t("explainers.dashboard_commissioning")}
      </ExplainerText>
    </div>
  );
};

export default DashboardCommissioning;
