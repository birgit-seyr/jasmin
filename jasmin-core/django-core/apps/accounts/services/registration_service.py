"""Public self-registration service.

A registration creates a login without a password and a pending Member row,
with a draft subscription when the applicant picked one, and mails a
set-password link. The login is ``pending_invitation`` until the applicant
follows the link and can sign in from then on, before the office has confirmed
the member.
"""

from __future__ import annotations

import logging
from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.authz.roles import Role

from ..errors import RegistrationEmailNotVerified, RegistrationError
from . import email_verification_service

logger = logging.getLogger("authentication")


_REQUIRED_FIELDS = ("first_name", "last_name", "email")


def _assert_required_consents(
    accepted: dict, *, coop_shares_count: int, wants_subscription: bool, as_of
) -> None:
    """Reject a public registration that omits a mandatory, currently-published
    consent — the server-side counterpart to the authenticated self-service
    gates (e.g. ``MyCoopShareSubscribeView``'s COOP_CONTRACT check). A kind is
    required only when the tenant has a CURRENT document for it (nothing to
    accept otherwise); the cooperative contract is required only when the
    applicant requests equity, the subscription contract only when they chose
    a subscription. Each accepted id must resolve to a current document of that
    kind — a forged / stale / kind-mismatched id doesn't count.
    """
    from apps.commissioning.models.choices import ConsentKind
    from apps.commissioning.services.consent_service import ConsentService

    required = [ConsentKind.PRIVACY, ConsentKind.WITHDRAWAL]
    if coop_shares_count > 0:
        required.append(ConsentKind.COOP_CONTRACT)
    if wants_subscription:
        required.append(ConsentKind.SUBSCRIPTION_CONTRACT)

    missing = []
    for kind in required:
        in_force = ConsentService.documents_in_force(kind, as_of)
        if not in_force.exists():
            continue  # tenant hasn't published this policy — nothing to accept
        doc_id = accepted.get(kind)
        if not doc_id or not in_force.filter(id=doc_id).exists():
            missing.append(str(kind.label))
    if missing:
        raise RegistrationError(
            "The following agreements must be accepted to register: "
            + ", ".join(sorted(missing)),
            field="accepted_consent_documents",
        )


def _subscription_choice(data: dict[str, Any]) -> dict[str, Any] | None:
    """The subscription the applicant picked, validated as a member's own
    subscription request is, or ``None`` when they picked none."""
    variation_id = str(data.get("share_type_variation_id") or "").strip()
    if not variation_id:
        return None
    from apps.commissioning.serializers import MySubscriptionSubscribeSerializer

    choice = {
        "share_type_variation": variation_id,
        "quantity": data.get("quantity") or 1,
        "payment_cycle": data.get("payment_cycle") or "",
        "valid_from": data.get("valid_from") or "",
        "valid_until": data.get("valid_until") or "",
        "default_delivery_station_day": data.get("default_delivery_station_day") or "",
    }
    if data.get("price_per_delivery") not in (None, ""):
        choice["price_per_delivery"] = data["price_per_delivery"]
    serializer = MySubscriptionSubscribeSerializer(data=choice)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def _request_coop_shares(member, coop_shares_count: int, tenant) -> None:
    """One CoopShare row for the count the applicant asked for, pending
    (``admin_confirmed=False``) until the office confirms it."""
    from apps.commissioning.models import CoopShare
    from apps.shared.tenants.models import TenantSettings

    settings = TenantSettings.get_current_settings(tenant)
    # Snapshotted from the current settings, so the equity record survives a
    # later change of the value (GenG §31 — 10-year retention of paid-in
    # capital). A whole-unit PositiveIntegerField, so nothing to round.
    share_value = int(settings.value_one_coop_share) if settings else 100
    # Cap at the tenant maximum — a raw caller could post an absurd count
    # past the UI's bound. (The GenG MINIMUM is enforced at office confirm
    # via ``CoopShareService.assert_member_total_within_bounds``.)
    max_shares = int(settings.max_number_coop_shares) if settings else 100
    if coop_shares_count > max_shares:
        raise RegistrationError(
            "The number of cooperative shares exceeds the maximum.",
            field="coop_shares_count",
        )
    CoopShare.objects.create(
        member=member,
        amount_of_coop_shares=coop_shares_count,
        value_one_coop_share=share_value,
    )


@transaction.atomic
def register_public_applicant(
    *, data: dict[str, Any], tenant, ip_address: str | None = None, user_agent: str = ""
) -> dict:
    from apps.commissioning.models import Member

    # Honeypot — see ``PublicRegisterRequestSerializer.website``.
    # A non-empty ``website`` is the bot tell. Return a fake-success
    # response so the bot moves on and stops retrying instead of
    # adapting; do NOT raise (raising would tell the bot the field is
    # rejected, prompting them to drop it on the next attempt).
    if str(data.get("website", "")).strip():
        logger.info("registration.honeypot_triggered tenant=%s", tenant.schema_name)
        return {
            "message": "Registration received. Please check your email.",
            "member_id": None,
            "user_id": None,
            "coop_shares_created": 0,
        }

    missing = [f for f in _REQUIRED_FIELDS if not str(data.get(f, "")).strip()]
    if missing:
        raise RegistrationError(f"Missing required fields: {', '.join(missing)}")

    email = data["email"].strip().lower()
    # The address MUST have completed the code check first (see
    # ``register/verify_code/``). This is what makes it safe to email a
    # set-password link below — the address is proven to be the applicant's.
    if not email_verification_service.is_email_verified(email):
        raise RegistrationEmailNotVerified(
            "Please verify your email address before completing registration."
        )

    # Generic message to avoid email enumeration on this public endpoint.
    if get_user_model().objects.filter(email__iexact=email).exists():
        raise RegistrationError("Could not register with the provided details.")

    # Server-side consent gate: a raw API caller must not be able to create a
    # member — or request cooperative equity — without the mandatory versioned
    # consents on record. The wizard enforces this in the UI, but the server
    # must too (GDPR Art. 7 / GenG audit trail). Reject BEFORE creating the user
    # / sending the set-password email. Compute the equity intent once so the
    # same value gates consent AND the CoopShare row below.
    from django.utils import timezone

    as_of = timezone.localdate()
    accepted = data.get("accepted_consent_documents")
    accepted = accepted if isinstance(accepted, dict) else {}
    is_trial = bool(data.get("is_trial"))
    coop_shares_count = 0 if is_trial else int(data.get("coop_shares_count") or 0)

    # A trial registrant is minted as a trial member (``Member.is_trial=True``).
    # The office create path enforces the same tenant policy; the public path
    # must too, or a raw caller could create a trial member on a tenant that
    # only permits trial subscriptions for full members. Reject before any
    # side effect (user, member, email).
    from apps.commissioning.services.trial_policy import (
        assert_member_creation_allowed,
    )

    assert_member_creation_allowed(is_trial=is_trial)

    # Checked before anything is created, so a choice that can't be read
    # leaves no account behind.
    subscription_choice = _subscription_choice(data)

    _assert_required_consents(
        accepted,
        coop_shares_count=coop_shares_count,
        wants_subscription=subscription_choice is not None,
        as_of=as_of,
    )

    # Create the account WITHOUT a usable password and email a set-password
    # (``accounts.invitation``) link. The applicant sets their password from
    # that link — never during the wizard. ``create_user_with_invitation``
    # handles the unusable-password user, the one-time token and the email.
    from apps.shared.invitations import create_user_with_invitation
    from apps.shared.tenants.models import RateLimitedAction

    try:
        # Registrations count against their own budget, not the office's member
        # and user creation caps, so a flood of applicants can't lock the office
        # out of adding members. The flow is atomic: a refusal creates nothing.
        user, _invitation = create_user_with_invitation(
            email=email,
            first_name=data["first_name"].strip(),
            last_name=data["last_name"].strip(),
            roles=[Role.MEMBER],
            user_language=data.get("user_language") or "en",
            quota_action=RateLimitedAction.PUBLIC_REGISTRATION,
        )
    except (IntegrityError, ValidationError) as exc:
        # Check-then-create race, or the address became an active account
        # between verify_code and here. Same generic error either way — leak
        # nothing about which.
        logger.info("registration.duplicate_email_race")
        raise RegistrationError(
            "Could not register with the provided details."
        ) from exc

    # Trial (Probe-Abo) registration: a trial member subscribes no cooperative
    # shares (they aren't a Genosse yet); the office converts the trial to a
    # full membership later. ``is_trial`` / ``coop_shares_count`` were computed
    # above for the consent gate — reuse them.
    member = Member.objects.create(
        first_name=data["first_name"].strip(),
        last_name=data["last_name"].strip(),
        email=email,
        address=(data.get("address") or "").strip() or None,
        zip_code=(data.get("zip_code") or "").strip() or None,
        city=(data.get("city") or "").strip() or None,
        country=(data.get("country") or "").strip() or None,
        note=str(data.get("message") or "").strip() or None,
        is_trial=is_trial,
        user=user,
        created_by=user,
    )

    # Trial members subscribe no coop shares (``coop_shares_count`` computed
    # above already forces 0 for trials).
    if coop_shares_count > 0:
        _request_coop_shares(member, coop_shares_count, tenant)

    # Consent records — one per accepted document. Each posted id is resolved
    # to a real ConsentDocument that is (a) of the claimed kind and (b) CURRENT
    # (within its valid_from/valid_until window) — so a forged id, a
    # kind-mismatched id, or a superseded (stale-tab) version is skipped rather
    # than recorded as valid consent.
    # ``accepted`` was normalised to a dict above (and the required subset
    # already enforced by ``_assert_required_consents``).
    consent_records_created = 0
    if accepted:
        # Route through ConsentService.record (not a raw create) so the
        # denormalized Member consent-cache columns are synced and the
        # forensic ip_address / user_agent are captured — the public web signup
        # is exactly where that provenance matters most.
        from apps.commissioning.services.consent_service import ConsentService

        for kind, doc_id in accepted.items():
            doc = ConsentService.documents_in_force(kind).filter(id=doc_id).first()
            if doc is None:
                continue
            ConsentService.record(
                member=member,
                document=doc,
                ip_address=ip_address,
                user_agent=user_agent,
            )
            consent_records_created += 1

    # The subscription the applicant picked becomes a draft for the office to
    # confirm, as a member's own request does: it reserves its place, and joins
    # the waiting list when the size or the station day is full. A choice the
    # subscription rules refuse fails the registration, which creates nothing.
    subscription = None
    if subscription_choice is not None:
        from apps.commissioning.services.subscription_request import (
            create_subscription_request,
        )

        subscription = create_subscription_request(
            member, subscription_choice, is_trial=is_trial, queue_when_full=True
        )

    # The set-password (``accounts.invitation``) email already went out via
    # ``create_user_with_invitation``. Consume the verified marker so this one
    # email verification can't be replayed for a second registration — but only
    # AFTER the transaction commits, so a rollback doesn't strand the applicant
    # (marker gone yet no account created ⇒ retry would 400 "not verified").
    transaction.on_commit(lambda: email_verification_service.clear_verified(email))

    _send_application_received(member)

    logger.info(
        "register.public email=%s member=%s coop_shares=%s consents=%s subscription=%s",
        email,
        member.id,
        1 if coop_shares_count > 0 else 0,
        consent_records_created,
        subscription.id if subscription else None,
    )
    return {
        "message": (
            "Registration received. Check your email for a link to set your "
            "password. The office will review your membership."
        ),
        "member_id": member.id,
        "user_id": user.id,
        "coop_shares_created": 1 if coop_shares_count > 0 else 0,
        "consent_records_created": consent_records_created,
        "subscription_on_waiting_list": bool(
            subscription and subscription.on_waiting_list
        ),
    }


def _send_application_received(member) -> None:
    """Acknowledge the application to the applicant, on commit."""
    from apps.commissioning.services.member_email import schedule_member_email
    from apps.shared.tenant_urls import tenant_name

    # The template offers the applicant under both names.
    applicant = {"first_name": member.first_name, "email": member.email}
    schedule_member_email(
        member,
        slug="accounts.application_received",
        context={
            "tenant_name": tenant_name(),
            "member": applicant,
            "applicant": applicant,
        },
        logger=logger,
        log_error_event="registration.received_email_failed",
        log_not_sent_event="registration.received_email_not_sent",
    )
