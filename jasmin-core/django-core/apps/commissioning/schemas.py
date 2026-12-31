"""
OpenAPI schema definitions for the commissioning app.
"""

from apps.shared.openapi_params import catalogue_parameter

from .utils.query_params import PARAM_CATALOGUE


def catalogue_param(name, *, description=None, required=False, **overrides):
    """Build an OpenApiParameter from PARAM_CATALOGUE[name] — single source of
    truth for the param's type/enum/default, description and examples.
    ``overrides`` win (e.g. a per-endpoint ``description``).

    Thin binding of the generic helper in :mod:`apps.shared.openapi_params` to
    the commissioning catalogue."""
    return catalogue_parameter(
        name,
        PARAM_CATALOGUE,
        description=description,
        required=required,
        **overrides,
    )


# DATE_FROM / DATE_TO — the required date-range pair shared by the export
# endpoints. Derived from the catalogue that validates them, so the documented
# type is the enforced one: a ``date``, parsed from YYYY-MM-DD.
EXPORT_DATE_RANGE_PARAMETERS = [
    catalogue_param(
        "date_from",
        required=True,
        description="Start date (YYYY-MM-DD)",
    ),
    catalogue_param(
        "date_to",
        required=True,
        description="End date (YYYY-MM-DD)",
    ),
]
