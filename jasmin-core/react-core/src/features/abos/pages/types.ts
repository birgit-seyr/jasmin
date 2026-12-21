import type { ShareDeliveryOverview, Subscription } from "@shared/api/generated/models";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";

/**
 * Shape of a Subscription row as it flows through the Subscriptions page's
 * EditableTable: the generated serializer fields (all optional — the
 * placeholder new row is mostly empty until the office types into it) plus
 * the station-day label the foreignKey column displays and the table's own
 * editing flag. ``delivery_day_number`` is 0 for Monday, so check it against
 * null rather than for truthiness. The ``id`` stays the table's own, so
 * shared table code typed on ``TableRecord`` accepts these rows.
 */
export type SubscriptionRecord = TableRecord &
  Partial<Omit<Subscription, "id">> & {
    default_delivery_station_day_string?: string;
    isEditing?: boolean;
  };

/**
 * Shape of a ShareDelivery row as it flows through the ShareDeliveries
 * page's EditableTable: the generated overview serializer fields (all
 * optional — the placeholder ``key === -1`` row starts empty) plus the
 * annotated station-day label the foreignKey column displays.
 */
export type ShareDeliveryRecord = TableRecord &
  Partial<ShareDeliveryOverview> & {
    delivery_station_day_string?: string;
  };
