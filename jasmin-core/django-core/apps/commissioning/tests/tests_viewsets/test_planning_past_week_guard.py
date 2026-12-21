"""The share planning refuses to change a week the page shows read-only.

A week turns read-only once it lies more than one week behind the current ISO
week; the week right after it is still the grace in which changes go in. The
clock stands on Monday of ISO week 41 of 2026, so week 39 is read-only and
week 40 is the writable grace week.
"""

from __future__ import annotations

import datetime

import pytest
import time_machine
from django.urls import reverse
from rest_framework import status

from apps.commissioning.models import ShareContent
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    DeliveryStationFactory,
    ShareArticleFactory,
    ShareContentFactory,
    ShareFactory,
    SharesDeliveryDayFactory,
    ShareTypeVariationFactory,
)

YEAR = 2026
READ_ONLY_WEEK = 39
GRACE_WEEK = 40


@pytest.fixture(autouse=True)
def _monday_of_week_41():
    with time_machine.travel(datetime.datetime(2026, 10, 5, 12, 0), tick=False):
        yield


def _assert_refused(resp) -> None:
    assert resp.status_code == status.HTTP_409_CONFLICT, resp.data
    assert resp.data["code"] == "commissioning.past_week"


def _planned(article, week: int) -> ShareContent:
    return ShareContentFactory(
        share=ShareFactory(year=YEAR, delivery_week=week),
        share_article=article,
        unit="KG",
        size="M",
    )


def _slot_url(name: str, article, week: int) -> str:
    return reverse(name, args=[f"{YEAR}_{week}_{article.id}_KG_M"])


@pytest.mark.django_db
class TestPlanningPastWeekGuard:
    def test_create_is_refused_in_a_read_only_week(self, api_client, tenant):
        article = ShareArticleFactory()
        day = SharesDeliveryDayFactory()
        variation = ShareTypeVariationFactory(variation_type="physical")
        DeliveryStationDayFactory(
            delivery_station=DeliveryStationFactory(is_active=True), delivery_day=day
        )
        payload = {
            "year": YEAR,
            "delivery_week": READ_ONLY_WEEK,
            "share_article": str(article.id),
            "unit": "KG",
            "size": "M",
            f"day_{day.id}_variation_{variation.id}": "3",
        }

        resp = api_client.post(
            reverse("harvest_share_planning-list"), payload, format="json"
        )

        _assert_refused(resp)
        assert not ShareContent.objects.filter(share_article=article).exists()

    def test_update_is_refused_in_a_read_only_week(self, api_client, tenant):
        article = ShareArticleFactory()
        _planned(article, READ_ONLY_WEEK)

        resp = api_client.patch(
            _slot_url("harvest_share_planning-detail", article, READ_ONLY_WEEK),
            {"note": "late"},
            format="json",
        )

        _assert_refused(resp)

    def test_delete_is_refused_in_a_read_only_week(self, api_client, tenant):
        article = ShareArticleFactory()
        _planned(article, READ_ONLY_WEEK)

        resp = api_client.delete(
            _slot_url("harvest_share_planning-detail", article, READ_ONLY_WEEK)
        )

        _assert_refused(resp)
        assert ShareContent.objects.filter(share_article=article).exists()

    def test_backup_is_refused_in_a_read_only_week(self, api_client, tenant):
        article = ShareArticleFactory()
        _planned(article, READ_ONLY_WEEK)

        resp = api_client.put(
            _slot_url("harvest_share_planning-backup", article, READ_ONLY_WEEK),
            {},
            format="json",
        )

        _assert_refused(resp)

    def test_the_grace_week_can_still_be_deleted(self, api_client, tenant):
        article = ShareArticleFactory()
        _planned(article, GRACE_WEEK)

        resp = api_client.delete(
            _slot_url("harvest_share_planning-detail", article, GRACE_WEEK)
        )

        assert resp.status_code == status.HTTP_200_OK, resp.data
        assert not ShareContent.objects.filter(share_article=article).exists()
