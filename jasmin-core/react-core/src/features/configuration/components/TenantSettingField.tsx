import { useState } from "react";
import { useTranslation } from "react-i18next";

import {
  useTenantTextField,
  type TenantTextField,
} from "@features/configuration/hooks/useTenantTextField";
import { SettingsRenderer, type SettingConfig } from "./SettingsRenderer";

export type TenantFieldSetting = SettingConfig & { key: TenantTextField };

/**
 * A setting kept on the tenant itself, shown like the settings beside it. It
 * saves itself once it is left, while the page saves the others.
 */
export default function TenantSettingField({
  setting,
}: {
  setting: TenantFieldSetting;
}) {
  const { t } = useTranslation();
  const { draft, setDraft, save, failed } = useTenantTextField(setting.key);
  const [focused, setFocused] = useState(false);

  const saveIfValid = (text: string) => {
    if (!setting.validate?.(text)) save(text);
  };

  const handleChange = (value: unknown) => {
    const text = String(value);
    setDraft(text);
    // A browser that doesn't focus a clicked placeholder never reports the
    // field as left, so its text is saved at once.
    if (!focused) saveIfValid(text);
  };

  return (
    <div
      className="settings-item"
      onFocus={() => setFocused(true)}
      onBlur={(event) => {
        // From the text to one of its placeholders is still the same field.
        if (event.currentTarget.contains(event.relatedTarget)) return;
        setFocused(false);
        saveIfValid(draft);
      }}
    >
      {SettingsRenderer.renderInput(setting, draft, handleChange)}
      {failed && (
        <div className="settings-validation-error">
          {t("common.error_saving")}
        </div>
      )}
      {SettingsRenderer.renderDescription(setting)}
    </div>
  );
}
