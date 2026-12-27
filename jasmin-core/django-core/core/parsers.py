"""Request parsers of the API."""

from __future__ import annotations

from collections.abc import Mapping
from io import BytesIO
from typing import IO, Any

from django.conf import settings
from rest_framework.parsers import JSONParser

from core.errors import RequestBodyTooLarge

# Far above any body the app sends: its JSON carries rows and text, and files go
# as multipart. A ``JSON_BODY_MAX_BYTES`` setting overrides it.
DEFAULT_JSON_BODY_MAX_BYTES = 5 * 1024 * 1024


class SizeLimitedJSONParser(JSONParser):
    """DRF's JSON parser with a ceiling on the body.

    DRF reads the stream itself, so Django's ``DATA_UPLOAD_MAX_MEMORY_SIZE``
    never applies to a JSON body, and parsing costs far more memory than the
    body is long: a body of nested empty lists takes about 26 MB per MB. The
    read is bounded instead of trusting the declared length, and nothing is
    parsed once the body is over the ceiling.
    """

    def parse(
        self,
        stream: IO[Any],
        media_type: str | None = None,
        parser_context: Mapping[str, Any] | None = None,
    ) -> Any:
        max_bytes = getattr(
            settings, "JSON_BODY_MAX_BYTES", DEFAULT_JSON_BODY_MAX_BYTES
        )
        body = stream.read(max_bytes + 1)
        if len(body) > max_bytes:
            raise RequestBodyTooLarge(
                "The request body is too large.", details={"max_bytes": max_bytes}
            )
        return super().parse(BytesIO(body), media_type, parser_context)
