"""Authentication & profile services.

Exceptions raised here (``apps.accounts.errors``) are translated into HTTP
responses by ``core.exception_handler`` — views do not catch them.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.models import update_last_login
from django.core.cache import cache
from django.utils import timezone
from redis.exceptions import RedisError
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.tokens import RefreshToken, Token

from apps.authz.roles import Role
from core.jwt_tokens import encoded_token

from ..errors import (
    AccountBlocked,
    InvalidCredentials,
    InvalidToken,
    TenantMismatch,
    TwoFactorEnrolmentRequired,
)
from . import login_lockout, two_factor_service

if TYPE_CHECKING:
    # Type-only: the runtime path goes through ``get_user_model()``, so this
    # module works under a host whose ``AUTH_USER_MODEL`` is something else.
    from ..models import JasminUser

logger = logging.getLogger("authentication")

# The refresh-token claim holding the user's ``session_generation`` at login.
SESSION_GENERATION_CLAIM = "session_generation"
# The refresh-token claim holding when the session signed in (POSIX seconds),
# which rotation keeps; ``SESSION_MAX_AGE`` counts from it.
AUTH_TIME_CLAIM = "auth_time"
# The refresh-token claim naming the sign-in, which rotation keeps: every token
# rotated from one sign-in carries the same id, so a replay ends that sign-in
# and leaves the user's other devices signed in.
SESSION_ID_CLAIM = "sid"
# A rotated-away refresh token sent again within this window is a tab that
# raced another (one without Web Locks retries after half a second); later, it
# is a copy of the session held somewhere else.
REFRESH_REPLAY_GRACE = timedelta(seconds=60)


# --------------------------------------------------------------------------- #
# Login                                                                        #
# --------------------------------------------------------------------------- #


_BLOCK_MESSAGES = {
    "pending_approval": (
        "Your account is pending admin approval. Please wait for confirmation."
    ),
    "pending_invitation": "Please check your email to complete registration.",
    "inactive": "Your account has been deactivated. Please contact support.",
}


@dataclass
class LoginResult:
    user: JasminUser
    access: str
    refresh: str
    member_id: str | None
    reseller_id: str | None


@dataclass
class TwoFactorChallenge:
    """Returned in place of a ``LoginResult`` when the user has 2FA active.

    Frontend posts ``challenge_token`` back to ``/api/auth/2fa/verify/``
    with the 6-digit code to obtain the real access + refresh tokens.
    """

    user: JasminUser
    challenge_token: str


def authenticate_for_tenant(
    *, request, email: str, password: str, tenant
) -> LoginResult | TwoFactorChallenge:
    # Before the password is checked, so a refused attempt is never counted
    # and can't push the end of the lock further out.
    login_lockout.refuse_if_locked(request, email)
    user = authenticate(request, username=email, password=password)
    if not user:
        raise InvalidCredentials("Invalid credentials")

    # Accepted tradeoff: the branches below return DISTINCT responses
    # for a correct password — account-status (pending / deactivated / check
    # email), a 2FA challenge, or a 403 carrying a short-lived enrolment token.
    # That is a deliberate account-state / 2FA-state oracle: it is reachable
    # ONLY after the right password, behind the 20/min login throttle and, with
    # LOGIN_LOCKOUT_ENABLED on, the (email, IP) lockout after 5 failures. The
    # enrolment token is step-scoped and expires in
    # TWO_FACTOR_ENROLMENT_LIFETIME (15m); it lets the password holder enrol
    # their own authenticator and then sign in with it, which the password
    # alone would have given them anyway while the account has no device. We
    # keep the descriptive responses because they drive the legit-user UX
    # (route to approval / registration / the enrolment wizard).
    blocker = _BLOCK_MESSAGES.get(user.account_status)
    if blocker:
        raise AccountBlocked(blocker)
    if not user.is_active:
        raise AccountBlocked("Account is disabled")

    # 2FA fork — three states:
    #   1) Active TOTP device  → issue a challenge token, NOT a JWT.
    #   2) No device + role mandates enrolment → 403; frontend routes
    #      the user into the enrolment wizard.
    #   3) No device + role doesn't mandate it → fall through, normal JWT.
    if two_factor_service.has_two_factor(user):
        challenge = two_factor_service.issue_challenge_token(
            user=user, tenant_schema=tenant.schema_name
        )
        return TwoFactorChallenge(user=user, challenge_token=challenge)
    if two_factor_service.role_requires_enrolment(user):
        # The user has NO session yet, but enroll-start/confirm need auth —
        # so hand back a short-lived, scope-limited enrolment token they can
        # present to those endpoints. Without it the gate is a login deadlock.
        raise TwoFactorEnrolmentRequired(
            "Your role requires two-factor authentication. Please enrol to continue.",
            details={
                "enrolment_token": two_factor_service.issue_enrolment_token(
                    user=user, tenant_schema=tenant.schema_name
                )
            },
        )

    # Only a completed sign-in clears the failed attempts — here, and after a
    # verified 2FA code — never a right password still waiting for its code.
    login_lockout.clear_failures(request, email)
    return _issue_login_tokens(user=user, tenant=tenant)


def issue_post_two_factor_tokens(*, user: JasminUser, tenant) -> LoginResult:
    """Mint the real access + refresh tokens after a successful 2FA verify.

    Called by the ``/api/auth/2fa/verify/`` view once the challenge token
    + 6-digit code have validated.
    """
    return _issue_login_tokens(user=user, tenant=tenant)


def notify_of_sign_in(user: JasminUser, *, ip_address: str) -> None:
    """Email the holder of an office, management or admin login that someone
    signed in with it.

    Called by the sign-in views, not where the tokens are issued: a restarted
    session is no sign-in, and a host mints its own sessions there. A farm
    without a mail server of its own sends none, and a queue that can't be
    reached never fails the sign-in.
    """
    from apps.shared.tenants.models import TenantEmailConfig
    from core.tenant_db import connection

    if not user.has_any_role((Role.OFFICE, Role.MANAGEMENT, Role.ADMIN)):
        return
    if not TenantEmailConfig.schema_has_smtp_host(connection.schema_name):
        return
    try:
        two_factor_service.send_account_notice(
            user,
            slug="accounts.signed_in",
            event="login.notice_email",
            time_variable="signed_in_at",
            extra_context={"ip_address": ip_address},
        )
    except RedisError:
        logger.exception("login.notice_not_queued user=%s", user.pk)


def _issue_login_tokens(*, user: JasminUser, tenant) -> LoginResult:
    # Stamp ``last_login`` on every successful login (direct + post-2FA). The
    # custom login flow doesn't run through SimpleJWT's
    # ``TokenObtainPairSerializer``, so ``SIMPLE_JWT["UPDATE_LAST_LOGIN"]`` never
    # fires — do it explicitly here, the single chokepoint both success paths
    # share (this runs only after the 2FA-challenge branches have returned).
    update_last_login(None, user)

    refresh = RefreshToken.for_user(user)
    refresh["tenant_id"] = str(tenant.schema_name)
    refresh[SESSION_GENERATION_CLAIM] = user.session_generation
    refresh[AUTH_TIME_CLAIM] = int(time.time())
    refresh[SESSION_ID_CLAIM] = uuid.uuid4().hex
    # The access token copies the refresh token's claims when it is taken, so
    # it is taken after them, as a refreshed one is.
    access = refresh.access_token
    access["tenant_name"] = str(tenant.name)
    user_roles = user.roles or ["member"]
    access["user_role"] = user_roles[0]

    member_id, reseller_id = _linked_record_ids(user)
    return LoginResult(
        user=user,
        access=str(access),
        refresh=str(refresh),
        member_id=member_id,
        reseller_id=reseller_id,
    )


def _linked_record_ids(user: JasminUser) -> tuple[str | None, str | None]:
    """The ids of the member and the reseller the user's login belongs to,
    ``None`` for each the user has none of."""
    member_profile = getattr(user, "member_profile", None)
    linked_reseller = getattr(user, "linked_reseller", None)
    return (
        member_profile.id if member_profile else None,
        linked_reseller.id if linked_reseller else None,
    )


# --------------------------------------------------------------------------- #
# Refresh                                                                      #
# --------------------------------------------------------------------------- #


def refresh_access_token(
    *,
    refresh_token: str,
    tenant_schema: str | None,
    tenant_name: str | None = None,
) -> dict:
    """Validate refresh token, rotate, return access + new refresh strings,
    and the user with the ids of their member and reseller, so the client can
    rebuild the signed-in user without logging in again."""
    try:
        refresh = RefreshToken(encoded_token(refresh_token))
    except TokenError as exc:
        _end_session_if_replayed(refresh_token, tenant_schema=tenant_schema)
        raise InvalidToken(str(exc)) from exc

    token_tenant = refresh.get("tenant_id")
    if token_tenant is None:
        raise InvalidToken("Missing tenant claim")
    if not tenant_schema:
        # Tenant resolution failed upstream. Fail closed — skipping the
        # binding check here would let a token minted for tenant A be
        # refreshed against any host whose tenant could not be resolved.
        raise InvalidToken("Tenant could not be resolved")
    if token_tenant != tenant_schema:
        raise TenantMismatch("Token does not belong to this tenant")

    user = _user_whose_session_continues(refresh)

    access = refresh.access_token
    # The access token minted from the refresh carries only claims that
    # live on the REFRESH token (tenant_id). Re-stamp the login-time access
    # claims (tenant_name, user_role) so a refreshed token is claim-identical to
    # a login-minted one — no pre/post-refresh divergence for code reading them.
    access["tenant_id"] = str(tenant_schema)
    if tenant_name is not None:
        access["tenant_name"] = str(tenant_name)
    user_roles = user.roles or ["member"]
    access["user_role"] = user_roles[0]
    new_refresh: RefreshToken | None = None

    if settings.SIMPLE_JWT.get("ROTATE_REFRESH_TOKENS"):
        if settings.SIMPLE_JWT.get("BLACKLIST_AFTER_ROTATION"):
            refresh.blacklist()
        refresh.set_jti()
        refresh.set_exp()
        refresh.set_iat()
        new_refresh = refresh

    member_id, reseller_id = _linked_record_ids(user)
    return {
        "access": str(access),
        "refresh": str(new_refresh) if new_refresh is not None else None,
        "user": user,
        "member_id": member_id,
        "reseller_id": reseller_id,
    }


def _user_whose_session_continues(refresh: RefreshToken) -> JasminUser:
    """The refresh token's user, or ``InvalidToken`` when the session may not
    go on. Stamps the sign-in time on a token minted before it was carried."""
    user = get_user_model().objects.filter(pk=refresh.get("user_id")).first()
    # Session cut-off: reject any refresh from a session the user has since
    # revoked (password reset / logout-everywhere / leaving ``active``).
    # Checked on the token's own claims — NOT OutstandingToken membership — so
    # a rotated token (whose new JTI was never registered as outstanding) is
    # still killed.
    if user is not None and not _refresh_session_still_valid(refresh, user):
        raise InvalidToken("Session has been revoked. Please log in again.")
    session_id = refresh.get(SESSION_ID_CLAIM)
    if session_id is not None and cache.get(_ended_session_key(session_id)):
        raise InvalidToken("Session has been revoked. Please log in again.")

    # Re-validate the account on every refresh. The cut-off above covers the
    # revocations; ``is_active`` is what decides whether this login may hold a
    # session at all. Mirrors the super-admin refresh.
    if user is None or not user.is_active:
        raise InvalidToken("User is no longer active. Please log in again.")

    # A token minted before the claims existed counts from its first refresh.
    if session_id is None:
        refresh[SESSION_ID_CLAIM] = uuid.uuid4().hex
    auth_time = refresh.get(AUTH_TIME_CLAIM)
    if auth_time is None:
        refresh[AUTH_TIME_CLAIM] = int(time.time())
    elif time.time() - int(auth_time) > settings.SESSION_MAX_AGE.total_seconds():
        raise InvalidToken("Session has expired. Please log in again.")

    # A role that came to require 2FA ends the password-only sessions of those
    # who have no device yet; their next sign-in leads them to enrol.
    if two_factor_service.role_requires_enrolment(
        user
    ) and not two_factor_service.has_two_factor(user):
        raise InvalidToken("Two-factor authentication is required. Please log in.")
    return user


def _ended_session_key(session_id: str) -> str:
    return f"accounts:ended-session:{session_id}"


def _refresh_claims(raw_token: str) -> dict[str, Any] | None:
    """The claims of a refresh token signed here and not expired, blacklisted
    or not; ``None`` for anything else."""
    from rest_framework_simplejwt.exceptions import TokenBackendError
    from rest_framework_simplejwt.state import token_backend

    try:
        claims = token_backend.decode(encoded_token(raw_token), verify=True)
    except TokenBackendError:
        return None
    if claims.get(jwt_settings.TOKEN_TYPE_CLAIM) != "refresh":
        return None
    return claims


def _blacklisted_at(claims: dict[str, Any]) -> datetime | None:
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken

    return (
        BlacklistedToken.objects.filter(token__jti=claims.get(jwt_settings.JTI_CLAIM))
        .values_list("blacklisted_at", flat=True)
        .first()
    )


def _end_sign_in(claims: dict[str, Any], *, reason: str) -> None:
    """Refuse every later refresh of the sign-in the token belongs to.

    Held in the cache for ``SESSION_MAX_AGE``, past which none of its tokens
    could refresh anyway; its access tokens run out on their own lifetime. A
    token minted before sign-ins carried an id names none, and ends nothing.
    """
    session_id = claims.get(SESSION_ID_CLAIM)
    if session_id is None:
        return
    cache.set(
        _ended_session_key(session_id),
        True,
        timeout=int(settings.SESSION_MAX_AGE.total_seconds()),
    )
    # An ordinary logout is routine; a replayed or replaced token is not.
    logger.log(
        logging.INFO if reason == "logout" else logging.WARNING,
        "session.ended user=%s reason=%s",
        claims.get(jwt_settings.USER_ID_CLAIM),
        reason,
    )


def _end_session_if_replayed(raw_token: str, *, tenant_schema: str | None) -> None:
    """End the token's sign-in when a refresh token blacklisted more than
    ``REFRESH_REPLAY_GRACE`` ago is sent again.

    Only one party can hold the current token of a session, so the old one
    coming back means a copy may be in other hands: either the thief rotated
    first and the owner's tab sends the old token, or the other way round.
    Ending the sign-in ends the thief's copy either way, and the owner signs in
    again; the user's other sign-ins go on. A browser that lost the response
    to a refresh sends its old token too, which is why only that sign-in ends.
    """
    claims = _refresh_claims(raw_token)
    if (
        claims is None
        or tenant_schema is None
        or claims.get("tenant_id") != tenant_schema
    ):
        return
    blacklisted_at = _blacklisted_at(claims)
    if blacklisted_at is None or timezone.now() - blacklisted_at < REFRESH_REPLAY_GRACE:
        return
    _end_sign_in(claims, reason="replayed")


def end_replaced_sign_in(raw_token: str | None, *, tenant_schema: str) -> None:
    """End the sign-in of the refresh cookie a new sign-in replaces, when that
    token was already rotated away or logged out.

    A browser holds one refresh cookie, so a blacklisted one means the rest of
    its sign-in is not in this browser: its newer token went to whoever rotated
    first, or got lost. Signing in again here is the owner's answer to being
    thrown out, whether or not the replay came within ``REFRESH_REPLAY_GRACE``.
    """
    if not raw_token:
        return
    claims = _refresh_claims(raw_token)
    if claims is None or claims.get("tenant_id") != tenant_schema:
        return
    if _blacklisted_at(claims) is not None:
        _end_sign_in(claims, reason="replaced")


def _refresh_session_still_valid(
    refresh: Token | dict[str, Any], user: JasminUser
) -> bool:
    """False when the token's session was revoked.

    A token carrying :data:`SESSION_GENERATION_CLAIM` dies once
    ``revoke_all_sessions`` has counted up past it, whatever the second.

    Every token is also held against ``sessions_revoked_at``, which a
    deactivation stamps without counting up, and which is all a token minted
    before the claim existed carries. ``iat`` is a WHOLE-SECOND POSIX timestamp
    (floored at mint), so that compare is at second granularity: a user who
    resets their password and logs in again within the SAME second keeps the
    fresh session, and so does a token minted fractionally before the revoke in
    that second — the gap the generation closes.
    """
    generation = refresh.get(SESSION_GENERATION_CLAIM)
    if generation is not None and generation != user.session_generation:
        return False
    iat = refresh.get("iat")
    revoked_at = user.sessions_revoked_at
    if iat is None or revoked_at is None:
        return True
    return int(iat) >= int(revoked_at.timestamp())


# --------------------------------------------------------------------------- #
# Logout                                                                       #
# --------------------------------------------------------------------------- #


def blacklist_refresh(refresh_token: str, *, tenant_schema: str) -> str | None:
    """Best-effort logout: blacklist the token and end its sign-in. Never
    raises.

    The sign-in ends even when the token was rotated away already, as its
    newer token is then in other hands. A token of another tenant is left
    alone: a logout ends sign-ins of the tenant it is sent to only.

    Returns the id of the user the token was issued to, or ``None`` for a token
    that doesn't verify or belongs to another tenant.
    """
    claims = _refresh_claims(refresh_token)
    if claims is None or claims.get("tenant_id") != tenant_schema:
        return None
    try:
        RefreshToken(encoded_token(refresh_token)).blacklist()
    except TokenError:
        pass  # Blacklisted already.
    # After the blacklist, which must land even while Redis is unreachable:
    # the logout then still ends this token and clears the cookie.
    try:
        _end_sign_in(claims, reason="logout")
    except RedisError:
        logger.exception("session.end_failed reason=logout")
    user_id = claims.get(jwt_settings.USER_ID_CLAIM)
    return str(user_id) if user_id is not None else None


def revoke_all_sessions(user: JasminUser) -> None:
    """Invalidate every existing refresh token for ``user``.

    Used on password reset and "log out everywhere". Two layers:

    * Counts ``session_generation`` up and stamps ``sessions_revoked_at = now``
      — the load-bearing guarantee. ``refresh_access_token`` rejects every
      refresh (rotated or not) carrying an older generation, and one minted in
      an earlier second, so a stolen token can't be rotated forward past the
      credential change.
    * Blacklists the user's known ``OutstandingToken`` rows too, so simplejwt's
      own blacklist check fires and the tables reflect the revocation (the
      timestamp already covers the rotated-current-token that isn't
      outstanding). Best-effort; never the sole guarantee.

    Access tokens issued before the stamp are refused too:
    ``TenantBoundJWTAuthentication`` compares their ``iat`` with it, in whole
    seconds, so a token minted in the same second still works.
    """
    from django.db.models import F
    from django.utils import timezone

    user.sessions_revoked_at = timezone.now()
    user.session_generation = F("session_generation") + 1
    user.save(update_fields=["sessions_revoked_at", "session_generation", "updated_at"])
    user.refresh_from_db(fields=["session_generation"])

    from rest_framework_simplejwt.token_blacklist.models import (
        BlacklistedToken,
        OutstandingToken,
    )

    for outstanding in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=outstanding)


def restart_session(*, user: JasminUser, tenant) -> LoginResult:
    """End every session of ``user`` and open a new one for this browser.

    For a change after which the sessions signed in without it must not go
    on, such as enrolling a second factor.
    """
    revoke_all_sessions(user)
    return _issue_login_tokens(user=user, tenant=tenant)


# --------------------------------------------------------------------------- #
# Profile                                                                      #
# --------------------------------------------------------------------------- #


_PROFILE_FIELDS = {"user_language", "first_name", "last_name", "theme"}


def update_user_profile(*, user: JasminUser, data: dict[str, Any]) -> list[str]:
    updated = []
    for field in _PROFILE_FIELDS:
        if field in data:
            setattr(user, field, data[field])
            updated.append(field)
    if updated:
        user.save(update_fields=[*updated, "updated_at"])
    return sorted(updated)
