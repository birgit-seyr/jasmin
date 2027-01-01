"""Tests for delivery_viewsets.py — DeliveryStation, DeliveryStationDay, DeliveryTours."""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
import time_machine
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from apps.commissioning.models import DeliveryStation, DeliveryStationDay, ShareContent
from apps.commissioning.tests.factories import (
    DefaultShareContentFactory,
    DeliveryStationDayFactory,
    DeliveryStationFactory,
    ShareArticleFactory,
    ShareContentFactory,
    ShareDeliveryFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeFactory,
    ShareTypeVariationFactory,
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
# DeliveryStationViewSet
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestDeliveryStationViewSet:
    URL = reverse("delivery_station-list")

    def test_list_empty(self, api_client, tenant):
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data == []

    def test_list_returns_stations(self, api_client, tenant):
        DeliveryStationFactory()
        resp = api_client.get(self.URL)
        assert len(resp.data) >= 1

    def test_filter_is_active(self, api_client, tenant):
        active = DeliveryStationFactory(is_active=True)
        inactive = DeliveryStationFactory(is_active=False)
        resp = api_client.get(self.URL, {"is_active": "true"})
        ids = {row["id"] for row in resp.data}
        assert str(active.id) in ids
        assert str(inactive.id) not in ids

    def test_short_name_takes_150_characters(self, api_client, tenant):
        created = api_client.post(self.URL, {"short_name": "A" * 150}, format="json")
        assert created.status_code == status.HTTP_201_CREATED, created.data
        assert created.data["short_name"] == "A" * 150

        url = reverse("delivery_station-detail", kwargs={"pk": created.data["id"]})
        changed = api_client.patch(url, {"short_name": "B" * 150}, format="json")
        assert changed.status_code == status.HTTP_200_OK, changed.data
        assert DeliveryStation.objects.get(pk=created.data["id"]).short_name == (
            "B" * 150
        )

    def test_retrieve_station(self, api_client, tenant):
        ds = DeliveryStationFactory()
        url = reverse("delivery_station-detail", kwargs={"pk": ds.pk})
        resp = api_client.get(url)
        assert resp.status_code == status.HTTP_200_OK

    def test_can_be_deleted_reflects_delivery_station_days(self, api_client, tenant):
        # A station configured with a delivery-station-day is undeletable: the
        # day CASCADEs off the station but is itself PROTECTed downstream
        # (import demand rows / share content / a member's default station-day),
        # so deleting the station would raise ProtectedError mid-cascade. The
        # office must not be offered a delete button -> can_be_deleted is False.
        # A bare station (no days) is still deletable.
        plain = DeliveryStationFactory()
        dsd = DeliveryStationDayFactory()
        configured = dsd.delivery_station

        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK
        flags = {s["id"]: s["can_be_deleted"] for s in resp.data}
        assert flags[str(plain.id)] is True
        assert flags[str(configured.id)] is False

    def test_filter_by_member_returns_only_subscribed_stations(
        self, api_client, tenant
    ):
        # A confirmed, still-running subscription pins the member to station A
        # (its default_delivery_station_day's station).
        dsd = DeliveryStationDayFactory()
        station_a = dsd.delivery_station
        sub = SubscriptionFactory(
            default_delivery_station_day=dsd,
            admin_confirmed=True,
        )
        # An unrelated station the member has no subscription to.
        station_b = DeliveryStationFactory()

        resp = api_client.get(self.URL, {"member": str(sub.member.id)})
        assert resp.status_code == status.HTTP_200_OK
        ids = {s["id"] for s in resp.data}
        assert str(station_a.id) in ids
        assert str(station_b.id) not in ids

    def test_filter_by_member_excludes_unconfirmed_subscription(
        self, api_client, tenant
    ):
        # A not-yet-confirmed subscription must NOT surface its station.
        dsd = DeliveryStationDayFactory()
        sub = SubscriptionFactory(
            default_delivery_station_day=dsd,
            admin_confirmed=False,
        )
        resp = api_client.get(self.URL, {"member": str(sub.member.id)})
        assert resp.status_code == status.HTTP_200_OK
        ids = {s["id"] for s in resp.data}
        assert str(dsd.delivery_station.id) not in ids

    def test_filter_by_delivery_day_lists_a_superseded_station_once(
        self, api_client, tenant
    ):
        # A station day with a successor leaves two rows for one station on the
        # same delivery day; the join must not repeat the station.
        closed = DeliveryStationDayFactory(
            valid_from=datetime.date(2026, 1, 5),
            valid_until=datetime.date(2026, 3, 1),
        )
        DeliveryStationDayFactory(
            delivery_station=closed.delivery_station,
            delivery_day=closed.delivery_day,
            valid_from=datetime.date(2026, 3, 2),
        )

        resp = api_client.get(self.URL, {"delivery_day": str(closed.delivery_day.id)})

        assert resp.status_code == status.HTTP_200_OK
        assert [s["id"] for s in resp.data] == [str(closed.delivery_station.id)]

    def test_member_role_can_list(self, anon_client, member_user, tenant):
        # Members read the list too (their member-detail stations card).
        DeliveryStationFactory()
        anon_client.force_authenticate(user=member_user)
        resp = anon_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK


@pytest.mark.django_db
class TestStationsOfAWeek:
    """A week page lists the stations a day served that week: one that closed
    since, even deactivated, still shows; one that opens later does not."""

    URL = reverse("delivery_station-list")

    @time_machine.travel(datetime.datetime(2026, 11, 4, 12, 0), tick=False)
    def test_lists_the_stations_served_in_the_week(self, api_client, tenant):
        day = SharesDeliveryDayFactory(day_number=2)
        closed = DeliveryStationDayFactory(
            delivery_day=day,
            valid_until=datetime.date(2026, 6, 28),
            delivery_station=DeliveryStationFactory(is_active=False),
        )
        later = DeliveryStationDayFactory(
            delivery_day=day, valid_from=datetime.date(2026, 12, 28)
        )

        resp = api_client.get(
            self.URL, {"delivery_day": str(day.id), "active_at_date": "2026-05-16"}
        )

        assert resp.status_code == status.HTTP_200_OK
        listed = {row["id"] for row in resp.data}
        assert str(closed.delivery_station_id) in listed
        assert str(later.delivery_station_id) not in listed


@pytest.mark.django_db
class TestDeliveryStationDetailRoutesIgnoreListFilters:
    """A filter on a detail or write URL must not narrow the row away: the
    write has already committed by the time its response row is re-read."""

    URL = reverse("delivery_station-list")

    @staticmethod
    def _detail_url(station):
        return reverse("delivery_station-detail", kwargs={"pk": station.pk})

    def test_create_with_an_excluding_filter_answers_the_new_row(
        self, api_client, tenant
    ):
        resp = api_client.post(
            f"{self.URL}?is_active=false", {"short_name": "Farm shop"}, format="json"
        )

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert resp.data["is_active"] is True
        assert DeliveryStation.objects.filter(short_name="Farm shop").count() == 1

    def test_create_with_a_malformed_filter_answers_the_new_row(
        self, api_client, tenant
    ):
        resp = api_client.post(
            f"{self.URL}?is_active=maybe", {"short_name": "Market"}, format="json"
        )

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert DeliveryStation.objects.filter(short_name="Market").count() == 1

    def test_patch_that_moves_the_row_out_of_its_filter_still_answers(
        self, api_client, tenant
    ):
        station = DeliveryStationFactory(is_active=True)

        resp = api_client.patch(
            f"{self._detail_url(station)}?is_active=true",
            {"is_active": False},
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK, resp.data
        assert resp.data["is_active"] is False
        station.refresh_from_db()
        assert station.is_active is False

    def test_retrieve_with_an_excluding_filter_still_answers(self, api_client, tenant):
        station = DeliveryStationFactory(is_active=True)

        resp = api_client.get(f"{self._detail_url(station)}?is_active=false")

        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["id"] == str(station.id)


# ---------------------------------------------------------------------------
# DeliveryStationDayViewSet
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestDeliveryStationDayViewSet:
    URL = reverse("delivery_station_day-list")

    def test_list_empty(self, api_client, tenant):
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK

    def test_list_returns_entries(self, api_client, tenant):
        DeliveryStationDayFactory()
        resp = api_client.get(self.URL)
        assert len(resp.data) >= 1

    def test_filter_by_delivery_station(self, api_client, tenant):
        dsd = DeliveryStationDayFactory()
        resp = api_client.get(
            self.URL, {"delivery_station": str(dsd.delivery_station.id)}
        )
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) >= 1

    def test_filter_by_delivery_day(self, api_client, tenant):
        dsd = DeliveryStationDayFactory()
        resp = api_client.get(self.URL, {"delivery_day": str(dsd.delivery_day.id)})
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) >= 1

    def test_flags_a_station_day_that_is_on_no_tour(self, api_client, tenant):
        day = SharesDeliveryDayFactory(day_number=2)
        on_tour = DeliveryStationDayFactory(
            delivery_day=day, tour_number=2, stop_order=1
        )
        off_tour = DeliveryStationDayFactory(delivery_day=day, stop_order=None)

        resp = api_client.get(self.URL, {"delivery_day": str(day.id)})

        assert resp.status_code == status.HTTP_200_OK
        missing = {row["id"]: row["tour_assignment_missing"] for row in resp.data}
        assert missing == {str(on_tour.id): False, str(off_tour.id): True}

    @time_machine.travel(datetime.datetime(2026, 11, 4, 12, 0), tick=False)
    def test_a_station_day_taken_off_its_tour_reads_as_missing_from_next_week(
        self, api_client, tenant
    ):
        day = SharesDeliveryDayFactory(day_number=2)
        kept = DeliveryStationDayFactory(delivery_day=day, tour_number=1, stop_order=1)
        dropped = DeliveryStationDayFactory(
            delivery_day=day, tour_number=1, stop_order=2
        )

        resp = api_client.post(
            reverse("delivery_tours-update-tours"),
            {
                "delivery_day": str(day.id),
                "tours": [
                    {
                        "tour_number": 1,
                        "positions": [
                            {
                                "position": 1,
                                "delivery_station_id": str(kept.delivery_station_id),
                            }
                        ],
                    }
                ],
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK

        resp = api_client.get(self.URL, {"delivery_day": str(day.id)})
        missing = {row["id"]: row["tour_assignment_missing"] for row in resp.data}
        successor = DeliveryStationDay.objects.get(
            delivery_station=dropped.delivery_station,
            delivery_day=day,
            valid_from=datetime.date(2026, 11, 9),
        )
        assert missing == {
            str(kept.id): False,
            str(dropped.id): False,
            str(successor.id): True,
        }

    def test_filter_by_member_returns_only_assigned_station_days(
        self, api_client, tenant
    ):
        # A confirmed, still-running subscription assigns the member to station-day
        # A (its default_delivery_station_day); a second station-day is unrelated.
        # Distinct day_numbers so the two SharesDeliveryDays don't collide on the
        # one-open-per-day_number constraint.
        dsd_a = DeliveryStationDayFactory(
            delivery_day=SharesDeliveryDayFactory(day_number=1)
        )
        dsd_b = DeliveryStationDayFactory(
            delivery_day=SharesDeliveryDayFactory(day_number=3)
        )
        sub = SubscriptionFactory(
            default_delivery_station_day=dsd_a,
            admin_confirmed=True,
        )
        resp = api_client.get(self.URL, {"member": str(sub.member.id)})
        assert resp.status_code == status.HTTP_200_OK
        ids = {row["id"] for row in resp.data}
        assert str(dsd_a.id) in ids
        assert str(dsd_b.id) not in ids

    def test_filter_by_member_excludes_unconfirmed_subscription(
        self, api_client, tenant
    ):
        # A not-yet-confirmed subscription must NOT surface its station-day.
        dsd = DeliveryStationDayFactory()
        sub = SubscriptionFactory(
            default_delivery_station_day=dsd,
            admin_confirmed=False,
        )
        resp = api_client.get(self.URL, {"member": str(sub.member.id)})
        assert resp.status_code == status.HTTP_200_OK
        ids = {row["id"] for row in resp.data}
        assert str(dsd.id) not in ids

    def test_member_cannot_query_another_members_station_days(
        self, anon_client, member_user, tenant
    ):
        # A crafted ?member=<other id> from a non-staff member is rejected — the
        # member↔station-day association must not be readable cross-member.
        other = SubscriptionFactory(admin_confirmed=True)
        anon_client.force_authenticate(user=member_user)
        resp = anon_client.get(self.URL, {"member": str(other.member.id)})
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_filter_by_member_includes_reassigned_upcoming_delivery(
        self, api_client, tenant
    ):
        # Subscription defaults to station-day A, but the member reassigned an
        # UPCOMING delivery to station-day B — both must appear.
        dsd_a = DeliveryStationDayFactory(
            delivery_day=SharesDeliveryDayFactory(day_number=1)
        )
        dsd_b = DeliveryStationDayFactory(
            delivery_day=SharesDeliveryDayFactory(day_number=3)
        )
        sub = SubscriptionFactory(
            default_delivery_station_day=dsd_a,
            admin_confirmed=True,
        )
        future_share = ShareFactory(
            delivery_day=dsd_b.delivery_day,
            share_type_variation=sub.share_type_variation,
            year=2027,
            delivery_week=15,
        )
        ShareDeliveryFactory(
            subscription=sub, share=future_share, delivery_station_day=dsd_b
        )
        resp = api_client.get(self.URL, {"member": str(sub.member.id)})
        assert resp.status_code == status.HTTP_200_OK
        ids = {row["id"] for row in resp.data}
        assert str(dsd_a.id) in ids
        assert str(dsd_b.id) in ids

    def test_filter_by_member_excludes_past_reassigned_delivery(
        self, api_client, tenant
    ):
        # A PAST one-off reassignment isn't actionable — station-day B must NOT
        # surface just because an old delivery used it.
        dsd_a = DeliveryStationDayFactory(
            delivery_day=SharesDeliveryDayFactory(day_number=1)
        )
        dsd_b = DeliveryStationDayFactory(
            delivery_day=SharesDeliveryDayFactory(day_number=3)
        )
        sub = SubscriptionFactory(
            default_delivery_station_day=dsd_a,
            admin_confirmed=True,
        )
        past_share = ShareFactory(
            delivery_day=dsd_b.delivery_day,
            share_type_variation=sub.share_type_variation,
            year=2020,
            delivery_week=15,
        )
        ShareDeliveryFactory(
            subscription=sub, share=past_share, delivery_station_day=dsd_b
        )
        resp = api_client.get(self.URL, {"member": str(sub.member.id)})
        assert resp.status_code == status.HTTP_200_OK
        ids = {row["id"] for row in resp.data}
        assert str(dsd_a.id) in ids
        assert str(dsd_b.id) not in ids

    def test_capacity_without_year_week_returns_null(self, api_client, tenant):
        DeliveryStationDayFactory(capacity=10)
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data[0]["capacity_by_week"] is None

    def test_capacity_no_deliveries(self, api_client, tenant):
        dsd = DeliveryStationDayFactory(capacity=10)
        resp = api_client.get(
            self.URL, {"year": 2026, "delivery_week": 15, "num_weeks": 1}
        )
        assert resp.status_code == status.HTTP_200_OK
        entry = next(e for e in resp.data if e["id"] == str(dsd.id))
        assert entry["capacity_by_week"]["2026-15"]["occupied"] == 0
        assert entry["capacity_by_week"]["2026-15"]["free"] == 10

    def test_capacity_counts_harvest_shares(self, api_client, tenant):
        dd = SharesDeliveryDayFactory(day_number=3)
        dsd = DeliveryStationDayFactory(delivery_day=dd, capacity=10)

        # Create 3 HARVEST_SHARE deliveries (each needs unique share_type for variation unique_together)
        for _ in range(3):
            harvest_type = ShareTypeFactory(share_option="HARVEST_SHARE")
            harvest_var = ShareTypeVariationFactory(share_type=harvest_type)
            share = ShareFactory(
                delivery_day=dd,
                share_type_variation=harvest_var,
                year=2026,
                delivery_week=15,
            )
            ShareDeliveryFactory(share=share, delivery_station_day=dsd)

        resp = api_client.get(
            self.URL, {"year": 2026, "delivery_week": 15, "num_weeks": 1}
        )
        entry = next(e for e in resp.data if e["id"] == str(dsd.id))
        assert entry["capacity_by_week"]["2026-15"]["occupied"] == 3
        assert entry["capacity_by_week"]["2026-15"]["free"] == 7

    def test_capacity_counts_fruit_shares(self, api_client, tenant):
        dd = SharesDeliveryDayFactory(day_number=4)
        dsd = DeliveryStationDayFactory(delivery_day=dd, capacity=5)

        for _ in range(2):
            fruit_type = ShareTypeFactory(share_option="HARVEST_SHARE_FRUIT")
            fruit_var = ShareTypeVariationFactory(share_type=fruit_type)
            share = ShareFactory(
                delivery_day=dd,
                share_type_variation=fruit_var,
                year=2026,
                delivery_week=15,
            )
            ShareDeliveryFactory(share=share, delivery_station_day=dsd)

        resp = api_client.get(
            self.URL, {"year": 2026, "delivery_week": 15, "num_weeks": 1}
        )
        entry = next(e for e in resp.data if e["id"] == str(dsd.id))
        assert entry["capacity_by_week"]["2026-15"]["occupied"] == 2
        assert entry["capacity_by_week"]["2026-15"]["free"] == 3

    def test_capacity_excludes_other_share_types(self, api_client, tenant):
        dd = SharesDeliveryDayFactory(day_number=5)
        dsd = DeliveryStationDayFactory(delivery_day=dd, capacity=10)

        # HARVEST_SHARE counts
        harvest_type = ShareTypeFactory(share_option="HARVEST_SHARE")
        harvest_var = ShareTypeVariationFactory(share_type=harvest_type)
        share_h = ShareFactory(
            delivery_day=dd,
            share_type_variation=harvest_var,
            year=2026,
            delivery_week=15,
        )
        ShareDeliveryFactory(share=share_h, delivery_station_day=dsd)

        # An ADDITIONAL (packed-along) share does NOT count — it takes no slot.
        chicken_type = ShareTypeFactory(
            share_option="CHICKEN_SHARE", is_additional_share_type=True
        )
        chicken_var = ShareTypeVariationFactory(share_type=chicken_type)
        share_c = ShareFactory(
            delivery_day=dd,
            share_type_variation=chicken_var,
            year=2026,
            delivery_week=15,
        )
        ShareDeliveryFactory(share=share_c, delivery_station_day=dsd)

        resp = api_client.get(
            self.URL, {"year": 2026, "delivery_week": 15, "num_weeks": 1}
        )
        entry = next(e for e in resp.data if e["id"] == str(dsd.id))
        assert entry["capacity_by_week"]["2026-15"]["occupied"] == 1  # only harvest
        assert entry["capacity_by_week"]["2026-15"]["free"] == 9

    def test_capacity_counts_standalone_non_harvest_share(self, api_client, tenant):
        # Capacity keys on is_additional_share_type, NOT the share_option: a
        # STANDALONE (non-additional) share occupies a slot even when it isn't a
        # harvest share — a standalone chicken box takes a pickup slot.
        dd = SharesDeliveryDayFactory(day_number=6)
        dsd = DeliveryStationDayFactory(delivery_day=dd, capacity=10)
        chicken_type = ShareTypeFactory(
            share_option="CHICKEN_SHARE", is_additional_share_type=False
        )
        chicken_var = ShareTypeVariationFactory(share_type=chicken_type)
        share_c = ShareFactory(
            delivery_day=dd,
            share_type_variation=chicken_var,
            year=2026,
            delivery_week=15,
        )
        ShareDeliveryFactory(share=share_c, delivery_station_day=dsd)

        resp = api_client.get(
            self.URL, {"year": 2026, "delivery_week": 15, "num_weeks": 1}
        )
        entry = next(e for e in resp.data if e["id"] == str(dsd.id))
        assert entry["capacity_by_week"]["2026-15"]["occupied"] == 1

    def test_capacity_different_week_not_counted(self, api_client, tenant):
        dd = SharesDeliveryDayFactory(day_number=0)
        dsd = DeliveryStationDayFactory(delivery_day=dd, capacity=10)

        harvest_type = ShareTypeFactory(share_option="HARVEST_SHARE")
        harvest_var = ShareTypeVariationFactory(share_type=harvest_type)
        # Delivery in week 16
        share = ShareFactory(
            delivery_day=dd,
            share_type_variation=harvest_var,
            year=2026,
            delivery_week=16,
        )
        ShareDeliveryFactory(share=share, delivery_station_day=dsd)

        # Query for week 15 — should be empty
        resp = api_client.get(
            self.URL, {"year": 2026, "delivery_week": 15, "num_weeks": 1}
        )
        entry = next(e for e in resp.data if e["id"] == str(dsd.id))
        assert entry["capacity_by_week"]["2026-15"]["occupied"] == 0
        assert entry["capacity_by_week"]["2026-15"]["free"] == 10


# ---------------------------------------------------------------------------
# DeliveryStationDayViewSet — moving valid_from
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestDeliveryStationDayValidFromMove:
    """PATCHing the START of a station-day's window.

    Moving it LATER past existing deliveries is refused in every mode: they keep
    pointing at this row — the migration runs only on the create/succession path
    — so nothing re-homes them. Moving it EARLIER into a week that has already
    been delivered is refused too, unless the tenant is in onboarding mode; a
    start before the station-day's OWN delivery day is refused in every mode.
    """

    @pytest.fixture(autouse=True)
    def _frozen_clock(self):
        # A Monday away from any year boundary. The current week starts
        # 2026-02-02, so the rows built at 2026-01-05 start in a past week
        # while 2026-06-01 stays comfortably in the future.
        with time_machine.travel(datetime.datetime(2026, 2, 2, 12, 0), tick=False):
            yield

    @staticmethod
    def _url(station_day):
        return reverse("delivery_station_day-detail", kwargs={"pk": station_day.pk})

    def test_moving_start_later_past_existing_deliveries_returns_409(
        self, api_client, tenant, onboarding_mode_off
    ):
        station_day = DeliveryStationDayFactory(valid_from=datetime.date(2026, 1, 5))
        # ISO week 15/2026 starts 2026-04-06 — before the proposed new start.
        share = ShareFactory(
            delivery_day=station_day.delivery_day, year=2026, delivery_week=15
        )
        ShareDeliveryFactory(share=share, delivery_station_day=station_day)

        resp = api_client.patch(
            self._url(station_day), {"valid_from": "2026-06-01"}, format="json"
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "delivery_station_day.start_move_strands_children"
        assert resp.data["details"]["stranded_count"] == 1
        station_day.refresh_from_db()
        assert station_day.valid_from == datetime.date(2026, 1, 5)

    def test_moving_start_later_past_deliveries_stays_refused_in_onboarding_mode(
        self, api_client, tenant, onboarding_mode
    ):
        """Onboarding opens the earlier direction only — the later move still
        strands the deliveries pointing at this row."""
        station_day = DeliveryStationDayFactory(valid_from=datetime.date(2026, 1, 5))
        share = ShareFactory(
            delivery_day=station_day.delivery_day, year=2026, delivery_week=15
        )
        ShareDeliveryFactory(share=share, delivery_station_day=station_day)

        resp = api_client.patch(
            self._url(station_day), {"valid_from": "2026-06-01"}, format="json"
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "delivery_station_day.start_move_strands_children"
        station_day.refresh_from_db()
        assert station_day.valid_from == datetime.date(2026, 1, 5)

    def test_moving_start_into_a_past_week_is_refused(
        self, api_client, tenant, onboarding_mode_off
    ):
        # The delivery day itself starts well before the proposed date, so the
        # past-week rule is the only one in play.
        delivery_day = SharesDeliveryDayFactory(valid_from=datetime.date(2025, 10, 6))
        station_day = DeliveryStationDayFactory(
            delivery_day=delivery_day, valid_from=datetime.date(2026, 1, 5)
        )

        resp = api_client.patch(
            self._url(station_day), {"valid_from": "2025-11-03"}, format="json"
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "delivery_day.valid_from_move_into_past"
        station_day.refresh_from_db()
        assert station_day.valid_from == datetime.date(2026, 1, 5)

    def test_moving_start_into_a_past_week_is_allowed_in_onboarding_mode(
        self, api_client, tenant, onboarding_mode
    ):
        """Widening the window backwards strands nothing, and the office is
        entering a pickup schedule that has been running for a while."""
        delivery_day = SharesDeliveryDayFactory(valid_from=datetime.date(2025, 10, 6))
        station_day = DeliveryStationDayFactory(
            delivery_day=delivery_day, valid_from=datetime.date(2026, 1, 5)
        )
        share = ShareFactory(delivery_day=delivery_day, year=2026, delivery_week=15)
        ShareDeliveryFactory(share=share, delivery_station_day=station_day)

        resp = api_client.patch(
            self._url(station_day), {"valid_from": "2025-11-03"}, format="json"
        )

        assert resp.status_code == status.HTTP_200_OK
        station_day.refresh_from_db()
        assert station_day.valid_from == datetime.date(2025, 11, 3)

    def test_moving_start_before_its_delivery_day_is_refused(
        self, api_client, tenant, onboarding_mode_off
    ):
        delivery_day = SharesDeliveryDayFactory(valid_from=datetime.date(2026, 3, 2))
        station_day = DeliveryStationDayFactory(
            delivery_day=delivery_day, valid_from=datetime.date(2026, 3, 2)
        )

        # The current week's Monday — not a past week, so only the delivery
        # day's own start stands in the way.
        resp = api_client.patch(
            self._url(station_day), {"valid_from": "2026-02-02"}, format="json"
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "delivery_station_day.starts_before_delivery_day"
        station_day.refresh_from_db()
        assert station_day.valid_from == datetime.date(2026, 3, 2)

    def test_moving_start_before_its_delivery_day_is_refused_in_onboarding_mode(
        self, api_client, tenant, onboarding_mode
    ):
        """Onboarding relaxes the past-week rule, not the coverage one — the
        station-day would be active on weeks its day does not run."""
        delivery_day = SharesDeliveryDayFactory(valid_from=datetime.date(2026, 3, 2))
        station_day = DeliveryStationDayFactory(
            delivery_day=delivery_day, valid_from=datetime.date(2026, 3, 2)
        )

        resp = api_client.patch(
            self._url(station_day), {"valid_from": "2025-11-03"}, format="json"
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "delivery_station_day.starts_before_delivery_day"
        station_day.refresh_from_db()
        assert station_day.valid_from == datetime.date(2026, 3, 2)

    def test_moving_start_later_with_nothing_before_it_is_allowed(
        self, api_client, tenant, onboarding_mode_off
    ):
        station_day = DeliveryStationDayFactory(valid_from=datetime.date(2026, 1, 5))
        # Week 40/2026 starts 2026-09-28 — after the proposed new start.
        share = ShareFactory(
            delivery_day=station_day.delivery_day, year=2026, delivery_week=40
        )
        ShareDeliveryFactory(share=share, delivery_station_day=station_day)

        resp = api_client.patch(
            self._url(station_day), {"valid_from": "2026-06-01"}, format="json"
        )

        assert resp.status_code == status.HTTP_200_OK
        station_day.refresh_from_db()
        assert station_day.valid_from == datetime.date(2026, 6, 1)


# ---------------------------------------------------------------------------
# DeliveryStationDayViewSet — creating
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestDeliveryStationDayCreate:
    """POSTing a station-day.

    The new row must open inside its delivery day's window, and not in the
    past. The window guard matters as much here as on the move: the office UI
    locks ``delivery_day`` and ``valid_from`` once the row is saved, and moving
    the start back to reach the day is refused by the update guard too — so a
    row minted outside its day's window has no repair path.
    """

    URL = reverse("delivery_station_day-list")

    @pytest.fixture(autouse=True)
    def _frozen_clock(self):
        # A Monday away from any year boundary, so the dates below keep their
        # past/future relationship whatever the wall clock reads.
        with time_machine.travel(datetime.datetime(2026, 2, 2, 12, 0), tick=False):
            yield

    @staticmethod
    def _payload(station, delivery_day, valid_from):
        return {
            "delivery_station": str(station.id),
            "delivery_day": str(delivery_day.id),
            "valid_from": valid_from,
        }

    def test_creating_before_its_delivery_day_returns_409(self, api_client, tenant):
        """A future-dated delivery day is offered next to a valid_from picker
        bounded only at today, so this is the pairing the office lands on."""
        delivery_day = SharesDeliveryDayFactory(valid_from=datetime.date(2026, 10, 5))
        station = DeliveryStationFactory()

        resp = api_client.post(
            self.URL,
            # A future Monday — past the create guard, still eight weeks before
            # the delivery day itself starts.
            self._payload(station, delivery_day, "2026-08-10"),
            format="json",
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "delivery_station_day.starts_before_delivery_day"
        assert not DeliveryStationDay.objects.filter(
            delivery_station=station, delivery_day=delivery_day
        ).exists()

    def test_creating_on_its_delivery_days_own_start_is_allowed(
        self, api_client, tenant
    ):
        delivery_day = SharesDeliveryDayFactory(valid_from=datetime.date(2026, 10, 5))
        station = DeliveryStationFactory()

        resp = api_client.post(
            self.URL,
            self._payload(station, delivery_day, "2026-10-05"),
            format="json",
        )

        assert resp.status_code == status.HTTP_201_CREATED
        created = DeliveryStationDay.objects.get(
            delivery_station=station, delivery_day=delivery_day
        )
        assert created.valid_from == datetime.date(2026, 10, 5)

    def test_creating_with_valid_from_in_the_past_returns_400(self, api_client, tenant):
        """The create boundary is today; the laxer move boundary (the current
        week's Monday, liftable by onboarding mode) carries its own code."""
        delivery_day = SharesDeliveryDayFactory(valid_from=datetime.date(2025, 10, 6))
        station = DeliveryStationFactory()

        resp = api_client.post(
            self.URL,
            self._payload(station, delivery_day, "2026-01-05"),
            format="json",
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "delivery_day.valid_from_in_past"
        assert not DeliveryStationDay.objects.filter(
            delivery_station=station, delivery_day=delivery_day
        ).exists()

    def test_a_new_weekdays_first_station_day_brings_the_long_term_plan(
        self, api_client, tenant
    ):
        """A weekday added after the plan was saved, as Tapir's sync adds one:
        its first station-day brings the plan's share and contents for the
        future weeks, so a week's import later finds them and only recomputes."""
        DefaultShareContentFactory(year=2026, delivery_week=15)
        station = DeliveryStationFactory()

        day_resp = api_client.post(
            reverse("share_delivery_day-list"),
            {"day_number": 3, "valid_from": "2026-02-09"},
            format="json",
        )
        assert day_resp.status_code == status.HTTP_201_CREATED
        resp = api_client.post(
            self.URL,
            {
                "delivery_station": str(station.id),
                "delivery_day": day_resp.data["id"],
                "valid_from": "2026-02-09",
            },
            format="json",
        )

        assert resp.status_code == status.HTTP_201_CREATED
        content = ShareContent.objects.get(
            share__delivery_day_id=day_resp.data["id"],
            share__year=2026,
            share__delivery_week=15,
            delivery_station=station,
        )
        assert content.amount == Decimal("3.000")


# ---------------------------------------------------------------------------
# DeliveryStationDayViewSet — the planned contents of the weeks it newly covers
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestDeliveryStationDayPlannedWeeks:
    """Two stations of a day are planned the same, with 1 kg of one article and
    2 kg of another. Wednesday 4 February 2026 lies in ISO week 6."""

    URL = reverse("delivery_station_day-list")
    WEEKS = (5, 6, 7, 11)

    @pytest.fixture(autouse=True)
    def _frozen_clock(self):
        with time_machine.travel(datetime.datetime(2026, 2, 4, 12, 0), tick=False):
            yield

    @pytest.fixture
    def delivery_day(self, tenant):
        delivery_day = SharesDeliveryDayFactory()
        size = ShareTypeVariationFactory()
        articles = ShareArticleFactory.create_batch(2)
        stations = [
            DeliveryStationDayFactory(delivery_day=delivery_day).delivery_station
            for _ in range(2)
        ]
        for week in self.WEEKS:
            share = ShareFactory(
                year=2026,
                delivery_week=week,
                delivery_day=delivery_day,
                share_type_variation=size,
            )
            for station in stations:
                for amount, article in enumerate(articles, start=1):
                    ShareContentFactory(
                        share=share,
                        share_article=article,
                        delivery_station=station,
                        amount=amount,
                    )
        return delivery_day

    @staticmethod
    def _planned_weeks(station):
        """The station's amounts by week, the empty weeks left out."""
        amounts = {}
        for week, amount in (
            ShareContent.objects.filter(delivery_station=station)
            .order_by("amount")
            .values_list("share__delivery_week", "amount")
        ):
            amounts.setdefault(week, []).append(amount)
        return amounts

    def _create(self, api_client, station, delivery_day, valid_from, **fields):
        resp = api_client.post(
            self.URL,
            {
                "delivery_station": station.pk,
                "delivery_day": delivery_day.pk,
                "valid_from": valid_from,
                **fields,
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        return DeliveryStationDay.objects.get(pk=resp.data["id"])

    @staticmethod
    def _patch(api_client, station_day, **fields):
        resp = api_client.patch(
            reverse("delivery_station_day-detail", args=[station_day.pk]),
            fields,
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK, resp.data

    def test_a_new_station_joins_the_planned_weeks(self, api_client, delivery_day):
        station = DeliveryStationFactory()

        self._create(api_client, station, delivery_day, "2026-02-09")

        assert self._planned_weeks(station) == {7: [1, 2], 11: [1, 2]}
        resp = api_client.get(
            reverse("granularity"), {"year": 2026, "delivery_week": 11}
        )
        assert resp.data["days_ok"] is True

    def test_a_start_moved_back_to_this_week_fills_it_too(
        self, api_client, delivery_day
    ):
        station = DeliveryStationFactory()
        station_day = self._create(api_client, station, delivery_day, "2026-02-09")

        self._patch(api_client, station_day, valid_from="2026-02-02")

        assert self._planned_weeks(station) == {6: [1, 2], 7: [1, 2], 11: [1, 2]}

    def test_a_start_moved_into_past_weeks_leaves_them_alone(
        self, api_client, delivery_day, onboarding_mode
    ):
        station = DeliveryStationFactory()
        station_day = self._create(api_client, station, delivery_day, "2026-02-09")

        self._patch(api_client, station_day, valid_from="2026-01-19")

        assert set(self._planned_weeks(station)) == {6, 7, 11}

    def test_a_reopened_station_day_fills_the_weeks_after_its_end(
        self, api_client, delivery_day
    ):
        """Week 7 ran before and was left empty at the station."""
        station_day = DeliveryStationDayFactory(
            delivery_day=delivery_day, valid_until=datetime.date(2026, 2, 15)
        )

        self._patch(api_client, station_day, valid_until=None)

        assert self._planned_weeks(station_day.delivery_station) == {11: [1, 2]}

    def test_a_successor_leaves_the_weeks_of_its_open_predecessor_alone(
        self, api_client, delivery_day
    ):
        station = DeliveryStationDayFactory(delivery_day=delivery_day).delivery_station

        self._create(api_client, station, delivery_day, "2026-02-09", capacity=80)

        assert self._planned_weeks(station) == {}

    def test_an_edit_of_its_capacity_or_times_adds_nothing(
        self, api_client, delivery_day
    ):
        station_day = DeliveryStationDayFactory(delivery_day=delivery_day)

        self._patch(
            api_client,
            station_day,
            capacity=80,
            pickup_time_begin="15:00",
            tour_number=2,
        )

        assert self._planned_weeks(station_day.delivery_station) == {}


# ---------------------------------------------------------------------------
# DeliveryToursViewSet
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestDeliveryToursViewSet:
    URL = reverse("delivery_tours-list")

    def test_list_requires_delivery_day(self, api_client, tenant):
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_list_with_delivery_day(self, api_client, tenant):
        dd = SharesDeliveryDayFactory(day_number=1)
        DeliveryStationDayFactory(delivery_day=dd, tour_number=1, stop_order=1)
        resp = api_client.get(self.URL, {"delivery_day": str(dd.id)})
        assert resp.status_code == status.HTTP_200_OK


# ---------------------------------------------------------------------------
# DeliveryStationViewSet — an IBAN rewrite needs step-up
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestDeliveryStationIbanStepUp:
    """A station writes through to the ContactEntity a linked reseller shares,
    so an IBAN rewrite here redirects money exactly as it does on the reseller
    and is gated the same way."""

    STORED_IBAN = "DE89370400440532013000"
    NEW_IBAN = "DE75512108001245126199"
    LIST_URL = reverse("delivery_station-list")
    SHORT_NAME = "Bank Street Station"

    @staticmethod
    def _station_with_contact(iban):
        from apps.commissioning.tests.factories import ContactEntityFactory

        return DeliveryStationFactory(contact=ContactEntityFactory(iban=iban))

    @staticmethod
    def _url(station):
        return reverse("delivery_station-detail", kwargs={"pk": station.pk})

    @classmethod
    def _create_body(cls, **overrides):
        return {
            "short_name": cls.SHORT_NAME,
            "address": "Main 1",
            "zip_code": "12345",
            "city": "Town",
            **overrides,
        }

    def _created(self):
        return DeliveryStation.objects.filter(short_name=self.SHORT_NAME)

    def test_rewriting_the_iban_is_refused_without_step_up(self, api_client, tenant):
        station = self._station_with_contact(self.STORED_IBAN)

        resp = api_client.patch(
            self._url(station), {"iban": self.NEW_IBAN}, format="json"
        )

        assert resp.status_code == status.HTTP_403_FORBIDDEN
        assert resp.data["code"] == "auth.step_up_required"
        station.contact.refresh_from_db()
        assert station.contact.iban == self.STORED_IBAN

    def test_a_station_without_a_contact_is_gated_too(self, api_client, tenant):
        station = DeliveryStationFactory()

        resp = api_client.patch(
            self._url(station), {"iban": self.NEW_IBAN}, format="json"
        )

        assert resp.status_code == status.HTTP_403_FORBIDDEN
        assert resp.data["code"] == "auth.step_up_required"

    def test_a_fresh_step_up_claim_writes_the_iban(self, step_up_client, tenant):
        station = self._station_with_contact(self.STORED_IBAN)

        resp = step_up_client.patch(
            self._url(station), {"iban": self.NEW_IBAN}, format="json"
        )

        assert resp.status_code == status.HTTP_200_OK
        station.contact.refresh_from_db()
        assert station.contact.iban == self.NEW_IBAN

    def test_resending_the_stored_iban_prompts_for_nothing(self, api_client, tenant):
        station = self._station_with_contact(self.STORED_IBAN)

        resp = api_client.patch(
            self._url(station),
            {"iban": self.STORED_IBAN, "is_active": False},
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK
        station.refresh_from_db()
        assert station.is_active is False

    def test_an_edit_that_leaves_the_iban_alone_prompts_for_nothing(
        self, api_client, tenant
    ):
        station = self._station_with_contact(self.STORED_IBAN)

        resp = api_client.patch(self._url(station), {"is_active": False}, format="json")

        assert resp.status_code == status.HTTP_200_OK
        station.refresh_from_db()
        assert station.is_active is False

    def test_creating_with_an_iban_is_refused_without_step_up(self, api_client, tenant):
        resp = api_client.post(
            self.LIST_URL, self._create_body(iban=self.NEW_IBAN), format="json"
        )

        assert resp.status_code == status.HTTP_403_FORBIDDEN
        assert resp.data["code"] == "auth.step_up_required"
        assert not self._created().exists()

    def test_a_fresh_step_up_claim_creates_with_the_iban(self, step_up_client, tenant):
        resp = step_up_client.post(
            self.LIST_URL, self._create_body(iban=self.NEW_IBAN), format="json"
        )

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert self._created().get().contact.iban == self.NEW_IBAN

    def test_creating_without_an_iban_key_prompts_for_nothing(self, api_client, tenant):
        resp = api_client.post(self.LIST_URL, self._create_body(), format="json")

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert self._created().exists()

    def test_creating_with_a_blank_iban_prompts_for_nothing(self, api_client, tenant):
        """A create payload that serialises every contact field carries an
        empty ``iban``; it sets no bank account, so it is not challenged."""
        resp = api_client.post(self.LIST_URL, self._create_body(iban=""), format="json")

        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert self._created().get().contact.iban in (None, "")
