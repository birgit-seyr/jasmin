/**
 * "Needed harvesting crates" summary of the HarvestingList, a compact card on
 * the phone and the desktop alike. Pure presentation; the aggregation lives
 * in ``useHarvestingListData``.
 */

import type { CrateSummaryEntry } from "@features/commissioning/hooks/useHarvestingListData";
import { ToolTipIcon } from "@shared/ui";
import { Card } from "antd";
import { useTranslation } from "react-i18next";

export default function HarvestingCrateSummary({
  crateSummary,
}: {
  crateSummary: CrateSummaryEntry[];
}) {
  const { t } = useTranslation();
  return (
    <Card
      size="small"
      className="harvesting-crate-summary-card"
      styles={{ body: { padding: "8px 12px" } }}
      title={
        <span>
          {t("commissioning.needed_harvesting_crates")}
          <ToolTipIcon title={t("tooltip.needed_harvesting_crates")} />
        </span>
      }
    >
      {crateSummary.length === 0 ? (
        <div className="color-text-secondary">{t("table.no_data")}</div>
      ) : (
        crateSummary.map((item) => (
          <div key={item.key} className="harvesting-crate-summary-row">
            <span className="font-medium">{item.crate_name}</span>
            <span className="font-semibold">{item.quantity}</span>
          </div>
        ))
      )}
    </Card>
  );
}
