import { Button, Divider, Dropdown, Space } from "antd";
import { useTranslation } from "react-i18next";
import { useIsMobile } from "@hooks/index";
import { useLocale } from "@shared/contexts/LocaleContext";
import { LanguageIcon } from "@shared/icons";
import { THEME_ICONS, usePreferenceMenuItems } from "./usePreferenceMenuItems";

/**
 * The language and the theme as two buttons, in place of the user menu where
 * a host application owns the logins and the data protection: the menu would
 * hold nothing else. They are sized, spaced and divided like the other icons
 * of the top bar. The theme button shows the theme picked.
 */
export default function PreferenceButtons() {
  const { t } = useTranslation();
  const isMobile = useIsMobile();
  const { themePreference } = useLocale();
  const { languageItems, themeItems } = usePreferenceMenuItems();

  return (
    <Space
      size={isMobile ? "small" : "medium"}
      separator={
        isMobile ? undefined : (
          <Divider orientation="vertical" className="top-navigation-divider" />
        )
      }
    >
      <Dropdown
        menu={{ items: languageItems }}
        placement="bottomRight"
        trigger={["click"]}
      >
        <Button
          type="text"
          className="preference-button"
          icon={<LanguageIcon />}
          aria-label={t("profile.menu_language")}
          title={t("profile.menu_language")}
        />
      </Dropdown>
      <Dropdown
        menu={{ items: themeItems }}
        placement="bottomRight"
        trigger={["click"]}
      >
        <Button
          type="text"
          className="preference-button"
          icon={THEME_ICONS[themePreference]}
          aria-label={t("profile.menu_theme")}
          title={t("profile.menu_theme")}
        />
      </Dropdown>
    </Space>
  );
}
