"""Two-step deletion-request workflow (request → confirm → approve/reject)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from apps.accounts.services.user_admin_service import refuse_if_last_active_admin
from apps.authz.roles import Role

from ..errors import (
    DeletionRequestNotPending,
    DeletionTokenExpired,
    DeletionTokenInvalid,
    ErasureNeedsAdmin,
    ErasureNeedsManagement,
    RetentionPeriodActive,
)
from ..models import DeletionRequest, DeletionRequestState
from .deletion_emails import send_deletion_pending_admin_office_email
from .retention import retention_reasons
from .subjects import ErasureSubject

if TYPE_CHECKING:
    # Type-only: the runtime path uses ``get_user_model()``, so this module
    # also works under a host project with a different ``AUTH_USER_MODEL``.
    from apps.accounts.models import JasminUser

    # ``GDPRService`` is assembled in the package ``__init__`` and bound into
    # this module's namespace there. Method bodies must resolve it at call
    # time through the ASSEMBLED class so monkeypatched attributes on
    # ``GDPRService`` are honoured.
    from . import GDPRService

logger = logging.getLogger("gdpr")


class DeletionWorkflowMixin:
    """Deletion-request state machine, mixed into
    :class:`apps.gdpr.services.GDPRService`."""

    # ---------------------------------------------------------------
    # Two-step deletion flow
    # ---------------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def request_deletion(
        user: JasminUser, *, requested_ip: str | None = None
    ) -> DeletionRequest:
        """Step 1 of the two-step flow: create a ``PENDING_EMAIL``
        request. The request ALWAYS lodges — open retention
        obligations never block this step (see Note below).

        A request that already waits for the office is returned as it is:
        the answer is due by its date, and a new one would leave the office's
        list until its email is confirmed. Any other still-open request of the
        user is superseded (state flipped to ``CANCELLED``) so a fresh token
        always wins. The caller is responsible for dispatching the
        confirmation email of a ``PENDING_EMAIL`` request — kept as a separate
        step so test code can call ``request_deletion`` without a working SMTP
        config.

        The token lives on ``request.token`` and is what goes into the email
        link.

        Note: retention obligations are NOT checked here — the request
        always lodges. The check runs at admin-approve time
        (``_execute_deletion``), which is the actual execution gate.
        Letting the request through means the admin sees it in their
        inbox alongside its blockers and can resolve them (cancel
        CoopShares, settle invoices, …) at which point Approve becomes
        actionable. Matches GDPR Art. 17(3): the right isn't suspended
        by retention, only its execution is deferred.
        """
        # Locked, so that a confirmation under way is either seen here as
        # waiting for the office or finds its request superseded.
        open_requests = list(
            DeletionRequest.objects.select_for_update()
            .filter(
                user=user,
                state__in=(
                    DeletionRequestState.PENDING_EMAIL,
                    DeletionRequestState.PENDING_ADMIN,
                    DeletionRequestState.APPROVED,
                ),
            )
            .order_by("requested_at")
        )
        for open_request in open_requests:
            if open_request.state == DeletionRequestState.PENDING_ADMIN:
                return open_request

        # Cancel any previously-open request for this user so the
        # database has exactly one "live" request per subject. The
        # superseded rows stay until their retention is over (audit
        # trail of "user asked twice").
        DeletionRequest.objects.filter(
            pk__in=[open_request.pk for open_request in open_requests]
        ).update(
            state=DeletionRequestState.CANCELLED,
            superseded_at=timezone.now(),
        )

        # Admin approval is mandatory for every deletion request —
        # no per-tenant / per-persona opt-out. The field stays True
        # for new rows; historical rows preserve whatever they were
        # created with.
        deletion_request = DeletionRequest.objects.create(
            user=user,
            requested_email=user.email,
            requires_admin_approval=True,
            state=DeletionRequestState.PENDING_EMAIL,
            requested_ip=requested_ip,
        )

        logger.info(
            "gdpr.deletion_requested user=%s request_id=%s",
            user.email,
            deletion_request.pk,
        )
        return deletion_request

    @staticmethod
    @transaction.atomic
    def file_deletion_for_subject(
        subject: ErasureSubject,
        *,
        admin_user: JasminUser,
        channel: str,
        requested_ip: str | None = None,
    ) -> DeletionRequest:
        """The office files a deletion request the subject made by email,
        letter, phone or in person — for someone who can't, or doesn't, use
        the self-service flow (no login, no account email).

        Skips the email confirmation (the office received the request
        directly) and lands in ``PENDING_ADMIN``, ready for
        :meth:`admin_approve_deletion`. Supersedes the subject's open requests
        and keeps the date of the earliest one that already waited for the
        office, as the answer is due by that.
        """
        open_states = (
            DeletionRequestState.PENDING_EMAIL,
            DeletionRequestState.PENDING_ADMIN,
            DeletionRequestState.APPROVED,
        )
        same_subject = DeletionRequest.objects.none()
        if subject.user is not None:
            same_subject |= DeletionRequest.objects.filter(user=subject.user)
        if subject.member is not None:
            same_subject |= DeletionRequest.objects.filter(member=subject.member)
        if subject.reseller is not None:
            same_subject |= DeletionRequest.objects.filter(reseller=subject.reseller)
        open_requests = same_subject.filter(state__in=open_states)
        waiting_since = (
            open_requests.filter(state=DeletionRequestState.PENDING_ADMIN)
            .order_by("requested_at")
            .values_list("requested_at", flat=True)
            .first()
        )
        if waiting_since is not None:
            # Whoever can't decide it leaves the person's own request, whose
            # date the answer is due by, in the list. One whose email was never
            # confirmed isn't in the list, so it doesn't stand for this one.
            GDPRService.refuse_login_above(subject.user, admin_user)
        open_requests.update(
            state=DeletionRequestState.CANCELLED, superseded_at=timezone.now()
        )

        deletion_request = DeletionRequest.objects.create(
            user=subject.user,
            member=subject.member,
            reseller=subject.reseller,
            requested_email=subject.email,
            requested_by=admin_user,
            channel=channel,
            requires_admin_approval=True,
            state=DeletionRequestState.PENDING_ADMIN,
            requested_ip=requested_ip,
        )
        if waiting_since is not None:
            # Not in create(): auto_now_add would overwrite it.
            deletion_request.requested_at = waiting_since
            deletion_request.save(update_fields=["requested_at"])
        logger.info(
            "gdpr.deletion_filed_by_office request_id=%s channel=%s actor=%s",
            deletion_request.pk,
            channel,
            admin_user.email,
        )
        return deletion_request

    @staticmethod
    def confirm_deletion_token(token: str, *, ip: str | None = None) -> DeletionRequest:
        """Step 2: the user clicks the link in the confirmation email.

        Transitions the request from ``PENDING_EMAIL`` → ``PENDING_ADMIN``.
        Admin approval is mandatory for every deletion; nothing
        executes here.

        Raises:
            DeletionTokenInvalid: unknown token, OR the matching
                request isn't in ``PENDING_EMAIL`` any more
                (already confirmed / cancelled / superseded).
            DeletionTokenExpired: token matched but the 24h window
                lapsed — user must request again.

        The expiry-mark write happens OUTSIDE the consume-atomic so
        the ``state=EXPIRED`` save commits even though we immediately
        raise. Same trick for the "wrong state" path — those are
        single-write transitions, no atomicity needed.
        """
        # Step 0 — lookup. ``ValidationError`` covers Django 5.x's
        # "not a valid UUID" path; ``ValueError`` covers older Django
        # / non-Postgres backends; ``DoesNotExist`` is the normal
        # unknown-token miss. All three become the same 404 so an
        # attacker can't probe for valid token shapes.
        from django.core.exceptions import ValidationError

        try:
            deletion_request = DeletionRequest.objects.get(token=token)
        except (
            DeletionRequest.DoesNotExist,
            ValueError,
            ValidationError,
        ):
            raise DeletionTokenInvalid(
                "Unknown or already-used deletion token."
            ) from None

        if deletion_request.state != DeletionRequestState.PENDING_EMAIL:
            # Token is real but the request moved on (cancelled,
            # superseded, already executed). Same 404 — see
            # ``DeletionTokenInvalid`` docstring.
            raise DeletionTokenInvalid(
                f"This deletion link is no longer valid "
                f"(state: {deletion_request.state})."
            )

        if deletion_request.is_token_expired:
            # Single-row mark so the audit trail records WHY this
            # request never went through. Use ``QuerySet.update`` —
            # runs in its own auto-commit transaction so the state
            # change survives the ``raise`` that follows. A naive
            # ``instance.save() + raise`` inside an atomic block
            # would roll back; ``.update()`` doesn't enroll in the
            # outer transaction (it issues SQL directly).
            DeletionRequest.objects.filter(pk=deletion_request.pk).update(
                state=DeletionRequestState.EXPIRED
            )
            raise DeletionTokenExpired(
                "The confirmation link has expired. Please request deletion again."
            )

        # Step 1 — consume the token and hand the request to the office.
        # This is the only path that needs the row-lock + transaction
        # wrapper.
        return GDPRService._consume_pending_email_request(deletion_request.pk, ip=ip)

    @staticmethod
    @transaction.atomic
    def _consume_pending_email_request(
        deletion_request_pk: str, *, ip: str | None
    ) -> DeletionRequest:
        """Inside-the-lock branch of :meth:`confirm_deletion_token`.

        Re-fetches the row with ``select_for_update`` so two
        simultaneous confirms (user double-clicks the email link)
        serialise. The race-guard re-check is necessary: another
        worker may have flipped the state or expired the token
        between our outside-atomic checks and this lock acquisition.
        """
        deletion_request = DeletionRequest.objects.select_for_update().get(
            pk=deletion_request_pk
        )

        if deletion_request.state != DeletionRequestState.PENDING_EMAIL:
            raise DeletionTokenInvalid(
                f"This deletion link is no longer valid "
                f"(state: {deletion_request.state})."
            )

        now = timezone.now()
        deletion_request.email_confirmed_at = now
        deletion_request.email_confirmed_ip = ip
        # Admin approval is mandatory — every confirmed request lands
        # in PENDING_ADMIN and waits for an office decision.
        deletion_request.state = DeletionRequestState.PENDING_ADMIN
        deletion_request.save(
            update_fields=["email_confirmed_at", "email_confirmed_ip", "state"]
        )
        logger.info(
            "gdpr.deletion_email_confirmed request_id=%s next=pending_admin user=%s",
            deletion_request.pk,
            deletion_request.requested_email,
        )

        # Push notification to the office mailbox so a pending request
        # doesn't sit unnoticed for days. Deferred via ``on_commit`` so
        # the email never goes out for a transition that gets rolled
        # back. Best-effort: the helper logs but doesn't raise; admin
        # workflow falls back to the queue on the data-protection page.
        # See ``send_deletion_pending_admin_office_email`` for the
        # "deliberately minimal payload" rationale (no PII).
        transaction.on_commit(
            lambda: send_deletion_pending_admin_office_email(deletion_request)
        )
        return deletion_request

    @staticmethod
    @transaction.atomic
    def admin_approve_deletion(
        deletion_request: DeletionRequest,
        *,
        admin_user: JasminUser,
    ) -> DeletionRequest:
        """Step 3: an office/admin approves the request, which then
        immediately executes.

        Uses :meth:`AdminConfirmableMixin.confirm` to stamp the
        ``admin_confirmed`` / ``admin_confirmed_by`` /
        ``admin_confirmed_at`` audit fields, then transitions the
        state machine and runs anonymization.

        Raises :class:`DeletionRequestNotPending` if the request
        isn't currently in ``PENDING_ADMIN`` (already executed,
        rejected, or still awaiting email confirmation).

        Re-fetches the row under ``select_for_update()`` so two
        admins clicking Approve at the same time serialise — the
        second one's state check sees ``APPROVED`` / ``EXECUTED``
        and raises ``DeletionRequestNotPending`` instead of running
        anonymisation twice.
        """
        deletion_request = DeletionRequest.objects.select_for_update().get(
            pk=deletion_request.pk
        )
        if deletion_request.state != DeletionRequestState.PENDING_ADMIN:
            raise DeletionRequestNotPending(str(deletion_request.state))

        # Mixin's confirm() sets admin_confirmed=True, stamps _by/_at,
        # clears any prior rejection reason, and saves. The mixin's
        # ``_post_confirm`` hook would also fire here — we don't
        # override it because the state transition + execute logic
        # depends on ``GDPRService._execute_deletion``, which would
        # create a model→service import cycle if invoked from the
        # mixin hook. Keeping the orchestration in the service.
        deletion_request.confirm(admin_user=admin_user)
        deletion_request.state = DeletionRequestState.APPROVED
        deletion_request.save(update_fields=["state"])
        return GDPRService._execute_deletion(deletion_request, approved_by=admin_user)

    @staticmethod
    @transaction.atomic
    def admin_reject_deletion(
        deletion_request: DeletionRequest,
        *,
        admin_user: JasminUser,
        reason: str,
    ) -> DeletionRequest:
        """Admin denies the request (e.g. they spotted a retention
        obligation the automated check missed, or the user phoned to
        cancel). Transitions to a terminal ``REJECTED`` state;
        ``anonymize_user`` is NOT called.

        Uses :meth:`AdminConfirmableMixin.reject` to stamp
        ``admin_confirmed_by`` + ``admin_rejection_reason``, then
        moves the state machine to ``REJECTED``.

        Raises :class:`DeletionRequestNotPending` if the request
        isn't in ``PENDING_ADMIN``. Re-fetches under
        ``select_for_update()`` to serialise concurrent
        Reject-clicks against the same row."""
        deletion_request = DeletionRequest.objects.select_for_update().get(
            pk=deletion_request.pk
        )
        if deletion_request.state != DeletionRequestState.PENDING_ADMIN:
            raise DeletionRequestNotPending(str(deletion_request.state))
        subject = GDPRService.subject_of_request(deletion_request)
        if subject is not None:
            GDPRService.refuse_login_above(subject.user, admin_user)

        deletion_request.reject(admin_user=admin_user, reason=reason)

        deletion_request.admin_confirmed_at = timezone.now()
        deletion_request.state = DeletionRequestState.REJECTED
        deletion_request.save(update_fields=["admin_confirmed_at", "state"])
        # The reason is free text about the person: it stays on the row.
        logger.warning(
            "gdpr.deletion_rejected request_id=%s by=%s",
            deletion_request.pk,
            admin_user.email,
        )
        return deletion_request

    @staticmethod
    def refuse_login_above(user: JasminUser | None, actor: JasminUser) -> None:
        """Nobody exports the data of a login above their own, or decides on its
        erasure: one with the admin role stays with an admin, one with the
        management role with the management or an admin. ``user`` is ``None``
        for a person without a login."""
        if user is None:
            return
        if user.has_any_role({Role.ADMIN}):
            if not actor.has_any_role({Role.ADMIN}):
                raise ErasureNeedsAdmin(
                    "This person's login has the admin role; only an admin can "
                    "export their data or decide on its deletion."
                )
        elif user.has_any_role({Role.MANAGEMENT}):
            if not actor.has_any_role({Role.MANAGEMENT, Role.ADMIN}):
                raise ErasureNeedsManagement(
                    "This person's login has the management role; only the "
                    "management or an admin can export their data or decide on "
                    "its deletion."
                )

    @staticmethod
    def _execute_deletion(
        deletion_request: DeletionRequest, *, approved_by: JasminUser
    ) -> DeletionRequest:
        """Run the anonymization and stamp the request as executed.
        Called by ``admin_approve_deletion``, the only path that
        executes a request.

        Checks retention obligations at execution time: the request
        may have sat in ``PENDING_ADMIN`` for hours / days during which
        the member could have re-opened a subscription, etc. Better to
        refuse late than to violate Art. 17(3)(b).
        """
        # The subject FKs are SET_NULL (NOT cascade) — this row IS the
        # Art. 17 erasure audit trail and must outlive its subject. A request
        # whose subject rows are all gone fails loudly instead of answering
        # retention against nothing.
        subject = GDPRService.subject_of_request(deletion_request)
        if subject is None:
            raise DeletionRequestNotPending(
                "This deletion request has no subject left and cannot be executed."
            )
        GDPRService.refuse_login_above(subject.user, approved_by)

        # Late retention re-check — see docstring above.
        blockers = GDPRService.retention_blockers_for_subject(subject)
        if blockers:
            raise RetentionPeriodActive(
                retention_reasons(blockers), blocker_codes=blockers
            )

        # The erasure deactivates the login, and only a super-admin could give
        # the tenant an admin again. The nightly sweeps never erase a staff
        # login, and the replay after a restore repeats an erasure that already
        # happened, so only a request is asked.
        user = subject.user
        if user is not None and user.is_active and Role.ADMIN in (user.roles or []):
            refuse_if_last_active_admin(user=user, attempted="erase")

        deletion_log = GDPRService.anonymize_subject(subject)
        deletion_request.executed_at = timezone.now()
        deletion_request.deletion_log = deletion_log
        deletion_request.state = DeletionRequestState.EXECUTED
        deletion_request.save(update_fields=["executed_at", "deletion_log", "state"])
        logger.warning(
            "gdpr.deletion_executed request_id=%s user_email=%s",
            deletion_request.pk,
            deletion_request.requested_email,
        )
        return deletion_request

    @staticmethod
    def subject_of_request(deletion_request: DeletionRequest) -> ErasureSubject | None:
        """Whom ``deletion_request`` is about: its login user when it has one,
        else the member or reseller the office filed it for."""
        if deletion_request.user is not None:
            return ErasureSubject.of_user(deletion_request.user)
        if deletion_request.member is not None:
            return ErasureSubject.of_member(deletion_request.member)
        if deletion_request.reseller is not None:
            return ErasureSubject.of_reseller(deletion_request.reseller)
        return None
