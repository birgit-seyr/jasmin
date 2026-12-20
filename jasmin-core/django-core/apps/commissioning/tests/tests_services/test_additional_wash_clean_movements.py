"""An additional washing or cleaning amount moves stock the way a planned one
from long-term storage does: out of the long-term storage and into the
short-term one, so the total stock stays as it was. The long-term stock may go
below zero; the washing list doesn't wait for it. A harvest or purchase still
adds its amount.

The amounts sit on Thursday 12 November 2026 (week 46); the clock stands on
Tuesday of that week, so the day is still ahead.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
import time_machine
from django.urls import reverse
from rest_framework import status

from apps.commissioning.models import MovementShareArticle, Storage
from apps.commissioning.tests.factories import ShareArticleFactory, StorageFactory

WEEK = 46
THURSDAY_NUMBER = 3


@pytest.fixture(autouse=True)
def _freeze_clock():
    with time_machine.travel(datetime.datetime(2026, 11, 10, 12, 0), tick=False):
        yield


def _add(api_client, model, article, amount_fields):
    return api_client.post(
        reverse("documentation_summary-add-additional-theoretical-amount"),
        {
            "model": model,
            "year": 2026,
            "delivery_week": WEEK,
            "day_number": THURSDAY_NUMBER,
            "share_article": article.pk,
            "unit": "KG",
            "size": "M",
            **amount_fields,
        },
        format="json",
    )


def _movements(article):
    return {
        (movement.storage_id, movement.amount)
        for movement in MovementShareArticle.objects.filter(share_article=article)
    }


@pytest.mark.django_db
class TestAdditionalWashAndClean:
    @pytest.fixture(autouse=True)
    def _storages(self, tenant):
        self.short_term = StorageFactory(is_short_term_harvest_storage=True)
        self.long_term = StorageFactory(is_long_term_harvest_storage=True)

    @pytest.mark.parametrize("model", ["washamount", "cleanamount"])
    def test_moves_the_amount_from_long_term_to_short_term(
        self, api_client, tenant, model
    ):
        article = ShareArticleFactory()

        resp = _add(api_client, model, article, {"amount": 5})

        assert resp.status_code == status.HTTP_201_CREATED, resp.content
        assert _movements(article) == {
            (self.long_term.pk, Decimal("-5")),
            (self.short_term.pk, Decimal("5")),
        }
        total = sum(
            MovementShareArticle.objects.filter(share_article=article).values_list(
                "amount", flat=True
            )
        )
        assert total == 0

    def test_a_changed_amount_replaces_both_movements(self, api_client, tenant):
        article = ShareArticleFactory()
        _add(api_client, "washamount", article, {"amount": 5})

        resp = _add(api_client, "washamount", article, {"amount": 2})

        assert resp.status_code == status.HTTP_201_CREATED, resp.content
        assert _movements(article) == {
            (self.long_term.pk, Decimal("-2")),
            (self.short_term.pk, Decimal("2")),
        }

    def test_a_harvest_still_adds_its_amount(self, api_client, tenant):
        article = ShareArticleFactory()

        resp = _add(
            api_client,
            "harvest",
            article,
            {"amount_share_content": 5, "amount_order_content": 0},
        )

        assert resp.status_code == status.HTTP_201_CREATED, resp.content
        assert _movements(article) == {(self.short_term.pk, Decimal("5"))}


@pytest.mark.django_db
class TestAdditionalWashWithoutLongTermStorage:
    def test_moves_nothing(self, api_client, tenant):
        Storage.objects.filter(is_long_term_harvest_storage=True).update(
            is_long_term_harvest_storage=False
        )
        StorageFactory(is_short_term_harvest_storage=True)
        article = ShareArticleFactory()

        resp = _add(api_client, "washamount", article, {"amount": 5})

        assert resp.status_code == status.HTTP_201_CREATED, resp.content
        assert _movements(article) == set()
