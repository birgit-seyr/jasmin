"""Public tenant-URL / tenant-name resolution helpers.

Every tenant-facing email flow (invitations, password reset, GDPR deletion,
member notifications) needs two things off the current tenant: the base URL of
its React frontend (to build accept/reset/review links) and its human-readable
name (for the email greeting/footer). Both resolve in a request as well as
under ``schema_context``.

This module is the single public home for both, in the always-shared layer,
so any app — including ``apps.commissioning`` under the one-way isolation
rule — can import them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from apps.shared.tenants.models import Tenant


def current_tenant() -> Tenant | None:
    """The tenant the connection is on, or None when its schema has none.

    A request carries the tenant itself. Under ``schema_context`` — Huey
    tasks, management commands — the connection holds a ``FakeTenant`` with
    only the schema name, so the tenant is looked up by it.
    """
    from apps.shared.tenants.models import Tenant
    from core.tenant_db import connection

    tenant = connection.tenant
    if isinstance(tenant, Tenant):
        return tenant
    return Tenant.objects.filter(schema_name=connection.schema_name).first()


def frontend_base_url(tenant: Any = None) -> str:
    """Base URL of the React frontend for ``tenant`` (default: the current one).

    Built from the tenant's primary domain, or any of its domains when none is
    primary. Under ``schema_context`` — Huey tasks, management commands — the
    tenant is a ``FakeTenant`` carrying only ``schema_name``, so its domains are
    looked up by schema name. ``FRONTEND_BASE_URL`` is the last fallback, for a
    tenant without any domain row; ``""`` where a host application sets none.

    Not cached: the lookup is one indexed query per link, links are built per
    email, and a per-process cache would keep serving a domain the super-admin
    has since changed until the worker restarts.
    """
    from django.conf import settings

    fallback = getattr(settings, "FRONTEND_BASE_URL", "")
    domain = _primary_domain(tenant)
    if not domain:
        return fallback
    if not settings.DEBUG:
        return f"https://{domain}"
    return f"http://{_with_dev_port(domain, fallback)}"


def _with_dev_port(domain: str, frontend_base_url: str) -> str:
    """``domain`` with the port of ``frontend_base_url`` when it has none of its
    own. The dev gateway serves every tenant domain on that port (3000), so a
    bare ``e2e.localhost`` link would miss it."""
    if urlsplit(f"//{domain}").port is not None:
        return domain
    port = urlsplit(frontend_base_url).port
    return f"{domain}:{port}" if port is not None else domain


def _primary_domain(tenant: Any) -> str | None:
    from django_tenants.utils import get_tenant_domain_model

    from core.tenant_db import connection

    if tenant is None:
        tenant = connection.tenant
    domains = getattr(tenant, "domains", None)
    if domains is None:
        schema_name = getattr(tenant, "schema_name", None)
        if not schema_name:
            return None
        # The domain table lives in the public schema, which is on every tenant
        # schema's search path, so this resolves from inside any tenant.
        domains = get_tenant_domain_model().objects.filter(
            tenant__schema_name=schema_name
        )
    return (
        domains.order_by("-is_primary", "pk").values_list("domain", flat=True).first()
    )


def tenant_name() -> str:
    """Human-readable name of the current tenant, or ``""`` when unresolved."""
    tenant = current_tenant()
    return "" if tenant is None else tenant.name
