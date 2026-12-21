"""A delivery station, reseller, supplier or plot keeps its name (and address)
while it can't be deleted, and the list's ``can_be_deleted`` counts the hidden
relations the delete itself refuses on."""

from __future__ import annotations

import datetime

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from apps.commissioning.models import DeliveryStation
from apps.commissioning.tests.factories import (
    ContactEntityFactory,
    DeliveryStationFactory,
    ForecastFactory,
    PlotFactory,
    ResellerFactory,
    ShareArticleFactory,
    ShareContentFactory,
)


def _station(**kwargs) -> DeliveryStation:
    contact = ContactEntityFactory(
        address="Hauptstrasse 1", zip_code="4051", city="Basel"
    )
    return DeliveryStationFactory(contact=contact, **kwargs)


def _station_url(station) -> str:
    return reverse("delivery_station-detail", args=[station.pk])


def _reseller_url(reseller) -> str:
    return reverse("reseller-detail", args=[reseller.pk])


def _listed(api_client, url_name: str, pk) -> dict:
    response = api_client.get(reverse(url_name))
    return next(row for row in response.data if row["id"] == str(pk))


@pytest.mark.django_db
class TestDeliveryStationLock:
    def test_a_station_used_only_by_share_contents_is_neither_deletable_nor_editable(
        self, api_client, tenant
    ):
        station = _station()
        ShareContentFactory(delivery_station=station)

        assert (
            _listed(api_client, "delivery_station-list", station.pk)["can_be_deleted"]
            is False
        )

        renamed = api_client.patch(
            _station_url(station), {"short_name": "Neu"}, format="json"
        )
        moved = api_client.patch(_station_url(station), {"city": "Bern"}, format="json")

        assert renamed.status_code == status.HTTP_409_CONFLICT
        assert renamed.data["code"] == "delivery_station.field_locked"
        assert moved.status_code == status.HTTP_409_CONFLICT
        station.refresh_from_db()
        station.contact.refresh_from_db()
        assert (station.short_name, station.contact.city) != ("Neu", "Bern")

    def test_a_locked_station_takes_its_stored_values_and_other_fields(
        self, api_client, tenant
    ):
        station = _station()
        ShareContentFactory(delivery_station=station)

        response = api_client.patch(
            _station_url(station),
            {"short_name": station.short_name, "city": "Basel", "phone": "061 1"},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK

    def test_a_stored_value_with_blanks_doesnt_lock_the_save(self, api_client, tenant):
        station = _station()
        station.contact.city = " Basel "
        station.contact.save()
        ShareContentFactory(delivery_station=station)

        response = api_client.patch(
            _station_url(station), {"city": "Basel", "phone": "061 1"}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK

    def test_an_unused_station_can_be_renamed_and_moved(self, api_client, tenant):
        station = _station()

        response = api_client.patch(
            _station_url(station), {"short_name": "Neu", "city": "Bern"}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.data["can_be_deleted"] is True
        station.refresh_from_db()
        assert station.short_name == "Neu"

    def test_a_station_whose_linked_reseller_is_in_use_keeps_its_address(
        self, api_client, tenant
    ):
        station = _station()
        reseller = ResellerFactory(contact=station.contact)
        station.linked_reseller = reseller
        station.is_also_reseller = True
        station.save()
        ShareArticleFactory(seller_1=reseller)

        response = api_client.patch(
            _station_url(station), {"address": "Neuweg 2"}, format="json"
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.data["code"] == "delivery_station.field_locked"

    def test_inside_a_host_the_sync_renames_a_station_in_use(
        self, api_client, tenant, settings
    ):
        settings.JASMIN_HOST = "tapir"
        station = _station()
        ShareContentFactory(delivery_station=station)

        response = api_client.patch(
            _station_url(station), {"short_name": "Neu"}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK
        station.refresh_from_db()
        assert station.short_name == "Neu"


@pytest.mark.django_db
class TestPlotLock:
    def test_a_plot_a_forecast_uses_keeps_its_name(self, api_client, tenant):
        plot = PlotFactory(name="Acker Nord")
        ForecastFactory(plot=plot)
        url = reverse("plots-detail", args=[plot.pk])

        renamed = api_client.patch(url, {"name": "Acker Süd"}, format="json")
        deactivated = api_client.patch(url, {"is_active": False}, format="json")

        assert renamed.status_code == status.HTTP_409_CONFLICT
        assert renamed.data["code"] == "plot.field_locked"
        assert deactivated.status_code == status.HTTP_200_OK
        plot.refresh_from_db()
        assert plot.name == "Acker Nord"

    def test_an_unused_plot_can_be_renamed(self, api_client, tenant):
        plot = PlotFactory(name="Acker Nord")

        response = api_client.patch(
            reverse("plots-detail", args=[plot.pk]),
            {"name": "Acker Süd"},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK
        plot.refresh_from_db()
        assert plot.name == "Acker Süd"


@pytest.mark.django_db
class TestResellerLock:
    def test_a_supplier_named_only_on_an_article_is_neither_deletable_nor_editable(
        self, api_client, tenant
    ):
        supplier = ResellerFactory(is_reseller=False, is_seller=True)
        ShareArticleFactory(seller_1=supplier)

        assert (
            _listed(api_client, "reseller-list", supplier.pk)["can_be_deleted"] is False
        )

        response = api_client.patch(
            _reseller_url(supplier), {"city": "Bern"}, format="json"
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.data["code"] == "reseller.field_locked"
        supplier.contact.refresh_from_db()
        assert supplier.contact.city != "Bern"

    def test_a_locked_reseller_takes_its_stored_values_and_other_fields(
        self, api_client, tenant
    ):
        contact = ContactEntityFactory(
            address="Hauptstrasse 1", zip_code="4051", city="Basel"
        )
        supplier = ResellerFactory(contact=contact, is_reseller=False, is_seller=True)
        ShareArticleFactory(seller_1=supplier)

        response = api_client.patch(
            _reseller_url(supplier), {"city": "Basel", "phone": "061 1"}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK

    def test_an_unused_reseller_can_be_renamed(self, api_client, tenant):
        reseller = ResellerFactory()

        response = api_client.patch(
            _reseller_url(reseller), {"company_name": "Neu GmbH"}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK
        reseller.contact.refresh_from_db()
        assert reseller.contact.company_name == "Neu GmbH"

    def test_an_erasure_request_keeps_nothing_locked(self, api_client, tenant):
        from apps.gdpr.models import DeletionRequest

        reseller = ResellerFactory()
        DeletionRequest.objects.create(
            reseller=reseller,
            token_expires_at=timezone.now() + datetime.timedelta(hours=24),
        )

        assert (
            _listed(api_client, "reseller-list", reseller.pk)["can_be_deleted"] is True
        )
