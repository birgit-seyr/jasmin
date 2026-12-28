"""Huey tasks for the accounts app.

  - ``alert_on_axes_bursts`` — surface brute-force fingerprints from
    django-axes (cross-tenant aggregation).
  - ``clear_expired_sessions`` — daily housekeeping; drops rows from
    ``django_session``.
  - ``prune_old_sign_in_failures`` — daily housekeeping; drops the rows
    django-axes keeps of failed sign-ins.
  - ``send_sign_in_email`` — the password-reset, registration-code and
    two-factor-enrolled mails.

Bootstrap reminder: nothing in this file runs until a Huey worker process
starts. Decorators register tasks at import time but the scheduler
needs to be alive to fire them.
"""

from __future__ import annotations

import datetime
import logging
from collections import Counter
from typing import Any

from django.conf import settings
from django.core.management import call_command
from django.utils import timezone
from huey import crontab
from huey.contrib.djhuey import db_periodic_task, db_task

from apps.shared.ops_alerts import alert_operator, first_alert_in_window
from apps.shared.retention import SIGN_IN_FAILURE_RETENTION_DAYS
from apps.shared.tenants.sweep import for_each_tenant

log = logging.getLogger("django.security")
ops_log = logging.getLogger("tasks")


def burst_threshold() -> int:
    """Failed logins from one IP, summed over every email and tenant, that
    make a burst. Reuses ``AXES_FAILURE_LIMIT``, the limit axes counts per
    (email, IP) pair, so a single number describes a burst."""
    return getattr(settings, "AXES_FAILURE_LIMIT", 5)


BURST_WINDOW = datetime.timedelta(hours=1)


def _burst_key(ip: str) -> str:
    return f"axes.burst:{ip}"


@db_periodic_task(crontab(minute="*/15"), retries=2, retry_delay=300)
def alert_on_axes_bursts() -> None:
    """Surface brute-force fingerprints from django-axes.

    Aggregates ``AccessAttempt`` rows across every tenant schema over
    the last hour, groups by source IP, and alerts on any IP that hit
    the ``AXES_FAILURE_LIMIT`` threshold. The signal is a structured
    ``axes.burst`` line to ``security.log`` plus an ops email via
    ``ADMINS``.

    Cross-tenant aggregation matters here: a botnet that distributes 4
    attempts across each of 10 tenants from a single IP is more
    interesting than 5 attempts at one tenant. The (email, IP) lockout,
    once ``LOGIN_LOCKOUT_ENABLED`` is on, stops a burst on one address at
    request time; this task surfaces bursts either way, including the
    slow / distributed pattern no lockout would. While the lockout is off,
    nothing deletes the rows before they lapse, so a run of wrong passwords
    that ends in the right one still shows here. With it on, a sign-in
    deletes its own (email, IP) pair's rows — fewer than the limit, or the
    pair would be locked.
    """
    # Resolve the axes model lazily — keeps the module importable even
    # if axes isn't fully initialised at decorator-time.
    from axes.models import AccessAttempt

    cutoff = timezone.now() - BURST_WINDOW
    by_ip: Counter[str] = Counter()

    def aggregate(tenant) -> None:
        # django-axes upserts one row per (username, ip, user_agent)
        # and increments ``failures_since_start`` per failure — so
        # we sum that field, not count rows.
        rows = (
            AccessAttempt.objects.filter(attempt_time__gte=cutoff)
            .exclude(ip_address__isnull=True)
            .values_list("ip_address", "failures_since_start")
            .iterator()
        )
        for ip, failures in rows:
            by_ip[str(ip)] += failures

    # Missing data from one bad tenant is better than no alert for any tenant,
    # so failures are isolated (and routed to the security log).
    for_each_tenant(aggregate, label="axes.burst", logger=log)

    threshold = burst_threshold()
    # One alert per IP per window: the task runs every 15 minutes, and a burst
    # stays inside the rolling window for up to an hour.
    fresh_bursts = [
        (ip, count)
        for ip, count in by_ip.items()
        if count >= threshold
        and first_alert_in_window(_burst_key(ip), int(BURST_WINDOW.total_seconds()))
    ]

    for ip, count in fresh_bursts:
        log.warning(
            "axes.burst ip=%s count=%s window_hours=%s threshold=%s",
            ip,
            count,
            int(BURST_WINDOW.total_seconds() // 3600),
            threshold,
        )

    if fresh_bursts:
        _send_ops_alert(fresh_bursts, threshold)


def _send_ops_alert(bursts: list[tuple[str, int]], threshold: int) -> None:
    """Email ``settings.ADMINS`` about the bursts.

    Uses ``alert_operator`` rather than the per-tenant ``EmailService``
    because this is platform-ops mail, not customer correspondence, and
    ``ADMINS`` is already configured for exactly this use case.
    """
    subject = f"{len(bursts)} brute-force burst(s) detected"
    body_lines = [
        f"Window: last {int(BURST_WINDOW.total_seconds() // 3600)}h, "
        f"threshold >={threshold} failed-login attempts per IP "
        f"(aggregated across all tenants).",
        "",
        "IP                            count",
        "-" * 40,
    ]
    for ip, count in sorted(bursts, key=lambda x: -x[1]):
        body_lines.append(f"{ip:<30}{count:>10}")
    body_lines.extend(
        [
            "",
            "See logs/security.log -> grep 'axes.burst' for the structured "
            "log lines (one per IP).",
        ]
    )
    alert_operator(
        subject,
        "\n".join(body_lines),
        claimed_keys=[_burst_key(ip) for ip, _count in bursts],
    )


@db_periodic_task(crontab(hour="2", minute="30"), retries=2, retry_delay=300)
def clear_expired_sessions() -> None:
    """Drop expired rows from ``django_session``.

    ``django.contrib.sessions`` is in SHARED_APPS, so the session table
    lives in the public schema. ``clearsessions`` is Django's built-in
    command — it just runs ``Session.objects.filter(expire_date__lt=now).delete()``
    against the default schema, which is what we want.
    """
    call_command("clearsessions", verbosity=0)
    ops_log.info("housekeeping.sessions_cleared")


@db_periodic_task(crontab(hour="2", minute="35"), retries=2, retry_delay=300)
def prune_old_sign_in_failures() -> None:
    """Delete django-axes' rows older than ``SIGN_IN_FAILURE_RETENTION_DAYS``.

    A row holds the address, client IP and browser of a failed sign-in. axes
    deletes the lapsed ones itself, but only when the tenant's next sign-in
    fails, so without this a quiet tenant keeps them without limit. The two log
    tables go the same way: nothing here writes them (no view calls Django's
    ``login()``), and a row that got there some other way has no other end.
    """
    from axes.models import AccessAttempt, AccessFailureLog, AccessLog

    cutoff = timezone.now() - datetime.timedelta(days=SIGN_IN_FAILURE_RETENTION_DAYS)
    counters = {"deleted": 0}

    def prune(tenant) -> None:
        for model in (AccessAttempt, AccessFailureLog, AccessLog):
            deleted, _ = model.objects.filter(attempt_time__lt=cutoff).delete()
            counters["deleted"] += deleted

    # ``include_inactive=True``: the retention period also ends for a tenant
    # that is deactivated but kept.
    for_each_tenant(
        prune,
        label="housekeeping.sign_in_failures_pruned",
        logger=ops_log,
        include_inactive=True,
    )

    ops_log.info(
        "housekeeping.sign_in_failures_pruned total_deleted=%s retention_days=%s",
        counters["deleted"],
        SIGN_IN_FAILURE_RETENTION_DAYS,
    )


@db_task(retries=0)
def send_sign_in_email(*, schema_name: str, log_event: str, **send_kwargs: Any) -> None:
    """Send a sign-in email from the worker: a password-reset link, a
    registration code, or the notice that two-factor sign-in was set up.

    Sent here rather than in the request, so the request answers as fast
    whether or not the address has an account: an SMTP round trip in the
    request alone would tell the two apart. The two-factor notice comes here so
    its SMTP round trip doesn't hold up the enrolment response.

    ``send_kwargs`` are the keywords of ``send_email_best_effort``; its failures
    log as ``<log_event>_failed`` and ``<log_event>_not_sent``.
    """
    from django_tenants.utils import schema_context

    from apps.shared.deferred_email import send_email_best_effort

    with schema_context(schema_name):
        send_email_best_effort(
            **send_kwargs,
            logger=logging.getLogger("authentication"),
            log_error_event=f"{log_event}_failed",
            log_not_sent_event=f"{log_event}_not_sent",
        )
