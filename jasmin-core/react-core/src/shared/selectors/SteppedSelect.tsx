import { Button, Divider, Select, Space } from "antd";
import type { SelectProps } from "antd";
import type { CSSProperties } from "react";
import { useTranslation } from "react-i18next";
import { NextIcon, PreviousIcon } from "@shared/icons";

/**
 * The shared "prev button · select · next button" arrow-navigation shell used
 * by every date stepper (Year / Week / Month / Day / SharesDeliveryDay) — the
 * arrow-nav counterpart of ``BaseEntitySelector``.
 *
 * Typing mirrors AntD's own loose ``Select`` surface (``value`` / ``onChange`` /
 * ``options`` picked straight from ``SelectProps``) so the existing per-selector
 * handlers pass through unchanged. An option that needs its own styling carries
 * a ``className``, as Day's do.
 */
export interface SteppedSelectProps
  extends Pick<
    SelectProps,
    | "value"
    | "onChange"
    | "options"
    | "loading"
    | "placeholder"
    | "notFoundContent"
  > {
  onPrev: () => void;
  onNext: () => void;
  canGoPrev: boolean;
  canGoNext: boolean;
  selectStyle?: CSSProperties;
  selectAriaLabel?: string;
  /** Defaults to the shared week-selector select styling; override for
   *  month-selector-* etc. */
  selectClassName?: string;
  /** Defaults to the shared week-selector button styling; override for
   *  month-selector-* etc. */
  buttonClassName?: string;
  /** Render a leading vertical divider before the prev button (Week / Day /
   *  SharesDeliveryDay steppers do; Year / Month don't). */
  showDivider?: boolean;
  size?: "small" | "medium" | "large";
  prevAriaLabel?: string;
  nextAriaLabel?: string;
}

const SteppedSelect = ({
  value,
  onChange,
  options,
  loading,
  placeholder,
  notFoundContent,
  onPrev,
  onNext,
  canGoPrev,
  canGoNext,
  selectStyle,
  selectAriaLabel,
  selectClassName = "bold-select week-selector-select",
  buttonClassName = "week-selector-small-buttons",
  showDivider = false,
  size = "small",
  prevAriaLabel,
  nextAriaLabel,
}: SteppedSelectProps) => {
  const { t } = useTranslation();

  return (
    <Space>
      {showDivider ? <Divider orientation="vertical" /> : null}
      <Button
        size={size}
        icon={<PreviousIcon />}
        onClick={onPrev}
        className={buttonClassName}
        disabled={!canGoPrev}
        aria-label={prevAriaLabel ?? t("common.previous")}
      />
      <Select
        value={value}
        onChange={onChange}
        options={options}
        style={selectStyle}
        size={size}
        className={selectClassName}
        aria-label={selectAriaLabel}
        placeholder={placeholder}
        loading={loading}
        notFoundContent={notFoundContent}
      />
      <Button
        size={size}
        icon={<NextIcon />}
        onClick={onNext}
        className={buttonClassName}
        disabled={!canGoNext}
        aria-label={nextAriaLabel ?? t("common.next")}
      />
    </Space>
  );
};

export default SteppedSelect;
