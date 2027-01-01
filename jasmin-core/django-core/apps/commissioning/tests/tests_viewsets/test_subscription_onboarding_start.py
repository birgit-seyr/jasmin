"""Onboarding mode and the subscription start lead time.

``SubscriptionSerializer`` refuses a ``valid_from`` inside the tenant's lead
time (``subscription.start_too_soon``). While ``TenantSettings.onboarding_mode``
is on, ``SubscriptionViewSet`` lets office writes skip only that check, so the
office can enter subscriptions that are already running. Member self-service
keeps the lead time, and the end-date requirement stays. With a lead time of 0
the office may enter any start, and anyone else none before the coming Monday.
"""

from __future__ import annotations

import datetime

import pytest
import time_machine
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.request import Request
from rest_framework.test import APIClient, APIRequestFactory

from apps.commissioning.errors import SubscriptionStartTooSoon
from apps.commissioning.models import Subscription
from apps.commissioning.serializers import SubscriptionSerializer
from apps.commissioning.tests.factories import (
    CoopShareFactory,
    DeliveryStationDayFactory,
    JasminUserFactory,
    MemberFactory,
    PaymentCycleFactory,
    ShareTypeFactory,
    ShareTypeVariationFactory,
    ShareTypeVariationGrossPriceFactory,
    SubscriptionFactory,
)
from apps.commissioning.viewsets.subscriptions_viewsets import SubscriptionViewSet
from apps.shared.tenants.models import TenantSettings

ABOS_URL = reverse("abos-list")
SELF_SUBSCRIBE_URL = reverse("my_subscriptions_subscribe")
# With the frozen Monday 2026-07-20 and a two-week lead time the earliest start
# is 2026-08-03; this Monday is seven weeks in the past.
PAST_MONDAY = datetime.date(2026, 6, 1)
FUTURE_MONDAY = datetime.date(2026, 9, 7)
TERM_END = datetime.date(2026, 12, 27)  # a Sunday


@pytest.fixture(autouse=True)
def _frozen_clock():
    # A Monday away from any year boundary.
    with time_machine.travel(datetime.datetime(2026, 7, 20, 12, 0), tick=False):
        yield


def _set_tenant_settings(tenant, *, onboarding_mode: bool, min_weeks: int = 2) -> None:
    row = TenantSettings.objects.filter(tenant=tenant, valid_until__isnull=True).first()
    if row is None:
        row = TenantSettings(
            tenant=tenant, valid_from=timezone.now() - datetime.timedelta(days=365)
        )
    elif row.valid_from > timezone.now():
        # The frozen clock sits before a row opened in real time; move its start
        # back so ``get_current_settings`` sees it.
        row.valid_from = timezone.now() - datetime.timedelta(days=365)
    row.onboarding_mode = onboarding_mode
    row.min_weeks_from_creation_to_start_delivery = min_weeks
    row.save()


@pytest.fixture()
def onboarding_mode(tenant):
    _set_tenant_settings(tenant, onboarding_mode=True)


@pytest.fixture()
def onboarding_mode_off(tenant):
    _set_tenant_settings(tenant, onboarding_mode=False)


@pytest.fixture()
def no_lead_time(tenant):
    _set_tenant_settings(tenant, onboarding_mode=False, min_weeks=0)


@pytest.fixture()
def variation(tenant):
    variation = ShareTypeVariationFactory(
        share_type=ShareTypeFactory(share_option="HARVEST_SHARE")
    )
    ShareTypeVariationGrossPriceFactory(share_type_variation=variation)
    return variation


@pytest.fixture()
def station_day(tenant):
    return DeliveryStationDayFactory()


def _payload(variation, station_day, **overrides) -> dict:
    data = {
        "member": str(MemberFactory().id),
        "share_type_variation": str(variation.id),
        "valid_from": PAST_MONDAY.isoformat(),
        "valid_until": TERM_END.isoformat(),
        "quantity": 1,
        "price_per_delivery": "10.00",
        "payment_cycle": str(PaymentCycleFactory().id),
        "default_delivery_station_day": str(station_day.id),
        "is_trial": False,
    }
    data.update(overrides)
    return data


def _request_for(user) -> Request:
    request = Request(APIRequestFactory().post("/"))
    request.user = user
    return request


@pytest.mark.django_db
class TestOfficeStartFlagOff:
    def test_create_inside_the_lead_time_is_refused(
        self, api_client, onboarding_mode_off, variation, station_day
    ):
        resp = api_client.post(
            ABOS_URL, _payload(variation, station_day), format="json"
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST, resp.data
        assert resp.data["code"] == "subscription.start_too_soon"

    def test_patch_to_a_past_start_is_refused(
        self, api_client, onboarding_mode_off, variation, station_day
    ):
        draft = SubscriptionFactory(
            share_type_variation=variation,
            default_delivery_station_day=station_day,
            valid_from=FUTURE_MONDAY,
            valid_until=TERM_END,
        )
        resp = api_client.patch(
            reverse("abos-detail", kwargs={"pk": draft.pk}),
            {"valid_from": PAST_MONDAY.isoformat()},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST, resp.data
        assert resp.data["code"] == "subscription.start_too_soon"


@pytest.mark.django_db
class TestOfficeStartFlagOn:
    def test_create_with_a_past_start_is_accepted(
        self, api_client, onboarding_mode, variation, station_day
    ):
        resp = api_client.post(
            ABOS_URL, _payload(variation, station_day), format="json"
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        subscription = Subscription.objects.get(id=resp.data["id"])
        assert subscription.valid_from == PAST_MONDAY
        assert subscription.admin_confirmed is False

    def test_patch_to_a_past_start_is_accepted(
        self, api_client, onboarding_mode, variation, station_day
    ):
        draft = SubscriptionFactory(
            share_type_variation=variation,
            default_delivery_station_day=station_day,
            valid_from=FUTURE_MONDAY,
            valid_until=TERM_END,
        )
        resp = api_client.patch(
            reverse("abos-detail", kwargs={"pk": draft.pk}),
            {"valid_from": PAST_MONDAY.isoformat()},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK, resp.data
        draft.refresh_from_db()
        assert draft.valid_from == PAST_MONDAY

    def test_end_date_is_still_required(
        self, api_client, onboarding_mode, variation, station_day
    ):
        payload = _payload(variation, station_day)
        del payload["valid_until"]
        resp = api_client.post(ABOS_URL, payload, format="json")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST, resp.data
        assert resp.data["code"] == "subscription.open_ended_not_allowed"

    def test_member_self_subscribe_keeps_the_lead_time(
        self, member_user, onboarding_mode, variation, station_day
    ):
        MemberFactory(user=member_user)
        client = APIClient()
        client.force_authenticate(user=member_user)
        resp = client.post(
            SELF_SUBSCRIBE_URL,
            {
                "share_type_variation": str(variation.id),
                "quantity": 1,
                "payment_cycle": str(PaymentCycleFactory().id),
                "valid_from": PAST_MONDAY.isoformat(),
                "valid_until": TERM_END.isoformat(),
                "default_delivery_station_day": str(station_day.id),
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST, resp.data
        assert resp.data["code"] == "subscription.start_too_soon"
        assert not Subscription.objects.filter(member__user=member_user).exists()


@pytest.mark.django_db
class TestOfficeAtAnInactiveStation:
    """The office enters and confirms a subscription at an inactive station;
    the answer says so, and the page warns."""

    @pytest.fixture()
    def inactive_station_day(self, station_day):
        station_day.delivery_station.is_active = False
        station_day.delivery_station.save()
        return station_day

    def test_it_is_entered_and_confirmed(
        self, api_client, onboarding_mode_off, variation, inactive_station_day
    ):
        # Confirming the subscription confirms the member, who needs the minimum
        # of cooperative shares for it.
        member = CoopShareFactory(amount_of_coop_shares=3).member
        created = api_client.post(
            ABOS_URL,
            _payload(
                variation,
                inactive_station_day,
                member=str(member.pk),
                valid_from=FUTURE_MONDAY.isoformat(),
            ),
            format="json",
        )
        assert created.status_code == status.HTTP_201_CREATED, created.data
        assert created.data["delivery_station_is_active"] is False

        confirmed = api_client.post(
            reverse("abos-confirm", kwargs={"pk": created.data["id"]})
        )
        assert confirmed.status_code == status.HTTP_200_OK, confirmed.data
        assert confirmed.data["admin_confirmed"] is True

    def test_the_list_tells_an_active_station_from_an_inactive_one(
        self, api_client, onboarding_mode_off, inactive_station_day
    ):
        at_inactive = SubscriptionFactory(
            default_delivery_station_day=inactive_station_day
        )
        at_active = SubscriptionFactory(
            default_delivery_station_day=DeliveryStationDayFactory(
                delivery_day=inactive_station_day.delivery_day
            )
        )

        response = api_client.get(ABOS_URL)

        assert response.status_code == status.HTTP_200_OK
        assert {
            row["id"]: row["delivery_station_is_active"] for row in response.json()
        } == {at_inactive.pk: False, at_active.pk: True}


@pytest.mark.django_db
class TestSerializerLeadTimeSkip:
    def test_office_request_with_onboarding_mode_skips_the_lead_time(
        self, onboarding_mode, variation, station_day
    ):
        serializer = SubscriptionSerializer(
            data=_payload(variation, station_day),
            context={
                "request": _request_for(JasminUserFactory(roles=["office"])),
                "onboarding_mode": True,
            },
        )
        assert serializer.is_valid(), serializer.errors

    def test_member_request_with_onboarding_mode_keeps_the_lead_time(
        self, onboarding_mode, variation, station_day
    ):
        serializer = SubscriptionSerializer(
            data=_payload(variation, station_day),
            context={
                "request": _request_for(JasminUserFactory(roles=["member"])),
                "onboarding_mode": True,
            },
        )
        with pytest.raises(SubscriptionStartTooSoon):
            serializer.is_valid()

    def test_office_request_without_onboarding_mode_keeps_the_lead_time(
        self, onboarding_mode, variation, station_day
    ):
        serializer = SubscriptionSerializer(
            data=_payload(variation, station_day),
            context={"request": _request_for(JasminUserFactory(roles=["office"]))},
        )
        with pytest.raises(SubscriptionStartTooSoon):
            serializer.is_valid()


@pytest.mark.django_db
class TestStartWithoutALeadTime:
    """With a lead time of 0 the office may enter any start; anyone else
    starts on the coming Monday at the earliest."""

    def test_the_office_may_enter_a_past_start(
        self, api_client, no_lead_time, variation, station_day
    ):
        resp = api_client.post(
            ABOS_URL, _payload(variation, station_day), format="json"
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert Subscription.objects.get(id=resp.data["id"]).valid_from == PAST_MONDAY

    def test_a_member_request_is_refused_a_past_start(
        self, no_lead_time, variation, station_day
    ):
        serializer = SubscriptionSerializer(
            data=_payload(variation, station_day),
            context={"request": _request_for(JasminUserFactory(roles=["member"]))},
        )
        with pytest.raises(SubscriptionStartTooSoon):
            serializer.is_valid()

    def test_a_request_without_a_caller_is_refused_a_past_start(
        self, no_lead_time, variation, station_day
    ):
        serializer = SubscriptionSerializer(data=_payload(variation, station_day))
        with pytest.raises(SubscriptionStartTooSoon):
            serializer.is_valid()


@pytest.mark.django_db
class TestSubscriptionViewSetContext:
    @pytest.mark.parametrize("action", ["create", "update", "partial_update"])
    @pytest.mark.parametrize("enabled", [False, True])
    def test_writes_carry_the_flag(self, tenant, action, enabled):
        _set_tenant_settings(tenant, onboarding_mode=enabled)
        view = SubscriptionViewSet(action=action, format_kwarg=None)
        view.request = _request_for(JasminUserFactory(roles=["office"]))
        assert view.get_serializer_context()["onboarding_mode"] is enabled

    @pytest.mark.parametrize("action", ["list", "retrieve", "confirm"])
    def test_other_actions_leave_it_out(self, onboarding_mode, action):
        view = SubscriptionViewSet(action=action, format_kwarg=None)
        view.request = _request_for(JasminUserFactory(roles=["office"]))
        assert "onboarding_mode" not in view.get_serializer_context()

    def test_schema_generation_leaves_it_out(self, onboarding_mode):
        view = SubscriptionViewSet(
            action="create", format_kwarg=None, swagger_fake_view=True
        )
        view.request = _request_for(JasminUserFactory(roles=["office"]))
        assert "onboarding_mode" not in view.get_serializer_context()


@pytest.mark.django_db
class TestOnboardingCreateLinksTheTermBefore:
    """In onboarding mode a subscription starting the day after a term of the
    member and share type ends continues that term as its renewal, so the
    renewal sweep doesn't draft a second next term for it."""

    def _term_before(self, variation, station_day, member, *, valid_until):
        return SubscriptionFactory(
            member=member,
            share_type_variation=variation,
            default_delivery_station_day=station_day,
            valid_from=datetime.date(2026, 1, 5),
            valid_until=valid_until,
        )

    def test_the_new_term_continues_the_one_before(
        self, api_client, onboarding_mode, variation, station_day
    ):
        member = MemberFactory()
        before = self._term_before(
            variation, station_day, member, valid_until=datetime.date(2026, 5, 31)
        )

        resp = api_client.post(
            ABOS_URL,
            _payload(variation, station_day, member=str(member.id)),
            format="json",
        )

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        created = Subscription.objects.get(pk=resp.data["id"])
        assert created.previous_subscription_id == before.pk
        assert created.subscription_number == before.subscription_number
        assert created.renewal_generation == before.renewal_generation + 1

    def test_a_next_term_entered_by_hand_ends_the_declined_state(
        self, api_client, onboarding_mode, variation, station_day
    ):
        member = MemberFactory()
        before = self._term_before(
            variation, station_day, member, valid_until=datetime.date(2026, 5, 31)
        )
        Subscription.objects.filter(pk=before.pk).update(
            renewal_declined_at=timezone.now()
        )

        resp = api_client.post(
            ABOS_URL,
            _payload(variation, station_day, member=str(member.id)),
            format="json",
        )

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        created = Subscription.objects.get(pk=resp.data["id"])
        assert created.previous_subscription_id == before.pk
        before.refresh_from_db()
        assert before.renewal_declined_at is None

    def test_a_term_that_already_has_its_next_is_refused(
        self, api_client, onboarding_mode, variation, station_day
    ):
        member = MemberFactory()
        before = self._term_before(
            variation, station_day, member, valid_until=datetime.date(2026, 5, 31)
        )
        SubscriptionFactory(
            member=member,
            share_type_variation=variation,
            default_delivery_station_day=station_day,
            previous_subscription=before,
            valid_from=PAST_MONDAY,
            valid_until=TERM_END,
        )

        resp = api_client.post(
            ABOS_URL,
            _payload(variation, station_day, member=str(member.id)),
            format="json",
        )

        assert resp.status_code == status.HTTP_409_CONFLICT, resp.data
        assert resp.data["code"] == "subscription.term_already_renewed"
        assert resp.data["details"]["renewal_valid_from"] == PAST_MONDAY.isoformat()
        assert Subscription.objects.filter(member=member).count() == 2

    def test_outside_onboarding_mode_nothing_is_linked(
        self, api_client, onboarding_mode_off, variation, station_day
    ):
        member = MemberFactory()
        self._term_before(
            variation, station_day, member, valid_until=datetime.date(2026, 9, 6)
        )

        resp = api_client.post(
            ABOS_URL,
            _payload(
                variation,
                station_day,
                member=str(member.id),
                valid_from=FUTURE_MONDAY.isoformat(),
            ),
            format="json",
        )

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert (
            Subscription.objects.get(pk=resp.data["id"]).previous_subscription_id
            is None
        )
