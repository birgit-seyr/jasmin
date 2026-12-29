"""Tests for apps.commissioning.utils.validation_utils.

The helpers raise JasminError subclasses (handled by core.exception_handler)
instead of returning error Responses — tests assert on the raised error's
type, ``http_status``, ``field`` and message.
"""

from __future__ import annotations

import datetime

import pytest
from rest_framework import status
from rest_framework.test import APIRequestFactory

from apps.commissioning.errors import (
    BulkFinalizeIdsInvalid,
    BulkIdsInvalid,
    BulkIdsTooMany,
    CommissioningError,
    InvalidQueryParam,
    RequiredFieldMissing,
)
from apps.commissioning.utils.validation_utils import (
    MAX_BULK_IDS,
    parse_body_date,
    parse_body_int_fields,
    parse_bulk_ids,
    validate_bulk_document_request,
)

factory = APIRequestFactory()


def _make_post_request(data: dict | list | None = None, path: str = "/fake/"):
    """Helper: build a DRF Request from a POST with JSON body.

    A list payload builds the non-object body a hand-crafted client can send.
    ``path`` may carry a query string, to assert that a body-only helper does
    not read it.
    """
    from rest_framework.parsers import JSONParser
    from rest_framework.request import Request

    django_request = factory.post(path, data if data else {}, format="json")
    return Request(django_request, parsers=[JSONParser()])


# ---------------------------------------------------------------------------
# parse_body_int_fields
# ---------------------------------------------------------------------------
class TestParseBodyIntFields:
    def test_valid_fields(self):
        request = _make_post_request({"year": 2026, "delivery_week": 10})
        values = parse_body_int_fields(request, ["year", "delivery_week"])
        assert values == [2026, 10]

    def test_reads_the_body_not_the_query_string(self):
        """The catalogue validator owns the query string, so a value sent there
        does not satisfy a body field."""
        request = _make_post_request({}, path="/fake/?year=2026")
        with pytest.raises(RequiredFieldMissing) as excinfo:
            parse_body_int_fields(request, ["year"])
        assert excinfo.value.code == "required_field.missing"
        assert excinfo.value.field == "year"

    def test_a_string_spelling_of_an_int_is_accepted(self):
        """A JSON body may carry the number as a string; the shared parser reads
        the wire spelling either way."""
        request = _make_post_request({"year": "2026"})
        assert parse_body_int_fields(request, ["year"]) == [2026]

    def test_missing_field_raises(self):
        request = _make_post_request({"year": 2026})
        with pytest.raises(RequiredFieldMissing) as excinfo:
            parse_body_int_fields(request, ["year", "delivery_week"])
        assert excinfo.value.http_status == status.HTTP_400_BAD_REQUEST
        assert excinfo.value.code == "required_field.missing"
        assert excinfo.value.field == "delivery_week"
        # Nothing was sent, so there is no offending value to echo.
        assert excinfo.value.details == {}

    def test_non_object_body_raises_the_normal_400(self):
        """A JSON array body carries no fields to read, so it takes the
        missing-field 400 rather than crashing on the absent ``.get``."""
        request = _make_post_request([2026, 5])
        with pytest.raises(RequiredFieldMissing) as excinfo:
            parse_body_int_fields(request, ["year"])
        assert excinfo.value.http_status == status.HTTP_400_BAD_REQUEST
        assert excinfo.value.code == "required_field.missing"
        assert excinfo.value.field == "year"

    def test_non_integer_raises(self):
        request = _make_post_request({"year": "abc"})
        with pytest.raises(InvalidQueryParam) as excinfo:
            parse_body_int_fields(request, ["year"])
        assert excinfo.value.field == "year"
        assert "integer" in excinfo.value.message

    def test_year_out_of_range(self):
        request = _make_post_request({"year": 1899})
        with pytest.raises(InvalidQueryParam) as excinfo:
            parse_body_int_fields(request, ["year"])
        assert excinfo.value.field == "year"
        assert "1900" in excinfo.value.message

    def test_year_range_matches_the_query_catalogue(self):
        """The bounds are the catalogue's, so a year legal in a query string is
        legal in a body."""
        request = _make_post_request({"year": 1900})
        assert parse_body_int_fields(request, ["year"]) == [1900]

    @pytest.mark.parametrize("raw", ["20_26", "2026.0", "2e3", "٢٠٢٦"])
    def test_exotic_int_spellings_are_refused(self, raw):
        """The same parser as a catalogued query param: ``int()`` reads these,
        the API does not."""
        request = _make_post_request({"year": raw})
        with pytest.raises(InvalidQueryParam) as excinfo:
            parse_body_int_fields(request, ["year"])
        assert excinfo.value.field == "year"

    def test_week_out_of_range_high(self):
        request = _make_post_request({"delivery_week": 54})
        with pytest.raises(InvalidQueryParam) as excinfo:
            parse_body_int_fields(request, ["delivery_week"])
        assert "53" in excinfo.value.message

    def test_week_out_of_range_low(self):
        request = _make_post_request({"delivery_week": 0})
        with pytest.raises(InvalidQueryParam) as excinfo:
            parse_body_int_fields(request, ["delivery_week"])
        assert excinfo.value.http_status == status.HTTP_400_BAD_REQUEST

    def test_boundary_values_accepted(self):
        request = _make_post_request({"year": 2000, "delivery_week": 1})
        values = parse_body_int_fields(request, ["year", "delivery_week"])
        assert values == [2000, 1]

        request = _make_post_request({"year": 2100, "delivery_week": 52})
        values = parse_body_int_fields(request, ["year", "delivery_week"])
        assert values == [2100, 52]

        request = _make_post_request({"year": 2026, "delivery_week": 53})
        values = parse_body_int_fields(request, ["year", "delivery_week"])
        assert values == [2026, 53]

    def test_week_53_of_a_52_week_year_raises(self):
        request = _make_post_request({"year": 2027, "delivery_week": 53})
        with pytest.raises(InvalidQueryParam) as excinfo:
            parse_body_int_fields(request, ["year", "delivery_week"])
        assert excinfo.value.field == "delivery_week"
        assert excinfo.value.details == {"delivery_week": "53", "year": "2027"}


# ---------------------------------------------------------------------------
# parse_body_date
# ---------------------------------------------------------------------------
class TestParseBodyDate:
    def test_a_missing_required_date_carries_the_required_code(self):
        request = _make_post_request({})
        with pytest.raises(CommissioningError) as excinfo:
            parse_body_date(
                request,
                "effective_at",
                required_code="member.cancel.effective_at_required",
                format_code="member.cancel.effective_at_format",
            )
        assert excinfo.value.http_status == status.HTTP_400_BAD_REQUEST
        assert excinfo.value.field == "effective_at"
        assert excinfo.value.code == "member.cancel.effective_at_required"

    def test_a_malformed_date_carries_the_format_code(self):
        request = _make_post_request({"effective_at": "10.04.2026"})
        with pytest.raises(CommissioningError) as excinfo:
            parse_body_date(
                request,
                "effective_at",
                required_code="member.cancel.effective_at_required",
                format_code="member.cancel.effective_at_format",
            )
        assert excinfo.value.field == "effective_at"
        assert excinfo.value.code == "member.cancel.effective_at_format"

    def test_an_absent_optional_date_is_none(self):
        request = _make_post_request({})
        parsed = parse_body_date(
            request, "effective_at", format_code="member.cancel.effective_at_format"
        )
        assert parsed is None

    def test_a_valid_date_is_parsed(self):
        request = _make_post_request({"effective_at": "2026-04-12"})
        parsed = parse_body_date(
            request,
            "effective_at",
            required_code="member.cancel.effective_at_required",
            format_code="member.cancel.effective_at_format",
        )
        assert parsed == datetime.date(2026, 4, 12)


# ---------------------------------------------------------------------------
# validate_bulk_document_request
# ---------------------------------------------------------------------------
class TestValidateBulkDocumentRequest:
    def test_valid_delivery_note(self):
        request = _make_post_request({"ids": ["id1", "id2"], "model": "delivery_note"})
        params = validate_bulk_document_request(request)
        assert params["order_ids"] == ["id1", "id2"]
        assert params["model"] == "delivery_note"
        assert params["date"] is None

    def test_valid_invoice_with_date(self):
        request = _make_post_request(
            {"ids": ["id1"], "model": "invoice", "date": "2026-04-10"}
        )
        params = validate_bulk_document_request(request)
        assert params["model"] == "invoice"
        # Parsed, not passed through as a string: the document services take a
        # real date so a malformed one can't reach them.
        assert params["date"] == datetime.date(2026, 4, 10)

    def test_malformed_date_raises(self):
        """A typo'd date must not fall through to ``coerce_document_date``,
        which would silently date the document to the order's ISO week."""
        request = _make_post_request(
            {"ids": ["id1"], "model": "invoice", "date": "10.04.2026"}
        )
        with pytest.raises(CommissioningError) as excinfo:
            validate_bulk_document_request(request)
        assert excinfo.value.http_status == status.HTTP_400_BAD_REQUEST
        assert excinfo.value.field == "date"
        assert excinfo.value.code == "bulk_documents.date_format"

    def test_non_date_typed_date_raises(self):
        request = _make_post_request(
            {"ids": ["id1"], "model": "invoice", "date": {"year": 2026}}
        )
        with pytest.raises(CommissioningError) as excinfo:
            validate_bulk_document_request(request)
        assert excinfo.value.field == "date"

    def test_empty_date_still_means_derive_it(self):
        """Empty / absent is the office UI's "derive the date from the order"
        signal — it must stay a pass-through, not become a 400."""
        for raw in ("", None):
            request = _make_post_request(
                {"ids": ["id1"], "model": "invoice", "date": raw}
            )
            assert validate_bulk_document_request(request)["date"] is None

    def test_empty_ids_raises(self):
        request = _make_post_request({"ids": [], "model": "delivery_note"})
        with pytest.raises(RequiredFieldMissing) as excinfo:
            validate_bulk_document_request(request)
        assert excinfo.value.http_status == status.HTTP_400_BAD_REQUEST
        assert excinfo.value.field == "ids"

    def test_ids_not_list_raises(self):
        request = _make_post_request({"ids": "not_a_list", "model": "invoice"})
        with pytest.raises(RequiredFieldMissing) as excinfo:
            validate_bulk_document_request(request)
        assert excinfo.value.http_status == status.HTTP_400_BAD_REQUEST

    def test_invalid_model_raises(self):
        request = _make_post_request({"ids": ["id1"], "model": "order"})
        with pytest.raises(CommissioningError) as excinfo:
            validate_bulk_document_request(request)
        assert excinfo.value.http_status == status.HTTP_400_BAD_REQUEST
        assert excinfo.value.field == "model"
        assert excinfo.value.code == "bulk_documents.model_invalid"

    def test_missing_ids_raises(self):
        request = _make_post_request({"model": "invoice"})
        with pytest.raises(RequiredFieldMissing) as excinfo:
            validate_bulk_document_request(request)
        assert excinfo.value.http_status == status.HTTP_400_BAD_REQUEST

    def test_non_string_id_raises(self):
        request = _make_post_request({"ids": ["id1", 123], "model": "invoice"})
        with pytest.raises(BulkIdsInvalid) as excinfo:
            validate_bulk_document_request(request)
        assert excinfo.value.http_status == status.HTTP_400_BAD_REQUEST
        assert excinfo.value.field == "ids"


# ---------------------------------------------------------------------------
# parse_bulk_ids
# ---------------------------------------------------------------------------
class TestParseBulkIds:
    def test_returns_string_ids(self):
        request = _make_post_request({"ids": ["id1", "2026_15_abc_KG_M"]})
        assert parse_bulk_ids(request) == ["id1", "2026_15_abc_KG_M"]

    @pytest.mark.parametrize(
        "bad_id", [123, 1.5, True, None, "", "   ", ["id1"], {"id": "id1"}]
    )
    def test_non_string_or_blank_id_raises(self, bad_id):
        request = _make_post_request({"ids": ["id1", bad_id]})
        with pytest.raises(BulkIdsInvalid) as excinfo:
            parse_bulk_ids(request)
        assert excinfo.value.http_status == status.HTTP_400_BAD_REQUEST
        assert excinfo.value.code == "bulk.ids_invalid"
        assert excinfo.value.field == "ids"

    def test_empty_list_still_raises_required_field_missing(self):
        request = _make_post_request({"ids": []})
        with pytest.raises(RequiredFieldMissing):
            parse_bulk_ids(request)

    def test_caller_can_keep_its_own_item_error(self):
        request = _make_post_request({"ids": [123]})
        with pytest.raises(BulkFinalizeIdsInvalid) as excinfo:
            parse_bulk_ids(request, invalid_item_error=BulkFinalizeIdsInvalid)
        assert excinfo.value.code == "finalize.ids_invalid"
        assert excinfo.value.field == "ids"

    def test_a_batch_at_the_cap_is_accepted(self):
        """The cap sits above any real office batch, so the boundary itself
        must still go through."""
        ids = [f"id{index}" for index in range(MAX_BULK_IDS)]
        request = _make_post_request({"ids": ids})
        assert parse_bulk_ids(request) == ids

    def test_over_the_cap_raises(self):
        ids = [f"id{index}" for index in range(MAX_BULK_IDS + 1)]
        request = _make_post_request({"ids": ids})
        with pytest.raises(BulkIdsTooMany) as excinfo:
            parse_bulk_ids(request)
        assert excinfo.value.http_status == status.HTTP_400_BAD_REQUEST
        assert excinfo.value.code == "bulk.ids_too_many"
        assert excinfo.value.field == "ids"
        assert excinfo.value.details == {
            "limit": MAX_BULK_IDS,
            "received": MAX_BULK_IDS + 1,
        }

    def test_caller_can_lower_the_cap(self):
        request = _make_post_request({"ids": ["id1", "id2", "id3"]})
        assert parse_bulk_ids(request, max_count=3) == ["id1", "id2", "id3"]
        with pytest.raises(BulkIdsTooMany) as excinfo:
            parse_bulk_ids(request, max_count=2)
        assert excinfo.value.details == {"limit": 2, "received": 3}

    def test_default_cap_stays_within_the_advisory_lock_budget(self):
        """The bulk stock views hold one advisory lock per entity in the batch
        until their transaction commits, against a cluster-wide Postgres lock
        table of roughly max_locks_per_transaction * max_connections entries,
        so the default batch may claim only a small slice of it."""
        assert MAX_BULK_IDS <= 1000

    def test_a_lock_exhausting_batch_is_refused_by_default(self):
        """A caller that names more entities than one transaction may safely
        lock is turned away by the default cap, without the call site having to
        pass a ``max_count`` of its own."""
        ids = [f"id{index}" for index in range(1001)]
        request = _make_post_request({"ids": ids})
        with pytest.raises(BulkIdsTooMany) as excinfo:
            parse_bulk_ids(request)
        assert excinfo.value.details["received"] == 1001
        assert excinfo.value.details["limit"] <= 1000

    def test_default_cap_leaves_the_per_endpoint_caps_in_charge(self):
        """An endpoint with heavier per-id work sets a lower ``max_count`` and
        must keep reporting its own error, so the shared ceiling sits above the
        tightest per-endpoint cap (subscription bulk renewal, at 500)."""
        ids = [f"id{index}" for index in range(501)]
        request = _make_post_request({"ids": ids})
        assert parse_bulk_ids(request) == ids

    def test_cap_error_names_the_callers_field(self):
        request = _make_post_request({"subscription_ids": ["a", "b"]})
        with pytest.raises(BulkIdsTooMany) as excinfo:
            parse_bulk_ids(request, field="subscription_ids", max_count=1)
        assert excinfo.value.field == "subscription_ids"
