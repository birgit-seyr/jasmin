"""Email template registry — single source of truth for tenant-editable
email templates.

Each entry maps a stable ``slug`` (used by code, by the API, and by the
React editor) to:

    label             Human-readable name shown in the admin UI.
    description       One-line explanation of when this email is sent.
    default_template  Path of the on-disk Django template used as the
                      shipped default. Rendered with the full Django
                      template engine.
    default_subject   Default subject line; tenants may override.
    variables         List of EmailVariable entries describing each
                      placeholder available to this template.
    sample            Sample context used to render a realistic test-send /
                      i18n snapshot (every {{var}} placeholder populated).

Slugs are namespaced by app: ``accounts.invitation``, ``commissioning.offer``.
Each namespace's specs live in the module of that name; ``REGISTRY`` joins
them in the order below, and within a UI category the specs keep that order.

NOTE: defaults are rendered via Django's template engine (full power, since
they are authored by us). Tenant overrides are rendered via the safe
Mustache-style renderer in ``apps.notifications.template_renderer`` —
``{{var.path}}`` substitutions only, no logic, no filters.
"""

from __future__ import annotations

from apps.notifications.template_spec import CATEGORY_ORDER, EmailTemplateSpec

from .accounts import ACCOUNTS_SPECS
from .commissioning import COMMISSIONING_SPECS
from .gdpr import GDPR_SPECS
from .payments import PAYMENTS_SPECS
from .tenants import TENANTS_SPECS

REGISTRY: dict[str, EmailTemplateSpec] = {
    **ACCOUNTS_SPECS,
    **COMMISSIONING_SPECS,
    **PAYMENTS_SPECS,
    **GDPR_SPECS,
    **TENANTS_SPECS,
}


def get_spec(slug: str) -> EmailTemplateSpec:
    """Look up a template spec by slug. Raises KeyError if unknown."""
    return REGISTRY[slug]


def all_specs() -> list[EmailTemplateSpec]:
    """Every spec, by category, then in ``REGISTRY`` order: the order they go out."""
    order = {c: i for i, c in enumerate(CATEGORY_ORDER)}
    return sorted(
        REGISTRY.values(),
        key=lambda s: order.get(s.category, len(CATEGORY_ORDER)),
    )
