"""The writes a host application's sync makes into jasmin, made as it makes them.

Tapir keeps its pickup locations, product types, products, their prices and the
weekly amounts in jasmin: through the viewsets below, called in-process as the
user the sync runs as, with the field names of their serializers, and through
``ShareImportService``. Tapir never refuses an edit for jasmin's sake, so jasmin
has to take each of these writes. A renamed field or a newly refused value
fails here first, and the change it needs from the host goes into
HOST-CHANGES.md.
"""

from __future__ import annotations

import csv
import datetime
import importlib
import io
from datetime import date, time
from decimal import Decimal
from typing import Any

import pytest
import time_machine
from django.apps import apps as django_apps
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.commissioning.errors import ShareImportFileAlreadyUsed
from apps.commissioning.models import (
    DeliveryStation,
    DeliveryStationDay,
    ExternalCodeMapping,
    ExternalShareDemand,
    ShareContent,
    ShareImportBatch,
    SharesDeliveryDay,
    ShareType,
    ShareTypeVariation,
    ShareTypeVariationGrossPrice,
)
from apps.commissioning.models.choices import (
    DeliveryCycleOptions,
    ShareTypeVariationSizeOptions,
)
from apps.commissioning.services import ShareImportService
from apps.commissioning.tests.factories import (
    DefaultShareContentFactory,
    JasminUserFactory,
)
from apps.commissioning.viewsets.choices_models_viewsets import SharesDeliveryDayViewSet
from apps.commissioning.viewsets.delivery_viewsets import (
    DeliveryStationDayViewSet,
    DeliveryStationViewSet,
)
from apps.commissioning.viewsets.imports_viewsets import ExternalCodeMappingViewSet
from apps.commissioning.viewsets.shares_viewsets import (
    ShareTypeVariationViewSet,
    ShareTypeViewSet,
)
from apps.commissioning.viewsets.variation_prices_and_weights_viewsets import (
    ShareTypeVariationGrossPriceViewSet,
)
from apps.shared.tenants.models import Tenant
from apps.shared.tenants.viewsets import TenantViewSet

rich_text_migration = importlib.import_module(
    "apps.commissioning.migrations.0060_clean_stored_rich_texts"
)

# Wednesday of ISO week 10. The sync creates a delivery day and a station day
# from the next Monday, the first it may start one on, and then moves its start
# back to this week's Monday.
THIS_MONDAY = date(2026, 3, 2)
NEXT_MONDAY = date(2026, 3, 9)
# Products and their prices start on the Monday of their creation in the host.
CREATED_MONDAY = date(2025, 1, 6)
PRICE_CHANGE_MONDAY = date(2025, 12, 29)

_ACTIONS = {"post": "create", "patch": "partial_update", "delete": "destroy"}

# What the sync sends with every station day: the location's first opening
# time, its tour and stop, and the end its delivery day allows.
STATION_DAY_FIELDS = {
    "pickup_time_begin": time(14, 0),
    "pickup_time_end": time(18, 0),
    "tour_number": 1,
    "stop_order": 1,
    "valid_until": None,
}


@pytest.fixture(autouse=True)
def _clock():
    with time_machine.travel(datetime.datetime(2026, 3, 4, 12, 0), tick=False):
        yield


class Sync:
    """The host's API client: each write calls the viewset in-process, as the
    sync's user, with a JSON body."""

    def __init__(self, tenant: Tenant) -> None:
        self.tenant = tenant
        # The host gives the user who opens the page this one role of jasmin's.
        self.user = JasminUserFactory(roles=["admin"])

    def send(
        self,
        viewset: Any,
        method: str,
        data: dict[str, Any] | None = None,
        pk: str | None = None,
    ) -> Any:
        request = getattr(APIRequestFactory(), method)("/", data=data, format="json")
        force_authenticate(request, user=self.user)
        request.tenant = self.tenant
        return viewset.as_view({method: _ACTIONS[method]})(
            request, **({} if pk is None else {"pk": pk})
        )

    def write(
        self,
        viewset: Any,
        method: str,
        data: dict[str, Any] | None = None,
        pk: str | None = None,
    ) -> Any:
        response = self.send(viewset, method, data, pk=pk)
        assert response.status_code < 400, (
            f"jasmin refuses the host's {viewset.__name__}.{_ACTIONS[method]} of "
            f"{data}: {response.data}"
        )
        return response.data

    def create(self, viewset: Any, data: dict[str, Any]) -> str:
        return self.write(viewset, "post", data)["id"]

    def update(self, viewset: Any, pk: str, data: dict[str, Any]) -> None:
        self.write(viewset, "patch", data, pk=pk)

    def destroy(self, viewset: Any, pk: str) -> None:
        self.write(viewset, "delete", pk=pk)


@pytest.fixture()
def sync(tenant, settings) -> Sync:
    settings.JASMIN_HOST = "tapir"
    return Sync(tenant)


@pytest.fixture()
def synced(sync) -> dict[str, str]:
    """Everything a first sync creates, in its order; the ids by kind."""
    ids = {}
    ids["station"] = sync.create(DeliveryStationViewSet, {"short_name": "Hofladen"})
    ids["share_type"] = sync.create(
        ShareTypeViewSet,
        {
            "name": "Ernteanteil",
            "short_name": "Ernteanteil",
            "delivery_cycle": DeliveryCycleOptions.WEEKLY,
            "valid_from": CREATED_MONDAY,
        },
    )
    ids["variation"] = sync.create(
        ShareTypeVariationViewSet,
        {
            "share_type": ids["share_type"],
            "variation_type": ShareTypeVariation.VariationType.PHYSICAL,
            "size": ShareTypeVariationSizeOptions.M,
            "valid_from": CREATED_MONDAY,
            "description": "M-Ernteanteil",
        },
    )
    ids["first_price"] = sync.create(
        ShareTypeVariationGrossPriceViewSet,
        {
            "share_type_variation": ids["variation"],
            "valid_from": CREATED_MONDAY,
            "valid_until": PRICE_CHANGE_MONDAY - datetime.timedelta(days=1),
            "price_per_delivery": Decimal("21.50"),
            "tax_rate": Decimal("7.00"),
        },
    )
    ids["price"] = sync.create(
        ShareTypeVariationGrossPriceViewSet,
        {
            "share_type_variation": ids["variation"],
            "valid_from": PRICE_CHANGE_MONDAY,
            "valid_until": None,
            "price_per_delivery": Decimal("23.00"),
            "tax_rate": Decimal("7.00"),
        },
    )
    ids["day"] = sync.create(
        SharesDeliveryDayViewSet, {"day_number": 3, "valid_from": NEXT_MONDAY}
    )
    sync.update(SharesDeliveryDayViewSet, ids["day"], {"valid_from": THIS_MONDAY})
    ids["station_day"] = sync.create(
        DeliveryStationDayViewSet,
        {
            "delivery_station": ids["station"],
            "delivery_day": ids["day"],
            "valid_from": NEXT_MONDAY,
            **STATION_DAY_FIELDS,
        },
    )
    sync.update(
        DeliveryStationDayViewSet,
        ids["station_day"],
        {"valid_from": THIS_MONDAY, **STATION_DAY_FIELDS},
    )
    for kind, external_code, internal_id in (
        (ExternalCodeMapping.KIND_STATION, "Hofladen", ids["station"]),
        (ExternalCodeMapping.KIND_DAY, "3", ids["day"]),
        (
            ExternalCodeMapping.KIND_VARIATION,
            "Ernteanteil / M-Ernteanteil",
            ids["variation"],
        ),
    ):
        ids[f"{kind}_mapping"] = sync.create(
            ExternalCodeMappingViewSet,
            {"kind": kind, "external_code": external_code, "internal_id": internal_id},
        )
    return ids


def _deliveries_csv(
    quantity: int | None, week: int = 10, note: str | None = None
) -> bytes:
    """The week's amounts as the sync writes them; only the header for a week
    without deliveries (``None``). Where the same bytes were refused, the sync
    adds a last column with a ``note`` that makes the file a new one."""
    row: dict[str, Any] = {
        "year": 2026,
        "delivery_week": week,
        "delivery_station_code": "Hofladen",
        "delivery_day_code": 3,
        "variation_code": "Ernteanteil / M-Ernteanteil",
        "quantity": quantity,
    }
    if note is not None:
        row["note"] = note
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=list(row))
    writer.writeheader()
    if quantity is not None:
        writer.writerow(row)
    return output.getvalue().encode()


def _import_week(sync: Sync, data: bytes, week: int = 10) -> ShareImportBatch:
    batch = ShareImportService.ingest_upload(
        file_bytes=data,
        original_filename=f"tapir_deliveries_2026_KW{week}.csv",
        year=2026,
        delivery_week=week,
        uploaded_by=sync.user,
    )
    outcome = ShareImportService.parse_and_validate(batch)
    assert outcome.is_ok, outcome.errors
    ShareImportService.build_preview(batch, outcome.rows)
    return ShareImportService.apply(batch, outcome.rows, applied_by=sync.user)


def _sizes_by_key() -> dict[tuple[str, str | None], str]:
    """The sizes by what the sync looks them up with on every run."""
    return {
        (size.share_type.name, size.description): size.pk
        for size in ShareTypeVariation.objects.select_related("share_type")
    }


def _later_size(sync: Sync, synced: dict[str, str]) -> str:
    """A second size of the synced share type that starts next week."""
    return sync.create(
        ShareTypeVariationViewSet,
        {
            "share_type": synced["share_type"],
            "variation_type": ShareTypeVariation.VariationType.PHYSICAL,
            "size": ShareTypeVariationSizeOptions.L,
            "valid_from": NEXT_MONDAY,
            "description": "L-Ernteanteil",
        },
    )


def _later_day_with_station_day(sync: Sync, synced: dict[str, str]) -> tuple[str, str]:
    """A second delivery day that starts next week, with the station on it."""
    day = sync.create(
        SharesDeliveryDayViewSet, {"day_number": 4, "valid_from": NEXT_MONDAY}
    )
    station_day = sync.create(
        DeliveryStationDayViewSet,
        {
            "delivery_station": synced["station"],
            "delivery_day": day,
            "valid_from": NEXT_MONDAY,
            **STATION_DAY_FIELDS,
        },
    )
    return day, station_day


@pytest.mark.django_db
class TestTheHostsSync:
    def test_what_it_creates_lands_as_it_sent_it(self, synced):
        station = DeliveryStation.objects.get(pk=synced["station"])
        assert (station.short_name, station.is_active) == ("Hofladen", True)
        share_type = ShareType.objects.get(pk=synced["share_type"])
        assert (
            share_type.name,
            share_type.delivery_cycle,
            share_type.share_option,
            share_type.valid_from,
        ) == ("Ernteanteil", DeliveryCycleOptions.WEEKLY, None, CREATED_MONDAY)
        variation = ShareTypeVariation.objects.get(pk=synced["variation"])
        assert (variation.share_type_id, variation.size, variation.description) == (
            synced["share_type"],
            ShareTypeVariationSizeOptions.M,
            "M-Ernteanteil",
        )
        assert list(
            ShareTypeVariationGrossPrice.objects.filter(
                share_type_variation=synced["variation"]
            )
            .order_by("valid_from")
            .values_list("valid_from", "valid_until", "price_per_delivery")
        ) == [
            (CREATED_MONDAY, date(2025, 12, 28), Decimal("21.50")),
            (PRICE_CHANGE_MONDAY, None, Decimal("23.00")),
        ]
        day = SharesDeliveryDay.objects.get(pk=synced["day"])
        assert (day.day_number, day.valid_from) == (3, THIS_MONDAY)
        station_day = DeliveryStationDay.objects.get(pk=synced["station_day"])
        assert (
            station_day.delivery_station_id,
            station_day.delivery_day_id,
            station_day.valid_from,
            station_day.pickup_time_begin,
            station_day.tour_number,
            station_day.stop_order,
        ) == (synced["station"], synced["day"], THIS_MONDAY, time(14, 0), 1, 1)
        assert ExternalCodeMapping.objects.filter(
            pk=synced["variation_mapping"], internal_id=synced["variation"]
        ).exists()

    def test_it_finds_a_size_named_with_an_ampersand_again(self, sync, synced):
        """The sync recognises a size by its share type's name and its
        description, which is the product's name in the host."""
        size = sync.create(
            ShareTypeVariationViewSet,
            {
                "share_type": synced["share_type"],
                "variation_type": ShareTypeVariation.VariationType.PHYSICAL,
                "size": ShareTypeVariationSizeOptions.L,
                "valid_from": CREATED_MONDAY,
                "description": "L-Anteil Obst & Gemüse",
            },
        )

        assert _sizes_by_key().get(("Ernteanteil", "L-Anteil Obst & Gemüse")) == size

    def test_the_cleaning_of_stored_texts_keeps_a_size_it_finds(self, synced):
        """A host that updates past this migration already holds its sizes."""
        ShareTypeVariation.objects.filter(pk=synced["variation"]).update(
            description="M-Anteil Obst & Gemüse"
        )

        rich_text_migration.clean_stored_rich_texts(django_apps, None)

        assert (
            _sizes_by_key().get(("Ernteanteil", "M-Anteil Obst & Gemüse"))
            == synced["variation"]
        )

    def test_it_writes_the_farms_details_onto_the_tenant(self, sync, tenant):
        details = {
            "name": "Hof Sonnenwiese e.V.",
            "address": "Feldweg 1",
            "zip_code": "04109",
            "city": "Leipzig",
            "email": "hof@example.org",
            "phone_number": "+49 341 123456",
            "website": "https://hof.example.org",
        }

        sync.update(TenantViewSet, tenant.pk, details)

        stored = Tenant.objects.filter(pk=tenant.pk).values(*details).get()
        assert stored == details

    def test_it_writes_details_the_farm_left_empty(self, sync, tenant):
        """The host sends every detail, an unset one as empty text."""
        details = {
            "name": "Hof Sonnenwiese e.V.",
            "address": "",
            "zip_code": "",
            "city": "",
            "email": "",
            "phone_number": "",
            "website": "",
        }

        sync.update(TenantViewSet, tenant.pk, details)

        stored = Tenant.objects.filter(pk=tenant.pk).values(*details).get()
        assert stored == details

    def test_it_sends_a_changed_delivery_cycle(self, sync, synced):
        """Also while the share type has imported amounts; nothing else of it
        changes."""
        _import_week(sync, _deliveries_csv(12))
        kept = ("name", "short_name", "share_option", "valid_from", "valid_until")
        stored = ShareType.objects.filter(pk=synced["share_type"])
        before = stored.values(*kept).get()

        sync.update(
            ShareTypeViewSet,
            synced["share_type"],
            {"delivery_cycle": DeliveryCycleOptions.ODD_WEEKS},
        )

        assert stored.get().delivery_cycle == DeliveryCycleOptions.ODD_WEEKS
        assert stored.values(*kept).get() == before

    def test_it_creates_a_share_type_without_a_cycle_jasmin_knows(self, sync):
        share_type = sync.create(
            ShareTypeViewSet,
            {
                "name": "Eieranteil",
                "short_name": "Eieranteil",
                "delivery_cycle": None,
                "valid_from": CREATED_MONDAY,
            },
        )

        assert ShareType.objects.get(pk=share_type).delivery_cycle is None

    def test_it_updates_what_it_keeps(self, sync, synced):
        sync.update(
            DeliveryStationDayViewSet,
            synced["station_day"],
            {
                "pickup_time_begin": time(15, 0),
                "pickup_time_end": None,
                "tour_number": 2,
                "stop_order": 3,
                "valid_until": None,
            },
        )
        sync.update(
            ShareTypeVariationGrossPriceViewSet,
            synced["price"],
            {"price_per_delivery": Decimal("24.10"), "tax_rate": Decimal("5.50")},
        )
        sync.update(DeliveryStationViewSet, synced["station"], {"is_active": False})
        other_station = sync.create(DeliveryStationViewSet, {"short_name": "Markt"})
        sync.update(
            ExternalCodeMappingViewSet,
            synced["station_mapping"],
            {"internal_id": other_station},
        )

        station_day = DeliveryStationDay.objects.get(pk=synced["station_day"])
        assert (
            station_day.pickup_time_begin,
            station_day.pickup_time_end,
            station_day.tour_number,
            station_day.stop_order,
        ) == (time(15, 0), None, 2, 3)
        price = ShareTypeVariationGrossPrice.objects.get(pk=synced["price"])
        assert (price.price_per_delivery, price.tax_rate) == (
            Decimal("24.10"),
            Decimal("5.50"),
        )
        assert not DeliveryStation.objects.get(pk=synced["station"]).is_active
        assert (
            ExternalCodeMapping.objects.get(pk=synced["station_mapping"]).internal_id
            == other_station
        )

    def test_it_ends_what_the_host_no_longer_has_and_reopens_it(self, sync, synced):
        last_sunday = NEXT_MONDAY - datetime.timedelta(days=1)
        for viewset, pk in (
            (DeliveryStationDayViewSet, synced["station_day"]),
            (SharesDeliveryDayViewSet, synced["day"]),
            (ShareTypeVariationViewSet, synced["variation"]),
            (ShareTypeViewSet, synced["share_type"]),
        ):
            sync.update(viewset, pk, {"valid_until": last_sunday})

        assert DeliveryStationDay.objects.get(pk=synced["station_day"]).valid_until == (
            last_sunday
        )
        assert SharesDeliveryDay.objects.get(pk=synced["day"]).valid_until == (
            last_sunday
        )
        assert ShareTypeVariation.objects.get(pk=synced["variation"]).valid_until == (
            last_sunday
        )
        assert ShareType.objects.get(pk=synced["share_type"]).valid_until == (
            last_sunday
        )

        for viewset, pk in (
            (ShareTypeViewSet, synced["share_type"]),
            (ShareTypeVariationViewSet, synced["variation"]),
            (SharesDeliveryDayViewSet, synced["day"]),
        ):
            sync.update(viewset, pk, {"valid_until": None})

        assert ShareType.objects.get(pk=synced["share_type"]).valid_until is None
        assert (
            ShareTypeVariation.objects.get(pk=synced["variation"]).valid_until is None
        )
        assert SharesDeliveryDay.objects.get(pk=synced["day"]).valid_until is None

    def test_it_ends_a_share_type_before_its_sizes_and_reopens_both(self, sync, synced):
        """The sizes end with their share type; one that ended before keeps its
        own end."""
        last_sunday = NEXT_MONDAY - datetime.timedelta(days=1)
        earlier_sunday = date(2026, 2, 22)
        ended_size = sync.create(
            ShareTypeVariationViewSet,
            {
                "share_type": synced["share_type"],
                "variation_type": ShareTypeVariation.VariationType.PHYSICAL,
                "size": ShareTypeVariationSizeOptions.S,
                "valid_from": CREATED_MONDAY,
                "description": "S-Ernteanteil",
            },
        )
        sync.update(
            ShareTypeVariationViewSet, ended_size, {"valid_until": earlier_sunday}
        )

        sync.update(
            ShareTypeViewSet, synced["share_type"], {"valid_until": last_sunday}
        )

        share_type = ShareType.objects.get(pk=synced["share_type"])
        size = ShareTypeVariation.objects.get(pk=synced["variation"])
        assert (share_type.valid_until, size.valid_until) == (last_sunday, last_sunday)
        assert ShareTypeVariation.objects.get(pk=ended_size).valid_until == (
            earlier_sunday
        )

        for viewset, pk in (
            (ShareTypeViewSet, synced["share_type"]),
            (ShareTypeVariationViewSet, synced["variation"]),
        ):
            sync.update(viewset, pk, {"valid_until": None})

        share_type.refresh_from_db()
        size.refresh_from_db()
        assert (share_type.valid_until, size.valid_until) == (None, None)
        assert ShareTypeVariation.objects.get(pk=ended_size).valid_until == (
            earlier_sunday
        )

    @pytest.mark.parametrize(
        ("viewset", "kind"),
        [
            (ShareTypeViewSet, "share_type"),
            (ShareTypeVariationViewSet, "variation"),
            (DeliveryStationDayViewSet, "station_day"),
        ],
    )
    def test_amounts_of_later_weeks_hold_no_end_back(self, sync, synced, viewset, kind):
        """The visit before imported them; the import later in this one, which
        leaves out what ended, clears them. The weeks up to the end keep
        theirs."""
        last_sunday = NEXT_MONDAY - datetime.timedelta(days=1)
        _import_week(sync, _deliveries_csv(12))
        _import_week(sync, _deliveries_csv(12, week=11), week=11)

        sync.update(viewset, synced[kind], {"valid_until": last_sunday})

        ended = viewset.serializer_class.Meta.model.objects.get(pk=synced[kind])
        assert ended.valid_until == last_sunday

        _import_week(sync, _deliveries_csv(None, week=11), week=11)

        assert list(
            ExternalShareDemand.objects.filter(
                share_type_variation=synced["variation"]
            ).values_list("delivery_week", "quantity", "is_estimate")
        ) == [(10, 12, False)]

    @pytest.mark.parametrize(
        ("viewset", "kind"),
        [
            (ShareTypeVariationViewSet, "variation"),
            (DeliveryStationDayViewSet, "station_day"),
        ],
    )
    def test_an_unchanged_file_brings_the_amounts_of_a_reopened_end_back(
        self, sync, synced, viewset, kind
    ):
        """The office can end what the host still has. The next visit reopens
        it and sends the same files: the week before the end is up to date, the
        one after it applies again."""
        _import_week(sync, _deliveries_csv(12))
        _import_week(sync, _deliveries_csv(12, week=11), week=11)
        sync.update(
            viewset,
            synced[kind],
            {"valid_until": NEXT_MONDAY - datetime.timedelta(days=1)},
        )

        sync.update(viewset, synced[kind], {"valid_until": None})
        with pytest.raises(ShareImportFileAlreadyUsed):
            _import_week(sync, _deliveries_csv(12))
        _import_week(sync, _deliveries_csv(12, week=11), week=11)

        assert list(
            ExternalShareDemand.objects.filter(delivery_week__lte=11)
            .order_by("delivery_week")
            .values_list("delivery_week", "quantity", "is_estimate")
        ) == [(10, 12, False), (11, 12, False)]

    @pytest.mark.parametrize(
        ("viewset", "kind"),
        [
            (ShareTypeVariationViewSet, "variation"),
            (DeliveryStationDayViewSet, "station_day"),
        ],
    )
    def test_the_amounts_of_a_past_week_still_refuse_the_end(
        self, sync, synced, viewset, kind
    ):
        _import_week(sync, _deliveries_csv(12, week=11), week=11)

        with time_machine.travel(datetime.datetime(2026, 3, 18, 12, 0), tick=False):
            response = sync.send(
                viewset,
                "patch",
                {"valid_until": NEXT_MONDAY - datetime.timedelta(days=1)},
                pk=synced[kind],
            )

        assert response.status_code == 409
        assert not ExternalShareDemand.objects.get(delivery_week=11).is_estimate

    @pytest.mark.parametrize(
        ("viewset", "kind"),
        [
            (ShareTypeVariationViewSet, "variation"),
            (DeliveryStationDayViewSet, "station_day"),
        ],
    )
    def test_without_a_host_the_amounts_hold_the_end_back(
        self, sync, synced, settings, viewset, kind
    ):
        _import_week(sync, _deliveries_csv(12, week=11), week=11)
        settings.JASMIN_HOST = "standalone"

        response = sync.send(
            viewset,
            "patch",
            {"valid_until": NEXT_MONDAY - datetime.timedelta(days=1)},
            pk=synced[kind],
        )

        assert response.status_code == 409
        assert not ExternalShareDemand.objects.get(delivery_week=11).is_estimate

    def test_a_second_product_of_a_size_does_not_close_the_first_over_its_amounts(
        self, sync, synced
    ):
        """The host maps several product names to one size. The first product is
        still delivered there, so its successor in jasmin is refused rather than
        taking its amounts away."""
        _import_week(sync, _deliveries_csv(12))

        response = sync.send(
            ShareTypeVariationViewSet,
            "post",
            {
                "share_type": synced["share_type"],
                "variation_type": ShareTypeVariation.VariationType.PHYSICAL,
                "size": ShareTypeVariationSizeOptions.M,
                "valid_from": THIS_MONDAY,
                "description": "M-Ernteanteil vegan",
            },
        )

        assert (response.status_code, response.data["code"]) == (
            409,
            "share_type_variation.change_strands_imported_demand",
        )
        assert (
            ShareTypeVariation.objects.get(pk=synced["variation"]).valid_until is None
        )
        demand = ExternalShareDemand.objects.get(year=2026, delivery_week=10)
        assert (demand.share_type_variation_id, demand.quantity) == (
            synced["variation"],
            12,
        )
        assert not demand.is_estimate

    def test_a_share_type_ended_after_its_first_week_takes_its_sizes_along(
        self, sync, synced
    ):
        """A share type with sizes can't be deleted, so the sync ends one that
        never started with the week it starts in."""
        first_sunday = NEXT_MONDAY + datetime.timedelta(days=6)
        later_share_type = sync.create(
            ShareTypeViewSet,
            {
                "name": "Brotanteil",
                "short_name": "Brotanteil",
                "delivery_cycle": DeliveryCycleOptions.WEEKLY,
                "valid_from": NEXT_MONDAY,
            },
        )
        later_size = _later_size(sync, {"share_type": later_share_type})

        sync.update(ShareTypeViewSet, later_share_type, {"valid_until": first_sunday})

        assert ShareType.objects.get(pk=later_share_type).valid_until == first_sunday
        assert ShareTypeVariation.objects.get(pk=later_size).valid_until == first_sunday

    def test_it_deletes_what_never_started(self, sync, synced):
        later_share_type = sync.create(
            ShareTypeViewSet,
            {
                "name": "Brotanteil",
                "short_name": "Brotanteil",
                "delivery_cycle": DeliveryCycleOptions.EVEN_WEEKS,
                "valid_from": NEXT_MONDAY,
            },
        )

        sync.destroy(ShareTypeViewSet, later_share_type)
        sync.destroy(ShareTypeVariationGrossPriceViewSet, synced["price"])

        assert not ShareType.objects.filter(pk=later_share_type).exists()
        assert not ShareTypeVariationGrossPrice.objects.filter(
            pk=synced["price"]
        ).exists()

    def test_it_deletes_a_size_that_never_started(self, sync, synced):
        later_size = _later_size(sync, synced)

        sync.destroy(ShareTypeVariationViewSet, later_size)

        assert not ShareTypeVariation.objects.filter(pk=later_size).exists()

    def test_it_deletes_a_station_day_that_never_started(self, sync, synced):
        _, later_station_day = _later_day_with_station_day(sync, synced)

        sync.destroy(DeliveryStationDayViewSet, later_station_day)

        assert not DeliveryStationDay.objects.filter(pk=later_station_day).exists()

    def test_it_deletes_a_delivery_day_that_never_started(self, sync, synced):
        """Its station days go first: the sync ends them before the day."""
        later_day, later_station_day = _later_day_with_station_day(sync, synced)
        sync.destroy(DeliveryStationDayViewSet, later_station_day)

        sync.destroy(SharesDeliveryDayViewSet, later_day)

        assert not SharesDeliveryDay.objects.filter(pk=later_day).exists()

    def test_it_ends_after_its_first_week_what_it_may_not_delete(self, sync, synced):
        """Where jasmin refuses the delete, as for a size with a price, the
        sync ends the row with the week it starts in."""
        first_sunday = NEXT_MONDAY + datetime.timedelta(days=6)
        later_size = _later_size(sync, synced)
        sync.create(
            ShareTypeVariationGrossPriceViewSet,
            {
                "share_type_variation": later_size,
                "valid_from": NEXT_MONDAY,
                "valid_until": None,
                "price_per_delivery": Decimal("27.00"),
                "tax_rate": Decimal("7.00"),
            },
        )
        later_day, later_station_day = _later_day_with_station_day(sync, synced)

        for viewset, pk in (
            (ShareTypeVariationViewSet, later_size),
            (DeliveryStationDayViewSet, later_station_day),
            (SharesDeliveryDayViewSet, later_day),
        ):
            sync.update(viewset, pk, {"valid_until": first_sunday})

        assert ShareTypeVariation.objects.get(pk=later_size).valid_until == first_sunday
        assert (
            DeliveryStationDay.objects.get(pk=later_station_day).valid_until
            == first_sunday
        )
        assert SharesDeliveryDay.objects.get(pk=later_day).valid_until == first_sunday

    def test_it_reactivates_a_station_that_is_back_and_reopens_its_day(
        self, sync, synced
    ):
        last_sunday = NEXT_MONDAY - datetime.timedelta(days=1)
        sync.update(DeliveryStationViewSet, synced["station"], {"is_active": False})
        sync.update(
            DeliveryStationDayViewSet,
            synced["station_day"],
            {"valid_until": last_sunday},
        )

        sync.update(DeliveryStationViewSet, synced["station"], {"is_active": True})
        sync.update(
            DeliveryStationDayViewSet, synced["station_day"], STATION_DAY_FIELDS
        )

        assert DeliveryStation.objects.get(pk=synced["station"]).is_active
        assert (
            DeliveryStationDay.objects.get(pk=synced["station_day"]).valid_until is None
        )

    def test_a_station_that_is_back_gets_the_plan_from_this_week_on(self, sync, synced):
        """Reactivating it plans the week its day still ran in, reopening the
        day the weeks after."""
        size = ShareTypeVariation.objects.get(pk=synced["variation"])
        for week in (9, 10, 12):
            DefaultShareContentFactory(delivery_week=week, share_type_variation=size)
        sync.update(DeliveryStationViewSet, synced["station"], {"is_active": False})
        sync.update(
            DeliveryStationDayViewSet,
            synced["station_day"],
            {"valid_until": NEXT_MONDAY - datetime.timedelta(days=1)},
        )

        sync.update(DeliveryStationViewSet, synced["station"], {"is_active": True})
        sync.update(
            DeliveryStationDayViewSet, synced["station_day"], STATION_DAY_FIELDS
        )

        assert sorted(
            ShareContent.objects.filter(
                delivery_station_id=synced["station"]
            ).values_list("share__delivery_week", flat=True)
        ) == [10, 12]

    def test_it_creates_a_station_day_that_ends_with_its_delivery_day(
        self, sync, synced
    ):
        day_ends = date(2026, 3, 22)
        for viewset, pk in (
            (DeliveryStationDayViewSet, synced["station_day"]),
            (SharesDeliveryDayViewSet, synced["day"]),
        ):
            sync.update(viewset, pk, {"valid_until": day_ends})
        other_station = sync.create(DeliveryStationViewSet, {"short_name": "Markt"})
        fields = {**STATION_DAY_FIELDS, "stop_order": 2, "valid_until": day_ends}

        station_day = sync.create(
            DeliveryStationDayViewSet,
            {
                "delivery_station": other_station,
                "delivery_day": synced["day"],
                "valid_from": NEXT_MONDAY,
                **fields,
            },
        )
        sync.update(
            DeliveryStationDayViewSet,
            station_day,
            {"valid_from": THIS_MONDAY, **fields},
        )

        assert DeliveryStationDay.objects.filter(pk=station_day).values_list(
            "valid_from", "valid_until"
        ).get() == (THIS_MONDAY, day_ends)

    def test_it_imports_the_weeks_amounts(self, sync, synced):
        batch = _import_week(sync, _deliveries_csv(12))

        assert batch.status == ShareImportBatch.STATUS_APPLIED
        assert list(
            ExternalShareDemand.objects.filter(year=2026, delivery_week=10).values_list(
                "delivery_station_day_id", "share_type_variation_id", "quantity"
            )
        ) == [(synced["station_day"], synced["variation"], 12)]

    def test_it_sends_every_week_again_on_every_visit(self, sync, synced):
        """The file in force is refused with its status, which tells the sync
        that the week is up to date; a change taken back applies again."""
        _import_week(sync, _deliveries_csv(12))
        with pytest.raises(ShareImportFileAlreadyUsed) as refused:
            _import_week(sync, _deliveries_csv(12))
        assert refused.value.details["status"] == ShareImportBatch.STATUS_APPLIED

        _import_week(sync, _deliveries_csv(9))
        _import_week(sync, _deliveries_csv(12))

        assert (
            ExternalShareDemand.objects.get(year=2026, delivery_week=10).quantity == 12
        )

    def test_a_file_with_a_note_column_brings_the_amounts_it_repeats(
        self, sync, synced
    ):
        _import_week(sync, _deliveries_csv(5))
        _import_week(sync, _deliveries_csv(6))

        batch = _import_week(
            sync, _deliveries_csv(5, note="Tapir-Sync 2026-03-04T12:00:00+01:00")
        )

        assert batch.status == ShareImportBatch.STATUS_APPLIED
        assert (
            ExternalShareDemand.objects.get(year=2026, delivery_week=10).quantity == 5
        )
