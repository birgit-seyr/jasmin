import { useTenant } from "@hooks/index";
import { usePackingStationCount } from "./usePackingStationCount";

/** The tenant settings the share-content planning page reads, with defaults. */
export function usePlanningTenantSettings() {
  const { getSetting } = useTenant();
  const numberPackingStations = usePackingStationCount();
  return {
    defaultPlanningGranularity:
      getSetting("default_planning_granularity", "basic") || "basic",
    numberPackingStations,
    showSummaryOnTop:
      getSetting("show_summary_in_harvest_share_planning_on_top", true) ??
      true,
    hasPurchases: getSetting("has_purchases", true) !== false,
    // Always on inside a host. The demand then comes from imported amounts,
    // so no member page shows the planned contents and finalizing them for
    // the members has no use.
    demandIsImported: getSetting("uploads_weekly_share_amount", false) === true,
  };
}
