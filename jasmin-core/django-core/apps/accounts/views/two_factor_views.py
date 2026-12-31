"""HTTP layer for two-factor auth.

Six endpoints under ``/api/auth/two-factor/``:

    GET    status/                         Read the user's current state.
    POST   enroll-start/                   Mint a pending TwoFactorDevice + return
                                           the QR provisioning URI.
    POST   enroll-confirm/                 Verify the first code, activate the
                                           device, return recovery codes.
    POST   verify/                         Second step of login — exchange
                                           (challenge_token, code) for a real
                                           access + refresh JWT.
    POST   disable/                        Tear down TOTP + recovery devices.
                                           Requires a valid current code.
    POST   recovery-codes/regenerate/      Mint a fresh batch of recovery
                                           codes. Requires a TOTP code (not a
                                           recovery code — that path would
                                           let a thief lock out the owner).

Errors raised by the service layer
(``apps.accounts.errors.TwoFactor*``) become the canonical JSON response
via ``core.exception_handler``. Views just orchestrate.
"""

from __future__ import annotations

import logging

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from apps.shared.auth_cookies import (
    get_tenant_refresh_token,
    set_tenant_refresh_cookie,
)
from apps.shared.request_utils import body, client_ip, request_tenant
from apps.shared.same_origin import require_same_origin
from core.serializers import ErrorResponseSerializer
from core.throttling import set_throttle_scope

from ..errors import AccountLocked, AuthError, TwoFactorChallengeInvalid
from ..permissions import RequiresStepUp
from ..serializers import (
    LoginResponseSerializer,
    MessageResponseSerializer,
    TwoFactorCodeRequestSerializer,
    TwoFactorEnrolConfirmRequestSerializer,
    TwoFactorEnrolStartRequestSerializer,
    TwoFactorEnrolStartResponseSerializer,
    TwoFactorRecoveryCodesResponseSerializer,
    TwoFactorStatusResponseSerializer,
    TwoFactorVerifyRequestSerializer,
)
from ..services import (
    end_replaced_sign_in,
    issue_post_two_factor_tokens,
    login_lockout,
    notify_of_sign_in,
    restart_session,
    revoke_all_sessions,
    two_factor_service,
)
from .auth_views import _login_payload

logger = logging.getLogger("authentication")


def _resolve_enrolling_user(request):
    """The user to enrol. A logged-in caller (voluntary enrolment from the
    profile page) uses their session; a caller blocked at login by the
    role-mandated-2FA gate presents the ``enrolment_token`` issued on that
    path instead — so the gate can't deadlock (those users have no session
    yet). Raises ``AuthError`` when neither is present."""
    if request.user.is_authenticated:
        return request.user
    raw_token = body(request).get("enrolment_token")
    if raw_token is not None and not isinstance(raw_token, str):
        # Anonymous endpoint: a non-string token is a hand-crafted body, and
        # refusing it as invalid keeps it away from ``.strip()``, which would
        # answer with a 500 instead.
        raise TwoFactorChallengeInvalid("Enrolment token is not valid.")
    token = (raw_token or "").strip()
    if not token:
        raise AuthError("Authentication or an enrolment token is required.")
    return two_factor_service.consume_enrolment_token(
        enrolment=token, tenant_schema=request_tenant(request).schema_name
    )


# --------------------------------------------------------------------------- #
# Status                                                                      #
# --------------------------------------------------------------------------- #


@extend_schema(
    tags=["Auth — Two-factor"],
    summary="Read 2FA status for the current user",
    responses={
        200: TwoFactorStatusResponseSerializer,
        401: ErrorResponseSerializer,
    },
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def two_factor_status_view(request):
    state = two_factor_service.status_for_user(request.user)
    return Response(
        {
            "enrolled": state.enrolled,
            "enrolled_at": state.enrolled_at,
            "recovery_codes_remaining": state.recovery_codes_remaining,
        }
    )


# --------------------------------------------------------------------------- #
# Enrolment                                                                   #
# --------------------------------------------------------------------------- #


@extend_schema(
    tags=["Auth — Two-factor"],
    summary="Begin 2FA enrolment — returns the provisioning URI / QR data",
    description=(
        "Called with a session, it needs a fresh step-up (403 "
        "``auth.step_up_required`` otherwise); called with an enrolment token, "
        "it doesn't."
    ),
    request=TwoFactorEnrolStartRequestSerializer,
    responses={
        200: TwoFactorEnrolStartResponseSerializer,
        400: ErrorResponseSerializer,
        401: ErrorResponseSerializer,
        403: ErrorResponseSerializer,
    },
)
@api_view(["POST"])
@permission_classes([AllowAny])
def two_factor_enroll_start_view(request):
    # AllowAny + manual resolution so a user blocked at login by the
    # role-mandated-2FA gate (no session) can enrol via their enrolment_token;
    # a logged-in user still enrols via their session. See _resolve_enrolling_user.
    user = _resolve_enrolling_user(request)
    if request.user.is_authenticated:
        # From a session it takes the password again: whoever holds only the
        # session (a script injected into the page, an unlocked browser) could
        # otherwise put their own authenticator on the account and lock the
        # owner out. Enrolment can't be confirmed without a started one.
        RequiresStepUp().has_permission(request, None)
    tenant = request_tenant(request)
    issuer = f"Jasmin — {tenant.name}" if tenant.name else "Jasmin"
    start = two_factor_service.start_enrollment(user=user, issuer=issuer)
    return Response(
        {"secret": start.secret, "provisioning_uri": start.provisioning_uri}
    )


@extend_schema(
    tags=["Auth — Two-factor"],
    summary="Confirm enrolment by submitting the first TOTP code",
    request=TwoFactorEnrolConfirmRequestSerializer,
    responses={
        200: TwoFactorRecoveryCodesResponseSerializer,
        400: ErrorResponseSerializer,
        401: ErrorResponseSerializer,
    },
)
@api_view(["POST"])
@permission_classes([AllowAny])
@require_same_origin
def two_factor_enroll_confirm_view(request):
    # AllowAny + manual resolution — same enrolment-token path as enroll-start.
    user = _resolve_enrolling_user(request)
    # The enrolment_token is resolved above, before the body is validated, so a
    # bad one is refused with its own code rather than as a validation error.
    serializer = TwoFactorEnrolConfirmRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    code = serializer.validated_data["code"].strip()
    result = two_factor_service.confirm_enrollment(user=user, code=code)
    response = Response({"recovery_codes": result.recovery_codes})
    # The sessions signed in with the password alone end here. A session
    # caller's browser gets a new one in their place, which its next request
    # picks up through the silent refresh.
    if request.user.is_authenticated:
        session = restart_session(user=user, tenant=request_tenant(request))
        set_tenant_refresh_cookie(response, session.refresh)
    else:
        revoke_all_sessions(user)
    return response


# Both are part of signing in for a user the 2FA mandate stops at the login,
# so they take the login view's per-IP bucket.
set_throttle_scope(two_factor_enroll_start_view, "login")
set_throttle_scope(two_factor_enroll_confirm_view, "login")


# --------------------------------------------------------------------------- #
# Verify (login second step)                                                  #
# --------------------------------------------------------------------------- #


@extend_schema(
    tags=["Auth — Two-factor"],
    summary="Exchange a login challenge token + code for real JWTs",
    request=TwoFactorVerifyRequestSerializer,
    responses={
        200: LoginResponseSerializer,
        400: ErrorResponseSerializer,
        429: ErrorResponseSerializer,
    },
)
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@require_same_origin
def two_factor_verify_view(request):
    serializer = TwoFactorVerifyRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    challenge_token = serializer.validated_data["challenge_token"].strip()
    code = serializer.validated_data["code"].strip()
    tenant = request_tenant(request)

    user = None
    try:
        user = two_factor_service.consume_challenge_token(
            challenge=challenge_token, tenant_schema=tenant.schema_name
        )
        # A challenge stays valid for its whole lifetime, however many codes
        # it carries, so the lock is checked here as well as at the password.
        login_lockout.refuse_if_locked(request, user.email)
        two_factor_service.verify_code(user=user, code=code)
    except AuthError as exc:
        logger.warning(
            "2fa.verify_failed tenant=%s ip=%s reason=%s",
            tenant.schema_name,
            client_ip(request),
            exc.message,
        )
        # A wrong code counts toward the (email, IP) lockout like a wrong
        # password: it is checked outside ``authenticate()``, so axes counts it
        # only through this report. Not without a user (a bad or expired
        # challenge guesses no code), and not the lock's own refusal, which
        # must not extend the lock.
        if user is not None and not isinstance(exc, AccountLocked):
            login_lockout.record_failure(request, user.email)
        raise

    login_lockout.clear_failures(request, user.email)
    result = issue_post_two_factor_tokens(user=user, tenant=tenant)
    logger.info(
        "login.success_2fa user=%s tenant=%s ip=%s",
        user.email,
        tenant.schema_name,
        client_ip(request),
    )
    end_replaced_sign_in(
        get_tenant_refresh_token(request), tenant_schema=tenant.schema_name
    )
    notify_of_sign_in(user, ip_address=client_ip(request))
    response = Response(
        _login_payload(result=result, tenant=tenant),
        status=status.HTTP_200_OK,
    )
    set_tenant_refresh_cookie(response, result.refresh)
    return response


# Login throttle scope so /verify/ shares the same per-IP bucket as
# /login/ — stops the second step from being brute-forced independently.
set_throttle_scope(two_factor_verify_view, "login")


# --------------------------------------------------------------------------- #
# Disable                                                                     #
# --------------------------------------------------------------------------- #


@extend_schema(
    tags=["Auth — Two-factor"],
    summary="Disable 2FA (requires a current TOTP or recovery code)",
    request=TwoFactorCodeRequestSerializer,
    responses={
        200: MessageResponseSerializer,
        400: ErrorResponseSerializer,
        401: ErrorResponseSerializer,
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def two_factor_disable_view(request):
    serializer = TwoFactorCodeRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    code = serializer.validated_data["code"].strip()
    two_factor_service.disable(user=request.user, code=code)
    return Response({"message": "Two-factor auth disabled."})


# --------------------------------------------------------------------------- #
# Regenerate recovery codes                                                   #
# --------------------------------------------------------------------------- #


@extend_schema(
    tags=["Auth — Two-factor"],
    summary="Mint a fresh batch of recovery codes (requires TOTP code)",
    request=TwoFactorCodeRequestSerializer,
    responses={
        200: TwoFactorRecoveryCodesResponseSerializer,
        400: ErrorResponseSerializer,
        401: ErrorResponseSerializer,
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def two_factor_regenerate_recovery_codes_view(request):
    serializer = TwoFactorCodeRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    code = serializer.validated_data["code"].strip()
    codes = two_factor_service.regenerate_recovery_codes(user=request.user, code=code)
    return Response({"recovery_codes": codes})
