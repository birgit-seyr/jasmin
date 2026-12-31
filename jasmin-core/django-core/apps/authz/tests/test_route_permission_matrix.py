"""Per-viewset (route × verb × role) HTTP permission matrix.

The unit tests in ``test_permission_matrix.py`` prove the role *helper*
classes (``IsStaff``, ``IsOffice`` etc.) admit the right roles. This
file proves the *wiring* — that each viewset actually applies the
correct helper for each verb. A future refactor that drops
``RolePermissionsMixin`` from one viewset, or that flips
``read_permission`` / ``write_permission``, will surface here.

Each row in :data:`MATRIX` is::

    (path, method, role, expected_category)

where ``role`` is one persona — ``"anon"``, ``"member"``, ``"customer"``,
``"office"``, ``"admin"``, ``"management"``, ``"staff"`` or ``"gardener"``, each a
user with that single role — and the expected category is one of:

  - ``"ok"``    → 2xx (request passed permission + completed)
  - ``"deny"``  → 401 / 403 (rejected by auth or permission)
  - ``"4xx"``   → any non-deny client error (400/404/405) — used when
                  we want to assert "not denied" without setting up
                  valid request bodies for every endpoint

We use ``force_authenticate`` (not real JWT) because the JWT layer is
already covered by ``apps/shared/tenants/tests/test_viewset_isolation_matrix.py``.

A path may carry a query string (``"/api/…/?year=2025"``) for a read that
needs parameters to answer 200.

Two cautions when adding rows:

``"4xx"`` is the weakest assertion here. ``check_route`` fails a row whose path
resolves to no view, so a mistyped path cannot 404 into it, but a path that
resolves to the wrong view still can — a row meant to prove "this role is no
longer denied" then passes while testing nothing.

Each persona holds one role only. An ``office`` persona that also held ``admin``
would pass every admin-only gate as "office ok".

Rows for ``staff`` / ``gardener`` earn their keep. Neither role existed in this
matrix for a long time, and that blind spot is why read-only GET ``@action``
endpoints could sit behind ``write_permission`` — refusing exactly those two
roles on pages they are allowed to open — without any test noticing. The crew
rows for every other viewset whose read and write gates differ live in
``test_route_permission_matrix_crew.py``, which runs them through
``check_route`` as well.
"""

from __future__ import annotations

from urllib.parse import urlsplit

import pytest
from django.urls import Resolver404, resolve
from rest_framework.test import APIClient

from apps.commissioning.tests.factories import JasminUserFactory

pytestmark = pytest.mark.django_db


def _category(status_code: int) -> str:
    if 200 <= status_code < 300:
        return "ok"
    if status_code in (401, 403):
        return "deny"
    return "4xx"


# (path, method, role, expected_category)
MATRIX: list[tuple[str, str, str, str]] = [
    # ------- Members (OfficeOrMember read; Office write via enforce_privileged) -------
    ("/api/commissioning/members/", "get", "anon", "deny"),
    # Members CAN list members — the queryset is row-scoped to their own
    # Member row by ``scope_to_member`` (see _build_member_queryset).
    ("/api/commissioning/members/", "get", "member", "ok"),
    ("/api/commissioning/members/", "get", "office", "ok"),
    ("/api/commissioning/members/", "get", "admin", "ok"),
    # The board includes the office; a customer is not in the members read gate.
    ("/api/commissioning/members/", "get", "management", "ok"),
    ("/api/commissioning/members/", "get", "customer", "deny"),
    # POST: IsOfficeOrMember lets the member pass the permission layer, but
    # ``enforce_privileged`` inside ``create()`` blocks non-office writers.
    ("/api/commissioning/members/", "post", "member", "deny"),
    # The empty body clears the permission layer and is then refused by the
    # create-path identity floor, so this lands in "4xx" like the other POSTs
    # the harness sends no valid body for. It still proves office is not denied.
    ("/api/commissioning/members/", "post", "office", "4xx"),
    ("/api/commissioning/members/", "post", "management", "4xx"),
    # The crew tier is in neither gate.
    ("/api/commissioning/members/", "get", "staff", "deny"),
    ("/api/commissioning/members/", "get", "gardener", "deny"),
    ("/api/commissioning/members/", "post", "staff", "deny"),
    ("/api/commissioning/members/", "post", "gardener", "deny"),
    # ------- Subscriptions / Abos (OfficeOrMember read, Office write) -------
    ("/api/commissioning/abos/", "get", "anon", "deny"),
    # Members CAN list abos — the queryset is row-scoped to their own
    # subscriptions by ``apps.authz.scoping`` (verified elsewhere).
    ("/api/commissioning/abos/", "get", "member", "ok"),
    ("/api/commissioning/abos/", "get", "office", "ok"),
    ("/api/commissioning/abos/", "get", "management", "ok"),
    ("/api/commissioning/abos/", "get", "customer", "deny"),
    # Member-owned data: the crew tier, without a member profile, has none.
    ("/api/commissioning/abos/", "get", "staff", "deny"),
    ("/api/commissioning/abos/", "get", "gardener", "deny"),
    ("/api/commissioning/abos/", "post", "staff", "deny"),
    ("/api/commissioning/abos/", "post", "gardener", "deny"),
    # Office-only writes: a member reads their own subscriptions and changes
    # none. The detail rows name an unknown pk; permissions run before the lookup.
    ("/api/commissioning/abos/", "post", "member", "deny"),
    ("/api/commissioning/abos/unknown/", "patch", "member", "deny"),
    ("/api/commissioning/abos/unknown/", "delete", "member", "deny"),
    ("/api/commissioning/abos/", "post", "office", "4xx"),
    # ------- Billing profiles (OfficeOrMember read, Office write) -------
    ("/api/payments/billing_profiles/", "get", "anon", "deny"),
    ("/api/payments/billing_profiles/", "get", "member", "ok"),
    ("/api/payments/billing_profiles/", "get", "office", "ok"),
    ("/api/payments/billing_profiles/", "post", "member", "deny"),
    ("/api/payments/billing_profiles/", "post", "office", "4xx"),
    ("/api/payments/billing_profiles/", "get", "staff", "deny"),
    ("/api/payments/billing_profiles/", "get", "gardener", "deny"),
    ("/api/payments/billing_profiles/", "post", "staff", "deny"),
    ("/api/payments/billing_profiles/", "post", "gardener", "deny"),
    # ------- Charge schedules (OfficeOrMember read; ReadOnlyModelViewSet) -------
    ("/api/payments/charge_schedules/", "get", "anon", "deny"),
    ("/api/payments/charge_schedules/", "get", "member", "ok"),
    ("/api/payments/charge_schedules/", "get", "office", "ok"),
    ("/api/payments/charge_schedules/", "get", "staff", "deny"),
    ("/api/payments/charge_schedules/", "get", "gardener", "deny"),
    # POST on the list is method-not-allowed (405) — categorised as "4xx"
    # because the failure is not a permission denial.
    ("/api/payments/charge_schedules/", "post", "office", "4xx"),
    # ``regenerate`` is the viewset's one write, behind the Office gate.
    ("/api/payments/charge_schedules/regenerate/", "post", "staff", "deny"),
    ("/api/payments/charge_schedules/regenerate/", "post", "gardener", "deny"),
    ("/api/payments/charge_schedules/regenerate/", "post", "office", "ok"),
    # ------- Billing runs (Office read+write) -------
    # Closed to the crew on purpose: the serializer hands out a signed link to
    # the SEPA file with every debited member's IBAN (see BillingRunViewSet).
    ("/api/payments/billing_runs/", "get", "anon", "deny"),
    ("/api/payments/billing_runs/", "get", "member", "deny"),
    ("/api/payments/billing_runs/", "get", "office", "ok"),
    ("/api/payments/billing_runs/", "post", "member", "deny"),
    ("/api/payments/billing_runs/", "post", "office", "4xx"),
    ("/api/payments/billing_runs/", "get", "management", "ok"),
    ("/api/payments/billing_runs/", "get", "staff", "deny"),
    ("/api/payments/billing_runs/", "get", "gardener", "deny"),
    ("/api/payments/billing_runs/", "get", "customer", "deny"),
    # ------- Notification email templates (Admin read+write) -------
    ("/api/notifications/email-templates/", "get", "anon", "deny"),
    ("/api/notifications/email-templates/", "get", "member", "deny"),
    ("/api/notifications/email-templates/", "get", "office", "deny"),
    ("/api/notifications/email-templates/", "get", "management", "deny"),
    ("/api/notifications/email-templates/", "get", "admin", "ok"),
    # ------- Erasure and data requests (Office) -------
    # The rows with an unknown id are a 404 past the permission layer. Approving,
    # erasing and the data export ask for a step-up token the harness has none
    # of, so their answers don't tell the roles apart; ``apps/gdpr/tests`` has
    # them.
    ("/api/gdpr/admin/pending-deletions/", "get", "anon", "deny"),
    ("/api/gdpr/admin/pending-deletions/", "get", "member", "deny"),
    ("/api/gdpr/admin/pending-deletions/", "get", "customer", "deny"),
    ("/api/gdpr/admin/pending-deletions/", "get", "staff", "deny"),
    ("/api/gdpr/admin/pending-deletions/", "get", "gardener", "deny"),
    ("/api/gdpr/admin/pending-deletions/", "get", "office", "ok"),
    ("/api/gdpr/admin/pending-deletions/", "get", "management", "ok"),
    ("/api/gdpr/admin/pending-deletions/", "get", "admin", "ok"),
    ("/api/gdpr/admin/decided-deletions/", "get", "staff", "deny"),
    ("/api/gdpr/admin/decided-deletions/", "get", "office", "ok"),
    ("/api/gdpr/admin/decided-deletions/", "get", "management", "ok"),
    ("/api/gdpr/admin/pending-deletions/unknown/preview/", "get", "staff", "deny"),
    ("/api/gdpr/admin/pending-deletions/unknown/preview/", "get", "office", "4xx"),
    ("/api/gdpr/admin/preview-deletion/unknown/", "get", "staff", "deny"),
    ("/api/gdpr/admin/preview-deletion/unknown/", "get", "office", "4xx"),
    ("/api/gdpr/admin/reject-deletion/unknown/", "post", "staff", "deny"),
    ("/api/gdpr/admin/reject-deletion/unknown/", "post", "office", "4xx"),
    # ------- Deletion log and record of processing activities (Admin) -------
    ("/api/gdpr/deletion-log/", "get", "office", "deny"),
    ("/api/gdpr/deletion-log/", "get", "management", "deny"),
    ("/api/gdpr/deletion-log/", "get", "admin", "ok"),
    ("/api/gdpr/processing-activities/", "get", "office", "deny"),
    ("/api/gdpr/processing-activities/", "get", "management", "deny"),
    # ------- Crate contents (StaffOrCustomer read, Office write) -------
    # "4xx": the list needs query params the harness does not send.
    ("/api/commissioning/crate_contents/", "get", "customer", "4xx"),
    ("/api/commissioning/crate_contents/", "get", "staff", "4xx"),
    ("/api/commissioning/crate_contents/", "get", "member", "deny"),
    # A crate line write carries its price and rabatt, so a customer reads their
    # own lines but never writes them. Office "4xx": the empty body is refused
    # after the permission layer let it through.
    ("/api/commissioning/crate_contents/", "post", "customer", "deny"),
    ("/api/commissioning/crate_contents/", "post", "staff", "deny"),
    ("/api/commissioning/crate_contents/", "post", "gardener", "deny"),
    ("/api/commissioning/crate_contents/", "post", "office", "4xx"),
    # ------- Organic purchases (Staff read) -------
    # "4xx": the date range is required and the harness sends none.
    ("/api/commissioning/organic_purchases/", "get", "member", "deny"),
    ("/api/commissioning/organic_purchases/", "get", "staff", "4xx"),
    # ------- Finalized share contents (Staff read, Office write) -------
    # The office plans and finalizes the share contents members get in their
    # box; the crew reads them but never adds, changes or deletes one. The
    # detail rows name an unknown pk: permissions run in ``initial()`` before
    # ``get_object()``, so a crew role is denied before the lookup. Office and
    # management "4xx": past the permission layer, the empty POST body is
    # refused and the unknown pk is a 404.
    ("/api/commissioning/share_contents/", "get", "gardener", "ok"),
    ("/api/commissioning/share_contents/", "get", "staff", "ok"),
    ("/api/commissioning/share_contents/", "get", "management", "ok"),
    ("/api/commissioning/share_contents/", "post", "gardener", "deny"),
    ("/api/commissioning/share_contents/", "post", "staff", "deny"),
    ("/api/commissioning/share_contents/", "post", "management", "4xx"),
    ("/api/commissioning/share_contents/", "post", "office", "4xx"),
    ("/api/commissioning/share_contents/unknown/", "patch", "gardener", "deny"),
    ("/api/commissioning/share_contents/unknown/", "patch", "staff", "deny"),
    ("/api/commissioning/share_contents/unknown/", "patch", "management", "4xx"),
    ("/api/commissioning/share_contents/unknown/", "patch", "office", "4xx"),
    ("/api/commissioning/share_contents/unknown/", "delete", "gardener", "deny"),
    ("/api/commissioning/share_contents/unknown/", "delete", "staff", "deny"),
    ("/api/commissioning/share_contents/unknown/", "delete", "management", "4xx"),
    ("/api/commissioning/share_contents/unknown/", "delete", "office", "4xx"),
    # ------- Read-only GET @actions declared in ``read_actions`` -------
    # A custom @action takes ``write_permission`` unless the viewset names it
    # in ``read_actions``. These all sit on viewsets whose read gate is
    # IsStaff, behind pages already gated on isStaff, so staff and gardener
    # must reach them. "4xx" rather than "ok" because each requires query
    # params the harness does not send — the point is that they are NOT denied.
    ("/api/staff/weekly_plan/grid/", "get", "anon", "deny"),
    ("/api/staff/weekly_plan/grid/", "get", "staff", "4xx"),
    ("/api/staff/weekly_plan/grid/", "get", "gardener", "4xx"),
    ("/api/commissioning/packing_list/boxes_matrix/", "get", "staff", "4xx"),
    ("/api/commissioning/packing_list/boxes_matrix/", "get", "gardener", "4xx"),
    ("/api/commissioning/packing_list/member_amounts/", "get", "staff", "4xx"),
    ("/api/commissioning/share_delivery_details/matrix/", "get", "staff", "4xx"),
    (
        "/api/commissioning/shares/get_days/?year=2026&delivery_week=15",
        "get",
        "staff",
        "ok",
    ),
    ("/api/commissioning/shares/export_csv/", "get", "staff", "4xx"),
    ("/api/commissioning/default_share_contents/bulk_list/", "get", "staff", "4xx"),
    # "ok" rather than "4xx": this one needs no query params, so staff get a
    # real 200 — the strongest form of "the gate no longer refuses them".
    (
        "/api/commissioning/default_share_contents/subscriber_counts/",
        "get",
        "staff",
        "ok",
    ),
    # box_combination_matrix has a gate of its own: the crew reads the
    # whole-tenant tour/station x box matrix, which the viewset's read gate
    # (office or member) would refuse them, and a member doesn't, whom that
    # gate would admit. Pin both sides.
    (
        "/api/commissioning/share_delivery/box_combination_matrix/",
        "get",
        "staff",
        "4xx",
    ),
    (
        "/api/commissioning/share_delivery/box_combination_matrix/",
        "get",
        "member",
        "deny",
    ),
    # ------- GET @actions that are office-only ON PURPOSE -------
    # These stay on ``write_permission`` and must never be added to
    # ``read_actions``: their viewsets have member-inclusive read gates, so
    # routing them through ``read_permission`` would hand bulk personal data
    # to member-role callers. A blanket "GET is a read" refactor breaks these
    # rows rather than shipping the leak quietly.
    ("/api/commissioning/members/export_csv/", "get", "member", "deny"),
    ("/api/commissioning/members/export_csv/", "get", "staff", "deny"),
    # Detail route: permissions run in ``initial()`` before the handler calls
    # ``get_object()``, so the pk never resolves and the 403 lands first.
    ("/api/commissioning/members/does-not-exist/emails/", "get", "member", "deny"),
    ("/api/payments/billing_profiles/mandate_status/", "get", "member", "deny"),
    ("/api/payments/billing_profiles/mandate_status/", "get", "staff", "deny"),
    ("/api/payments/charge_schedules/income_by_month/", "get", "member", "deny"),
    ("/api/payments/charge_schedules/income_by_month/", "get", "staff", "deny"),
]


PERSONAS = (
    "member",
    "customer",
    "office",
    "admin",
    "management",
    "staff",
    "gardener",
)


def _user_for_role(role: str):
    if role == "anon":
        return None
    if role in PERSONAS:
        return JasminUserFactory(roles=[role])
    raise ValueError(f"unknown role: {role}")


def check_route(path: str, method: str, role: str, expected: str) -> None:
    """Send ``method`` to ``path`` as ``role`` and assert the outcome category."""
    try:
        resolve(urlsplit(path).path)
    except Resolver404:
        pytest.fail(f"{path} resolves to no view; its 404 would pass as '4xx'.")

    user = _user_for_role(role)
    client = APIClient()
    if user is not None:
        client.force_authenticate(user=user)

    if method == "get":
        resp = client.get(path)
    elif method == "post":
        resp = client.post(path, data={}, format="json")
    elif method == "patch":
        resp = client.patch(path, data={}, format="json")
    elif method == "delete":
        resp = client.delete(path)
    else:
        raise ValueError(f"unsupported method: {method}")

    actual = _category(resp.status_code)
    assert actual == expected, (
        f"{method.upper()} {path} as {role!r}: got HTTP {resp.status_code} "
        f"({actual!r}), expected category {expected!r}. "
        f"Body head: {resp.content[:200]!r}"
    )


@pytest.mark.parametrize("path,method,role,expected", MATRIX)
def test_route_permission_matrix(tenant, path, method, role, expected):
    check_route(path, method, role, expected)
