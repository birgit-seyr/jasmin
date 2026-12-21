import type { CSSProperties } from "react";
import { Button, Space } from "antd";
import { useTranslation } from "react-i18next";
import { ToolTipIcon } from "../ui";

interface PlanningModeSelectorProps {
  value: string;
  onChange?: (value: string) => void;
  style?: CSSProperties;
  size?: "small" | "medium" | "large";
  disabled?: boolean;
  /** Whether a delivery day of the week has more than one tour; without one,
   *  planning per tour is planning per day, so the tour option is left out. */
  toursExist?: boolean;
  /** Whether the week has more than one delivery day; with one, planning per
   *  week is planning per day, so the week option is left out. */
  severalDays?: boolean;
  weeksOk?: boolean;
  daysOk?: boolean;
  toursOk?: boolean;
}

/**
 * Planning granularity picker — "plan per week / per day / tours / distribution
 * stations".
 * A connected button group (primary = selected, default = not) matching the
 * "separate days / combined view" toggle it sits above, so the two read as one
 * consistent control block. The tooltip flags that too-granular data can rule
 * out day planning.
 */
const PlanningModeSelector = ({
  value,
  onChange,
  style,
  size = "medium",
  disabled = false,
  toursExist = false,
  severalDays = false,
  weeksOk = true,
  daysOk = true,
  toursOk = true,
}: PlanningModeSelectorProps) => {
  const { t } = useTranslation();

  const options = [
    ...(severalDays
      ? [
          {
            value: "weeks",
            label: t("commissioning.planning_mode_weeks"),
            disabled: !weeksOk,
          },
        ]
      : []),
    {
      value: "basic",
      label: t("commissioning.planning_mode_basic"),
      disabled: !daysOk,
    },
    ...(toursExist
      ? [
          {
            value: "tours",
            label: t("commissioning.planning_mode_tours"),
            disabled: !toursOk,
          },
        ]
      : []),
    {
      value: "stations",
      label: t("commissioning.planning_mode_stations"),
      disabled: false,
    },
  ];

  return (
    <Space size={6} align="center" style={style}>
      <Space.Compact>
        {options.map((opt) => (
          <Button
            key={opt.value}
            size={size}
            // Selection is otherwise conveyed only by the primary-vs-default
            // styling; aria-pressed exposes it to assistive tech.
            aria-pressed={value === opt.value}
            type={value === opt.value ? "primary" : "default"}
            disabled={disabled || opt.disabled}
            onClick={() => onChange?.(opt.value)}
          >
            {opt.label}
          </Button>
        ))}
      </Space.Compact>
      <ToolTipIcon title={t("tooltip.planning_mode_tours_tooltip")} />
    </Space>
  );
};

export default PlanningModeSelector;
