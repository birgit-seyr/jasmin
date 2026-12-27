"""``core.exception_handler`` answers a model's refusal (Django's
``ValidationError``) in the shape of a serializer's: the reason as ``message``,
``field`` when exactly one field is refused, every message in ``details``."""

from __future__ import annotations

from django.core.exceptions import ValidationError

from core.exception_handler import jasmin_exception_handler


def _answer(exc: ValidationError) -> dict:
    response = jasmin_exception_handler(exc, {})
    assert response is not None
    assert response.status_code == 400
    assert response.data["code"] == "validation_error"
    return response.data


def test_a_refused_field_is_named_with_its_reason():
    answer = _answer(ValidationError({"storage": "Storage is required."}))

    assert answer["message"] == "Storage is required."
    assert answer["field"] == "storage"
    assert answer["details"] == {"storage": ["Storage is required."]}


def test_two_refused_fields_name_neither():
    answer = _answer(
        ValidationError(
            {"year": "Year is required.", "storage": "Storage is required."}
        )
    )

    assert answer["message"] == "Year is required."
    assert "field" not in answer
    assert set(answer["details"]) == {"year", "storage"}


def test_a_refusal_of_the_whole_record_names_no_field():
    answer = _answer(ValidationError({"__all__": ["The periods overlap."]}))

    assert answer["message"] == "The periods overlap."
    assert "field" not in answer


def test_a_refusal_without_fields_keeps_its_message():
    answer = _answer(ValidationError("The periods overlap."))

    assert answer["message"] == "The periods overlap."
    assert "field" not in answer
    assert answer["details"] == {"_errors": ["The periods overlap."]}
