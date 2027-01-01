"""Tests for :class:`TenantManagementViewSet` (super-admin tenant CRUD).

Why direct viewset dispatch instead of HTTP
-------------------------------------------
These endpoints live under ``PUBLIC_SCHEMA_URLCONF`` (= ``config.public_urls``),
so a normal ``APIClient.get("/api/super-admin/tenants/")`` against
``testserver`` would route through ``ROOT_URLCONF`` (= ``config.tenant_urls``)
and 404 — the super-admin URLs aren't mounted on tenant hosts.

Standing up a separate "public-host" Domain row plus middleware-switching
machinery just to exercise the viewset is overkill for unit-level coverage.
Instead we use ``APIRequestFactory + force_authenticate + viewset.as_view``,
which dispatches the action directly and skips both URL routing and
``TenantMainMiddleware``. The viewset itself enters the right schema with
``schema_context("public" | tenant_schema)`` inside each method, so callers
don't need to be on a particular schema.

Auth side-step: ``IsSuperAdmin`` checks ``request.user.is_super_admin``
(a JWT claim that ``SuperAdminJWTAuthentication.get_user`` normally stamps
onto the resolved user). We create a real ``SuperAdmin`` row in the public
schema, set ``is_super_admin=True`` on the instance, and pass it via
``force_authenticate`` — same end state as the JWT path, no token round-trip.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from django.db import IntegrityError, ProgrammingError
from django_tenants.utils import schema_context
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.accounts.models import JasminUser
from apps.accounts.serializers import LoginRequestSerializer
from apps.commissioning.tests.conftest import make_step_up_token
from apps.commissioning.tests.factories import (
    JasminUserFactory,
    MemberFactory,
    ResellerFactory,
)
from apps.shared.super_admin.models import SuperAdmin
from apps.shared.super_admin.viewsets import TenantManagementViewSet

# Satisfies AUTH_PASSWORD_VALIDATORS (12-char min + zxcvbn + common/numeric).
# The create / create_admin / create_user paths enforce that policy, so any
# payload that should reach the action body needs a strong one.
_STRONG_PW = "9xKqP2mwLvZt7Rdn"


@pytest.fixture
def super_admin(_tenant_schema):
    """A ``SuperAdmin`` row in the public schema with the JWT claim flag set.

    ``email`` is unique per test run via the test name, so parallel tests
    don't collide on the ``email`` UNIQUE constraint when one fixture
    invocation hasn't been rolled back before the next starts.
    """
    with schema_context("public"):
        admin, _ = SuperAdmin.objects.get_or_create(
            email="super-admin-tests@example.com",
            defaults={"first_name": "Super", "last_name": "Tester"},
        )
    # IsSuperAdmin reads this attribute, not a DB column.
    admin.is_super_admin = True
    admin.user_role = "super_admin"
    return admin


@pytest.fixture
def factory():
    return APIRequestFactory()


def _dispatch(actions: dict, request, **url_kwargs):
    """Build a viewset view from an action map and invoke it."""
    view = TenantManagementViewSet.as_view(actions)
    return view(request, **url_kwargs)


# ---------------------------------------------------------------------------
# Auth / permission gating
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestAuthGating:
    def test_anonymous_request_is_rejected(self, factory, tenant):
        """No credentials → IsSuperAdmin denies (401 or 403, not 200)."""
        request = factory.get("/tenants/")
        response = _dispatch({"get": "list"}, request)
        assert response.status_code in (401, 403)

    def test_non_super_admin_is_rejected(self, factory, tenant):
        """A regular JasminUser (no ``is_super_admin`` attr) is forbidden."""
        regular_user = JasminUserFactory(roles=["office", "admin"])
        request = factory.get("/tenants/")
        force_authenticate(request, user=regular_user)
        response = _dispatch({"get": "list"}, request)
        assert response.status_code == 403


# ---------------------------------------------------------------------------
# list / retrieve / partial_update
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestListRetrieveUpdate:
    def test_list_returns_seeded_test_tenant(self, factory, tenant, super_admin):
        request = factory.get("/tenants/")
        force_authenticate(request, user=super_admin)
        response = _dispatch({"get": "list"}, request)

        assert response.status_code == 200
        schema_names = {entry["schema_name"] for entry in response.data}
        assert tenant.schema_name in schema_names

    def test_list_computes_user_count_by_default(self, factory, tenant, super_admin):
        """Default behaviour is unchanged — each tenant carries its exact
        (cross-schema) user count, which the super-admin dashboard renders."""
        request = factory.get("/tenants/")
        force_authenticate(request, user=super_admin)
        response = _dispatch({"get": "list"}, request)

        assert response.status_code == 200
        entry = next(e for e in response.data if e["schema_name"] == tenant.schema_name)
        assert isinstance(entry["user_count"], int)
        # Domain resolved from the single prefetch, not a per-tenant query.
        assert "domain" in entry

    def test_list_skips_user_count_when_opted_out(self, factory, tenant, super_admin):
        """``include_user_count=false`` drops the per-tenant search_path switch
        + COUNT; user_count comes back null while the roster (and the
        prefetched domain) are still returned."""
        request = factory.get("/tenants/", {"include_user_count": "false"})
        force_authenticate(request, user=super_admin)
        response = _dispatch({"get": "list"}, request)

        assert response.status_code == 200
        entry = next(e for e in response.data if e["schema_name"] == tenant.schema_name)
        assert entry["user_count"] is None
        assert "domain" in entry

    @pytest.mark.parametrize("raw", ["false", "0", "no", "off", "FALSE"])
    def test_list_skips_user_count_for_every_false_spelling(
        self, factory, tenant, super_admin, raw
    ):
        """The catalogued bool accepts the whole documented token set, so an
        opt-out keeps working whichever spelling a client sends."""
        request = factory.get("/tenants/", {"include_user_count": raw})
        force_authenticate(request, user=super_admin)
        response = _dispatch({"get": "list"}, request)

        assert response.status_code == 200
        entry = next(e for e in response.data if e["schema_name"] == tenant.schema_name)
        assert entry["user_count"] is None, raw

    def test_list_empty_include_user_count_keeps_the_default(
        self, factory, tenant, super_admin
    ):
        """An empty value is "not supplied", so the documented default (count)
        applies instead of silently opting out."""
        request = factory.get("/tenants/", {"include_user_count": ""})
        force_authenticate(request, user=super_admin)
        response = _dispatch({"get": "list"}, request)

        assert response.status_code == 200
        entry = next(e for e in response.data if e["schema_name"] == tenant.schema_name)
        assert isinstance(entry["user_count"], int)

    def test_list_rejects_an_unparseable_include_user_count(
        self, factory, tenant, super_admin
    ):
        request = factory.get("/tenants/", {"include_user_count": "maybe"})
        force_authenticate(request, user=super_admin)
        response = _dispatch({"get": "list"}, request)

        assert response.status_code == 400
        assert response.data["code"] == "query.invalid_param"
        assert response.data["field"] == "include_user_count"

    def test_retrieve_returns_tenant_details(self, factory, tenant, super_admin):
        request = factory.get(f"/tenants/{tenant.id}/")
        force_authenticate(request, user=super_admin)
        response = _dispatch({"get": "retrieve"}, request, pk=tenant.id)

        assert response.status_code == 200
        assert response.data["id"] == tenant.id
        assert response.data["schema_name"] == tenant.schema_name
        # ``domains`` is serialized as a list of {domain, is_primary} dicts.
        # The commissioning conftest seeds both ``pytest.localhost`` and
        # ``testserver`` with ``is_primary`` stated explicitly, so the winner
        # is deterministic: ``testserver`` is the primary (it is what
        # ``frontend_base_url()`` renders into invitation / GDPR /
        # password-reset links).
        primary = {d["domain"] for d in response.data["domains"] if d["is_primary"]}
        domain_names = {d["domain"] for d in response.data["domains"]}
        assert {"pytest.localhost", "testserver"} <= domain_names
        assert primary == {"testserver"}

    def test_retrieve_unknown_tenant_returns_404(self, factory, tenant, super_admin):
        request = factory.get("/tenants/nonexistent99/")
        force_authenticate(request, user=super_admin)
        response = _dispatch({"get": "retrieve"}, request, pk="nonexistent99")

        assert response.status_code == 404
        assert "not found" in response.data["message"].lower()

    def test_partial_update_writes_allowed_fields(self, factory, tenant, super_admin):
        original_name = tenant.name
        try:
            request = factory.patch(
                f"/tenants/{tenant.id}/",
                {"name": "Renamed Test Farm", "description": "from-test"},
                format="json",
            )
            force_authenticate(request, user=super_admin)
            response = _dispatch({"patch": "partial_update"}, request, pk=tenant.id)

            assert response.status_code == 200
            assert response.data["name"] == "Renamed Test Farm"

            with schema_context("public"):
                from apps.shared.tenants.models import Tenant

                refreshed = Tenant.objects.get(id=tenant.id)
                assert refreshed.name == "Renamed Test Farm"
                assert refreshed.description == "from-test"
        finally:
            # Test_pytest tenant is session-scoped; reset the fields so other
            # tests see the original values.
            with schema_context("public"):
                from apps.shared.tenants.models import Tenant

                Tenant.objects.filter(id=tenant.id).update(
                    name=original_name, description=""
                )

    def test_partial_update_is_active_requires_step_up(
        self, factory, tenant, super_admin
    ):
        """Flipping the is_active kill-switch needs a fresh step-up claim
        (a name-only PATCH, above, does not)."""
        request = factory.patch(
            f"/tenants/{tenant.id}/",
            {"is_active": False},
            format="json",
        )
        force_authenticate(request, user=super_admin)  # no step-up token
        response = _dispatch({"patch": "partial_update"}, request, pk=tenant.id)

        assert response.status_code == 403
        assert response.data["code"] == "auth.step_up_required"
        # Refused before any write — the tenant stays active.
        with schema_context("public"):
            from apps.shared.tenants.models import Tenant

            assert Tenant.objects.get(id=tenant.id).is_active


# ---------------------------------------------------------------------------
# Public schema is not a manageable tenant
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestPublicSchemaExcluded:
    """The ``public`` schema is the platform itself, not a tenant. It must
    never appear in the tenant roster (no row, no count, no Details page)
    nor be retrievable / mutable through this viewset."""

    def _ensure_public_tenant(self):
        from apps.shared.tenants.models import Tenant

        with schema_context("public"):
            existing = Tenant.objects.filter(schema_name="public").first()
            if existing is not None:
                return existing.id
            # Create the row WITHOUT touching the (already-existing) schema.
            public = Tenant(schema_name="public", name="Platform Public")
            public.auto_create_schema = False
            public.save()
            return public.id

    def test_list_excludes_public_schema(self, factory, tenant, super_admin):
        self._ensure_public_tenant()

        request = factory.get("/tenants/")
        force_authenticate(request, user=super_admin)
        response = _dispatch({"get": "list"}, request)

        assert response.status_code == 200
        schema_names = {entry["schema_name"] for entry in response.data}
        assert "public" not in schema_names
        # The real tenant is still listed — the exclude is surgical.
        assert tenant.schema_name in schema_names

    def test_retrieve_public_schema_returns_404(self, factory, tenant, super_admin):
        public_id = self._ensure_public_tenant()

        request = factory.get(f"/tenants/{public_id}/")
        force_authenticate(request, user=super_admin)
        response = _dispatch({"get": "retrieve"}, request, pk=public_id)

        assert response.status_code == 404

    def test_nested_action_on_public_schema_returns_404(
        self, factory, tenant, super_admin
    ):
        """Nested actions (users / create-admin / ...) must also reject a
        known public id — defense-in-depth so the platform schema can never
        be operated on as if it were a tenant (e.g. creating a user there)."""
        public_id = self._ensure_public_tenant()

        request = factory.get(f"/tenants/{public_id}/users/")
        force_authenticate(request, user=super_admin)
        response = _dispatch({"get": "users"}, request, pk=public_id)

        assert response.status_code == 404


# ---------------------------------------------------------------------------
# Input validation on create / create-admin / create-user
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestCreateValidation:
    """We don't exercise the happy path of ``create`` — provisioning a real
    tenant runs full migrations on a new schema and would balloon CI time.
    The validation branches are what catch operator typos, so cover those."""

    def test_create_requires_schema_name(self, factory, tenant, super_admin):
        request = factory.post(
            "/tenants/",
            {"name": "X", "domain": "x.example.com"},
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch({"post": "create"}, request)

        assert response.status_code == 400
        # A canonical DRF serializer-validation body: the field name lives
        # in ``details`` (and ``field``), not in the generic ``message``.
        assert response.data["code"] == "validation_error"
        assert "schema_name" in response.data["details"]

    def test_create_requires_admin_credentials(self, factory, tenant, super_admin):
        request = factory.post(
            "/tenants/",
            {
                "schema_name": "newtenant",
                "name": "X",
                "domain": "x.example.com",
            },
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch({"post": "create"}, request)

        assert response.status_code == 400
        # admin_email + admin_password both missing → multi-field validation
        # error; the field map is in ``details``.
        assert response.data["code"] == "validation_error"
        assert "admin_email" in response.data["details"]

    def test_create_rejects_invalid_schema_name_format(
        self, factory, tenant, super_admin
    ):
        """schema_name must be lowercase alphanumeric + underscores."""
        request = factory.post(
            "/tenants/",
            {
                "schema_name": "Has-Dashes",
                "name": "X",
                "domain": "x.example.com",
                "admin_email": "a@b.c",
                "admin_password": "pw",
            },
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch({"post": "create"}, request)

        assert response.status_code == 400
        assert "lowercase" in response.data["message"]

    def test_requires_step_up_without_claim(self, factory, tenant, super_admin):
        """Provisioning a tenant mints its first admin — without a fresh step-up
        claim the request is refused before any Tenant row is created."""
        request = factory.post(
            "/tenants/",
            {
                "schema_name": "stepup_newtenant",
                "name": "X",
                "domain": "stepup-new.example.com",
                "admin_email": "a@b.c",
                "admin_password": _STRONG_PW,
            },
            format="json",
        )
        force_authenticate(request, user=super_admin)  # no step-up token
        response = _dispatch({"post": "create"}, request)

        assert response.status_code == 403
        assert response.data["code"] == "auth.step_up_required"
        with schema_context("public"):
            from apps.shared.tenants.models import Tenant

            assert not Tenant.objects.filter(schema_name="stepup_newtenant").exists()

    def test_duplicate_maps_integrity_error_to_400(
        self, factory, tenant, super_admin, monkeypatch
    ):
        """A unique-constraint IntegrityError that slips past the
        pre-check (TOCTOU) is mapped to the precise 400, not a generic 500."""
        from apps.shared.tenants.services import TenantService

        def _raise_domain_dup(self, **kwargs):
            raise IntegrityError(
                "duplicate key value violates unique constraint "
                '"shared_tenants_domain_domain_key"'
            )

        monkeypatch.setattr(TenantService, "provision_tenant", _raise_domain_dup)
        request = factory.post(
            "/tenants/",
            {
                "schema_name": "race_tenant",
                "name": "X",
                "domain": "race.example.com",
                "admin_email": "admin@race.example.com",
                "admin_password": _STRONG_PW,
            },
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch({"post": "create"}, request)

        assert response.status_code == 400
        assert response.data["code"] == "super_admin.domain_in_use"


@pytest.mark.django_db
def test_tenant_schema_or_409_translates_missing_schema():
    """A missing/dropped tenant schema (Programming/OperationalError
    inside the block) surfaces as a clean 409 TenantSchemaMissing, not a 500.
    A genuine DoesNotExist would still propagate (→ 404)."""
    from apps.shared.super_admin.errors import TenantSchemaMissing
    from apps.shared.super_admin.viewsets import _tenant_schema_or_409

    class _Tenant:
        schema_name = "ghost_schema_never_created"

    with pytest.raises(TenantSchemaMissing):
        with _tenant_schema_or_409(_Tenant()):
            raise ProgrammingError('relation "accounts_jasminuser" does not exist')


# ---------------------------------------------------------------------------
# Nested resources: users / create-admin / create-user / update-roles
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestUsersAction:
    def test_users_split_admin_vs_other(self, factory, tenant, super_admin):
        admin_user = JasminUserFactory(roles=["admin"])
        office_user = JasminUserFactory(roles=["office"])

        request = factory.get(f"/tenants/{tenant.id}/users/")
        force_authenticate(request, user=super_admin)
        response = _dispatch({"get": "users"}, request, pk=tenant.id)

        assert response.status_code == 200
        admin_ids = {u["id"] for u in response.data["admin_users"]}
        other_ids = {u["id"] for u in response.data["other_users"]}
        assert admin_user.id in admin_ids
        assert office_user.id in other_ids
        assert admin_user.id not in other_ids


@pytest.mark.django_db
class TestCreateAdmin:
    def test_happy_path_creates_admin_user(self, factory, tenant, super_admin):
        request = factory.post(
            f"/tenants/{tenant.id}/create-admin/",
            {
                "first_name": "New",
                "last_name": "Admin",
                "email": "new-admin@example.com",
                "password": _STRONG_PW,
            },
            format="json",
        )
        # create_admin is step-up gated (mints a tenant admin); give the
        # super-admin a fresh step-up claim so the request reaches the body.
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch({"post": "create_admin"}, request, pk=tenant.id)

        assert response.status_code == 201
        with schema_context(tenant.schema_name):
            created = JasminUser.objects.get(email="new-admin@example.com")
            assert "admin" in created.roles
            assert created.is_active

    def test_missing_fields_returns_400(self, factory, tenant, super_admin):
        request = factory.post(
            f"/tenants/{tenant.id}/create-admin/",
            {"email": "incomplete@example.com"},
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch({"post": "create_admin"}, request, pk=tenant.id)

        assert response.status_code == 400
        # Canonical DRF validation body. (Don't assert on ``message`` — DRF's
        # field messages are locale-translated; LANGUAGE_CODE is "de".)
        assert response.data["code"] == "validation_error"
        assert "first_name" in response.data["details"]

    def test_duplicate_email_returns_400(self, factory, tenant, super_admin):
        JasminUserFactory(email="dup@example.com")
        request = factory.post(
            f"/tenants/{tenant.id}/create-admin/",
            {
                "first_name": "Dup",
                "last_name": "Admin",
                "email": "dup@example.com",
                "password": _STRONG_PW,
            },
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch({"post": "create_admin"}, request, pk=tenant.id)

        assert response.status_code == 400
        assert response.data["code"] == "super_admin.user_email_exists"
        assert "already exists" in response.data["message"]
        assert "dup@example.com" not in response.data["message"]

    def test_email_is_stored_lowercased(self, factory, tenant, super_admin):
        """``create_user`` derives the unique ``username`` from
        ``email.lower()``, so the stored address matches it."""
        request = factory.post(
            f"/tenants/{tenant.id}/create-admin/",
            {
                "first_name": "Mixed",
                "last_name": "Case",
                "email": "Mixed.Case@Example.COM",
                "password": _STRONG_PW,
            },
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch({"post": "create_admin"}, request, pk=tenant.id)

        assert response.status_code == 201, response.data
        assert response.data["email"] == "mixed.case@example.com"
        with schema_context(tenant.schema_name):
            assert JasminUser.objects.filter(email="mixed.case@example.com").exists()

    def test_requires_step_up_without_claim(self, factory, tenant, super_admin):
        """Minting a tenant admin is a persistent-backdoor risk — without a
        fresh step-up claim the request is refused before any user is created."""
        request = factory.post(
            f"/tenants/{tenant.id}/create-admin/",
            {
                "first_name": "Step",
                "last_name": "Up",
                "email": "needs-step-up@example.com",
                "password": _STRONG_PW,
            },
            format="json",
        )
        force_authenticate(request, user=super_admin)  # no step-up token
        response = _dispatch({"post": "create_admin"}, request, pk=tenant.id)

        assert response.status_code == 403
        assert response.data["code"] == "auth.step_up_required"
        with schema_context(tenant.schema_name):
            assert not JasminUser.objects.filter(
                email="needs-step-up@example.com"
            ).exists()


@pytest.mark.django_db
class TestCreateUser:
    def test_rejects_reseller_id_without_customer_role(
        self, factory, tenant, super_admin
    ):
        request = factory.post(
            f"/tenants/{tenant.id}/create-user/",
            {
                "first_name": "X",
                "last_name": "Y",
                "email": "no-customer@example.com",
                "password": _STRONG_PW,
                "roles": ["office"],
                "reseller_id": "some-id",
            },
            format="json",
        )
        # create_user is step-up gated (can mint an admin-role account); give
        # the super-admin a fresh step-up claim so the request reaches the body.
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch({"post": "create_user"}, request, pk=tenant.id)

        assert response.status_code == 400
        assert "reseller_id" in response.data["message"]

    def test_rejects_invalid_role_combination(self, factory, tenant, super_admin):
        """``customer`` may only combine with ``member`` — adding ``office``
        is rejected at the role-combination check before any DB writes."""
        request = factory.post(
            f"/tenants/{tenant.id}/create-user/",
            {
                "first_name": "X",
                "last_name": "Y",
                "email": "bad-combo@example.com",
                "password": _STRONG_PW,
                "roles": ["customer", "office"],
            },
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch({"post": "create_user"}, request, pk=tenant.id)

        assert response.status_code == 400
        assert "customer" in response.data["message"].lower()

    @pytest.mark.parametrize("roles", [[], None], ids=["empty", "absent"])
    def test_rejects_missing_roles(self, factory, tenant, super_admin, roles):
        """A role-less account can sign in but reach nothing, and no later
        permission check grants it anything — the selection is required."""
        payload = {
            "first_name": "No",
            "last_name": "Roles",
            "email": "no-roles@example.com",
            "password": _STRONG_PW,
        }
        if roles is not None:
            payload["roles"] = roles
        request = factory.post(
            f"/tenants/{tenant.id}/create-user/", payload, format="json"
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch({"post": "create_user"}, request, pk=tenant.id)

        assert response.status_code == 400
        assert response.data["code"] == "super_admin.invalid_roles"
        with schema_context(tenant.schema_name):
            assert not JasminUser.objects.filter(email="no-roles@example.com").exists()

    def test_email_is_stored_lowercased(self, factory, tenant, super_admin):
        request = factory.post(
            f"/tenants/{tenant.id}/create-user/",
            {
                "first_name": "Mixed",
                "last_name": "Case",
                "email": "User.Mixed@Example.COM",
                "password": _STRONG_PW,
                "roles": ["office"],
            },
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch({"post": "create_user"}, request, pk=tenant.id)

        assert response.status_code == 201, response.data
        assert response.data["email"] == "user.mixed@example.com"
        with schema_context(tenant.schema_name):
            assert JasminUser.objects.filter(email="user.mixed@example.com").exists()

    def test_a_password_typed_with_spaces_signs_in_at_the_tenant(
        self, factory, tenant, super_admin
    ):
        typed = f" {_STRONG_PW} "
        email = "spaces@example.com"
        request = factory.post(
            f"/tenants/{tenant.id}/create-user/",
            {
                "first_name": "Two",
                "last_name": "Spaces",
                "email": email,
                "password": typed,
                "roles": ["office"],
            },
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch({"post": "create_user"}, request, pk=tenant.id)
        assert response.status_code == 201, response.data

        login = LoginRequestSerializer(data={"email": email, "password": typed})
        login.is_valid(raise_exception=True)
        with schema_context(tenant.schema_name):
            created = JasminUser.objects.get(email=email)
            assert created.check_password(login.validated_data["password"])

    def test_requires_step_up_without_claim(self, factory, tenant, super_admin):
        """Creating a user (roles can include ``admin``) is gated: without a
        fresh step-up claim the request is refused before any user is created."""
        request = factory.post(
            f"/tenants/{tenant.id}/create-user/",
            {
                "first_name": "Step",
                "last_name": "Up",
                "email": "user-needs-step-up@example.com",
                "password": _STRONG_PW,
                "roles": ["office"],
            },
            format="json",
        )
        force_authenticate(request, user=super_admin)  # no step-up token
        response = _dispatch({"post": "create_user"}, request, pk=tenant.id)

        assert response.status_code == 403
        assert response.data["code"] == "auth.step_up_required"
        with schema_context(tenant.schema_name):
            assert not JasminUser.objects.filter(
                email="user-needs-step-up@example.com"
            ).exists()


@pytest.mark.django_db
class TestUpdateUserRoles:
    def test_happy_path_updates_roles(self, factory, tenant, super_admin):
        target = JasminUserFactory(roles=["office"])

        request = factory.patch(
            f"/tenants/{tenant.id}/users/{target.id}/roles/",
            {"roles": ["admin", "office"]},
            format="json",
        )
        # update_user_roles is step-up gated; give the super-admin a fresh
        # step-up claim so the request reaches the action body.
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch(
            {"patch": "update_user_roles"},
            request,
            pk=tenant.id,
            user_id=target.id,
        )

        assert response.status_code == 200
        target.refresh_from_db()
        assert set(target.roles) == {"admin", "office"}

    def test_roles_must_be_list(self, factory, tenant, super_admin):
        target = JasminUserFactory(roles=["office"])
        request = factory.patch(
            f"/tenants/{tenant.id}/users/{target.id}/roles/",
            {"roles": "admin"},
            format="json",
        )
        # update_user_roles is step-up gated; give the super-admin a fresh
        # step-up claim so the request reaches the action body.
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch(
            {"patch": "update_user_roles"},
            request,
            pk=tenant.id,
            user_id=target.id,
        )

        assert response.status_code == 400
        # ListField ``not_a_list`` → canonical validation_error. (Don't assert
        # on ``message`` — DRF's messages are locale-translated to German.)
        assert response.data["code"] == "validation_error"
        assert "roles" in response.data["details"]

    def test_unknown_user_returns_404(self, factory, tenant, super_admin):
        request = factory.patch(
            f"/tenants/{tenant.id}/users/nonexistent/roles/",
            {"roles": ["office"]},
            format="json",
        )
        # update_user_roles is step-up gated; give the super-admin a fresh
        # step-up claim so the request reaches the action body.
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch(
            {"patch": "update_user_roles"},
            request,
            pk=tenant.id,
            user_id="nonexistent",
        )

        assert response.status_code == 404

    def test_rejects_unknown_role(self, factory, tenant, super_admin):
        """A typo'd role is a 400 (InvalidRoles), never silently dropped
        into a different effective role set — roles stay unchanged."""
        target = JasminUserFactory(roles=["office"])
        request = factory.patch(
            f"/tenants/{tenant.id}/users/{target.id}/roles/",
            {"roles": ["admin", "offce"]},  # typo
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch(
            {"patch": "update_user_roles"}, request, pk=tenant.id, user_id=target.id
        )

        assert response.status_code == 400
        assert response.data["code"] == "super_admin.invalid_roles"
        target.refresh_from_db()
        assert set(target.roles) == {"office"}

    @pytest.mark.parametrize("force", [False, True])
    def test_rejects_taking_the_last_role(self, factory, tenant, super_admin, force):
        target = JasminUserFactory(roles=["office"])
        request = factory.patch(
            f"/tenants/{tenant.id}/users/{target.id}/roles/",
            {"roles": [], "force": force},
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        with patch(
            "apps.shared.super_admin.viewsets.alert_tenant_login_change"
        ) as alert:
            response = _dispatch(
                {"patch": "update_user_roles"}, request, pk=tenant.id, user_id=target.id
            )

        assert response.status_code == 400
        assert response.data["code"] == "super_admin.invalid_roles"
        alert.assert_not_called()
        target.refresh_from_db()
        assert target.roles == ["office"]

    def test_last_admin_demotion_refused(self, factory, tenant, super_admin):
        """Demoting the tenant's only active admin is refused."""
        admin = JasminUserFactory(roles=["admin"])
        request = factory.patch(
            f"/tenants/{tenant.id}/users/{admin.id}/roles/",
            {"roles": ["office"]},
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch(
            {"patch": "update_user_roles"}, request, pk=tenant.id, user_id=admin.id
        )

        assert response.status_code == 400
        assert response.data["code"] == "super_admin.last_admin"
        admin.refresh_from_db()
        assert "admin" in admin.roles

    def test_last_admin_demotion_allowed_with_force(self, factory, tenant, super_admin):
        """``force=true`` is the explicit recovery escape hatch."""
        admin = JasminUserFactory(roles=["admin"])
        request = factory.patch(
            f"/tenants/{tenant.id}/users/{admin.id}/roles/",
            {"roles": ["office"], "force": True},
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch(
            {"patch": "update_user_roles"}, request, pk=tenant.id, user_id=admin.id
        )

        assert response.status_code == 200
        admin.refresh_from_db()
        assert "admin" not in admin.roles

    def test_demote_admin_allowed_when_another_admin_exists(
        self, factory, tenant, super_admin
    ):
        """With another active admin present, demotion is allowed."""
        JasminUserFactory(roles=["admin"])  # another active admin
        admin = JasminUserFactory(roles=["admin"])
        request = factory.patch(
            f"/tenants/{tenant.id}/users/{admin.id}/roles/",
            {"roles": ["office"]},
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch(
            {"patch": "update_user_roles"}, request, pk=tenant.id, user_id=admin.id
        )

        assert response.status_code == 200
        admin.refresh_from_db()
        assert "admin" not in admin.roles

    def test_a_role_change_moves_updated_at(self, factory, tenant, super_admin):
        target = JasminUserFactory(roles=["office"])
        before = target.updated_at
        request = factory.patch(
            f"/tenants/{tenant.id}/users/{target.id}/roles/",
            {"roles": ["staff"]},
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch(
            {"patch": "update_user_roles"}, request, pk=tenant.id, user_id=target.id
        )

        assert response.status_code == 200
        target.refresh_from_db()
        assert target.updated_at > before

    @pytest.mark.parametrize("force", [False, True])
    def test_only_a_checked_demotion_takes_the_admin_lock(
        self, factory, tenant, super_admin, force
    ):
        JasminUserFactory(roles=["admin"])  # another active admin
        admin = JasminUserFactory(roles=["admin"])
        request = factory.patch(
            f"/tenants/{tenant.id}/users/{admin.id}/roles/",
            {"roles": ["office"], "force": force},
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        with patch(
            "apps.accounts.services.user_admin_service.acquire_advisory_xact_lock"
        ) as lock:
            response = _dispatch(
                {"patch": "update_user_roles"}, request, pk=tenant.id, user_id=admin.id
            )

        assert response.status_code == 200
        if force:
            lock.assert_not_called()
        else:
            lock.assert_called_once_with("admin_role:mutation")


@pytest.mark.django_db
class TestMemberRoleFollowsTheMemberRecord:
    def _set_roles(self, factory, tenant, super_admin, user, roles, **extra):
        request = factory.patch(
            f"/tenants/{tenant.id}/users/{user.id}/roles/",
            {"roles": roles, **extra},
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        return _dispatch(
            {"patch": "update_user_roles"}, request, pk=tenant.id, user_id=user.id
        )

    def test_a_new_user_cannot_get_the_member_role(self, factory, tenant, super_admin):
        request = factory.post(
            f"/tenants/{tenant.id}/create-user/",
            {
                "first_name": "No",
                "last_name": "Member",
                "email": "no-member@example.com",
                "password": _STRONG_PW,
                "roles": ["office", "member"],
            },
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch({"post": "create_user"}, request, pk=tenant.id)

        assert response.status_code == 400
        assert response.data["code"] == "admin_user.member_role_needs_record"
        assert not JasminUser.objects.filter(email="no-member@example.com").exists()

    @pytest.mark.parametrize("extra", [{}, {"force": True}], ids=["plain", "force"])
    def test_member_is_not_added_without_a_record(
        self, factory, tenant, super_admin, extra
    ):
        user = JasminUserFactory(roles=["office"])
        response = self._set_roles(
            factory, tenant, super_admin, user, ["office", "member"], **extra
        )

        assert response.status_code == 400
        assert response.data["code"] == "admin_user.member_role_needs_record"
        user.refresh_from_db()
        assert user.roles == ["office"]

    def test_member_is_added_with_a_record(self, factory, tenant, super_admin):
        user = JasminUserFactory(roles=["office"])
        MemberFactory(user=user)
        JasminUser.objects.filter(pk=user.pk).update(roles=["office"])
        response = self._set_roles(
            factory, tenant, super_admin, user, ["office", "member"]
        )

        assert response.status_code == 200, response.data
        user.refresh_from_db()
        assert set(user.roles) == {"office", "member"}

    def test_member_is_not_removed_from_a_linked_user(
        self, factory, tenant, super_admin
    ):
        user = JasminUserFactory(roles=["member"])
        MemberFactory(user=user)
        response = self._set_roles(factory, tenant, super_admin, user, ["office"])

        assert response.status_code == 400
        assert response.data["code"] == "admin_user.member_role_linked"
        user.refresh_from_db()
        assert "member" in user.roles

    def test_member_is_removed_without_a_record(self, factory, tenant, super_admin):
        user = JasminUserFactory(roles=["member"])
        response = self._set_roles(factory, tenant, super_admin, user, ["office"])

        assert response.status_code == 200, response.data
        user.refresh_from_db()
        assert user.roles == ["office"]


@pytest.mark.django_db
class TestResellerLink:
    EMAIL = "customer-login@example.com"

    def _create_customer(self, factory, tenant, super_admin, reseller_id):
        request = factory.post(
            f"/tenants/{tenant.id}/create-user/",
            {
                "first_name": "Cust",
                "last_name": "Omer",
                "email": self.EMAIL,
                "password": _STRONG_PW,
                "roles": ["customer"],
                "reseller_id": reseller_id,
            },
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        return _dispatch({"post": "create_user"}, request, pk=tenant.id)

    def test_links_the_new_customer_to_the_reseller(self, factory, tenant, super_admin):
        reseller = ResellerFactory(linked_user=None)
        response = self._create_customer(factory, tenant, super_admin, reseller.id)

        assert response.status_code == 201, response.data
        assert response.data["reseller_id"] == reseller.id
        reseller.refresh_from_db()
        assert reseller.linked_user_id == response.data["id"]

    def test_unknown_reseller_leaves_no_user_behind(self, factory, tenant, super_admin):
        response = self._create_customer(factory, tenant, super_admin, "nope")

        assert response.status_code == 400
        assert "not found" in response.data["message"]
        assert not JasminUser.objects.filter(email=self.EMAIL).exists()

    def test_linked_reseller_keeps_its_user_and_leaves_no_new_one(
        self, factory, tenant, super_admin
    ):
        owner = JasminUserFactory(roles=["customer"])
        reseller = ResellerFactory(linked_user=owner)
        response = self._create_customer(factory, tenant, super_admin, reseller.id)

        assert response.status_code == 400
        assert response.data["code"] == "super_admin.reseller_already_linked"
        reseller.refresh_from_db()
        assert reseller.linked_user_id == owner.id
        assert not JasminUser.objects.filter(email=self.EMAIL).exists()

    @pytest.mark.parametrize(
        ("roles", "stays_linked"), [(["office"], False), (["customer"], True)]
    )
    def test_the_link_goes_with_the_customer_role(
        self, factory, tenant, super_admin, roles, stays_linked
    ):
        user = JasminUserFactory(roles=["customer"])
        reseller = ResellerFactory(linked_user=user)
        request = factory.patch(
            f"/tenants/{tenant.id}/users/{user.id}/roles/",
            {"roles": roles},
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        response = _dispatch(
            {"patch": "update_user_roles"}, request, pk=tenant.id, user_id=user.id
        )

        assert response.status_code == 200, response.data
        reseller.refresh_from_db()
        assert (reseller.linked_user_id == user.id) is stays_linked


@pytest.mark.django_db
class TestOperatorAlerts:
    """The operator hears of a login created or given other roles here, by the
    tenant's schema only."""

    EMAIL = "alerted-login@example.com"

    @pytest.fixture
    def operator_alert(self):
        with patch("apps.shared.super_admin.alerts.alert_operator") as alert:
            yield alert

    def _post(self, factory, super_admin, action, payload, **url_kwargs):
        request = factory.post("/tenants/", payload, format="json")
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        return _dispatch({"post": action}, request, **url_kwargs)

    def _set_roles(self, factory, tenant, super_admin, user, roles):
        request = factory.patch(
            f"/tenants/{tenant.id}/users/{user.id}/roles/",
            {"roles": roles},
            format="json",
        )
        force_authenticate(
            request, user=super_admin, token=make_step_up_token(super_admin)
        )
        return _dispatch(
            {"patch": "update_user_roles"}, request, pk=tenant.id, user_id=user.id
        )

    @staticmethod
    def _assert_alerted_once(operator_alert, subject, email):
        operator_alert.assert_called_once()
        sent_subject, message = operator_alert.call_args.args
        assert sent_subject == subject
        assert email not in message

    def test_a_new_tenant_with_its_first_admin(
        self, factory, tenant, super_admin, operator_alert, monkeypatch
    ):
        from apps.shared.tenants.services import TenantService

        monkeypatch.setattr(
            TenantService, "provision_tenant", lambda self, **kwargs: {"tenant": tenant}
        )
        response = self._post(
            factory,
            super_admin,
            "create",
            {
                "schema_name": "alerted_tenant",
                "name": "X",
                "domain": "alerted.example.com",
                "admin_email": self.EMAIL,
                "admin_password": _STRONG_PW,
            },
        )

        assert response.status_code == 201, response.data
        self._assert_alerted_once(
            operator_alert,
            f"Tenant and its first admin created: {tenant.schema_name}",
            self.EMAIL,
        )

    def test_a_new_tenant_admin(self, factory, tenant, super_admin, operator_alert):
        payload = {
            "first_name": "New",
            "last_name": "Admin",
            "email": self.EMAIL,
            "password": _STRONG_PW,
        }
        response = self._post(
            factory, super_admin, "create_admin", payload, pk=tenant.id
        )

        assert response.status_code == 201, response.data
        self._assert_alerted_once(
            operator_alert, f"Tenant admin created: {tenant.schema_name}", self.EMAIL
        )

    def test_a_new_tenant_user(self, factory, tenant, super_admin, operator_alert):
        payload = {
            "first_name": "New",
            "last_name": "User",
            "email": self.EMAIL,
            "password": _STRONG_PW,
            "roles": ["office"],
        }
        response = self._post(
            factory, super_admin, "create_user", payload, pk=tenant.id
        )

        assert response.status_code == 201, response.data
        self._assert_alerted_once(
            operator_alert, f"Tenant user created: {tenant.schema_name}", self.EMAIL
        )

    def test_changed_roles(self, factory, tenant, super_admin, operator_alert):
        user = JasminUserFactory(roles=["office"])
        response = self._set_roles(
            factory, tenant, super_admin, user, ["admin", "office"]
        )

        assert response.status_code == 200, response.data
        self._assert_alerted_once(
            operator_alert,
            f"Tenant user's roles changed: {tenant.schema_name}",
            user.email,
        )

    def test_the_same_roles_again_alert_nobody(
        self, factory, tenant, super_admin, operator_alert
    ):
        user = JasminUserFactory(roles=["office"])
        response = self._set_roles(factory, tenant, super_admin, user, ["office"])

        assert response.status_code == 200, response.data
        assert not operator_alert.called

    def test_a_refused_change_alerts_nobody(
        self, factory, tenant, super_admin, operator_alert
    ):
        user = JasminUserFactory(roles=["office"])
        response = self._set_roles(factory, tenant, super_admin, user, ["offce"])

        assert response.status_code == 400
        assert not operator_alert.called


@pytest.mark.django_db
class TestRateLimitOverrides:
    """The super-admin raises or lowers a tenant's rate-limit caps; the change
    needs a fresh step-up claim, like the kill-switch, and is validated."""

    @pytest.fixture(autouse=True)
    def _restore_overrides(self, tenant):
        from apps.shared.tenants.models import Tenant

        with schema_context("public"):
            original = Tenant.objects.get(id=tenant.id).action_rate_limit_overrides
        yield
        with schema_context("public"):
            Tenant.objects.filter(id=tenant.id).update(
                action_rate_limit_overrides=original
            )

    @staticmethod
    def _stored(tenant):
        from apps.shared.tenants.models import Tenant

        with schema_context("public"):
            return Tenant.objects.get(id=tenant.id).action_rate_limit_overrides

    def _patch(self, factory, tenant, super_admin, overrides, *, step_up=True):
        request = factory.patch(
            f"/tenants/{tenant.id}/",
            {"action_rate_limit_overrides": overrides},
            format="json",
        )
        token = make_step_up_token(super_admin) if step_up else None
        force_authenticate(request, user=super_admin, token=token)
        return _dispatch({"patch": "partial_update"}, request, pk=tenant.id)

    def test_overrides_are_stored(self, factory, tenant, super_admin):
        response = self._patch(
            factory,
            tenant,
            super_admin,
            {
                "invoice_finalization": {"weekly": 900},
                "member_creation": {"weekly": 2000, "per_minute": None},
            },
        )

        assert response.status_code == 200, response.data
        assert self._stored(tenant) == {
            "invoice_finalization": {"weekly": 900},
            "member_creation": {"weekly": 2000},
        }

    def test_changing_them_requires_step_up(self, factory, tenant, super_admin):
        before = self._stored(tenant)

        response = self._patch(
            factory,
            tenant,
            super_admin,
            {"invoice_finalization": {"weekly": 900}},
            step_up=False,
        )

        assert response.status_code == 403
        assert response.data["code"] == "auth.step_up_required"
        assert self._stored(tenant) == before

    @pytest.mark.parametrize(
        "overrides",
        [
            {"unknown_action": {"weekly": 10}},
            {"invoice_finalization": {"weekly": 0}},
            {"invoice_finalization": {"weekly": "900"}},
            {"invoice_finalization": {"daily": 10}},
            {"invoice_finalization": 900},
            ["invoice_finalization"],
        ],
    )
    def test_invalid_overrides_are_refused(
        self, factory, tenant, super_admin, overrides
    ):
        before = self._stored(tenant)

        response = self._patch(factory, tenant, super_admin, overrides)

        assert response.status_code == 400
        assert response.data["code"] == "tenant.rate_limits_invalid"
        assert self._stored(tenant) == before

    def test_the_detail_shows_defaults_and_overrides(
        self, factory, tenant, super_admin
    ):
        from apps.shared.tenants.models import Tenant

        with schema_context("public"):
            Tenant.objects.filter(id=tenant.id).update(
                action_rate_limit_overrides={"user_creation": {"per_minute": 60}}
            )
        request = factory.get(f"/tenants/{tenant.id}/")
        force_authenticate(request, user=super_admin)

        response = _dispatch({"get": "retrieve"}, request, pk=tenant.id)

        assert response.status_code == 200
        defaults = {
            row["action"]: row for row in response.data["action_rate_limit_defaults"]
        }
        assert defaults["invoice_finalization"]["weekly"] == 300
        assert (
            defaults["invoice_finalization"]["display_name"] == "Invoice finalization"
        )
        assert response.data["action_rate_limit_overrides"] == {
            "user_creation": {"per_minute": 60}
        }
