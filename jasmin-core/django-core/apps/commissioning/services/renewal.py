"""Auto-renewal: create draft renewals for subscriptions whose cancellation
deadline has lapsed uncancelled.

A renewal is a fresh ``Subscription`` for the term immediately following the
current one — same member, quantity, payment cycle and delivery station-day,
re-resolved price, and the same-size successor variation if the current one has
ended. It is created **unconfirmed** (``admin_confirmed=False``) so the office
reviews and confirms it; the normal confirm flow then materialises Shares /
ShareDeliveries / charges. Each subscription renews inside its own transaction;
a failure is captured with a per-subscription reason code (surfaced to the office
— the daily sweep logs it per row + emails a digest, the bulk-renew button
returns it) rather than aborting the run. At most one renewal per predecessor is
enforced by a DB partial-unique constraint, so a race is a caught failure, never
a forked chain.
"""

from __future__ import annotations

import datetime
import logging
from decimal import Decimal

from django.db import transaction
from django.db.models import Exists, OuterRef, Prefetch, Q, QuerySet
from django.utils import timezone

from apps.commissioning.errors import (
    SubscriptionTermAlreadyRenewed,
    SubscriptionTermPredecessorAmbiguous,
)
from apps.commissioning.models import (
    ShareTypeVariation,
    ShareTypeVariationGrossPrice,
    Subscription,
)
from apps.shared.audit_log import update_and_log

ops_log = logging.getLogger("tasks")


def term_predecessor(
    *,
    member_id: str,
    share_type_id: str,
    valid_from: datetime.date,
    subscription_number: int | None = None,
) -> Subscription | None:
    """The subscription a new term starting ``valid_from`` continues: the one
    of the same member and share type that ends the day before and isn't
    cancelled, rejected or a trial. ``None`` when there is none — the new term
    starts a chain of its own.

    Linked as the new term's ``previous_subscription``, it no longer counts as
    unrenewed, so the renewal sweep doesn't draft a second next term for it.
    A rejected renewal is no next term.

    Raises ``SubscriptionTermAlreadyRenewed`` when it already has its next term,
    and ``SubscriptionTermPredecessorAmbiguous`` when several qualify — a
    ``subscription_number`` shared with exactly one of them, as the renewals
    of an earlier system carry it, settles that.
    """
    ends_the_day_before = valid_from - datetime.timedelta(days=1)
    candidates = list(
        Subscription.objects.filter(
            member_id=member_id,
            share_type_variation__share_type_id=share_type_id,
            valid_until=ends_the_day_before,
            cancelled_at__isnull=True,
            admin_rejected_at__isnull=True,
            is_trial=False,
        )
        .prefetch_related(
            Prefetch(
                "renewals",
                queryset=Subscription.objects.filter(admin_rejected_at__isnull=True),
            )
        )
        .order_by("pk")
    )
    if subscription_number is not None:
        numbered = [
            candidate
            for candidate in candidates
            if candidate.subscription_number == subscription_number
        ]
        if numbered:
            candidates = numbered
    unrenewed = [candidate for candidate in candidates if not candidate.renewals.all()]
    if candidates and not unrenewed:
        predecessor = candidates[0]
        renewal = predecessor.renewals.all()[0]
        raise SubscriptionTermAlreadyRenewed(
            predecessor=predecessor.renewal_display_id,
            renewal=renewal.renewal_display_id,
            renewal_valid_from=renewal.valid_from.isoformat(),
        )
    if len(unrenewed) > 1:
        raise SubscriptionTermPredecessorAmbiguous(
            valid_until=ends_the_day_before.isoformat(), count=len(unrenewed)
        )
    return unrenewed[0] if unrenewed else None


def decline_renewal(draft: Subscription) -> None:
    """Record on the term ``draft`` continues that the office deletes or
    rejects this renewal: the renewal sweep then drafts no other one. The office
    can still renew the term by hand (``bulk_renew``). A draft that continues no
    term declines nothing."""
    predecessor = draft.previous_subscription
    if predecessor is not None:
        update_and_log([predecessor], renewal_declined_at=timezone.now())


def find_renewable_subscriptions(
    today: datetime.date, min_weeks_to_cancel: int
) -> QuerySet[Subscription]:
    """Confirmed, non-trial subscriptions whose cancellation deadline
    (``valid_until - min_weeks_to_cancel`` weeks) has passed while they are
    still running, whose member is active, that have not been renewed yet and
    whose renewal the office hasn't declined.
    """
    deadline_cutoff = today + datetime.timedelta(weeks=min_weeks_to_cancel)
    return Subscription.objects.filter(
        admin_confirmed=True,
        is_trial=False,
        cancelled_at__isnull=True,
        member__cancelled_at__isnull=True,
        # ``is_active=False`` is currently only set by GDPR anonymisation — an
        # anonymised member must never be auto-renewed. Kept in lock-step with
        # ``manual_renewal_skip_reason`` (SKIP_MEMBER_INACTIVE).
        member__is_active=True,
        valid_until__isnull=False,
        # already started: a term SHORTER than the notice period has its
        # cancellation deadline before its own start, which would otherwise
        # make it auto-renew on day one — only renew once
        # ``today >= max(valid_from, valid_until - min_weeks)``.
        valid_from__lte=today,
        # still running (term not yet over) …
        valid_until__gte=today,
        # … but past the cancellation deadline.
        valid_until__lte=deadline_cutoff,
        # not already renewed (reverse of ``previous_subscription``); a rejected
        # renewal counts here, as the office decided against it
        renewals__isnull=True,
        # the office deleted or rejected the renewal draft (``decline_renewal``)
        renewal_declined_at__isnull=True,
    )


def resolve_variation_for_term(
    old_variation: ShareTypeVariation,
    valid_from: datetime.date,
    valid_until: datetime.date,
) -> ShareTypeVariation | None:
    """The ``(share_type, size)`` lineage member whose validity window covers
    the whole ``[valid_from, valid_until]`` term, or ``None`` if there is a gap
    (the current variation ended with no same-size successor reaching across the
    new term). Variations are non-overlapping per ``(share_type, size)``, so at
    most one row can cover the whole span — the current variation if still open,
    otherwise its documented successor.
    """
    return (
        ShareTypeVariation.objects.filter(
            share_type_id=old_variation.share_type_id,
            size=old_variation.size,
            valid_from__lte=valid_from,
        )
        .filter(Q(valid_until__isnull=True) | Q(valid_until__gte=valid_until))
        .order_by("-valid_from")
        .first()
    )


def _resolve_price(
    variation: ShareTypeVariation, on_date: datetime.date
) -> Decimal | None:
    gross = (
        ShareTypeVariationGrossPrice.current.active_at_date(on_date.isoformat())
        .filter(share_type_variation_id=variation.pk)
        # Overlapping windows are only guarded by clean(); newest-effective wins
        # deterministically instead of DB-arbitrary ``.first()`` order.
        .order_by("-valid_from")
        .first()
    )
    return gross.price_per_delivery if gross is not None else None


def _most_recent_reference_price(
    variation: ShareTypeVariation, on_date: datetime.date
) -> Decimal | None:
    """The variation's newest REFERENCE price window starting on/before
    ``on_date``, regardless of whether it is still open — the fallback when no
    window is active at the renewal start. Always a reference figure from a
    price window, never a member/office-chosen per-subscription price."""
    gross = (
        ShareTypeVariationGrossPrice.objects.filter(
            share_type_variation_id=variation.pk,
            valid_from__lte=on_date,
        )
        .order_by("-valid_from")
        .first()
    )
    return gross.price_per_delivery if gross is not None else None


def _current_tenant_settings():
    """The active tenant's current ``TenantSettings``, or ``None`` when no
    settings row is in force. Read ONCE by the batch callers and threaded into
    ``create_renewal_draft`` to avoid re-reading it per renewed row."""
    from apps.shared.tenants.models import TenantSettings
    from core.tenant_db import connection

    return TenantSettings.get_current_settings(connection.tenant)


def _anchored_term_end(valid_from: datetime.date, settings) -> datetime.date | None:
    """The tenant's configured ISO-week-anchored term end for a renewal starting
    on ``valid_from``, or ``None`` when ``settings`` is ``None`` or configures
    neither end rule (caller keeps the predecessor's term length)."""
    if settings is None:
        return None

    from .subscription_term import compute_term_valid_until

    return compute_term_valid_until(
        valid_from,
        end_at_end_of_season=settings.subscriptions_end_at_end_of_season,
        end_after_one_year=settings.subscriptions_end_after_one_year,
        season_start_week=settings.season_start_week,
    )


# Sentinel: distinguishes "caller didn't pass settings, read them here" (direct
# / single-row callers) from an explicit ``None`` (no settings context).
_SETTINGS_UNSET = object()


@transaction.atomic
def create_renewal_draft(
    subscription: Subscription,
    new_valid_until: datetime.date | None = None,
    *,
    tenant_settings=_SETTINGS_UNSET,
) -> Subscription:
    """Create the unconfirmed renewal draft following ``subscription``'s term.

    The new term starts the day after the predecessor ends. Its end is
    RE-ANCHORED to the tenant's configured ISO week (end-of-season → the season
    boundary; end-after-one-year → the same ISO week next year) so the yearly
    restart week doesn't drift across 52-/53-week ISO years — see
    ``subscription_term.compute_term_valid_until``. Only when the tenant
    configures neither end rule does it fall back to keeping the predecessor's
    term length. Pass ``new_valid_until`` to override
    entirely — the office bulk-renew modal does this to set one common end date
    for the whole batch. Must be a Sunday on or after ``new_valid_from`` (the
    model's ``clean`` enforces both). ``tenant_settings`` is read once by the
    batch callers (``run_renewals`` / ``bulk_renew``) and threaded in to avoid an
    N+1; a direct caller leaves it unset and it is read here.

    Raises ``RenewalVariationUnavailable`` if no variation covers the new term;
    the model's ``clean()`` may also raise (e.g. the carried-over delivery
    station-day doesn't reach into the new term) — both bubble up to
    ``run_renewals`` / ``bulk_renew``, which record the failure for the office.
    """
    new_valid_from = subscription.valid_until + datetime.timedelta(days=1)
    if new_valid_until is None:
        settings = (
            _current_tenant_settings()
            if tenant_settings is _SETTINGS_UNSET
            else tenant_settings
        )
        new_valid_until = _anchored_term_end(new_valid_from, settings)
        if new_valid_until is None:
            term_length = subscription.valid_until - subscription.valid_from
            new_valid_until = new_valid_from + term_length

    variation = resolve_variation_for_term(
        subscription.share_type_variation, new_valid_from, new_valid_until
    )
    if variation is None:
        from apps.commissioning.errors import RenewalVariationUnavailable

        raise RenewalVariationUnavailable(
            "No share-type variation of the same size covers the renewal term "
            f"{new_valid_from} – {new_valid_until}.",
        )

    # Re-resolve the price on the new term's start. When no window is active
    # there yet, fall back to the variation's most recent REFERENCE window —
    # NEVER to the predecessor's stored ``price_per_delivery``: that figure can
    # be a member-chosen solidarity or office custom price, and the renewal
    # must reset to reference on every path (the active-window path already
    # does; a fallback carrying the old figure would silently perpetuate an
    # over/underpayment into the new term). Because the price always comes
    # from a price window's reference figure, the solidarity floor is
    # satisfied by construction — no separate floor check needed here.
    price = _resolve_price(variation, new_valid_from)
    if price is None:
        price = _most_recent_reference_price(variation, new_valid_from)
    if price is None:
        # No price window on/before the new start at all — creating the draft
        # would bill a fully €0 term on confirm. Refuse it (FAIL_NO_PRICE);
        # the office adds a gross-price window and renews again.
        from apps.commissioning.errors import RenewalPriceUnavailable

        raise RenewalPriceUnavailable(
            "No price could be resolved for the renewal term "
            f"{new_valid_from} – {new_valid_until}.",
        )

    from apps.commissioning.services.subscription_station_move import lock_with_renewal

    # Read again under the lock a station move takes: one saved since the row was
    # loaded has found no renewal to take along.
    lock_with_renewal(subscription.pk)
    subscription.refresh_from_db(fields=["default_delivery_station_day"])

    return Subscription.objects.create(
        member=subscription.member,
        share_type_variation=variation,
        previous_subscription=subscription,
        valid_from=new_valid_from,
        valid_until=new_valid_until,
        quantity=subscription.quantity,
        price_per_delivery=price,
        payment_cycle=subscription.payment_cycle,
        default_delivery_station_day=subscription.default_delivery_station_day,
        is_trial=False,
        admin_confirmed=False,
    )


def _renew_and_hold_slot(
    subscription: Subscription,
    new_valid_until: datetime.date | None = None,
    *,
    tenant_settings,
) -> bool:
    """Create the renewal draft and reserve its station slot, as every other
    draft does. ``False`` when the station is full in the new term: the draft
    stays, without a slot, for the office to find another station."""
    from apps.commissioning.errors import DeliveryStationOverCapacity
    from apps.commissioning.services.capacity_reservation_service import (
        CapacityReservationService,
    )

    with transaction.atomic():
        draft = create_renewal_draft(
            subscription,
            new_valid_until=new_valid_until,
            tenant_settings=tenant_settings,
        )
        try:
            CapacityReservationService.reserve_for_subscription(draft)
        except DeliveryStationOverCapacity:
            return False
    return True


# Reason codes for renewal outcomes. SKIP_* = the subscription is ineligible;
# FAIL_* = it's eligible but a draft couldn't be created; STATION_FULL = the
# draft exists but holds no station slot. Both the daily sweep
# (rich per-row log + office digest) and the office bulk-renew button use these;
# the frontend maps each to a localized label so the office sees exactly why a
# selected row did not renew.
SKIP_NOT_CONFIRMED = "not_confirmed"
SKIP_TRIAL = "trial"
SKIP_CANCELLED = "cancelled"
SKIP_MEMBER_CANCELLED = "member_cancelled"
SKIP_MEMBER_INACTIVE = "member_inactive"
SKIP_OPEN_ENDED = "open_ended"
SKIP_ALREADY_RENEWED = "already_renewed"
FAIL_NO_VARIATION = "no_variation"
FAIL_NO_PRICE = "no_price"
FAIL_DSD_COVERAGE = "dsd_coverage"
FAIL_END_BEFORE_START = "end_before_start"
FAIL_INVALID = "invalid"
STATION_FULL = "station_full"


def _renewal_business_errors() -> tuple[type[Exception], ...]:
    """The exception types a per-row renewal is EXPECTED to raise (no covering
    variation, the carried-over station-day not reaching the new term, the
    batch's common end before the row's new start, a validation failure, or the
    one-renewal-per-predecessor unique constraint losing a race). Callers catch
    exactly these and let everything else — lost DB connections, genuine bugs —
    propagate rather than masking an outage as N benign row failures."""
    from django.core.exceptions import ValidationError as DjangoValidationError
    from django.db import IntegrityError

    from apps.commissioning.errors import (
        RenewalChainNumberMissing,
        RenewalPriceUnavailable,
        RenewalVariationUnavailable,
        SubscriptionDeliveryStationDayOutOfRange,
        TimeBoundInvalidRange,
    )

    return (
        RenewalVariationUnavailable,
        RenewalPriceUnavailable,
        # Predecessor has no subscription_number to inherit (created bypassing
        # save()) — a data-repair case, counted per-row (FAIL_INVALID + warning)
        # so one broken chain doesn't abort the whole sweep/batch.
        RenewalChainNumberMissing,
        SubscriptionDeliveryStationDayOutOfRange,
        TimeBoundInvalidRange,
        DjangoValidationError,
        IntegrityError,
    )


def _classify_renewal_failure(exc: Exception) -> str:
    """Map an expected ``create_renewal_draft`` failure to a ``FAIL_*`` code."""
    from apps.commissioning.errors import (
        RenewalPriceUnavailable,
        RenewalVariationUnavailable,
        SubscriptionDeliveryStationDayOutOfRange,
        TimeBoundInvalidRange,
    )

    if isinstance(exc, RenewalVariationUnavailable):
        return FAIL_NO_VARIATION
    if isinstance(exc, RenewalPriceUnavailable):
        return FAIL_NO_PRICE
    if isinstance(exc, SubscriptionDeliveryStationDayOutOfRange):
        return FAIL_DSD_COVERAGE
    if isinstance(exc, TimeBoundInvalidRange):
        return FAIL_END_BEFORE_START
    return FAIL_INVALID


def _outcome_item(subscription: Subscription, reason: str) -> dict:
    """One outcome row for a subscription that was skipped / failed to renew.
    ``id`` + ``label`` + ``reason`` are the office-facing minimum (the bulk-renew
    endpoint serialises exactly those); the ``member_*`` fields enrich the daily
    sweep's office digest email (ignored by the endpoint serializer)."""
    member = subscription.member
    return {
        "id": str(subscription.pk),
        "label": subscription.renewal_display_id,
        "reason": reason,
        "member_id": str(member.id),
        "member_name": member.display_name,
        "member_number": member.member_number,
    }


def run_renewals(today: datetime.date, min_weeks_to_cancel: int) -> dict:
    """Walk every renewable subscription, creating its draft renewal in its own
    transaction. Successes land in the abos table as unconfirmed drafts (the
    office reviews + confirms them). A failure (no variation covering the new
    term, the carried-over station-day not reaching into it, …) creates no
    draft, so the source stays renewable and the next run retries.

    Returns ``{"created": int, "failed": [outcome items], "without_slot":
    [outcome items]}`` — the last lists created drafts whose station is full. Each
    item is ``{id, label, reason, member_*}`` — the caller (daily task) logs
    each row (member + reason, not just a pk) and emails the office a digest so
    the members who did NOT renew are visible, not buried in a counter. Only the
    expected business failures are caught; infra errors propagate (they must not
    be miscounted as row failures — see ``_renewal_business_errors``).

    Materialises the candidate set first so creating renewals (which populate
    the ``renewals`` reverse relation) can't disturb the iteration.
    """
    created = 0
    failed: list[dict] = []
    without_slot: list[dict] = []
    # Read the tenant settings ONCE for the whole sweep (same for every row).
    tenant_settings = _current_tenant_settings()
    candidates = find_renewable_subscriptions(today, min_weeks_to_cancel)
    for subscription in list(
        candidates.select_related("member", "share_type_variation")
    ):
        try:
            # Atomic per subscription: a failure rolls back its own writes,
            # leaving no partial renewal.
            has_slot = _renew_and_hold_slot(
                subscription, tenant_settings=tenant_settings
            )
            created += 1
            if not has_slot:
                without_slot.append(_outcome_item(subscription, STATION_FULL))
        except _renewal_business_errors() as exc:
            reason = _classify_renewal_failure(exc)
            item = _outcome_item(subscription, reason)
            failed.append(item)
            ops_log.warning(
                "renewal.failed subscription=%s member=%s label=%s reason=%s error=%s",
                item["id"],
                item["member_id"],
                item["label"],
                reason,
                exc,
            )
    return {"created": created, "failed": failed, "without_slot": without_slot}


def manual_renewal_skip_reason(subscription: Subscription) -> str | None:
    """Why this subscription can't be manually renewed (a reason code the
    frontend localizes), or ``None`` if it can.

    The office CAN renew any subscription that is confirmed, not a trial, not
    cancelled, whose member is not cancelled, that has an end date (an
    open-ended term never ends, so there is nothing to renew), and that has not
    already been renewed. These are the same exclusions as the daily sweep
    MINUS the deadline window and a declined renewal — the office picks the
    rows explicitly, so it may renew ahead of the deadline and after a renewal
    it deleted or rejected."""
    if not subscription.admin_confirmed:
        return SKIP_NOT_CONFIRMED
    if subscription.is_trial:
        return SKIP_TRIAL
    if subscription.cancelled_at is not None:
        return SKIP_CANCELLED
    if subscription.member.cancelled_at is not None:
        return SKIP_MEMBER_CANCELLED
    # Lock-step with ``find_renewable_subscriptions``: is_active=False currently
    # means GDPR-anonymised — never renewable.
    if not subscription.member.is_active:
        return SKIP_MEMBER_INACTIVE
    if subscription.valid_until is None:
        return SKIP_OPEN_ENDED
    # ``bulk_renew`` annotates ``_has_renewal`` so the whole batch resolves the
    # "already renewed" check in one query; a plain instance (single-row caller)
    # falls back to the per-row EXISTS.
    has_renewal = getattr(subscription, "_has_renewal", None)
    if has_renewal is None:
        has_renewal = subscription.renewals.filter(
            admin_rejected_at__isnull=True
        ).exists()
    if has_renewal:
        return SKIP_ALREADY_RENEWED
    return None


def bulk_renew(
    subscription_ids: list[str],
    new_valid_until: datetime.date | None = None,
) -> dict:
    """Renew the given subscriptions on demand (office bulk-renew button) with the
    same per-subscription logic + unconfirmed-draft output as the daily sweep.

    ``new_valid_until`` (from the modal) sets one common end date for every
    renewal in the batch; when omitted each renewal ends by the farm's end rule
    (season end or one year), and only without a rule keeps its predecessor's
    term length. A row whose predecessor ends on/after that date can't renew to
    it (``valid_until`` must exceed ``valid_from``) and is reported as failed.

    Returns ``{"created": int, "skipped": [...], "failed": [...],
    "without_slot": [...]}`` — the last lists created drafts whose station is
    full. Each item is ``{"id", "label", "reason", ...}`` — so the office
    sees exactly which selected subscriptions did NOT renew and why. Ineligible
    rows are skipped (with a reason); an eligible row whose draft can't be
    created (no covering variation, no price for the new term, station-day
    doesn't reach the new term, a key
    collision) is captured as failed (with a reason). Neither aborts the batch
    (each renewal is its own ``@transaction.atomic``). Genuine infrastructure
    errors (lost DB connection, programming bugs) are NOT swallowed — they
    propagate (see ``_renewal_business_errors``)."""
    created = 0
    skipped: list[dict] = []
    failed: list[dict] = []
    without_slot: list[dict] = []
    # Read the tenant settings ONCE for the whole batch (same for every row).
    tenant_settings = _current_tenant_settings()
    subscriptions = (
        Subscription.objects.filter(pk__in=list(subscription_ids))
        .select_related("member", "share_type_variation")
        .annotate(
            _has_renewal=Exists(
                Subscription.objects.filter(
                    previous_subscription=OuterRef("pk"),
                    admin_rejected_at__isnull=True,
                )
            )
        )
    )
    for subscription in subscriptions:
        reason = manual_renewal_skip_reason(subscription)
        if reason is not None:
            skipped.append(_outcome_item(subscription, reason))
            continue
        try:
            has_slot = _renew_and_hold_slot(
                subscription, new_valid_until, tenant_settings=tenant_settings
            )
            created += 1
            if not has_slot:
                without_slot.append(_outcome_item(subscription, STATION_FULL))
        except _renewal_business_errors() as exc:
            reason = _classify_renewal_failure(exc)
            if reason == FAIL_INVALID:
                ops_log.warning(
                    "renewal.bulk_invalid subscription=%s error=%s",
                    subscription.pk,
                    exc,
                )
            failed.append(_outcome_item(subscription, reason))
    return {
        "created": created,
        "skipped": skipped,
        "failed": failed,
        "without_slot": without_slot,
    }
