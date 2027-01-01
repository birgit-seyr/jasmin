"""A member's own changes to their deliveries through ``member_change``: jokers
and donation jokers within the share type's allowance, station changes while
the tenant allows them, each up to the deadline before the delivery.

The deliveries fall on Wednesdays of 2026 (week 16 is 2026-04-15); with the
default 3 days the week-16 deadline is Sunday 2026-04-12. The clock stands on
Monday 2026-04-06 unless a test moves it.
"""

from __future__ import annotations

import datetime

import pytest
import time_machine
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from apps.commissioning.models import (
    DeliveryStation,
    ShareDelivery,
    SharesDeliveryDay,
    ShareType,
    Subscription,
)
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    JasminUserFactory,
    MemberFactory,
    ShareDeliveryFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeFactory,
    ShareTypeVariationFactory,
    SubscriptionFactory,
)
from apps.shared.tenants.models import TenantSettings


@pytest.fixture(autouse=True)
def _frozen_clock():
    with time_machine.travel(datetime.datetime(2026, 4, 6, 12, 0), tick=False):
        yield


def _url(delivery) -> str:
    return reverse("share_delivery-member-change", args=[delivery.pk])


def _settings(tenant, **values) -> None:
    """The tenant's current settings with ``values``, opened a year before the
    frozen clock so ``get_current_settings`` finds them."""
    row = TenantSettings.objects.filter(tenant=tenant, valid_until__isnull=True).first()
    if row is None:
        row = TenantSettings(tenant=tenant)
    row.valid_from = timezone.now() - datetime.timedelta(days=365)
    defaults = {
        "uses_jokers": True,
        "uses_donation_jokers": True,
        "allows_delivery_station_change": False,
        "member_changes_deadline_days_before_delivery": 3,
    }
    for name, value in {**defaults, **values}.items():
        setattr(row, name, value)
    row.save()


def _delivery_day(day_number: int = 2) -> SharesDeliveryDay:
    """One open delivery day per weekday is a database rule; reuse it."""
    existing = SharesDeliveryDay.objects.filter(day_number=day_number).first()
    return existing or SharesDeliveryDayFactory(day_number=day_number)


class _Member:
    """A member with one subscription and its deliveries in ``weeks``."""

    def __init__(self, *, jokers=2, donation_jokers=1, weeks=(16,)):
        self.user = JasminUserFactory(roles=["member"])
        member = MemberFactory(user=self.user)
        share_type = ShareTypeFactory(share_option="HARVEST_SHARE")
        ShareType.objects.filter(pk=share_type.pk).update(
            amount_of_jokers=jokers, amount_of_donation_jokers=donation_jokers
        )
        self.variation = ShareTypeVariationFactory(share_type=share_type)
        self.day = _delivery_day()
        self.station_day = DeliveryStationDayFactory(delivery_day=self.day, capacity=5)
        self.subscription = SubscriptionFactory(
            member=member,
            share_type_variation=self.variation,
            default_delivery_station_day=self.station_day,
        )
        self.deliveries = {
            week: ShareDeliveryFactory(
                share=ShareFactory(
                    year=2026,
                    delivery_week=week,
                    delivery_day=self.day,
                    share_type_variation=self.variation,
                ),
                subscription=self.subscription,
                delivery_station_day=self.station_day,
            )
            for week in weeks
        }

    @property
    def client(self) -> APIClient:
        client = APIClient()
        client.force_authenticate(user=self.user)
        return client

    def change(self, week: int, body: dict):
        return self.client.post(_url(self.deliveries[week]), body, format="json")


@pytest.mark.django_db
class TestMemberJokers:
    def test_a_member_takes_a_joker_and_gives_it_back(self, tenant):
        _settings(tenant)
        member = _Member()

        taken = member.change(16, {"joker_taken": True})
        assert taken.status_code == status.HTTP_200_OK, taken.data
        assert taken.data["joker_taken"] is True
        assert taken.json()["member_change_deadline"] == "2026-04-12"

        given_back = member.change(16, {"joker_taken": False})
        assert given_back.status_code == status.HTTP_200_OK, given_back.data
        member.deliveries[16].refresh_from_db()
        assert member.deliveries[16].joker_taken is False

    def test_a_joker_beyond_the_allowance_is_refused(self, tenant):
        _settings(tenant)
        member = _Member(jokers=1, weeks=(16, 17))
        assert member.change(16, {"joker_taken": True}).status_code == 200

        response = member.change(17, {"joker_taken": True})

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.data["code"] == "share_delivery.joker_allowance_used_up"
        assert response.data["details"] == {"taken": 1, "allowed": 1}
        member.deliveries[17].refresh_from_db()
        assert member.deliveries[17].joker_taken is False

    def test_a_joker_given_back_frees_it_for_another_week(self, tenant):
        _settings(tenant)
        member = _Member(jokers=1, weeks=(16, 17))
        member.change(16, {"joker_taken": True})
        member.change(16, {"joker_taken": False})

        assert member.change(17, {"joker_taken": True}).status_code == 200

    def test_a_share_type_without_jokers_offers_none(self, tenant):
        _settings(tenant)
        member = _Member(jokers=0)

        response = member.change(16, {"joker_taken": True})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "share_delivery.jokers_not_available"

    def test_no_joker_while_the_farm_has_jokers_off(self, tenant):
        _settings(tenant, uses_jokers=False)
        member = _Member()

        response = member.change(16, {"joker_taken": True})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "share_delivery.jokers_not_available"

    def test_a_member_takes_a_donation_joker(self, tenant):
        _settings(tenant)
        member = _Member(donation_jokers=1)

        response = member.change(16, {"donation_joker_taken": True})

        assert response.status_code == status.HTTP_200_OK, response.data
        assert response.data["donation_joker_taken"] is True

    def test_a_donation_joker_beyond_the_allowance_is_refused(self, tenant):
        _settings(tenant)
        member = _Member(donation_jokers=1, weeks=(16, 17))
        member.change(16, {"donation_joker_taken": True})

        response = member.change(17, {"donation_joker_taken": True})

        assert response.status_code == status.HTTP_409_CONFLICT
        assert (
            response.data["code"] == "share_delivery.donation_joker_allowance_used_up"
        )
        assert response.data["details"] == {"taken": 1, "allowed": 1}

    @pytest.mark.parametrize(
        "flags",
        [
            {"uses_donation_jokers": False},
            {"uses_jokers": False, "uses_donation_jokers": True},
        ],
    )
    def test_no_donation_joker_while_the_farm_has_them_off(self, tenant, flags):
        _settings(tenant, **flags)
        member = _Member(donation_jokers=1)

        response = member.change(16, {"donation_joker_taken": True})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "share_delivery.donation_jokers_not_available"

    def test_a_joker_and_a_donation_joker_at_once_are_refused(self, tenant):
        _settings(tenant)
        member = _Member()

        response = member.change(
            16, {"joker_taken": True, "donation_joker_taken": True}
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        member.deliveries[16].refresh_from_db()
        assert member.deliveries[16].joker_taken is False
        assert member.deliveries[16].donation_joker_taken is False


@pytest.mark.django_db
class TestMemberChangeDeadline:
    def test_a_change_on_the_deadline_day_goes_through(self, tenant):
        _settings(tenant)
        member = _Member()

        with time_machine.travel(datetime.datetime(2026, 4, 12, 20, 0), tick=False):
            response = member.change(16, {"joker_taken": True})

        assert response.status_code == status.HTTP_200_OK, response.data

    def test_a_change_after_the_deadline_is_refused(self, tenant):
        _settings(tenant)
        member = _Member()

        with time_machine.travel(datetime.datetime(2026, 4, 13, 8, 0), tick=False):
            response = member.change(16, {"joker_taken": True})

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.data["code"] == "share_delivery.member_change_deadline_passed"
        assert response.data["details"] == {"deadline": "2026-04-12"}

    def test_the_tenant_sets_the_number_of_days(self, tenant):
        _settings(tenant, member_changes_deadline_days_before_delivery=10)
        member = _Member()

        response = member.change(16, {"joker_taken": True})

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.data["details"] == {"deadline": "2026-04-05"}

    def test_a_move_onto_an_earlier_weekday_counts_that_days_deadline(self, tenant):
        """Wednesday's deadline is Sunday, the Monday of the same week has
        Friday's: on Saturday the move onto Monday is too late."""
        _settings(tenant, allows_delivery_station_change=True)
        member = _Member()
        monday_station_day = DeliveryStationDayFactory(
            delivery_day=_delivery_day(day_number=0), capacity=5
        )

        with time_machine.travel(datetime.datetime(2026, 4, 11, 12, 0), tick=False):
            response = member.change(
                16, {"delivery_station_day": monday_station_day.pk}
            )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.data["details"] == {"deadline": "2026-04-10"}

    def test_the_delivery_list_carries_the_deadline(self, tenant):
        _settings(tenant, member_changes_deadline_days_before_delivery=5)
        member = _Member()

        response = member.client.get(
            reverse("share_delivery-list"),
            {"year": 2026, "member": member.subscription.member_id},
        )

        assert response.status_code == status.HTTP_200_OK
        assert [row["member_change_deadline"] for row in response.json()] == [
            "2026-04-10"
        ]


@pytest.mark.django_db
class TestMemberStationChange:
    def _other_station_day(self, member, capacity=5):
        return DeliveryStationDayFactory(delivery_day=member.day, capacity=capacity)

    def test_refused_while_the_farm_does_not_allow_it(self, tenant):
        _settings(tenant, allows_delivery_station_change=False)
        member = _Member()
        target = self._other_station_day(member)

        response = member.change(16, {"delivery_station_day": target.pk})

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert (
            response.data["code"] == "share_delivery.member_station_change_not_allowed"
        )
        member.deliveries[16].refresh_from_db()
        assert member.deliveries[16].delivery_station_day_id == member.station_day.pk

    def test_following_weeks_count_as_a_station_change(self, tenant):
        _settings(tenant, allows_delivery_station_change=False)
        member = _Member()

        response = member.change(16, {"apply_to_future": True})

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_the_same_station_day_with_a_joker_is_no_station_change(self, tenant):
        _settings(tenant, allows_delivery_station_change=False)
        member = _Member()

        response = member.change(
            16,
            {"delivery_station_day": member.station_day.pk, "joker_taken": True},
        )

        assert response.status_code == status.HTTP_200_OK, response.data

    def test_a_member_moves_one_week(self, tenant):
        _settings(tenant, allows_delivery_station_change=True)
        member = _Member(weeks=(16, 17))
        target = self._other_station_day(member)

        response = member.change(16, {"delivery_station_day": target.pk})

        assert response.status_code == status.HTTP_200_OK, response.data
        assert response.data["delivery_station_day"] == target.pk
        member.deliveries[17].refresh_from_db()
        assert member.deliveries[17].delivery_station_day_id == member.station_day.pk

    def test_a_member_moves_the_following_weeks_too(self, tenant):
        _settings(tenant, allows_delivery_station_change=True)
        member = _Member(weeks=(16, 17))
        target = self._other_station_day(member)

        response = member.change(
            16, {"delivery_station_day": target.pk, "apply_to_future": True}
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        member.deliveries[17].refresh_from_db()
        assert member.deliveries[17].delivery_station_day_id == target.pk

    @pytest.mark.parametrize("confirmed", [False, True])
    def test_the_member_reads_whether_the_next_term_moves_along(
        self, tenant, confirmed
    ):
        _settings(tenant, allows_delivery_station_change=True)
        member = _Member()
        target = self._other_station_day(member)
        renewal = SubscriptionFactory(
            member=member.subscription.member,
            share_type_variation=member.variation,
            default_delivery_station_day=member.station_day,
            previous_subscription=member.subscription,
            valid_from=datetime.date(2027, 1, 4),
            valid_until=datetime.date(2027, 4, 4),
        )
        Subscription.objects.filter(pk=renewal.pk).update(admin_confirmed=confirmed)

        response = member.change(
            16, {"delivery_station_day": target.pk, "apply_to_future": True}
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        renewal.refresh_from_db()
        if confirmed:
            assert renewal.default_delivery_station_day_id == member.station_day.pk
            assert response.json()["renewal_kept_station"] == {
                "valid_from": "2027-01-04",
                "delivery_station_name": member.station_day.delivery_station.short_name,
                "delivery_day_number": 2,
            }
        else:
            assert renewal.default_delivery_station_day_id == target.pk
            assert response.json()["renewal_kept_station"] is None

    def test_a_full_station_day_is_refused(self, tenant):
        _settings(tenant, allows_delivery_station_change=True)
        member = _Member()
        target = self._other_station_day(member, capacity=1)
        ShareDeliveryFactory(
            share=member.deliveries[16].share, delivery_station_day=target
        )

        response = member.change(16, {"delivery_station_day": target.pk})

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.data["code"] == "delivery_station.over_capacity"

    def test_an_inactive_station_is_refused(self, tenant):
        """Share planning, the tours and the pickup lists leave an inactive
        station out, so a box moved there would never be packed."""
        _settings(tenant, allows_delivery_station_change=True)
        member = _Member()
        target = self._other_station_day(member)
        DeliveryStation.objects.filter(pk=target.delivery_station_id).update(
            is_active=False
        )

        response = member.change(16, {"delivery_station_day": target.pk})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "share_delivery.member_station_inactive"
        member.deliveries[16].refresh_from_db()
        assert member.deliveries[16].delivery_station_day_id == member.station_day.pk

    def test_a_member_moves_a_week_to_another_weekday(self, tenant):
        """A station day on another weekday moves the delivery onto that day's
        share of the same week."""
        _settings(tenant, allows_delivery_station_change=True)
        member = _Member()
        friday = DeliveryStationDayFactory(
            delivery_day=_delivery_day(day_number=4), capacity=5
        )

        response = member.change(16, {"delivery_station_day": friday.pk})

        assert response.status_code == status.HTTP_200_OK, response.data
        delivery = member.deliveries[16]
        delivery.refresh_from_db()
        assert delivery.delivery_station_day_id == friday.pk
        assert delivery.share.delivery_day_id == friday.delivery_day_id
        assert (delivery.share.year, delivery.share.delivery_week) == (2026, 16)

    def test_a_member_cannot_leave_a_delivery_without_station(self, tenant):
        _settings(tenant, allows_delivery_station_change=True)
        member = _Member()

        response = member.change(16, {"delivery_station_day": None})

        assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
class TestMemberChangeScope:
    def test_another_members_delivery_is_not_found(self, tenant):
        _settings(tenant)
        owner = _Member()
        other = _Member()

        response = other.client.post(
            _url(owner.deliveries[16]), {"joker_taken": True}, format="json"
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        owner.deliveries[16].refresh_from_db()
        assert owner.deliveries[16].joker_taken is False

    def test_staff_without_a_member_role_is_refused(self, tenant):
        _settings(tenant)
        member = _Member()
        gardener = APIClient()
        gardener.force_authenticate(user=JasminUserFactory(roles=["gardener"]))

        response = gardener.post(
            _url(member.deliveries[16]), {"joker_taken": True}, format="json"
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        member.deliveries[16].refresh_from_db()
        assert member.deliveries[16].joker_taken is False

    def test_the_office_patch_keeps_no_joker_limit(self, tenant, api_client):
        _settings(tenant)
        member = _Member(jokers=1, weeks=(16, 17))
        member.change(16, {"joker_taken": True})

        response = api_client.patch(
            reverse("share_delivery-detail", args=[member.deliveries[17].pk]),
            {"joker_taken": True},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        assert (
            ShareDelivery.objects.filter(
                subscription=member.subscription, joker_taken=True
            ).count()
            == 2
        )
