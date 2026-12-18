"""The members of the large station, each with a confirmed subscription and
some with fruit, bread or honey on top, so the station sheets and the box
combinations have something to show."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from functools import partial
from typing import Any

from django.db import transaction

from apps.commissioning.errors import (
    DeliveryStationOverCapacity,
    ShareTypeVariationOverCapacity,
)
from apps.commissioning.models import (
    CoopShare,
    DeliveryStationDay,
    Member,
    PaymentCycle,
    ShareType,
    ShareTypeVariation,
    ShareTypeVariationGrossPrice,
    Subscription,
)
from apps.commissioning.models.choices import PaymentCycleOptions
from apps.commissioning.services.subscription_service import SubscriptionService
from apps.shared.tenants.errors import ActionRateLimitExceeded

from .catalogue import MEMBER_CITY, MEMBER_EMAIL_DOMAIN, MEMBERS
from .structure import SIZE_ORDER, FarmSetup, last_delivery_day

SUBSCRIPTION_WEEKS = 26
# Members past this many pick up at the stations of the other days instead.
LARGE_STATION_MEMBERS = 32
COOP_SHARES_PER_MEMBER = Decimal("3")
VALUE_ONE_COOP_SHARE = 100
DEFAULT_PRICE_PER_DELIVERY = Decimal("20.00")
# Subscription confirmations are capped per minute; the seed waits out the cap.
RATE_LIMIT_PAUSE_SECONDS = 61

_TRANSLITERATION = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


class _NoCapacity(Exception):
    """No size of the harvest share has room for another member."""


@dataclass
class MemberCounts:
    members: int = 0
    subscriptions: int = 0
    without_room: int = 0


def seed_members(
    setup: FarmSetup, monday: date, report: Callable[[str], None]
) -> MemberCounts:
    """Members who aren't there yet, and a subscription for every share type a
    member should have and has none running in this week and the next."""
    planned = _planned_members(setup)
    emails = [email for email, *_ in planned]
    members = {
        member.email: member for member in Member.objects.filter(email__in=emails)
    }
    running = set(
        Subscription.objects.filter(
            member__email__in=emails,
            admin_confirmed=True,
            valid_from__lte=monday,
            valid_until__gte=monday + timedelta(days=13),
        ).values_list("member__email", "share_type_variation__share_type_id")
    )
    subscriber = _Subscriber(setup, monday)
    counts = MemberCounts()
    for email, names, station_day, share_types in planned:
        missing = [
            share_type
            for share_type in share_types
            if (email, share_type.pk) not in running
        ]
        if not missing:
            continue
        subscribe = partial(
            subscriber.subscribe, members.get(email), email, names, station_day, missing
        )
        try:
            created = _waiting_out_rate_limit(subscribe, report)
        except _NoCapacity:
            counts.without_room += 1
            continue
        counts.members += int(email not in members)
        counts.subscriptions += created
    return counts


def _planned_members(
    setup: FarmSetup,
) -> list[tuple[str, tuple[str, str, str], DeliveryStationDay, list[ShareType]]]:
    """Each member's email, names and street, station day and share types:
    most at the large station, the rest spread over the other days' stations."""
    last_day = last_delivery_day(setup.station_days)
    other_station_days = [
        station_day
        for station_day in setup.station_days
        if station_day.delivery_day_id != last_day.pk
    ] or [setup.large_station_day]
    planned = []
    for index, (first_name, last_name, street) in enumerate(MEMBERS):
        email = (
            f"{first_name}.{last_name}".lower().translate(_TRANSLITERATION)
            + f"@{MEMBER_EMAIL_DOMAIN}"
        )
        station_day = (
            setup.large_station_day
            if index < LARGE_STATION_MEMBERS
            else other_station_days[index % len(other_station_days)]
        )
        share_types = [setup.harvest_type]
        if index % 3 == 0:
            share_types.append(setup.fruit_type)
        if setup.bread_type is not None and index % 5 == 1:
            share_types.append(setup.bread_type)
        if index % 4 == 2:
            share_types.append(setup.honey_type)
        planned.append(
            (email, (first_name, last_name, street), station_day, share_types)
        )
    return planned


def _waiting_out_rate_limit(
    subscribe: Callable[[], int], report: Callable[[str], None]
) -> int:
    try:
        return subscribe()
    except ActionRateLimitExceeded as error:
        if error.details.get("scope") != "per_minute":
            raise
    report("Subscription confirmations are capped per minute; waiting a minute.")
    time.sleep(RATE_LIMIT_PAUSE_SECONDS)
    return subscribe()


class _Subscriber:
    """Creates a member's subscriptions the way the office does: a draft that
    reserves its station day, then the confirmation that admits the member and
    plans their deliveries."""

    def __init__(self, setup: FarmSetup, monday: date) -> None:
        self.setup = setup
        self.valid_from = monday
        self.valid_until = monday + timedelta(weeks=SUBSCRIPTION_WEEKS, days=-1)
        self.payment_cycle = PaymentCycle.objects.get(choice=PaymentCycleOptions.WEEKLY)
        share_types = [
            setup.harvest_type,
            setup.fruit_type,
            setup.honey_type,
            *([setup.bread_type] if setup.bread_type else []),
        ]
        variations = sorted(
            ShareTypeVariation.current.active_at_date(monday).filter(
                share_type__in=share_types
            ),
            key=lambda variation: SIZE_ORDER.index(variation.size),
        )
        self.variations: dict[Any, list[ShareTypeVariation]] = {}
        for variation in variations:
            self.variations.setdefault(variation.share_type_id, []).append(variation)
        self.prices = {
            price.share_type_variation_id: price.price_per_delivery
            for price in ShareTypeVariationGrossPrice.current.active_at_date(
                monday
            ).filter(share_type_variation__in=variations)
        }
        self.turn = 0

    @transaction.atomic
    def subscribe(
        self,
        member: Member | None,
        email: str,
        names: tuple[str, str, str],
        station_day: DeliveryStationDay,
        share_types: list[ShareType],
    ) -> int:
        """Subscribe the member to ``share_types``, creating them first if
        ``member`` is None. Raises ``_NoCapacity`` (and leaves nothing
        behind) when the harvest share has no size with room; an add-on
        without room is left out."""
        if member is None:
            member = self._new_member(email, names)
        created = 0
        for share_type in share_types:
            if self._subscribe_to_any_size(member, share_type, station_day):
                created += 1
            elif share_type.pk == self.setup.harvest_type.pk:
                raise _NoCapacity
        for coop_share in CoopShare.objects.filter(
            member=member, admin_confirmed=False
        ):
            coop_share.confirm(self.setup.admin, notify=False)
        return created

    def _new_member(self, email: str, names: tuple[str, str, str]) -> Member:
        first_name, last_name, street = names
        zip_code, city = MEMBER_CITY
        member = Member.objects.create(
            first_name=first_name,
            last_name=last_name,
            email=email,
            address=street,
            zip_code=zip_code,
            city=city,
            country="Deutschland",
            is_active=True,
        )
        CoopShare.objects.create(
            member=member,
            amount_of_coop_shares=COOP_SHARES_PER_MEMBER,
            value_one_coop_share=VALUE_ONE_COOP_SHARE,
        )
        return member

    def _subscribe_to_any_size(
        self, member: Member, share_type: ShareType, station_day: DeliveryStationDay
    ) -> bool:
        """A confirmed subscription to the first size, taking turns over the
        sizes, that has room; False when none has."""
        sizes = self.variations.get(share_type.pk, [])
        self.turn += 1
        for offset in range(len(sizes)):
            variation = sizes[(self.turn + offset) % len(sizes)]
            try:
                with transaction.atomic():
                    self._subscribe(member, variation, station_day)
            except ShareTypeVariationOverCapacity, DeliveryStationOverCapacity:
                continue
            return True
        return False

    def _subscribe(
        self,
        member: Member,
        variation: ShareTypeVariation,
        station_day: DeliveryStationDay,
    ) -> None:
        subscription = SubscriptionService().create_bare_subscription(
            {
                "member": member.pk,
                "share_type_variation": variation.pk,
                "valid_from": self.valid_from,
                "valid_until": self.valid_until,
                "payment_cycle": self.payment_cycle,
                "default_delivery_station_day": station_day,
                "quantity": 1,
                "price_per_delivery": self.prices.get(
                    variation.pk, DEFAULT_PRICE_PER_DELIVERY
                ),
            }
        )
        subscription.confirm(admin_user=self.setup.admin)
