"""Shared object-lookup helper for viewsets/views.

``get_or_404`` is the single "fetch a row by id or raise a canonical domain
error" primitive — use it instead of hand-rolled ``try``/``DoesNotExist`` →
raise blocks or DRF ``get_object_or_404`` (which produces a non-canonical
``{"detail": ...}`` body).

The raised exceptions are ``core.errors.JasminError`` subclasses, so the DRF
exception handler renders them as the structured Jasmin error body — callers
must NOT wrap this in ``try``/``except``.
"""

from __future__ import annotations

from typing import Any

from django.db.models import Model, QuerySet

from core.errors import BadRequestError, JasminError


def get_or_404[M: Model](
    model: type[M],
    obj_id: Any,
    label: str,
    *,
    error_cls: type[JasminError],
    queryset: QuerySet[M] | None = None,
) -> M:
    """Return ``model.objects.get(id=obj_id)`` or raise a canonical domain error.

    Raises ``BadRequestError`` (code ``required_field.missing``,
    ``field=<label>`` snake-cased) when ``obj_id`` is falsy, and ``error_cls`` —
    a dedicated ``errors.py`` subclass such as ``OrderNotFound``, whose fixed
    ``code`` the locale files translate — when the row does not exist. Pass
    ``queryset`` to fetch through a pre-built queryset (e.g. one carrying
    ``select_related``) while still keying on ``id``.
    """
    if not obj_id:
        raise BadRequestError(
            f"{label} id is required",
            code="required_field.missing",
            field=label.lower().replace(" ", "_"),
        )
    source = queryset if queryset is not None else model.objects
    try:
        return source.get(id=obj_id)
    except model.DoesNotExist as exc:
        raise error_cls(f"{label} not found", details={"id": str(obj_id)}) from exc
