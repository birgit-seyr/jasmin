"""``core.exception_handler`` gives a DRF refusal of one field's value, which
another record already holds, the stable code ``data.value_taken``, so the
frontend can show it in the office's language; any other refusal keeps
``validation_error``."""

from __future__ import annotations

from rest_framework.exceptions import ErrorDetail, ValidationError

from core.exception_handler import jasmin_exception_handler


def _taken(message: str) -> ErrorDetail:
    return ErrorDetail(message, code="unique")


def test_a_taken_value_keeps_status_400_and_names_its_field():
    exc = ValidationError(
        {"article_number": [_taken("share article with this number already exists.")]}
    )

    response = jasmin_exception_handler(exc, {})

    assert response is not None
    assert response.status_code == 400
    assert response.data["code"] == "data.value_taken"
    assert response.data["field"] == "article_number"
    assert response.data["details"] == {
        "article_number": ["share article with this number already exists."]
    }


def test_a_taken_set_of_fields_stays_a_validation_error():
    exc = ValidationError(
        {"non_field_errors": [_taken("The fields year, week must make a unique set.")]}
    )

    response = jasmin_exception_handler(exc, {})

    assert response is not None
    assert response.data["code"] == "validation_error"
    assert "field" not in response.data


def test_two_taken_fields_stay_a_validation_error():
    exc = ValidationError(
        {
            "article_number": [
                _taken("share article with this number already exists.")
            ],
            "name": [_taken("share article with this name already exists.")],
        }
    )

    response = jasmin_exception_handler(exc, {})

    assert response is not None
    assert response.data["code"] == "validation_error"


def test_a_refusal_beside_a_taken_value_stays_a_validation_error():
    exc = ValidationError(
        {
            "article_number": [
                _taken("share article with this number already exists.")
            ],
            "name": [ErrorDetail("This field may not be blank.", code="blank")],
        }
    )

    response = jasmin_exception_handler(exc, {})

    assert response is not None
    assert response.data["code"] == "validation_error"
