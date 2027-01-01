"""Fire every Huey periodic task synchronously, once, for dev/QA.

The scheduled tasks are normally fired by the ``huey`` consumer process
(see docker-compose.yml). In dev you don't want to wait until 02:30 or
crontab(minute="*/15") just to know if a new task works — this command
lets you trigger them all on demand.

The tasks are found the way the consumer finds them, in every installed app's
``tasks`` module, so a new periodic task needs no registration here. Each is
invoked via Huey's ``call_local()`` helper, which runs the underlying function
in-process with full Django app context. No worker needed, no Redis broker hit,
no scheduler poke.

Usage::

    poetry run python manage.py run_periodic_tasks_now
    poetry run python manage.py run_periodic_tasks_now --only=alert_on_axes_bursts
    poetry run python manage.py run_periodic_tasks_now --skip=cleanup_stale_email_logs

Output: one line per task with ``[ok]``/``[FAIL]``, the elapsed time,
and — if the task returns a dict — its key=value summary appended.
Tasks that return ``None`` (most legacy tasks) just show the status
+ elapsed. Errors are caught per-task so one failing task doesn't
abort the rest; the traceback is printed and execution continues.

Exit code 1 when a task raised, a name is unknown, or both options are
given. A sweep that handles a failing tenant itself (``for_each_tenant``)
counts as ok; the operator gets its mail.

Convention for new task summaries: return a flat ``dict[str, int]`` of
the observations you'd want a dev/auditor to see at a glance — e.g.
``{"tenants_scanned": 1, "fresh_alerts": 0}``. Keep values primitive
so the formatter doesn't need special handling.
"""

from __future__ import annotations

import time
import traceback
from importlib import import_module
from typing import Any

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.utils.module_loading import module_has_submodule
from huey.api import PeriodicTask, TaskWrapper

# Periodic tasks that are pure infra, not business jobs a dev/QA run should
# exercise.
_INFRA_ONLY_PERIODIC_TASKS: frozenset[str] = frozenset({"huey_heartbeat"})


def periodic_tasks() -> list[tuple[str, TaskWrapper]]:
    """``(dotted name, task)`` for every periodic task defined in an installed
    app's ``tasks`` module, the modules the Huey consumer imports, except the
    infra ones."""
    found: list[tuple[str, TaskWrapper]] = []
    for app_config in apps.get_app_configs():
        if not module_has_submodule(app_config.module, "tasks"):
            continue
        module = import_module(f"{app_config.name}.tasks")
        for name, value in vars(module).items():
            if (
                isinstance(value, TaskWrapper)
                and issubclass(value.task_class, PeriodicTask)
                # A task imported from another module is listed under its own.
                and value.task_class.__module__ == module.__name__
                and name not in _INFRA_ONLY_PERIODIC_TASKS
            ):
                found.append((f"{module.__name__}.{name}", value))
    return found


def _format_summary(result: Any) -> str:
    """Render a task's return value as a ``key=value key=value`` string.

    Tasks that return ``None`` (most legacy tasks) yield ``""`` —
    caller appends nothing to the status line. Anything that isn't a
    ``dict`` falls back to ``repr(result)`` for visibility; this
    branch shouldn't fire under the documented convention but keeps
    the formatter total in case a task evolves and returns a list /
    namedtuple / dataclass before this helper is updated.
    """
    if result is None:
        return ""
    if isinstance(result, dict):
        return " ".join(f"{k}={v}" for k, v in result.items())
    return repr(result)


class Command(BaseCommand):
    help = "Run every Huey periodic task synchronously, once. Dev-only."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--only",
            action="append",
            default=None,
            help=(
                "Only run task(s) with the given name (without the module "
                "prefix). Can be given multiple times. Mutually exclusive "
                "with --skip."
            ),
        )
        parser.add_argument(
            "--skip",
            action="append",
            default=None,
            help=(
                "Skip task(s) with the given name. Can be given multiple "
                "times. Mutually exclusive with --only."
            ),
        )

    def handle(self, *args: Any, **options: Any) -> None:
        only = set(options.get("only") or [])
        skip = set(options.get("skip") or [])
        if only and skip:
            raise CommandError("--only and --skip are mutually exclusive")

        tasks = periodic_tasks()
        known = {dotted_name.rsplit(".", 1)[1] for dotted_name, _ in tasks}
        unknown = sorted((only | skip) - known)
        if unknown:
            raise CommandError(
                f"Unknown periodic task(s): {', '.join(unknown)}. "
                f"Known: {', '.join(sorted(known))}"
            )

        ran = 0
        failed = 0
        for dotted_name, task in tasks:
            name = dotted_name.rsplit(".", 1)[1]
            if only and name not in only:
                continue
            if name in skip:
                self.stdout.write(f"  [skip] {dotted_name}")
                continue

            started = time.monotonic()
            try:
                # ``call_local()`` is Huey's in-process invocation — runs the
                # underlying function directly with full Django context. No
                # worker, no broker.
                result = task.call_local()
            except Exception:
                elapsed_ms = int((time.monotonic() - started) * 1000)
                self.stderr.write(
                    self.style.ERROR(f"  [FAIL] {dotted_name} ({elapsed_ms} ms)")
                )
                self.stderr.write(traceback.format_exc())
                failed += 1
                continue

            elapsed_ms = int((time.monotonic() - started) * 1000)
            summary = _format_summary(result)
            line = f"  [ok]   {dotted_name} ({elapsed_ms} ms)"
            if summary:
                line += f"  → {summary}"
            self.stdout.write(self.style.SUCCESS(line))
            ran += 1

        self.stdout.write("")
        summary = f"Ran {ran} task(s); {failed} failed."
        if failed:
            raise CommandError(summary)
        self.stdout.write(self.style.SUCCESS(summary))
