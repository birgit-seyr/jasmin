"""The texts a page shows to members as HTML keep only the rich-text editor's
markup: on every save through the API, and once for the rows stored before.

A consent document's body is cleaned on save only when it holds markup, and
never afterwards: it is the text a member agreed to.
"""

from __future__ import annotations

import importlib

import pytest
from django.apps import apps as django_apps
from django.db import connection
from django.urls import reverse
from rest_framework import status

from apps.commissioning.models import ConsentDocument
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    DeliveryStationFactory,
    SharesDeliveryDayFactory,
    ShareTypeVariationFactory,
)
from apps.shared.tenants.models import Tenant
from apps.shared.tenants.serializers.tenant import TenantSerializer

commissioning_migration = importlib.import_module(
    "apps.commissioning.migrations.0060_clean_stored_rich_texts"
)
tenants_migration = importlib.import_module(
    "apps.shared.tenants.migrations.0035_clean_stored_privacy_and_legal_texts"
)

DIRTY = (
    "<p>Bring a <strong>bag</strong></p>"
    '<a href="https://evil.example/login" style="position:fixed;inset:0">x</a>'
    '<img src="https://tracker.example/pixel.gif">'
    "<style>p { display: none }</style>"
    '<form action="https://evil.example"><input name="iban"></form>'
)
# The link stays a link, with nothing left of the style that laid it over the
# page.
CLEAN = (
    "<p>Bring a <strong>bag</strong></p>"
    '<a href="https://evil.example/login" style="" rel="noopener noreferrer">x</a>'
)
# What the editor sends, and beside it a run from Quill, the earlier editor,
# which writes a colour on the bold element itself.
EDITOR_TEXT = (
    "<h2>Pickup</h2><p><em>Ring</em> <u>twice</u>, see the "
    '<a href="https://example.org/map" target="_blank">map</a></p>'
    '<ul><li><span style="color: rgb(230, 0, 0);">Red door</span></li>'
    '<li><strong style="background-color: rgb(255, 255, 0);">Bring a bag</strong>'
    "</li></ul>"
)
# Stored, it reads the same: the cleaner respells the styles and says how a
# link opens.
STORED_EDITOR_TEXT = (
    "<h2>Pickup</h2><p><em>Ring</em> <u>twice</u>, see the "
    '<a href="https://example.org/map" rel="noopener noreferrer">map</a></p>'
    '<ul><li><span style="color:rgb(230, 0, 0)">Red door</span></li>'
    '<li><strong style="background-color:rgb(255, 255, 0)">Bring a bag</strong>'
    "</li></ul>"
)


@pytest.mark.django_db
class TestCleanedOnSave:
    def test_a_station_days_pickup_instructions(self, api_client, tenant):
        station_day = DeliveryStationDayFactory()

        resp = api_client.patch(
            reverse("delivery_station_day-detail", kwargs={"pk": station_day.pk}),
            {"special_instructions": DIRTY},
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["special_instructions"] == CLEAN
        station_day.refresh_from_db()
        assert station_day.special_instructions == CLEAN

    def test_a_share_sizes_description(self, api_client, tenant):
        variation = ShareTypeVariationFactory()

        resp = api_client.patch(
            reverse("share_type_variation-detail", args=[variation.pk]),
            {"description": DIRTY},
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK
        variation.refresh_from_db()
        assert variation.description == CLEAN

    def test_what_the_editor_writes_keeps_its_formatting(self, api_client, tenant):
        station_day = DeliveryStationDayFactory()

        resp = api_client.patch(
            reverse("delivery_station_day-detail", kwargs={"pk": station_day.pk}),
            {"special_instructions": EDITOR_TEXT},
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK
        station_day.refresh_from_db()
        assert station_day.special_instructions == STORED_EDITOR_TEXT

    def test_an_emptied_text_stays_empty(self, api_client, tenant):
        station_day = DeliveryStationDayFactory(special_instructions="<p>Old</p>")

        resp = api_client.patch(
            reverse("delivery_station_day-detail", kwargs={"pk": station_day.pk}),
            {"special_instructions": None},
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK
        station_day.refresh_from_db()
        assert station_day.special_instructions is None

    @pytest.mark.parametrize(
        ("body", "stored"),
        [
            (DIRTY, CLEAN),
            # Plain text: the PDF prints it as typed, "&" and "<" included.
            ("Bring bags & boxes, 2 < 3", "Bring bags & boxes, 2 < 3"),
        ],
    )
    def test_a_consent_documents_body(self, api_client, tenant, body, stored):
        resp = api_client.post(
            reverse("consent_document-list"),
            {
                "kind": "privacy",
                "locale": "de",
                "version": "v9",
                "valid_from": "2026-06-01",
                "body": body,
            },
            format="json",
        )

        assert resp.status_code == status.HTTP_201_CREATED
        assert ConsentDocument.objects.get(pk=resp.data["id"]).body == stored

    @pytest.mark.parametrize(
        "field", ["privacy_policy_html", "legal_notice_extra_html"]
    )
    def test_the_tenants_privacy_and_legal_texts(self, tenant, field):
        current = Tenant.objects.get(schema_name=connection.schema_name)

        serializer = TenantSerializer(current, data={field: DIRTY}, partial=True)
        serializer.is_valid(raise_exception=True)

        assert serializer.validated_data[field] == CLEAN


@pytest.mark.django_db
class TestStoredTextsAreCleanedOnce:
    def test_the_instructions_and_descriptions_stored_before(self, tenant):
        delivery_day = SharesDeliveryDayFactory()
        dirty_day, clean_day, empty_day = (
            DeliveryStationDayFactory(
                delivery_day=delivery_day,
                delivery_station=DeliveryStationFactory(),
                special_instructions=text,
            )
            for text in (DIRTY, EDITOR_TEXT, None)
        )
        variation = ShareTypeVariationFactory(description=DIRTY)

        commissioning_migration.clean_stored_rich_texts(django_apps, None)

        for row in (dirty_day, clean_day, empty_day, variation):
            row.refresh_from_db()
        assert dirty_day.special_instructions == CLEAN
        assert clean_day.special_instructions == STORED_EDITOR_TEXT
        assert empty_day.special_instructions is None
        assert variation.description == CLEAN

    def test_a_consent_document_keeps_its_body_and_hash(self, tenant):
        document = ConsentDocument.objects.create(
            kind="privacy",
            locale="de",
            version="v8",
            valid_from="2026-06-01",
            body=DIRTY,
        )
        sealed = document.body_sha256

        commissioning_migration.clean_stored_rich_texts(django_apps, None)

        document.refresh_from_db()
        assert document.body == DIRTY
        assert document.body_sha256 == sealed

    def test_the_tenants_privacy_and_legal_texts_stored_before(self, tenant):
        current = Tenant.objects.filter(schema_name=connection.schema_name)
        current.update(privacy_policy_html=DIRTY, legal_notice_extra_html=EDITOR_TEXT)

        tenants_migration.clean_stored_privacy_and_legal_texts(django_apps, None)

        stored = current.values("privacy_policy_html", "legal_notice_extra_html").get()
        assert stored == {
            "privacy_policy_html": CLEAN,
            "legal_notice_extra_html": STORED_EDITOR_TEXT,
        }
