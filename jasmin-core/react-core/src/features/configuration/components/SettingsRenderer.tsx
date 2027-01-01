import { Checkbox, Input, Select, Typography } from "antd";
import { ReactNode } from "react";
import { blockNonNumericKeys } from "@shared/utils/numberFormat";
import NumberInput from "@shared/ui/NumberInput";
import DisabledReasonTooltip from "@shared/ui/DisabledReasonTooltip";
import ToolTipIcon from "@shared/ui/ToolTipIcon";
import { RemittanceTemplateInput } from "./RemittanceTemplateInput";

const { Text } = Typography;
const { TextArea } = Input;

type SettingType =
  | "checkbox"
  | "input"
  | "richtext"
  | "textarea"
  | "number"
  | "select"
  | "remittance_template"
  | "tiers";

interface SelectOption {
  value: string | number;
  label: string;
  /** Render the option greyed-out and unselectable (kept visible on purpose,
   *  e.g. a strategy that's temporarily withdrawn but should still be seen). */
  disabled?: boolean;
  /** Why a disabled option can't be picked, on hover and to screen readers. */
  disabledReason?: string;
}

export interface SettingsCategory {
  category: string;
  title?: string;
  description?: string;
  settings: SettingConfig[];
}

export interface SettingConfig {
  key: string;
  label: string;
  type: SettingType;
  defaultValue?: unknown;
  required?: boolean;
  disabled?: boolean;
  rows?: number;
  min?: number;
  max?: number;
  /** ``number`` fields only: spinner step + decimal precision (e.g. step 1 /
   * precision 0 for whole-unit integer settings). */
  step?: number;
  precision?: number;
  options?: SelectOption[];
  description?: string;
  maxLength?: number;
  suffix?: string;
  maxLines?: number | null;
  maxCharacters?: number | null;
  maxCharsPerLine?: number | null;
  placeholderKey?: string;
  disabledTooltip?: string;
  /**
   * Value to SHOW while the setting is ``disabled``, instead of the one the
   * form holds. Display only: it never reaches ``onChange``, the form state or
   * the save payload, so the stored preference survives the lock and reappears
   * once the lock lifts.
   *
   * Set it when the lock means the feature is actually OFF — e.g. a module
   * toggle switched off by the tenant's operating mode, where a ticked-but-grey
   * box would promise a module that isn't there. Leave it unset for a setting
   * that is merely un-editable (server-locked, admin-only): those keep showing
   * their real value.
   */
  disabledDisplayValue?: unknown;
  /**
   * Show this setting only when the predicate returns true. Receives a
   * ``getSettingValue(key, defaultValue?)`` helper bound to the
   * currently-edited (unsaved) tenant settings so dependent rows
   * react to checkbox flips immediately, without waiting for an API
   * save. Omit for unconditionally-visible settings.
   *
   * Example: hide the "number of jokers" input until "uses_jokers"
   * is on:
   *
   *   { key: "amount_of_jokers", ..., visibleIf: (getValue) =>
   *       Boolean(getValue("uses_jokers", true)) }
   */
  visibleIf?: (
    getSettingValue: (key: string, defaultValue?: unknown) => unknown,
  ) => boolean;
  /**
   * Inline validator for ``type: "input"`` settings. Returns a
   * human-readable error message when the value is invalid, or
   * ``null`` when valid. The renderer skips it on empty values so
   * the office isn't shown a red error against a freshly-loaded
   * blank field. Use for format checks like IBAN / phone / postcode
   * where the backend would also reject the value at save time.
   */
  validate?: (value: string) => string | null;
  /** Shown right under the control, e.g. a button to a window of related
   *  settings kept elsewhere. */
  extra?: ReactNode;
}

/** What the control shows: the form's value, unless the setting is locked and
 *  declares a ``disabledDisplayValue`` to stand in for it. */
function displayedValue(setting: SettingConfig, formValue: unknown): unknown {
  if (setting.disabled && setting.disabledDisplayValue !== undefined) {
    return setting.disabledDisplayValue;
  }
  return formValue;
}

export const SettingsRenderer = {
  // Render input based on type

  renderInput: (
    setting: SettingConfig,
    formValue: unknown,
    onChange: (value: unknown) => void,
  ): ReactNode => {
    // Purely cosmetic — the caller's state is never written, so a stand-in
    // value cannot reach a save payload.
    const value = displayedValue(setting, formValue);

    switch (setting.type) {
      case "checkbox":
        return (
          <span className="d-inline-flex items-center">
            <Checkbox
              checked={value as boolean}
              onChange={(e) => onChange(e.target.checked)}
              disabled={setting.disabled}
            >
              {setting.label}
            </Checkbox>
            {setting.disabled && setting.disabledTooltip && (
              <ToolTipIcon title={setting.disabledTooltip} />
            )}
          </span>
        );

      case "input": {
        // Lazy validation: only run ``setting.validate`` once a value
        // exists AND is non-empty. Stops the office from seeing red
        // errors against an empty field they haven't filled in yet.
        const validationError =
          setting.validate && value
            ? setting.validate(String(value))
            : null;
        return (
          <div>
            <Text strong>
              {setting.label}
              {setting.required && <span className="text-error"> *</span>}
            </Text>
            <Input
              aria-label={setting.label}
              value={value as string}
              onChange={(e) => onChange(e.target.value)}
              placeholder={setting.defaultValue?.toString()}
              className="mt-4"
              required={setting.required}
              disabled={setting.disabled}
              maxLength={setting.maxLength}
              status={validationError ? "error" : undefined}
            />
            {validationError && (
              <div className="settings-validation-error">{validationError}</div>
            )}
          </div>
        );
      }

      case "remittance_template":
        return (
          <RemittanceTemplateInput
            setting={setting}
            value={(value as string) ?? ""}
            onChange={(v) => onChange(v)}
          />
        );

      case "richtext":
        // Handled separately in the component
        return null;

      case "textarea":
        return (
          <div>
            <Text strong>{setting.label}</Text>
            <TextArea
              aria-label={setting.label}
              value={value as string}
              onChange={(e) => onChange(e.target.value)}
              placeholder={setting.defaultValue?.toString()}
              className="mt-4"
              rows={setting.rows || 3}
              disabled={setting.disabled}
            />
          </div>
        );

      case "number":
        return (
          <div>
            <Text strong>{setting.label}</Text>
            <NumberInput
              aria-label={setting.label}
              value={value as number}
              onChange={onChange}
              placeholder={setting.defaultValue?.toString()}
              className="w-full mt-4"
              min={setting.min}
              max={setting.max}
              // Default to whole-number entry (reject "100,4" / stray chars);
              // decimal fields (tax rates, percentages) opt in via `precision`
              // and take "." or "," as the decimal mark.
              step={setting.step ?? 1}
              precision={setting.precision ?? 0}
              onKeyDown={blockNonNumericKeys({
                allowDecimal: (setting.precision ?? 0) > 0,
                allowNegative: (setting.min ?? 0) < 0,
              })}
              disabled={setting.disabled}
            />
          </div>
        );

      case "select":
        return (
          <div>
            <Text strong>{setting.label}</Text>
            <Select
              value={value as string | number}
              onChange={onChange}
              className="w-full mt-4"
              disabled={setting.disabled}
              options={setting.options?.map((option) => ({
                value: option.value,
                disabled: option.disabled,
                label: (
                  <DisabledReasonTooltip
                    reason={option.disabled ? option.disabledReason : null}
                  >
                    {(reasonId) => (
                      <span aria-describedby={reasonId}>{option.label}</span>
                    )}
                  </DisabledReasonTooltip>
                ),
              }))}
            />
          </div>
        );

      default:
        return null;
    }
  },

  // Get column span based on setting type
  getColumnSpan: (setting: SettingConfig): number => {
    const fullWidthTypes = [
      "number",
      "select",
      "input",
      "textarea",
      "remittance_template",
    ];
    const halfWidthTypes = ["checkbox"];

    if (fullWidthTypes.includes(setting.type)) {
      return 24;
    }
    if (halfWidthTypes.includes(setting.type)) {
      return 12;
    }
    return 24; // default
  },

  // Render a small secondary description below a setting
  renderDescription: (setting: SettingConfig): ReactNode => {
    if (!setting.description) return null;
    return (
      <div
        style={{
          marginTop: "4px",
          marginLeft: setting.type === "checkbox" ? "24px" : "0",
        }}
      >
        <Text type="secondary" className="text-12">
          {setting.description}
        </Text>
      </div>
    );
  },
};
