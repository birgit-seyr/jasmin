import { useCallback, useEffect, useMemo } from "react";
import type { CSSProperties, ReactNode } from "react";
import { Select } from "antd";
import type { GetProp, SelectProps } from "antd";

type DefaultOptionType = GetProp<SelectProps, "options">[number];

export interface SelectorOption<V> {
  value: V;
  label: ReactNode;
  /** Class on the option in the open list. */
  className?: string;
}

export interface BaseEntitySelectorProps<V> {
  /** Currently selected value. */
  value: V | null | undefined;
  /** Update the selected value. */
  onValueChange: (value: V) => void;

  options: SelectorOption<V>[];
  loading?: boolean;
  placeholder?: string;
  /** Accessible name forwarded as aria-label. Defaults to placeholder. */
  ariaLabel?: string;

  /** antd Select inline style. */
  style?: CSSProperties;
  /** antd Select className. Defaults to "bold-select week-selector-select". */
  className?: string;
  disabled?: boolean;

  /** Enable searchable dropdown, matching the option labels. */
  showSearch?: boolean;
  optionFilterProp?: string;

  /**
   * If true, when no value is selected (or current value is no longer in
   * options) automatically pick the first option once loading finishes.
   * If `preserveSelection` is also set, only auto-pick when the current
   * value is missing from the options.
   */
  autoSelectFirst?: boolean;
  /** Keep the current selection if it still exists in options. */
  preserveSelection?: boolean;
  /**
   * With `preserveSelection`: the value the pick becomes once the list has
   * loaded empty, so no pick from an earlier list stays shown. Left unset, an
   * empty list keeps the pick — the only choice for a value type without an
   * empty value.
   */
  emptyValue?: V;
}

// AntD Select treats a `null` value as "nothing picked" and shows the
// placeholder, so a `null` option (an "all" entry) goes through the Select
// under this stand-in value instead.
const NULL_OPTION_VALUE = "__base-entity-selector-null__";

const toSelectValue = <V extends string | number | null>(
  value: V,
): string | number => (value === null ? NULL_OPTION_VALUE : value);

const matchesOptionLabel = (
  input: string,
  option?: DefaultOptionType,
): boolean =>
  String(option?.label ?? "")
    .toLowerCase()
    .includes(input.toLowerCase());

/**
 * Shared behavior for "fetch a list of entities, render an antd Select,
 * notify a setter, optionally auto-select default".
 */
export default function BaseEntitySelector<V extends string | number | null>({
  value,
  onValueChange,
  options,
  loading = false,
  placeholder,
  ariaLabel,
  style,
  className = "bold-select week-selector-select",
  disabled = false,
  showSearch = false,
  optionFilterProp,
  autoSelectFirst = false,
  preserveSelection = false,
  emptyValue,
}: BaseEntitySelectorProps<V>) {
  // Auto-select / preserve-selection logic
  useEffect(() => {
    if (loading) return;
    const [firstOption] = options;
    if (!firstOption) {
      if (preserveSelection && emptyValue !== undefined && value !== emptyValue) {
        onValueChange(emptyValue);
      }
      return;
    }
    if (!autoSelectFirst && !preserveSelection) return;

    const currentExists = options.some((o) => o.value === value);
    const isMissing = value === null || value === undefined || !currentExists;

    if (preserveSelection ? isMissing : autoSelectFirst && !value) {
      onValueChange(firstOption.value);
    }
  }, [
    options,
    loading,
    value,
    onValueChange,
    autoSelectFirst,
    preserveSelection,
    emptyValue,
  ]);

  const selectOptions = useMemo<DefaultOptionType[]>(
    () =>
      options.map((option) => ({
        value: toSelectValue(option.value),
        label: option.label,
        className: option.className,
      })),
    [options],
  );

  const selectValue =
    value === null && options.some((option) => option.value === null)
      ? NULL_OPTION_VALUE
      : (value ?? undefined);

  const handleChange = useCallback(
    (next: string | number) => {
      const picked = options.find(
        (option) => toSelectValue(option.value) === next,
      );
      if (!picked) return;
      onValueChange(picked.value);
    },
    [options, onValueChange],
  );

  return (
    <Select<string | number>
      value={selectValue}
      style={style}
      className={className}
      size="small"
      onChange={handleChange}
      options={selectOptions}
      placeholder={placeholder}
      aria-label={ariaLabel ?? placeholder}
      loading={loading}
      disabled={disabled}
      showSearch={
        showSearch && { filterOption: matchesOptionLabel, optionFilterProp }
      }
    />
  );
}
