"""Errors refusing the deletion of a row that other rows still use."""

from __future__ import annotations

from core.errors import (
    ConflictError,
)

# --------------------------------------------------------------------------- #
# Deletion guards                                                             #
# --------------------------------------------------------------------------- #


class ShareTypeInUse(ConflictError):
    """A share type with variations, subscriptions or other rows still
    pointing at it cannot be deleted — the delete would cascade or fail on
    them (``can_be_deleted`` reports the same)."""

    code = "share_type.in_use"


class ShareTypeVariationInUse(ConflictError):
    """A share type variation with subscriptions, shares, prices or other rows
    still pointing at it cannot be deleted — the delete would cascade or fail
    on them (``can_be_deleted`` reports the same)."""

    code = "share_type_variation.in_use"


class OfferGroupInUse(ConflictError):
    """An offer group that resellers, offers or other rows still point at
    cannot be deleted — the delete would unassign or cascade them
    (``can_be_deleted`` reports the same)."""

    code = "offer_group.in_use"


class ResellerInUse(ConflictError):
    """A reseller or supplier row whose last role is dropped is deleted only
    while nothing points at it: purchases, articles, certificates or documents
    would lose it or go with it (``can_be_deleted`` reports the same)."""

    code = "reseller.in_use"


class MemberInUse(ConflictError):
    """A pending member with subscriptions, consents, a billing profile or other
    rows still pointing at it cannot be deleted (``can_be_deleted`` reports the
    same)."""

    code = "member.in_use"


class PlotInUse(ConflictError):
    """A plot still used by forecasts cannot be deleted: the delete would take
    them and their theoretical harvests with it."""

    code = "plot.in_use"


class PlotFieldLocked(ConflictError):
    """A plot keeps its name while a forecast uses it: the forecast shows its
    plot by that name."""

    code = "plot.field_locked"


class StorageInUse(ConflictError):
    """A storage still used by forecasts or documentation rows cannot be
    deleted: the delete would take them with it."""

    code = "storage.in_use"


class ShareArticleInUse(ConflictError):
    """A share article that rows outside it use (forecasts, share contents,
    documents, stock) cannot be deleted; its prices and default amounts go with
    it (``can_be_deleted`` reports the same)."""

    code = "share_article.in_use"


class CrateInUse(ConflictError):
    """A crate that rows outside it use (offers, orders, deliveries, a size's
    packing crate) cannot be deleted; its prices go with it (``can_be_deleted``
    reports the same)."""

    code = "crate.in_use"


class MarketProductGroupInUse(ConflictError):
    """A market product group that PLUs still belong to cannot be deleted."""

    code = "market_product_group.in_use"


class MarketArticleInUse(ConflictError):
    """A PLU with prices cannot be deleted: its price history would go with
    it. A PLU that is no longer sold is set inactive instead."""

    code = "market_article.in_use"


class ScaleTaxCodeInUse(ConflictError):
    """A scale VAT code that PLUs still sell under cannot be deleted."""

    code = "scale_tax_code.in_use"


class OrdersDeliveryDayInUse(ConflictError):
    """An order day still referenced elsewhere cannot be deleted."""

    code = "orders_delivery_day.in_use"


class DeliveryStationInUse(ConflictError):
    """A DeliveryStation cannot be deleted while any of its station-days still
    carry deliveries (the billing basis) — deleting would CASCADE-wipe those
    ShareDeliveries + Share history with no recompute / charge re-plan. Move or
    wind the deliveries down first."""

    code = "delivery_station.in_use"

    def __init__(self, *, station, delivery_count) -> None:
        super().__init__(
            f"Cannot delete station '{station}': {delivery_count} delivery/ies "
            "still reference its pickup days. Move or end them first.",
            details={"station": str(station), "delivery_count": delivery_count},
        )


class DeliveryStationReferenced(ConflictError):
    """A DeliveryStation without deliveries still cannot be deleted while its
    pickup days or other rows point at it (``can_be_deleted`` reports the
    same); a station that is no longer served is set inactive instead."""

    code = "delivery_station.referenced"


class DeliveryStationDayInUse(ConflictError):
    """A DeliveryStationDay cannot be deleted while it still has deliveries —
    deleting would CASCADE-wipe those ShareDeliveries with no recompute."""

    code = "delivery_station_day.in_use"

    def __init__(self, *, station_day, delivery_count) -> None:
        super().__init__(
            f"Cannot delete pickup day '{station_day}': {delivery_count} "
            "delivery/ies still reference it. Move or end them first.",
            details={
                "station_day": str(station_day),
                "delivery_count": delivery_count,
            },
        )


class DeliveryStationDayReferenced(ConflictError):
    """A DeliveryStationDay without deliveries still cannot be deleted while
    capacity reservations, imported demand, a subscription's default pickup day
    or other rows point at it (``can_be_deleted`` reports the same)."""

    code = "delivery_station_day.referenced"


class SharesDeliveryDayInUse(ConflictError):
    """A SharesDeliveryDay cannot be deleted while any Share references it —
    deleting would CASCADE-wipe whole historical weeks of Shares, their
    deliveries and ShareContents in one call."""

    code = "shares_delivery_day.in_use"

    def __init__(self, *, delivery_day, share_count) -> None:
        super().__init__(
            f"Cannot delete delivery day '{delivery_day}': {share_count} "
            "share(s) still reference it. It cannot be removed once used.",
            details={
                "delivery_day": str(delivery_day),
                "share_count": share_count,
            },
        )


class SharesDeliveryDayReferenced(ConflictError):
    """A SharesDeliveryDay without shares still cannot be deleted while
    subscriptions collect on its pickup days or other rows point at it
    (``can_be_deleted`` reports the same)."""

    code = "shares_delivery_day.referenced"


class SharesDeliveryDayWeekdayLocked(ConflictError):
    """A delivery day can't move to another weekday while it is in use: its
    shares, deliveries and charges are planned for the old one."""

    code = "shares_delivery_day.weekday_locked"


class PaymentCycleChoiceLocked(ConflictError):
    """A payment cycle's interval can't change while subscriptions are billed
    by it: their charges are planned for the old one."""

    code = "payment_cycle.choice_locked"
