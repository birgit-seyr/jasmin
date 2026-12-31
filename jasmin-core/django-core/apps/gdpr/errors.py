"""Domain errors raised by the GDPR app.

Translated to HTTP responses by ``core.exception_handler`` — views do
not need to catch them. Use the closest existing class; add new ones
freely when a new failure mode is introduced.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from core.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError


class GDPRError(ConflictError):
    """Base for GDPR-flow errors. Defaults to 409 Conflict — most GDPR
    refusals are state conflicts (retention active, request already
    confirmed, etc.), not bad input."""

    code = "gdpr.error"


class RetentionPeriodActive(GDPRError):
    """Anonymization refused because the data subject still has
    statutory retention obligations (active CoopShare, open invoice,
    active subscription).

    Article 17(3)(b) of the GDPR exempts "compliance with a legal
    obligation that requires processing" from the right to erasure.
    The German laws that apply here:

    - **GenG §5 / §15** — cooperative member registry must persist
      while shares are held + 10 years after exit.
    - **HGB §257** — commercial documents (invoices, ledgers,
      correspondence) — 10 years.
    - **UStG §14b** — issued invoices — 10 years.

    The error's ``details`` carry the obligations twice: ``reasons``, one
    English sentence each, and ``blocker_codes``, the same obligations as
    ``{code, count}`` for the frontend to word in the user's language.
    """

    code = "gdpr.retention_active"

    def __init__(
        self,
        reasons: list[str],
        *,
        blocker_codes: Sequence[Mapping[str, Any]],
        **details: Any,
    ) -> None:
        message = (
            "Cannot anonymize: data subject has open retention obligations. "
            "Reasons: " + "; ".join(reasons)
        )
        super().__init__(
            message,
            details={
                "reasons": reasons,
                "blocker_codes": list(blocker_codes),
                **details,
            },
        )


class DeletionTokenInvalid(NotFoundError):
    """The confirmation token from a deletion email is unknown,
    consumed, or for a request in a state where confirmation no
    longer applies.

    404 (rather than 400) so the response is indistinguishable
    between "never existed" and "already used" — small mitigation
    against an attacker probing for valid tokens with a guess.
    """

    code = "gdpr.deletion_token_invalid"


class DeletionTokenExpired(GDPRError):
    """The confirmation token was valid but the 24h window has
    passed. The frontend tells the user to request deletion again."""

    code = "gdpr.deletion_token_expired"


class DeletionRequestNotPending(GDPRError):
    """Admin tried to approve / reject a request that isn't currently
    in ``PENDING_ADMIN`` state (already executed / rejected /
    expired / still awaiting email confirmation). The request's
    current state is included in ``details`` for the admin UI."""

    code = "gdpr.deletion_not_pending_admin"

    def __init__(self, current_state: str) -> None:
        super().__init__(
            (
                "This deletion request is not awaiting admin approval "
                f"(current state: {current_state})."
            ),
            details={"current_state": current_state},
        )


class MissingRejectionReason(BadRequestError):
    """Admin tried to reject a deletion request without supplying the
    required ``reason``. 400 (bad input), distinct from the 409 state
    errors the GDPR service raises."""

    code = "gdpr.missing_rejection_reason"


class SubjectAlreadyErased(GDPRError):
    """The office asked to erase a member or reseller whose personal data is
    already anonymized."""

    code = "gdpr.subject_already_erased"


class InvalidDeletionChannel(BadRequestError):
    """An office-filed deletion request names no channel, or one that isn't
    how a person can ask the office (email, letter, phone, in person)."""

    code = "gdpr.invalid_channel"


class ErasureNeedsAdmin(ForbiddenError):
    """The person's login has the admin role, so only an admin may export their
    data, or preview, run or reject its erasure."""

    code = "gdpr.erasure_needs_admin"


class ErasureNeedsManagement(ForbiddenError):
    """The person's login has the management role, so only the management or an
    admin may export their data, or preview, run or reject its erasure."""

    code = "gdpr.erasure_needs_management"


__all__ = [
    "GDPRError",
    "RetentionPeriodActive",
    "DeletionTokenInvalid",
    "DeletionTokenExpired",
    "DeletionRequestNotPending",
    "MissingRejectionReason",
    "SubjectAlreadyErased",
    "InvalidDeletionChannel",
    "ErasureNeedsAdmin",
    "ErasureNeedsManagement",
]
