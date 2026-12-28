"""``ForecastSerializer`` — the columns ``ForecastService`` does not write.

Forecast create/update run through ``ForecastService``, which copies a fixed set
of keys out of ``validated_data``. ``storage`` and ``day_number`` are not in
that set, so a writable declaration would advertise a write that never lands.
Both stay serialized on output.

The article, unit, size and week name the forecast the week's share contents
link, so they are set when it is created and stay as they are afterwards.
"""

from __future__ import annotations

import pytest

from apps.commissioning.serializers import ForecastSerializer
from apps.commissioning.tests.factories import (
    ForecastFactory,
    ShareArticleFactory,
    StorageFactory,
)

SERVICE_OWNED_FIELDS = ("storage", "day_number")
IDENTITY_FIELDS = ("share_article", "unit", "size", "year", "delivery_week")


@pytest.mark.django_db
class TestForecastServiceOwnedFields:
    @pytest.mark.parametrize("field", SERVICE_OWNED_FIELDS)
    def test_field_is_read_only(self, field):
        assert field in ForecastSerializer.Meta.read_only_fields
        assert ForecastSerializer().fields[field].read_only is True

    def test_patch_cannot_repoint_the_storage_of_a_forecast_that_has_one(self, tenant):
        forecast = ForecastFactory(note="before")
        original_storage_id = forecast.storage_id
        assert original_storage_id is not None
        other_storage = StorageFactory(is_short_term_harvest_storage=True)

        serializer = ForecastSerializer(
            instance=forecast,
            data={"storage": other_storage.id, "note": "after"},
            partial=True,
        )
        assert serializer.is_valid(), serializer.errors
        assert "storage" not in serializer.validated_data
        serializer.save()

        forecast.refresh_from_db()
        assert forecast.storage_id == original_storage_id
        # The legitimate half of the same payload still lands.
        assert forecast.note == "after"

    def test_patch_cannot_attach_a_storage_to_a_forecast_without_one(self, tenant):
        forecast = ForecastFactory(storage=None)
        storage = StorageFactory(is_short_term_harvest_storage=True)

        serializer = ForecastSerializer(
            instance=forecast, data={"storage": storage.id}, partial=True
        )
        assert serializer.is_valid(), serializer.errors
        serializer.save()

        forecast.refresh_from_db()
        assert forecast.storage_id is None

    def test_patch_cannot_set_the_day_number(self, tenant):
        forecast = ForecastFactory()
        assert forecast.day_number is None

        serializer = ForecastSerializer(
            instance=forecast, data={"day_number": 3}, partial=True
        )
        assert serializer.is_valid(), serializer.errors
        assert "day_number" not in serializer.validated_data
        serializer.save()

        forecast.refresh_from_db()
        assert forecast.day_number is None


@pytest.mark.django_db
class TestForecastIdentityFields:
    @pytest.mark.parametrize(
        ("field", "other"),
        [
            ("unit", "PCS"),
            ("size", "S"),
            ("year", 2027),
            ("delivery_week", 16),
            ("share_article", None),
        ],
    )
    def test_patch_cannot_change_it(self, tenant, field, other):
        forecast = ForecastFactory(note="before")
        column = "share_article_id" if field == "share_article" else field
        stored = getattr(forecast, column)
        if field == "share_article":
            other = ShareArticleFactory().pk

        serializer = ForecastSerializer(
            instance=forecast, data={field: other, "note": "after"}, partial=True
        )
        assert serializer.is_valid(), serializer.errors
        assert field not in serializer.validated_data
        serializer.save()

        forecast.refresh_from_db()
        assert getattr(forecast, column) == stored
        assert forecast.note == "after"

    def test_create_takes_them(self, tenant):
        article = ShareArticleFactory()

        serializer = ForecastSerializer(
            data={
                "year": 2026,
                "delivery_week": 15,
                "share_article": article.pk,
                "unit": "KG",
                "size": "M",
                "amount": "5",
            }
        )

        assert serializer.is_valid(), serializer.errors
        assert set(IDENTITY_FIELDS) <= set(serializer.validated_data)
        fields = ForecastSerializer().fields
        assert not any(fields[field].read_only for field in IDENTITY_FIELDS)
