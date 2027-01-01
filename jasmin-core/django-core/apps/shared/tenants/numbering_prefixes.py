"""What the prefixes of the numbered documents may be.

The settings endpoint sets the raw values and saves without the serializer, so
the serializer's own checks never run on them.
"""

from __future__ import annotations

from typing import Any

from .errors import (
    EmptyNumberingPrefix,
    NumberingPrefixesEqual,
    NumberingPrefixTooLong,
)
from .models import TenantSettings

# The prefixes each year-based setting puts the year behind.
YEARLY_NUMBERED_PREFIXES: dict[str, tuple[str, ...]] = {
    "order_numbers_start_new_at_year_change": ("order_number_prefix",),
    "delivery_note_numbers_start_new_at_year_change": ("delivery_note_number_prefix",),
    "invoice_numbers_start_new_at_year_change": (
        "invoice_number_prefix",
        "correction_invoice_number_prefix",
    ),
}
# The documents' ``prefix`` holds ten characters, and "-2026" takes five.
MAX_YEARLY_PREFIX_LENGTH = 5


def refuse_empty_prefixes(new_settings_data: dict[str, Any]) -> None:
    """A prefix labels a legal document: without the correction prefix, say,
    stornos would be numbered 1, 2, 3… beside invoices called "RE-"."""
    for prefix_fields in YEARLY_NUMBERED_PREFIXES.values():
        for prefix_field in prefix_fields:
            if prefix_field not in new_settings_data:
                continue
            value = new_settings_data[prefix_field]
            if value is None or str(value).strip() == "":
                raise EmptyNumberingPrefix(
                    f"'{prefix_field}' cannot be empty — document "
                    "numbers must carry a prefix.",
                    field=prefix_field,
                )


def refuse_unusable_changes(
    current_settings: TenantSettings | None, new_settings_data: dict[str, Any]
) -> None:
    """Refuse a prefix too long for yearly numbering, and the same one for
    invoices and cancellations.

    Only a change is judged: the settings page sends every field back with each
    save, and a farm that already stores such a prefix must be able to save the
    others.
    """
    stored = current_settings or TenantSettings()

    def saved(field: str) -> Any:
        return new_settings_data.get(field, getattr(stored, field))

    def is_changed(*fields: str) -> bool:
        return any(saved(field) != getattr(stored, field) for field in fields)

    for year_field, prefix_fields in YEARLY_NUMBERED_PREFIXES.items():
        for prefix_field in prefix_fields:
            if (
                is_changed(year_field, prefix_field)
                and saved(year_field)
                and len(str(saved(prefix_field))) > MAX_YEARLY_PREFIX_LENGTH
            ):
                raise NumberingPrefixTooLong(
                    f"'{prefix_field}' may have at most "
                    f"{MAX_YEARLY_PREFIX_LENGTH} characters with yearly numbering.",
                    field=prefix_field,
                    details={
                        "prefix": str(saved(prefix_field)),
                        "max_length": MAX_YEARLY_PREFIX_LENGTH,
                    },
                )

    invoice_prefixes = YEARLY_NUMBERED_PREFIXES[
        "invoice_numbers_start_new_at_year_change"
    ]
    if is_changed(*invoice_prefixes) and (
        len({str(saved(field)).strip() for field in invoice_prefixes}) == 1
    ):
        raise NumberingPrefixesEqual(
            "Invoices and cancellations need different prefixes.",
            field="correction_invoice_number_prefix",
        )
