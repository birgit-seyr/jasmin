"""Errors of delivery stations, delivery days, tours and the packing list."""

from __future__ import annotations

import datetime

from core.errors import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)

# --------------------------------------------------------------------------- #
# Delivery stations / days / tours                                            #
# --------------------------------------------------------------------------- #


class DeliveryDayNotFound(NotFoundError):
    code = "delivery_day.not_found"


class SharesDeliveryDayNotFound(NotFoundError):
    """No active SharesDeliveryDay exists for the requested day."""

    code = "shares_delivery_day.not_found"


class PictureInvalid(BadRequestError):
    """An uploaded ``picture`` (share-type variation or delivery station) is not
    a PNG/JPEG/WEBP/GIF image within the byte and pixel caps. Raised by
    ``apps.shared.image_upload.normalize_uploaded_picture`` so a non-image
    (HTML, SVG, …) can never be stored and served from the tenant origin."""

    code = "commissioning.picture_invalid"


class DeliveryStationNotFound(BadRequestError):
    """A referenced ``delivery_station_id`` does not exist — raised by the
    tour-update input serializer so a bogus id is a field-level 400 instead of
    a generic IntegrityError-derived 409 from ``update_or_create``."""

    code = "delivery_station.not_found"


class SharedStationIdentityLocked(ForbiddenError):
    """A customer self-edit tried to rewrite identity columns on a
    ``ContactEntity`` that a ``DeliveryStation`` also owns.

    One row can back both a Reseller and a pickup station
    (``ResellerAndDeliveryStationService`` does ``get_or_create(contact=…)``),
    and the station's name and address are shown to members as a physical
    collection point. Station writes are office-only, so the customer surface
    must not reach those columns through the shared row. Contact and bank
    fields on the same row stay editable."""

    code = "my_data.shared_station_identity_locked"


class TourNumberBelowOne(BadRequestError):
    """A station-day's ``tour_number`` is below 1. Tours are numbered from 1;
    the tours page shows tour N in column N, so a 0 has no column and its
    station drops out of the planning. Rows written before the rule may still
    hold a 0, so an edit of such a row is refused too until it names a tour.
    ``field="tour_number"``."""

    code = "delivery_station_day.tour_number_below_one"

    def __init__(self) -> None:
        super().__init__(
            "Tour numbers start at 1. Assign the station day to a tour.",
            field="tour_number",
        )


class TourStationWithoutStationDay(BadRequestError):
    """The tour plan places a station that has no station-day on the delivery
    day from the week the plan applies on. The tours page only arranges the
    stations a day serves; a station-day is created in the station's dialog,
    where its start, times and capacity are set."""

    code = "delivery_station_day.missing_for_tour"

    def __init__(self, *, delivery_station, delivery_day, valid_from) -> None:
        super().__init__(
            f"Delivery station '{delivery_station}' is not served on delivery day "
            f"'{delivery_day}' from {valid_from}. Create a station day for it "
            "in the station's dialog first.",
            field="tours",
            details={
                "delivery_station": delivery_station,
                "delivery_day": delivery_day,
                "valid_from": str(valid_from),
            },
        )


class DeliveryDayValidFromInPast(BadRequestError):
    """A delivery day or station-day was CREATED with a ``valid_from`` date
    before today.

    Creation only, and the boundary is today rather than the current week's
    Monday — a move on an existing row raises
    ``DeliveryDayValidFromMoveIntoPast`` instead, which is the laxer of the two.
    400 (not the 409 ``PastWeekError``): the request is malformed input — a new
    row must take effect today or later. ``field="valid_from"``.
    """

    code = "delivery_day.valid_from_in_past"


class DeliveryDayValidFromMoveIntoPast(BadRequestError):
    """An EXISTING delivery day's or station-day's ``valid_from`` was moved back
    into a week that has already been delivered and billed.

    The Monday of the current week is the earliest start such a move may land
    on. Onboarding mode lifts the rule: there the office is dating back a
    schedule that has been running on paper. Distinct from
    ``DeliveryDayValidFromInPast`` (creation, and stricter — no onboarding
    exemption, and the boundary is today), so each message can name the
    boundary its own path actually enforces. ``field="valid_from"``.
    """

    code = "delivery_day.valid_from_move_into_past"


class DeliveryExceptionInvalidRange(BadRequestError):
    """A delivery-exception ("Lieferpause") range is malformed: ``valid_from``
    is not a Monday, ``valid_until`` is not a Sunday, or the range is inverted.
    The pause covers whole delivery weeks, so its bounds must align to them.
    """

    code = "delivery_exception.invalid_range"


class DeliveryExceptionOverlap(ConflictError):
    """A delivery-exception period would overlap an existing one for the same
    ShareTypeVariation. A variation may have several pauses, but they must not
    overlap in time (409: the request is well-formed, the state forbids it).
    """

    code = "delivery_exception.overlap"


class DeliveryExceptionOutsideVariation(BadRequestError):
    """A delivery pause lies outside the validity of its share type variation,
    where it would pause nothing. ``field`` is ``valid_from`` or
    ``valid_until``."""

    code = "delivery_exception.outside_variation"


class ShareDeliveryStationDayNotRunning(BadRequestError):
    """A delivery is placed on a station-day that doesn't run in the
    delivery's week: that week's occupancy and amounts wouldn't count it.
    ``field`` is ``delivery_station_day``."""

    code = "share_delivery.station_day_not_running"


class ShareDeliveryOutsideSubscriptionTerm(BadRequestError):
    """A delivery is placed or moved to a day outside its subscription's term:
    it would be packed but never billed. ``field`` is ``share``."""

    code = "share_delivery.outside_subscription_term"


class MemberChangeDeadlinePassed(ConflictError):
    """A member's own change to a delivery comes after the last day for it: the
    delivery date less the tenant's
    ``member_changes_deadline_days_before_delivery``. For a move to another
    weekday the earlier of the two days counts. ``details.deadline`` is that
    last day as an ISO date. Without a resolvable delivery date there is no
    deadline to name, and ``details.context`` is ``unknown``."""

    code = "share_delivery.member_change_deadline_passed"

    def __init__(self, *, deadline: datetime.date | None) -> None:
        if deadline is None:
            super().__init__(
                "This delivery can't be changed here.",
                details={"context": "unknown"},
            )
            return
        super().__init__(
            f"Changes to this delivery were possible until {deadline}.",
            details={"deadline": deadline.isoformat()},
        )


class MemberStationChangeNotAllowed(ForbiddenError):
    """A member moves one of their deliveries to another station day, or asks
    for the following weeks to move too, while the tenant's
    ``allows_delivery_station_change`` is off."""

    code = "share_delivery.member_station_change_not_allowed"

    def __init__(self) -> None:
        super().__init__(
            "The delivery station of a delivery can't be changed here.",
            field="delivery_station_day",
        )


class MemberStationInactive(BadRequestError):
    """A member moves a delivery, or its following weeks, to a station the
    office switched off: share planning, the tours and the pickup lists leave
    an inactive station out, so the box would never be packed."""

    code = "share_delivery.member_station_inactive"

    def __init__(self) -> None:
        super().__init__(
            "This delivery station takes no deliveries at the moment.",
            field="delivery_station_day",
        )


class JokersNotAvailable(BadRequestError):
    """A member takes a joker on a delivery while the tenant has jokers off or
    the delivery's share type grants none."""

    code = "share_delivery.jokers_not_available"

    def __init__(self) -> None:
        super().__init__("This delivery has no jokers.", field="joker_taken")


class DonationJokersNotAvailable(BadRequestError):
    """A member takes a donation joker on a delivery while the tenant has jokers
    or donation jokers off, or the delivery's share type grants none."""

    code = "share_delivery.donation_jokers_not_available"

    def __init__(self) -> None:
        super().__init__(
            "This delivery has no donation jokers.", field="donation_joker_taken"
        )


class JokerAllowanceUsedUp(ConflictError):
    """A member takes one more joker than the share type grants their
    subscription. The office may grant more; a member may not."""

    code = "share_delivery.joker_allowance_used_up"

    def __init__(self, *, taken: int, allowed: int) -> None:
        super().__init__(
            f"This subscription's jokers are used up ({taken} of {allowed}).",
            field="joker_taken",
            details={"taken": taken, "allowed": allowed},
        )


class DonationJokerAllowanceUsedUp(ConflictError):
    """The donation-joker twin of ``JokerAllowanceUsedUp``."""

    code = "share_delivery.donation_joker_allowance_used_up"

    def __init__(self, *, taken: int, allowed: int) -> None:
        super().__init__(
            f"This subscription's donation jokers are used up ({taken} of {allowed}).",
            field="donation_joker_taken",
            details={"taken": taken, "allowed": allowed},
        )


class DeliveryExceptionPeriodLocked(ConflictError):
    """A delivery-exception period that has already started (active or past) may
    not be edited or deleted — its deliveries/billing for the started portion
    already stand. Only future, not-yet-started pauses are mutable (409).
    """

    code = "delivery_exception.locked"


class DeliveryStationOverCapacity(ConflictError):
    """A delivery-station-day has no free slots for one of the weeks being
    assigned (a subscription's period week, or a single ShareDelivery's week).

    ``Conflict`` (409) rather than 400: the request is well-formed, but the
    resource state (the station-day is full for that week) prevents it. The
    frontend greys out full station-days, so this is the race-time backstop
    when two saves target the last slot — the second gets this.
    """

    code = "delivery_station.over_capacity"

    def __init__(
        self,
        *,
        station_day_id: str,
        year: int,
        week: int,
        capacity: int | None = None,
        occupied: int | None = None,
    ) -> None:
        super().__init__(
            f"Delivery station day {station_day_id} is full for week "
            f"{year}-{week} ({occupied}/{capacity}).",
            details={
                "station_day_id": str(station_day_id),
                "year": year,
                "week": week,
                "capacity": capacity,
                "occupied": occupied,
            },
        )


class ShareTypeVariationOverCapacity(ConflictError):
    """A share-type variation is sold out for the requested term — its
    farm-wide production cap (``ShareTypeVariation.capacity``) is exhausted.

    ``Conflict`` (409), not 400: the request is well-formed, but the state
    (the variation is full) forbids it. Twin of ``DeliveryStationOverCapacity``
    on the OTHER capacity axis — logistics (station-day) vs production
    (variation). The frontend greys out full variations from the free count; this
    is the race-time backstop when two orders target the last share.
    """

    code = "share_type_variation.over_capacity"

    def __init__(
        self,
        *,
        share_type_variation_id: str,
        capacity: int | None = None,
        occupied: int | None = None,
    ) -> None:
        super().__init__(
            f"Share type variation {share_type_variation_id} is sold out "
            f"({occupied}/{capacity}).",
            details={
                "share_type_variation_id": str(share_type_variation_id),
                "capacity": capacity,
                "occupied": occupied,
            },
        )


class WaitingListDisabled(BadRequestError):
    """The tenant has turned off the waiting list
    (``allows_waiting_list_for_subscriptions=False``), so no subscription may be
    queued and no spot offers exist. At-capacity share types are simply
    unavailable."""

    code = "waiting_list.disabled"


class WaitingListOfferNotAvailable(BadRequestError):
    """Cannot offer a freed spot for this subscription — it is neither a PENDING
    waiting-list entry nor an unconfirmed one whose offer EXPIRED (already
    offered, declined, confirmed, or never queued), or its term is over."""

    code = "waiting_list_offer.not_available"


class WaitingListOfferInvalid(NotFoundError):
    """The waiting-list offer link is invalid — no open (spot-available) offer
    matches the token (already used, declined, expired, or never existed)."""

    code = "waiting_list_offer.invalid"


class WaitingListOfferExpired(ConflictError):
    """The waiting-list offer link has expired — the member's response window
    elapsed before they accepted."""

    code = "waiting_list_offer.expired"


class WaitingListOfferMemberHasNoEmail(ConflictError):
    """The member has no email address, so the offer — a link only the email
    carries — would never reach them while the freed spot stayed on hold for
    them. Add an address to the member, then offer the spot."""

    code = "waiting_list_offer.member_has_no_email"


class WaitingListOfferEntryClosed(ConflictError):
    """No spot can be offered to this entry: the subscription was cancelled or
    rejected, or its member has cancelled the membership or was rejected. The
    offer would hold a station-day slot for an application the office turned
    down, or for a member whose subscription the confirm refuses."""

    code = "waiting_list_offer.entry_closed"


class DeliveryStationCapacityBelowOccupancy(BadRequestError):
    """Refuse setting a station-day's ``capacity`` below the shares already
    committed (confirmed deliveries + active draft reservations) for any week
    from the current ISO week onward. Past weeks are immutable and don't
    constrain the new value."""

    code = "delivery_station.capacity_below_occupancy"

    def __init__(
        self,
        *,
        capacity: int,
        peak: int,
        year: int | None = None,
        week: int | None = None,
    ) -> None:
        super().__init__(
            f"Cannot set capacity to {capacity}: {peak} share(s) are already "
            f"booked for week {year}-{week}.",
            field="capacity",
            details={
                "capacity": capacity,
                "peak": peak,
                "year": year,
                "week": week,
            },
        )


class DeliveryStationMoreThanOneFee(BadRequestError):
    """A station would carry more than one non-zero fee. Billing reads only the
    first of per box, per month and per year, so a station is paid one way."""

    code = "delivery_station.more_than_one_fee"


class DeliveryStationNameRequired(BadRequestError):
    """A station would have neither a short name nor a company name. Every
    station list and selector shows it by one of the two, so without either it
    is a blank row nobody can pick out."""

    code = "delivery_station.name_required"


class DeliveryStationFieldLocked(ConflictError):
    """A station's short name and address can't change while it can't be
    deleted, nor while its linked reseller can't: the rows using it show it by
    them, and the reseller shares its address."""

    code = "delivery_station.field_locked"


class ShareTypeVariationCapacityBelowOccupancy(BadRequestError):
    """The production-cap twin of ``DeliveryStationCapacityBelowOccupancy``: a
    variation's farm-wide ``capacity`` may not drop below the busiest
    current-or-future week's occupancy, which would push existing subscribers
    over the cap (a silent mass-waitlist). Past weeks don't constrain it."""

    code = "share_type_variation.capacity_below_occupancy"

    def __init__(self, *, capacity: int, peak: int) -> None:
        super().__init__(
            f"Cannot set capacity to {capacity}: {peak} share(s) are already "
            f"subscribed for a current or upcoming week.",
            field="capacity",
            details={"capacity": capacity, "peak": peak},
        )


# --------------------------------------------------------------------------- #
# Packing list                                                                 #
# --------------------------------------------------------------------------- #


class PackingModeSwitchChangesPacking(BadRequestError):
    """The stored packing mode can't switch to ``new_mode`` while running or
    upcoming share sizes are packed otherwise: to "boxes" while some are
    packed loose, to "bulk" while some are pre-packed. A switch to "mixed" is
    always possible."""

    code = "packing_mode.switch_changes_packing"

    def __init__(self, *, new_mode: str, sizes: str) -> None:
        super().__init__(
            f"The packing mode can't switch to {new_mode} while these share "
            f"sizes are packed otherwise: {sizes}.",
            field="packing_mode",
            details={"new_mode": new_mode, "sizes": sizes},
        )


class PackingAmountsDivergeAcrossStations(BadRequestError):
    """An all-stations packing list (no ``delivery_station`` scope) can't be
    rendered because two delivery stations carry DIFFERENT per-share amounts for
    the same (article, unit, size, variation). Collapsing them would silently
    hide one station's amount, so the caller must scope to a delivery station (or
    a tour / day where amounts are consistent — the office's granularity guard
    keeps the all-stations view to exactly those consistent cases).
    """

    code = "packing_list.amounts_diverge_across_stations"

    def __init__(
        self,
        *,
        share_article_id: str,
        unit: str,
        size: str,
        variation_id: str,
        amounts: list,
    ) -> None:
        super().__init__(
            f"Packing amounts differ across delivery stations for article "
            f"{share_article_id} ({unit}/{size}, variation {variation_id}): "
            f"{amounts}. Select a delivery station (or a tour/day where amounts "
            f"agree) to view the packing list.",
            details={
                "share_article_id": str(share_article_id),
                "unit": unit,
                "size": size,
                "variation_id": str(variation_id),
                "amounts": [str(a) for a in amounts],
            },
        )
