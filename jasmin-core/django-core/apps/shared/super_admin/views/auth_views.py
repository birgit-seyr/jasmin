from __future__ import annotations

import logging
import time
import uuid
from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from django_tenants.utils import schema_context
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers as drf_serializers
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework_simplejwt.exceptions import TokenBackendError, TokenError
from rest_framework_simplejwt.state import token_backend
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from apps.shared.auth_cookies import (
    clear_super_admin_refresh_cookie,
    get_super_admin_refresh_token,
    set_super_admin_refresh_cookie,
)
from apps.shared.request_utils import body, client_ip
from apps.shared.same_origin import require_same_origin
from apps.shared.tenants.models import Tenant
from core.jwt_tokens import encoded_token
from core.serializers import ErrorResponseSerializer
from core.throttling import set_throttle_scope

from ..alerts import alert_super_admin_locked, alert_super_admin_sign_in
from ..errors import (
    NotSuperAdminToken,
    RefreshTokenInvalid,
    RefreshTokenMissing,
    SuperAdminAccountDisabled,
    SuperAdminAccountLocked,
    SuperAdminInvalidCredentials,
    SuperAdminMissingCredentials,
)
from ..lockout import is_locked, register_failure, reset_failures
from ..models import SuperAdmin, SuperAdminBlacklistedToken
from ..permissions import IsSuperAdmin, super_admin_user
from ..serializers import (
    SessionTenantSerializer,
    SessionUserSerializer,
    SuperAdminLoginRequestSerializer,
)
from .authentication import SuperAdminJWTAuthentication

logger = logging.getLogger("super_admin")

# Names one sign-in across every refresh token rotated from it.
SIGN_IN_ID_CLAIM = "sid"
# How long after a rotation the old refresh token may still come back without
# ending its sign-in, as in the tenant realm: two tabs refreshing at once, or a
# response lost on the way.
REFRESH_REPLAY_GRACE = timedelta(seconds=60)

# Claims preserved across an access-token rotation. Mirrors the
# ``_CARRY_CLAIMS`` in ``apps/accounts/services/step_up_service.py``
# — the super-admin step-up endpoint keeps the public-schema set
# (``is_super_admin`` / ``schema`` / ``user_role`` / identity claims)
# because they're what ``IsSuperAdmin`` and downstream views read.
_STEP_UP_CARRY_CLAIMS = (
    "user_id",
    "email",
    "is_super_admin",
    "schema",
    "user_role",
)


class SuperAdminRefreshToken(RefreshToken):
    """RefreshToken variant that uses our own public-schema blacklist.

    The simplejwt blacklist tables live in tenant schemas (their FK to
    AUTH_USER_MODEL = accounts.JasminUser is tenant-scoped), so we ship a
    minimal SuperAdminBlacklistedToken model and check against that.
    """

    def check_blacklist(self) -> None:
        with schema_context("public"):
            jti = self.payload.get("jti")
            if jti and SuperAdminBlacklistedToken.objects.filter(jti=jti).exists():
                from rest_framework_simplejwt.exceptions import TokenError

                raise TokenError("Token is blacklisted")


def _ended_sign_in_key(sign_in_id: str) -> str:
    return f"super_admin:ended-sign-in:{sign_in_id}"


def _end_sign_in_if_replayed(
    raw_token: str, *, grace: timedelta = REFRESH_REPLAY_GRACE
) -> None:
    """End the token's sign-in when a refresh token blacklisted more than
    ``grace`` ago is sent again.

    Only one party can hold the current token of a sign-in, so the old one
    coming back means a copy may be in other hands. Ending the sign-in ends
    that copy either way, and the owner signs in again. Within the grace it is
    taken for a tab that raced its own refresh, or lost the answer to one. A
    logout passes no grace: it means to end the sign-in whoever holds its
    current token.
    """
    try:
        claims = token_backend.decode(encoded_token(raw_token), verify=True)
    except TokenBackendError:
        return
    sign_in_id = claims.get(SIGN_IN_ID_CLAIM)
    if claims.get("token_type") != "refresh" or sign_in_id is None:
        return
    with schema_context("public"):
        blacklisted_at = (
            SuperAdminBlacklistedToken.objects.filter(jti=claims.get("jti"))
            .values_list("blacklisted_at", flat=True)
            .first()
        )
    if blacklisted_at is None or timezone.now() - blacklisted_at < grace:
        return
    cache.set(
        _ended_sign_in_key(sign_in_id),
        True,
        timeout=int(settings.SESSION_MAX_AGE.total_seconds()),
    )
    logger.warning(
        "superadmin.session.ended user=%s reason=%s",
        claims.get("email", "-"),
        "replayed" if grace else "logout",
    )


def _blacklist_super_admin_token(payload: dict, *, reason: str) -> None:
    """Insert the token's JTI into the public-schema blacklist."""
    jti = payload.get("jti")
    exp = payload.get("exp")
    if not jti or not exp:
        return
    expires_at = datetime.fromtimestamp(int(exp), tz=UTC)
    with schema_context("public"):
        SuperAdminBlacklistedToken.objects.get_or_create(
            jti=jti,
            defaults={
                "expires_at": expires_at,
                "reason": reason,
                "blacklisted_at": timezone.now(),
            },
        )


def _why_session_ends(token: SuperAdminRefreshToken) -> str | None:
    """Why the refresh token's session may not go on, or ``None`` when it may.
    Stamps the sign-in time on a token minted before it was carried."""
    # Re-mint off the refresh token's identity, NOT just its claims: a
    # super-admin deactivated or deleted after login must not be able to
    # renew their session.
    with schema_context("public"):
        account = SuperAdmin.objects.filter(id=token.get("user_id")).first()
    if account is None or not account.is_active:
        return "account_missing_or_inactive"
    # ``iat`` is in whole seconds, so a token of the reset's own second counts
    # as earlier: a rotation just before the stamp must not outlive it.
    revoked_at = account.sessions_revoked_at
    if revoked_at is not None and int(token.get("iat", 0)) <= int(
        revoked_at.timestamp()
    ):
        return "session_revoked"
    sign_in_id = token.get(SIGN_IN_ID_CLAIM)
    if sign_in_id is None:
        token[SIGN_IN_ID_CLAIM] = uuid.uuid4().hex
    elif cache.get(_ended_sign_in_key(sign_in_id)):
        return "sign_in_ended"
    # The session ends ``SESSION_MAX_AGE`` after its sign-in, as in the tenant
    # realm; a token minted before the claim existed counts from now.
    auth_time = token.get("auth_time")
    if auth_time is None:
        token["auth_time"] = int(time.time())
    elif time.time() - int(auth_time) > settings.SESSION_MAX_AGE.total_seconds():
        return "session_max_age"
    return None


def _build_super_admin_session_response(user: SuperAdmin) -> Response:
    """Issue a super-admin session: access token in body + refresh cookie."""
    claims = {
        "user_id": user.id,
        "email": user.email,
        "is_super_admin": True,
        "schema": "public",
        "user_role": "super_admin",
    }

    refresh = SuperAdminRefreshToken()
    for key, value in claims.items():
        refresh[key] = value
    refresh["auth_time"] = int(time.time())
    refresh[SIGN_IN_ID_CLAIM] = uuid.uuid4().hex

    access = AccessToken()
    for key, value in claims.items():
        access[key] = value

    # Prefetch domains in one query instead of an exists()+first() pair per
    # tenant (mirrors the already-correct TenantManagementViewSet.list).
    tenants = Tenant.objects.prefetch_related("domains")
    tenant_rows = []
    for tenant in tenants:
        domains = list(tenant.domains.all())
        tenant_rows.append(
            {
                "id": tenant.id,
                "name": tenant.name,
                "schema_name": tenant.schema_name,
                "domain": domains[0].domain if domains else None,
            }
        )

    response = Response(
        {
            "access": str(access),
            "user": {
                "id": user.id,
                "email": user.email,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "is_superuser": user.is_superuser,
                "is_staff": user.is_staff,
                "permissions": ["super_admin"],
            },
            "tenants": tenant_rows,
            "is_super_admin": True,
        },
        status=status.HTTP_200_OK,
    )
    set_super_admin_refresh_cookie(response, str(refresh))
    return response


@extend_schema(
    tags=["super-admin"],
    summary="Super admin login",
    request=inline_serializer(
        name="SuperAdminLoginRequest",
        fields={
            "email": drf_serializers.EmailField(),
            "password": drf_serializers.CharField(),
        },
    ),
    responses={
        200: inline_serializer(
            name="SuperAdminLoginResponse",
            fields={
                "access": drf_serializers.CharField(),
                "user": SessionUserSerializer(),
                "tenants": SessionTenantSerializer(many=True),
                "is_super_admin": drf_serializers.BooleanField(),
            },
        ),
        400: ErrorResponseSerializer,
        403: ErrorResponseSerializer,
    },
)
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@require_same_origin
def super_admin_login_view(request: Request) -> Response:
    """Authenticate super admin user and return JWT tokens."""
    email = body(request).get("email")
    password = body(request).get("password")

    # Anything but a non-empty string is a hand-crafted body on an anonymous
    # endpoint. Refuse it here so it never reaches the per-account lockout key
    # or the ORM lookup, neither of which can take a dict or a list.
    if not (
        isinstance(email, str) and email and isinstance(password, str) and password
    ):
        raise SuperAdminMissingCredentials("Email and password are required")

    # Validate the address and normalise its spelling before it keys anything:
    # the lockout bucket, the log line and the account lookup below all have to
    # agree on one form of the same account.
    credentials = SuperAdminLoginRequestSerializer(
        data={"email": email, "password": password}
    )
    credentials.is_valid(raise_exception=True)
    email = credentials.validated_data["email"]
    password = credentials.validated_data["password"]

    with schema_context("public"):
        # ``iexact``: an account stored with an uppercase local part must still
        # authenticate against the lowercased submission above. Uniqueness is
        # on the exact string, so two rows may differ in local-part case alone
        # — a ``get()`` would raise ``MultipleObjectsReturned`` and turn the
        # platform's own login into a 500. The exact spelling wins; otherwise
        # the first case variant in sort order is tried.
        user = (
            SuperAdmin.objects.filter(email=email).first()
            or SuperAdmin.objects.filter(email__iexact=email).order_by("email").first()
        )
    # The lock is the account's, not the spelling's: ``iexact`` also matches a
    # dotless i or a long s, and a bucket per spelling would never fill. The
    # lockout folds its key the same way, so such a spelling of an address
    # without an account shares that address's bucket too.
    account_key = user.email if user is not None else email

    # Per-account brute-force lock (checked before any password work so a
    # locked account is refused regardless of source IP — the per-IP throttle
    # alone can't stop a distributed guessing attack on this credential).
    if is_locked(account_key):
        logger.warning(
            "superadmin.login.locked user=%s ip=%s reason=too_many_failures",
            email,
            client_ip(request),
        )
        raise SuperAdminAccountLocked(
            "Too many failed attempts; this account is temporarily locked"
        )

    with schema_context("public"):
        if user is None:
            # No alert when this locks: there is no account, and anyone could
            # set such mails off.
            register_failure(account_key)
            logger.warning(
                "superadmin.login.failed user=%s ip=%s reason=user_not_found",
                email,
                client_ip(request),
            )
            raise SuperAdminInvalidCredentials("Invalid credentials")

        if not user.check_password(password):
            locked = register_failure(account_key)
            logger.warning(
                "superadmin.login.failed user=%s ip=%s reason=invalid_password",
                email,
                client_ip(request),
            )
            if locked:
                alert_super_admin_locked()
            raise SuperAdminInvalidCredentials("Invalid credentials")

        if not user.is_active:
            logger.warning(
                "superadmin.login.blocked user=%s ip=%s reason=inactive",
                email,
                client_ip(request),
            )
            raise SuperAdminAccountDisabled("Account is disabled")

        reset_failures(account_key)
        user.last_login = timezone.now()
        user.save(update_fields=["last_login"])
        logger.info(
            "superadmin.login.success user=%s ip=%s",
            user.email,
            client_ip(request),
        )
        response = _build_super_admin_session_response(user)
        alert_super_admin_sign_in()
        return response


# DRF reads ``throttle_scope`` off the wrapped view CLASS, not the function
# (see the tenant login view for the same idiom). Anti-brute-force on the
# highest-privilege login — keyed by IP (unauthenticated).
set_throttle_scope(super_admin_login_view, "super_admin_login")


@extend_schema(
    tags=["super-admin"],
    summary="Super admin logout",
    description=(
        "No request body — the refresh token travels in the HttpOnly "
        "cookie, never in the payload."
    ),
    request=None,
    responses={
        200: inline_serializer(
            name="SuperAdminLogoutResponse",
            fields={"message": drf_serializers.CharField()},
        ),
    },
)
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@require_same_origin
def super_admin_logout_view(request: Request) -> Response:
    """Logout super admin by blacklisting the refresh token and clearing cookie.

    AllowAny on purpose: if the access token has expired, the user must still
    be able to invalidate the refresh token. The refresh token is read from
    the HttpOnly cookie.
    """
    refresh_token: str | None = get_super_admin_refresh_token(request)

    response = Response(
        {"message": "Successfully logged out"}, status=status.HTTP_200_OK
    )
    clear_super_admin_refresh_cookie(response)

    if not refresh_token:
        return response

    try:
        token = SuperAdminRefreshToken(encoded_token(refresh_token))
    except TokenError:
        logger.warning(
            "superadmin.logout.failed ip=%s reason=invalid_token",
            client_ip(request),
        )
        # A cookie that was already rotated: whoever rotated it holds the
        # sign-in's current token, which this logout has to end as well.
        _end_sign_in_if_replayed(refresh_token, grace=timedelta(0))
        return response

    _blacklist_super_admin_token(token.payload, reason="logout")

    logger.info(
        "superadmin.logout.success user=%s ip=%s",
        token.payload.get("email", "-"),
        client_ip(request),
    )
    return response


# Anonymous and it writes a blacklist row: anti-flood, as on the tenant logout.
set_throttle_scope(super_admin_logout_view, "session")


@extend_schema(
    tags=["super-admin"],
    summary="Refresh super admin JWT access token",
    description=(
        "No request body — the refresh token travels in the HttpOnly "
        "cookie, never in the payload."
    ),
    request=None,
    responses={
        200: inline_serializer(
            name="SuperAdminRefreshResponse",
            fields={
                "access": drf_serializers.CharField(),
                "is_super_admin": drf_serializers.BooleanField(),
                "schema": drf_serializers.CharField(),
            },
        ),
        401: ErrorResponseSerializer,
    },
)
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@require_same_origin
def super_admin_token_refresh_view(request: Request) -> Response:
    """Refresh super admin JWT access token (cookie-based, with rotation)."""
    refresh_token: str | None = get_super_admin_refresh_token(request)
    if not refresh_token:
        raise RefreshTokenMissing("Refresh token is required")

    try:
        token = SuperAdminRefreshToken(encoded_token(refresh_token))
    except TokenError:
        logger.warning(
            "superadmin.refresh.failed ip=%s reason=invalid_or_expired",
            client_ip(request),
        )
        _end_sign_in_if_replayed(refresh_token)
        raise RefreshTokenInvalid("Invalid or expired refresh token") from None

    if not token.get("is_super_admin", False):
        logger.warning(
            "superadmin.refresh.failed ip=%s reason=not_superadmin_token",
            client_ip(request),
        )
        raise NotSuperAdminToken("Invalid token: not a super admin token")

    end_reason = _why_session_ends(token)
    if end_reason is not None:
        logger.warning(
            "superadmin.refresh.failed ip=%s reason=%s", client_ip(request), end_reason
        )
        raise RefreshTokenInvalid("Invalid or expired refresh token")

    access_token = token.access_token
    access_token["is_super_admin"] = True
    access_token["schema"] = "public"
    access_token["user_role"] = "super_admin"

    # Refresh-token rotation: blacklist the old jti, then mint a new refresh.
    new_refresh = None
    if settings.SIMPLE_JWT.get("ROTATE_REFRESH_TOKENS"):
        if settings.SIMPLE_JWT.get("BLACKLIST_AFTER_ROTATION"):
            _blacklist_super_admin_token(token.payload, reason="rotation")
        token.set_jti()
        token.set_exp()
        token.set_iat()
        new_refresh = token

    response = Response(
        {"access": str(access_token), "is_super_admin": True, "schema": "public"},
        status=status.HTTP_200_OK,
    )
    if new_refresh is not None:
        set_super_admin_refresh_cookie(response, str(new_refresh))
    return response


# As the logout above, and the tenant refresh.
set_throttle_scope(super_admin_token_refresh_view, "session")


# --------------------------------------------------------------------------- #
# Step-up authentication (super-admin variant)                                #
# --------------------------------------------------------------------------- #


@extend_schema(
    tags=["super-admin"],
    summary="Step-up authentication for super-admin destructive endpoints",
    description=(
        "Re-verifies the super-admin's password and returns a new access "
        "token carrying ``step_up_verified_at``. Mirrors the tenant-side "
        "``/api/auth/step-up/`` endpoint; the two are siblings because "
        "super-admin tokens are minted by a separate JWT path and the "
        "tenant endpoint runs under tenant authentication. The frontend "
        "interceptor calls whichever endpoint matches the current host."
    ),
    request=inline_serializer(
        name="SuperAdminStepUpRequest",
        fields={
            "password": drf_serializers.CharField(),
        },
    ),
    responses={
        200: inline_serializer(
            name="SuperAdminStepUpResponse",
            fields={
                "access": drf_serializers.CharField(),
                "ttl_seconds": drf_serializers.IntegerField(),
            },
        ),
        400: ErrorResponseSerializer,
        401: ErrorResponseSerializer,
        403: ErrorResponseSerializer,
    },
)
@api_view(["POST"])
@authentication_classes([SuperAdminJWTAuthentication])
@permission_classes([IsSuperAdmin])
def super_admin_step_up_view(request: Request) -> Response:
    """Issue a fresh super-admin access token with the step-up claim."""
    from apps.accounts.errors import InvalidCredentials

    user = super_admin_user(request)
    email = user.email

    # Step-up re-verifies the login credential, so its failures spend the same
    # per-account budget the login view keeps: one counter per credential, not
    # per endpoint. They are COUNTED here but deliberately not ENFORCED. The
    # login view registers a failure for any submitted address, matching
    # account or not, so refusing step-up on that shared counter would let an
    # anonymous caller lock the operator out of every step-up-gated action by
    # guessing against a known address. The guessing rate is already capped by
    # the ``super_admin_login`` throttle scope this endpoint shares.
    password = body(request).get("password") or ""
    if not password or not user.check_password(password):
        locked = register_failure(email)
        logger.warning(
            "superadmin.step_up.verify_failed user=%s ip=%s",
            email,
            client_ip(request),
        )
        if locked:
            alert_super_admin_locked()
        raise InvalidCredentials("Incorrect password.")

    current_payload = getattr(request.auth, "payload", None) or {}
    access = AccessToken()
    for claim in _STEP_UP_CARRY_CLAIMS:
        if claim in current_payload:
            access[claim] = current_payload[claim]
    # Ends when the presented token would have, so step-ups can't chain a
    # session past its lifetime.
    if "exp" in current_payload:
        access["exp"] = current_payload["exp"]
    access["step_up_verified_at"] = int(time.time())

    reset_failures(email)
    logger.info(
        "superadmin.step_up.verified user=%s ip=%s ttl=%ss",
        email,
        client_ip(request),
        settings.STEP_UP_TTL_SECONDS,
    )
    return Response(
        {"access": str(access), "ttl_seconds": settings.STEP_UP_TTL_SECONDS},
        status=status.HTTP_200_OK,
    )


# Re-confirming the super-admin password is the same brute-force surface as
# logging in — share the strict scope (keyed by super-admin pk here, since
# the request is authenticated).
set_throttle_scope(super_admin_step_up_view, "super_admin_login")
