import { useCapability } from "@hooks/index";
import { useCommissioningDeliveryStationsList } from "@shared/api/generated/commissioning/commissioning";
import { useRoles, type RoleGatedItem } from "@shared/auth";
import { LocationIcon } from "@shared/icons";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { usePackingListVisibility } from "./usePackingListVisibility";

/**
 * The commissioning sidebar's delivery-station links: the section with the
 * tour lists, the pickup lists, the members' notices (and the station-fee
 * billing), and the station and tour lists for the data section. Where the
 * host keeps its pickup locations itself, it handles the stations, the tours
 * and the pickup lists on its side — the section then holds only the notices,
 * and the data section nothing.
 */
export function useDeliveryStationNavItems() {
  const { t } = useTranslation();
  const flags = useRoles();
  const offersDeliveryStations = useCapability("delivery_stations");
  const { showTourLists } = usePackingListVisibility();

  // The station-fee billing is only relevant for solawis that actually charge
  // pickup-station fees. Fetch stations only for office users (the only ones who
  // could see the entry) and gate on any non-zero net fee.
  const { data: stationsForFeeGate } = useCommissioningDeliveryStationsList(
    {},
    { query: { enabled: flags.isOffice && offersDeliveryStations } },
  );
  const has_station_fees = (stationsForFeeGate ?? []).some(
    (station) =>
      Number(station.fee_per_box_net) > 0 ||
      Number(station.fee_per_month_net) > 0 ||
      Number(station.fee_per_year_net) > 0,
  );

  const section = (children: RoleGatedItem[]): RoleGatedItem[] => [
    {
      key: "commissioning-delivery-stations",

      requireRole: "isStaff",
      icon: <LocationIcon />,
      label: (
        <div className="sidebar-section-header">
          {t("commissioning.delivery_stations")}
        </div>
      ),
      children,
    },
  ];

  const stationNotices: RoleGatedItem = {
    key: "commissioning-station-notices",

    requireRole: "isStaff",
    label: (
      <Link to="/commissioning/station-notices">
        {t("commissioning.station_contents.page_title")}
      </Link>
    ),
  };

  if (!offersDeliveryStations) {
    return {
      deliveryStationSection: section([stationNotices]),
      deliveryStationListItems: [],
    };
  }

  const tourLists: RoleGatedItem[] = showTourLists
    ? [
        {
          key: "commissioning-delivery-stations-overview",

          requireRole: "isStaff",
          label: (
            <Link to="/commissioning/delivery-stations-overview">
              {t("commissioning.tour_lists")}
            </Link>
          ),
        },
      ]
    : [];
  const deliveryStationSection = section([
    ...tourLists,
    {
      key: "commissioning-delivery-stations-details",

      requireRole: "isStaff",
      label: (
        <Link to="/commissioning/delivery-stations-details">
          {t("commissioning.pickup_lists")}
        </Link>
      ),
    },
    stationNotices,

    // Only when at least one station actually charges a fee — most solawis
    // don't, so hide the billing entirely for them.
    ...(has_station_fees
      ? [
          {
            key: "commissioning-delivery-station-fees",

            requireRole: "isOffice" as const,
            label: (
              <Link to="/commissioning/delivery-station-fees">
                {t("commissioning.station_fees")}
              </Link>
            ),
          },
        ]
      : []),
  ]);
  const deliveryStationListItems: RoleGatedItem[] = [
    {
      key: "commissioning-list-delivery-stations",

      requireRole: "isStaff",
      label: (
        <Link to="/commissioning/list-delivery-stations">
          {t("commissioning.list_delivery_stations")}
        </Link>
      ),
    },
    {
      key: "commissioning-delivery-tours",

      requireRole: "isStaff",
      label: (
        <Link to="/commissioning/delivery-tours">
          {t("commissioning.delivery_tours")}
        </Link>
      ),
    },
  ];
  return { deliveryStationSection, deliveryStationListItems };
}
