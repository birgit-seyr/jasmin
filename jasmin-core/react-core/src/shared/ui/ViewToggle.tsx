import { Button, Space } from "antd";
import type { ReactNode } from "react";

interface ViewToggleOption<TValue> {
  value: TValue;
  /** Already-translated button text. */
  label: string;
  icon?: ReactNode;
}

interface ViewToggleProps<TValue> {
  value: TValue;
  options: ViewToggleOption<TValue>[];
  onChange: (value: TValue) => void;
  "aria-label"?: string;
}

/**
 * A connected group of buttons that switches between the views of one page.
 * The chosen view is the primary button; `aria-pressed` says so to assistive
 * tech, which the colour alone doesn't.
 */
export default function ViewToggle<TValue extends string | boolean>({
  value,
  options,
  onChange,
  "aria-label": ariaLabel,
}: ViewToggleProps<TValue>) {
  return (
    <Space.Compact role={ariaLabel ? "group" : undefined} aria-label={ariaLabel}>
      {options.map((option) => (
        <Button
          key={String(option.value)}
          type={option.value === value ? "primary" : "default"}
          aria-pressed={option.value === value}
          icon={option.icon}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </Button>
      ))}
    </Space.Compact>
  );
}
