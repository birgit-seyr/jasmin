"""Tests for choices_models_viewsets.py — SharesDeliveryDay, OrdersDeliveryDay, PaymentCycle."""

from __future__ import annotations

import datetime

import pytest
import time_machine
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from apps.commissioning.models import OrdersDeliveryDay, PaymentCycle
from apps.commissioning.models.choices import PaymentCycleOptions
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    OrdersDeliveryDayFactory,
    PaymentCycleFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    SubscriptionFactory,
)
from apps.shared.tenants.models import TenantSettings


def _set_onboarding_mode(tenant, enabled: bool) -> None:
    row = TenantSettings.objects.filter(tenant=tenant, valid_until__isnull=True).first()
    if row is None:
        row = TenantSettings.objects.create(
            tenant=tenant, valid_from=timezone.now() - datetime.timedelta(days=365)
        )
    elif row.valid_from > timezone.now():
        # The frozen clock sits before a row opened in real time; move its start
        # back so ``get_current_settings`` sees it.
        row.valid_from = timezone.now() - datetime.timedelta(days=365)
    row.onboarding_mode = enabled
    row.save()


@pytest.fixture()
def onboarding_mode(tenant):
    _set_onboarding_mode(tenant, True)
    yield
    _set_onboarding_mode(tenant, False)


@pytest.fixture()
def onboarding_mode_off(tenant):
    _set_onboarding_mode(tenant, False)


# ---------------------------------------------------------------------------
# SharesDeliveryDayViewSet
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestSharesDeliveryDayViewSet:
    URL = reverse("share_delivery_day-list")

    def test_list_empty(self, api_client, tenant):
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK

    def test_list_returns_days(self, api_client, tenant):
        SharesDeliveryDayFactory()
        resp = api_client.get(self.URL)
        assert len(resp.data) >= 1

    def test_retrieve_day(self, api_client, tenant):
        dd = SharesDeliveryDayFactory()
        url = reverse("share_delivery_day-detail", kwargs={"pk": dd.pk})
        resp = api_client.get(url)
        assert resp.status_code == status.HTTP_200_OK

    def _in_use_day(self, number_of_tours, day_number, tour_number=1):
        # A delivery day a subscription references is "in use" (not deletable);
        # its one station sits on ``tour_number``.
        day = SharesDeliveryDayFactory(
            number_of_tours=number_of_tours, day_number=day_number
        )
        SubscriptionFactory(
            default_delivery_station_day=DeliveryStationDayFactory(
                delivery_day=day, tour_number=tour_number
            )
        )
        return day

    def test_tours_cannot_drop_below_a_tour_its_stations_use(self, api_client, tenant):
        day = self._in_use_day(number_of_tours=3, day_number=1, tour_number=3)
        url = reverse("share_delivery_day-detail", kwargs={"pk": day.pk})
        resp = api_client.patch(url, {"number_of_tours": 2}, format="json")
        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "shares_delivery_day.tours_reduced_while_in_use"
        assert resp.data["details"]["highest_tour"] == 3

    def test_an_emptied_count_counts_as_one_tour(self, api_client, tenant):
        day = self._in_use_day(number_of_tours=3, day_number=1, tour_number=3)
        url = reverse("share_delivery_day-detail", kwargs={"pk": day.pk})
        resp = api_client.patch(url, {"number_of_tours": None}, format="json")
        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["details"]["new_tours"] == 1

    def test_in_use_day_can_drop_tours_its_stations_dont_use(self, api_client, tenant):
        day = self._in_use_day(number_of_tours=3, day_number=1, tour_number=2)
        url = reverse("share_delivery_day-detail", kwargs={"pk": day.pk})
        resp = api_client.patch(url, {"number_of_tours": 2}, format="json")
        assert resp.status_code == status.HTTP_200_OK

    def test_a_row_saved_with_its_count_passes_though_stations_use_more_tours(
        self, api_client, tenant
    ):
        """A host's sync puts the stations on its tours and leaves the count;
        the table sends the count back with every edit of the row."""
        day = self._in_use_day(number_of_tours=1, day_number=1, tour_number=3)
        url = reverse("share_delivery_day-detail", kwargs={"pk": day.pk})
        resp = api_client.patch(
            url, {"number_of_tours": 1, "default_harvesting_day": 0}, format="json"
        )
        assert resp.status_code == status.HTTP_200_OK

    def test_an_ended_station_day_on_a_higher_tour_doesnt_hold_the_count(
        self, api_client, tenant
    ):
        with time_machine.travel(datetime.datetime(2026, 6, 1, 12, 0), tick=False):
            day = self._in_use_day(number_of_tours=3, day_number=1)
            DeliveryStationDayFactory(
                delivery_day=day,
                tour_number=3,
                valid_from=datetime.date(2026, 1, 5),
                valid_until=datetime.date(2026, 3, 1),
            )
            url = reverse("share_delivery_day-detail", kwargs={"pk": day.pk})
            resp = api_client.patch(url, {"number_of_tours": 1}, format="json")

        assert resp.status_code == status.HTTP_200_OK

    def test_in_use_day_can_raise_tours(self, api_client, tenant):
        day = self._in_use_day(number_of_tours=3, day_number=1)
        url = reverse("share_delivery_day-detail", kwargs={"pk": day.pk})
        resp = api_client.patch(url, {"number_of_tours": 4}, format="json")
        assert resp.status_code == status.HTTP_200_OK

    def test_unused_day_can_reduce_tours(self, api_client, tenant):
        day = SharesDeliveryDayFactory(number_of_tours=3, day_number=2)
        url = reverse("share_delivery_day-detail", kwargs={"pk": day.pk})
        resp = api_client.patch(url, {"number_of_tours": 2}, format="json")
        assert resp.status_code == status.HTTP_200_OK

    def test_the_weekday_of_a_day_in_use_is_fixed(self, api_client, tenant):
        day = self._in_use_day(number_of_tours=1, day_number=1)
        url = reverse("share_delivery_day-detail", kwargs={"pk": day.pk})

        refused = api_client.patch(url, {"day_number": 3}, format="json")
        unchanged = api_client.patch(
            url, {"day_number": 1, "number_of_tours": 2}, format="json"
        )

        assert refused.status_code == status.HTTP_409_CONFLICT
        assert refused.data["code"] == "shares_delivery_day.weekday_locked"
        assert unchanged.status_code == status.HTTP_200_OK

    def test_an_unused_day_can_move_to_another_weekday(self, api_client, tenant):
        day = SharesDeliveryDayFactory(day_number=2)
        DeliveryStationDayFactory(delivery_day=day)
        url = reverse("share_delivery_day-detail", kwargs={"pk": day.pk})

        resp = api_client.patch(url, {"day_number": 3}, format="json")

        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["day_number"] == 3

    def test_get_delivery_stations_false_omits_the_stations(self, api_client, tenant):
        """Prefetch flag, not a filter: an explicit false must leave the
        stations off instead of switching the prefetch on."""
        day = SharesDeliveryDayFactory(day_number=3)
        DeliveryStationDayFactory(delivery_day=day)

        for raw in ("false", "0"):
            resp = api_client.get(
                self.URL,
                {"get_delivery_stations": raw, "active_at_date": "2026-06-01"},
            )
            row = next(d for d in resp.data if d["id"] == day.id)
            assert row["delivery_stations"] == [], raw

        resp = api_client.get(
            self.URL, {"get_delivery_stations": "true", "active_at_date": "2026-06-01"}
        )
        row = next(d for d in resp.data if d["id"] == day.id)
        assert len(row["delivery_stations"]) == 1

    def test_get_delivery_stations_without_active_at_date_returns_400(
        self, api_client, tenant
    ):
        """The station prefetch resolves "active at a date" and has no answer
        without one, so the date is required rather than compared as None."""
        SharesDeliveryDayFactory(day_number=4)

        resp = api_client.get(self.URL, {"get_delivery_stations": "true"})

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "query.invalid_param"
        assert resp.data["field"] == "active_at_date"

    def test_get_delivery_stations_false_without_active_at_date_is_fine(
        self, api_client, tenant
    ):
        """Only the prefetch needs the date; not asking for stations is still
        a plain unfiltered list."""
        SharesDeliveryDayFactory(day_number=5)

        resp = api_client.get(self.URL, {"get_delivery_stations": "false"})

        assert resp.status_code == status.HTTP_200_OK

    def test_active_at_date_wins_over_active_at_date_or_future(
        self, api_client, tenant
    ):
        """The two date windows are alternatives: a request sending both gets
        the narrower one, not whichever branch runs last."""
        closed = SharesDeliveryDayFactory(
            day_number=1,
            valid_from=datetime.date(2026, 1, 5),
            valid_until=datetime.date(2026, 5, 31),
        )
        upcoming = SharesDeliveryDayFactory(
            day_number=1, valid_from=datetime.date(2026, 6, 1)
        )

        resp = api_client.get(
            self.URL,
            {
                "active_at_date": "2026-03-02",
                "active_at_date_or_future": "2026-03-02",
            },
        )

        assert resp.status_code == status.HTTP_200_OK
        returned = {row["id"] for row in resp.data}
        assert closed.id in returned
        assert upcoming.id not in returned

    def test_active_at_date_or_future_alone_also_returns_the_upcoming_day(
        self, api_client, tenant
    ):
        closed = SharesDeliveryDayFactory(
            day_number=1,
            valid_from=datetime.date(2026, 1, 5),
            valid_until=datetime.date(2026, 5, 31),
        )
        upcoming = SharesDeliveryDayFactory(
            day_number=1, valid_from=datetime.date(2026, 6, 1)
        )

        resp = api_client.get(self.URL, {"active_at_date_or_future": "2026-03-02"})

        assert resp.status_code == status.HTTP_200_OK
        returned = {row["id"] for row in resp.data}
        assert {closed.id, upcoming.id} <= returned

    def test_future_without_active_at_date_returns_400(self, api_client, tenant):
        """ "Future" is measured against a date, so the flag has no meaning
        without one and is refused instead of silently ignored."""
        SharesDeliveryDayFactory(day_number=6)

        resp = api_client.get(self.URL, {"future": "true"})

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "query.invalid_param"
        assert resp.data["field"] == "active_at_date"

    def test_future_false_without_active_at_date_is_fine(self, api_client, tenant):
        SharesDeliveryDayFactory(day_number=6)

        resp = api_client.get(self.URL, {"future": "false"})

        assert resp.status_code == status.HTTP_200_OK

    def test_future_with_active_at_date_returns_the_not_yet_active_days(
        self, api_client, tenant
    ):
        active = SharesDeliveryDayFactory(
            day_number=1,
            valid_from=datetime.date(2026, 1, 5),
            valid_until=datetime.date(2026, 5, 31),
        )
        upcoming = SharesDeliveryDayFactory(
            day_number=1, valid_from=datetime.date(2026, 6, 1)
        )

        resp = api_client.get(
            self.URL, {"future": "true", "active_at_date": "2026-03-02"}
        )

        assert resp.status_code == status.HTTP_200_OK
        returned = {row["id"] for row in resp.data}
        assert upcoming.id in returned
        assert active.id not in returned

    def test_need_info_on_tours_false_omits_used_tours(self, api_client, tenant):
        day = SharesDeliveryDayFactory(day_number=3)
        DeliveryStationDayFactory(delivery_day=day, tour_number=2)

        for raw in ("false", "0"):
            resp = api_client.get(
                self.URL,
                {"need_info_on_tours": raw, "active_at_date": "2026-06-01"},
            )
            row = next(d for d in resp.data if d["id"] == day.id)
            assert "used_tours" not in row, raw

        resp = api_client.get(
            self.URL, {"need_info_on_tours": "true", "active_at_date": "2026-06-01"}
        )
        row = next(d for d in resp.data if d["id"] == day.id)
        assert row["used_tours"] == [2]

    def test_day_without_station_days_has_null_used_tours(self, api_client, tenant):
        day = SharesDeliveryDayFactory(day_number=4)

        resp = api_client.get(
            self.URL, {"need_info_on_tours": "true", "active_at_date": "2026-06-01"}
        )

        row = next(d for d in resp.data if d["id"] == day.id)
        assert row["used_tours"] is None


# ---------------------------------------------------------------------------
# SharesDeliveryDayViewSet — moving valid_from
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestSharesDeliveryDayValidFromMove:
    """PATCHing the START of a delivery day's window.

    Moving it LATER past existing children is refused in every mode: nothing
    re-homes them — the child-migration services run only on the
    create/succession path — so the row would silently stop covering rows that
    still point at it. Moving it EARLIER into a week that has already been
    delivered is refused too, unless the tenant is in onboarding mode and is
    entering a schedule that has been running on paper.
    """

    @pytest.fixture(autouse=True)
    def _frozen_clock(self):
        # A Monday away from any year boundary. The current week starts
        # 2026-02-02, so the rows built at 2026-01-05 start in a past week
        # while 2026-06-01 stays comfortably in the future.
        with time_machine.travel(datetime.datetime(2026, 2, 2, 12, 0), tick=False):
            yield

    @staticmethod
    def _url(day):
        return reverse("share_delivery_day-detail", kwargs={"pk": day.pk})

    def test_moving_start_later_past_existing_shares_returns_409(
        self, api_client, tenant, onboarding_mode_off
    ):
        day = SharesDeliveryDayFactory(valid_from=datetime.date(2026, 1, 5))
        # ISO week 15/2026 starts 2026-04-06 — before the proposed new start.
        ShareFactory(delivery_day=day, year=2026, delivery_week=15)

        resp = api_client.patch(
            self._url(day), {"valid_from": "2026-06-01"}, format="json"
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "shares_delivery_day.start_move_strands_children"
        assert resp.data["details"]["stranded_count"] == 1
        day.refresh_from_db()
        assert day.valid_from == datetime.date(2026, 1, 5)

    def test_moving_start_later_past_existing_station_days_returns_409(
        self, api_client, tenant, onboarding_mode_off
    ):
        day = SharesDeliveryDayFactory(valid_from=datetime.date(2026, 1, 5))
        DeliveryStationDayFactory(
            delivery_day=day, valid_from=datetime.date(2026, 1, 5)
        )

        resp = api_client.patch(
            self._url(day), {"valid_from": "2026-06-01"}, format="json"
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "shares_delivery_day.start_move_strands_children"
        day.refresh_from_db()
        assert day.valid_from == datetime.date(2026, 1, 5)

    def test_moving_start_later_past_children_stays_refused_in_onboarding_mode(
        self, api_client, tenant, onboarding_mode
    ):
        """Onboarding opens the earlier direction only — the later move still
        strands the children pointing at this day."""
        day = SharesDeliveryDayFactory(valid_from=datetime.date(2026, 1, 5))
        ShareFactory(delivery_day=day, year=2026, delivery_week=15)

        resp = api_client.patch(
            self._url(day), {"valid_from": "2026-06-01"}, format="json"
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "shares_delivery_day.start_move_strands_children"
        day.refresh_from_db()
        assert day.valid_from == datetime.date(2026, 1, 5)

    def test_moving_start_into_a_past_week_is_refused(
        self, api_client, tenant, onboarding_mode_off
    ):
        day = SharesDeliveryDayFactory(valid_from=datetime.date(2026, 1, 5))
        ShareFactory(delivery_day=day, year=2026, delivery_week=15)

        resp = api_client.patch(
            self._url(day), {"valid_from": "2025-11-03"}, format="json"
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "delivery_day.valid_from_move_into_past"
        day.refresh_from_db()
        assert day.valid_from == datetime.date(2026, 1, 5)

    def test_moving_start_into_a_past_week_is_allowed_in_onboarding_mode(
        self, api_client, tenant, onboarding_mode
    ):
        """Widening the window backwards strands nothing, and the office is
        entering a schedule that has been running for a while."""
        day = SharesDeliveryDayFactory(valid_from=datetime.date(2026, 1, 5))
        ShareFactory(delivery_day=day, year=2026, delivery_week=15)

        resp = api_client.patch(
            self._url(day), {"valid_from": "2025-11-03"}, format="json"
        )

        assert resp.status_code == status.HTTP_200_OK
        day.refresh_from_db()
        assert day.valid_from == datetime.date(2025, 11, 3)

    def test_moving_start_later_with_nothing_before_it_is_allowed(
        self, api_client, tenant, onboarding_mode_off
    ):
        day = SharesDeliveryDayFactory(valid_from=datetime.date(2026, 1, 5))
        # Week 40/2026 starts 2026-09-28 — after the proposed new start.
        ShareFactory(delivery_day=day, year=2026, delivery_week=40)

        resp = api_client.patch(
            self._url(day), {"valid_from": "2026-06-01"}, format="json"
        )

        assert resp.status_code == status.HTTP_200_OK
        day.refresh_from_db()
        assert day.valid_from == datetime.date(2026, 6, 1)


# ---------------------------------------------------------------------------
# OrdersDeliveryDayViewSet
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestOrdersDeliveryDayViewSet:
    URL = reverse("orders_delivery_day-list")

    def test_list_empty(self, api_client, tenant):
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK

    def test_list_returns_days(self, api_client, tenant):
        OrdersDeliveryDayFactory()
        resp = api_client.get(self.URL)
        assert len(resp.data) >= 1

    def test_create_day(self, api_client, tenant):
        """An orders delivery day carries no validity window — there is no
        start date to judge, so a plain day_number is enough."""
        resp = api_client.post(self.URL, {"day_number": 3}, format="json")

        assert resp.status_code == status.HTTP_201_CREATED
        assert resp.data["day_number"] == 3

    def test_create_duplicate_day_number_is_rejected(self, api_client, tenant):
        """day_number is unique and nothing supersedes the existing row."""
        existing = OrdersDeliveryDayFactory(day_number=4)

        resp = api_client.post(self.URL, {"day_number": 4}, format="json")

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert OrdersDeliveryDay.objects.filter(day_number=4).count() == 1
        existing.refresh_from_db()
        assert existing.day_number == 4


# ---------------------------------------------------------------------------
# PaymentCycleViewSet
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestPaymentCycleViewSet:
    URL = reverse("payment_cycle-list")

    def test_list_empty(self, api_client, tenant):
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK

    def test_list_returns_cycles(self, api_client, tenant):
        PaymentCycleFactory()
        resp = api_client.get(self.URL)
        assert len(resp.data) >= 1

    def test_filter_is_active(self, api_client, tenant):
        active = PaymentCycleFactory()
        # The factory hands back the seeded row of an interval as it is stored.
        inactive = PaymentCycleFactory(choice="QUARTERLY")
        PaymentCycle.objects.filter(pk=inactive.pk).update(is_active=False)
        resp = api_client.get(self.URL, {"is_active": "true"})
        ids = {row["id"] for row in resp.data}
        assert str(active.id) in ids
        assert str(inactive.id) not in ids

    def _patch_choice(self, api_client, cycle):
        """Change ``cycle`` to an interval no other cycle has."""
        other = next(
            choice for choice in PaymentCycleOptions.values if choice != cycle.choice
        )
        PaymentCycle.objects.filter(choice=other).delete()
        return api_client.patch(
            reverse("payment_cycle-detail", args=[cycle.pk]),
            {"choice": other},
            format="json",
        )

    def test_the_interval_subscriptions_are_billed_by_is_fixed(
        self, api_client, tenant
    ):
        cycle = SubscriptionFactory().payment_cycle

        refused = self._patch_choice(api_client, cycle)
        switched_off = api_client.patch(
            reverse("payment_cycle-detail", args=[cycle.pk]),
            {"choice": cycle.choice, "is_active": False},
            format="json",
        )

        assert refused.status_code == status.HTTP_409_CONFLICT
        assert refused.data["code"] == "payment_cycle.choice_locked"
        assert switched_off.status_code == status.HTTP_200_OK

    def test_the_interval_of_an_unused_cycle_can_change(self, api_client, tenant):
        resp = self._patch_choice(api_client, PaymentCycleFactory())
        assert resp.status_code == status.HTTP_200_OK
