"""``CHECK (tour_number >= 1)`` on the station-day table: tours start at 1."""

from __future__ import annotations

import pytest
from django.db import IntegrityError, connection, transaction

from apps.commissioning.models import DeliveryStationDay
from apps.commissioning.tests.factories import DeliveryStationDayFactory

TABLE = DeliveryStationDay._meta.db_table
TOUR_NUMBER_CHECK = "commissioning_deliverystationday_tour_number_at_least_one"


@pytest.mark.django_db
class TestTourNumberCheck:
    def test_is_installed_and_validated(self, tenant):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT convalidated FROM pg_constraint "
                "WHERE conname = %s AND conrelid = %s::regclass",
                [TOUR_NUMBER_CHECK, TABLE],
            )
            rows = cursor.fetchall()

        assert rows == [(True,)]

    def test_refuses_creating_tour_zero(self, tenant):
        with pytest.raises(IntegrityError, match=TOUR_NUMBER_CHECK):
            with transaction.atomic():
                DeliveryStationDayFactory(tour_number=0)

    def test_refuses_setting_tour_zero_with_raw_sql(self, tenant):
        station_day = DeliveryStationDayFactory(tour_number=2)

        with pytest.raises(IntegrityError, match=TOUR_NUMBER_CHECK):
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(
                    f"UPDATE {TABLE} SET tour_number = 0 WHERE id = %s",
                    [station_day.pk],
                )

        station_day.refresh_from_db()
        assert station_day.tour_number == 2

    def test_tour_one_is_allowed(self, tenant):
        station_day = DeliveryStationDayFactory(tour_number=1)

        assert DeliveryStationDay.objects.get(pk=station_day.pk).tour_number == 1
