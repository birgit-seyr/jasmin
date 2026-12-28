"""Invitation service: provision a user account in `pending_invitation`
state and send them a tokenized email so they can set a password.

Used in two places:
1. **Configuration → Users**: admin creates a tenant staff user (office,
   gardener, …). Standalone — no Member attached.
2. **Members → Send invitation**: admin attaches an account to an existing
   Member who currently has none.

The `accept_invitation()` flow validates the token, runs the project's
configured password validators (zxcvbn entropy ≥ 3), then activates the
user. After acceptance the token is marked used and cannot be replayed.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import timedelta
from typing import TYPE_CHECKING

from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError
from django.db import OperationalError, ProgrammingError, transaction
from django.utils import timezone
from django.utils.crypto import get_random_string

from apps.authz.roles import VALID_ROLES, Role
from apps.shared.display_formats import DisplayFormats
from apps.shared.errors import InvitationNotAcceptable
from apps.shared.languages import DEFAULT_LANGUAGE_CODE, SUPPORTED_LANGUAGE_CODES
from apps.shared.tenant_urls import frontend_base_url, tenant_name
from apps.shared.tenants.onboarding_emails import EmailCategory

if TYPE_CHECKING:
    # Type-only: the concrete user model keeps mypy precise, while the runtime
    # path goes through ``get_user_model()`` so this module works under a host
    # project whose ``AUTH_USER_MODEL`` is something else.
    from apps.accounts.models import JasminUser

logger = logging.getLogger("authentication")

# 7 days. Long enough that a user who clicks "later" can still get back in,
# short enough that a leaked invitation isn't useful forever.
INVITATION_TTL = timedelta(days=7)


# --------------------------------------------------------------------------- #
# Helpers                                                                     #
# --------------------------------------------------------------------------- #


def _tenant_default_language(default: str = DEFAULT_LANGUAGE_CODE) -> str:
    """Return the tenant's supported default language, or `default`.

    ``Tenant.tenant_language`` is a free 8-character column while
    ``JasminUser.user_language`` is a 3-character enum, so the tenant value is
    narrowed before it seeds a user: a regional tag keeps its base subtag
    (``de-DE`` -> ``de``) and a code the platform ships no UI or email
    templates for falls back to `default`.
    """
    from core.tenant_db import connection

    schema = connection.schema_name
    if not schema or schema == "public":
        return default
    try:
        from apps.shared.tenants.models import Tenant

        tenant = Tenant.objects.get(schema_name=schema)
    except Tenant.DoesNotExist, OperationalError, ProgrammingError:
        # No tenant row, or DB unreachable / unmigrated. Best-effort
        # lookup → fall back to the caller's default.
        return default
    code = tenant.tenant_language.strip().lower()
    base = code.split("-")[0].split("_")[0]
    return base if base in SUPPORTED_LANGUAGE_CODES else default


def _normalize_roles(roles: Iterable[str] | None) -> list[str]:
    """Fall back to the member role for an empty list; refuse unknown roles.

    The fallback serves the member-linked callers (member send-invitation,
    public self-registration), which pass ``[Role.MEMBER]`` explicitly anyway.
    The admin create surface must never reach it — a login created from
    Configuration → Users with no role would silently become a member — so
    ``create_user_with_invite`` requires a non-empty role list of its own.

    An unknown role raises. Every caller today passes either a hardcoded
    ``[Role.MEMBER]`` or an admin-validated list, so reaching this with a bad
    value is a programming error — and this helper is the choke point every
    provisioning path funnels through, where a silent drop would turn that bug
    into a quietly downgraded account.
    """
    roles = list(roles or [])
    if not roles:
        return [Role.MEMBER]
    unknown = sorted({r for r in roles if r not in VALID_ROLES})
    if unknown:
        raise ValueError(f"Unknown role(s): {', '.join(unknown)}")
    return roles


def _has_member_row(user: JasminUser) -> bool:
    from apps.commissioning.models import Member

    return Member.objects.filter(user=user).exists()


def _roles_for_reinvite(user: JasminUser, roles: Iterable[str] | None) -> list[str]:
    """The role set to write when re-inviting an account that already exists.

    A re-invitation rolls the caller's roles forward, but the member role
    belongs to the Member link rather than to the invitation payload: while the
    Member row stands, the user keeps it, so re-inviting them with a staff-only
    set cannot strip the membership that row implies. Same invariant
    ``update_user_admin`` enforces by refusing the removal outright.
    """
    new_roles = _normalize_roles(roles)
    if Role.MEMBER in new_roles or not _has_member_row(user):
        return new_roles
    return [*new_roles, Role.MEMBER]


# --------------------------------------------------------------------------- #
# Public API                                                                  #
# --------------------------------------------------------------------------- #


@transaction.atomic
def create_user_with_invitation(
    *,
    email: str,
    first_name: str,
    last_name: str,
    roles: Iterable[str] | None = None,
    user_language: str | None = None,
    member=None,
    created_by: JasminUser | None = None,
    email_category: EmailCategory = EmailCategory.GENERAL,
    quota_action: str | None = None,
):
    """Create a `pending_invitation` user + UserInvitation, send email.

    Returns ``(user, invitation)``. Raises ``ValidationError`` if the email
    is already taken by an active user.

    ``email_category`` is ``EmailCategory.MEMBER_LIFECYCLE`` when the office
    invites a member to the portal, so onboarding mode suppresses that
    invitation while login invitations still go out.

    ``quota_action`` is the rate-limited action the user counts against,
    ``RateLimitedAction.USER_CREATION`` when left out.
    """
    from apps.commissioning.models import UserInvitation
    from apps.commissioning.models.choices import InvitationStatus

    email = email.strip().lower()
    existing = get_user_model().objects.filter(email__iexact=email).first()
    if existing and existing.account_status not in (
        "pending_invitation",
        "inactive",
    ):
        raise ValidationError(
            {
                "email": ValidationError(
                    "A user with this email already exists.", code="email_taken"
                )
            }
        )

    # Volume cap on user provisioning. This shared helper is THE choke point for
    # every user-creation path (admin invite, public self-registration, member
    # send-invitation), and each also fires an invite email — so the cap bounds
    # both the account-creation and the email-spam vectors in one place. Placed
    # after the duplicate-email guard so a rejected duplicate doesn't consume
    # quota. No-op off the request path (see enforce_action_quota).
    from apps.shared.tenants.models import RateLimitedAction
    from apps.shared.tenants.rate_limits import enforce_action_quota

    enforce_action_quota(
        quota_action or RateLimitedAction.USER_CREATION, actor=created_by
    )

    user = existing
    if user is None:
        # We need a placeholder password so set_password can be called later.
        # Use a random unusable password until accept_invitation() is hit.
        user = get_user_model().objects.create_user(
            first_name=first_name,
            last_name=last_name,
            email=email,
            password=get_random_string(length=40),
            user_language=user_language or _tenant_default_language(),
            roles=_normalize_roles(roles),
        )
        user.set_unusable_password()
        user.account_status = "pending_invitation"
        user.is_active = False
        user.save(update_fields=["password", "account_status", "is_active"])
    else:
        # Refreshing an invitation for a user who never accepted: roll
        # roles/name forward.
        user.first_name = first_name
        user.last_name = last_name
        user.user_language = (
            user_language or user.user_language or _tenant_default_language()
        )
        user.roles = _roles_for_reinvite(user, roles)
        user.account_status = "pending_invitation"
        user.is_active = False
        user.set_unusable_password()
        user.save()

    if member is not None and member.user_id is None:
        member.user = user
        member.save(update_fields=["user"])

    # Cancel any still-active invitation for the same user before creating
    # a fresh one — only one valid token at a time.
    UserInvitation.objects.filter(user=user, status=InvitationStatus.SENT).update(
        status=InvitationStatus.CANCELLED
    )

    invitation = UserInvitation.objects.create(
        user=user,
        member=member,
        email=email,
        expires_at=timezone.now() + INVITATION_TTL,
        created_by=created_by,
    )

    _send_invitation_email(
        user=user, invitation=invitation, email_category=email_category
    )

    logger.info(
        "invitation.created user=%s by=%s member=%s",
        user.email,
        getattr(created_by, "email", "system"),
        getattr(member, "id", None),
    )
    return user, invitation


@transaction.atomic
def resend_invitation(
    *,
    user: JasminUser,
    created_by: JasminUser | None = None,
    email_category: EmailCategory = EmailCategory.GENERAL,
    member=None,
):
    """Cancel any open invitation, mint a new one, send email.

    ``email_category`` works as in :func:`create_user_with_invitation`.
    Without ``member`` the new invitation names the member the replaced one
    named: an office member invitation stays one (accepting it confirms the
    member), a public self-registration's names none, so re-sending it
    confirms nobody the office hasn't. Pass ``member`` to invite into that
    member on purpose (a re-invite re-admits a rejected member).
    """
    from apps.commissioning.models import UserInvitation
    from apps.commissioning.models.choices import InvitationStatus

    # A resend fires another invite email, so it draws on the same USER_CREATION
    # budget as the initial provisioning — otherwise looping resend_invitation is
    # an uncapped email-bomb / SMTP-reputation vector for a compromised office
    # account (the create path is guarded, this sibling must be too).
    from apps.shared.tenants.models import RateLimitedAction
    from apps.shared.tenants.rate_limits import enforce_action_quota

    enforce_action_quota(RateLimitedAction.USER_CREATION, actor=created_by)

    member_id = (
        member.pk
        if member is not None
        else UserInvitation.objects.filter(user=user)
        .order_by("-created_at")
        .values_list("member_id", flat=True)
        .first()
    )
    UserInvitation.objects.filter(user=user, status=InvitationStatus.SENT).update(
        status=InvitationStatus.CANCELLED
    )
    invitation = UserInvitation.objects.create(
        user=user,
        member_id=member_id,
        email=user.email,
        expires_at=timezone.now() + INVITATION_TTL,
        created_by=created_by,
    )
    if user.account_status != "pending_invitation":
        user.account_status = "pending_invitation"
        user.is_active = False
        user.save(update_fields=["account_status", "is_active"])
    _send_invitation_email(
        user=user, invitation=invitation, email_category=email_category
    )
    logger.info(
        "invitation.resent user=%s by=%s",
        user.email,
        getattr(created_by, "email", "system"),
    )
    return invitation


def cancel_invitation(*, user: JasminUser, cancelled_by=None) -> int:
    """Revoke every outstanding invitation for ``user``. Returns the count.

    ``get_invitation`` resolves only rows still in ``SENT``, so flipping them
    to ``CANCELLED`` makes an already-emailed link inert on the next click —
    the token is the sole credential, and there is otherwise no way to stop an
    acceptance inside the 7-day TTL.

    The account row is deliberately untouched: it stays ``pending_invitation``
    and inactive, so a revocation made in error is undone by
    :func:`resend_invitation` rather than by re-provisioning the user.
    """
    from apps.commissioning.models import UserInvitation
    from apps.commissioning.models.choices import InvitationStatus

    revoked = UserInvitation.objects.filter(
        user=user, status=InvitationStatus.SENT
    ).update(status=InvitationStatus.CANCELLED)
    logger.info(
        "invitation.cancelled user=%s by=%s count=%s",
        user.email,
        getattr(cancelled_by, "email", "system"),
        revoked,
    )
    return revoked


def get_invitation(token: str):
    """Look up an invitation by token. Returns the invitation or None.

    Does not reveal whether the token exists vs. is expired vs. is used —
    callers should treat any non-`sent` or expired invitation as invalid
    with the same generic error message.
    """
    from apps.commissioning.models import UserInvitation
    from apps.commissioning.models.choices import InvitationStatus

    try:
        invitation = UserInvitation.objects.select_related("user", "member").get(
            token=token
        )
    except UserInvitation.DoesNotExist, ValueError:
        return None
    if invitation.status != InvitationStatus.SENT or invitation.is_expired:
        return None
    return invitation


@transaction.atomic
def accept_invitation(*, token: str, password: str) -> JasminUser:
    """Validate the token + password, set password, activate the user.

    Raises, both a 400 to the client:
      * ``InvitationNotAcceptable`` for an invalid/expired/used token
      * ``ValidationError`` for a password failing the project validators
    """
    from apps.commissioning.models.choices import InvitationStatus

    invitation = get_invitation(token)
    if invitation is None:
        raise InvitationNotAcceptable(
            "This invitation link is invalid or expired.", field="token"
        )
    user = invitation.user
    if user is None:
        raise InvitationNotAcceptable(
            "This invitation is no longer valid.", field="token"
        )

    # Enforce password rules (incl. zxcvbn entropy ≥ 3 from settings).
    password_validation.validate_password(password, user=user)

    from apps.commissioning.models import Member, UserInvitation

    # Decide on the rows as they are now, locked in the order a member reject
    # takes them: member, then login, then invitation. A reject committed while
    # the password was checked has cancelled this invitation and deactivated or
    # unlinked the login; writing back the rows read above would undo all of it.
    # It may also have deleted the member, a login that never was active, and
    # the invitation with them.
    member_id = invitation.member_id
    member = (
        Member.objects.select_for_update().filter(pk=member_id).first()
        if member_id
        else None
    )
    user = get_user_model().objects.select_for_update().filter(pk=user.pk).first()
    invitation = (
        UserInvitation.objects.select_for_update().filter(pk=invitation.pk).first()
    )
    if (
        user is None
        or invitation is None
        or (member_id and member is None)
        or invitation.status != InvitationStatus.SENT
        or invitation.is_expired
    ):
        raise InvitationNotAcceptable(
            "This invitation link is invalid or expired.", field="token"
        )

    user.set_password(password)
    user.account_status = "active"
    # save() on JasminUser keeps is_active in sync with account_status.
    user.save(update_fields=["password", "account_status", "is_active"])

    invitation.status = InvitationStatus.ACCEPTED
    invitation.save(update_fields=["status"])

    # If the invitation was created in the context of a Member application
    # (Scenario 1: office invites someone they already added as a member),
    # auto-confirm that Member now that the user has actively accepted —
    # as long as this login is still the member's. The inviter is treated as
    # the confirming admin for audit. An invitation the office sent after
    # rejecting the member is how it re-admits them, so accepting one lifts
    # the rejection rather than leaving the member confirmed and rejected.
    # A non-trial member whose coop shares don't fit the tenant's window yet
    # stays pending, as ``link_to_user`` leaves it: the invitee can't add
    # shares, so the login goes active and the office confirms the member
    # once its shares are in.
    if member is not None and member.user_id == user.pk and not member.admin_confirmed:
        if (
            member.admin_rejected_at is not None
            and invitation.created_at <= member.admin_rejected_at
        ):
            raise InvitationNotAcceptable(
                "This invitation is no longer valid.", field="token"
            )
        from apps.commissioning.errors import MemberCoopSharesOutOfRange

        try:
            with transaction.atomic():
                member.confirm(admin_user=invitation.created_by, save=True)
        except MemberCoopSharesOutOfRange:
            logger.info(
                "invitation.accepted_member_pending member=%s reason=coop_shares",
                member.pk,
            )

    # Mark *all other* outstanding invitations for this user as cancelled
    # so a stolen old token cannot be replayed even before its TTL expires.
    UserInvitation.objects.filter(user=user, status=InvitationStatus.SENT).update(
        status=InvitationStatus.CANCELLED
    )

    # Account-level welcome. Distinct from
    # ``accounts.application_approved`` (which fires on Member admit
    # — "your membership application was accepted"). This one is the
    # USER-account event — "your login is active, here's the portal".
    # Deferred to on_commit so it never fires for an invitation accept
    # that ends up rolled back.
    _send_welcome_email(
        user=user, email_category=_welcome_email_category(invitation, user)
    )

    logger.info("invitation.accepted user=%s", user.pk)
    return user


def _welcome_email_category(invitation, user: JasminUser) -> EmailCategory:
    """The category of the welcome sent when ``invitation`` is accepted.

    An invitation the office made for a member's portal login (it names the
    member or the inviter) makes the welcome a member email. Public
    self-registration creates its invitation with neither, so that welcome, like
    the welcome for a staff or customer login, is a login email.
    """
    from apps.authz.roles import is_member_portal_login

    made_by_the_office = (
        invitation.member_id is not None or invitation.created_by_id is not None
    )
    if made_by_the_office and is_member_portal_login(user.roles):
        return EmailCategory.MEMBER_LIFECYCLE
    return EmailCategory.GENERAL


# --------------------------------------------------------------------------- #
# Email                                                                       #
# --------------------------------------------------------------------------- #


def _send_invitation_email(
    *, user: JasminUser, invitation, email_category: EmailCategory
) -> None:
    """Render and dispatch the invitation email.

    Best-effort — failures are logged but do NOT roll back the
    invitation creation, because a missing SMTP server shouldn't lock
    the admin out of the workflow.

    The send is deferred to ``transaction.on_commit``: the public
    callers (`create_user_with_invitation`, `resend_invitation`) run
    inside ``@transaction.atomic``, and we don't want to mail an accept-
    link for an invitation row that ended up rolled back. When called
    outside an atomic block, Django fires the callback immediately.
    """
    from apps.shared.deferred_email import schedule_deferred_email

    base_url = frontend_base_url()
    accept_url = f"{base_url}/set-password/{invitation.token}"

    # Flatten to plain scalars — never hand a live ORM instance to the
    # tenant-editable email renderer (see template_renderer._resolve).
    context = {
        "tenant_name": tenant_name(),
        "user": {"first_name": user.first_name, "email": user.email},
        "accept_url": accept_url,
        # Pre-formatted, so the template needs no Django ``|date`` filter and
        # renders identically under the safe Mustache renderer for overrides.
        "expires_at": DisplayFormats.current().format_datetime(invitation.expires_at),
    }
    user_email = user.email

    # Invitation send must not block the user-creation flow if email is
    # down — the deferred dispatch logs failures and never raises.
    schedule_deferred_email(
        slug="accounts.invitation",
        to_emails=[user_email],
        context=context,
        related_object_type="user",
        related_object_id=str(user.id),
        language=user.user_language or None,  # render in the user's language
        category=email_category,
        logger=logger,
        log_error_event="invitation.email_failed",
        log_not_sent_event="invitation.email_not_sent",
        log_ref=f"user={user_email}",
    )


def _send_welcome_email(*, user: JasminUser, email_category: EmailCategory) -> None:
    """Dispatch the ``accounts.welcome_user`` email when a user account
    transitions to ``active``.

    Conceptually the USER-account counterpart of
    ``accounts.application_approved`` (which is the MEMBERSHIP event).
    We send this from ``accept_invitation`` because that's the moment
    the password is set and the portal becomes usable. Best-effort,
    deferred via ``on_commit`` so a rolled-back invitation-accept
    never produces a ghost welcome.

    ``email_category`` is ``EmailCategory.MEMBER_LIFECYCLE`` for a member's
    portal login the office invited, so onboarding mode suppresses it.
    """
    from apps.shared.deferred_email import schedule_deferred_email

    # Flatten to plain scalars — never hand a live ORM instance to the
    # tenant-editable email renderer (see template_renderer._resolve).
    context = {
        "tenant_name": tenant_name(),
        "user": {"first_name": user.first_name},
        "portal_url": frontend_base_url(),
    }
    user_email = user.email

    schedule_deferred_email(
        slug="accounts.welcome_user",
        to_emails=[user_email],
        context=context,
        related_object_type="user",
        related_object_id=str(user.id),
        language=user.user_language or None,  # render in the user's language
        category=email_category,
        logger=logger,
        log_error_event="welcome.email_failed",
        log_not_sent_event="welcome.email_not_sent",
        log_ref=f"user={user_email}",
    )
