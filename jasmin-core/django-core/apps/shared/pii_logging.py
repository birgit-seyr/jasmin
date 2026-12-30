"""Shared DRF mixin for PII-read accountability logging.

``PIIReadLoggingMixin`` — Art. 5(2) accountability: writes one structured
``pii.read`` log line per successful ``.retrieve()`` on a PII-bearing
viewset, and per list read or export where the viewset asks for it. The
alerts on bursts of failed sign-ins, mass deletions and deletion requests
already cover anomalous traffic; this fills the "routine office curiosity"
gap that auditlog (which only records writes) doesn't catch.

Lives in the always-shared layer so any app can mount it without crossing a
feature boundary — it's used by ``commissioning`` (Member / Reseller
viewsets) and ``payments`` (BillingProfile). It has no GDPR-app dependency:
its only first-party imports are ``apps.shared.request_utils.client_ip`` and
the typed ``core.tenant_db.connection``, and it logs to the ``gdpr`` logger
purely by name (routing lives in ``config/settings.py``), so the entries
still land next to the other GDPR-flow records.

Design choices baked in:

  * ``.retrieve()`` is logged on every viewset that mounts the mixin. A list
    is logged only where the viewset calls ``_log_pii_list_read`` from its
    own ``list()``: the member and reseller lists for the callers who get
    every row, which carry the whole record (address, email, birth date,
    notes), and the billing profiles. The member register's CSV export logs
    itself the same way. One line per request, naming its scope, never one
    per row.
  * Logs ONLY on success (HTTP 2xx). 403 / 404 paths never produce a
    ``pii.read`` line, because the office didn't actually see the PII.
"""

from __future__ import annotations

import logging
from typing import Any

from rest_framework import status as drf_status

from apps.shared.request_utils import client_ip
from core.tenant_db import connection

logger = logging.getLogger("gdpr")

# ``pii.read`` lines are written to a newline-delimited plain-text log, so a
# control character inside an interpolated value would forge additional audit
# records. This set covers everything the real values contain — ids, emails,
# IPv4/IPv6 addresses and scope descriptors like ``list(member=ab12)``.
_LOG_VALUE_SAFE_PUNCTUATION = "-_.@=(),:+"
_LOG_VALUE_MAX_LENGTH = 120


def sanitize_log_value(value: Any) -> str:
    """Render ``value`` as a single-line, bounded token fit for an audit line.

    Every character outside the alphanumeric + ``-_.@=(),:+`` set — a CR/LF
    above all — becomes ``?``, so a caller-controlled id cannot append a forged
    ``pii.read`` record of its own to the accountability trail.
    """
    return "".join(
        (
            character
            if character.isalnum() or character in _LOG_VALUE_SAFE_PUNCTUATION
            else "?"
        )
        for character in str(value)
    )[:_LOG_VALUE_MAX_LENGTH]


# Mount in front of ``RolePermissionsMixin`` on viewsets serving PII-bearing
# models (Member, BillingProfile, Reseller, …).
#
# The ``super().retrieve(...)`` call dispatches through the rest of the MRO
# (permission check + ModelViewSet.retrieve) — we only write the log line if
# that returned successfully. Failures (403 / 404 / 500) propagate unchanged
# with no ``pii.read`` row written, because the actor didn't actually see
# anything.
#
# The subject identifier is taken from the URL kwarg (``pk`` by default), and
# the model name from the viewset's ``queryset``. Neither requires a custom
# override per viewset.
#
# A comment, not a docstring: drf-spectacular publishes the first class
# docstring along a viewset's MRO as the description of every operation the
# viewset leaves undescribed.
class PIIReadLoggingMixin:
    # Override on the viewset if the URL uses a different lookup
    # kwarg (e.g. ``slug``) and ``pk`` isn't populated.
    pii_read_subject_kwarg: str = "pk"

    def retrieve(self, request: Any, *args: Any, **kwargs: Any):
        response = super().retrieve(request, *args, **kwargs)
        if drf_status.is_success(response.status_code):
            self._log_pii_read(request, kwargs)
        return response

    def _log_pii_read(self, request: Any, url_kwargs: dict[str, Any]) -> None:
        try:
            subject_kind = self._pii_subject_kind()
            subject_id = url_kwargs.get(self.pii_read_subject_kwarg, "?")
            actor = getattr(request.user, "email", None) or "anonymous"
            logger.info(
                "pii.read actor=%s subject_kind=%s subject_id=%s tenant=%s ip=%s",
                sanitize_log_value(actor),
                subject_kind,
                sanitize_log_value(subject_id),
                connection.schema_name,
                sanitize_log_value(client_ip(request)),
            )
        except Exception:
            # Logging must NEVER mask a successful retrieve. If
            # something goes wrong assembling the log line, swallow
            # it and move on — the response is already on its way to
            # the office user.
            logger.exception("pii.read.logging_failed")

    def _log_pii_list_read(self, request: Any, subject_id: str) -> None:
        """Accountability log for a list or an export that carries personal data.

        ``retrieve`` is logged automatically; a bulk read only when its viewset
        calls this, from its own ``list()`` override as the member, reseller and
        billing-profile lists do, or from the action of an export, so it leaves
        an Art. 5(2) trail too. ``subject_id`` describes the scope (e.g.
        ``"list(all)"`` / ``"list(member=ab12)"`` / ``"export(register)"``) and
        may embed a raw query-parameter value, so it is sanitized like every
        other interpolated field.
        """
        try:
            logger.info(
                "pii.read actor=%s subject_kind=%s subject_id=%s tenant=%s ip=%s",
                sanitize_log_value(getattr(request.user, "email", None) or "anonymous"),
                self._pii_subject_kind(),
                sanitize_log_value(subject_id),
                connection.schema_name,
                sanitize_log_value(client_ip(request)),
            )
        except Exception:
            logger.exception("pii.read.logging_failed")

    def _log_pii_list_response(self, request: Any, response: Any) -> None:
        """Log a list read that succeeded, saying whether a query string
        narrowed it."""
        if drf_status.is_success(response.status_code):
            scope = "list(filtered)" if request.query_params else "list(all)"
            self._log_pii_list_read(request, scope)

    def _pii_subject_kind(self) -> str:
        """Lowercased ``app_label.model_name`` for the viewset's
        primary model — e.g. ``"commissioning.member"``.

        Priority:
          1. Class-level ``queryset`` attribute (when the viewset
             declares it directly).
          2. ``serializer_class.Meta.model`` — works for the common
             DRF pattern where the viewset overrides
             ``get_queryset()`` instead of declaring ``queryset``.
          3. Class name fallback (defensive — none of the
             currently-mounted viewsets hit this path).
        """
        qs = getattr(self, "queryset", None)
        if qs is not None and getattr(qs, "model", None) is not None:
            meta = qs.model._meta
            return f"{meta.app_label}.{meta.model_name}"
        serializer_class = getattr(self, "serializer_class", None)
        if serializer_class is not None:
            meta = getattr(serializer_class, "Meta", None)
            model = getattr(meta, "model", None) if meta is not None else None
            if model is not None:
                return f"{model._meta.app_label}.{model._meta.model_name}"
        return type(self).__name__
