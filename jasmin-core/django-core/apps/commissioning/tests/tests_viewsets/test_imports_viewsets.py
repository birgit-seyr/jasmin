"""HTTP-level tests for the CSV-import & external-code-mapping endpoints.

Covers:

* ``ExternalCodeMappingViewSet`` — list (with ``kind`` filter), create,
  unique-constraint enforcement, delete.
* ``ShareImportBatchViewSet`` — the full upload → preview → apply round-
  trip via the API, plus error responses.
* ``ExternalShareDemandViewSet`` — read-only list filtered by year/week.

These complement the service-level tests in
``tests_services/test_share_import_service.py``: here we exercise the DRF
layer (multipart parsing, permissions, serializer validation, status codes)
that the React client actually talks to.
"""

from __future__ import annotations

import datetime
import logging
from unittest import mock

import pytest
import time_machine
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from apps.commissioning.models import (
    ExternalCodeMapping,
    ExternalShareDemand,
    ShareImportBatch,
)
from apps.commissioning.services.share_import_service import ShareImportService
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    DeliveryStationFactory,
    SharesDeliveryDayFactory,
    ShareTypeVariationFactory,
)

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

CSV_HEADER = (
    "year,delivery_week,delivery_station_code,"
    "delivery_day_code,variation_code,quantity\n"
)


def _csv(rows: list[str]) -> bytes:
    return (
        CSV_HEADER + "".join(r if r.endswith("\n") else r + "\n" for r in rows)
    ).encode()


def _uploaded(name: str, content: bytes) -> SimpleUploadedFile:
    return SimpleUploadedFile(name, content, content_type="text/csv")


@pytest.fixture(autouse=True)
def _before_week_15():
    """The imports name week 15 of 2026, which the office may change only
    until it lies more than a week back: Monday of week 14."""
    with time_machine.travel(datetime.datetime(2026, 3, 30, 12, 0), tick=False):
        yield


@pytest.fixture()
def world(tenant):
    """One station + day + variation, plus the matching mappings.

    Mirrors the ``import_world`` fixture used by the service tests so
    HTTP tests can drive the same happy path end-to-end.
    """
    station = DeliveryStationFactory()
    day = SharesDeliveryDayFactory(day_number=2)
    sd = DeliveryStationDayFactory(delivery_station=station, delivery_day=day)
    variation = ShareTypeVariationFactory()

    ExternalCodeMapping.objects.bulk_create(
        [
            ExternalCodeMapping(
                kind=ExternalCodeMapping.KIND_STATION,
                external_code="STN-1",
                internal_id=str(station.id),
            ),
            ExternalCodeMapping(
                kind=ExternalCodeMapping.KIND_DAY,
                external_code="WED",
                internal_id=str(day.id),
            ),
            ExternalCodeMapping(
                kind=ExternalCodeMapping.KIND_VARIATION,
                external_code="VEG-M",
                internal_id=str(variation.id),
            ),
        ]
    )

    return {
        "station": station,
        "day": day,
        "station_day": sd,
        "variation": variation,
    }


# ---------------------------------------------------------------------------
# ExternalCodeMappingViewSet
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestExternalCodeMappingViewSet:
    URL = reverse("external_code_mapping-list")

    def test_list_empty(self, api_client, tenant):
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data == []

    def test_list_returns_existing_mappings(self, api_client, world):
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK
        codes = {m["external_code"] for m in resp.data}
        assert codes == {"STN-1", "WED", "VEG-M"}

    def test_list_filtered_by_kind(self, api_client, world):
        resp = api_client.get(self.URL, {"kind": ExternalCodeMapping.KIND_STATION})
        assert resp.status_code == status.HTTP_200_OK
        assert {m["external_code"] for m in resp.data} == {"STN-1"}
        assert all(m["kind"] == ExternalCodeMapping.KIND_STATION for m in resp.data)

    def test_list_with_an_unknown_kind_is_refused(self, api_client, world):
        resp = api_client.get(self.URL, {"kind": "stations"})

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "query.invalid_param"
        assert resp.data["field"] == "kind"

    def test_create_mapping(self, api_client, world):
        # Add a second station mapping pointing at a freshly-created station.
        station2 = DeliveryStationFactory()
        payload = {
            "kind": ExternalCodeMapping.KIND_STATION,
            "external_code": "STN-2",
            "internal_id": str(station2.id),
        }
        resp = api_client.post(self.URL, payload, format="json")
        assert resp.status_code == status.HTTP_201_CREATED
        assert ExternalCodeMapping.objects.filter(
            kind=ExternalCodeMapping.KIND_STATION, external_code="STN-2"
        ).exists()

    def test_create_mapping_for_a_code_of_two_long_names(self, api_client, world):
        """A host application builds a size's code from the names of its type
        and its product, up to 128 characters each."""
        external_code = f"{'T' * 128} / {'P' * 128}"
        resp = api_client.post(
            self.URL,
            {
                "kind": ExternalCodeMapping.KIND_VARIATION,
                "external_code": external_code,
                "internal_id": str(world["variation"].id),
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        assert resp.data["external_code"] == external_code

    def test_create_duplicate_external_code_rejected(self, api_client, world):
        # (kind, external_code) is unique — re-creating must 400.
        payload = {
            "kind": ExternalCodeMapping.KIND_STATION,
            "external_code": "STN-1",
            "internal_id": str(world["station"].id),
        }
        resp = api_client.post(self.URL, payload, format="json")
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    @pytest.mark.parametrize(
        "kind", [ExternalCodeMapping.KIND_STATION, ExternalCodeMapping.KIND_VARIATION]
    )
    def test_a_mapping_to_no_object_of_its_kind_is_refused(
        self, api_client, world, kind
    ):
        # A station's id is no variation's id, and "missing00000" is no one's.
        internal_id = (
            "missing00000"
            if kind == ExternalCodeMapping.KIND_STATION
            else str(world["station"].id)
        )
        resp = api_client.post(
            self.URL,
            {"kind": kind, "external_code": "NEW-1", "internal_id": internal_id},
            format="json",
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "share_import.mapping_target_missing"
        assert not ExternalCodeMapping.objects.filter(external_code="NEW-1").exists()

    def test_repointing_a_mapping_to_no_object_is_refused(self, api_client, world):
        mapping = ExternalCodeMapping.objects.get(external_code="STN-1")
        url = reverse("external_code_mapping-detail", kwargs={"pk": mapping.pk})

        resp = api_client.patch(url, {"internal_id": "missing00000"}, format="json")

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "share_import.mapping_target_missing"
        mapping.refresh_from_db()
        assert mapping.internal_id == str(world["station"].id)

    def test_delete_mapping(self, api_client, world):
        mapping = ExternalCodeMapping.objects.get(external_code="WED")
        url = reverse("external_code_mapping-detail", kwargs={"pk": mapping.pk})
        resp = api_client.delete(url)
        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert not ExternalCodeMapping.objects.filter(pk=mapping.pk).exists()


# ---------------------------------------------------------------------------
# ShareImportBatchViewSet — upload / preview / apply round-trip
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestShareImportBatchViewSet:
    LIST_URL = reverse("share_import_batch-list")
    UPLOAD_URL = reverse("share_import_batch-upload")

    # ---- upload ---------------------------------------------------------

    def test_upload_returns_201_and_preview_ready_status(self, api_client, world):
        f = _uploaded("ok.csv", _csv(["2026,15,STN-1,WED,VEG-M,4"]))
        resp = api_client.post(
            self.UPLOAD_URL,
            {"file": f, "year": 2026, "delivery_week": 15},
            format="multipart",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        # Upload synchronously runs parse_and_validate; a clean file ends
        # in VALIDATED (preview_ready is reached only after /preview/).
        assert resp.data["status"] == ShareImportBatch.STATUS_VALIDATED
        assert ShareImportBatch.objects.count() == 1

    def test_upload_for_a_read_only_week_is_refused(self, api_client, world):
        f = _uploaded("old.csv", _csv(["2026,12,STN-1,WED,VEG-M,4"]))
        resp = api_client.post(
            self.UPLOAD_URL,
            {"file": f, "year": 2026, "delivery_week": 12},
            format="multipart",
        )
        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "commissioning.past_week"
        assert not ShareImportBatch.objects.exists()

    def test_applying_a_batch_whose_week_turned_read_only_is_refused(
        self, api_client, world
    ):
        f = _uploaded("ok.csv", _csv(["2026,15,STN-1,WED,VEG-M,4"]))
        batch_id = api_client.post(
            self.UPLOAD_URL,
            {"file": f, "year": 2026, "delivery_week": 15},
            format="multipart",
        ).data["id"]

        # Monday of week 17: week 15 lies more than a week back.
        with time_machine.travel(datetime.datetime(2026, 4, 20, 12, 0), tick=False):
            resp = api_client.post(
                reverse("share_import_batch-apply", kwargs={"pk": batch_id})
            )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "commissioning.past_week"
        assert not ExternalShareDemand.objects.exists()

    def test_list_filtered_by_status(self, api_client, world):
        f = _uploaded("ok.csv", _csv(["2026,15,STN-1,WED,VEG-M,4"]))
        api_client.post(
            self.UPLOAD_URL,
            {"file": f, "year": 2026, "delivery_week": 15},
            format="multipart",
        )

        matching = api_client.get(
            self.LIST_URL, {"status": ShareImportBatch.STATUS_VALIDATED}
        )
        assert matching.status_code == status.HTTP_200_OK
        assert [b["status"] for b in matching.data] == [
            ShareImportBatch.STATUS_VALIDATED
        ]

        other = api_client.get(
            self.LIST_URL, {"status": ShareImportBatch.STATUS_APPLIED}
        )
        assert other.status_code == status.HTTP_200_OK
        assert other.data == []

    def test_list_with_an_unknown_status_is_refused(self, api_client, world):
        # The stored choices are lowercase, so a wrong-case value is a typo,
        # not a filter.
        resp = api_client.get(self.LIST_URL, {"status": "APPLIED"})

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "query.invalid_param"
        assert resp.data["field"] == "status"

    def test_upload_with_invalid_csv_returns_201_but_failed_status(
        self, api_client, world
    ):
        f = _uploaded("bad.csv", _csv(["2026,15,UNKNOWN,WED,VEG-M,4"]))
        resp = api_client.post(
            self.UPLOAD_URL,
            {"file": f, "year": 2026, "delivery_week": 15},
            format="multipart",
        )
        # The endpoint always creates the batch (so the user can inspect
        # the per-row error report) — only the status reflects failure.
        assert resp.status_code == status.HTTP_201_CREATED
        assert resp.data["status"] == ShareImportBatch.STATUS_FAILED
        assert resp.data["error_count"] >= 1
        # The report comes as English text and coded, row by row.
        message = "unknown delivery_station_code: 'UNKNOWN'"
        assert resp.data["validation_report"] == {"1": [message]}
        assert resp.data["validation_errors"] == {
            "1": [
                {
                    "code": "unknown_code",
                    "params": {"column": "delivery_station_code", "code": "UNKNOWN"},
                    "message": message,
                }
            ]
        }

    def test_a_report_stored_as_plain_text_reads_in_both_shapes(
        self, api_client, world
    ):
        upload = api_client.post(
            self.UPLOAD_URL,
            {
                "file": _uploaded("bad.csv", _csv(["2026,15,UNKNOWN,WED,VEG-M,4"])),
                "year": 2026,
                "delivery_week": 15,
            },
            format="multipart",
        )
        stored_diff = {
            "added": [
                {
                    "variation_id": world["variation"].pk,
                    "delivery_station_day_id": world["station_day"].pk,
                    "quantity": 4,
                }
            ],
            "updated": [],
            "removed": [],
            "totals": {"added": 1, "updated": 0, "removed": 0},
        }
        ShareImportBatch.objects.filter(pk=upload.data["id"]).update(
            validation_report={"1": ["unknown delivery_station_code: 'UNKNOWN'"]},
            diff_report=stored_diff,
        )

        resp = api_client.get(
            reverse("share_import_batch-detail", kwargs={"pk": upload.data["id"]})
        )

        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["validation_report"] == {
            "1": ["unknown delivery_station_code: 'UNKNOWN'"]
        }
        assert resp.data["validation_errors"] == {
            "1": [
                {
                    "code": None,
                    "params": {},
                    "message": "unknown delivery_station_code: 'UNKNOWN'",
                }
            ]
        }
        assert resp.data["diff_report"] == stored_diff

    def test_upload_missing_file_returns_400(self, api_client, world):
        resp = api_client.post(
            self.UPLOAD_URL,
            {"year": 2026, "delivery_week": 15},
            format="multipart",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_upload_is_idempotent_for_same_bytes(self, api_client, world):
        body = {"year": 2026, "delivery_week": 15}
        payload1 = _csv(["2026,15,STN-1,WED,VEG-M,4"])

        r1 = api_client.post(
            self.UPLOAD_URL,
            {"file": _uploaded("a.csv", payload1), **body},
            format="multipart",
        )
        r2 = api_client.post(
            self.UPLOAD_URL,
            {"file": _uploaded("a.csv", payload1), **body},
            format="multipart",
        )
        assert r1.status_code == r2.status_code == status.HTTP_201_CREATED
        assert r1.data["id"] == r2.data["id"]
        assert ShareImportBatch.objects.count() == 1

    # ---- preview --------------------------------------------------------

    def test_preview_action_marks_batch_preview_ready(self, api_client, world):
        upload = api_client.post(
            self.UPLOAD_URL,
            {
                "file": _uploaded("ok.csv", _csv(["2026,15,STN-1,WED,VEG-M,5"])),
                "year": 2026,
                "delivery_week": 15,
            },
            format="multipart",
        )
        batch_id = upload.data["id"]
        url = reverse("share_import_batch-preview", kwargs={"pk": batch_id})

        resp = api_client.post(url)
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["status"] == ShareImportBatch.STATUS_PREVIEW_READY
        assert resp.data["diff_report"]["totals"]["added"] == 1
        (added,) = resp.data["diff_report"]["added"]
        variation = world["variation"]
        assert added["variation_label"] == (
            f"{variation.share_type.name} - {variation.size}"
        )
        assert added["station_name"] == (
            world["station"].short_name or str(world["station"])
        )
        assert added["delivery_day_number"] == world["day"].day_number

    def test_preview_action_on_invalid_csv_returns_400(self, api_client, world):
        upload = api_client.post(
            self.UPLOAD_URL,
            {
                "file": _uploaded("bad.csv", _csv(["2026,15,STN-NOPE,WED,VEG-M,1"])),
                "year": 2026,
                "delivery_week": 15,
            },
            format="multipart",
        )
        batch_id = upload.data["id"]
        url = reverse("share_import_batch-preview", kwargs={"pk": batch_id})

        resp = api_client.post(url)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        # The batch stays at the top level so the UI can render the per-row
        # table, and the coded refusal sits beside it so the client can
        # translate the toast instead of showing a raw field value.
        assert resp.data["id"] == batch_id
        assert resp.data["validation_report"]
        assert resp.data["validation_errors"]["1"][0]["code"] == "unknown_code"
        assert resp.data["code"] == "share_import.validation_failed"
        assert resp.data["message"] and resp.data["message"] != resp.data["code"]

    # ---- apply ----------------------------------------------------------

    def test_full_round_trip_upload_preview_apply(self, api_client, world):
        upload = api_client.post(
            self.UPLOAD_URL,
            {
                "file": _uploaded("ok.csv", _csv(["2026,15,STN-1,WED,VEG-M,7"])),
                "year": 2026,
                "delivery_week": 15,
            },
            format="multipart",
        )
        batch_id = upload.data["id"]

        # preview
        api_client.post(reverse("share_import_batch-preview", kwargs={"pk": batch_id}))
        # apply
        resp = api_client.post(
            reverse("share_import_batch-apply", kwargs={"pk": batch_id})
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["status"] == ShareImportBatch.STATUS_APPLIED

        # The applied batch produced exactly one ExternalShareDemand row.
        assert ExternalShareDemand.objects.filter(
            year=2026,
            delivery_week=15,
            quantity=7,
            share_type_variation=world["variation"],
        ).exists()

    def test_apply_on_invalid_csv_returns_400(self, api_client, world):
        upload = api_client.post(
            self.UPLOAD_URL,
            {
                "file": _uploaded("bad.csv", _csv(["2026,15,STN-NOPE,WED,VEG-M,1"])),
                "year": 2026,
                "delivery_week": 15,
            },
            format="multipart",
        )
        batch_id = upload.data["id"]
        resp = api_client.post(
            reverse("share_import_batch-apply", kwargs={"pk": batch_id})
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "share_import.validation_failed"
        assert resp.data["message"] and resp.data["message"] != resp.data["code"]
        # ``detail`` and the nested batch keep the shape existing clients read.
        assert resp.data["detail"] == "Validation failed; cannot apply."
        assert resp.data["batch"]["id"] == batch_id
        assert resp.data["batch"]["validation_report"]
        assert resp.data["batch"]["validation_errors"]["1"][0]["code"] == (
            "unknown_code"
        )

    def test_a_low_level_apply_failure_keeps_its_text_off_the_wire(
        self, api_client, world, caplog
    ):
        upload = api_client.post(
            self.UPLOAD_URL,
            {
                "file": _uploaded("ok.csv", _csv(["2026,15,STN-1,WED,VEG-M,7"])),
                "year": 2026,
                "delivery_week": 15,
            },
            format="multipart",
        )
        batch_id = upload.data["id"]

        # apps.* loggers don't propagate, so caplog's root handler never sees
        # them; attach it to the viewset's logger directly.
        viewset_logger = logging.getLogger(
            "apps.commissioning.viewsets.imports_viewsets"
        )
        viewset_logger.addHandler(caplog.handler)
        try:
            with mock.patch.object(
                ShareImportService,
                "apply",
                side_effect=ValueError('invalid literal near "commissioning_secret"'),
            ):
                resp = api_client.post(
                    reverse("share_import_batch-apply", kwargs={"pk": batch_id})
                )
        finally:
            viewset_logger.removeHandler(caplog.handler)

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "share_import.apply_failed"
        assert resp.data["message"] == "The import could not be applied."
        assert "commissioning_secret" not in str(resp.data)
        assert "commissioning_secret" in caplog.text

    # ---- list / filter --------------------------------------------------

    def test_list_filters_by_year_and_week(self, api_client, world):
        # Two uploads for different weeks.
        api_client.post(
            self.UPLOAD_URL,
            {
                "file": _uploaded("w15.csv", _csv(["2026,15,STN-1,WED,VEG-M,1"])),
                "year": 2026,
                "delivery_week": 15,
            },
            format="multipart",
        )
        api_client.post(
            self.UPLOAD_URL,
            {
                "file": _uploaded("w16.csv", _csv(["2026,16,STN-1,WED,VEG-M,2"])),
                "year": 2026,
                "delivery_week": 16,
            },
            format="multipart",
        )

        resp = api_client.get(self.LIST_URL, {"year": 2026, "delivery_week": 16})
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 1
        assert resp.data[0]["delivery_week"] == 16

    def test_the_overview_lists_every_batch_without_its_reports(
        self, api_client, world
    ):
        uploads = [
            api_client.post(
                self.UPLOAD_URL,
                {
                    "file": _uploaded(
                        f"w{week}.csv", _csv([f"2026,{week},{station},WED,VEG-M,1"])
                    ),
                    "year": 2026,
                    "delivery_week": week,
                },
                format="multipart",
            )
            for week, station in ((15, "STN-1"), (16, "STN-NOPE"))
        ]

        with CaptureQueriesContext(connection) as queries:
            resp = api_client.get(reverse("share_import_batch-overview"))

        assert resp.status_code == status.HTTP_200_OK
        assert {row["id"] for row in resp.data} == {u.data["id"] for u in uploads}
        # The reports stay in the database too.
        assert not any("_report" in query["sql"] for query in queries)
        failed = next(row for row in resp.data if row["delivery_week"] == 16)
        assert failed["error_count"] == 1
        assert not {"validation_report", "validation_errors", "diff_report"} & set(
            failed
        )

    def test_the_overview_is_the_offices_only(self, member_user, tenant):
        client = APIClient()
        client.force_authenticate(user=member_user)

        resp = client.get(reverse("share_import_batch-overview"))

        assert resp.status_code == status.HTTP_403_FORBIDDEN


# ---------------------------------------------------------------------------
# ExternalShareDemandViewSet
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestExternalShareDemandViewSet:
    URL = reverse("external_share_demand-list")

    def test_list_empty(self, api_client, tenant):
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data == []

    def test_list_after_apply_shows_demand(self, api_client, world):
        upload = api_client.post(
            reverse("share_import_batch-upload"),
            {
                "file": _uploaded("ok.csv", _csv(["2026,15,STN-1,WED,VEG-M,3"])),
                "year": 2026,
                "delivery_week": 15,
            },
            format="multipart",
        )
        batch_id = upload.data["id"]
        api_client.post(reverse("share_import_batch-preview", kwargs={"pk": batch_id}))
        api_client.post(reverse("share_import_batch-apply", kwargs={"pk": batch_id}))

        resp = api_client.get(self.URL, {"year": 2026, "delivery_week": 15})
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 1
        assert resp.data[0]["quantity"] == 3


# ---------------------------------------------------------------------------
# ShareImportBatchViewSet — the stored status decides
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestShareImportBatchTerminalStatus:
    """Preview and apply re-validate the file first, and validating rewrites the
    batch's status. The stored status therefore has to be checked before that
    happens, or an applied batch is one POST away from overwriting the week."""

    UPLOAD_URL = reverse("share_import_batch-upload")

    def _upload(self, api_client, *, name: str, quantity: int) -> str:
        resp = api_client.post(
            self.UPLOAD_URL,
            {
                "file": _uploaded(name, _csv([f"2026,15,STN-1,WED,VEG-M,{quantity}"])),
                "year": 2026,
                "delivery_week": 15,
            },
            format="multipart",
        )
        assert resp.status_code == status.HTTP_201_CREATED, resp.data
        return resp.data["id"]

    @staticmethod
    def _preview(api_client, batch_id: str):
        return api_client.post(
            reverse("share_import_batch-preview", kwargs={"pk": batch_id})
        )

    @staticmethod
    def _apply(api_client, batch_id: str):
        return api_client.post(
            reverse("share_import_batch-apply", kwargs={"pk": batch_id})
        )

    def _preview_and_apply(self, api_client, batch_id: str):
        self._preview(api_client, batch_id)
        return self._apply(api_client, batch_id)

    def test_applying_the_same_batch_twice_is_refused(self, api_client, world):
        batch_id = self._upload(api_client, name="ok.csv", quantity=7)
        assert (
            self._preview_and_apply(api_client, batch_id).status_code
            == status.HTTP_200_OK
        )

        resp = self._apply(api_client, batch_id)

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "share_import.batch_in_terminal_status"
        assert resp.data["details"]["status"] == ShareImportBatch.STATUS_APPLIED
        # The week still holds exactly what the first apply wrote.
        demand = ExternalShareDemand.objects.get(
            year=2026, delivery_week=15, is_estimate=False
        )
        assert demand.quantity == 7

    def test_previewing_an_applied_batch_is_refused(self, api_client, world):
        batch_id = self._upload(api_client, name="ok.csv", quantity=7)
        self._preview_and_apply(api_client, batch_id)

        resp = self._preview(api_client, batch_id)

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["code"] == "share_import.batch_in_terminal_status"

    def test_reuploading_an_applied_file_is_refused(self, api_client, world):
        """Ingest is idempotent, so the same bytes hand back the stored batch.
        Returning that as a fresh upload would put a success in front of a
        preview and an apply that both refuse it, so the upload names the batch
        and its status instead."""
        batch_id = self._upload(api_client, name="ok.csv", quantity=7)
        self._preview_and_apply(api_client, batch_id)

        resp = api_client.post(
            self.UPLOAD_URL,
            {
                "file": _uploaded("ok.csv", _csv(["2026,15,STN-1,WED,VEG-M,7"])),
                "year": 2026,
                "delivery_week": 15,
            },
            format="multipart",
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "share_import.file_already_used"
        assert resp.data["details"] == {
            "batch_id": batch_id,
            "status": ShareImportBatch.STATUS_APPLIED,
        }
        stored = ShareImportBatch.objects.get(pk=batch_id)
        assert stored.status == ShareImportBatch.STATUS_APPLIED
        assert ShareImportBatch.objects.count() == 1

    def test_a_changed_file_for_the_same_week_still_uploads(self, api_client, world):
        """The way back after a wrong apply: a file whose bytes differ is a new
        batch, validated and appliable, and its apply supersedes the old one."""
        first_id = self._upload(api_client, name="ok.csv", quantity=7)
        self._preview_and_apply(api_client, first_id)

        second_id = self._upload(api_client, name="fix.csv", quantity=9)

        assert second_id != first_id
        assert (
            ShareImportBatch.objects.get(pk=second_id).status
            == ShareImportBatch.STATUS_VALIDATED
        )
        assert (
            self._preview_and_apply(api_client, second_id).status_code
            == status.HTTP_200_OK
        )
        assert (
            ExternalShareDemand.objects.get(
                year=2026, delivery_week=15, is_estimate=False
            ).quantity
            == 9
        )

    def test_the_file_of_a_superseded_batch_uploads_and_applies_again(
        self, api_client, world
    ):
        """Undoing a correction: the first file comes back as a new batch."""
        first_id = self._upload(api_client, name="first.csv", quantity=7)
        self._preview_and_apply(api_client, first_id)
        second_id = self._upload(api_client, name="second.csv", quantity=12)
        self._preview_and_apply(api_client, second_id)

        again_id = self._upload(api_client, name="first.csv", quantity=7)

        assert again_id not in {first_id, second_id}
        assert (
            self._preview_and_apply(api_client, again_id).status_code
            == status.HTTP_200_OK
        )
        demand = ExternalShareDemand.objects.get(
            year=2026, delivery_week=15, is_estimate=False
        )
        assert demand.quantity == 7

    def test_a_superseded_batch_cannot_be_reapplied(self, api_client, world):
        first_id = self._upload(api_client, name="first.csv", quantity=7)
        self._preview_and_apply(api_client, first_id)
        second_id = self._upload(api_client, name="second.csv", quantity=12)
        assert (
            self._preview_and_apply(api_client, second_id).status_code
            == status.HTTP_200_OK
        )

        resp = self._apply(api_client, first_id)

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data["details"]["status"] == ShareImportBatch.STATUS_SUPERSEDED
        demand = ExternalShareDemand.objects.get(
            year=2026, delivery_week=15, is_estimate=False
        )
        assert demand.quantity == 12


@pytest.mark.django_db
def test_validation_failed_400s_compose_published_components():
    """The documented 400 bodies reference the batch component, never copy it.

    Copying ``ShareImportBatchSerializer``'s field instances into a second
    component re-declares its ``status`` choice set, which costs the published
    ``ShareImportBatchStatusEnum`` its name, and rebinds ``file_url`` and the
    two user FKs onto a serializer that has neither the method nor the model
    behind them.
    """
    from drf_spectacular.generators import SchemaGenerator

    schema = SchemaGenerator().get_schema(request=None, public=True)
    components = schema["components"]["schemas"]
    paths = schema["paths"]

    preview_400 = paths["/api/commissioning/share_import_batches/{id}/preview/"][
        "post"
    ]["responses"]["400"]["content"]["application/json"]["schema"]
    assert preview_400 == {
        "allOf": [
            {"$ref": "#/components/schemas/ShareImportBatch"},
            {"$ref": "#/components/schemas/ErrorResponse"},
        ]
    }

    apply_400 = paths["/api/commissioning/share_import_batches/{id}/apply/"]["post"][
        "responses"
    ]["400"]["content"]["application/json"]["schema"]
    apply_component = components[apply_400["$ref"].rsplit("/", 1)[-1]]
    assert "code" in apply_component["properties"]
    assert "message" in apply_component["properties"]
    assert "#/components/schemas/ShareImportBatch" in str(
        apply_component["properties"]["batch"]
    )

    # The batch's status enum keeps its published name. A second component
    # carrying the same choice set forces a hash-suffixed fallback
    # (``StatusE19Enum``) and deletes this one, renaming a published type.
    assert "ShareImportBatchStatusEnum" in components
    assert not [
        name
        for name in components
        if name.startswith("Status") and name.endswith("Enum")
    ]
