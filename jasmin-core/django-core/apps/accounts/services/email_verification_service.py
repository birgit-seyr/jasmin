"""Pre-account email-ownership verification for the public registration wizard.

A prospective member proves they control the address they typed BEFORE any
account is created: the wizard requests a short numeric code
(``send_code``), the code is emailed, and the wizard submits it back
(``verify_code``). A successful verification stamps a short-lived
"verified" marker that the final ``register`` call requires — so the
set-password link the registration then emails can only ever go to an
address the applicant actually controls.

State lives in the Django cache (Redis in prod), NOT the database — the
codes are ephemeral and per-attempt. Keys are scoped by tenant schema so
the same address registering at two tenants never collides.
"""

from __future__ import annotations

import logging
import secrets

from django.core.cache import cache

from core.tenant_db import connection

logger = logging.getLogger("authentication")

# A code is valid for 15 minutes; once verified, the applicant has 30
# minutes to finish the wizard and submit the register call.
_CODE_TTL_SECONDS = 15 * 60
_VERIFIED_TTL_SECONDS = 30 * 60
# Hard cap on guesses at one code (anti-brute-force;
# the endpoint is also IP-throttled).
_MAX_ATTEMPTS = 5


def _normalise(email: str) -> str:
    return email.strip().lower()


def _code_key(email: str) -> str:
    return f"emailverify:code:{connection.schema_name}:{_normalise(email)}"


def _attempts_key(email: str) -> str:
    return f"emailverify:attempts:{connection.schema_name}:{_normalise(email)}"


def _verified_key(email: str) -> str:
    return f"emailverify:ok:{connection.schema_name}:{_normalise(email)}"


def generate_and_store_code(email: str) -> str:
    """Mint a fresh 6-digit code, store it (resetting any prior attempts),
    and return it so the caller can email it."""
    code = f"{secrets.randbelow(1_000_000):06d}"
    cache.set(_code_key(email), {"code": code}, _CODE_TTL_SECONDS)
    # Set after the code, so the count never expires before it.
    cache.set(_attempts_key(email), 0, _CODE_TTL_SECONDS)
    return code


def verify_code(email: str, code: str) -> bool:
    """Check a submitted code. On success, burn the code and stamp the
    verified marker. Every submission counts, and one after ``_MAX_ATTEMPTS``
    burns the code unread. The code keeps the expiry it was sent with. Returns
    whether the code matched."""
    code_key = _code_key(email)
    entry = cache.get(code_key)
    if not entry:
        return False
    if _count_attempt(email) > _MAX_ATTEMPTS:
        cache.delete(code_key)
        return False
    if str(code).strip() == entry.get("code"):
        cache.delete(code_key)
        cache.delete(_attempts_key(email))
        cache.set(_verified_key(email), True, _VERIFIED_TTL_SECONDS)
        return True
    return False


def _count_attempt(email: str) -> int:
    """Count a submission and return how many the code has had, this one
    included. ``incr`` is atomic, so guesses sent together count one by one (as
    in ``apps.shared.super_admin.lockout.register_failure``)."""
    key = _attempts_key(email)
    cache.add(key, 0, _CODE_TTL_SECONDS)
    try:
        return cache.incr(key)
    except ValueError:
        # The key expired between ``add`` and ``incr``.
        cache.set(key, 1, _CODE_TTL_SECONDS)
        return 1


def is_email_verified(email: str) -> bool:
    """Whether ``email`` completed the code check within the verified window."""
    return bool(cache.get(_verified_key(email)))


def clear_verified(email: str) -> None:
    """Consume the verified marker (call once the account is created so the
    one verification can't be replayed for a second registration)."""
    cache.delete(_verified_key(email))
