"""Errors raised by the shared modules directly under ``apps/shared/``.

Subclasses of :class:`core.errors.JasminError`, so the DRF exception handler
renders them as the canonical ``{code, message, field?, details?}`` body with
the right HTTP status. The shared sub-apps (``tenants``, ``super_admin``,
``support``) keep their own ``errors.py``.
"""

from __future__ import annotations

from core.errors import BadRequestError, ConflictError, ForbiddenError


class CrossOriginRequestRefused(ForbiddenError):
    """A browser request from another origin reached an endpoint that sets,
    reads or rotates a refresh cookie (see ``apps.shared.same_origin``).

    403, not 401: the frontend answers a 401 with a silent refresh, which would
    hide the refusal behind a "session expired" message.
    """

    code = "auth.cross_origin_refused"


class JobAlreadyRunning(ConflictError):
    """A job of this kind is still queued or running; a second one would send
    again what the first hasn't recorded as sent yet."""

    code = "background_job.already_running"


class InvitationNotAcceptable(BadRequestError):
    """The invitation can't be accepted: unknown, used, expired or cancelled.

    Shares its code with the 404 of the endpoint that looks an invitation up,
    since the invitee is told the same.
    """

    code = "invitation.invalid"


__all__ = [
    "CrossOriginRequestRefused",
    "InvitationNotAcceptable",
    "JobAlreadyRunning",
]
