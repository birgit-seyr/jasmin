"""A subscription someone asks for themselves: a member on their own page, or
an applicant in the registration wizard. It becomes a draft the office
confirms."""

from __future__ import annotations

import datetime
from typing import Any

from apps.shared.tenants.models import TenantSettings
from core.errors import NotFoundError
from core.tenant_db import connection

from ..errors import (
    DeliveryStationOverCapacity,
    ShareTypeVariationOverCapacity,
    SubscriptionEndBeyondTerm,
)
from ..models import (
    Member,
    ShareTypeVariation,
    ShareTypeVariationGrossPrice,
    Subscription,
)
from .delivery_cycle import weeks_per_delivery
from .subscription_service import SubscriptionService
from .subscription_term import compute_term_valid_until
from .waiting_list_policy import waiting_list_enabled


def _trial_end(choice: dict, settings: TenantSettings) -> datetime.date | None:
    """The Sunday a trial starting on the request's Monday ends: the tenant's
    number of trial deliveries, in the weeks the share type's cycle takes for
    them. ``None`` while the tenant sets no number."""
    deliveries = settings.allowed_trial_subscription_duration
    if not deliveries:
        return None
    delivery_cycle = (
        ShareTypeVariation.objects.filter(pk=choice["share_type_variation"])
        .values_list("share_type__delivery_cycle", flat=True)
        .first()
    )
    weeks = deliveries * weeks_per_delivery(delivery_cycle)
    return choice["valid_from"] + datetime.timedelta(weeks=weeks, days=-1)


def _refuse_end_beyond_term(
    choice: dict, settings: TenantSettings | None, *, is_trial: bool
) -> None:
    """Refuse a request that ends after the term the tenant's rules give it:
    the trial length for a trial, else the end of the season or of one year.
    An earlier end stays allowed: the subscribe form shortens the term to the
    share size's own validity. Without a rule the requester picks the end."""
    if settings is None:
        return
    latest = _trial_end(choice, settings) if is_trial else None
    if latest is None:
        latest = compute_term_valid_until(
            choice["valid_from"],
            end_at_end_of_season=settings.subscriptions_end_at_end_of_season,
            end_after_one_year=settings.subscriptions_end_after_one_year,
            season_start_week=settings.season_start_week,
        )
    if latest is not None and choice["valid_until"] > latest:
        raise SubscriptionEndBeyondTerm(
            valid_until=choice["valid_until"], latest=latest
        )


def create_subscription_request(
    member: Member,
    choice: dict[str, Any],
    *,
    is_trial: bool = False,
    queue_when_full: bool = False,
) -> Subscription:
    """Create the draft ``choice`` (a validated
    ``MySubscriptionSubscribeSerializer`` payload) asks for, for ``member``.

    The requester sets the share size, quantity, payment cycle, station day and
    dates. The price is the size's reference price at the start date (the trial
    one for a trial, where the size has one), unless the tenant allows
    solidarity pricing, where the requested price counts and is checked against
    the floor. Everything else goes through the ``SubscriptionSerializer`` and
    ``SubscriptionService`` the office uses, so the draft reserves its place or
    joins the waiting list.

    With ``queue_when_full`` a request that finds its size or station day full
    joins the waiting list instead of being refused, as long as the tenant runs
    one. The wizard asks for this: its applicant can't be asked again.
    """
    # Imported here: the serializers import this package.
    from ..serializers import SubscriptionSerializer

    settings = TenantSettings.get_current_settings(connection.tenant)
    _refuse_end_beyond_term(choice, settings, is_trial=is_trial)

    # The price window in force at the START, not today: a start is nearly
    # always a later Monday, and a size priced only from then on is offered
    # too. The newest window wins.
    gross_price = (
        ShareTypeVariationGrossPrice.current.active_at_date(
            choice["valid_from"].isoformat()
        )
        .filter(share_type_variation_id=choice["share_type_variation"])
        .order_by("-valid_from")
        .first()
    )
    if gross_price is None or gross_price.price_per_delivery is None:
        raise NotFoundError(
            "No active price for this share-type variation",
            code="subscription.no_active_price",
        )
    reference_price = gross_price.price_per_delivery
    if is_trial and gross_price.price_per_delivery_if_trial is not None:
        reference_price = gross_price.price_per_delivery_if_trial

    requested_price = choice.get("price_per_delivery")
    allows_solidarity = bool(settings and settings.allows_solidarity_pricing)
    price_per_delivery = (
        requested_price
        if allows_solidarity and requested_price is not None
        else reference_price
    )

    data = {
        "member": str(member.id),
        "share_type_variation": choice["share_type_variation"],
        "quantity": choice["quantity"],
        "payment_cycle": choice["payment_cycle"],
        "valid_from": choice["valid_from"],
        "valid_until": choice.get("valid_until"),
        "default_delivery_station_day": choice["default_delivery_station_day"],
        "is_trial": is_trial,
        "price_per_delivery": str(price_per_delivery),
        "on_waiting_list": bool(choice.get("on_waiting_list", False)),
    }
    serializer = SubscriptionSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    try:
        return SubscriptionService().create_bare_subscription(
            dict(serializer.validated_data)
        )
    except DeliveryStationOverCapacity, ShareTypeVariationOverCapacity:
        if not queue_when_full or data["on_waiting_list"] or not waiting_list_enabled():
            raise
    return SubscriptionService().create_bare_subscription(
        {**serializer.validated_data, "on_waiting_list": True}
    )
