"""Email alerts to the platform operator (``ADMINS``) for events a log line alone
would leave unnoticed.

Container logs are kept in the server's journal, which nobody watches; an event
that needs a person also goes out as an email. An optional throttle keeps an
event that repeats (every lockout of an attack, a nightly sweep that finds the
same problem again) to one email per window; the caller's log line stays the
full record. A domain-free module, safe to import from any app.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from django.core.cache import cache
from django.core.mail import mail_admins
from django.db import transaction

logger = logging.getLogger(__name__)


def _window_key(key: str) -> str:
    return f"ops-alert:{key}"


def _reopen_window(key: str) -> None:
    try:
        cache.delete(_window_key(key))
    except Exception:
        logger.exception("ops_alert.throttle_failed key=%s", key)


def first_alert_in_window(key: str, seconds: int) -> bool:
    """Whether ``key`` has had no alert within the last ``seconds``; a True
    answer claims the window for it.

    Kept in the shared cache, so the window holds across processes and
    restarts. A cache error (Redis down) is logged and answers True: better a
    repeated alert than a lost one.
    """
    try:
        return cache.add(_window_key(key), True, timeout=seconds)
    except Exception:
        logger.exception("ops_alert.throttle_failed key=%s", key)
        return True


def alert_operator(
    subject: str,
    message: str,
    *,
    throttle_key: str | None = None,
    throttle_seconds: int = 0,
    claimed_keys: Iterable[str] = (),
) -> None:
    """Email ``ADMINS`` once the current transaction commits, best-effort.

    With ``throttle_key``, at most one alert per key goes out within
    ``throttle_seconds``; later ones in the window are dropped. Only an alert
    that went out claims the window: one whose transaction rolled back or whose
    send failed leaves it to the next. ``claimed_keys`` names the windows the
    caller claimed itself (``first_alert_in_window``, for an alert that covers
    several events); a failed send opens those again too.

    A failed send is logged and swallowed, and so is a cache error on the
    throttle (Redis down), in which case the alert goes out unthrottled: an
    alert never breaks the code that raises it.
    """

    def send() -> None:
        if throttle_key is not None and not first_alert_in_window(
            throttle_key, throttle_seconds
        ):
            return
        try:
            mail_admins(subject=f"[jasmin] {subject}", message=message)
        except Exception:
            logger.exception("ops_alert.failed subject=%s", subject)
            for key in (throttle_key, *claimed_keys):
                if key is not None:
                    _reopen_window(key)

    transaction.on_commit(send)
