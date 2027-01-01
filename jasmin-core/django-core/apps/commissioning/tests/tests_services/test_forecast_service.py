"""Tests for ForecastService."""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from isoweek import Week

from apps.commissioning.errors import ShareTypeVariationNotFound
from apps.commissioning.models import (
    ForecastOfferGroup,
    ForecastShareTypeVariation,
)
from apps.commissioning.services.forecast_service import ForecastService
from apps.commissioning.tests.factories import (
    ForecastFactory,
    ForecastShareTypeVariationFactory,
    OfferGroupFactory,
    ShareArticleFactory,
    ShareTypeVariationFactory,
    StorageFactory,
)


# ---------------------------------------------------------------------------
# _extract_forecast_fields  (pure — no DB)
# ---------------------------------------------------------------------------
class TestExtractForecastFields:
    def test_filters_known_fields(self):
        data = {
            "amount": Decimal("100"),
            "unit": "KG",
            "size": "M",
            "year": 2026,
            "delivery_week": 15,
            "extra_junk": "ignored",
            "variation_42": True,
        }
        result = ForecastService._extract_forecast_fields(data)
        assert "amount" in result
        assert "unit" in result
        assert "extra_junk" not in result
        assert "variation_42" not in result


# ---------------------------------------------------------------------------
# get_forecasts_with_relations
# ---------------------------------------------------------------------------
@pytest.mark.django_db
@pytest.mark.usefixtures("clock_in_factory_week")
class TestGetForecastsWithRelations:
    def test_returns_forecast_with_variation_flags(self, tenant):
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        forecast = ForecastFactory(
            year=2026, delivery_week=15, share_article=article, storage=storage
        )
        variation = ShareTypeVariationFactory()
        ForecastShareTypeVariationFactory(
            forecast=forecast, share_type_variation=variation
        )

        svc = ForecastService()
        result = svc.get_forecasts_with_relations(2026, 15)

        assert len(result) == 1
        assert result[0]["share_article"] == article.pk
        assert result[0][f"variation_{variation.pk}"] is True

    def test_returns_empty_for_no_data(self, tenant):
        svc = ForecastService()
        result = svc.get_forecasts_with_relations(2026, 99)
        assert result == []

    def test_includes_offer_group_flags(self, tenant):
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        forecast = ForecastFactory(
            year=2026, delivery_week=15, share_article=article, storage=storage
        )
        og = OfferGroupFactory()
        ForecastOfferGroup.objects.create(forecast=forecast, offer_group=og)

        svc = ForecastService()
        result = svc.get_forecasts_with_relations(2026, 15)
        assert result[0][f"offer_group_{og.pk}"] is True


# ---------------------------------------------------------------------------
# create_forecast_with_related_objects
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestCreateForecastWithRelatedObjects:
    def test_creates_forecast_and_variations(self, tenant):
        article = ShareArticleFactory()
        variation = ShareTypeVariationFactory()

        data = {
            "year": 2026,
            "delivery_week": 20,
            "share_article": article,
            "amount": Decimal("50"),
            "unit": "KG",
            "size": "M",
            f"variation_{variation.pk}": True,
        }

        svc = ForecastService()
        forecast = svc.create_forecast_with_related_objects(data)

        assert forecast.pk is not None
        assert forecast.amount == Decimal("50")
        assert ForecastShareTypeVariation.objects.filter(
            forecast=forecast, share_type_variation=variation
        ).exists()

    def test_for_all_harvest_shares_excludes_virtual(self, tenant):
        """``for_all_harvest_shares`` bulk-adds PHYSICAL harvest variations only.
        A virtual variation is already represented by its physical components, so
        forecasting it too would double-count — and it has no content of its own."""
        article = ShareArticleFactory()
        physical = ShareTypeVariationFactory(
            variation_type="physical",
            share_type__share_option="HARVEST_SHARE",
        )
        virtual = ShareTypeVariationFactory(
            variation_type="virtual",
            share_type__share_option="HARVEST_SHARE",
        )

        data = {
            "year": 2026,
            "delivery_week": 20,
            "share_article": article,
            "amount": Decimal("50"),
            "unit": "KG",
            "size": "M",
            "for_all_harvest_shares": True,
        }

        svc = ForecastService()
        forecast = svc.create_forecast_with_related_objects(data)

        linked = set(
            ForecastShareTypeVariation.objects.filter(forecast=forecast).values_list(
                "share_type_variation_id", flat=True
            )
        )
        assert physical.pk in linked
        assert virtual.pk not in linked

    def test_creates_offer_groups(self, tenant):
        article = ShareArticleFactory()
        og = OfferGroupFactory()

        data = {
            "year": 2026,
            "delivery_week": 20,
            "share_article": article,
            "amount": Decimal("30"),
            "unit": "KG",
            "size": "M",
            f"offer_group_{og.pk}": True,
        }

        svc = ForecastService()
        forecast = svc.create_forecast_with_related_objects(data)

        assert ForecastOfferGroup.objects.filter(
            forecast=forecast, offer_group=og
        ).exists()

    def test_raises_for_nonexistent_variation(self, tenant):
        article = ShareArticleFactory()
        data = {
            "year": 2026,
            "delivery_week": 20,
            "share_article": article,
            "amount": Decimal("30"),
            "unit": "KG",
            "size": "M",
            "variation_999999": True,
        }
        svc = ForecastService()
        with pytest.raises(ShareTypeVariationNotFound, match="does not exist"):
            svc.create_forecast_with_related_objects(data)


# ---------------------------------------------------------------------------
# update_forecast_with_related_objects
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestUpdateForecastWithRelatedObjects:
    def test_updates_fields_and_variations(self, tenant):
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        forecast = ForecastFactory(
            year=2026,
            delivery_week=15,
            share_article=article,
            amount=Decimal("100"),
            storage=storage,
            # An explicit selection: a stored "for all" flag would link every
            # active harvest-share variation again.
            for_all_harvest_shares=False,
        )
        old_var = ShareTypeVariationFactory()
        ForecastShareTypeVariationFactory(
            forecast=forecast, share_type_variation=old_var
        )

        new_var = ShareTypeVariationFactory()
        data = {
            "amount": Decimal("75"),
            "unit": "KG",
            "size": "M",
            "year": 2026,
            "delivery_week": 15,
            f"variation_{new_var.pk}": True,
        }

        svc = ForecastService()
        updated = svc.update_forecast_with_related_objects(forecast, data)

        assert updated.amount == Decimal("75")
        # Old variation should be removed, new one present
        assert not ForecastShareTypeVariation.objects.filter(
            forecast=forecast, share_type_variation=old_var
        ).exists()
        assert ForecastShareTypeVariation.objects.filter(
            forecast=forecast, share_type_variation=new_var
        ).exists()

    def test_a_body_without_the_for_all_flag_keeps_the_stored_one(self, tenant):
        forecast = ForecastFactory(
            year=2026, delivery_week=15, for_all_harvest_shares=True
        )
        variation = ShareTypeVariationFactory()
        assert variation.share_type.share_option == "HARVEST_SHARE"

        ForecastService().update_forecast_with_related_objects(
            forecast, {"amount": Decimal("75")}
        )

        assert ForecastShareTypeVariation.objects.filter(
            forecast=forecast, share_type_variation=variation
        ).exists()


# ---------------------------------------------------------------------------
# copy_forecast_to_next_week
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestCopyForecastToNextWeek:
    def test_copies_to_next_week(self, tenant):
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        forecast = ForecastFactory(
            year=2026,
            delivery_week=15,
            share_article=article,
            amount=Decimal("100"),
            unit="KG",
            size="M",
            storage=storage,
        )

        svc = ForecastService()
        new_forecast = svc.copy_forecast_to_next_week(forecast)

        assert new_forecast is not None
        assert new_forecast.delivery_week == 16
        assert new_forecast.amount == Decimal("100")
        assert new_forecast.share_article == article

    def test_returns_none_when_duplicate_exists(self, tenant):
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        forecast = ForecastFactory(
            year=2026,
            delivery_week=15,
            share_article=article,
            unit="KG",
            size="M",
            storage=storage,
        )
        # Create duplicate at week 16
        ForecastFactory(
            year=2026,
            delivery_week=16,
            share_article=article,
            unit="KG",
            size="M",
            storage=storage,
        )

        svc = ForecastService()
        result = svc.copy_forecast_to_next_week(forecast)
        assert result is None

    def test_year_boundary(self, tenant):
        article = ShareArticleFactory()
        storage = StorageFactory(is_short_term_harvest_storage=True)
        last_week = Week.last_week_of_year(2026)
        forecast = ForecastFactory(
            year=2026,
            delivery_week=last_week.week,
            share_article=article,
            unit="KG",
            size="M",
            storage=storage,
        )

        svc = ForecastService()
        new_forecast = svc.copy_forecast_to_next_week(forecast)

        assert new_forecast is not None
        assert new_forecast.year == 2027
        assert new_forecast.delivery_week == 1

    def test_a_size_ended_before_the_new_week_carries_over_as_its_successor(
        self, tenant
    ):
        ending = ShareTypeVariationFactory(
            size="M",
            valid_from=datetime.date(2026, 1, 5),
            valid_until=datetime.date(2026, 4, 12),  # Sunday of week 15
        )
        successor = ShareTypeVariationFactory(
            share_type=ending.share_type,
            size="M",
            valid_from=datetime.date(2026, 4, 13),  # Monday of week 16
        )
        forecast = ForecastFactory(
            year=2026,
            delivery_week=15,
            share_article=ShareArticleFactory(),
            unit="KG",
            size="M",
            storage=StorageFactory(is_short_term_harvest_storage=True),
        )
        ForecastShareTypeVariationFactory(
            forecast=forecast, share_type_variation=ending
        )

        new_forecast = ForecastService().copy_forecast_to_next_week(forecast)

        assert new_forecast is not None
        assert set(
            new_forecast.forecastsharetypevariation_set.values_list(
                "share_type_variation_id", flat=True
            )
        ) == {successor.pk}

    def test_several_copies_read_their_links_in_one_query(self, api_client, tenant):
        variation = ShareTypeVariationFactory()
        forecasts = [
            ForecastFactory(year=2026, delivery_week=15, for_all_harvest_shares=False)
            for _ in range(2)
        ]
        for forecast in forecasts:
            ForecastShareTypeVariationFactory(
                forecast=forecast, share_type_variation=variation
            )

        with CaptureQueriesContext(connection) as captured:
            response = api_client.post(
                reverse("forecast-bulk-copy-to-next-week"),
                {"ids": [forecast.pk for forecast in forecasts]},
                format="json",
            )

        assert response.data == {"success": True, "errors": []}
        assert (
            ForecastShareTypeVariation.objects.filter(
                forecast__delivery_week=16, share_type_variation=variation
            ).count()
            == 2
        )
        reads = [
            query["sql"]
            for query in captured.captured_queries
            if 'FROM "commissioning_forecastsharetypevariation"' in query["sql"]
            and any(forecast.pk in query["sql"] for forecast in forecasts)
        ]
        assert len(reads) == 1
