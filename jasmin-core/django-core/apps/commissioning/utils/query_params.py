"""Central catalogue of the commissioning API's query parameters.

Every query parameter the API accepts is declared ONCE in ``PARAM_CATALOGUE``
with its type and bounds. Endpoints then validate by *naming* the params they
read — ``validate_query_params(request, required=[...], optional=[...])`` —
instead of re-deriving coercion/ranges at each call site.

The generic machinery (``ParamSpec``, coercion, the catalogue-driven
validator) lives in :mod:`apps.shared.query_params`; this module binds it to
the commissioning catalogue. See the shared module's docstring for the
per-kind validation depth (``int``/``date``/``bool``/``choice``/``str``).

This catalogue is the front door for QUERY params. ``parse_body_int_fields``
(in :mod:`.validation_utils`) covers POST-body int parsing, which the catalogue
does not model.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from rest_framework.request import Request

from apps.shared.query_params import (
    ISO_WEEK_PARAM,
    YEAR_PARAM,
    ParamSpec,
)
from apps.shared.query_params import (
    validate_query_params as _validate_against_catalogue,
)

from ..models.choices import ConsentKind, ShareOptions
from ..models.imports import ExternalCodeMapping, ShareImportBatch

# Single source of truth for the documentation model discriminator. Public so
# ``documentation_viewsets`` imports it instead of re-listing values.
DOCUMENTATION_MODELS = ("harvest", "purchase", "washamount", "cleanamount")

# The sources the documentation overview aggregates over. ``documentation_views``
# keys its source-to-model map by these, so both ends stay one list.
DOCUMENTATION_SOURCES = ("HARVEST", "PURCHASE", "WASTE")

# The groupings ``calculate_member_growth_statistics`` can truncate by — one
# per truncation it knows how to apply.
MEMBER_GROWTH_PERIODS = ("month", "week", "year")

# The largest tour and packing-station numbers the platform operates. Raise
# them when a tenant genuinely runs more; each has to stay within the range of
# the column it filters, which the catalogue test pins.
MAX_TOUR_NUMBER = 20
MAX_PACKING_STATION = 10


# Strict bool params (absent → ``None``, i.e. "not filtered"), with the
# description the schema documents them by.
_BOOL_PARAMS = {
    "is_trial": "Filter by trial status (true for trial, false for non-trial)",
    "include_next_week": "Include data from the following week",
    "is_preparation_lists": "Filter by short-term storage (preparation lists)",
    "current": "Filter for current prices (valid_until is null)",
    "get_price_info": "Include price information in response",
    "waiting_list_offer_declined_or_expired": (
        "true: only the unconfirmed subscriptions whose waiting-list offer was "
        "declined or expired; false: every subscription but those"
    ),
}
# The same, without a description: the name says it, or an endpoint adds one.
_UNDESCRIBED_BOOL_PARAMS = (
    "is_active",
    "is_packed_bulk",
    "for_tours",
    "for_stations",
    "physical",
    "virtual",
    "include_extra",
    "include_future",
    "future",
    "only_with_subscriptions",
    "on_waiting_list",
    "need_info_on_tours",
    "exclude_trial_members",
    "consent_withdrawn",
    "get_delivery_stations",
    "summed",
    "undo",
    "is_supplier",
    "is_sold_to_resellers",
    "is_seller",
    "is_reseller",
    "is_purchased",
    "is_harvest_share_article",
    "is_extra",
    "is_donation_recipient",
    "is_data_list",
    "is_active_supplier",
    "is_active_seller",
    "is_active_reseller",
    "is_active_donation_recipient",
    "has_orders_without_invoice",
    "physical_share_type_variations",
)

# FK-id references + free strings: STR ids (no coercion, no 500 risk).
# Catalogued for completeness; tighten to a ``choice``/existence check at the
# endpoint only where a 404 on an unknown value is genuinely wanted. Each with
# the description the schema documents it by.
_STR_PARAMS = {
    "share_type": "Share type ID (Jasmin ID format)",
    "share_type_variation": "Share type variation ID (Jasmin ID format)",
    "delivery_station": "Delivery station ID (Jasmin ID format)",
    "member": "Member ID (Jasmin ID format)",
    "share_article": "Share article ID (Jasmin ID format)",
    "reseller": "Reseller ID (Jasmin ID format)",
    "storage": "Storage ID (Jasmin ID format)",
    "offer_group": "Offer group ID (Jasmin ID format)",
    "invoice_id": "Invoice ID (Jasmin ID format)",
    "delivery_note_id": "Delivery note ID (Jasmin ID format)",
    "order_id": "Order ID (Jasmin ID format)",
    "seller": "Seller ID (Jasmin ID format)",
    "crate": "Crate ID (Jasmin ID format)",
    # FK to Crate — a STR id, not an enum
    "crate_type": "Crate type ID (Jasmin ID format)",
}
# The same, without a description: the name says it, or an endpoint adds one.
_UNDESCRIBED_STR_PARAMS = (
    "delivery_day",
    "share_type_variation_ids",
    "delivery_station_day",
    "locale",
    "virtual_variation",
    "physical_variation",
)

PARAM_CATALOGUE: dict[str, ParamSpec] = {
    # ---- week scope (int + range) ----
    # ``year`` and the ISO week come from the shared specs, so every app's
    # catalogue accepts the same values.
    "year": replace(
        YEAR_PARAM,
        description="Year (YYYY format)",
        examples=(("2024", 2024), ("2025", 2025)),
    ),
    "delivery_week": replace(
        ISO_WEEK_PARAM,
        examples=(("Week 1", 1), ("Week 26", 26), ("Week 52", 52)),
    ),
    "day_number": ParamSpec(
        "int",
        min_value=0,
        max_value=6,
        description="Day of the week (0=Monday, 6=Sunday)",
        examples=(("Monday", 0), ("Wednesday", 2), ("Sunday", 6)),
    ),
    "num_weeks": ParamSpec("int", min_value=1, max_value=104, default=52),
    "years_back": ParamSpec("int", min_value=0, max_value=50, default=2),
    # Tour number and packing-station number: parsed here, so every consumer
    # downstream takes the int this yields rather than re-coercing a string.
    # Bounded by the operating maxima above rather than by the column width:
    # both are queryset filters, so a number past anything the platform runs is
    # a typo, and unbounded it answers with an empty grid that reads as "no
    # rows here" instead of "no such tour".
    "tour": ParamSpec("int", min_value=0, max_value=MAX_TOUR_NUMBER),
    "packing_station": ParamSpec("int", min_value=0, max_value=MAX_PACKING_STATION),
    # ---- dates (YYYY-MM-DD) ----
    "active_at_date": ParamSpec(
        "date", description="Filter for records active at the given date (YYYY-MM-DD)"
    ),
    "active_at_date_or_future": ParamSpec(
        "date",
        description=(
            "Filter for records active at a specific date or starting in the future"
        ),
    ),
    "start_date": ParamSpec("date", description="Inclusive range start (YYYY-MM-DD)"),
    "end_date": ParamSpec("date", description="Inclusive range end (YYYY-MM-DD)"),
    "date_from": ParamSpec("date"),
    "date_to": ParamSpec("date"),
    "price_date": ParamSpec("date"),
    # ---- enums ----
    # Case-insensitive to match the POST/PATCH body, which upper-cases the
    # value before validating it: one spelling rule for the same enum wherever
    # it is sent, and the catalogue's own spelling comes back either way.
    "share_option": ParamSpec(
        "choice",
        choices=tuple(ShareOptions.values),
        case_insensitive=True,
        description="Share option (e.g. HARVEST_SHARE, CHICKEN_SHARE)",
    ),
    "model": ParamSpec("choice", choices=DOCUMENTATION_MODELS),
    # Which of a reseller row's two roles a DELETE means to drop. The service
    # branches on exactly these two values and does nothing for anything else,
    # so an unlisted value must be refused rather than silently no-op.
    "delete_context": ParamSpec("choice", choices=("sellers", "resellers")),
    # Enums sent under a generic wire name: the catalogue key says whose enum
    # it is, ``wire_name`` is what the client sends. Two endpoints can then
    # each close their own value set instead of sharing a free string.
    "consent_kind": ParamSpec(
        "choice", choices=tuple(ConsentKind.values), wire_name="kind"
    ),
    "mapping_kind": ParamSpec(
        "choice",
        choices=tuple(value for value, _label in ExternalCodeMapping.KIND_CHOICES),
        wire_name="kind",
    ),
    "import_batch_status": ParamSpec(
        "choice",
        choices=tuple(value for value, _label in ShareImportBatch.STATUS_CHOICES),
        wire_name="status",
    ),
    # Callers have always been free to send either case here, so the match
    # stays case-insensitive; the default lives here rather than at the call
    # site, so an absent AND an empty value land on the same documented value.
    "source": ParamSpec(
        "choice",
        choices=DOCUMENTATION_SOURCES,
        default="HARVEST",
        case_insensitive=True,
    ),
    "period": ParamSpec("choice", choices=MEMBER_GROWTH_PERIODS, default="month"),
    # ---- booleans (strict) ----
    # Action-style flags: absent means OFF, so the default lives here instead
    # of being re-derived as ``bool(params[...])`` at each call site.
    "is_past": ParamSpec(
        "bool",
        default=False,
        description=(
            "When true, includes archived/historical data. When false "
            "(default), delivery weeks more than about two months back are "
            "left out."
        ),
    ),
    "force": ParamSpec("bool", default=False),
    "joker": ParamSpec("bool", default=False),
    "donation_joker": ParamSpec("bool", default=False),
    # Filter-style flags: absent means "not filtered" (``None``).
    **{
        name: ParamSpec("bool", description=description)
        for name, description in _BOOL_PARAMS.items()
    },
    **{name: ParamSpec("bool") for name in _UNDESCRIBED_BOOL_PARAMS},
    # ---- FK-id references / free strings (passthrough) ----
    **{
        name: ParamSpec("str", description=description)
        for name, description in _STR_PARAMS.items()
    },
    **{name: ParamSpec("str") for name in _UNDESCRIBED_STR_PARAMS},
}


def validate_query_params(
    request: Request,
    *,
    required: list[str] | tuple[str, ...] = (),
    optional: list[str] | tuple[str, ...] = (),
) -> dict[str, Any]:
    """Validate the named query params against the central catalogue.

    Returns ``{name: parsed_value}``. A required-but-missing param → 400; a
    present value that fails its catalogue spec → 400 (``InvalidQueryParam``).
    Absent optional params return their catalogue ``default`` (usually ``None``).
    Naming a param that isn't catalogued raises ``KeyError`` (programmer
    error — add it to ``PARAM_CATALOGUE`` rather than reading it raw).
    """
    return _validate_against_catalogue(
        request, PARAM_CATALOGUE, required=required, optional=optional
    )
