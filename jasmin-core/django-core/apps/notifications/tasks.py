"""Huey periodic tasks for the notifications app.

Housekeeping tasks: ``cleanup_stale_email_logs`` (EmailLog retention pruning),
``reconcile_stale_background_jobs`` (marks worker-lost jobs failed + alerts),
``prune_old_background_jobs`` (BackgroundJob retention pruning),
``alert_on_unsent_emails`` (tells the operator when a tenant's emails don't go
out), ``huey_heartbeat`` (liveness signal for the consumer's Docker healthcheck
and the Uptime Kuma push monitor), and ``check_alert_mail_login`` (daily login to
the platform's mail account, reported to a push monitor of its own).
"""

from __future__ import annotations

import datetime
import http.client
import logging
import os
import re
import time
import urllib.parse
import urllib.request
from collections import Counter

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.mail import get_connection
from django.db.models import Q
from django.utils import timezone
from huey import crontab
from huey.contrib.djhuey import db_periodic_task, periodic_task

from apps.shared.ops_alerts import alert_operator
from apps.shared.retention import (
    NOTIFICATION_LOG_RETENTION_DAYS,
    UNRESOLVED_NOTIFICATION_LOG_RETENTION_DAYS,
)
from apps.shared.tenants.sweep import for_each_tenant

log = logging.getLogger("tasks")

# EmailLog statuses we DELETE after the retention window: healthy traffic and
# the two kinds of send that never went out on purpose — ``suppressed`` (the
# tenant was in onboarding mode) and ``rate_limited`` (the tenant's hourly cap
# was reached; the office resends long before the window ends). The rest stay
# for the longer ``UNRESOLVED_NOTIFICATION_LOG_RETENTION_DAYS``, as they're
# still actionable from an ops / forensic angle: ``pending`` (still in flight,
# or a send that died mid-way) and ``failed`` (network / unknown error worth
# investigating).
DELETABLE_STATUSES = ("sent", "suppressed", "rate_limited")


@db_periodic_task(crontab(hour="2", minute="15"), retries=2, retry_delay=300)
def cleanup_stale_email_logs() -> None:
    """Prune the per-tenant ``EmailLog`` table.

    EmailLog grows linearly with sends. Iterate every tenant schema and
    delete rows older than ``NOTIFICATION_LOG_RETENTION_DAYS`` whose status is in the
    deletable set (the bulk of healthy traffic), and every row older than
    ``UNRESOLVED_NOTIFICATION_LOG_RETENTION_DAYS``, whatever its status.
    """
    # Imported lazily because ``EmailLog`` lives in a TENANT_APP — the
    # decorator runs at module-load time in any schema, but the actual
    # query only runs once we've entered a tenant via schema_context.
    from apps.notifications.models import EmailLog

    now = timezone.now()
    cutoff = now - datetime.timedelta(days=NOTIFICATION_LOG_RETENTION_DAYS)
    unresolved_cutoff = now - datetime.timedelta(
        days=UNRESOLVED_NOTIFICATION_LOG_RETENTION_DAYS
    )
    counters = {"deleted": 0}

    def prune(tenant) -> None:
        deleted, _ = EmailLog.objects.filter(
            Q(created_at__lt=cutoff, status__in=DELETABLE_STATUSES)
            | Q(created_at__lt=unresolved_cutoff)
        ).delete()
        counters["deleted"] += deleted
        if deleted:
            log.info(
                "housekeeping.email_log_pruned tenant=%s deleted=%s",
                tenant.schema_name,
                deleted,
            )

    # ``include_inactive=True``: the retention period also ends for a tenant
    # that is deactivated but kept.
    for_each_tenant(
        prune,
        label="housekeeping.email_log_pruned",
        logger=log,
        include_inactive=True,
    )

    log.info(
        "housekeeping.email_log_pruned total_deleted=%s retention_days=%s",
        counters["deleted"],
        NOTIFICATION_LOG_RETENTION_DAYS,
    )


# A live bulk task heartbeats per item (offer / invoice-reminder sends call
# update_progress after every recipient), so heartbeat_at advances every few
# seconds while a worker is alive. A heartbeat this stale therefore means the
# worker crashed / was OOM-killed / hung — or, for a still-queued row, that the
# on_commit Redis dispatch never landed. One hour is far beyond any healthy
# bulk-send runtime, so the sweep never false-fails a genuinely running job.
STALE_JOB_TIMEOUT = datetime.timedelta(hours=1)


@db_periodic_task(crontab(minute="*/15"), retries=2, retry_delay=300)
def reconcile_stale_background_jobs() -> None:
    """Mark worker-lost ``BackgroundJob`` rows failed.

    A SIGKILL/OOM of the Huey worker mid-task runs neither ``mark_done`` nor
    ``mark_failed`` (Huey's Redis pop has no ack/redelivery and the bulk tasks
    are ``retries=0``), so the row is stranded at ``running`` forever with a
    frozen progress snapshot — the office's polling drawer shows an eternal
    in-flight job. Symmetrically a ``queued`` row whose ``on_commit`` Redis
    dispatch failed has no consumer. Sweep both: any queued/running row whose
    last liveness signal (``heartbeat_at``, falling back to ``created_at`` for a
    never-started queued row) predates the timeout is marked failed so the
    frontend poll terminates and the operator sees the crash.
    """
    from apps.notifications.models import BackgroundJob

    cutoff = timezone.now() - STALE_JOB_TIMEOUT
    # Coalesce(heartbeat_at, created_at) < cutoff, spelled as a Q so it can drive
    # a plain .update() (an annotate()+update() on the same queryset is brittle).
    stale = Q(heartbeat_at__isnull=False, heartbeat_at__lt=cutoff) | Q(
        heartbeat_at__isnull=True, created_at__lt=cutoff
    )
    counters = {"reconciled": 0}
    reconciled_by_tenant: list[tuple[str, int]] = []

    def reconcile(tenant) -> None:
        reconciled = BackgroundJob.objects.filter(
            stale,
            status__in=(
                BackgroundJob.STATUS_QUEUED,
                BackgroundJob.STATUS_RUNNING,
            ),
        ).update(
            status=BackgroundJob.STATUS_FAILED,
            error="worker lost — no heartbeat within timeout",
            error_code="background_job.worker_lost",
            error_details=None,
            completed_at=timezone.now(),
        )
        counters["reconciled"] += reconciled
        if reconciled:
            reconciled_by_tenant.append((tenant.schema_name, reconciled))
            log.warning(
                "housekeeping.background_job_reconciled tenant=%s failed=%s",
                tenant.schema_name,
                reconciled,
            )

    for_each_tenant(
        reconcile, label="housekeeping.background_job_reconciled", logger=log
    )

    total_reconciled = counters["reconciled"]
    log.info(
        "housekeeping.background_job_reconciled total_failed=%s timeout=%s",
        total_reconciled,
        STALE_JOB_TIMEOUT,
    )

    # A reconciled job = a background task the worker lost (OOM / crash / hung
    # consumer, or a queued row whose dispatch never landed). Alert admins so a
    # silently-dead consumer surfaces without someone watching logs. No spam:
    # each stranded row is flipped to failed exactly once, so it's only counted
    # in the run that first detects it.
    if reconciled_by_tenant:
        detail = "\n".join(
            f"  {schema}: {count}" for schema, count in reconciled_by_tenant
        )
        alert_operator(
            f"{total_reconciled} background job(s) marked worker-lost",
            "The background-job watchdog marked these queued/running "
            "BackgroundJob rows failed after "
            f"{STALE_JOB_TIMEOUT} without a heartbeat — the Huey consumer "
            "likely crashed, was OOM-killed, or wedged.\n\n"
            f"Per tenant:\n{detail}\n\n"
            "Check the huey container and its log (docker compose logs huey).",
        )


@db_periodic_task(crontab(hour="2", minute="20"), retries=2, retry_delay=300)
def prune_old_background_jobs() -> None:
    """Prune terminal (done/failed) ``BackgroundJob`` rows past the retention window.

    Each bulk send leaves a row whose ``result`` JSON carries per-reseller
    names and outcomes — the same recipient data the EmailLog rows hold,
    which is why the two share one window. Delete done/failed rows older
    than ``NOTIFICATION_LOG_RETENTION_DAYS``; queued/running rows are never
    touched here, the reconcile watchdog owns those.
    """
    from apps.notifications.models import BackgroundJob

    cutoff = timezone.now() - datetime.timedelta(days=NOTIFICATION_LOG_RETENTION_DAYS)
    counters = {"deleted": 0}

    def prune(tenant) -> None:
        deleted, _ = BackgroundJob.objects.filter(
            status__in=(
                BackgroundJob.STATUS_DONE,
                BackgroundJob.STATUS_FAILED,
            ),
            created_at__lt=cutoff,
        ).delete()
        counters["deleted"] += deleted
        if deleted:
            log.info(
                "housekeeping.background_job_pruned tenant=%s deleted=%s",
                tenant.schema_name,
                deleted,
            )

    # ``include_inactive=True``: as in ``cleanup_stale_email_logs``.
    for_each_tenant(
        prune,
        label="housekeeping.background_job_pruned",
        logger=log,
        include_inactive=True,
    )

    log.info(
        "housekeeping.background_job_pruned total_deleted=%s retention_days=%s",
        counters["deleted"],
        NOTIFICATION_LOG_RETENTION_DAYS,
    )


# The exception class ``EmailService`` puts in front of a failed row's error.
_ERROR_CLASS_RE = re.compile(r"([A-Za-z_]+): ")


def _error_class(error: str) -> str:
    """The exception class a failed row names, and nothing else of its text,
    which can hold the recipient's address."""
    match = _ERROR_CLASS_RE.match(error)
    return match.group(1) if match else "unknown"


@db_periodic_task(crontab(hour="6", minute="35"), retries=2, retry_delay=600)
def alert_on_unsent_emails() -> None:
    """Tell the operator which tenants' emails failed or were held back by their
    hourly limit in the last 24 hours.

    The digests to the office go out through the same mail account, so a tenant
    whose account is broken can't be told by email. The alert carries counts and
    error classes only, no address and no error text. The number of emails sent
    in the same time tells one bad address from an account that is down.

    A run missed while the worker is down isn't made up for: an account that
    stays broken shows in the next alert, a single failure of that day only in
    the email log.
    """
    from apps.notifications.models import EmailLog

    since = timezone.now() - datetime.timedelta(days=1)
    lines: list[str] = []

    def collect(tenant) -> None:
        rows = EmailLog.objects.filter(created_at__gte=since)
        errors = Counter(
            _error_class(error)
            for error in rows.filter(status="failed").values_list("error", flat=True)
        )
        failed = errors.total()
        rate_limited = rows.filter(status="rate_limited").count()
        if not failed and not rate_limited:
            return
        sent = rows.filter(status="sent").count()
        log.warning(
            "housekeeping.unsent_emails tenant=%s failed=%s rate_limited=%s sent=%s",
            tenant.schema_name,
            failed,
            rate_limited,
            sent,
        )
        classes = ", ".join(f"{name} {count}" for name, count in errors.most_common())
        failures = f"{failed} failed ({classes})" if failed else "0 failed"
        lines.append(
            f"  {tenant.schema_name}: {failures}, "
            f"{rate_limited} rate-limited, {sent} sent"
        )

    for_each_tenant(collect, label="housekeeping.unsent_emails", logger=log)

    if lines:
        detail = "\n".join(lines)
        alert_operator(
            f"emails not sent at {len(lines)} tenant(s)",
            "In the last 24 hours these tenants had emails that did not go out:\n\n"
            f"{detail}\n\n"
            "Failed: the mail server refused the email or could not be reached. "
            "Check the tenant's email settings; the backend and huey logs hold "
            'each traceback as "Failed to send email".\n'
            "Rate-limited: the tenant's own hourly limit was reached. The office "
            "has to send these again.",
        )


# Liveness heartbeat for the Huey container. The consumer rewrites
# HUEY_HEARTBEAT_FILE every minute; the compose healthcheck marks the container
# unhealthy when the file is missing or stale (all workers wedged / scheduler
# dead). Docker does not restart an unhealthy container, so the same task also
# pushes to the Uptime Kuma push monitor in KUMA_PUSH_HUEY_URL, which alerts
# once the pushes stop. ``periodic_task`` (no DB) on purpose: a DB hiccup must
# not mask a live consumer — the database is the concern of the backend's
# readiness probe, /health/ready/. This is infra, not a business job, so it is
# intentionally NOT in run_periodic_tasks_now.
_HEARTBEAT_FILE = os.environ.get("HUEY_HEARTBEAT_FILE", "/tmp/huey_heartbeat")  # noqa: S108 - a timestamp the container's healthcheck reads, no secret

# Short: the push runs on a worker thread every minute, and Kuma sits on the
# same Docker network.
_MONITOR_PUSH_TIMEOUT_SECONDS = 5


def _push_to_monitor(variable: str) -> None:
    """Report "up" to the Uptime Kuma push URL in the environment ``variable``.

    No-op while the variable is unset. Any query string on the URL is replaced.
    A failed push only logs a warning — the monitor alerts on the missing push,
    and the task must keep running. The URL carries the monitor's token, so it
    stays out of the log.
    """
    push_url = os.environ.get(variable, "").strip()
    if not push_url:
        return
    parts = urllib.parse.urlsplit(push_url)
    if parts.scheme not in ("http", "https"):
        log.warning(
            "housekeeping.monitor.push_skipped monitor=%s reason=scheme", variable
        )
        return
    url = urllib.parse.urlunsplit(parts._replace(query="status=up&msg=OK", fragment=""))
    try:
        # The scheme is checked above.
        with urllib.request.urlopen(url, timeout=_MONITOR_PUSH_TIMEOUT_SECONDS):  # noqa: S310
            pass
    except (OSError, ValueError, http.client.HTTPException) as error:
        log.warning(
            "housekeeping.monitor.push_failed monitor=%s error=%s",
            variable,
            type(error).__name__,
        )


@periodic_task(crontab(minute="*"))
def huey_heartbeat() -> None:
    """Touch the heartbeat file and push to the uptime monitor."""
    try:
        with open(_HEARTBEAT_FILE, "w") as handle:
            handle.write(str(int(time.time())))
    except OSError:
        log.exception(
            "housekeeping.huey_heartbeat.write_failed path=%s", _HEARTBEAT_FILE
        )
    _push_to_monitor("KUMA_PUSH_HUEY_URL")


@periodic_task(crontab(hour="6", minute="40"), retries=2, retry_delay=600)
def check_alert_mail_login() -> None:
    """Log in to the platform's SMTP server, send nothing, and report "up" to
    the uptime monitor in ``KUMA_PUSH_SMTP_URL``.

    Every operator alert is a mail through this one account, so a dead account
    can't be reported by one. A failed login raises, for Huey's retries and the
    log, and pushes nothing: the monitor alerts on the missing push. Does
    nothing while the variable is unset. It proves the login only, not that a
    mail reaches the inbox; the Monday health digest shows that.
    """
    if not os.environ.get("KUMA_PUSH_SMTP_URL", "").strip():
        return
    # Without both, Django's SMTP backend connects but skips the login.
    if not (settings.EMAIL_HOST_USER and settings.EMAIL_HOST_PASSWORD):
        raise ImproperlyConfigured("EMAIL_HOST_USER or EMAIL_HOST_PASSWORD is empty")
    with get_connection():  # connects, logs in and quits
        pass
    _push_to_monitor("KUMA_PUSH_SMTP_URL")
