import { useCallback, useMemo } from "react";
import { useTranslation } from "react-i18next";
import { useTenant } from "@hooks/index";
import SteppedSelect from "./SteppedSelect";

interface MonthSelectorProps {
  selectedMonth: number | "all" | null;
  setSelectedMonth: (value: number | "all") => void;
  selectedYear?: number | null;
  include_all_option?: boolean;
  useFiscalYearOrder?: boolean;
  useShortNames?: boolean;
}

const MonthSelector = ({
  selectedMonth,
  setSelectedMonth,
  selectedYear: _selectedYear = null,
  include_all_option = false,
  useFiscalYearOrder = false,
  useShortNames = false,
}: MonthSelectorProps) => {
  const { t } = useTranslation();
  const { tenant } = useTenant();

  const fiscalYearStart = tenant?.fiscal_year_start_month;

  // Generate month order based on fiscal year start
  const orderedMonths = useMemo(() => {
    if (!useFiscalYearOrder || !fiscalYearStart) {
      return Array.from({ length: 12 }, (_, i) => i + 1);
    }
    const months: number[] = [];
    for (let i = 0; i < 12; i++) {
      const month = ((fiscalYearStart - 1 + i) % 12) + 1;
      months.push(month);
    }
    return months;
  }, [fiscalYearStart, useFiscalYearOrder]);

  const getMonthLabel = useCallback(
    (month: number) => {
      const key = useShortNames
        ? `common.months_short.${month}`
        : `common.months.${month}`;
      return t(key);
    },
    [t, useShortNames],
  );

  const handleMonthChange = useCallback(
    (value: number | "all") => {
      setSelectedMonth(value);
    },
    [setSelectedMonth],
  );

  const selectMonthAt = useCallback(
    (index: number) => {
      const month = orderedMonths[index];
      if (month !== undefined) setSelectedMonth(month);
    },
    [setSelectedMonth, orderedMonths],
  );

  const nextMonth = useCallback(() => {
    if (selectedMonth === "all" || selectedMonth === null) {
      selectMonthAt(0);
      return;
    }

    const currentIndex = orderedMonths.indexOf(selectedMonth);
    selectMonthAt((currentIndex + 1) % orderedMonths.length);
  }, [selectedMonth, selectMonthAt, orderedMonths]);

  const prevMonth = useCallback(() => {
    if (selectedMonth === "all" || selectedMonth === null) {
      return;
    }

    const currentIndex = orderedMonths.indexOf(selectedMonth);
    selectMonthAt(
      currentIndex === 0 ? orderedMonths.length - 1 : currentIndex - 1,
    );
  }, [selectedMonth, selectMonthAt, orderedMonths]);

  // Create month options
  const monthOptions = useMemo(() => {
    const options: { label: string; value: number | "all" }[] = [];

    if (include_all_option) {
      options.push({
        label: t("common.all_months"),
        value: "all",
      });
    }

    orderedMonths.forEach((month) => {
      options.push({
        value: month,
        label: getMonthLabel(month),
      });
    });

    return options;
  }, [orderedMonths, include_all_option, t, getMonthLabel]);

  // Check if we can navigate
  const canGoPrev = selectedMonth !== "all" && selectedMonth !== null;
  const canGoNext = true;

  return (
    <SteppedSelect
      value={selectedMonth}
      onChange={handleMonthChange}
      options={monthOptions}
      onPrev={prevMonth}
      onNext={nextMonth}
      canGoPrev={canGoPrev}
      canGoNext={canGoNext}
      selectStyle={{ width: "10em" }}
      selectAriaLabel={t("common.month")}
      selectClassName="bold-select month-selector-select"
      buttonClassName="month-selector-small-buttons"
    />
  );
};

export default MonthSelector;
