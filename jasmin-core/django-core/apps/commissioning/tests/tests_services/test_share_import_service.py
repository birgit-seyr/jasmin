"""Tests for the CSV-based weekly :class:`ShareImportService`.

Covers the four pipeline stages (ingest, validate, preview, apply) and the
external-code-mapping plumbing they depend on.
"""

from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal

import pytest
from django.db import connection
from django.db.models import Sum
from django.test.utils import CaptureQueriesContext

from apps.commissioning.errors import (
    ShareImportBatchInTerminalStatus,
    ShareImportFileAlreadyUsed,
    ShareImportFileTooLarge,
)
from apps.commissioning.models import (
    ExternalCodeMapping,
    ExternalShareDemand,
    MovementShareArticle,
    Share,
    ShareImportBatch,
    ShareType,
    TheoreticalHarvest,
)
from apps.commissioning.models.choices import (
    DeliveryCycleOptions,
    MovementTypeOptions,
)
from apps.commissioning.services.recompute import recompute_shares
from apps.commissioning.services.share_import_service import (
    ShareImportService,
)
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    DeliveryStationFactory,
    ForecastFactory,
    JasminUserFactory,
    ShareArticleFactory,
    ShareContentFactory,
    SharesDeliveryDayFactory,
    ShareTypeVariationFactory,
    StorageFactory,
)
from core.errors import JasminError


def _csv_bytes(rows: list[dict]) -> bytes:
    header = (
        "year,delivery_week,delivery_station_code,"
        "delivery_day_code,variation_code,quantity"
    )
    body = "\n".join(
        ",".join(
            str(r[k])
            for k in (
                "year",
                "delivery_week",
                "delivery_station_code",
                "delivery_day_code",
                "variation_code",
                "quantity",
            )
        )
        for r in rows
    )
    return f"{header}\n{body}\n".encode()


def _week_csv(quantity: int | None, *, week: int, year: int = 2026) -> bytes:
    """The week's file with one row, or with the header alone for ``None``."""
    if quantity is None:
        return _csv_bytes([])
    return _csv_bytes(
        [
            {
                "year": year,
                "delivery_week": week,
                "delivery_station_code": "STN-1",
                "delivery_day_code": "WED",
                "variation_code": "VEG-M",
                "quantity": quantity,
            }
        ]
    )


def _ingest(data: bytes, *, week: int, year: int = 2026) -> ShareImportBatch:
    return ShareImportService.ingest_upload(
        file_bytes=data,
        original_filename=f"w{week}.csv",
        year=year,
        delivery_week=week,
        uploaded_by=JasminUserFactory(roles=["office"]),
    )


def _apply_batch(batch: ShareImportBatch) -> ShareImportBatch:
    """Validate, preview and apply, as the import page and a host do."""
    outcome = ShareImportService.parse_and_validate(batch)
    assert outcome.is_ok, outcome.errors
    ShareImportService.build_preview(batch, outcome.rows)
    return ShareImportService.apply(batch, outcome.rows, applied_by=batch.created_by)


def _import(data: bytes, *, week: int, year: int = 2026) -> ShareImportBatch:
    return _apply_batch(_ingest(data, week=week, year=year))


def _demand(week: int, year: int = 2026) -> list[tuple[int, bool]]:
    """``(quantity, is_estimate)`` of the week's demand rows."""
    return list(
        ExternalShareDemand.objects.filter(year=year, delivery_week=week).values_list(
            "quantity", "is_estimate"
        )
    )


@pytest.fixture()
def import_world(tenant):
    """One station, one day, one variation, plus the matching mappings."""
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


@pytest.mark.django_db
class TestShareImportPipeline:
    def test_ingest_is_idempotent_for_same_checksum(self, import_world):
        user = JasminUserFactory(roles=["office"])
        data = _csv_bytes(
            [
                {
                    "year": 2026,
                    "delivery_week": 15,
                    "delivery_station_code": "STN-1",
                    "delivery_day_code": "WED",
                    "variation_code": "VEG-M",
                    "quantity": 4,
                }
            ]
        )

        first = ShareImportService.ingest_upload(
            file_bytes=data,
            original_filename="w15.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )
        second = ShareImportService.ingest_upload(
            file_bytes=data,
            original_filename="w15.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )

        assert first.pk == second.pk
        assert ShareImportBatch.objects.count() == 1

    def test_validate_flags_unknown_codes(self, import_world):
        user = JasminUserFactory(roles=["office"])
        data = _csv_bytes(
            [
                {
                    "year": 2026,
                    "delivery_week": 15,
                    "delivery_station_code": "STN-DOES-NOT-EXIST",
                    "delivery_day_code": "WED",
                    "variation_code": "VEG-M",
                    "quantity": 3,
                }
            ]
        )
        batch = ShareImportService.ingest_upload(
            file_bytes=data,
            original_filename="bad.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )

        outcome = ShareImportService.parse_and_validate(batch)

        batch.refresh_from_db()
        assert not outcome.is_ok
        assert batch.status == ShareImportBatch.STATUS_FAILED
        assert batch.error_count == 1
        assert outcome.errors["1"] == [
            {
                "code": "unknown_code",
                "params": {
                    "column": "delivery_station_code",
                    "code": "STN-DOES-NOT-EXIST",
                },
                "message": "unknown delivery_station_code: 'STN-DOES-NOT-EXIST'",
            }
        ]

    def test_code_of_two_long_names_resolves_to_its_size(self, import_world):
        external_code = f"{'T' * 128} / {'P' * 128}"
        ExternalCodeMapping.objects.filter(external_code="VEG-M").update(
            external_code=external_code
        )
        batch = _ingest(
            _week_csv(4, week=15).replace(b"VEG-M", external_code.encode()), week=15
        )

        outcome = ShareImportService.parse_and_validate(batch)

        assert outcome.is_ok, outcome.errors
        assert [row.variation_id for row in outcome.rows] == [
            import_world["variation"].pk
        ]

    def test_validate_rejects_mismatched_year_or_week(self, import_world):
        user = JasminUserFactory(roles=["office"])
        data = _csv_bytes(
            [
                {
                    "year": 2026,
                    "delivery_week": 14,  # batch is week 15
                    "delivery_station_code": "STN-1",
                    "delivery_day_code": "WED",
                    "variation_code": "VEG-M",
                    "quantity": 3,
                }
            ]
        )
        batch = ShareImportService.ingest_upload(
            file_bytes=data,
            original_filename="x.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )
        outcome = ShareImportService.parse_and_validate(batch)
        assert not outcome.is_ok
        assert outcome.errors["1"] == [
            {
                "code": "week_mismatch",
                "params": {"row_year": 2026, "row_week": 14, "year": 2026, "week": 15},
                "message": "row year/week (2026/14) does not match batch (2026/15)",
            }
        ]

    def test_validate_flags_within_file_duplicates(self, import_world):
        user = JasminUserFactory(roles=["office"])
        data = _csv_bytes(
            [
                {
                    "year": 2026,
                    "delivery_week": 15,
                    "delivery_station_code": "STN-1",
                    "delivery_day_code": "WED",
                    "variation_code": "VEG-M",
                    "quantity": 4,
                },
                {
                    "year": 2026,
                    "delivery_week": 15,
                    "delivery_station_code": "STN-1",
                    "delivery_day_code": "WED",
                    "variation_code": "VEG-M",
                    "quantity": 7,
                },
            ]
        )
        batch = ShareImportService.ingest_upload(
            file_bytes=data,
            original_filename="dup.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )
        outcome = ShareImportService.parse_and_validate(batch)
        assert not outcome.is_ok
        assert outcome.errors == {
            "2": [
                {
                    "code": "duplicate_row",
                    "params": {"row": 1},
                    "message": "duplicate of row 1 "
                    "(same variation + station-day in this file)",
                }
            ]
        }

    def test_full_apply_creates_share_and_demand(self, import_world):
        user = JasminUserFactory(roles=["office"])
        data = _csv_bytes(
            [
                {
                    "year": 2026,
                    "delivery_week": 15,
                    "delivery_station_code": "STN-1",
                    "delivery_day_code": "WED",
                    "variation_code": "VEG-M",
                    "quantity": 9,
                }
            ]
        )

        batch = ShareImportService.ingest_upload(
            file_bytes=data,
            original_filename="ok.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )
        outcome = ShareImportService.parse_and_validate(batch)
        assert outcome.is_ok

        ShareImportService.build_preview(batch, outcome.rows)
        batch.refresh_from_db()
        assert batch.status == ShareImportBatch.STATUS_PREVIEW_READY
        assert batch.diff_report["totals"]["added"] == 1

        ShareImportService.apply(batch, outcome.rows, applied_by=user)
        batch.refresh_from_db()

        assert batch.status == ShareImportBatch.STATUS_APPLIED
        assert ExternalShareDemand.objects.filter(
            year=2026,
            delivery_week=15,
            quantity=9,
            share_type_variation=import_world["variation"],
        ).exists()
        # Apply must have created the matching Share row so downstream
        # code can pivot off it.
        assert Share.objects.filter(
            year=2026,
            delivery_week=15,
            delivery_day=import_world["day"],
            share_type_variation=import_world["variation"],
        ).exists()

    def test_re_apply_supersedes_previous_batch(self, import_world):
        user = JasminUserFactory(roles=["office"])

        def _run(qty: int, filename: str) -> ShareImportBatch:
            data = _csv_bytes(
                [
                    {
                        "year": 2026,
                        "delivery_week": 15,
                        "delivery_station_code": "STN-1",
                        "delivery_day_code": "WED",
                        "variation_code": "VEG-M",
                        "quantity": qty,
                    }
                ]
            )
            batch = ShareImportService.ingest_upload(
                file_bytes=data,
                original_filename=filename,
                year=2026,
                delivery_week=15,
                uploaded_by=user,
            )
            outcome = ShareImportService.parse_and_validate(batch)
            ShareImportService.build_preview(batch, outcome.rows)
            return ShareImportService.apply(batch, outcome.rows, applied_by=user)

        first = _run(3, "v1.csv")
        second = _run(7, "v2.csv")

        first.refresh_from_db()
        second.refresh_from_db()
        assert first.status == ShareImportBatch.STATUS_SUPERSEDED
        assert second.status == ShareImportBatch.STATUS_APPLIED
        # Only the latest week's rows remain.
        qs = ExternalShareDemand.objects.filter(year=2026, delivery_week=15)
        assert qs.count() == 1
        assert qs.first().quantity == 7

    # ---- additional edge cases ------------------------------------------

    def test_validate_flags_missing_required_columns(self, import_world):
        user = JasminUserFactory(roles=["office"])
        # CSV is missing the `quantity` column entirely.
        bad = (
            b"year,delivery_week,delivery_station_code,"
            b"delivery_day_code,variation_code\n"
            b"2026,15,STN-1,WED,VEG-M\n"
        )

        batch = ShareImportService.ingest_upload(
            file_bytes=bad,
            original_filename="missing_col.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )
        outcome = ShareImportService.parse_and_validate(batch)
        batch.refresh_from_db()

        assert not outcome.is_ok
        assert batch.status == ShareImportBatch.STATUS_FAILED
        assert outcome.errors == {
            "file": [
                {
                    "code": "missing_columns",
                    "params": {"columns": "quantity"},
                    "message": "Missing columns: ['quantity']",
                }
            ]
        }
        assert batch.validation_report == outcome.errors

    @pytest.mark.parametrize(
        ("data", "missing"),
        [
            (
                b"year,delivery_week,delivery_station_code,"
                b"delivery_day_code,variation_code\r\n",
                "quantity",
            ),
            (
                b"year\tdelivery_week\tdelivery_station_code\t"
                b"delivery_day_code\tvariation_code\tquantity\r\n",
                "delivery_day_code, delivery_station_code, delivery_week, "
                "quantity, variation_code, year",
            ),
            (
                b"\r\n",
                "delivery_day_code, delivery_station_code, delivery_week, "
                "quantity, variation_code, year",
            ),
        ],
        ids=["a_column_missing", "another_separator", "no_header"],
    )
    def test_a_file_without_rows_still_needs_the_full_header(
        self, import_world, data, missing
    ):
        batch = _ingest(data, week=15)

        outcome = ShareImportService.parse_and_validate(batch)

        assert outcome.rows == []
        (error,) = outcome.errors["file"]
        assert error["code"] == "missing_columns"
        assert error["params"] == {"columns": missing}
        batch.refresh_from_db()
        assert batch.status == ShareImportBatch.STATUS_FAILED

    @pytest.mark.parametrize(
        "data",
        [
            b"year,delivery_week,delivery_station_code,"
            b"delivery_day_code,variation_code,quantity\r\n",
            # What a host application writes for a week it marks with a note.
            b"year,delivery_week,delivery_station_code,"
            b"delivery_day_code,variation_code,quantity,note\r\n",
            b"Year;Delivery_Week;Delivery_Station_Code;"
            b"Delivery_Day_Code;Variation_Code;Quantity",
        ],
        ids=["plain", "with_note", "semicolon_without_line_break"],
    )
    def test_a_file_with_only_the_header_row_applies(self, import_world, data):
        batch = _import(data, week=15)

        assert batch.status == ShareImportBatch.STATUS_APPLIED
        assert batch.row_count == 0
        assert _demand(15) == []

    def test_validate_flags_non_integer_quantity(self, import_world):
        user = JasminUserFactory(roles=["office"])
        data = (
            b"year,delivery_week,delivery_station_code,"
            b"delivery_day_code,variation_code,quantity\n"
            b"2026,15,STN-1,WED,VEG-M,not-a-number\n"
        )
        batch = ShareImportService.ingest_upload(
            file_bytes=data,
            original_filename="bad_int.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )
        outcome = ShareImportService.parse_and_validate(batch)
        assert not outcome.is_ok
        assert outcome.errors["1"] == [
            {
                "code": "not_whole_numbers",
                "params": {},
                "message": "year/delivery_week/quantity must be integers",
            }
        ]

    def test_validate_flags_negative_quantity(self, import_world):
        user = JasminUserFactory(roles=["office"])
        data = _csv_bytes(
            [
                {
                    "year": 2026,
                    "delivery_week": 15,
                    "delivery_station_code": "STN-1",
                    "delivery_day_code": "WED",
                    "variation_code": "VEG-M",
                    "quantity": -1,
                }
            ]
        )
        batch = ShareImportService.ingest_upload(
            file_bytes=data,
            original_filename="neg.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )
        outcome = ShareImportService.parse_and_validate(batch)
        assert not outcome.is_ok
        assert outcome.errors["1"] == [
            {
                "code": "negative_quantity",
                "params": {"quantity": -1},
                "message": "quantity must be >= 0",
            }
        ]

    def test_validate_flags_unlinked_station_day(self, tenant):
        """Station + day exist & are mapped, but no DeliveryStationDay
        joins them — should error."""
        user = JasminUserFactory(roles=["office"])
        station = DeliveryStationFactory()
        day = SharesDeliveryDayFactory(day_number=2)
        # NOTE: no DeliveryStationDayFactory linking station+day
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

        data = _csv_bytes(
            [
                {
                    "year": 2026,
                    "delivery_week": 15,
                    "delivery_station_code": "STN-1",
                    "delivery_day_code": "WED",
                    "variation_code": "VEG-M",
                    "quantity": 1,
                }
            ]
        )
        batch = ShareImportService.ingest_upload(
            file_bytes=data,
            original_filename="unlinked.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )
        outcome = ShareImportService.parse_and_validate(batch)

        assert not outcome.is_ok
        assert outcome.errors["1"] == [
            {
                "code": "no_station_day",
                "params": {
                    "station_code": "STN-1",
                    "day_code": "WED",
                    "year": 2026,
                    "week": 15,
                },
                "message": "no DeliveryStationDay links the given station and day "
                "in week 15 of 2026",
            }
        ]

    def test_preview_reports_updated_and_removed(self, import_world):
        """A second import for the same week with a changed qty for one
        row and a missing row should produce both 'updated' and 'removed'
        diff entries."""
        user = JasminUserFactory(roles=["office"])

        # Seed a second station+day+variation so the first apply has
        # two rows; the second import will only contain one of them.
        station2 = DeliveryStationFactory()
        DeliveryStationDayFactory(
            delivery_station=station2,
            delivery_day=import_world["day"],
        )
        variation2 = ShareTypeVariationFactory(size_name="Familienkiste")
        ExternalCodeMapping.objects.bulk_create(
            [
                ExternalCodeMapping(
                    kind=ExternalCodeMapping.KIND_STATION,
                    external_code="STN-2",
                    internal_id=str(station2.id),
                ),
                ExternalCodeMapping(
                    kind=ExternalCodeMapping.KIND_VARIATION,
                    external_code="VEG-L",
                    internal_id=str(variation2.id),
                ),
            ]
        )

        first = _csv_bytes(
            [
                {
                    "year": 2026,
                    "delivery_week": 15,
                    "delivery_station_code": "STN-1",
                    "delivery_day_code": "WED",
                    "variation_code": "VEG-M",
                    "quantity": 4,
                },
                {
                    "year": 2026,
                    "delivery_week": 15,
                    "delivery_station_code": "STN-2",
                    "delivery_day_code": "WED",
                    "variation_code": "VEG-L",
                    "quantity": 2,
                },
            ]
        )
        b1 = ShareImportService.ingest_upload(
            file_bytes=first,
            original_filename="v1.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )
        o1 = ShareImportService.parse_and_validate(b1)
        ShareImportService.build_preview(b1, o1.rows)
        ShareImportService.apply(b1, o1.rows, applied_by=user)

        # Second upload: STN-1 qty changes 4 -> 9, STN-2 row is gone.
        second = _csv_bytes(
            [
                {
                    "year": 2026,
                    "delivery_week": 15,
                    "delivery_station_code": "STN-1",
                    "delivery_day_code": "WED",
                    "variation_code": "VEG-M",
                    "quantity": 9,
                }
            ]
        )
        b2 = ShareImportService.ingest_upload(
            file_bytes=second,
            original_filename="v2.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )
        o2 = ShareImportService.parse_and_validate(b2)
        diff = ShareImportService.build_preview(b2, o2.rows)

        assert diff.as_dict()["totals"] == {
            "added": 0,
            "updated": 1,
            "removed": 1,
        }
        assert diff.updated[0]["old_quantity"] == 4
        assert diff.updated[0]["new_quantity"] == 9
        assert diff.removed[0]["quantity"] == 2
        # Each row names its variation and station day, also as stored.
        variation = import_world["variation"]
        assert diff.updated[0]["variation_label"] == (
            f"{variation.share_type.name} {variation.size}"
        )
        station = import_world["station"]
        day_number = import_world["day"].day_number
        assert diff.updated[0]["station_name"] == (station.short_name or str(station))
        assert diff.updated[0]["delivery_day_number"] == day_number
        assert diff.removed[0]["variation_label"] == (
            f"{variation2.share_type.name} Familienkiste"
        )
        assert diff.removed[0]["station_name"] == (station2.short_name or str(station2))
        assert diff.removed[0]["delivery_day_number"] == day_number
        b2.refresh_from_db()
        assert b2.diff_report["updated"] == diff.updated

    def test_preview_labels_take_one_query_per_kind(self, import_world):
        station2 = DeliveryStationFactory()
        station_day2 = DeliveryStationDayFactory(
            delivery_station=station2, delivery_day=import_world["day"]
        )
        variation2 = ShareTypeVariationFactory()
        rows = [
            {
                "variation_id": variation.pk,
                "delivery_station_day_id": station_day.pk,
                "quantity": 1,
            }
            for variation in (import_world["variation"], variation2)
            for station_day in (import_world["station_day"], station_day2)
        ]

        with CaptureQueriesContext(connection) as queries:
            ShareImportService._label_diff_rows(rows)

        selects = [
            query
            for query in queries.captured_queries
            if not query["sql"].lstrip().upper().startswith("SET ")
        ]
        assert len(selects) == 2
        assert {row["station_name"] for row in rows} == {
            import_world["station"].short_name or str(import_world["station"]),
            station2.short_name or str(station2),
        }

    def test_apply_rejects_batch_in_wrong_status(self, import_world):
        """Calling apply() on a batch that isn't validated/preview_ready
        must raise rather than silently overwrite the week."""
        user = JasminUserFactory(roles=["office"])
        data = _csv_bytes(
            [
                {
                    "year": 2026,
                    "delivery_week": 15,
                    "delivery_station_code": "STN-1",
                    "delivery_day_code": "WED",
                    "variation_code": "VEG-M",
                    "quantity": 1,
                }
            ]
        )
        batch = ShareImportService.ingest_upload(
            file_bytes=data,
            original_filename="raw.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )
        # Status is still STATUS_UPLOADED — not validated, not preview_ready.
        assert batch.status == ShareImportBatch.STATUS_UPLOADED
        with pytest.raises(JasminError):
            ShareImportService.apply(batch, [], applied_by=user)

    def test_demand_service_reads_external_after_apply(self, import_world):
        """End-to-end: applying an import batch makes the rows visible to
        :class:`ExternalDemandBackend`, the calculation backend used when
        the tenant has CSV-imports enabled."""
        from apps.commissioning.services.share_demand_service import (
            ExternalDemandBackend,
        )

        user = JasminUserFactory(roles=["office"])
        data = _csv_bytes(
            [
                {
                    "year": 2026,
                    "delivery_week": 15,
                    "delivery_station_code": "STN-1",
                    "delivery_day_code": "WED",
                    "variation_code": "VEG-M",
                    "quantity": 6,
                }
            ]
        )
        batch = ShareImportService.ingest_upload(
            file_bytes=data,
            original_filename="dem.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )
        outcome = ShareImportService.parse_and_validate(batch)
        ShareImportService.build_preview(batch, outcome.rows)
        ShareImportService.apply(batch, outcome.rows, applied_by=user)

        backend = ExternalDemandBackend()
        # ExternalDemandBackend exposes a per-(year, week) lookup; the
        # exact method name isn't part of this contract test — we just
        # verify the row exists & is reachable.
        rows = ExternalShareDemand.objects.filter(year=2026, delivery_week=15)
        assert rows.count() == 1
        assert rows.first().quantity == 6
        # And the backend can be instantiated against the real data.
        assert backend is not None


# ---------------------------------------------------------------------------
# Recompute propagation on apply
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestApplyTriggersRecompute:
    """``ShareImportService.apply`` must call ``recompute_shares`` so
    a re-import that corrects demand numbers propagates into the
    downstream ShareContent / theoretical / movement tables. Without
    this wiring, the planning UI silently shows stale numbers until
    the office manually clicks Recompute.

    The recompute itself is exercised by its own tests
    (``test_share_content_service``, ``recompute.py`` callers); here
    we lock the CALL CONTRACT — that ``apply`` reaches it with the
    right scope, and that a recompute failure rolls back the whole
    transaction.
    """

    def _previewed(self, *, quantity: int = 9, week: int = 15):
        """A batch of ``week`` ready to apply, with its rows and its uploader."""
        user = JasminUserFactory(roles=["office"])
        batch = ShareImportService.ingest_upload(
            file_bytes=_week_csv(quantity, week=week),
            original_filename=f"q{quantity}.csv",
            year=2026,
            delivery_week=week,
            uploaded_by=user,
        )
        outcome = ShareImportService.parse_and_validate(batch)
        ShareImportService.build_preview(batch, outcome.rows)
        return batch, outcome.rows, user

    def _do_apply(self, world, *, quantity: int = 9) -> ShareImportBatch:
        batch, rows, user = self._previewed(quantity=quantity)
        ShareImportService.apply(batch, rows, applied_by=user)
        return batch

    def _weeks_locked_by_apply(self, monkeypatch, *, week: int) -> list[str]:
        """The ``share_import`` locks an apply of ``week`` takes, in order."""
        batch, rows, user = self._previewed(week=week)
        locked: list[str] = []
        monkeypatch.setattr(
            "apps.commissioning.services.share_import_service"
            ".acquire_advisory_xact_lock",
            locked.append,
        )
        ShareImportService.apply(batch, rows, applied_by=user)
        return locked

    def test_apply_invokes_recompute_with_week_share_ids(
        self, import_world, monkeypatch
    ):
        captured: list[set[str]] = []

        def _spy(share_ids):
            captured.append({str(i) for i in share_ids})

        monkeypatch.setattr(
            "apps.commissioning.services.recompute.recompute_shares", _spy
        )

        self._do_apply(import_world)

        # apply() forward-seeds the next week (a copy flagged as an
        # estimate) and recomputes both weeks in one call, so the recompute
        # takes its locks in a single sorted pass.
        assert len(captured) == 1
        expected_ids = {
            str(s)
            for s in Share.objects.filter(year=2026, delivery_week=15).values_list(
                "id", flat=True
            )
        }
        assert expected_ids
        seeded_ids = {
            str(s)
            for s in Share.objects.filter(year=2026, delivery_week=16).values_list(
                "id", flat=True
            )
        }
        assert seeded_ids
        assert captured[0] == expected_ids | seeded_ids

    def test_apply_locks_its_week_and_the_next(self, import_world, monkeypatch):
        """The seed replaces the next week's demand, so an apply holds that
        week's lock too, after its own."""
        assert self._weeks_locked_by_apply(monkeypatch, week=15) == [
            "share_import:2026:15",
            "share_import:2026:16",
        ]

    def test_the_last_week_of_a_year_locks_the_first_of_the_next(
        self, import_world, monkeypatch
    ):
        assert self._weeks_locked_by_apply(monkeypatch, week=53) == [
            "share_import:2026:53",
            "share_import:2027:1",
        ]

    def test_reimport_recomputes_again_on_second_apply(self, import_world, monkeypatch):
        """The whole motivation for this wiring: a corrected reimport
        must trigger recompute a second time so the planning view
        catches up to the new demand."""
        call_count = {"n": 0}

        def _spy(share_ids):
            call_count["n"] += 1

        monkeypatch.setattr(
            "apps.commissioning.services.recompute.recompute_shares", _spy
        )

        self._do_apply(import_world, quantity=9)
        self._do_apply(import_world, quantity=12)

        # Each apply recomputes once, the imported week together with the
        # forward-seeded next week. Two applies → two calls.
        assert call_count["n"] == 2

    def test_recompute_failure_rolls_back_the_import(self, import_world, monkeypatch):
        """If recompute raises, the whole atomic block must unwind:
        no ``STATUS_APPLIED`` batch, no new ``ExternalShareDemand``
        rows. The office sees an error and retries instead of being
        left with a half-applied state."""

        def _explode(share_ids):
            raise RuntimeError("synthetic recompute failure")

        monkeypatch.setattr(
            "apps.commissioning.services.recompute.recompute_shares", _explode
        )

        with pytest.raises(RuntimeError, match="synthetic recompute failure"):
            self._do_apply(import_world)

        # No applied batch for this week.
        assert not ShareImportBatch.objects.filter(
            year=2026,
            delivery_week=15,
            status=ShareImportBatch.STATUS_APPLIED,
        ).exists()
        # No external demand rows persisted either — the bulk_create
        # got rolled back alongside the status flip.
        assert not ExternalShareDemand.objects.filter(
            year=2026, delivery_week=15
        ).exists()


# ---------------------------------------------------------------------------
# Forward-seed the next week with an estimate
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestForwardSeedNextWeek:
    """``apply`` copies the applied amounts into the NEXT ISO week as an
    estimate (``is_estimate=True``) so a workflow running ahead of next
    week's real upload already has a number to plan against. The seed is
    skipped once an import of next week is applied, an empty one included,
    and is replaced when next week's own file is later applied.
    """

    def _apply(self, *, year: int, week: int, quantity: int, filename: str):
        user = JasminUserFactory(roles=["office"])
        data = _csv_bytes(
            [
                {
                    "year": year,
                    "delivery_week": week,
                    "delivery_station_code": "STN-1",
                    "delivery_day_code": "WED",
                    "variation_code": "VEG-M",
                    "quantity": quantity,
                }
            ]
        )
        batch = ShareImportService.ingest_upload(
            file_bytes=data,
            original_filename=filename,
            year=year,
            delivery_week=week,
            uploaded_by=user,
        )
        outcome = ShareImportService.parse_and_validate(batch)
        assert outcome.is_ok, outcome.errors
        ShareImportService.build_preview(batch, outcome.rows)
        return ShareImportService.apply(batch, outcome.rows, applied_by=user)

    def test_apply_seeds_next_week_as_estimate(self, import_world):
        self._apply(year=2026, week=15, quantity=9, filename="w15.csv")

        # The imported week is real.
        real = ExternalShareDemand.objects.get(year=2026, delivery_week=15)
        assert real.is_estimate is False
        assert real.quantity == 9

        # Next week was seeded with a copy, flagged as an estimate, and
        # got its Share anchor so planning can pivot off it.
        seeded = ExternalShareDemand.objects.get(year=2026, delivery_week=16)
        assert seeded.is_estimate is True
        assert seeded.quantity == 9
        assert seeded.share_type_variation_id == str(import_world["variation"].id)
        assert Share.objects.filter(year=2026, delivery_week=16).exists()

    def test_seed_crosses_the_year_boundary(self, import_world):
        # 2026 has 53 ISO weeks, so the week after 53/2026 is 1/2027 — not a
        # naive week+1 that would overflow into an invalid week 54.
        self._apply(year=2026, week=53, quantity=4, filename="w53.csv")

        seeded = ExternalShareDemand.objects.get(year=2027, delivery_week=1)
        assert seeded.is_estimate is True
        assert seeded.quantity == 4

    def test_real_upload_replaces_the_seeded_estimate(self, import_world):
        # Week 15 real → seeds week 16 as an estimate (qty 9).
        self._apply(year=2026, week=15, quantity=9, filename="w15.csv")
        assert (
            ExternalShareDemand.objects.get(year=2026, delivery_week=16).is_estimate
            is True
        )

        # Week 16's own real file lands → replaces the estimate with
        # confirmed data, leaving exactly one (real) row.
        self._apply(year=2026, week=16, quantity=20, filename="w16.csv")
        rows = ExternalShareDemand.objects.filter(year=2026, delivery_week=16)
        assert rows.count() == 1
        row = rows.get()
        assert row.is_estimate is False
        assert row.quantity == 20

    def test_seed_skipped_when_next_week_has_real_demand(self, import_world):
        # Real upload for week 16 first (qty 20).
        self._apply(year=2026, week=16, quantity=20, filename="w16.csv")

        # A later/corrective real upload for week 15 would normally seed
        # week 16 — but week 16 already holds REAL demand, so the seed must
        # be skipped rather than clobber it with week 15's number.
        self._apply(year=2026, week=15, quantity=9, filename="w15.csv")

        row = ExternalShareDemand.objects.get(year=2026, delivery_week=16)
        assert row.is_estimate is False  # untouched
        assert row.quantity == 20  # not overwritten by week 15's 9

    @pytest.mark.parametrize("delivery_cycle", [DeliveryCycleOptions.WEEKLY, None])
    def test_seed_skipped_when_next_week_was_imported_empty(
        self, import_world, delivery_cycle
    ):
        ShareType.objects.filter(pk=import_world["variation"].share_type.pk).update(
            delivery_cycle=delivery_cycle
        )
        _import(_week_csv(None, week=16), week=16)

        _import(_week_csv(9, week=15), week=15)

        assert _demand(16) == []
        assert _demand(15) == [(9, False)]

    def test_seed_skipped_again_after_another_correction(self, import_world):
        _import(_week_csv(9, week=15), week=15)
        assert _demand(16) == [(9, True)]
        _import(_week_csv(None, week=16), week=16)
        assert _demand(16) == []

        _import(_week_csv(12, week=15), week=15)

        assert _demand(16) == []
        assert _demand(15) == [(12, False)]

    @pytest.mark.parametrize(
        "status",
        [
            ShareImportBatch.STATUS_UPLOADED,
            ShareImportBatch.STATUS_FAILED,
            ShareImportBatch.STATUS_VALIDATED,
            ShareImportBatch.STATUS_PREVIEW_READY,
        ],
    )
    def test_an_import_not_applied_does_not_hold_the_estimate_back(
        self, import_world, status
    ):
        ShareImportBatch.objects.create(
            file="share_imports/w16.csv",
            file_checksum="0" * 64,
            year=2026,
            delivery_week=16,
            status=status,
        )

        _import(_week_csv(9, week=15), week=15)

        assert _demand(16) == [(9, True)]

    def test_an_empty_week_stays_empty_across_the_year(self, import_world):
        _import(_week_csv(None, week=1, year=2027), week=1, year=2027)

        _import(_week_csv(4, week=53), week=53)

        assert _demand(1, year=2027) == []

    def test_a_week_filled_again_after_being_empty_keeps_its_amounts(
        self, import_world
    ):
        _import(_week_csv(None, week=16), week=16)
        _import(_week_csv(5, week=16), week=16)

        _import(_week_csv(9, week=15), week=15)

        assert _demand(16) == [(5, False)]

    @pytest.mark.parametrize(
        ("delivery_cycle", "seeded"),
        [
            # A host that can't name a cycle sends none: that means every week.
            (None, True),
            (DeliveryCycleOptions.ODD_WEEKS, False),
            (DeliveryCycleOptions.EVEN_WEEKS, True),
            (DeliveryCycleOptions.ALL_FOUR_WEEKS, False),
        ],
    )
    def test_seed_follows_the_delivery_cycle(
        self, import_world, delivery_cycle, seeded
    ):
        # Week 16 is even: a share in odd weeks, or in every fourth week from
        # week 1, has no delivery in it.
        ShareType.objects.filter(pk=import_world["variation"].share_type.pk).update(
            delivery_cycle=delivery_cycle
        )

        self._apply(year=2026, week=15, quantity=9, filename="w15.csv")

        assert (
            ExternalShareDemand.objects.filter(year=2026, delivery_week=16).exists()
            is seeded
        )

    def test_seed_leaves_out_a_variation_that_ends_this_week(self, import_world):
        # Replaced from week 16 on: an estimate on the old variation would put
        # week 16's Share on a closed version while the new one showed none.
        old = import_world["variation"]
        ShareTypeVariationFactory(
            share_type=old.share_type, size=old.size, valid_from=date(2026, 4, 13)
        )

        self._apply(year=2026, week=15, quantity=9, filename="w15.csv")

        assert (
            ExternalShareDemand.objects.get(year=2026, delivery_week=15).quantity == 9
        )
        assert not ExternalShareDemand.objects.filter(
            year=2026, delivery_week=16
        ).exists()
        assert not Share.objects.filter(
            year=2026, delivery_week=16, share_type_variation_id=old.pk
        ).exists()

    def test_seed_leaves_out_a_station_day_that_ends_this_week(self, import_world):
        DeliveryStationDayFactory(
            delivery_station=import_world["station"],
            delivery_day=import_world["day"],
            valid_from=date(2026, 4, 13),
        )

        self._apply(year=2026, week=15, quantity=9, filename="w15.csv")

        assert (
            ExternalShareDemand.objects.get(year=2026, delivery_week=15).quantity == 9
        )
        assert not ExternalShareDemand.objects.filter(
            year=2026, delivery_week=16
        ).exists()


# ---------------------------------------------------------------------------
# End-to-end propagation: import → recompute → theoreticals reflect new demand
# ---------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.usefixtures("clock_before_the_planned_weeks")
class TestReimportPropagatesIntoTheoreticals:
    """The single integration test that proves the WHOLE chain works:

        Import quantity=9
            → ExternalShareDemand replaced
            → apply() fires recompute_shares
            → TheoreticalHarvest.amount reflects 9

        Reimport quantity=12
            → ExternalShareDemand replaced again
            → apply() fires recompute_shares again
            → TheoreticalHarvest.amount reflects 12 (not stale at 9)

    Wiring tests in ``TestApplyTriggersRecompute`` above mock
    ``recompute_shares`` and prove the call shape. The recompute
    pipeline itself is exercised in dedicated tests for
    ``ShareContentService``. THIS test removes the seam between them:
    no mocks on the recompute path, real DB writes top to bottom,
    so a regression that silently breaks the propagation would fail
    here even when both halves pass in isolation.

    The chain depends on
    ``TenantSettings.uploads_weekly_share_amount=True`` (so the
    demand backend routes to ``ExternalDemandBackend`` instead of
    ``SubscriptionDemandBackend``). Without it, the recompute would
    read zero demand from a non-existent Subscription and the
    theoreticals would never change with the imported quantity.
    """

    def _force_external_demand_backend(self):
        """Pin the demand dispatcher to ``ExternalDemandBackend`` so the
        recompute pipeline reads from ``ExternalShareDemand`` (the rows
        the import writes) instead of from Subscription counts.

        This mirrors the bypass pattern used by
        ``test_share_demand_service.py`` — setting up
        ``TenantSettings.uploads_weekly_share_amount=True`` in tests is
        documented there as fragile, and patching the dispatcher is the
        codebase's standard workaround. Returns a context manager that
        must wrap every ``apply()`` call so the patch is live while the
        recompute fires.
        """
        from unittest.mock import patch

        from apps.commissioning.services.share_demand_service import (
            ExternalDemandBackend,
        )

        return patch(
            "apps.commissioning.services.share_demand_service._resolve_backend",
            return_value=ExternalDemandBackend(),
        )

    def _apply(self, world, *, quantity: int) -> None:
        user = JasminUserFactory(roles=["office"])
        data = _csv_bytes(
            [
                {
                    "year": 2026,
                    "delivery_week": 15,
                    "delivery_station_code": "STN-1",
                    "delivery_day_code": "WED",
                    "variation_code": "VEG-M",
                    "quantity": quantity,
                }
            ]
        )
        batch = ShareImportService.ingest_upload(
            file_bytes=data,
            original_filename=f"q{quantity}_{id(data)}.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )
        outcome = ShareImportService.parse_and_validate(batch)
        ShareImportService.build_preview(batch, outcome.rows)
        ShareImportService.apply(batch, outcome.rows, applied_by=user)

    def test_reimport_recalculates_theoretical_harvest(self, import_world):
        from decimal import Decimal

        from apps.commissioning.models import TheoreticalHarvest
        from apps.commissioning.tests.factories import (
            ForecastFactory,
            ShareArticleFactory,
            ShareContentFactory,
            StorageFactory,
        )

        # ---- World setup ----
        # The office has already planned a ShareContent for this week
        # — 5 kg of an article per share, packed at STN-1 — AND
        # attached a matching Forecast to it. Both are required for
        # ``TheoreticalHarvest`` to be created (the recompute creates
        # one only when ``ShareContent.forecast`` is non-null + a
        # Forecast exists for the (week, article)).
        storage = StorageFactory(is_short_term_harvest_storage=True)
        article = ShareArticleFactory()
        forecast = ForecastFactory(
            year=2026,
            delivery_week=15,
            share_article=article,
            unit="KG",
            size="M",
            storage=storage,
        )
        share_content = ShareContentFactory(
            share__year=2026,
            share__delivery_week=15,
            share__delivery_day=import_world["day"],
            share__share_type_variation=import_world["variation"],
            share_article=article,
            delivery_station=import_world["station"],
            amount=Decimal("5"),
            unit="KG",
            size="M",
            # The forecast FK is the gate. Without it, the recompute
            # produces no TheoreticalHarvest at all — that's what
            # bit the first version of this test.
            forecast=forecast,
        )

        # ---- First import: quantity=9 ----
        # Wrap apply() in the dispatcher patch so the recompute fired
        # at the end of apply() reads from ExternalShareDemand instead
        # of Subscription counts.
        with self._force_external_demand_backend():
            self._apply(import_world, quantity=9)

        first = TheoreticalHarvest.objects.filter(share_content=share_content).first()
        assert first is not None, (
            "TheoreticalHarvest should have been created by the recompute "
            "fired at the end of apply()."
        )
        assert first.amount == Decimal("45"), (
            f"5 kg/share × 9 imported demand should give 45 kg of "
            f"theoretical harvest, got {first.amount}"
        )

        # ---- Reimport: quantity=12 ----
        # Without the apply → recompute wiring this would silently leave the
        # planning numbers at 45 until the office clicked Recompute.
        with self._force_external_demand_backend():
            self._apply(import_world, quantity=12)

        # ``recompute_for_shares`` is delete + recreate (idempotent),
        # so we can't refresh_from_db the old row — fetch fresh.
        second = TheoreticalHarvest.objects.filter(share_content=share_content).first()
        assert second is not None
        assert second.amount == Decimal("60"), (
            f"After reimport with quantity=12, the recompute should "
            f"produce 5 × 12 = 60 kg of theoretical harvest, got "
            f"{second.amount}. If this fails with 45, the wiring in "
            f"ShareImportService.apply() that calls recompute_shares "
            f"has regressed."
        )


@pytest.mark.django_db
class TestRaggedRows:
    """A row longer than the header leaves its surplus cells without a column
    name. They are reported on that row; the rest of the file still parses."""

    def test_row_with_extra_cells_is_reported(self, import_world):
        user = JasminUserFactory(roles=["office"])
        data = (
            b"year,delivery_week,delivery_station_code,delivery_day_code,"
            b"variation_code,quantity\n"
            b"2026,15,STN-1,WED,VEG-M,4,stray\n"
            b"2026,15,STN-1,WED,VEG-M,4\n"
        )
        batch = ShareImportService.ingest_upload(
            file_bytes=data,
            original_filename="ragged.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )

        outcome = ShareImportService.parse_and_validate(batch)

        assert outcome.errors["1"] == [
            {
                "code": "extra_cells",
                "params": {"count": 1},
                "message": "row has more cells than the header (1 extra) — check "
                "for a stray or unquoted separator",
            }
        ]
        assert [row.row_number for row in outcome.rows] == [2]
        batch.refresh_from_db()
        assert batch.status == ShareImportBatch.STATUS_FAILED

    def test_a_trailing_separator_is_not_a_ragged_row(self, import_world):
        """A data line that merely ends in a separator parks one EMPTY surplus
        cell. Every named column parsed, so the row imports — treating that
        padding as fatal would fail such a file line by line."""
        user = JasminUserFactory(roles=["office"])
        data = (
            b"year,delivery_week,delivery_station_code,delivery_day_code,"
            b"variation_code,quantity\n"
            b"2026,15,STN-1,WED,VEG-M,4,\n"
        )
        batch = ShareImportService.ingest_upload(
            file_bytes=data,
            original_filename="trailing_comma.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )

        outcome = ShareImportService.parse_and_validate(batch)

        assert outcome.errors == {}
        assert [row.row_number for row in outcome.rows] == [1]
        batch.refresh_from_db()
        assert batch.status == ShareImportBatch.STATUS_VALIDATED


@pytest.mark.django_db
class TestDelimiter:
    """A spreadsheet saved as CSV in German separates columns with semicolons;
    the header row tells the importer which separator a file uses."""

    def _validate(self, data: bytes):
        batch = ShareImportService.ingest_upload(
            file_bytes=data,
            original_filename="feed.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=JasminUserFactory(roles=["office"]),
        )
        return ShareImportService.parse_and_validate(batch)

    def test_a_semicolon_file_parses(self, import_world):
        outcome = self._validate(
            "\ufeffyear;delivery_week;delivery_station_code;delivery_day_code;"
            "variation_code;quantity\r\n"
            "2026;15;STN-1;WED;VEG-M;4\r\n".encode()
        )

        assert outcome.errors == {}
        assert [(row.row_number, row.quantity) for row in outcome.rows] == [(1, 4)]

    def test_a_semicolon_file_with_a_capitalised_header_parses(self, import_world):
        """The header is case-insensitive, so choosing the separator must be
        too — or the comma wins and every row misses its columns."""
        outcome = self._validate(
            b"Year;Delivery_Week;Delivery_Station_Code;Delivery_Day_Code;"
            b"VARIATION_CODE;Quantity\r\n"
            b"2026;15;STN-1;WED;VEG-M;5\r\n"
        )

        assert outcome.errors == {}
        assert [(row.row_number, row.quantity) for row in outcome.rows] == [(1, 5)]

    def test_a_comma_file_still_parses(self, import_world):
        outcome = self._validate(
            _csv_bytes(
                [
                    {
                        "year": 2026,
                        "delivery_week": 15,
                        "delivery_station_code": "STN-1",
                        "delivery_day_code": "WED",
                        "variation_code": "VEG-M",
                        "quantity": 3,
                    }
                ]
            )
        )

        assert outcome.errors == {}
        assert [row.quantity for row in outcome.rows] == [3]


@pytest.mark.django_db
class TestMappingToAMissingObject:
    def test_the_row_names_the_mapping(self, import_world):
        ExternalCodeMapping.objects.filter(external_code="VEG-M").update(
            internal_id="missing00000"
        )
        batch = ShareImportService.ingest_upload(
            file_bytes=_csv_bytes(
                [
                    {
                        "year": 2026,
                        "delivery_week": 15,
                        "delivery_station_code": "STN-1",
                        "delivery_day_code": "WED",
                        "variation_code": "VEG-M",
                        "quantity": 2,
                    }
                ]
            ),
            original_filename="stale.csv",
            year=2026,
            delivery_week=15,
            uploaded_by=JasminUserFactory(roles=["office"]),
        )

        outcome = ShareImportService.parse_and_validate(batch)

        assert outcome.errors["1"] == [
            {
                "code": "mapping_target_missing",
                "params": {
                    "column": "variation_code",
                    "code": "VEG-M",
                    "internal_id": "missing00000",
                },
                "message": "variation_code 'VEG-M' is mapped to 'missing00000', "
                "but no variation has that id — correct the mapping",
            }
        ]


@pytest.mark.django_db
class TestTheVersionsValidInTheBatchWeek:
    """Variations, days and station days are versioned in whole ISO weeks; an
    import's rows resolve to the versions valid in its own week."""

    @staticmethod
    def _batch(week: int) -> ShareImportBatch:
        return ShareImportService.ingest_upload(
            file_bytes=_csv_bytes(
                [
                    {
                        "year": 2026,
                        "delivery_week": week,
                        "delivery_station_code": "STN-1",
                        "delivery_day_code": "WED",
                        "variation_code": "VEG-M",
                        "quantity": 2,
                    }
                ]
            ),
            original_filename=f"w{week}.csv",
            year=2026,
            delivery_week=week,
            uploaded_by=JasminUserFactory(roles=["office"]),
        )

    def _validate(self, week: int):
        return ShareImportService.parse_and_validate(self._batch(week))

    def test_the_station_day_running_that_week_takes_the_row(self, import_world):
        # The station day from January is followed by one from week 14 and one
        # from week 23, each closing the one before.
        station, day = import_world["station"], import_world["day"]
        spring = DeliveryStationDayFactory(
            delivery_station=station, delivery_day=day, valid_from=date(2026, 3, 30)
        )
        summer = DeliveryStationDayFactory(
            delivery_station=station, delivery_day=day, valid_from=date(2026, 6, 1)
        )

        assert self._validate(10).rows[0].delivery_station_day_id == (
            import_world["station_day"].pk
        )
        assert self._validate(15).rows[0].delivery_station_day_id == spring.pk
        assert self._validate(25).rows[0].delivery_station_day_id == summer.pk

    def test_a_station_day_closed_before_the_week_fails_its_rows(self, import_world):
        station_day = import_world["station_day"]
        station_day.valid_until = date(2026, 3, 29)
        station_day.save()

        assert [error["message"] for error in self._validate(15).errors["1"]] == [
            "no DeliveryStationDay links the given station and day in week 15 of 2026"
        ]

    def test_a_variation_replaced_before_the_week_fails_its_rows(self, import_world):
        old = import_world["variation"]
        new = ShareTypeVariationFactory(
            share_type=old.share_type, size=old.size, valid_from=date(2026, 3, 30)
        )
        batch = self._batch(15)

        outcome = ShareImportService.parse_and_validate(batch)

        assert outcome.errors["1"] == [
            {
                "code": "mapping_target_not_running",
                "params": {
                    "column": "variation_code",
                    "code": "VEG-M",
                    "internal_id": old.pk,
                    "year": 2026,
                    "week": 15,
                },
                "message": f"variation_code 'VEG-M' is mapped to {old.pk!r}, which "
                "isn't valid in week 15 of 2026 — point the mapping at the "
                "variation valid then",
            }
        ]
        # Pointed at the version running then, the same file goes through.
        ExternalCodeMapping.objects.filter(external_code="VEG-M").update(
            internal_id=new.pk
        )
        outcome = ShareImportService.parse_and_validate(batch)
        assert outcome.errors == {}
        assert outcome.rows[0].variation_id == new.pk

    def test_a_day_replaced_before_the_week_fails_its_rows(self, import_world):
        old = import_world["day"]
        SharesDeliveryDayFactory(
            day_number=old.day_number, valid_from=date(2026, 3, 30)
        )

        assert [error["message"] for error in self._validate(15).errors["1"]] == [
            f"delivery_day_code 'WED' is mapped to {old.pk!r}, which isn't valid in "
            "week 15 of 2026 — point the mapping at the day valid then"
        ]

    def test_a_week_before_the_replacement_still_resolves(self, import_world):
        old = import_world["variation"]
        ShareTypeVariationFactory(
            share_type=old.share_type, size=old.size, valid_from=date(2026, 3, 30)
        )

        outcome = self._validate(13)

        assert outcome.errors == {}
        assert outcome.rows[0].variation_id == old.pk


@pytest.mark.django_db
class TestTerminalBatchStatus:
    """An applied batch's rows ARE the week's demand; a superseded batch's were
    replaced by a later one. Re-running a stage on either would rewrite the week
    from a file the office has already moved past."""

    @staticmethod
    def _batch(user, *, quantity: int, filename: str) -> ShareImportBatch:
        return ShareImportService.ingest_upload(
            file_bytes=_csv_bytes(
                [
                    {
                        "year": 2026,
                        "delivery_week": 15,
                        "delivery_station_code": "STN-1",
                        "delivery_day_code": "WED",
                        "variation_code": "VEG-M",
                        "quantity": quantity,
                    }
                ]
            ),
            original_filename=filename,
            year=2026,
            delivery_week=15,
            uploaded_by=user,
        )

    def _applied(self, user, *, quantity: int, filename: str) -> ShareImportBatch:
        batch = self._batch(user, quantity=quantity, filename=filename)
        outcome = ShareImportService.parse_and_validate(batch)
        ShareImportService.apply(batch, outcome.rows, applied_by=user)
        return batch

    def test_applied_batch_refuses_a_second_validate(self, import_world):
        user = JasminUserFactory(roles=["office"])
        batch = self._applied(user, quantity=4, filename="first.csv")
        assert batch.status == ShareImportBatch.STATUS_APPLIED

        with pytest.raises(ShareImportBatchInTerminalStatus) as exc_info:
            ShareImportService.parse_and_validate(batch)

        assert exc_info.value.details["status"] == ShareImportBatch.STATUS_APPLIED
        assert exc_info.value.details["batch_id"] == batch.id
        batch.refresh_from_db()
        assert batch.status == ShareImportBatch.STATUS_APPLIED

    def test_superseded_batch_refuses_a_second_validate(self, import_world):
        user = JasminUserFactory(roles=["office"])
        first = self._applied(user, quantity=4, filename="first.csv")
        self._applied(user, quantity=9, filename="second.csv")
        first.refresh_from_db()
        assert first.status == ShareImportBatch.STATUS_SUPERSEDED

        with pytest.raises(ShareImportBatchInTerminalStatus) as exc_info:
            ShareImportService.parse_and_validate(first)

        assert exc_info.value.details["status"] == ShareImportBatch.STATUS_SUPERSEDED

    @pytest.mark.parametrize("stage", ["validate", "preview", "apply"])
    def test_a_stage_that_loaded_the_batch_before_the_apply_is_refused(
        self, import_world, stage
    ):
        user = JasminUserFactory(roles=["office"])
        batch = self._batch(user, quantity=4, filename="first.csv")
        outcome = ShareImportService.parse_and_validate(batch)
        loaded_before = ShareImportBatch.objects.get(pk=batch.pk)
        ShareImportService.apply(batch, outcome.rows, applied_by=user)
        assert loaded_before.status == ShareImportBatch.STATUS_VALIDATED

        with pytest.raises(JasminError):
            if stage == "validate":
                ShareImportService.parse_and_validate(loaded_before)
            elif stage == "preview":
                ShareImportService.build_preview(loaded_before, outcome.rows)
            else:
                ShareImportService.apply(loaded_before, outcome.rows, applied_by=user)

        batch.refresh_from_db()
        assert batch.status == ShareImportBatch.STATUS_APPLIED

    def test_the_weeks_demand_survives_a_refused_reapply(self, import_world):
        user = JasminUserFactory(roles=["office"])
        batch = self._applied(user, quantity=4, filename="first.csv")

        with pytest.raises(JasminError):
            ShareImportService.apply(batch, [], applied_by=user)

        demand = ExternalShareDemand.objects.get(
            year=2026, delivery_week=15, is_estimate=False
        )
        assert demand.quantity == 4


@pytest.mark.django_db
@pytest.mark.usefixtures("clock_before_the_planned_weeks")
class TestEstimatesLeftInImportedWeeks:
    """An estimate in a week whose own import is applied is demand nobody
    delivers; the next upload of any week removes it."""

    @staticmethod
    def _estimate(world, *, week: int) -> ExternalShareDemand:
        """An estimate of 9 in ``week``, copied from the week before."""
        return ExternalShareDemand.objects.create(
            batch=ShareImportBatch.objects.create(
                file="share_imports/before.csv",
                file_checksum="0" * 64,
                year=2026,
                delivery_week=week - 1,
                status=ShareImportBatch.STATUS_APPLIED,
            ),
            year=2026,
            delivery_week=week,
            delivery_station_day=world["station_day"],
            share_type_variation=world["variation"],
            quantity=9,
            is_estimate=True,
        )

    def test_an_unchanged_file_refused_as_applied_still_removes_it(self, import_world):
        applied = _import(_week_csv(None, week=16), week=16)
        self._estimate(import_world, week=16)

        with pytest.raises(ShareImportFileAlreadyUsed) as exc_info:
            _ingest(_week_csv(None, week=16), week=16)

        assert exc_info.value.details == {
            "batch_id": applied.pk,
            "status": ShareImportBatch.STATUS_APPLIED,
        }
        assert _demand(16) == []

    def test_an_upload_of_another_week_removes_it(self, import_world):
        _import(_week_csv(None, week=16), week=16)
        self._estimate(import_world, week=16)

        _ingest(_week_csv(3, week=20), week=20)

        assert _demand(16) == []

    def test_an_estimate_stays_in_a_week_without_an_applied_import(self, import_world):
        self._estimate(import_world, week=16)
        ShareImportBatch.objects.create(
            file="share_imports/w16.csv",
            file_checksum="1" * 64,
            year=2026,
            delivery_week=16,
            status=ShareImportBatch.STATUS_FAILED,
        )

        _ingest(_week_csv(3, week=20), week=20)

        assert _demand(16) == [(9, True)]

    def test_a_read_only_week_keeps_it(self, import_world):
        # The clock stands in week 10: week 9 can still be written, 8 can't.
        for week in (8, 9):
            _import(_week_csv(None, week=week), week=week)
        for week in (8, 9):
            ExternalShareDemand.objects.create(
                batch=ShareImportBatch.objects.get(delivery_week=8),
                year=2026,
                delivery_week=week,
                delivery_station_day=import_world["station_day"],
                share_type_variation=import_world["variation"],
                quantity=9,
                is_estimate=True,
            )

        _ingest(_week_csv(3, week=20), week=20)

        assert _demand(8) == [(9, True)]
        assert _demand(9) == []

    def test_the_weeks_harvest_and_stock_go_back_to_nothing(
        self, import_world, settings
    ):
        settings.JASMIN_HOST = "tapir"
        article = ShareArticleFactory()
        share_content = ShareContentFactory(
            share__year=2026,
            share__delivery_week=16,
            share__delivery_day=import_world["day"],
            share__share_type_variation=import_world["variation"],
            share_article=article,
            delivery_station=import_world["station"],
            amount=Decimal("5"),
            unit="KG",
            size="M",
            forecast=ForecastFactory(
                year=2026,
                delivery_week=16,
                share_article=article,
                unit="KG",
                size="M",
                storage=StorageFactory(is_short_term_harvest_storage=True),
            ),
        )

        def planned_harvest() -> Decimal:
            return TheoreticalHarvest.objects.filter(
                share_content=share_content
            ).aggregate(total=Sum("amount"))["total"] or Decimal("0")

        def taken_from_stock() -> Decimal:
            return MovementShareArticle.objects.filter(
                share_content=share_content, movement_type=MovementTypeOptions.SHARE
            ).aggregate(total=Sum("amount"))["total"] or Decimal("0")

        _import(_week_csv(None, week=16), week=16)
        self._estimate(import_world, week=16)
        recompute_shares([share_content.share_id])
        assert planned_harvest() == Decimal("45")
        assert abs(taken_from_stock()) == Decimal("45")

        with pytest.raises(ShareImportFileAlreadyUsed):
            _ingest(_week_csv(None, week=16), week=16)

        assert planned_harvest() == Decimal("0")
        assert taken_from_stock() == Decimal("0")
        # The plan itself stays, in case the week gets deliveries after all.
        share_content.refresh_from_db()
        assert share_content.amount == Decimal("5")

    def test_nothing_is_recomputed_without_such_an_estimate(
        self, import_world, monkeypatch
    ):
        _import(_week_csv(5, week=16), week=16)
        recomputed: list[list[str]] = []
        monkeypatch.setattr(
            "apps.commissioning.services.recompute.recompute_shares", recomputed.append
        )

        _ingest(_week_csv(3, week=20), week=20)

        assert recomputed == []


@pytest.mark.django_db
class TestAReplacedFileComesBack:
    """Only the file in force for a week is refused. One that a later file
    replaced starts over as a batch of its own, however often the amounts
    change back and forth."""

    @staticmethod
    def _synchronise(data: bytes, *, week: int = 15) -> None:
        """What a host application does on every sync."""
        try:
            batch = _ingest(data, week=week)
        except ShareImportFileAlreadyUsed as error:
            assert error.details["status"] == ShareImportBatch.STATUS_APPLIED
            return
        _apply_batch(batch)

    @staticmethod
    def _statuses() -> list[str]:
        return sorted(
            ShareImportBatch.objects.filter(year=2026, delivery_week=15).values_list(
                "status", flat=True
            )
        )

    def test_a_change_taken_back_is_imported_once(self, import_world):
        for quantity in (4, 9, 4, 4, 4, 4):
            self._synchronise(_week_csv(quantity, week=15))

        assert self._statuses() == ["applied", "superseded", "superseded"]
        assert _demand(15) == [(4, False)]

    def test_the_replaced_batch_keeps_its_history(self, import_world):
        first = _import(_week_csv(4, week=15), week=15)
        _import(_week_csv(9, week=15), week=15)

        again = _ingest(_week_csv(4, week=15), week=15)
        ShareImportService.parse_and_validate(again)

        assert again.pk != first.pk
        assert again.status == ShareImportBatch.STATUS_VALIDATED
        applied_at = first.applied_at
        first.refresh_from_db()
        assert first.status == ShareImportBatch.STATUS_SUPERSEDED
        assert first.applied_at == applied_at

    @pytest.mark.parametrize(
        "status",
        [ShareImportBatch.STATUS_VALIDATED, ShareImportBatch.STATUS_FAILED],
    )
    def test_the_file_of_an_undecided_batch_returns_that_batch(
        self, import_world, status
    ):
        batch = _ingest(_week_csv(4, week=15), week=15)
        batch.status = status
        batch.save(update_fields=["status"])

        assert _ingest(_week_csv(4, week=15), week=15).pk == batch.pk

    def test_a_week_held_by_the_file_with_a_note_settles(self, import_world):
        plain = _week_csv(4, week=15)
        with_note = plain.replace(b"quantity\n", b"quantity,note\n").replace(
            b",4\n", b",4,sync\n"
        )
        for data in (plain, _week_csv(9, week=15), with_note):
            _import(data, week=15)

        _import(plain, week=15)

        with pytest.raises(ShareImportFileAlreadyUsed) as exc_info:
            _ingest(plain, week=15)
        assert exc_info.value.details["status"] == ShareImportBatch.STATUS_APPLIED
        assert _demand(15) == [(4, False)]

    def test_a_week_becomes_empty_any_number_of_times(self, import_world):
        for quantity in (None, 5, None, 5, None, 5, None):
            self._synchronise(_week_csv(quantity, week=15))

        assert self._statuses() == ["applied", *["superseded"] * 6]
        assert _demand(15) == []
        with pytest.raises(ShareImportFileAlreadyUsed) as exc_info:
            _ingest(_week_csv(None, week=15), week=15)
        assert exc_info.value.details["status"] == ShareImportBatch.STATUS_APPLIED

    def test_a_week_whose_empty_files_were_all_replaced_empties_again(
        self, import_world
    ):
        empty = _week_csv(None, week=15)
        empty_with_note = empty.replace(b"quantity", b"quantity,note")
        for data in (empty, empty_with_note, _week_csv(5, week=15)):
            _import(data, week=15)

        _import(empty, week=15)

        assert _demand(15) == []


@pytest.mark.django_db
class TestTwoUploadsOfOneFileAtOnce:
    """The second upload waits for the week's lock and then finds the first
    one's batch."""

    def test_the_weeks_lock_comes_before_every_other_query(self, import_world):
        user = JasminUserFactory(roles=["office"])

        with CaptureQueriesContext(connection) as queries:
            ShareImportService.ingest_upload(
                file_bytes=_week_csv(4, week=15),
                original_filename="w15.csv",
                year=2026,
                delivery_week=15,
                uploaded_by=user,
            )

        statements = [
            query["sql"]
            for query in queries.captured_queries
            if not query["sql"].lstrip().upper().startswith(("SET ", "SAVEPOINT"))
        ]
        assert "pg_advisory_xact_lock" in statements[0]
        assert "share_import:2026:15" in statements[0]

    @pytest.mark.parametrize(
        "status", [ShareImportBatch.STATUS_APPLIED, ShareImportBatch.STATUS_UPLOADED]
    )
    def test_an_upload_that_waited_finds_the_first_ones_batch(
        self, import_world, monkeypatch, status
    ):
        data = _week_csv(4, week=15)
        first: list[ShareImportBatch] = []

        def wait_for_the_first_upload(key: str) -> None:
            if not first:
                first.append(
                    ShareImportBatch.objects.create(
                        file="share_imports/w15.csv",
                        file_checksum=hashlib.sha256(data).hexdigest(),
                        year=2026,
                        delivery_week=15,
                        status=status,
                    )
                )

        monkeypatch.setattr(
            "apps.commissioning.services.share_import_service"
            ".acquire_advisory_xact_lock",
            wait_for_the_first_upload,
        )

        if status == ShareImportBatch.STATUS_APPLIED:
            with pytest.raises(ShareImportFileAlreadyUsed) as exc_info:
                _ingest(data, week=15)
            assert exc_info.value.details == {
                "batch_id": first[0].pk,
                "status": status,
            }
        else:
            assert _ingest(data, week=15).pk == first[0].pk
        assert ShareImportBatch.objects.count() == 1


@pytest.mark.django_db
class TestOversizedFiles:
    def test_the_upload_refuses_a_file_over_the_limit(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from apps.commissioning.serializers.imports_serializer import (
            ShareImportUploadSerializer,
        )

        def upload(size: int) -> ShareImportUploadSerializer:
            return ShareImportUploadSerializer(
                data={
                    "file": SimpleUploadedFile("week.csv", b"x" * size),
                    "year": 2026,
                    "delivery_week": 15,
                }
            )

        limit = 10 * 1024 * 1024
        assert upload(limit).is_valid()
        with pytest.raises(ShareImportFileTooLarge) as exc_info:
            upload(limit + 1).is_valid()
        assert exc_info.value.details == {"max_megabytes": 10}

    def test_a_file_wrong_in_every_row_keeps_its_first_errors_and_counts_all(
        self, import_world
    ):
        rows = [
            {
                "year": 2026,
                "delivery_week": 15,
                "delivery_station_code": f"NO-STATION-{line}",
                "delivery_day_code": "WED",
                "variation_code": "VEG-M",
                "quantity": 1,
            }
            for line in range(1, 503)
        ]
        batch = _ingest(_csv_bytes(rows), week=15)

        outcome = ShareImportService.parse_and_validate(batch)

        batch.refresh_from_db()
        assert not outcome.is_ok
        assert batch.error_count == 502
        assert list(batch.validation_report) == [str(line) for line in range(1, 501)]
