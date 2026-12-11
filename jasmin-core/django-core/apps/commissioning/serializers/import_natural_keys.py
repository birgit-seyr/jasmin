"""Natural-key lookups shared by the data-list import serializers.

An import row names its related rows by a human-readable key, never by DB id.
A key that resolves to nothing, or a row that names a record the import made
before, raises a coded error the row loop reports as that row's error.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.db.models import Value
from django.db.models.functions import Coalesce, Lower, Trim

from ..errors import MemberAlreadyImported, MemberNumberUnknown
from ..models import Member


def refuse_imported_member(
    attrs: Mapping[str, Any], identifying_fields: tuple[str, ...]
) -> None:
    """Raise ``MemberAlreadyImported`` when a member's ``identifying_fields``
    and birth date all equal the row's: text compared trimmed and
    case-insensitively, a blank cell matching an empty or missing value.

    ``Member.email`` isn't unique and a row may leave ``member_number`` blank,
    so nothing else stops a re-uploaded file from adding its members twice. A
    row with no identifying field is left to the identity check."""
    row_values = {
        f"normalized_{name}": str(attrs.get(name) or "").strip().lower()
        for name in identifying_fields
    }
    if not any(row_values.values()):
        return
    normalized = {
        f"normalized_{name}": Lower(Trim(Coalesce(name, Value(""))))
        for name in identifying_fields
    }
    if (
        Member.objects.filter(birth_date=attrs.get("birth_date"))
        .annotate(**normalized)
        .filter(**row_values)
        .exists()
    ):
        raise MemberAlreadyImported()


def resolve_member_by_number(number: int) -> Member:
    """The member carrying ``member_number``; ``MemberNumberUnknown`` if none."""
    member = Member.objects.filter(member_number=number).first()
    if member is None:
        raise MemberNumberUnknown(
            f"No member with number {number}.",
            field="member_number",
            details={"member_number": number},
        )
    return member
