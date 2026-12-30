from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, models
from django.db.models import F, Q
from django.utils import timezone
from nanoid import generate

from apps.commissioning.models.mixin import AdminConfirmableMixin

ID_LENGTH = 12  # this is the ID in the JasminModel

# Use URL-safe alphabet (excludes similar-looking characters, excludes "_", this is needed for composite IDs!)
JASMIN_ID_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"


def generate_jasmin_id() -> str:
    return generate(alphabet=JASMIN_ID_ALPHABET, size=ID_LENGTH)


class JasminModel(models.Model):
    id = models.CharField(
        "ID",
        max_length=ID_LENGTH,
        unique=True,
        primary_key=True,
        default=generate_jasmin_id,
        editable=False,
    )

    class Meta:
        abstract = True

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Save with retry logic for primary-key (nanoid) collision.

        Detects PK collisions specifically by inspecting the failing
        constraint, instead of substring-matching on the error message
        (which could swallow other unique-constraint failures that happen to
        mention the word "id").
        """
        max_retries = 5
        for attempt in range(max_retries):
            try:
                super().save(*args, **kwargs)
                return
            except IntegrityError as e:
                if self._is_pk_collision(e) and attempt < max_retries - 1:
                    self.id = generate_jasmin_id()
                else:
                    raise

    def _is_pk_collision(self, exc: IntegrityError) -> bool:
        """Return True iff the IntegrityError is a duplicate on the PK.

        Uses the psycopg constraint name when available
        (PostgreSQL convention: ``<table>_pkey``) and falls back to a
        narrower string match.
        """
        cause = exc.__cause__
        constraint_name = getattr(getattr(cause, "diag", None), "constraint_name", None)
        if constraint_name:
            return constraint_name.endswith("_pkey")
        # Fallback for non-PG backends or when diag is unavailable.
        msg = str(exc).lower()
        return "_pkey" in msg

    def get_display_id(self) -> str:
        """
        Convert the nanoid to a human-readable format.
        Examples:
            'aBc123XyZ' -> 'ABC-123-XYZ'
            'xK9mP2nQ4' -> 'XK9-MP2-NQ4'
        """
        if not self.id:
            return ""

        # Convert to uppercase for better readability
        readable_id = self.id.upper()

        # Split into groups of 3 characters with dashes
        CHUNK_SIZE = 3
        chunks = [
            readable_id[i : i + CHUNK_SIZE]
            for i in range(0, len(readable_id), CHUNK_SIZE)
        ]

        return "-".join(chunks)


class DeletionLog(JasminModel):
    """
    GDPR Art. 17 — Logs every personal-data deletion request so that
    it can be replayed if a database backup is restored.

    The subject keys are plain ids rather than foreign keys: after a restore
    the replay finds the subject again by them, and they must stay readable
    once the rows they point at are gone. A copy of every row is kept outside
    the database (``backups/backup.sh ledger``), since a restore rolls this
    table back with the data.
    """

    user_email = models.EmailField(
        blank=True,
        help_text="Email of the user whose data was deleted (for audit trail). "
        "Empty for a subject without an email address.",
    )
    user_pk = models.CharField(max_length=ID_LENGTH, blank=True, default="")
    member_pk = models.CharField(max_length=ID_LENGTH, blank=True, default="")
    reseller_pk = models.CharField(max_length=ID_LENGTH, blank=True, default="")
    deleted_at = models.DateTimeField(auto_now_add=True)
    description = models.TextField(
        blank=True,
        null=True,
        help_text="What data was deleted (e.g. 'Full account anonymization').",
    )

    class Meta:
        ordering = ["-deleted_at"]

    def __str__(self):
        return f"Deletion {self.user_email} @ {self.deleted_at}"


class DeletionRequestChannel(models.TextChoices):
    """How the data subject asked. Self-service requests come through the
    account; the office records the others on the subject's behalf."""

    SELF_SERVICE = "self_service", "Self-service"
    EMAIL = "email", "Email"
    LETTER = "letter", "Letter"
    PHONE = "phone", "Phone"
    IN_PERSON = "in_person", "In person"


# The channels the office can record; self-service is the account's own.
OFFICE_DELETION_CHANNELS = [
    choice
    for choice in DeletionRequestChannel.choices
    if choice[0] != DeletionRequestChannel.SELF_SERVICE
]


# 24h is the standard click-to-confirm window — long enough for a user
# who reads emails once a day, short enough that a leaked token isn't
# useful indefinitely.
DELETION_TOKEN_TTL = timedelta(hours=24)

# Art. 12(3) GDPR: a request is answered within one month of its receipt.
DELETION_RESPONSE_MONTHS = 1


class DeletionRequestState(models.TextChoices):
    """State machine of a deletion request.

    Transitions (driven exclusively by ``GDPRService``):

        PENDING_EMAIL  ─► PENDING_ADMIN ─► APPROVED ─► EXECUTED
                       └► EXPIRED   (24h elapsed without confirm)
                       └► CANCELLED (user re-requests / admin cancels)
        PENDING_ADMIN  ─► REJECTED   (admin denies)

    A request the office files for someone who asked by letter, email,
    phone or in person starts at PENDING_ADMIN.

    States are stored explicitly (not derived from timestamps) so
    auditor reports never have to second-guess what state a row was
    in at a given time.
    """

    PENDING_EMAIL = "pending_email", "Pending email confirmation"
    PENDING_ADMIN = "pending_admin", "Pending admin approval"
    APPROVED = "approved", "Approved (ready to execute)"
    EXECUTED = "executed", "Executed"
    EXPIRED = "expired", "Expired (no email confirmation in time)"
    CANCELLED = "cancelled", "Cancelled"
    REJECTED = "rejected", "Rejected by admin"


class DeletionRequest(AdminConfirmableMixin, JasminModel):
    """A pending / completed GDPR Art. 17 deletion request.

    The request is created by the user (self-service) or by the office
    for someone who asked by letter, email, phone or in person. It then
    goes through a confirmation chain before
    ``GDPRService.anonymize_subject`` is actually called:

      1. **Email confirmation** (self-service requests) — proves the
         requester controls the inbox, defending against the
         leaked-JWT scenario. An office-filed request skips it.
      2. **Admin approval** (always required) — an office/admin
         reviews every request, and its retention blockers, before
         anything is erased.

    Reuses :class:`apps.commissioning.models.mixin.AdminConfirmableMixin`
    for the admin-approval audit fields (``admin_confirmed``,
    ``admin_confirmed_by``, ``admin_confirmed_at``,
    ``admin_rejection_reason``). One-way cross-app import is fine
    per CLAUDE.md — ``commissioning`` stays isolatable as long as
    nothing in commissioning imports back from here. The mixin's
    ``confirm()`` / ``reject()`` methods are invoked by
    ``GDPRService.admin_approve_deletion`` /
    ``admin_reject_deletion``.

    The model is the single source of truth for "is this deletion
    actually going to happen?". The token is a UUID with a 24h TTL.
    An executed request stays as the proof of the erasure, paired 1:1
    with the ``DeletionLog`` row created at execute time. One that ended
    without an erasure is deleted once its retention is over
    (``services.deletion_request_upkeep.prune_deletion_requests``).
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        # SET_NULL (not CASCADE): this row IS the Art. 17 erasure audit trail and
        # must outlive its subject. requested_email/_at/_ip are captured below so
        # the trail still stands when ``user`` becomes NULL. (GDPR anonymizes in
        # place today, so this is defence-in-depth — and matches the sibling
        # SET_NULL FKs on this model.)
        on_delete=models.SET_NULL,
        null=True,
        related_name="deletion_requests",
    )

    # The subject when the office files the request for someone without a
    # login: a member or a reseller. Set alongside ``user`` when the subject
    # has one. SET_NULL for the same reason as ``user``.
    member = models.ForeignKey(
        "commissioning.Member",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    reseller = models.ForeignKey(
        "commissioning.Reseller",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    # The office user who filed the request; empty for self-service.
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    channel = models.CharField(
        max_length=20,
        choices=DeletionRequestChannel.choices,
        default=DeletionRequestChannel.SELF_SERVICE,
    )

    # Captured at request time so the audit trail survives even if
    # ``user`` is later anonymized (email becomes ``deleted_<pk>@…``).
    # Empty when the office files it for a subject without an email address.
    requested_email = models.EmailField(
        blank=True,
        help_text="Email at the moment the request was made — captured "
        "so the audit trail survives the anonymization itself.",
    )
    requested_at = models.DateTimeField(auto_now_add=True, db_index=True)
    # Captured at request time so the burst-alert Huey task
    # (``alert_on_deletion_endpoint_bursts`` in tasks.py) can group
    # by source IP across users. The per-user throttle already
    # blocks "one user, 6th request" — this field lets us catch
    # "one IP, multiple users" patterns that the throttle can't.
    # Nullable because legacy rows pre-date the field, and because it
    # is emptied, as is ``email_confirmed_ip``, some time after a
    # request ended without an erasure; the alert task skips
    # ``requested_ip IS NULL`` rows to avoid false positives.
    requested_ip = models.GenericIPAddressField(blank=True, null=True, db_index=True)

    state = models.CharField(
        max_length=20,
        choices=DeletionRequestState.choices,
        default=DeletionRequestState.PENDING_EMAIL,
        db_index=True,
    )

    # --- email confirmation gate -----------------------------------
    token = models.UUIDField(default=uuid.uuid4, unique=True, db_index=True)
    token_expires_at = models.DateTimeField()
    email_confirmed_at = models.DateTimeField(blank=True, null=True)
    email_confirmed_ip = models.GenericIPAddressField(blank=True, null=True)

    # --- admin approval ----------------------------------------------
    # admin_confirmed / admin_confirmed_by / admin_confirmed_at /
    # admin_rejection_reason come from AdminConfirmableMixin.
    requires_admin_approval = models.BooleanField(
        default=True,
        help_text="Whether an office/admin must approve after the "
        "email-confirm step. True on every new request; older rows keep "
        "the value they were created with.",
    )

    # --- execution -------------------------------------------------
    executed_at = models.DateTimeField(blank=True, null=True)
    # Stamped when this request is cancelled because the user re-requested
    # (superseded). The successor row already captures the actor + time of the
    # new request; this marks WHEN the old row was retired so the Art. 17 paper
    # trail shows the transition instead of a bare, unstamped state flip.
    superseded_at = models.DateTimeField(blank=True, null=True)
    deletion_log = models.ForeignKey(
        "DeletionLog",
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="+",
        help_text="Pointer to the audit-log row written when the "
        "request was actually executed.",
    )

    class Meta:
        ordering = ["-requested_at"]
        indexes = [
            # Hot path: "is there an open request for this user?" — used
            # both when superseding old requests and when the admin UI
            # filters pending rows.
            models.Index(fields=["user", "state"]),
        ]
        constraints = [
            # DB-level backstop for the lifecycle timestamp ordering enforced
            # in clean(). Bulk paths (.update() / raw SQL / imports) bypass
            # clean(), so these guard against an out-of-order stamp landing
            # directly. All NULL-tolerant: only enforced when both sides are
            # set. requested_at is non-null (auto_now_add); token_expires_at is
            # non-null (defaulted in save()).
            models.CheckConstraint(
                condition=Q(email_confirmed_at__isnull=True)
                | Q(email_confirmed_at__gte=F("requested_at")),
                name="deletionrequest_email_confirmed_after_requested",
            ),
            models.CheckConstraint(
                condition=Q(admin_confirmed_at__isnull=True)
                | Q(email_confirmed_at__isnull=True)
                | Q(admin_confirmed_at__gte=F("email_confirmed_at")),
                name="deletionrequest_admin_confirmed_after_email_confirmed",
            ),
            models.CheckConstraint(
                condition=Q(executed_at__isnull=True)
                | Q(admin_confirmed_at__isnull=True)
                | Q(executed_at__gte=F("admin_confirmed_at")),
                name="deletionrequest_executed_after_admin_confirmed",
            ),
            models.CheckConstraint(
                condition=Q(executed_at__isnull=True)
                | Q(email_confirmed_at__isnull=True)
                | Q(executed_at__gte=F("email_confirmed_at")),
                name="deletionrequest_executed_after_email_confirmed",
            ),
            models.CheckConstraint(
                condition=Q(email_confirmed_at__isnull=True)
                | Q(email_confirmed_at__lte=F("token_expires_at")),
                name="deletionrequest_email_confirmed_before_token_expiry",
            ),
            models.CheckConstraint(
                condition=Q(superseded_at__isnull=True)
                | Q(superseded_at__gte=F("requested_at")),
                name="deletionrequest_superseded_after_requested",
            ),
        ]

    def __str__(self) -> str:
        return f"DeletionRequest<{self.requested_email} {self.state}>"

    def save(self, *args, **kwargs):
        if not self.token_expires_at:
            self.token_expires_at = timezone.now() + DELETION_TOKEN_TTL
        super().save(*args, **kwargs)

    def clean(self) -> None:
        """Enforce the lifecycle timestamp ordering.

        The deletion flow stamps timestamps in a fixed order:
        ``requested_at <= email_confirmed_at <= admin_confirmed_at <=
        executed_at``. The token must be confirmed before it expires
        (``email_confirmed_at <= token_expires_at``) and a supersession
        can only happen after the request was made
        (``superseded_at >= requested_at``).

        Every comparison is NULL-tolerant: an out-of-order pair is only
        rejected when BOTH timestamps are set, so a partially-filled
        lifecycle row never trips the check.
        """
        super().clean()

        if (
            self.email_confirmed_at is not None
            and self.requested_at is not None
            and self.email_confirmed_at < self.requested_at
        ):
            raise ValidationError(
                {
                    "email_confirmed_at": "Email confirmation cannot be before "
                    "the request was made."
                }
            )

        if (
            self.admin_confirmed_at is not None
            and self.email_confirmed_at is not None
            and self.admin_confirmed_at < self.email_confirmed_at
        ):
            raise ValidationError(
                {
                    "admin_confirmed_at": "Admin approval cannot be before "
                    "email confirmation."
                }
            )

        if (
            self.executed_at is not None
            and self.admin_confirmed_at is not None
            and self.executed_at < self.admin_confirmed_at
        ):
            raise ValidationError(
                {"executed_at": "Execution cannot be before admin approval."}
            )

        if (
            self.executed_at is not None
            and self.email_confirmed_at is not None
            and self.executed_at < self.email_confirmed_at
        ):
            raise ValidationError(
                {"executed_at": "Execution cannot be before email confirmation."}
            )

        if (
            self.email_confirmed_at is not None
            and self.token_expires_at is not None
            and self.email_confirmed_at > self.token_expires_at
        ):
            raise ValidationError(
                {
                    "email_confirmed_at": "Email confirmation cannot be after "
                    "the token has expired."
                }
            )

        if (
            self.superseded_at is not None
            and self.requested_at is not None
            and self.superseded_at < self.requested_at
        ):
            raise ValidationError(
                {"superseded_at": "Supersession cannot be before the request was made."}
            )

    # ------------------------------------------------------------------ #
    # Computed helpers — read-only convenience for views/serializers     #
    # ------------------------------------------------------------------ #

    @property
    def is_open(self) -> bool:
        """True while the request is still working its way toward
        execution. Once it hits any terminal state (executed / expired
        / cancelled / rejected) this turns False."""
        return self.state in (
            DeletionRequestState.PENDING_EMAIL,
            DeletionRequestState.PENDING_ADMIN,
            DeletionRequestState.APPROVED,
        )

    @property
    def is_token_expired(self) -> bool:
        return timezone.now() > self.token_expires_at

    @property
    def due_on(self) -> date:
        """The last local day for the office's answer, counted from the day
        the request was made."""
        made_on = timezone.localtime(self.requested_at).date()
        return made_on + relativedelta(months=DELETION_RESPONSE_MONTHS)
