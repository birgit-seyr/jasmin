"""A JSON body over the ceiling is refused before it is parsed.

DRF reads a JSON body itself, so Django's upload limits never apply to it, and
parsing costs many times the body's length in memory.
"""

from __future__ import annotations

from io import BytesIO
from unittest.mock import patch

import pytest
from django.test import override_settings
from rest_framework.settings import api_settings
from rest_framework.test import APIClient

from core.errors import RequestBodyTooLarge
from core.parsers import SizeLimitedJSONParser


def test_the_api_parses_json_with_the_size_limited_parser():
    assert SizeLimitedJSONParser in api_settings.DEFAULT_PARSER_CLASSES


@override_settings(JSON_BODY_MAX_BYTES=20)
def test_a_body_up_to_the_ceiling_is_parsed():
    body = b'{"amount": "12.50"}'
    assert len(body) <= 20

    assert SizeLimitedJSONParser().parse(BytesIO(body)) == {"amount": "12.50"}


@override_settings(JSON_BODY_MAX_BYTES=20)
def test_a_body_over_the_ceiling_is_refused_unparsed():
    body = b"[" + b"[]," * 10 + b"[]]"

    with patch("rest_framework.parsers.json.load") as json_load:
        with pytest.raises(RequestBodyTooLarge) as refusal:
            SizeLimitedJSONParser().parse(BytesIO(body))

    json_load.assert_not_called()
    assert refusal.value.details == {"max_bytes": 20}


@pytest.mark.django_db
@override_settings(JSON_BODY_MAX_BYTES=200)
def test_an_anonymous_oversized_login_gets_a_413(tenant):
    response = APIClient().post(
        "/api/auth/login/",
        data={"email": "someone@example.com", "password": "x" * 300},
        format="json",
    )

    assert response.status_code == 413
    assert response.data["code"] == "request.body_too_large"
