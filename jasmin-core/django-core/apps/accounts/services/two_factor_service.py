"""Two-factor auth (TOTP) service.

All 2FA state lives in ``TwoFactorDevice`` (the secret behind the
30-second RFC 6238 codes) and its ``RecoveryCode`` rows (one-shot codes),
both encrypted at rest. This module is the only place the rest of the
codebase should touch those models — keep the views thin and route every
flow through here.

Glossary:
    * **Enrolment** — user adds a TOTP device. Two-step: ``start`` creates
      an UNCONFIRMED device + returns the secret as a provisioning URI;
      ``confirm`` verifies the user can read codes off their phone, marks
      the device confirmed, and mints recovery codes.
    * **Verify** — user presents a 6-digit code at login (or a recovery
      code if they lost their phone). The post-password second step.
    * **Challenge token** — short-lived signed JWT bound to (user, tenant,
      ``step="2fa"``) and minted on successful password login when 2FA
      is active. Frontend posts it back with the code to ``/verify/`` and
      gets the real access + refresh JWT.

Login flow:

    POST /api/auth/login/          → { requires_2fa: true, challenge_token }
    POST /api/auth/2fa/verify/     → { access, refresh, user, tenant }

Compared to a one-shot login this trades one extra round-trip for the
property that **a stolen password without the phone is useless**.
"""

from __future__ import annotations

import logging
import secrets
from base64 import b32encode
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import Token

from ..errors import (
    TwoFactorAlreadyEnrolled,
    TwoFactorChallengeInvalid,
    TwoFactorInvalidCode,
    TwoFactorNotEnrolled,
)

if TYPE_CHECKING:
    # Type-only: these models can't be imported where the app isn't installed.
    # The user goes through ``get_user_model()``, which is the host's own model
    # there, and a host's sign-in never reaches the functions that query the
    # devices and their codes.
    from ..models import JasminUser, TwoFactorDevice

logger = logging.getLogger("authentication")


_RECOVERY_CODE_COUNT = 10
_RECOVERY_CODE_BYTES = 5  # 8 base32 chars per code, 10 codes = 80 chars


# --------------------------------------------------------------------------- #
# Read helpers                                                                #
# --------------------------------------------------------------------------- #


# The encrypted ``key`` is loaded only where a code is checked against it, so a
# secret no configured key decrypts can't break the paths that never read it:
# the status, the existence checks, a restarted enrolment and deleting devices
# (the admin reset, GDPR erasure).


def _active_totp(user: JasminUser, *, lock: bool = False) -> TwoFactorDevice | None:
    from ..models import TwoFactorDevice

    devices = TwoFactorDevice.objects.filter(user=user, confirmed=True).defer("key")
    return (devices.select_for_update() if lock else devices).first()


def _unconfirmed_totp(
    user: JasminUser, *, lock: bool = False
) -> TwoFactorDevice | None:
    from ..models import TwoFactorDevice

    devices = TwoFactorDevice.objects.filter(user=user, confirmed=False).defer("key")
    return (devices.select_for_update() if lock else devices).first()


def has_two_factor(user: JasminUser) -> bool:
    """Quick yes/no for the login flow and the profile UI."""
    from ..models import TwoFactorDevice

    return TwoFactorDevice.objects.filter(user=user, confirmed=True).exists()


def user_ids_with_two_factor() -> set[str]:
    """The ids of every user with an active TOTP device, in one query."""
    from ..models import TwoFactorDevice

    return set(
        TwoFactorDevice.objects.filter(confirmed=True).values_list("user_id", flat=True)
    )


@dataclass
class TwoFactorStatus:
    enrolled: bool
    enrolled_at: Any  # datetime | None — the device's ``last_used_at``
    recovery_codes_remaining: int


def status_for_user(user: JasminUser) -> TwoFactorStatus:
    device = _active_totp(user)
    if not device:
        return TwoFactorStatus(
            enrolled=False, enrolled_at=None, recovery_codes_remaining=0
        )
    return TwoFactorStatus(
        enrolled=True,
        # The device's last verified code (None until its first use), not the
        # enrolment time the field name suggests.
        enrolled_at=device.last_used_at,
        recovery_codes_remaining=device.recovery_codes.count(),
    )


# --------------------------------------------------------------------------- #
# Enrolment                                                                   #
# --------------------------------------------------------------------------- #


@dataclass
class EnrolmentStart:
    secret: str
    provisioning_uri: str


def start_enrollment(*, user: JasminUser, issuer: str) -> EnrolmentStart:
    """Create an unconfirmed ``TwoFactorDevice`` and return its provisioning URI.

    ``issuer`` is shown next to the account name in the authenticator app
    — pass the tenant display name (e.g. "Jasmin — Marillenhof"). The
    frontend renders the URI as a QR code via ``qrcode.react``; we don't
    render server-side so the secret only crosses the wire as text.

    If an unconfirmed device already exists for the user (e.g. they
    started enrolment, never finished, and are starting over), it is
    rotated — the old secret is overwritten so a half-finished QR code
    can't be reused.
    """
    from ..models import TwoFactorDevice

    if has_two_factor(user):
        raise TwoFactorAlreadyEnrolled("Two-factor auth is already active.")

    # 20 bytes = 160 bits, RFC 4226's recommendation for HOTP/TOTP secrets.
    raw_secret = secrets.token_bytes(20)
    secret_hex = raw_secret.hex()

    pending = _unconfirmed_totp(user)
    if pending:
        pending.key = secret_hex
        pending.save(update_fields=["key"])
        device = pending
    else:
        device = TwoFactorDevice.objects.create(
            user=user,
            name="default",
            confirmed=False,
            key=secret_hex,
            step=30,
            digits=6,
            tolerance=1,
        )

    secret_b32 = b32encode(raw_secret).decode("ascii").rstrip("=")
    label = quote(f"{issuer}:{user.email}")
    provisioning_uri = (
        f"otpauth://totp/{label}"
        f"?secret={secret_b32}"
        f"&issuer={quote(issuer)}"
        f"&algorithm=SHA1"
        f"&digits=6"
        f"&period=30"
    )
    logger.info("2fa.enrolment_started user=%s device_id=%s", user.pk, device.pk)
    return EnrolmentStart(secret=secret_b32, provisioning_uri=provisioning_uri)


@dataclass
class EnrolmentResult:
    recovery_codes: list[str]


def confirm_enrollment(*, user: JasminUser, code: str) -> EnrolmentResult:
    """Verify the user can read the 6-digit code and finish enrolment.

    Marks the pending device confirmed, replaces its recovery codes with a
    fresh batch, and returns those codes as plain strings — caller is
    responsible for showing them to the user exactly once.
    """
    codes: list[str] | None = None
    with transaction.atomic():
        device = _unconfirmed_totp(user, lock=True)
        if device is None:
            if has_two_factor(user):
                raise TwoFactorAlreadyEnrolled("Two-factor auth is already active.")
            raise TwoFactorNotEnrolled("No pending enrolment for this user.")
        if device.verify(code.replace(" ", "").strip(), allow_recovery_code=False):
            device.confirmed = True
            device.save(update_fields=["confirmed"])
            codes = _replace_recovery_codes(device)
    # Raised outside the block, so the failed attempt's throttle step commits.
    if codes is None:
        logger.warning("2fa.enrolment_code_invalid user=%s", user.pk)
        raise TwoFactorInvalidCode("Code did not verify. Try the next one.")

    logger.info(
        "2fa.enrolled user=%s device_id=%s recovery_codes=%s",
        user.pk,
        device.pk,
        len(codes),
    )
    send_account_notice(
        user,
        slug="accounts.two_factor_enrolled",
        event="2fa.enrolled_email",
        time_variable="enrolled_at",
    )
    return EnrolmentResult(recovery_codes=codes)


def send_account_notice(
    user: JasminUser,
    *,
    slug: str,
    event: str,
    time_variable: str,
    extra_context: dict[str, str] | None = None,
) -> None:
    """Tell the account's owner that its 2FA was set up or removed, or that
    someone signed in with it, so the use of a stolen password or session
    doesn't go unnoticed. The worker sends it: the change is saved by now, and
    a slow or failing SMTP server mustn't hold up the response. The time goes
    into ``time_variable``, the name the slug's templates use, a farm's own
    edited copy included."""
    from apps.accounts.tasks import send_sign_in_email
    from apps.shared.display_formats import DisplayFormats
    from apps.shared.tenant_urls import tenant_name
    from core.tenant_db import connection

    send_sign_in_email(
        schema_name=connection.schema_name,
        log_event=event,
        slug=slug,
        to_emails=[user.email],
        context={
            "tenant_name": tenant_name(),
            "user": {"first_name": user.first_name},
            time_variable: DisplayFormats.current().format_datetime(timezone.now()),
            **(extra_context or {}),
        },
        related_object_type="user",
        related_object_id=str(user.id),
        language=user.user_language,
        log_ref=f"user={user.pk}",
    )


def _replace_recovery_codes(device: TwoFactorDevice) -> list[str]:
    """Drop the device's recovery codes and mint a fresh batch."""
    from ..models import RecoveryCode

    device.recovery_codes.only("pk").delete()
    # 8 base32 chars (no padding) — easy to type, no confusing 0/O/1/I.
    plain_codes = [
        b32encode(secrets.token_bytes(_RECOVERY_CODE_BYTES))
        .decode("ascii")
        .rstrip("=")
        .lower()
        for _ in range(_RECOVERY_CODE_COUNT)
    ]
    RecoveryCode.objects.bulk_create(
        RecoveryCode(device=device, code=code) for code in plain_codes
    )
    return plain_codes


# --------------------------------------------------------------------------- #
# Verify                                                                      #
# --------------------------------------------------------------------------- #


def verify_code(*, user: JasminUser, code: str) -> bool:
    """Verify a 6-digit TOTP code OR a recovery code.

    Returns ``True`` on success, raises ``TwoFactorInvalidCode`` otherwise.
    Recovery codes are consumed — verifying one deletes it.
    """
    if not has_two_factor(user):
        raise TwoFactorNotEnrolled("Two-factor auth is not active for this user.")

    cleaned = code.replace(" ", "").replace("-", "").strip()
    if not cleaned:
        raise TwoFactorInvalidCode("Code is empty.")

    with transaction.atomic():
        device = _active_totp(user, lock=True)
        method = device.verify(cleaned, allow_recovery_code=True) if device else None
    if method == "totp":
        logger.info("2fa.verified user=%s method=totp", user.pk)
        return True
    if method == "recovery":
        logger.info("2fa.recovery_used user=%s", user.pk)
        return True

    logger.warning("2fa.failed user=%s", user.pk)
    raise TwoFactorInvalidCode("Code did not verify.")


# --------------------------------------------------------------------------- #
# Disable + regenerate recovery codes                                         #
# --------------------------------------------------------------------------- #


def _delete_devices(user: JasminUser) -> int:
    """Delete the user's devices, their recovery codes with them; return how
    many devices went."""
    from ..models import RecoveryCode, TwoFactorDevice

    # Deleted by pk only, the codes first: django-tenants' delete receivers
    # listen to every model, so the collector loads every row it deletes,
    # cascaded codes included, and their encrypted columns needn't be
    # decrypted for that.
    with transaction.atomic():
        RecoveryCode.objects.filter(device__user=user).only("pk").delete()
        _total, removed = TwoFactorDevice.objects.filter(user=user).only("pk").delete()
    return removed.get(TwoFactorDevice._meta.label, 0)


def disable(*, user: JasminUser, code: str) -> None:
    """Disable 2FA. Requires a valid TOTP or recovery code."""
    verify_code(user=user, code=code)
    _delete_devices(user)
    logger.info("2fa.disabled user=%s", user.pk)
    _send_removal_notice(user)


def _send_removal_notice(user: JasminUser) -> None:
    send_account_notice(
        user,
        slug="accounts.two_factor_removed",
        event="2fa.removed_email",
        time_variable="removed_at",
    )


def reset_by_admin(*, user: JasminUser, actor: JasminUser) -> None:
    """Remove a user's 2FA for an admin, without a code.

    For a user who lost both the authenticator and the recovery codes. They
    enrol again afterwards; a role in ``TWO_FACTOR_REQUIRED_ROLES`` is made to at
    its next login, any other may sign in with the password alone until then.
    The caller gates it behind step-up and refuses the admin's own account.
    """
    if not has_two_factor(user):
        raise TwoFactorNotEnrolled("Two-factor auth is not active for this user.")
    _delete_devices(user)
    logger.warning("2fa.reset_by_admin user=%s actor=%s", user.pk, actor.pk)
    _send_removal_notice(user)


def remove_all_devices(*, user: JasminUser) -> None:
    """Remove the user's devices and recovery codes without asking for a code.

    For GDPR erasure, which anonymises the user row rather than deleting it,
    and for the dev seeders, which reset fixed persona logins to a known state;
    the user-facing paths are ``disable`` and ``reset_by_admin``.
    """
    if _delete_devices(user):
        logger.info("2fa.devices_removed user=%s", user.pk)


def regenerate_recovery_codes(*, user: JasminUser, code: str) -> list[str]:
    """Mint a fresh batch of recovery codes. Requires a valid TOTP code."""
    if not has_two_factor(user):
        raise TwoFactorNotEnrolled("Two-factor auth is not active for this user.")
    codes: list[str] | None = None
    with transaction.atomic():
        device = _active_totp(user, lock=True)
        # Recovery codes shouldn't be usable here — we're trying to PROVE
        # the user still holds the TOTP device. Anyone with just a
        # recovery code shouldn't be able to lock the real owner out.
        if device is not None and device.verify(
            code.replace(" ", "").strip(), allow_recovery_code=False
        ):
            codes = _replace_recovery_codes(device)
    if codes is None:
        logger.warning("2fa.recovery_regenerate_failed user=%s", user.pk)
        raise TwoFactorInvalidCode("TOTP code required.")
    logger.info("2fa.recovery_codes_regenerated user=%s count=%s", user.pk, len(codes))
    return codes


# --------------------------------------------------------------------------- #
# Challenge tokens                                                            #
# --------------------------------------------------------------------------- #
#
# Between password success and 2FA verification we don't yet have a real
# session. We mint a short-lived signed token bound to (user_id, tenant,
# step="2fa") with a 5-minute expiry, hand it to the frontend, and accept
# it back at /verify/. It's a ``simplejwt`` token so signing key + parsing
# are reused — no separate crypto.


class _ChallengeToken(Token):
    token_type = "two_factor_challenge"  # noqa: S105 - a claim value, no secret

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # Read per token, not at import, so a changed setting applies.
        self.lifetime = settings.TWO_FACTOR_CHALLENGE_LIFETIME
        super().__init__(*args, **kwargs)


def issue_challenge_token(*, user: JasminUser, tenant_schema: str) -> str:
    token = _ChallengeToken()
    token["user_id"] = str(user.id)
    token["tenant_id"] = tenant_schema
    token["step"] = "2fa"
    return str(token)


def consume_challenge_token(*, challenge: str, tenant_schema: str) -> JasminUser:
    """Validate a challenge token and return its bound user.

    Raises ``TwoFactorChallengeInvalid`` on any failure — expired,
    malformed, wrong tenant, wrong step, unknown user.
    """
    try:
        token = _ChallengeToken(challenge)
    except TokenError as exc:
        raise TwoFactorChallengeInvalid(str(exc)) from exc

    if token.get("step") != "2fa":
        raise TwoFactorChallengeInvalid("Wrong token type.")
    if token.get("tenant_id") != tenant_schema:
        raise TwoFactorChallengeInvalid("Token does not belong to this tenant.")

    user_id = token.get("user_id")
    user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        raise TwoFactorChallengeInvalid("Unknown or inactive user.")
    return user


# --------------------------------------------------------------------------- #
# Enrolment tokens                                                            #
# --------------------------------------------------------------------------- #
#
# When a role MANDATES 2FA (TWO_FACTOR_REQUIRED_ROLES) and the user has no
# device yet, login issues NO session — but enroll-start/confirm need auth, so
# the user would be permanently locked out. We mint a short-lived, scope-
# limited enrolment token (bound to user+tenant, ``step="2fa_enrol"``), like
# the challenge token, that the enrol endpoints accept in place of a session.


class _EnrolmentToken(Token):
    token_type = "two_factor_enrolment"  # noqa: S105 - a claim value, no secret

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # Read per token, not at import, so a changed setting applies.
        self.lifetime = settings.TWO_FACTOR_ENROLMENT_LIFETIME
        super().__init__(*args, **kwargs)


def issue_enrolment_token(*, user: JasminUser, tenant_schema: str) -> str:
    token = _EnrolmentToken()
    token["user_id"] = str(user.id)
    token["tenant_id"] = tenant_schema
    token["step"] = "2fa_enrol"
    return str(token)


def consume_enrolment_token(*, enrolment: str, tenant_schema: str) -> JasminUser:
    """Validate an enrolment token and return its bound user. Lets a user
    blocked at login by ``TwoFactorEnrolmentRequired`` reach enroll-start /
    enroll-confirm without a full session. Raises ``TwoFactorChallengeInvalid``
    on any failure — expired, malformed, wrong tenant, wrong step, unknown, or
    issued before the user's sessions were revoked: whoever signed in with the
    password a reset replaced must not enrol their own device."""
    try:
        token = _EnrolmentToken(enrolment)
    except TokenError as exc:
        raise TwoFactorChallengeInvalid(str(exc)) from exc

    if token.get("step") != "2fa_enrol":
        raise TwoFactorChallengeInvalid("Wrong token type.")
    if token.get("tenant_id") != tenant_schema:
        raise TwoFactorChallengeInvalid("Token does not belong to this tenant.")

    user = (
        get_user_model().objects.filter(pk=token.get("user_id"), is_active=True).first()
    )
    if user is None:
        raise TwoFactorChallengeInvalid("Unknown or inactive user.")
    revoked_at = user.sessions_revoked_at
    # ``iat`` counts whole seconds.
    if revoked_at is not None and int(token["iat"]) < int(revoked_at.timestamp()):
        raise TwoFactorChallengeInvalid("Issued before the sessions were revoked.")
    return user


# --------------------------------------------------------------------------- #
# Enrolment-required gate (settings-driven)                                   #
# --------------------------------------------------------------------------- #


def role_requires_enrolment(user: JasminUser) -> bool:
    """Does this user's role mandate 2FA enrolment before getting a JWT?"""
    required = set(getattr(settings, "TWO_FACTOR_REQUIRED_ROLES", []) or [])
    if not required:
        return False
    user_roles = set(user.roles or [])
    return bool(required & user_roles)
