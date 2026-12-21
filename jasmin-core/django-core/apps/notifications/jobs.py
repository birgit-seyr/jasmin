"""Helpers for enqueueing and progress-reporting ``BackgroundJob`` rows.

Every Huey-backed view follows the same shape: create a job row,
schedule the task once the surrounding transaction commits, return
the job id. The task then progresses the row to ``running`` / ``done``
/ ``failed`` and writes ``progress`` snapshots in flight.

These helpers keep that boilerplate in one place so individual views
and tasks stay thin.

Multi-tenancy: tasks run in a Huey worker, OUTSIDE any HTTP request
and therefore OUTSIDE a tenant schema context. The enqueue helper
captures ``connection.tenant.schema_name`` at the call site and
passes it into the task; the task wraps its body in
``schema_context(schema_name)`` before touching any tenant model.
This matches the pattern in ``apps/commissioning/tasks.py``.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from contextlib import contextmanager
from typing import Any

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone
from django_tenants.utils import get_public_schema_name, schema_context
from huey.exceptions import CancelExecution

from core.db_locks import acquire_advisory_xact_lock
from core.errors import JasminError
from core.tenant_db import connection

from .errors import JobAlreadyRunning
from .models import BackgroundJob

logger = logging.getLogger(__name__)
# Background-job task failures are logged here. Use the "tasks" logger (which
# settings.LOGGING wires to the app_file handler) rather than this module's
# __name__ logger, which isn't configured and would propagate to root — i.e.
# the failure traceback would miss logs/app.log. This matches where the task
# bodies logged their failures before run_job centralized the lifecycle.
_task_logger = logging.getLogger("tasks")


def enqueue_job(
    *,
    kind: str,
    task: Callable[..., Any],
    task_kwargs: dict[str, Any],
    created_by=None,
    exclusive: bool = False,
) -> BackgroundJob:
    """Create a ``queued`` ``BackgroundJob`` row + schedule ``task``.

    ``task`` is a Huey-decorated callable (``@db_task`` etc.) that
    accepts ``schema_name`` and ``job_id`` as its first two named
    arguments plus whatever ``task_kwargs`` the caller provides.

    ``exclusive`` refuses the job with ``JobAlreadyRunning`` while another of
    its ``kind`` is queued or running: the bulk sends read what was already
    sent when they start, so two at once send twice. Needs the caller's
    transaction, which holds the lock until the new row is committed. A job
    whose worker died is failed by the stale-job sweep and stops blocking.

    The Huey call is registered via ``transaction.on_commit`` so a
    rolled-back request never leaves a phantom queued job — the
    worker would otherwise pick it up and fail with ``DoesNotExist``.

    Caller MUST be inside a tenant schema (the standard HTTP request
    case). For management commands or non-HTTP entrypoints, set
    ``connection.tenant`` explicitly or fall back to
    ``schema_context`` around this call.
    """
    schema_name = _current_schema_name()
    if exclusive:
        acquire_advisory_xact_lock(f"background_job:{kind}")
        if BackgroundJob.objects.filter(
            kind=kind,
            status__in=[BackgroundJob.STATUS_QUEUED, BackgroundJob.STATUS_RUNNING],
        ).exists():
            raise JobAlreadyRunning(f"A {kind} job is still running.")
    job = BackgroundJob.objects.create(
        kind=kind,
        status=BackgroundJob.STATUS_QUEUED,
        created_by=created_by,
    )
    transaction.on_commit(
        lambda: task(schema_name=schema_name, job_id=str(job.id), **task_kwargs)
    )
    logger.info(
        "background_job.enqueued kind=%s job_id=%s schema=%s",
        kind,
        job.id,
        schema_name,
    )
    return job


def _current_schema_name() -> str:
    # Outside a tenant, django-tenants is on the public schema, which has no
    # ``BackgroundJob`` table: there is always a schema name.
    schema_name = connection.schema_name
    if schema_name == get_public_schema_name():
        raise RuntimeError(
            "enqueue_job called outside a tenant schema — "
            "wrap the caller in schema_context()."
        )
    return schema_name


class JobNotQueued(CancelExecution):
    """The job's row was no longer queued when its task started, so the task
    did nothing: the stale-job sweep had already failed it.

    An expected outcome, not a fault: Huey logs a cancelled task as a one-line
    warning, without the traceback of an error, and doesn't retry one raised
    with ``retry=False``."""


def mark_running(job_id: str) -> bool:
    """Flip a queued job to ``running``; whether it was still queued.

    Only a queued row moves: one the stale-job sweep failed while its queue
    message waited stays failed, as the office saw it, and may have started the
    job again.

    Stamps ``heartbeat_at`` — the first sign of worker liveness, and the
    baseline the stale-job reconciliation measures against until the first
    progress tick.
    """
    return bool(
        BackgroundJob.objects.filter(
            pk=job_id, status=BackgroundJob.STATUS_QUEUED
        ).update(
            status=BackgroundJob.STATUS_RUNNING,
            heartbeat_at=timezone.now(),
        )
    )


def update_progress(job_id: str, progress: dict[str, Any]) -> None:
    """Overwrite the ``progress`` JSON blob for an in-flight job.

    Called periodically from the task body to drive the polling
    drawer's progress bar. We intentionally do a full overwrite rather
    than a merge — keeps the contract simple and avoids stale keys
    sticking around when a task changes its progress shape.

    Also refreshes ``heartbeat_at`` so a live task (which ticks per item)
    keeps proving liveness to the stale-job reconciliation sweep.
    """
    BackgroundJob.objects.filter(pk=job_id).update(
        progress=progress,
        heartbeat_at=timezone.now(),
    )


def mark_done(job_id: str, result: dict[str, Any] | None) -> None:
    # BackgroundJob.result is JSONField(default=dict) with NO null=True, so
    # a task body that completes without setting handle.result (left as None)
    # would write SQL NULL → IntegrityError, flipping a SUCCEEDED job to 'failed'.
    # Coerce to the field's own default.
    # A job the sweep took for lost but that finished after all is done; the
    # sweep's error would contradict that.
    BackgroundJob.objects.filter(pk=job_id).update(
        status=BackgroundJob.STATUS_DONE,
        result=result if result is not None else {},
        error="",
        error_code="",
        error_details=None,
        completed_at=timezone.now(),
    )


def mark_failed(
    job_id: str,
    error: str,
    code: str = "background_job.failed",
    details: dict[str, Any] | None = None,
) -> None:
    BackgroundJob.objects.filter(pk=job_id).update(
        status=BackgroundJob.STATUS_FAILED,
        # Cap at 2000 chars for parity with EmailLog.error — long
        # stack traces belong in the log, not in a polled API
        # response.
        error=str(error)[:2000],
        error_code=code,
        # An error's details may hold dates or Decimals, which the field's
        # plain JSON encoder refuses: they are stored as the API sends them.
        error_details=(
            json.loads(json.dumps(details, cls=DjangoJSONEncoder)) if details else None
        ),
        completed_at=timezone.now(),
    )


class _JobHandle:
    """Mutable handle yielded by :func:`run_job`. Set ``result`` to the dict
    the job should persist on success; ``progress`` is a ready-made callback
    to pass as a service's ``progress_cb=``."""

    def __init__(self, job_id: str) -> None:
        self.job_id = job_id
        self.result: dict[str, Any] | None = None

    def progress(self, snapshot: dict[str, Any]) -> None:
        update_progress(self.job_id, snapshot)


@contextmanager
def run_job(schema_name: str, job_id: str):
    """Wrap a ``BackgroundJob`` task body with its lifecycle scaffolding.

    Enters the tenant schema, flips the job to ``running``, and on clean exit
    flips it to ``done`` with whatever the body recorded on ``handle.result``.
    A job no longer queued (the stale-job sweep failed it while its message
    waited) raises ``JobNotQueued`` before the body runs.
    On ANY exception it logs the traceback and flips the job to ``failed`` —
    the exception is deliberately swallowed so Huey doesn't retry (a retry on
    a half-finished SMTP blast is almost never what you want; the failure is
    surfaced to the office via the polled job row).

    Usage::

        with run_job(schema_name, job_id) as job:
            job.result = SomeService.do_work(progress_cb=job.progress)
    """
    handle = _JobHandle(job_id)
    with schema_context(schema_name):
        if not mark_running(job_id):
            _task_logger.warning(
                "background_job.not_queued schema=%s job=%s", schema_name, job_id
            )
            raise JobNotQueued(
                f"background job {job_id} is no longer queued", retry=False
            )
        try:
            yield handle
            mark_done(job_id, handle.result)
        except Exception as exc:
            _task_logger.exception(
                "background_job.failed schema=%s job=%s", schema_name, job_id
            )
            if isinstance(exc, JasminError):
                mark_failed(job_id, str(exc), exc.code, exc.details)
            else:
                mark_failed(job_id, str(exc))
