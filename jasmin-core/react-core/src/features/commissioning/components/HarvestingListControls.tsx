/**
 * Office/gardener view toggle + "round up to full VPE" checkbox for
 * the HarvestingList page. Desktop shows both controls in a row;
 * mobile shows only the checkbox (the gardener view is forced on
 * mobile by the page). The checkbox saves a tenant setting, which only
 * the office may change, so it is left out for every other role.
 */

import { Checkbox } from "antd";
import { useTranslation } from "react-i18next";

import { GridViewIcon, ListViewIcon } from "@shared/icons";
import { ViewToggle } from "@shared/ui";

export default function HarvestingListControls({
  isMobile,
  isGardenerView,
  onViewChange,
  roundUpToFullPU,
  onRoundUpChange,
  canChangeRoundUp,
}: {
  isMobile: boolean;
  isGardenerView: boolean;
  onViewChange: (isGardenerView: boolean) => void;
  roundUpToFullPU: boolean;
  onRoundUpChange: (checked: boolean) => void;
  /** Whether the user may save tenant settings, which the checkbox does. */
  canChangeRoundUp: boolean;
}) {
  const { t } = useTranslation();

  if (isMobile) {
    if (!canChangeRoundUp) return null;
    return (
      <div className="harvesting-list-controls--mobile">
        <Checkbox
          className="text-sm"
          checked={roundUpToFullPU}
          onChange={(e) => onRoundUpChange(e.target.checked)}
        >
          {t("commissioning.round_up_to_full_vpe")}
        </Checkbox>
      </div>
    );
  }

  return (
    <div className="harvesting-list-controls">
      <ViewToggle
        value={isGardenerView}
        onChange={onViewChange}
        options={[
          {
            value: false,
            label: t("commissioning.office_view"),
            icon: <ListViewIcon />,
          },
          {
            value: true,
            label: t("commissioning.gardener_view"),
            icon: <GridViewIcon />,
          },
        ]}
      />
      {canChangeRoundUp && (
        <Checkbox
          checked={roundUpToFullPU}
          onChange={(e) => onRoundUpChange(e.target.checked)}
        >
          {t("commissioning.round_up_to_full_vpe")}
        </Checkbox>
      )}
    </div>
  );
}
