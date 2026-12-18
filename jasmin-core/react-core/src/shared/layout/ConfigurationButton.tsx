import { Button } from "antd";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { useNavigation } from "@shared/contexts/NavigationContext";
import { SettingsIcon } from "@shared/icons";
import { ToolTipIcon } from "../ui";

/**
 * The configuration as an icon of the top bar: a text button like the icons
 * beside it, which opens the configuration with its sidebar.
 */
export default function ConfigurationButton() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { switchSection, NAVIGATION_SECTIONS } = useNavigation();

  return (
    <>
      <Button
        type="text"
        className="configuration-button"
        icon={<SettingsIcon />}
        aria-label={t("nav.configuration")}
        onClick={() => {
          switchSection(NAVIGATION_SECTIONS.CONFIGURATION);
          void navigate("/configuration/app");
        }}
      />
      <ToolTipIcon title={t("tooltip.configuration_button")} />
    </>
  );
}
