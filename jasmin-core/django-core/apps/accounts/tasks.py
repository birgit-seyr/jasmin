"""Huey tasks for the accounts app.

  - ``alert_on_axes_bursts`` — surface brute-force fingerprints from
    django-axes: per address, per login, and spread over the platform.
  - ``clear_expired_sessions`` — daily housekeeping; drops rows from
    ``django_session``.
  - ``prune_old_sign_in_failures`` — daily housekeeping; drops the rows
    django-axes keeps of failed sign-ins.
  - ``send_sign_in_email`` — the password-reset and registration-code mails,
    and the notices about two-factor sign-in and new sign-ins.

Bootstrap reminder: nothing in this file runs until a Huey worker process
starts. Decorators register tasks at import time but the scheduler
needs to be alive to fire them.
"""

from __future__ import annotations

import datetime
import hashlib
import logging
from collections import Counter, defaultdict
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


def account_burst_threshold() -> int:
    """Failed logins on one login of one tenant, summed over every client
    address, that make a burst: twice the per-address threshold. Counted only
    when they came from more than one address; from a single one they are that
    address's burst already."""
    return 2 * burst_threshold()


def platform_burst_threshold() -> int:
    """Failed logins from addresses that each stayed under ``burst_threshold``,
    summed over every tenant, that make a burst: guessing spread so thin that
    no address stands out."""
    return 10 * burst_threshold()


BURST_WINDOW = datetime.timedelta(hours=1)
PLATFORM_BURST_KEY = "axes.platform_burst"


def _burst_key(ip: str) -> str:
    return f"axes.burst:{ip}"


def _account_burst_key(tenant_schema: str, username: str) -> str:
    # Hashed: the key stays short, and no login's address sits in the cache.
    digest = hashlib.sha256(f"{tenant_schema}:{username}".encode()).hexdigest()[:16]
    return f"axes.account_burst:{digest}"


@db_periodic_task(crontab(minute="*/15"), retries=2, retry_delay=300)
def alert_on_axes_bursts() -> None:
    """Surface brute-force fingerprints from django-axes.

    Aggregates ``AccessAttempt`` rows across every tenant schema over
    the last hour and alerts on three sums: one source IP that hit the
    ``AXES_FAILURE_LIMIT`` threshold (``axes.burst``); one login of a
    tenant that hit ``account_burst_threshold`` from several addresses
    (``axes.account_burst``); and the addresses that each stayed under
    the per-address threshold, once together they hit
    ``platform_burst_threshold`` (``axes.platform_burst``). The signal
    is a structured line per burst to ``security.log`` plus one ops
    email via ``ADMINS``.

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
    by_account: Counter[tuple[str, str]] = Counter()
    account_ips: defaultdict[tuple[str, str], set[str]] = defaultdict(set)

    def aggregate(tenant) -> None:
        # django-axes upserts one row per (username, ip, user_agent)
        # and increments ``failures_since_start`` per failure — so
        # we sum that field, not count rows. A failure whose credentials
        # carried no address has no username and counts for its IP only.
        rows = (
            AccessAttempt.objects.filter(attempt_time__gte=cutoff)
            .exclude(ip_address__isnull=True)
            .values_list("ip_address", "username", "failures_since_start")
            .iterator()
        )
        for ip, username, failures in rows:
            by_ip[str(ip)] += failures
            if username:
                account = (tenant.schema_name, username)
                by_account[account] += failures
                account_ips[account].add(str(ip))

    # Missing data from one bad tenant is better than no alert for any tenant,
    # so failures are isolated (and routed to the security log).
    for_each_tenant(aggregate, label="axes.burst", logger=log)

    threshold = burst_threshold()
    window_seconds = int(BURST_WINDOW.total_seconds())
    window_hours = window_seconds // 3600
    # One alert per address, login or platform per window: the task runs every
    # 15 minutes, and a burst stays inside the rolling window for up to an hour.
    fresh_bursts = [
        (ip, count)
        for ip, count in by_ip.items()
        if count >= threshold and first_alert_in_window(_burst_key(ip), window_seconds)
    ]
    account_threshold = account_burst_threshold()
    fresh_account_bursts = [
        (account, count, len(account_ips[account]))
        for account, count in by_account.items()
        if count >= account_threshold
        and len(account_ips[account]) > 1
        and first_alert_in_window(_account_burst_key(*account), window_seconds)
    ]
    platform_threshold = platform_burst_threshold()
    below_threshold = [count for count in by_ip.values() if count < threshold]
    spread = sum(below_threshold)
    platform_spread = (
        spread
        if spread >= platform_threshold
        and first_alert_in_window(PLATFORM_BURST_KEY, window_seconds)
        else None
    )

    for ip, count in fresh_bursts:
        log.warning(
            "axes.burst ip=%s count=%s window_hours=%s threshold=%s",
            ip,
            count,
            window_hours,
            threshold,
        )
    for (tenant_schema, username), count, addresses in fresh_account_bursts:
        log.warning(
            "axes.account_burst tenant=%s user=%s count=%s addresses=%s "
            "window_hours=%s threshold=%s",
            tenant_schema,
            username,
            count,
            addresses,
            window_hours,
            account_threshold,
        )
    if platform_spread is not None:
        log.warning(
            "axes.platform_burst count=%s addresses=%s window_hours=%s threshold=%s",
            platform_spread,
            len(below_threshold),
            window_hours,
            platform_threshold,
        )

    if fresh_bursts or fresh_account_bursts or platform_spread is not None:
        _send_ops_alert(fresh_bursts, fresh_account_bursts, platform_spread)


def _send_ops_alert(
    ip_bursts: list[tuple[str, int]],
    account_bursts: list[tuple[tuple[str, str], int, int]],
    platform_spread: int | None,
) -> None:
    """Email ``settings.ADMINS`` about the bursts, one mail per task run.

    Uses ``alert_operator`` rather than the per-tenant ``EmailService``
    because this is platform-ops mail, not customer correspondence. A login
    is named by its tenant only; the security log line holds its address.
    """
    hours = int(BURST_WINDOW.total_seconds() // 3600)
    lines = [f"Failed sign-ins of the last {hours}h, summed over all tenants.", ""]
    if ip_bursts:
        lines.append(f"From one address (>={burst_threshold()} failed sign-ins):")
        lines.extend(
            f"  {ip:<40}{count:>8}"
            for ip, count in sorted(ip_bursts, key=lambda burst: -burst[1])
        )
        lines.append("")
    if account_bursts:
        lines.append(
            f"On one login from several addresses (>={account_burst_threshold()}):"
        )
        lines.extend(
            f"  tenant={tenant_schema} failed={count} addresses={addresses}"
            for (tenant_schema, _username), count, addresses in sorted(
                account_bursts, key=lambda burst: -burst[1]
            )
        )
        lines.append("")
    if platform_spread is not None:
        lines.append(
            f"From addresses that each stayed under {burst_threshold()} "
            f"(>={platform_burst_threshold()} in total): {platform_spread}"
        )
        lines.append("")
    lines.append(
        "The security log holds one line per burst: axes.burst, "
        "axes.account_burst (it names the login), axes.platform_burst."
    )
    total = len(ip_bursts) + len(account_bursts) + (platform_spread is not None)
    alert_operator(
        f"{total} brute-force burst(s) detected",
        "\n".join(lines),
        claimed_keys=[
            *(_burst_key(ip) for ip, _count in ip_bursts),
            *(_account_burst_key(*account) for account, *_ in account_bursts),
            *([PLATFORM_BURST_KEY] if platform_spread is not None else []),
        ],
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
    registration code, or a notice to the account's owner (two-factor sign-in
    set up or removed, a new sign-in).

    Sent here rather than in the request, so the request answers as fast
    whether or not the address has an account: an SMTP round trip in the
    request alone would tell the two apart. The notices come here so their
    SMTP round trip doesn't hold up the response.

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
