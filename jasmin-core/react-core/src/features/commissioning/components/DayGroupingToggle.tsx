import { useTranslation } from "react-i18next";

import { ViewToggle } from "@shared/ui";

interface DayGroupingToggleProps {
  /** Whether the planning grid groups each size's days together. */
  daysTogether: boolean;
  onChange: (daysTogether: boolean) => void;
}

/** The share planning's choice between a column group per day and one per
 *  size with its days side by side. */
export default function DayGroupingToggle({
  daysTogether,
  onChange,
}: DayGroupingToggleProps) {
  const { t } = useTranslation();
  return (
    <ViewToggle
      value={daysTogether}
      onChange={onChange}
      options={[
        { value: false, label: t("commissioning.separate_days") },
        { value: true, label: t("commissioning.combined_view") },
      ]}
    />
  );
}
