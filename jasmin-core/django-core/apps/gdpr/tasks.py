"""Huey periodic tasks for the GDPR app.

Three tasks live here:

  * ``anonymise_long_cancelled_members`` — enforces the 10-year retention
    clock that the published retention policy advertises. Without this
    task, ``Member.objects.filter(cancelled_effective_at__lt=ten_years_ago)``
    would find PII the policy claims is erased. It erases rejected applicants
    and trial members who never joined after months, and the resellers past
    their own retention the same way, and deletes the files an earlier
    erasure had to keep until their own retention window closed.

  * ``alert_on_mass_deletes`` — detects mass-deletion bursts on
    PII / legally-relevant tables. The brute-force alert in
    ``apps/accounts/tasks.py`` covers external attacker; this one
    covers internal attacker (compromised office account, rogue
    employee, misconfigured automation).

  * ``alert_on_deletion_endpoint_bursts`` — detects abuse of the
    public-facing GDPR deletion endpoints (lodge + confirm). Per-user
    throttles (5/h on lodge, 10/min on confirm) catch single-account
    abuse. This task catches the cross-account pattern: one IP
    spreading deletion requests across many compromised accounts, OR
    one IP confirming many phished/intercepted tokens. SAR-export
    burst alerting is intentionally NOT included — see the docstring
    on that task for the rationale.

Together with ``alert_on_axes_bursts`` in apps/accounts/tasks.py,
the three "alert_on_*" tasks answer the canonical anomaly classes
an auditor checks under Art. 5(2) accountability + Art. 32 security
of processing: credential stuffing, insider data destruction, and
abuse of public-facing data-subject endpoints.

Bootstrap reminder: nothing in this file runs until the ``HUEY``
config block in ``config/settings.py`` is uncommented and a worker
process starts. Decorators register tasks at import time but the
scheduler needs to be alive to fire them.
"""

from __future__ import annotations

import datetime
import logging
from collections import Counter
from collections.abc import Callable

from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone
from huey import crontab
from huey.contrib.djhuey import db_periodic_task

from apps.commissioning.models import (
    DeliveryNoteReseller,
    InvoiceReseller,
    Member,
    Order,
    OrganicCertificate,
    Purchase,
    Reseller,
)
from apps.commissioning.services.member_cancellation import lock_open_subscriptions
from apps.commissioning.services.onboarding_policy import onboarding_mode_enabled
from apps.gdpr.errors import RetentionPeriodActive
from apps.gdpr.services import GDPRService, deletion_request_upkeep
from apps.gdpr.services.lapsed_applicants import lapsed_applicants
from apps.gdpr.services.subjects import (
    ErasureSubject,
    anonymized_member_q,
    anonymized_reseller_q,
)
from apps.shared.ops_alerts import alert_operator, first_alert_in_window
from apps.shared.retention import EX_MEMBER_RETENTION_YEARS, RESELLER_RETENTION_YEARS
from apps.shared.tenants.sweep import for_each_tenant

log = logging.getLogger("gdpr")
ops_log = logging.getLogger("tasks")

# A reseller the farm buys from today. An erasure switches both roles off, so an
# anonymised row matching this was put back into use, and its data is new.
ACTIVE_SUPPLIER = Q(is_seller=True, is_active_seller=True) | Q(
    is_supplier=True, is_active_supplier=True
)


def _retention_cutoff(today: datetime.date | None = None) -> datetime.date:
    """The latest ``cancelled_effective_at`` value that's STILL within
    the retention window. Members whose date is ``<=`` this are
    candidates for anonymisation."""
    return (today or timezone.localdate()) - relativedelta(
        years=EX_MEMBER_RETENTION_YEARS
    )


def _candidates_for_anonymisation(cutoff: datetime.date):
    """Members past the retention window who haven't been anonymised yet,
    with a login or without one — the office's paper members and the
    historical ex-members an onboarding import brings in have none.

    Idempotency key: the anonymisation tombstone on the member row
    (``anonymized_member_q``), which every erasure writes. We must NOT key on
    ``user.is_active`` — ordinary office deactivation
    (``account_status="inactive"``) also clears it, so a
    cancelled-then-deactivated ex-member would be skipped FOREVER and their PII
    retained past the statutory window. Re-running the erasure on a stale row
    is safe (it re-checks retention blocks + scrubs in place), so erring toward
    inclusion is correct.
    """
    return (
        Member.objects.filter(
            cancelled_effective_at__lte=cutoff,
            cancelled_effective_at__isnull=False,
        )
        .exclude(anonymized_member_q())
        .select_related("user")
        .order_by("cancelled_effective_at")
    )


def _reseller_retention_cutoff(today: datetime.date | None = None) -> datetime.date:
    """The latest day a reseller's last activity may fall on and be past the
    retention period, which runs from the end of that day's calendar year."""
    year = (today or timezone.localdate()).year - RESELLER_RETENTION_YEARS - 1
    return datetime.date(year, 12, 31)


def _resellers_past_retention(cutoff: datetime.date) -> QuerySet[Reseller]:
    """Resellers not yet anonymised whose orders, delivery notes and invoices
    all lie on or before ``cutoff``: the newest of them is the last activity.

    A reseller with none of the three (one only supplying, or never used) has
    no last activity and stays. So does one that still supplies the farm: an
    active seller or supplier, or one the farm bought from after the cutoff's
    year. An order and a purchase count by their year, a document without a
    date as recent.
    """
    orders = Order.objects.filter(reseller=OuterRef("pk"))
    notes = DeliveryNoteReseller.objects.filter(order__reseller=OuterRef("pk"))
    invoices = InvoiceReseller.objects.filter(reseller=OuterRef("pk"))
    recent_purchases = Purchase.objects.filter(
        seller=OuterRef("pk"), year__gt=cutoff.year
    )
    recent = Q(date__isnull=True) | Q(date__gt=cutoff)
    still_supplying = ACTIVE_SUPPLIER | Exists(recent_purchases)
    return (
        Reseller.objects.filter(Exists(orders) | Exists(notes) | Exists(invoices))
        .exclude(Exists(orders.filter(year__gt=cutoff.year)))
        .exclude(Exists(notes.filter(recent)))
        .exclude(Exists(invoices.filter(recent)))
        .exclude(still_supplying)
        .exclude(anonymized_reseller_q())
        .select_related("linked_user", "contact")
        .order_by("pk")
    )


@db_periodic_task(crontab(hour="3", minute="0"), retries=2, retry_delay=600)
def anonymise_long_cancelled_members() -> dict[str, int]:
    """Anonymise ex-members past the 10-year retention window.

    Runs daily at 03:00 (after the prod backup window, before business
    hours so the WARNING/INFO log noise doesn't get lost in the day's
    traffic).

    Per-tenant try/except: a single tenant's failure must not stop the
    rest. Within a tenant, each member's anonymisation runs in its own
    ``@transaction.atomic`` block via
    ``GDPRService.anonymize_subject`` — one failed member doesn't roll
    back the others. Then the files earlier erasures kept inside their
    retention window are deleted once they are past it
    (``_purge_files_kept_by_erasure``).

    Log channels per member:

      * ``gdpr.ex_member_anonymised`` (INFO) — happy path; goes into
        the GDPR audit log for regulator-facing accountability.
      * ``gdpr.ex_member_login_kept`` (INFO) — follows it when the member's
        login holds a staff or customer role. The login stays, released from
        the member and without the member role
        (``ErasureSubject.of_ex_member``).
      * ``gdpr.ex_member_blocked`` (WARNING) — retention block fired
        although the retention is over. Usually means open CoopShares, open
        invoices, or active subscriptions that should have been
        closed at member exit. Office needs to clean those up; the
        member will keep showing up here until they do. The operator gets
        an email per tenant with blocked members, at most once a week.
      * ``gdpr.ex_member_anonymisation_failed`` (ERROR, with traceback) — the
        erasure raised. The operator gets an email per tenant listing those
        members, at most once a day; the sweep tries them again every night.

    Rejected applicants and trial members who never joined go the same way
    (:func:`lapsed_applicants`), under the same events and counted with the
    ex-members, except in onboarding mode: the office is then still entering
    old records, and a trial from years ago may be about to get its shares.

    Resellers go the same way once their last order, delivery note or invoice
    is past their retention (``_resellers_past_retention``), logged as
    ``gdpr.reseller_anonymised`` / ``_login_kept`` / ``_blocked`` /
    ``_anonymisation_failed``, with one operator email per tenant for the
    failed and the blocked ones.

    A tenant whose sweep raises outside a single record's erasure or file
    purge is not counted as scanned, and ``for_each_tenant`` emails the
    operator about it.
    """
    cutoff = _retention_cutoff()
    reseller_cutoff = _reseller_retention_cutoff()
    log.info(
        "gdpr.retention_sweep_start cutoff=%s retention_years=%s reseller_cutoff=%s",
        cutoff.isoformat(),
        EX_MEMBER_RETENTION_YEARS,
        reseller_cutoff.isoformat(),
    )

    counters = {
        "anonymised": 0,
        "blocked": 0,
        "failed": 0,
        "resellers_anonymised": 0,
        "resellers_blocked": 0,
        "resellers_failed": 0,
        "files_purged_for": 0,
        "tenants_scanned": 0,
        "tenants_failed": 0,
    }

    def sweep(tenant) -> None:
        failed_member_ids: list[str] = []
        anonymised, blocked = _run_for_current_schema(
            cutoff, failed_member_ids=failed_member_ids
        )
        counters["anonymised"] += anonymised
        counters["blocked"] += blocked
        counters["failed"] += len(failed_member_ids)
        # The alerts go out before the file purge, so a purge that raises
        # can't swallow them.
        if failed_member_ids:
            alert_operator(
                f"{tenant.name}: {len(failed_member_ids)} ex-member erasure(s) failed",
                f"Tenant '{tenant.name}' (schema {tenant.schema_name}): the "
                "erasure of these ex-members, applicants or trial members past "
                f"their retention raised an error: {', '.join(failed_member_ids)}. "
                "The huey container's log (docker compose logs huey) holds each "
                "traceback as gdpr.ex_member_anonymisation_failed; the sweep tries "
                "them again every night.",
                throttle_key=f"gdpr.ex_member_failed:{tenant.schema_name}",
                throttle_seconds=20 * 3600,
            )
        if blocked:
            alert_operator(
                f"{tenant.name}: {blocked} ex-member erasure(s) blocked",
                f"Tenant '{tenant.name}' (schema {tenant.schema_name}) has "
                f"{blocked} ex-member(s), applicant(s) or trial member(s) past their "
                "retention whose erasure is blocked by open records (coop shares, "
                "invoices, subscriptions or charges). The office has to close "
                "them; the backend log lists each as gdpr.ex_member_blocked.",
                throttle_key=f"gdpr.ex_member_blocked:{tenant.schema_name}",
                throttle_seconds=7 * 24 * 3600,
            )
        deletion_request_upkeep.alert_on_waiting_deletion_requests(tenant)
        _sweep_resellers(tenant, reseller_cutoff, counters)
        counters["files_purged_for"] += _purge_files_kept_by_erasure(tenant, cutoff)
        _clear_control_numbers_of_erased_resellers()
        _clear_document_notes_of_erased_resellers()
        counters["tenants_scanned"] += 1

    # ``include_inactive=True``: a legal retention obligation persists on a
    # frozen (is_active=False) tenant, so the erasure SLA must keep running
    # there. Per-tenant failures are isolated and logged (to the gdpr log)
    # so one bad schema never aborts the sweep.
    counters["tenants_failed"] = for_each_tenant(
        sweep, label="gdpr.retention_sweep", logger=log, include_inactive=True
    )

    log.info(
        "gdpr.retention_sweep_done anonymised=%s blocked=%s failed=%s "
        "resellers_anonymised=%s resellers_blocked=%s resellers_failed=%s "
        "files_purged_for=%s tenants_scanned=%s tenants_failed=%s",
        counters["anonymised"],
        counters["blocked"],
        counters["failed"],
        counters["resellers_anonymised"],
        counters["resellers_blocked"],
        counters["resellers_failed"],
        counters["files_purged_for"],
        counters["tenants_scanned"],
        counters["tenants_failed"],
    )
    return dict(counters)


def _run_for_current_schema(
    cutoff: datetime.date, *, failed_member_ids: list[str] | None = None
) -> tuple[int, int]:
    """Process candidates under the currently-active tenant schema.

    Split out from ``anonymise_long_cancelled_members`` so tests can
    drive it directly without re-entering ``schema_context``. A member whose
    erasure raises is logged and, when ``failed_member_ids`` is given, added
    to it.

    Returns ``(anonymised_count, blocked_count)``.
    """
    anonymised = 0
    blocked = 0

    today = timezone.localdate()

    due = _candidates_for_anonymisation(cutoff)
    to_erase = [(member, due) for member in due]
    if not onboarding_mode_enabled():
        due = lapsed_applicants(today).exclude(cancelled_effective_at__lte=cutoff)
        to_erase += [(member, due) for member in due]

    for member, still_due in to_erase:
        days_since = (
            (today - member.cancelled_effective_at).days
            if member.cancelled_effective_at
            else None
        )
        # One transaction per member: a failure rolls back that member's scrub
        # and doesn't poison the rest of the run.
        try:
            subject = _erase_if_still_due(member, still_due)
        except RetentionPeriodActive as exc:
            reasons = exc.details.get("reasons", [])
            log.warning(
                "gdpr.ex_member_blocked member_id=%s days_since_cancellation=%s "
                "reasons=%s",
                member.pk,
                days_since,
                "|".join(reasons) or "unknown",
            )
            blocked += 1
        except Exception:
            log.exception(
                "gdpr.ex_member_anonymisation_failed member_id=%s",
                member.pk,
            )
            if failed_member_ids is not None:
                failed_member_ids.append(member.pk)
        else:
            if subject is None:
                continue
            log.info(
                "gdpr.ex_member_anonymised member_id=%s days_since_cancellation=%s",
                member.pk,
                days_since,
            )
            if subject.user is None and member.user_id is not None:
                log.info(
                    "gdpr.ex_member_login_kept member_id=%s user_id=%s",
                    member.pk,
                    member.user_id,
                )
            anonymised += 1

    return anonymised, blocked


@transaction.atomic
def _erase_if_still_due(
    member: Member, still_due: QuerySet[Member]
) -> ErasureSubject | None:
    """Erase ``member`` and return the erased subject, or None when the office
    has changed the record since it was picked (an application re-opened, say).

    Asked again under the locks the erasure takes itself, in its order.
    """
    lock_open_subscriptions(member.pk)
    member = Member.objects.select_for_update().get(pk=member.pk)
    if not still_due.filter(pk=member.pk).exists():
        return None
    subject = ErasureSubject.of_ex_member(member)
    GDPRService.anonymize_subject(subject)
    return subject


def _sweep_resellers(tenant, cutoff: datetime.date, counters: dict[str, int]) -> None:
    """The reseller half of a tenant's retention sweep, with an operator email
    when an erasure failed, and a weekly one while invoices still owed block
    some."""
    failed_reseller_ids: list[str] = []
    anonymised, blocked = _run_resellers_for_current_schema(
        cutoff, failed_reseller_ids=failed_reseller_ids
    )
    counters["resellers_anonymised"] += anonymised
    counters["resellers_blocked"] += blocked
    counters["resellers_failed"] += len(failed_reseller_ids)
    if failed_reseller_ids:
        alert_operator(
            f"{tenant.name}: {len(failed_reseller_ids)} reseller erasure(s) failed",
            f"Tenant '{tenant.name}' (schema {tenant.schema_name}): the erasure "
            f"of these resellers past the {RESELLER_RETENTION_YEARS}-year "
            f"retention raised an error: {', '.join(failed_reseller_ids)}. The "
            "huey container's log (docker compose logs huey) holds each "
            "traceback as gdpr.reseller_anonymisation_failed; the sweep tries "
            "them again every night.",
            throttle_key=f"gdpr.reseller_failed:{tenant.schema_name}",
            throttle_seconds=20 * 3600,
        )
    if blocked:
        alert_operator(
            f"{tenant.name}: {blocked} reseller erasure(s) blocked",
            f"Tenant '{tenant.name}' (schema {tenant.schema_name}) has {blocked} "
            f"reseller(s) past the {RESELLER_RETENTION_YEARS}-year retention who "
            "still owe an invoice. The office has to settle or close it; the "
            "huey container's log lists each as gdpr.reseller_blocked.",
            throttle_key=f"gdpr.reseller_blocked:{tenant.schema_name}",
            throttle_seconds=7 * 24 * 3600,
        )


def _run_resellers_for_current_schema(
    cutoff: datetime.date, *, failed_reseller_ids: list[str] | None = None
) -> tuple[int, int]:
    """Erase the resellers past the retention period under the active schema,
    each in its own transaction, as :func:`_run_for_current_schema` erases the
    members. Returns ``(anonymised_count, blocked_count)``."""
    anonymised = 0
    blocked = 0
    for reseller in _resellers_past_retention(cutoff).iterator():
        try:
            subject = ErasureSubject.of_ex_reseller(reseller)
            GDPRService.anonymize_subject(subject)
        except RetentionPeriodActive as exc:
            log.warning(
                "gdpr.reseller_blocked reseller_id=%s reasons=%s",
                reseller.pk,
                "|".join(exc.details.get("reasons", [])) or "unknown",
            )
            blocked += 1
        except Exception:
            log.exception(
                "gdpr.reseller_anonymisation_failed reseller_id=%s", reseller.pk
            )
            if failed_reseller_ids is not None:
                failed_reseller_ids.append(reseller.pk)
        else:
            log.info("gdpr.reseller_anonymised reseller_id=%s", reseller.pk)
            if subject.user is None and reseller.linked_user_id is not None:
                log.info(
                    "gdpr.reseller_login_kept reseller_id=%s user_id=%s",
                    reseller.pk,
                    reseller.linked_user_id,
                )
            anonymised += 1
    return anonymised, blocked


def _purge_files_kept_by_erasure(tenant, cutoff: datetime.date) -> int:
    """Delete the files an erasure kept because they were still inside their
    retention window, now that they are past it: the SEPA export files of
    anonymised members' billing runs, and anonymised resellers' invoice and
    delivery-note PDFs and ZUGFeRD XML. They embed the name (and the IBAN or
    the postal address) in clear text. Anonymised resellers' organic
    certificates go the same way, ten years after the end of the year of the
    last purchase from them.

    The erasure's own purge helpers do the deleting, with their retention
    gate; this only finds the subjects that still have such a file or
    certificate. Returns how many subjects it purged them for. A failure is
    logged per subject and doesn't stop the others; the operator gets one email
    listing them, at most once a day.
    """
    from apps.payments.models import BillingRun

    no_file = Q(sepa_xml_export="") | Q(sepa_xml_export__isnull=True)
    runs_past_retention = BillingRun.objects.filter(
        created_at__date__lte=cutoff
    ).exclude(no_file)
    members = Member.objects.filter(
        anonymized_member_q(), pk__in=runs_past_retention.values("charges__member")
    )

    dated_past_retention = Q(date__isnull=True) | Q(date__lte=cutoff)
    reseller_ids = set(
        InvoiceReseller.objects.filter(dated_past_retention)
        .exclude(
            (Q(file="") | Q(file__isnull=True))
            & (Q(xml_file="") | Q(xml_file__isnull=True))
        )
        .values_list("reseller_id", flat=True)
    ) | set(
        DeliveryNoteReseller.objects.filter(dated_past_retention)
        .exclude(Q(file="") | Q(file__isnull=True))
        .values_list("order__reseller_id", flat=True)
    )
    resellers = Reseller.objects.filter(anonymized_reseller_q(), pk__in=reseller_ids)
    recent_purchases = Purchase.objects.filter(
        seller=OuterRef("pk"), year__gt=_reseller_retention_cutoff().year
    )
    certificate_holders = Reseller.objects.filter(
        anonymized_reseller_q(),
        pk__in=OrganicCertificate.objects.values("reseller"),
    ).exclude(ACTIVE_SUPPLIER | Exists(recent_purchases))

    failed: list[str] = []
    purged_for = (
        _purge_files_of(
            "member", members, GDPRService._purge_member_sepa_exports, failed
        )
        + _purge_files_of(
            "reseller", resellers, GDPRService._purge_reseller_documents, failed
        )
        + _purge_files_of(
            "reseller",
            certificate_holders,
            GDPRService._delete_organic_certificates,
            failed,
        )
    )
    if failed:
        alert_operator(
            f"{tenant.name}: files of {len(failed)} erased record(s) not deleted",
            f"Tenant '{tenant.name}' (schema {tenant.schema_name}): deleting the "
            "files or certificates of these erased people past their retention "
            f"raised an error: {', '.join(failed)}. The huey container's log "
            "(docker compose logs huey) holds each traceback as "
            "gdpr.retained_files_purge_failed; the sweep tries them again every "
            "night.",
            throttle_key=f"gdpr.retained_files_failed:{tenant.schema_name}",
            throttle_seconds=20 * 3600,
        )
    return purged_for


def _clear_control_numbers_of_erased_resellers() -> None:
    """Clear the organic control number on anonymised resellers that still
    carry one: an erasure by a release that didn't clear it leaves it behind,
    and the public organic registers name the business behind it."""
    cleared = (
        Reseller.objects.filter(
            anonymized_reseller_q(), organic_control_number__isnull=False
        )
        .exclude(ACTIVE_SUPPLIER)
        .update(organic_control_number=None)
    )
    if cleared:
        log.info("gdpr.control_numbers_cleared count=%s", cleared)


def _clear_document_notes_of_erased_resellers() -> None:
    """Clear the notes on the documents of anonymised resellers: an erasure by
    a release that didn't clear them leaves them behind. A row that is a
    customer again was put back into use, and its notes are new."""
    erased = Reseller.objects.filter(anonymized_reseller_q(), is_active_reseller=False)
    cleared = GDPRService.clear_reseller_document_notes(erased)
    if cleared:
        log.info("gdpr.reseller_document_notes_cleared count=%s", cleared)


def _purge_files_of[SubjectT: (Member, Reseller)](
    subject_kind: str,
    subjects: QuerySet[SubjectT],
    purge: Callable[[SubjectT], None],
    failed: list[str],
) -> int:
    """Run ``purge`` on each of ``subjects``, logging each outcome and adding
    those it raised for to ``failed``; returns how many succeeded."""
    purged_for = 0
    for subject in subjects.iterator():
        try:
            purge(subject)
        except Exception:
            log.exception(
                "gdpr.retained_files_purge_failed %s_id=%s", subject_kind, subject.pk
            )
            failed.append(f"{subject_kind} {subject.pk}")
        else:
            log.info("gdpr.retained_files_purged %s_id=%s", subject_kind, subject.pk)
            purged_for += 1
    return purged_for


# ---------------------------------------------------------------
# Mass-delete anomaly alerting
# ---------------------------------------------------------------

# PII / legally-relevant tables. A mass-delete on these is a security
# event regardless of who performed it. Operational tables that the
# office routinely bulk-deletes during housekeeping (ShareDelivery,
# PaymentCycle, Order/OrderContent, …) are deliberately NOT in this
# set — counting them would drown the signal in noise. Finalized
# invoices / delivery notes / orders are FinalizedProtectedMixin-
# guarded at the ORM layer so bulk deletion fails before it can show
# up here at all.
# ContentType stores ``model`` as the lowercased class name, so we
# match in lowercase. Display names (human-readable, CamelCase) live
# alongside for the log/email payloads.
_SENSITIVE_MODELS_DISPLAY: dict[str, str] = {
    "commissioning.member": "commissioning.Member",
    "commissioning.coopshare": "commissioning.CoopShare",
    "commissioning.subscription": "commissioning.Subscription",
    "commissioning.consentdocument": "commissioning.ConsentDocument",
    "commissioning.consentrecord": "commissioning.ConsentRecord",
    # B2B personal data of sole traders — auditlog-registered PII carriers with
    # their own classification + anonymization; a bulk delete of these must trip
    # the same insider-destruction alert as Member.
    "commissioning.reseller": "commissioning.Reseller",
    "commissioning.contactentity": "commissioning.ContactEntity",
    "payments.billingprofile": "payments.BillingProfile",
}
SENSITIVE_DELETION_MODELS = frozenset(_SENSITIVE_MODELS_DISPLAY.values())


def mass_delete_threshold() -> int:
    """Sensitive deletes by one actor in the window that make a burst.

    Aligned with ``AXES_FAILURE_LIMIT`` so a single number describes "what's
    a burst" platform-wide. Bumpable via ``settings.MASS_DELETE_THRESHOLD``
    for tenants that legitimately have higher delete volume on the sensitive
    set (e.g. a yearly membership-cleanup batch).
    """
    return getattr(
        settings,
        "MASS_DELETE_THRESHOLD",
        getattr(settings, "AXES_FAILURE_LIMIT", 5),
    )


MASS_DELETE_WINDOW = datetime.timedelta(hours=1)


def _burst_key(signal: str, tenant_schema: str, source: str) -> str:
    """The alert window of a burst; ``source`` is its actor or IP address."""
    return f"{signal}:{tenant_schema}:{source}"


@db_periodic_task(crontab(minute="*/15"), retries=2, retry_delay=300)
def alert_on_mass_deletes() -> dict[str, int]:
    """Surface mass-deletion bursts on PII / legally-relevant tables.

    Walks each tenant's ``auditlog.LogEntry`` table for DELETE actions
    in the last hour, restricts to ``SENSITIVE_DELETION_MODELS``,
    groups by actor, and alerts on any actor that hits the threshold.
    The signal is a structured ``audit.mass_delete`` warning on the
    ``gdpr`` logger plus an ops email via ``ADMINS``.

    Per-tenant try/except: one tenant's failure must not block
    cross-tenant aggregation. Missing data is better than no alert
    for any tenant.

    Anonymous deletes (``actor_id IS NULL``) are skipped — the
    retention sweep above and various migration / management
    commands produce them, and counting them would generate
    constant false positives. ``LogEntry`` rows are still written
    so forensic traceability is preserved; only the alerting layer
    skips them.
    """
    # Resolve the auditlog model lazily — keeps the module importable
    # even if auditlog isn't fully initialised at decorator-time.
    from auditlog.models import LogEntry

    cutoff = timezone.now() - MASS_DELETE_WINDOW
    # (tenant_schema, actor_id) → Counter of "app.Model" → count.
    by_actor: dict[tuple[str, str], Counter[str]] = {}
    counters = {"tenants_scanned": 0}

    def collect(tenant) -> None:
        rows = (
            LogEntry.objects.filter(
                action=LogEntry.Action.DELETE,
                timestamp__gte=cutoff,
                actor_id__isnull=False,
            )
            .select_related("content_type")
            .values_list(
                "actor_id",
                "content_type__app_label",
                "content_type__model",
            )
            .iterator()
        )
        for actor_id, app_label, model_name in rows:
            lookup_key = f"{app_label}.{model_name}"
            display = _SENSITIVE_MODELS_DISPLAY.get(lookup_key)
            if display is None:
                continue
            key = (tenant.schema_name, str(actor_id))
            by_actor.setdefault(key, Counter())[display] += 1
        counters["tenants_scanned"] += 1

    # ``include_inactive=True``: insider data destruction is exactly what a
    # frozen (offboarding / disputed / breached) tenant is at risk of, so the
    # forensic scan must keep watching it. Per-tenant failures are isolated
    # (missing data for one tenant beats no alert for any) and logged to the
    # gdpr log.
    for_each_tenant(
        collect, label="audit.mass_delete", logger=log, include_inactive=True
    )

    threshold = mass_delete_threshold()
    # One alert per actor per window, as the burst stays inside the rolling
    # window for up to an hour of 15-minute runs.
    fresh_bursts: list[tuple[tuple[str, str], Counter[str], int]] = []
    for (tenant_schema, actor_id), counter in by_actor.items():
        total = sum(counter.values())
        if total >= threshold and first_alert_in_window(
            _burst_key("audit.mass_delete", tenant_schema, actor_id),
            int(MASS_DELETE_WINDOW.total_seconds()),
        ):
            fresh_bursts.append(((tenant_schema, actor_id), counter, total))

    for (tenant_schema, actor_id), counter, total in fresh_bursts:
        models_breakdown = ",".join(
            f"{label}:{count}" for label, count in counter.most_common()
        )
        log.warning(
            "audit.mass_delete tenant=%s actor=%s count=%s models=%s "
            "window_hours=%s threshold=%s",
            tenant_schema,
            actor_id,
            total,
            models_breakdown,
            int(MASS_DELETE_WINDOW.total_seconds() // 3600),
            threshold,
        )

    if fresh_bursts:
        _send_mass_delete_ops_alert(fresh_bursts, threshold)

    return {
        "tenants_scanned": counters["tenants_scanned"],
        "actors_with_sensitive_deletes": len(by_actor),
        "fresh_alerts": len(fresh_bursts),
    }


def _sql_identifier(name: str) -> str:
    """``name`` as a quoted Postgres identifier."""
    return '"' + name.replace('"', '""') + '"'


def _sql_literal(value: str) -> str:
    """``value`` as a Postgres string literal."""
    return "'" + value.replace("'", "''") + "'"


def _send_mass_delete_ops_alert(
    bursts: list[tuple[tuple[str, str], Counter[str], int]],
    threshold: int,
) -> None:
    """Email ``settings.ADMINS`` about the bursts.

    The email is short on purpose and names nobody: each burst comes with the
    query that lists its deletions in the tenant schema's audit log (Django
    admin isn't installed, so there is no admin page). The
    schema and the actor come from rows the app writes, so the query quotes
    them, and the operator runs it as the app's database role.
    """
    from auditlog.models import LogEntry

    window_hours = int(MASS_DELETE_WINDOW.total_seconds() // 3600)
    lines = ["The following mass-delete bursts crossed the threshold:", ""]
    for (tenant_schema, actor_id), counter, total in bursts:
        models_breakdown = ", ".join(
            f"{label} ×{count}" for label, count in counter.most_common()
        )
        lines.append(
            f"  tenant={tenant_schema} actor={actor_id} count={total} "
            f"({models_breakdown})"
        )
        # Text for the operator to run by hand, never executed here.
        lines.append(
            "    SELECT timestamp, content_type_id, object_pk, object_repr "  # noqa: S608
            f"FROM {_sql_identifier(tenant_schema)}.auditlog_logentry "
            f"WHERE actor_id = {_sql_literal(str(actor_id))} "
            f"AND action = {LogEntry.Action.DELETE} "
            f"AND timestamp >= now() - interval '{window_hours} hours' "
            "ORDER BY timestamp;"
        )
    lines.extend(
        [
            "",
            f"Window: last {window_hours}h",
            f"Threshold: {threshold}",
            "",
            "Triage: run each burst's query in psql as the app's own database "
            "role, not the superuser: docker compose exec postgres sh -c "
            '\'psql -U "${APP_DB_USER:-$POSTGRES_USER}" -d "$POSTGRES_DB"\'',
        ]
    )
    alert_operator(
        subject=f"mass-delete burst ({len(bursts)} actor(s))",
        message="\n".join(lines),
        claimed_keys=[
            _burst_key("audit.mass_delete", *who) for who, _counter, _total in bursts
        ],
    )


# ---------------------------------------------------------------
# Deletion-endpoint burst alerting (lodge + confirm)
# ---------------------------------------------------------------


# Deletion-request lodges from one IP in the window that make a burst. The
# per-user throttle (5/h, ``gdpr_request_deletion``) catches single-user abuse;
# this catches cross-user / cross-tenant patterns from one IP. 5 lodges in an
# hour from one IP across multiple user accounts is wildly above legitimate use
# (a normal user lodges zero or one deletion in their entire membership
# lifetime).
DELETION_LODGE_BURST_THRESHOLD = 5

# Email-confirm clicks from one IP in the window that make a burst. The per-IP
# rate limit on the confirm endpoint is 10/min (``gdpr_confirm_deletion``). A
# legitimate user clicks the confirm link ONCE per deletion request, so 3+
# confirms from one IP in an hour means the IP is acting on multiple unrelated
# tokens — phishing harvest, intercepted emails, or a compromised inbox. Lower
# than the lodge threshold because the baseline of legitimate cross-account
# confirms from one IP is essentially zero.
DELETION_CONFIRM_BURST_THRESHOLD = 3

DELETION_BURST_WINDOW = datetime.timedelta(hours=1)


@db_periodic_task(crontab(minute="*/15"), retries=2, retry_delay=300)
def alert_on_deletion_endpoint_bursts() -> dict[str, int]:
    """Surface abuse of the public-facing GDPR deletion endpoints.

    Two signals, both walked per-tenant:

      * **Lodge burst** — ``DeletionRequest`` rows created in the last
        hour, grouped by ``requested_ip``. Alerts when one IP exceeds
        ``DELETION_LODGE_BURST_THRESHOLD`` across users. ``requested_ip``
        is captured by the view at request time; rows without it are
        skipped.
      * **Confirm spray** — same model, grouped by
        ``email_confirmed_ip``. Alerts when one IP exceeds
        ``DELETION_CONFIRM_BURST_THRESHOLD`` confirmations in an hour.
        Each token confirms exactly once and is bound to one user, so
        cross-user confirms from one IP are a token-spray fingerprint.

    Per-tenant try/except: one tenant's failure must not block
    cross-tenant aggregation. Anonymous (NULL) IPs are skipped on
    both sides — they'd false-positive on legacy rows and on requests
    behind a reverse proxy that wasn't trust-forwarded properly.

    **SAR exports are deliberately NOT included.** The SAR view
    (apps/gdpr/views.py, ``gdpr_my_data_view``) is authenticated +
    rate-limited at 2/h per user via the ``gdpr_sar_export`` throttle
    scope. Cross-user abuse from one IP would require multiple
    compromised credentials, which has its own control via
    ``alert_on_axes_bursts``. Adding a SAR-access model + view rewire
    for a marginal threat-coverage improvement isn't deploy-blocking.
    """
    from apps.gdpr.models import DeletionRequest

    cutoff = timezone.now() - DELETION_BURST_WINDOW
    # (tenant_schema, ip) → count for each signal type.
    lodge_by_ip: dict[tuple[str, str], int] = {}
    confirm_by_ip: dict[tuple[str, str], int] = {}
    counters = {"tenants_scanned": 0}

    def collect(tenant) -> None:
        lodge_rows = (
            DeletionRequest.objects.filter(
                requested_at__gte=cutoff,
                requested_ip__isnull=False,
            )
            .values_list("requested_ip", flat=True)
            .iterator()
        )
        for ip in lodge_rows:
            lodge_by_ip.setdefault((tenant.schema_name, str(ip)), 0)
            lodge_by_ip[(tenant.schema_name, str(ip))] += 1

        confirm_rows = (
            DeletionRequest.objects.filter(
                email_confirmed_at__gte=cutoff,
                email_confirmed_ip__isnull=False,
            )
            .values_list("email_confirmed_ip", flat=True)
            .iterator()
        )
        for ip in confirm_rows:
            confirm_by_ip.setdefault((tenant.schema_name, str(ip)), 0)
            confirm_by_ip[(tenant.schema_name, str(ip))] += 1
        counters["tenants_scanned"] += 1

    # ``include_inactive=True``: abuse of the public deletion endpoints stays a
    # concern on a frozen tenant, so keep scanning every non-public tenant.
    # Per-tenant failures are isolated and logged to the gdpr log so one
    # tenant never blocks cross-tenant aggregation.
    for_each_tenant(
        collect, label="gdpr.deletion_burst", logger=log, include_inactive=True
    )

    lodge_bursts = _fresh_bursts(
        lodge_by_ip, DELETION_LODGE_BURST_THRESHOLD, "gdpr.deletion_lodge_burst"
    )
    confirm_bursts = _fresh_bursts(
        confirm_by_ip, DELETION_CONFIRM_BURST_THRESHOLD, "gdpr.deletion_confirm_burst"
    )

    for (tenant_schema, ip), count in lodge_bursts:
        log.warning(
            "gdpr.deletion_lodge_burst tenant=%s ip=%s count=%s "
            "window_hours=%s threshold=%s",
            tenant_schema,
            ip,
            count,
            int(DELETION_BURST_WINDOW.total_seconds() // 3600),
            DELETION_LODGE_BURST_THRESHOLD,
        )
    for (tenant_schema, ip), count in confirm_bursts:
        log.warning(
            "gdpr.deletion_confirm_burst tenant=%s ip=%s count=%s "
            "window_hours=%s threshold=%s",
            tenant_schema,
            ip,
            count,
            int(DELETION_BURST_WINDOW.total_seconds() // 3600),
            DELETION_CONFIRM_BURST_THRESHOLD,
        )

    if lodge_bursts or confirm_bursts:
        _send_deletion_burst_ops_alert(
            lodge_bursts,
            confirm_bursts,
            DELETION_LODGE_BURST_THRESHOLD,
            DELETION_CONFIRM_BURST_THRESHOLD,
        )

    return {
        "tenants_scanned": counters["tenants_scanned"],
        "lodge_ips_seen": len(lodge_by_ip),
        "confirm_ips_seen": len(confirm_by_ip),
        "lodge_bursts": len(lodge_bursts),
        "confirm_bursts": len(confirm_bursts),
    }


def _fresh_bursts(
    counts: dict[tuple[str, str], int], threshold: int, signal: str
) -> list[tuple[tuple[str, str], int]]:
    """The ``(tenant, ip)`` counts at or over ``threshold`` that had no alert
    for ``signal`` within the window. The window is kept per signal, so a lodge
    burst doesn't hold back a confirm burst from the same IP."""
    return [
        ((tenant_schema, ip), count)
        for (tenant_schema, ip), count in counts.items()
        if count >= threshold
        and first_alert_in_window(
            _burst_key(signal, tenant_schema, ip),
            int(DELETION_BURST_WINDOW.total_seconds()),
        )
    ]


def _send_deletion_burst_ops_alert(
    lodge_bursts: list[tuple[tuple[str, str], int]],
    confirm_bursts: list[tuple[tuple[str, str], int]],
    lodge_threshold: int,
    confirm_threshold: int,
) -> None:
    """Email ``settings.ADMINS`` about the bursts.

    Single email per task run that lists both kinds — ops triage
    starts in the structured log lines (``grep "gdpr.deletion_*_burst"``)
    and continues in the DRF admin / DB for the specific
    ``DeletionRequest`` rows.
    """
    lines: list[str] = []
    if lodge_bursts:
        lines.append("Deletion-request LODGE bursts (one IP across users):")
        for (tenant_schema, ip), count in lodge_bursts:
            lines.append(f"  tenant={tenant_schema} ip={ip} lodges={count}")
        lines.append("")
    if confirm_bursts:
        lines.append("Deletion-confirm bursts (one IP, multiple tokens):")
        for (tenant_schema, ip), count in confirm_bursts:
            lines.append(f"  tenant={tenant_schema} ip={ip} confirms={count}")
        lines.append("")
    lines.extend(
        [
            f"Window: last {int(DELETION_BURST_WINDOW.total_seconds() // 3600)}h",
            f"Lodge threshold: {lodge_threshold}",
            f"Confirm threshold: {confirm_threshold}",
            "",
            "Triage: DeletionRequest filtered by ``requested_ip`` /",
            "``email_confirmed_ip`` + the burst window.",
        ]
    )

    total_bursts = len(lodge_bursts) + len(confirm_bursts)
    alert_operator(
        subject=f"deletion-endpoint burst ({total_bursts} signal(s))",
        message="\n".join(lines),
        claimed_keys=[
            *(_burst_key("gdpr.deletion_lodge_burst", *who) for who, _ in lodge_bursts),
            *(
                _burst_key("gdpr.deletion_confirm_burst", *who)
                for who, _ in confirm_bursts
            ),
        ],
    )
