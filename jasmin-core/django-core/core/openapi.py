"""drf-spectacular postprocessing hooks.

``collapse_doubled_request_suffix`` names request bodies and
``mark_sometimes_absent_fields_optional`` keeps a skipped field optional, see
their docstrings.

``inject_canonical_error_responses`` injects the canonical
``ErrorResponseSerializer`` shape (defined in
``core.serializers``) into every operation's ``responses`` dict for the
HTTP error codes that operation can realistically produce. This avoids
having to litter every viewset with explicit ``responses={400: ...,
401: ..., ...}`` declarations:

* **401** — added to every operation. The platform's default permission
  class is ``IsAuthenticated``; the few ``AllowAny`` endpoints
  (``/login/``, ``/register/``, ``/password-reset/*``, etc.) already
  declare their own response codes and the hook's ``setdefault`` won't
  overwrite them.
* **400** — added when the operation accepts a request body
  (``requestBody`` present in the schema). Mutations with no body
  (logout, refresh, idempotent regenerate, no-body admin actions,
  ``DELETE``…) have no validation surface to 400 on, so the rule
  doesn't apply.
* **403** — added to every mutation (POST/PATCH/PUT/DELETE). The codebase
  almost universally pairs writes with role-based permissions
  (``IsOffice`` / ``IsStaff`` / ``IsAdmin``), so a 403 is reachable.
* **404** — added when the URL has a path parameter (e.g.
  ``{id}``). DRF's ``get_object`` raises ``Http404`` for unknown ids,
  surfaced as 404 by ``core.exception_handler``.

Explicit declarations on individual ``@extend_schema`` decorators ALWAYS
win — the hook uses ``setdefault`` so it never clobbers a code the view
has already documented. Use explicit declarations when you need
non-canonical codes (``409`` for state conflicts, ``500`` for backup
script failures, ``504`` for timeouts, …).

Registered in ``config.settings.SPECTACULAR_SETTINGS.POSTPROCESSING_HOOKS``.
The lock-down test lives in
``apps/shared/tests/test_openapi_schema.py``.
"""

from __future__ import annotations

from typing import Any

# Reference to ``components/schemas/ErrorResponse``, which drf-spectacular
# generates from ``core.serializers.ErrorResponseSerializer`` because the views
# declare it in their ``@extend_schema`` responses.
_ERROR_RESPONSE_REF = {
    "content": {
        "application/json": {
            "schema": {"$ref": "#/components/schemas/ErrorResponse"},
        }
    },
    "description": "Error response.",
}


_MUTATION_METHODS = {"post", "put", "patch", "delete"}


def inject_canonical_error_responses(
    result: dict[str, Any],
    generator: Any,
    request: Any,
    public: bool,
) -> dict[str, Any]:
    """Add canonical 4xx error responses to every operation.

    Per-rule details are in the module docstring. Explicit declarations
    on a view (``@extend_schema(responses={...})``) take precedence —
    ``setdefault`` won't overwrite a code already present.
    """
    paths = result.get("paths") or {}
    for path, methods in paths.items():
        if not isinstance(methods, dict):
            continue
        path_has_param = "{" in path
        for method, op in methods.items():
            if not isinstance(op, dict):
                continue
            method_lower = method.lower()
            # Skip the OpenAPI bookkeeping keys (``parameters`` etc. at
            # the path level) — only HTTP-method keys carry operations.
            if method_lower not in {
                "get",
                "post",
                "put",
                "patch",
                "delete",
                "head",
                "options",
            }:
                continue
            responses = op.setdefault("responses", {})

            # 401 — every endpoint defaults to IsAuthenticated.
            responses.setdefault("401", _ERROR_RESPONSE_REF)

            # 400 — only for operations that accept a body. If you can't
            # send bad input, you can't 400.
            if op.get("requestBody"):
                responses.setdefault("400", _ERROR_RESPONSE_REF)

            # 403 — mutations almost always carry a role check.
            if method_lower in _MUTATION_METHODS:
                responses.setdefault("403", _ERROR_RESPONSE_REF)

            # 404 — endpoints with a path parameter ({id}, {pk}, {slug},
            # {token}, ...) can hit ``DoesNotExist``.
            if path_has_param:
                responses.setdefault("404", _ERROR_RESPONSE_REF)

    # Schema validation doesn't resolve references, so a missing component
    # would leave every reference above dangling unnoticed.
    if "ErrorResponse" not in result.get("components", {}).get("schemas", {}):
        raise RuntimeError(
            "No view declares ErrorResponseSerializer, so the ErrorResponse "
            "component the error responses point at is missing."
        )
    return result


_REQUEST_SUFFIX = "Request"
_SCHEMA_REF_PREFIX = "#/components/schemas/"


def collapse_doubled_request_suffix(
    result: dict[str, Any],
    generator: Any,
    request: Any,
    public: bool,
) -> dict[str, Any]:
    """Name a request body ``XRequest`` rather than ``XRequestRequest``.

    With ``COMPONENT_SPLIT_REQUEST`` every request body is named after its
    serializer plus ``Request``, which doubles the suffix of a serializer
    already named ``…RequestSerializer``. The single suffix is used only where
    no other component holds that name, and every reference follows.
    """
    schemas = result.get("components", {}).get("schemas", {})
    doubled = _REQUEST_SUFFIX * 2
    renames = {
        name: name.removesuffix(_REQUEST_SUFFIX)
        for name in schemas
        if name.endswith(doubled) and name.removesuffix(_REQUEST_SUFFIX) not in schemas
    }
    if not renames:
        return result
    for old, new in renames.items():
        schemas[new] = schemas.pop(old)
    result["components"]["schemas"] = dict(sorted(schemas.items()))
    _rewrite_refs(
        result,
        {
            _SCHEMA_REF_PREFIX + old: _SCHEMA_REF_PREFIX + new
            for old, new in renames.items()
        },
    )
    return result


def _rewrite_refs(node: Any, refs: dict[str, str]) -> None:
    """Replace every string in ``node`` that is a key of ``refs``: a ``$ref``
    and a discriminator mapping's value alike."""
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, str) and value in refs:
                node[key] = refs[value]
            else:
                _rewrite_refs(value, refs)
    elif isinstance(node, list):
        for item in node:
            _rewrite_refs(item, refs)


# Read-only fields a serializer leaves out of some rows (``SkipField``), by
# component. drf-spectacular lists every read-only field of a response as
# required.
SOMETIMES_ABSENT_FIELDS: dict[str, tuple[str, ...]] = {
    # Only with ``need_info_on_tours``.
    "SharesDeliveryDay": ("used_tours",),
    # The list's annotations, missing from a create's answer; the tour flag is
    # also hidden from anonymous readers.
    "DeliveryStationDay": (
        "delivery_station_short_name",
        "delivery_day_number",
        "tour_assignment_missing",
    ),
    # The list's annotations, missing from a create's answer.
    "Offer": ("share_article_name", "forecast_exists", "amount_ordered"),
    # Annotated only when the list is scoped by year, week or day.
    "Reseller": ("has_orders",),
    # The list's annotations, missing from a create's answer.
    "OfferGroup": ("reseller_names",),
    "ShareTypeVariationGrossPrice": ("share_type_variation_size",),
    "ShareDeliveryOverview": (
        "quantity",
        "share_type_variation_string",
        "delivery_week",
        "jokers_taken",
        "donation_jokers_taken",
    ),
}


def mark_sometimes_absent_fields_optional(
    result: dict[str, Any],
    generator: Any,
    request: Any,
    public: bool,
) -> dict[str, Any]:
    """Take each field of ``SOMETIMES_ABSENT_FIELDS`` out of its component's
    ``required``. A component missing from the schema fails the generation,
    so the table can't outlive a rename."""
    schemas = result["components"]["schemas"]
    for component, fields in SOMETIMES_ABSENT_FIELDS.items():
        schema = schemas[component]
        required = [name for name in schema.get("required", []) if name not in fields]
        if required:
            schema["required"] = required
        else:
            schema.pop("required", None)
    return result
