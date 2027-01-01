"""Tenant CRUD and the operations nested under a tenant.

The ops checklist is in ``ops_checklist_viewsets.py``, sign-in in ``views/``.

URL surface (registered in ``urls.py`` via ``DefaultRouter``):

    GET    /tenants/
    POST   /tenants/
    GET    /tenants/<pk>/
    PATCH  /tenants/<pk>/
    GET    /tenants/<pk>/users/
    GET    /tenants/<pk>/resellers/
    POST   /tenants/<pk>/create-admin/
    POST   /tenants/<pk>/create-user/
    PATCH  /tenants/<pk>/users/<user_id>/roles/
"""

from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import (
    DatabaseError,
    IntegrityError,
    OperationalError,
    ProgrammingError,
    transaction,
)
from django_tenants.utils import schema_context
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.viewsets import ViewSet

from apps.authz.roles import VALID_ROLES
from apps.shared.request_utils import client_ip
from apps.shared.tenants.errors import SchemaAlreadyExists
from apps.shared.tenants.models import Domain, RateLimitedAction, Tenant
from apps.shared.tenants.rate_limits import DEFAULT_ACTION_RATE_LIMITS
from core.lookup import get_or_404
from core.serializers import ErrorResponseSerializer

from .alerts import alert_tenant_login_change
from .errors import (
    DomainInUse,
    InvalidRoles,
    LastAdminProtected,
    ResellerAlreadyLinked,
    ResellerNotFound,
    TenantNotFound,
    TenantProvisioningFailed,
    TenantSchemaMissing,
    TenantUserNotFound,
    UserEmailExists,
)
from .permissions import IsSuperAdmin
from .query_params import validate_query_params
from .schemas import catalogue_param
from .serializers import (
    CreateTenantAdminRequestSerializer,
    CreateTenantAdminResponseSerializer,
    CreateTenantRequestSerializer,
    CreateTenantResponseSerializer,
    CreateTenantUserRequestSerializer,
    CreateTenantUserResponseSerializer,
    ResellerListItemSerializer,
    TenantDetailResponseSerializer,
    TenantListItemSerializer,
    TenantUserListResponseSerializer,
    UpdateTenantRequestSerializer,
    UpdateTenantResponseSerializer,
    UpdateUserRolesRequestSerializer,
    UpdateUserRolesResponseSerializer,
)
from .views.authentication import SuperAdminJWTAuthentication

logger = logging.getLogger("super_admin")


def _manageable_tenant(pk: str | None) -> Tenant:
    """The tenant ``pk`` names, or ``TenantNotFound``. The ``public`` schema is
    the platform, not a tenant: it has no detail page, can't be renamed or
    deactivated, and gets no users, so it counts as not found."""
    return get_or_404(
        Tenant,
        pk,
        "Tenant",
        error_cls=TenantNotFound,
        queryset=Tenant.objects.exclude(schema_name="public"),
    )


@contextmanager
def _tenant_schema_or_409(tenant):
    """Enter the tenant's schema, translating a missing/dropped schema (a Tenant
    row whose Postgres schema is gone — a partially-cleaned orphan, or a manual
    DROP) into a clean 409 instead of an unhandled 500. Mirrors the
    ``(OperationalError, ProgrammingError)`` guard the ``list`` action already
    uses; a genuine ``DoesNotExist`` still propagates (→ 404)."""
    try:
        with schema_context(tenant.schema_name):
            yield
    except (OperationalError, ProgrammingError) as exc:
        raise TenantSchemaMissing(
            f"Tenant '{tenant.schema_name}' has no schema (inconsistent state)"
        ) from exc


def _validate_role_selection(roles: list[str]) -> None:
    """Refuse a role list that is empty or an unusable combination.

    A role-less account can sign in but reach nothing, and no later permission
    check grants it anything, so at least one role is required.
    """
    from apps.accounts.services.user_admin_service import ensure_no_member_role
    from apps.authz.roles import validate_role_combination

    if not roles:
        raise InvalidRoles("Select at least one role for the new user.", field="roles")
    combo_err = validate_role_combination(roles)
    if combo_err:
        raise InvalidRoles(combo_err)
    ensure_no_member_role(roles)


class TenantManagementViewSet(ViewSet):
    """Super-admin tenant management.

    All operations require a super-admin JWT (see
    ``SuperAdminJWTAuthentication``). Tenant rows live in the ``public``
    schema; per-tenant operations (users, resellers) switch into the
    target tenant's schema via ``schema_context``.
    """

    authentication_classes = [SuperAdminJWTAuthentication]
    permission_classes = [IsSuperAdmin]

    # Step-up gate on irreversible actions. Each one mutates or mints privilege
    # inside a tenant — ``create`` provisions a new tenant with a first admin
    # user, ``update_user_roles`` escalates an existing user (member → office /
    # admin), and ``create_admin`` / ``create_user`` plant a brand-new
    # admin-capable account (persistent backdoor access). A stolen super-admin
    # session must not fire any of them without a fresh password re-confirmation.
    # Keep the set small and named so an audit can list "gated by step-up" at a
    # glance. ``partial_update`` is gated conditionally (see get_permissions) —
    # only when it flips the ``is_active`` kill-switch or changes the tenant's
    # rate-limit caps.
    _STEP_UP_ACTIONS = frozenset(
        {"create", "update_user_roles", "create_admin", "create_user"}
    )
    _STEP_UP_UPDATE_FIELDS = frozenset({"is_active", "action_rate_limit_overrides"})

    def get_permissions(self):
        from apps.accounts.permissions import RequiresStepUp

        perms = super().get_permissions()
        if self.action in self._STEP_UP_ACTIONS:
            perms.append(RequiresStepUp())
        # Deactivating / reactivating a tenant (the is_active kill-switch) is a
        # high-blast-radius mutation a stolen session must not fire
        # un-confirmed, and so is raising the caps that hold a compromised
        # office account's floods back; name/description edits stay ungated.
        elif self.action == "partial_update" and self._STEP_UP_UPDATE_FIELDS & set(
            self.request.data or {}
        ):
            perms.append(RequiresStepUp())
        return perms

    # ── List / Create / Retrieve / Update ────────────────────────────────────

    @extend_schema(
        tags=["super-admin"],
        summary="List all tenants",
        parameters=[
            catalogue_param(
                "include_user_count",
                required=False,
                description=(
                    "Whether to compute each tenant's user count (default "
                    "true). Counting is structurally cross-schema — a "
                    "search_path switch + COUNT per tenant — so callers that "
                    "only need the tenant roster can pass false for a cheap "
                    "list; user_count is then null. Accepts true/false, 1/0, "
                    "yes/no, on/off."
                ),
            ),
        ],
        responses={
            200: TenantListItemSerializer(many=True),
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
        },
    )
    def list(self, request: Request) -> Response:
        # Catalogued bool (default true): an explicit false — in any of the
        # accepted spellings — skips the expensive per-tenant COUNT, and an
        # unparseable value is a 400 rather than a silent False.
        include_user_count = validate_query_params(
            request, optional=["include_user_count"]
        )["include_user_count"]

        with schema_context("public"):
            # Prefetch domains in one query instead of a per-tenant
            # exists()+first() pair against the same reverse relation.
            # Exclude the ``public`` schema row — it's the platform schema,
            # not a manageable tenant, and must never surface in the tenant
            # roster (no detail page, no deactivate toggle, not in the count).
            tenants = (
                Tenant.objects.exclude(schema_name="public")
                .prefetch_related("domains")
                .order_by("-created_at")
            )

            tenant_rows = []
            for tenant in tenants:
                domains = list(tenant.domains.all())
                domain = domains[0].domain if domains else None

                user_count = None
                if include_user_count:
                    # The per-tenant search_path switch + COUNT is unavoidable
                    # cross-schema work; gated behind the flag so the default
                    # dashboard view keeps exact counts while a roster-only
                    # caller can skip it.
                    user_count = 0
                    try:
                        with schema_context(tenant.schema_name):
                            user_model = get_user_model()

                            user_count = user_model.objects.count()
                    except OperationalError, ProgrammingError:
                        # Schema doesn't exist yet or accounts table missing
                        # — leave ``user_count`` at 0 and continue.
                        pass

                tenant_rows.append(
                    {
                        "id": tenant.id,
                        "schema_name": tenant.schema_name,
                        "name": tenant.name,
                        "domain": domain,
                        "created_on": tenant.created_at,
                        "is_active": tenant.is_active,
                        "user_count": user_count,
                    }
                )

            return Response(tenant_rows, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["super-admin"],
        summary="Create new tenant",
        request=CreateTenantRequestSerializer,
        responses={
            201: CreateTenantResponseSerializer,
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            500: ErrorResponseSerializer,
        },
    )
    def create(self, request: Request) -> Response:
        serializer = CreateTenantRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        schema_name = data["schema_name"]
        name = data["name"]
        domain = data["domain"]
        tenant_language = data.get("tenant_language", "")
        admin_email = data["admin_email"]
        admin_password = data["admin_password"]
        admin_first_name = data.get("admin_first_name", "")
        admin_last_name = data.get("admin_last_name", "")

        with schema_context("public"):
            if Tenant.objects.filter(schema_name=schema_name).exists():
                raise SchemaAlreadyExists(
                    f"Tenant with schema '{schema_name}' already exists"
                )

            if Domain.objects.filter(domain=domain).exists():
                raise DomainInUse(f"Domain '{domain}' is already in use")

        from apps.shared.tenants.services import TenantService

        service = TenantService()
        try:
            result = service.provision_tenant(
                schema_name=schema_name,
                name=name,
                domain=domain,
                tenant_language=tenant_language,
                admin_email=admin_email,
                admin_password=admin_password,
                admin_first_name=admin_first_name,
                admin_last_name=admin_last_name,
            )
        except IntegrityError as exc:
            # TOCTOU: a concurrent create won the race past the public-schema
            # pre-check above; the unique constraint is the source of truth.
            # Map to the precise 400 instead of the generic 500 (and the
            # self-cleaning provision already dropped any orphan schema).
            # Disambiguate by the violated constraint's NAME from the driver
            # diagnostics (stable, locale-independent); the message text is
            # only the fallback when the backend exposes no diagnostics.
            diagnostics = getattr(exc.__cause__, "diag", None)
            constraint_name = (
                getattr(diagnostics, "constraint_name", "") or ""
            ).lower()
            if "domain" in (constraint_name or str(exc).lower()):
                raise DomainInUse(f"Domain '{domain}' is already in use") from exc
            raise SchemaAlreadyExists(
                f"Tenant with schema '{schema_name}' already exists"
            ) from exc
        except (
            DatabaseError,
            DjangoValidationError,
            ValueError,
            TypeError,
            AttributeError,
            RuntimeError,
        ) as exc:
            # Tenant provisioning is a multi-step operation spanning
            # schema creation, migrations, fixture loading, and admin-user
            # creation — narrow but inclusive catch for the realistic
            # failure families. Anything else (programmer bug) propagates
            # to DRF's exception handler.
            logger.error(
                "tenant.create_failed actor=%s schema=%s ip=%s error=%s",
                request.user.id,
                schema_name,
                client_ip(request),
                exc,
            )
            # Generic client message on purpose — str(exc) may contain
            # SQL fragments / file paths; the full exception is in the
            # log line above.
            raise TenantProvisioningFailed("Tenant provisioning failed") from exc

        tenant = result["tenant"]
        logger.info(
            "tenant.created actor=%s schema=%s domain=%s admin_email=%s ip=%s",
            request.user.id,
            tenant.schema_name,
            domain,
            admin_email,
            client_ip(request),
        )
        alert_tenant_login_change("Tenant and its first admin created", tenant)
        return Response(
            {
                "id": tenant.id,
                "schema_name": tenant.schema_name,
                "name": tenant.name,
                "domain": domain,
                "created_on": tenant.created_at,
                "admin_email": admin_email,
                "message": "Tenant created successfully with admin user",
            },
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(
        tags=["super-admin"],
        summary="Get tenant details",
        responses={
            200: TenantDetailResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
    )
    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        with schema_context("public"):
            tenant = _manageable_tenant(pk)
            domains = tenant.domains.all()

            return Response(
                {
                    "id": tenant.id,
                    "schema_name": tenant.schema_name,
                    "name": tenant.name,
                    "description": tenant.description,
                    "tenant_language": tenant.tenant_language,
                    "domains": [
                        {"domain": d.domain, "is_primary": d.is_primary}
                        for d in domains
                    ],
                    "created_on": tenant.created_at,
                    "is_active": tenant.is_active,
                    "action_rate_limit_defaults": [
                        {
                            "action": action.value,
                            "display_name": action.label,
                            **DEFAULT_ACTION_RATE_LIMITS[action],
                        }
                        for action in RateLimitedAction
                    ],
                    "action_rate_limit_overrides": (tenant.action_rate_limit_overrides),
                },
                status=status.HTTP_200_OK,
            )

    @extend_schema(
        tags=["super-admin"],
        summary="Update tenant",
        request=UpdateTenantRequestSerializer,
        responses={
            200: UpdateTenantResponseSerializer,
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
    )
    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        # Validate FIRST (outside the try) so a 400 isn't masked as a 404.
        # ``partial=True`` keeps the present-keys-only semantics the
        # ``in validated`` checks below rely on.
        serializer = UpdateTenantRequestSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data
        with schema_context("public"):
            tenant = _manageable_tenant(pk)

            if "name" in validated:
                tenant.name = validated["name"]
            if "description" in validated:
                tenant.description = validated["description"]
            if "is_active" in validated:
                tenant.is_active = validated["is_active"]
            previous_overrides = tenant.action_rate_limit_overrides
            if "action_rate_limit_overrides" in validated:
                tenant.action_rate_limit_overrides = validated[
                    "action_rate_limit_overrides"
                ]

            tenant.save()

            logger.info(
                "tenant.updated actor=%s schema=%s ip=%s fields=%s",
                request.user.id,
                tenant.schema_name,
                client_ip(request),
                sorted(
                    set(validated.keys())
                    & {
                        "name",
                        "description",
                        "is_active",
                        "action_rate_limit_overrides",
                    }
                ),
            )
            if "action_rate_limit_overrides" in validated:
                logger.info(
                    "tenant.rate_limits_changed actor=%s schema=%s from=%s to=%s",
                    request.user.id,
                    tenant.schema_name,
                    json.dumps(previous_overrides, sort_keys=True),
                    json.dumps(tenant.action_rate_limit_overrides, sort_keys=True),
                )

            return Response(
                {
                    "id": tenant.id,
                    "schema_name": tenant.schema_name,
                    "name": tenant.name,
                    "message": "Tenant updated successfully",
                },
                status=status.HTTP_200_OK,
            )

    # ── Nested resources ─────────────────────────────────────────────────────

    @extend_schema(
        tags=["super-admin"],
        summary="List users of a tenant",
        responses={
            200: TenantUserListResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["get"])
    def users(self, request: Request, pk: str | None = None) -> Response:
        with schema_context("public"):
            tenant = _manageable_tenant(pk)

        with _tenant_schema_or_409(tenant):
            user_model = get_user_model()

            users = user_model.objects.all().order_by("last_name", "first_name")

            def serialize_user(user: Any) -> dict[str, Any]:
                return {
                    "id": user.id,
                    "first_name": user.first_name,
                    "last_name": user.last_name,
                    "email": user.email,
                    "roles": user.roles or [],
                    "is_active": user.is_active,
                    "account_status": user.account_status,
                    "date_joined": user.date_joined,
                    "last_login": user.last_login,
                }

            admin_users = [
                serialize_user(user) for user in users if "admin" in (user.roles or [])
            ]
            other_users = [
                serialize_user(user)
                for user in users
                if "admin" not in (user.roles or [])
            ]

            return Response(
                {"admin_users": admin_users, "other_users": other_users},
                status=status.HTTP_200_OK,
            )

    @extend_schema(
        tags=["super-admin"],
        summary="List resellers of a tenant",
        responses={
            200: ResellerListItemSerializer(many=True),
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["get"])
    def resellers(self, request: Request, pk: str | None = None) -> Response:
        with schema_context("public"):
            tenant = _manageable_tenant(pk)

        with _tenant_schema_or_409(tenant):
            from apps.commissioning.models import Reseller

            resellers = Reseller.objects.filter(
                is_reseller=True, is_active_reseller=True
            ).order_by("name_for_member_pages", "customer_number")
            data = [
                {
                    "id": str(reseller.id),
                    "customer_number": reseller.customer_number,
                    "filial_number": reseller.filial_number,
                    "name_for_member_pages": reseller.name_for_member_pages,
                    "linked_user_id": (
                        str(reseller.linked_user_id)
                        if reseller.linked_user_id
                        else None
                    ),
                    "display": (
                        reseller.name_for_member_pages
                        or f"Reseller #{reseller.customer_number or reseller.id}"
                    ),
                }
                for reseller in resellers
            ]
            return Response(data, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["super-admin"],
        summary="Create admin user for a tenant",
        request=CreateTenantAdminRequestSerializer,
        responses={
            201: CreateTenantAdminResponseSerializer,
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"], url_path="create-admin")
    def create_admin(self, request: Request, pk: str | None = None) -> Response:
        serializer = CreateTenantAdminRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        first_name = serializer.validated_data["first_name"]
        last_name = serializer.validated_data["last_name"]
        email = serializer.validated_data["email"]
        password = serializer.validated_data["password"]

        with schema_context("public"):
            tenant = _manageable_tenant(pk)

        with _tenant_schema_or_409(tenant):
            user_model = get_user_model()

            # ``iexact``: ``create_user`` derives the unique ``username``
            # from ``email.lower()``, so a case variant is the same account
            # and would otherwise slip past this check into the constraint.
            if user_model.objects.filter(email__iexact=email).exists():
                raise UserEmailExists()

            try:
                user = user_model.objects.create_user(
                    first_name=first_name,
                    last_name=last_name,
                    email=email,
                    password=password,
                    is_active=True,
                    account_status="active",
                    roles=["admin"],
                )
            except IntegrityError as exc:
                # TOCTOU: a concurrent create won the race past the .exists()
                # pre-check above. The unique email/username constraint is the
                # source of truth — map to the precise 400, not a generic 500.
                raise UserEmailExists() from exc

            logger.info(
                "tenant.admin_created actor=%s tenant=%s target_user=%s "
                "target_email=%s ip=%s",
                request.user.id,
                tenant.schema_name,
                user.id,
                email,
                client_ip(request),
            )
            alert_tenant_login_change("Tenant admin created", tenant)

            return Response(
                {
                    "id": user.id,
                    "email": user.email,
                    "message": f"Admin user created for tenant '{tenant.name}'",
                },
                status=status.HTTP_201_CREATED,
            )

    @extend_schema(
        tags=["super-admin"],
        summary="Create user for a tenant with custom roles",
        request=CreateTenantUserRequestSerializer,
        responses={
            201: CreateTenantUserResponseSerializer,
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=["post"], url_path="create-user")
    def create_user(self, request: Request, pk: str | None = None) -> Response:
        serializer = CreateTenantUserRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        first_name = data["first_name"]
        last_name = data["last_name"]
        email = data["email"]
        password = data["password"]
        roles = data.get("roles", [])
        reseller_id = data.get("reseller_id") or None

        _validate_role_selection(roles)

        if reseller_id and "customer" not in roles:
            raise InvalidRoles(
                "reseller_id can only be set when 'customer' is in roles"
            )

        try:
            with schema_context("public"):
                tenant = _manageable_tenant(pk)

            with _tenant_schema_or_409(tenant):
                user_model = get_user_model()

                # ``iexact``: ``create_user`` derives the unique ``username``
                # from ``email.lower()``, so a case variant is the same account
                # and would otherwise slip past this check into the constraint.
                if user_model.objects.filter(email__iexact=email).exists():
                    raise UserEmailExists()

                invalid_roles = set(roles) - VALID_ROLES
                if invalid_roles:
                    raise InvalidRoles(
                        f"Invalid roles: {', '.join(sorted(invalid_roles))}"
                    )

                # Atomic so a reseller-link failure (ResellerNotFound /
                # ResellerAlreadyLinked) rolls back the just-created privileged
                # user instead of leaving an orphaned, login-capable account
                # that also blocks the corrective retry (UserEmailExists).
                # Requests run in autocommit (no ATOMIC_REQUESTS), so this is
                # required — mirrors create_user_with_invite's @transaction.atomic.
                with transaction.atomic():
                    user = user_model.objects.create_user(
                        first_name=first_name,
                        last_name=last_name,
                        email=email,
                        password=password,
                        is_active=True,
                        account_status="active",
                        roles=roles,
                    )

                    linked_reseller_id = None
                    if reseller_id:
                        from apps.commissioning.models import Reseller

                        try:
                            reseller = Reseller.objects.get(id=reseller_id)
                        except Reseller.DoesNotExist:
                            raise ResellerNotFound(
                                f"Reseller '{reseller_id}' not found"
                            ) from None
                        if reseller.linked_user_id and str(
                            reseller.linked_user_id
                        ) != str(user.id):
                            raise ResellerAlreadyLinked(
                                "This reseller is already linked to another user"
                            )
                        reseller.linked_user = user
                        reseller.save(update_fields=["linked_user"])
                        linked_reseller_id = str(reseller.id)

                logger.info(
                    "tenant.user_created actor=%s tenant=%s target_user=%s "
                    "target_email=%s roles=%s ip=%s",
                    request.user.id,
                    tenant.schema_name,
                    user.id,
                    email,
                    sorted(roles),
                    client_ip(request),
                )
                alert_tenant_login_change("Tenant user created", tenant)

                return Response(
                    {
                        "id": user.id,
                        "email": user.email,
                        "roles": user.roles,
                        "reseller_id": linked_reseller_id,
                        "message": f"User created for tenant '{tenant.name}'",
                    },
                    status=status.HTTP_201_CREATED,
                )

        except IntegrityError as exc:
            # TOCTOU: a concurrent create won the race past the .exists()
            # pre-check. Caught on the OUTER try (not inside the atomic, where
            # the connection is already broken) and mapped to the precise 400.
            raise UserEmailExists() from exc

    @extend_schema(
        tags=["super-admin"],
        summary="Update roles of a tenant user",
        request=UpdateUserRolesRequestSerializer,
        responses={
            200: UpdateUserRolesResponseSerializer,
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
    )
    @action(
        detail=True,
        methods=["patch"],
        url_path="users/(?P<user_id>[^/.]+)/roles",
    )
    def update_user_roles(
        self,
        request: Request,
        pk: str | None = None,
        user_id: str | None = None,
    ) -> Response:
        serializer = UpdateUserRolesRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        roles = serializer.validated_data["roles"]
        force = serializer.validated_data.get("force", False)

        from apps.accounts.services.user_admin_service import (
            another_active_admin_remains,
            ensure_member_role_matches_record,
        )
        from apps.authz.roles import Role, validate_role_combination

        # Reject unknown roles (mirrors create_user + the in-tenant
        # update_user_admin) — a typo'd role must be a 400, never silently
        # filtered into a different effective role set.
        invalid_roles = set(roles) - VALID_ROLES
        if invalid_roles:
            raise InvalidRoles(f"Invalid roles: {', '.join(sorted(invalid_roles))}")
        combo_err = validate_role_combination(roles)
        if combo_err:
            raise InvalidRoles(combo_err)

        user_model = get_user_model()

        try:
            with schema_context("public"):
                tenant = _manageable_tenant(pk)

            # Atomic so the role change + reseller unlink are all-or-nothing
            # (no role/reseller-link desync on a partial failure).
            with _tenant_schema_or_409(tenant), transaction.atomic():
                user = user_model.objects.get(id=user_id)
                previous_roles = list(user.roles or [])
                ensure_member_role_matches_record(user, roles)

                # Refuse to demote the tenant's last active admin; the check takes
                # the lock the tenant's own admin page takes.
                removing_admin = (
                    Role.ADMIN in previous_roles and Role.ADMIN not in roles
                )
                if (
                    removing_admin
                    and not force
                    and not another_active_admin_remains(user)
                ):
                    raise LastAdminProtected(
                        "Cannot remove the 'admin' role from the tenant's "
                        "last active admin. Pass force=true to override."
                    )

                user.roles = roles
                user.save(update_fields=["roles", "updated_at"])

                # Drop reseller link if 'customer' is no longer in roles.
                if "customer" not in roles:
                    from apps.commissioning.models import Reseller

                    Reseller.objects.filter(linked_user=user).update(linked_user=None)

                logger.info(
                    "user.roles_changed actor=%s tenant=%s target_user=%s "
                    "target_email=%s before=%s after=%s ip=%s",
                    request.user.id,
                    tenant.schema_name,
                    user.id,
                    user.email,
                    sorted(previous_roles),
                    sorted(roles),
                    client_ip(request),
                )
                if set(roles) != set(previous_roles):
                    alert_tenant_login_change("Tenant user's roles changed", tenant)

                return Response(
                    {
                        "id": user.id,
                        "roles": user.roles,
                        "message": f"Roles updated for user '{user.email}'",
                    },
                    status=status.HTTP_200_OK,
                )

        except user_model.DoesNotExist:
            raise TenantUserNotFound("User not found in this tenant") from None
