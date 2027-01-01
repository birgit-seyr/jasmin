import logging

from django.utils import timezone
from huey import crontab
from huey.contrib.djhuey import db_periodic_task, db_task

from apps.commissioning.services.scheduled_upkeep import (
    check_all_invoice_hashes,
    prune_offer_pdfs,
    prune_stale_import_batches,
)
from apps.shared.display_formats import DisplayFormats
from apps.shared.tenant_urls import frontend_base_url
from apps.shared.tenants.sweep import for_each_tenant

ops_log = logging.getLogger("tasks")


@db_periodic_task(crontab(hour="3", minute="0"), retries=2, retry_delay=300)
def nightly_invoice_hash_check():
    """Tamper detection for finalized invoices, see ``check_all_invoice_hashes``."""
    check_all_invoice_hashes()


@db_periodic_task(
    crontab(hour="2", minute="45", day_of_week="0"), retries=2, retry_delay=300
)
def cleanup_stale_import_batches() -> None:
    """Prune abandoned import batches, see ``prune_stale_import_batches``."""
    prune_stale_import_batches()


@db_periodic_task(
    crontab(hour="2", minute="50", day_of_week="0"), retries=2, retry_delay=300
)
def cleanup_offer_pdfs() -> None:
    """Delete the offer PDFs past their retention, see ``prune_offer_pdfs``."""
    prune_offer_pdfs()


@db_periodic_task(
    crontab(hour="2", minute="30", day_of_week="0"), retries=2, retry_delay=300
)
def cleanup_expired_capacity_reservations() -> None:
    """Prune lapsed ``CapacityReservation`` rows.

    Pure housekeeping: correctness does NOT depend on this — occupancy already
    ignores reservations whose ``expires_at <= now`` (they stop holding the
    slot the instant they expire). This just keeps the table from growing
    unbounded with dead holds from abandoned/never-confirmed drafts.

    Per-tenant: reservations live in each tenant schema.
    """
    from apps.commissioning.models import CapacityReservation

    cutoff = timezone.now()
    counters = {"deleted": 0}

    def prune(tenant):
        deleted, _ = CapacityReservation.objects.filter(expires_at__lt=cutoff).delete()
        counters["deleted"] += deleted
        if deleted:
            ops_log.info(
                "housekeeping.capacity_reservations_pruned tenant=%s deleted=%s",
                tenant.schema_name,
                deleted,
            )

    for_each_tenant(prune, label="housekeeping.capacity_reservations_pruned")

    ops_log.info(
        "housekeeping.capacity_reservations_pruned total_deleted=%s",
        counters["deleted"],
    )


# Office-facing text for each renewal reason code of the digest. The frontend
# localizes the same codes for the bulk-renew modal; the daily digest email is
# server-rendered, so it carries its own copy (de + en).
_RENEWAL_FAIL_REASON_TEXT = {
    "de": {
        "no_variation": "Keine passende Größe des Anteils deckt die neue Laufzeit ab.",
        "no_price": (
            "Für die neue Laufzeit ist kein Preis hinterlegt: einen Preis der "
            "Größe ab dem neuen Start eintragen und erneut verlängern."
        ),
        "dsd_coverage": "Der Abholtag reicht nicht in die neue Laufzeit.",
        "end_before_start": "Das Enddatum liegt vor dem Beginn der neuen Laufzeit.",
        "station_full": (
            "Das Folge-Abo ist angelegt, aber am Abholort ist in der neuen "
            "Laufzeit kein Platz frei: einen anderen Abholort wählen oder Platz "
            "schaffen, sonst lässt es sich nicht freigeben."
        ),
        "invalid": "Der Verlängerungs-Entwurf konnte nicht erstellt werden.",
    },
    "en": {
        "no_variation": "No matching size covers the new term.",
        "no_price": (
            "No price is set for the new term: add a price for the size from "
            "the new start, then renew again."
        ),
        "dsd_coverage": "The delivery station-day does not reach into the new term.",
        "end_before_start": "The end date lies before the start of the new term.",
        "station_full": (
            "The follow-up subscription exists, but the delivery station has no "
            "free slot in the new term: choose another station or make room, or "
            "it can't be approved."
        ),
        "invalid": "The renewal draft could not be created.",
    },
}


def _renewal_reason_text(reason: str, language: str) -> str:
    table = _RENEWAL_FAIL_REASON_TEXT.get(language, _RENEWAL_FAIL_REASON_TEXT["en"])
    return table.get(reason, table["invalid"])


def _renewal_member_label(item: dict, language: str) -> str:
    """ "Name (Mitglied #NN)" / "Name (member #NN)"; number omitted if absent."""
    who_word = "Mitglied" if language == "de" else "member"
    name = item.get("member_name") or who_word
    number = item.get("member_number")
    return f"{name} ({who_word} #{number})" if number else name


def _build_renewal_failures_html(failed: list[dict], language: str):
    """Pre-flattened, per-cell-escaped ``<li>`` rows for the digest email — same
    trusted-HTML pattern as the invoice-reminder table (``renewal_failures_html``
    is a renderer RAW_KEY, so no Django ``{% for %}`` loop is needed)."""
    from django.utils.html import escape
    from django.utils.safestring import mark_safe

    abo_word = "Abo" if language == "de" else "subscription"
    rows = [
        f"<li><strong>{escape(_renewal_member_label(item, language))}</strong> — "
        f"{abo_word} {escape(str(item.get('label') or ''))}: "
        f"{escape(_renewal_reason_text(item.get('reason', 'invalid'), language))}</li>"
        for item in failed
    ]
    return mark_safe("".join(rows))  # noqa: S308 - every cell is escaped above


def _build_renewal_failures_text(failed: list[dict], language: str):
    from django.utils.safestring import mark_safe

    abo_word = "Abo" if language == "de" else "subscription"
    lines = [
        f"- {_renewal_member_label(item, language)} — {abo_word} "
        f"{item.get('label') or ''}: "
        f"{_renewal_reason_text(item.get('reason', 'invalid'), language)}"
        for item in failed
    ]
    # The plain-text body: autoescaping would put HTML entities into it.
    return mark_safe("\n".join(lines))  # noqa: S308


def _office_review_url(tenant, path: str) -> str:
    """Absolute frontend URL for the tenant (the sweep runs with no request, so
    the tenant is passed in rather than read off ``connection.tenant``)."""
    return f"{frontend_base_url(tenant)}{path}"


def _notify_office_of_renewal_failures(tenant, failed: list[dict], run_date) -> None:
    """Best-effort office digest of the subscriptions the daily sweep could NOT
    renew, or renewed without a station slot (so the at-risk members aren't
    buried in a log counter). Goes to the
    tenant office mailbox (``Tenant.email``); a missing address or a failed send
    is logged and swallowed — it must never abort the sweep. Mirrors
    ``_notify_office_of_self_cancel``."""
    office_email = tenant.email
    if not office_email:
        ops_log.info(
            "renewal.digest_skipped tenant=%s reason=no_office_email failed=%d",
            tenant.schema_name,
            len(failed),
        )
        return

    raw_lang = tenant.tenant_language.strip().lower()[:2]
    language = "de" if raw_lang == "de" else "en"

    from apps.shared.deferred_email import send_email_best_effort

    context = {
        "tenant_name": tenant.name,
        "failure_count": str(len(failed)),
        "run_date": DisplayFormats.of(tenant).format_date(run_date),
        "renewal_failures_html": _build_renewal_failures_html(failed, language),
        "renewal_failures_text": _build_renewal_failures_text(failed, language),
        "review_url": _office_review_url(tenant, "/abos/abos"),
    }
    # Runs inside the sweep's ``schema_context(tenant.schema_name)``, so the
    # helper's default ``EmailService()`` resolves the tenant's schema.
    # Best-effort: a crashed or
    # unsent digest logs ``renewal.digest_failed`` on the ops log and is
    # swallowed so the sweep never aborts.
    send_email_best_effort(
        slug="commissioning.subscription_renewal_failures_office",
        to_emails=[office_email],
        context=context,
        language=language,
        priority="normal",
        logger=ops_log,
        log_error_event="renewal.digest_failed",
        log_not_sent_event="renewal.digest_failed",
        log_ref=f"tenant={tenant.schema_name}",
    )


@db_periodic_task(crontab(hour="4", minute="0"), retries=1, retry_delay=300)
def daily_subscription_renewals() -> None:
    """Create draft auto-renewals for subscriptions past their cancellation
    deadline, per tenant.

    Only runs for tenants with ``subscriptions_are_auto_renewed`` enabled. Each
    renewal is an UNCONFIRMED draft — the office reviews and confirms it, and
    the confirm flow then materialises Shares / ShareDeliveries / charges.
    Per-subscription failures (no covering variation, no price for the new
    term, station-day out of range)
    are captured with a reason code, logged per row (member + reason), and — so
    the at-risk members aren't invisible — emailed to the office as a digest of
    who could NOT be renewed and why. A draft whose station is full is listed
    there too. One bad row never aborts the run.
    """

    def run(tenant):
        from apps.shared.tenants.models import TenantSettings

        tenant_settings = TenantSettings.get_current_settings(tenant)
        if not tenant_settings or not tenant_settings.subscriptions_are_auto_renewed:
            return

        from apps.commissioning.services.renewal import run_renewals

        run_date = timezone.localdate()
        result = run_renewals(
            run_date, tenant_settings.min_weeks_to_cancel_before_ending
        )
        failed = result["failed"]
        without_slot = result["without_slot"]
        if result["created"] or failed:
            ops_log.info(
                "renewal.run tenant=%s created=%s failed=%s without_slot=%s",
                tenant.schema_name,
                result["created"],
                len(failed),
                len(without_slot),
            )
        if failed or without_slot:
            _notify_office_of_renewal_failures(
                tenant, [*failed, *without_slot], run_date
            )

    for_each_tenant(run, label="subscription.renewals")


@db_periodic_task(crontab(hour="7", minute="0"), retries=1, retry_delay=300)
def daily_trial_end_reminders() -> None:
    """Remind each member whose trial subscription ends this week, per tenant,
    once per subscription. Runs daily, so a missed day is caught up while the
    trial still runs."""

    def run(tenant):
        from apps.commissioning.services.trial_emails import send_trial_end_reminders

        scheduled = send_trial_end_reminders(timezone.localdate(), tenant)
        if scheduled:
            ops_log.info(
                "trial.end_reminders tenant=%s scheduled=%s",
                tenant.schema_name,
                scheduled,
            )

    for_each_tenant(run, label="subscription.trial_end_reminders")


# ---------------------------------------------------------------------------
# Ad-hoc per-request work (BackgroundJob-backed)
# ---------------------------------------------------------------------------
# These are the user-triggered "I clicked a button, do the work in the
# background" tasks — distinct from the periodic sweeps above. Each one
# follows the same shape:
#
#   * accepts ``schema_name`` + ``job_id`` as the first two arguments
#     (passed in by ``apps.notifications.jobs.enqueue_job``);
#   * enters ``schema_context(schema_name)`` immediately;
#   * flips the job to ``running``, does the work, writes
#     ``progress`` snapshots in flight, flips to ``done`` / ``failed``
#     at the end;
#   * NEVER lets an exception escape Huey — the worker would retry
#     and that's almost never what you want for an SMTP blast.
#
# The catch-all ``except Exception`` is intentional and narrow in
# meaning: any error is captured, persisted to the job row, and
# surfaced to the office user via the polling drawer. The full
# traceback still lands in the worker logs.


@db_task(retries=0)
def run_bulk_offer_send(
    *,
    schema_name: str,
    job_id: str,
    reseller_ids: list[str],
    year: int,
    delivery_week: int,
    offer_group_id: str,
    email_ctx: dict | None = None,
) -> None:
    """Bulk-send weekly offers to resellers, on the Huey worker.

    Runs under the real tenant, whose name, language and frontend URL the
    service reads once for all emails. Only a job queued by the release before
    brings them along as ``email_ctx``.
    """
    from django_tenants.utils import get_tenant_model, tenant_context

    from apps.commissioning.models import OfferGroup
    from apps.commissioning.services.offer_service import OfferService
    from apps.notifications.jobs import run_job

    with run_job(schema_name, job_id) as job:
        tenant = get_tenant_model().objects.get(schema_name=schema_name)
        with tenant_context(tenant):
            offer_group = OfferGroup.objects.get(pk=offer_group_id)
            job.result = OfferService.bulk_send_offers_via_email(
                reseller_ids=reseller_ids,
                year=year,
                delivery_week=delivery_week,
                offer_group=offer_group,
                # Used when it comes: a request read it off this same tenant.
                email_ctx=email_ctx,
                progress_cb=job.progress,
            )


@db_task(retries=0)
def run_bulk_invoice_reminder_send(
    *,
    schema_name: str,
    job_id: str,
    order_ids: list[str],
    email_ctx: dict | None = None,
) -> None:
    """Bulk-send invoice reminder emails grouped by reseller.

    Runs under the real tenant, whose name, language and bank details the
    service reads once for all emails. Only a job queued by the release before
    brings them along as ``email_ctx``.
    """
    from django_tenants.utils import get_tenant_model, tenant_context

    from apps.commissioning.services.invoice_reminder import (
        bulk_send_invoice_reminders,
    )
    from apps.notifications.jobs import run_job

    with run_job(schema_name, job_id) as job:
        tenant = get_tenant_model().objects.get(schema_name=schema_name)
        with tenant_context(tenant):
            job.result = bulk_send_invoice_reminders(
                order_ids=order_ids,
                # Used when it comes: a request read it off this same tenant.
                email_ctx=email_ctx,
                progress_cb=job.progress,
            )


@db_task(retries=0)
def run_bulk_document_send(
    *,
    schema_name: str,
    job_id: str,
    order_ids: list[str],
    model: str,
) -> None:
    """Bulk-send invoices or delivery notes (``model``) to their resellers.

    Runs under the real tenant, not the worker's schema-only FakeTenant: the
    per-document send reads the tenant's name, bank details and settings to
    build each email, exactly as it does in a request.
    """
    from django_tenants.utils import get_tenant_model, tenant_context

    from apps.commissioning.services.document_email import bulk_send_documents
    from apps.notifications.jobs import run_job

    with run_job(schema_name, job_id) as job:
        tenant = get_tenant_model().objects.get(schema_name=schema_name)
        with tenant_context(tenant):
            job.result = bulk_send_documents(
                order_ids=order_ids, model=model, progress_cb=job.progress
            )


@db_task(retries=0)
def run_payment_receipt_send(*, schema_name: str, invoice_ids: list[str]) -> None:
    """Email the receipts of invoices just marked as paid. Under the real
    tenant, whose name and settings each email reads."""
    from django_tenants.utils import get_tenant_model, tenant_context

    from apps.commissioning.services.payment_receipts import send_payment_receipts

    tenant = get_tenant_model().objects.get(schema_name=schema_name)
    with tenant_context(tenant):
        send_payment_receipts(invoice_ids)


@db_periodic_task(crontab(minute="*/30"), retries=1, retry_delay=120)
def expire_stale_waiting_list_offers() -> None:
    """Expire spot-available waiting-list offers whose response window lapsed,
    freeing the held station-day + variation capacity for the next in line.

    Runs every 30 min so a freed slot isn't held long after a member goes
    quiet. Occupancy already ignores a lapsed offer (the
    ``notification_expires_at`` time check), so this is cleanup of the status +
    the station-day reservation rows, not a correctness gate.
    """
    from apps.commissioning.services.waiting_list_offer_service import (
        WaitingListOfferService,
    )

    def sweep(tenant):
        count = WaitingListOfferService.expire_stale_offers()
        if count:
            ops_log.info(
                "waiting_list.offers_expired tenant=%s count=%s",
                tenant.schema_name,
                count,
            )

    for_each_tenant(sweep, label="waiting_list.expire_offers", logger=ops_log)
