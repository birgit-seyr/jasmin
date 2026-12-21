"""``enqueue_job``: a background job belongs to a tenant schema, and an
exclusive one runs alone of its kind. ``run_job``: a failed job keeps the code
the office's drawer translates."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from django_tenants.utils import get_public_schema_name, schema_context

from apps.notifications.errors import JobAlreadyRunning
from apps.notifications.jobs import enqueue_job, run_job
from apps.notifications.models import BackgroundJob
from core.errors import JasminError


def _task(**kwargs) -> None:
    """Stands in for a Huey task; enqueue_job runs it only on commit."""


@pytest.mark.django_db
class TestEnqueueJob:
    def test_in_a_tenant_schema_queues_the_job(self, tenant):
        job = enqueue_job(kind="test.job", task=_task, task_kwargs={})

        assert BackgroundJob.objects.get(pk=job.pk).status == (
            BackgroundJob.STATUS_QUEUED
        )

    def test_outside_a_tenant_schema_is_refused(self, tenant):
        with (
            schema_context(get_public_schema_name()),
            pytest.raises(RuntimeError, match="outside a tenant schema"),
        ):
            enqueue_job(kind="test.job", task=_task, task_kwargs={})


@pytest.mark.django_db
class TestExclusiveJob:
    """An exclusive job waits for the last one of its kind to end."""

    @pytest.mark.parametrize(
        "status", [BackgroundJob.STATUS_QUEUED, BackgroundJob.STATUS_RUNNING]
    )
    def test_it_is_refused_while_one_of_its_kind_is_open(self, tenant, status):
        BackgroundJob.objects.create(kind="offer.bulk_send", status=status)

        with pytest.raises(JobAlreadyRunning):
            enqueue_job(
                kind="offer.bulk_send", task=_task, task_kwargs={}, exclusive=True
            )

    @pytest.mark.parametrize(
        "status", [BackgroundJob.STATUS_DONE, BackgroundJob.STATUS_FAILED]
    )
    def test_it_starts_once_the_last_one_ended(self, tenant, status):
        BackgroundJob.objects.create(kind="offer.bulk_send", status=status)

        job = enqueue_job(
            kind="offer.bulk_send", task=_task, task_kwargs={}, exclusive=True
        )

        assert job.status == BackgroundJob.STATUS_QUEUED

    def test_a_job_of_another_kind_does_not_hold_it_up(self, tenant):
        BackgroundJob.objects.create(
            kind="invoice.bulk_send", status=BackgroundJob.STATUS_RUNNING
        )

        job = enqueue_job(
            kind="offer.bulk_send", task=_task, task_kwargs={}, exclusive=True
        )

        assert job.status == BackgroundJob.STATUS_QUEUED


class _Refused(JasminError):
    code = "test.refused"


@pytest.mark.django_db
class TestAFailedJob:
    def _run_failing(self, tenant, exc):
        job = BackgroundJob.objects.create(kind="test.job")
        with run_job(tenant.schema_name, job.pk):
            raise exc
        job.refresh_from_db()
        return job

    def test_keeps_a_jasmin_errors_code_and_details(self, tenant):
        job = self._run_failing(
            tenant, _Refused("no stock", details={"article": "Ingwer"})
        )

        assert job.status == BackgroundJob.STATUS_FAILED
        assert job.error_code == "test.refused"
        assert job.error_details == {"article": "Ingwer"}

    def test_keeps_details_holding_a_date_and_a_decimal(self, tenant):
        job = self._run_failing(
            tenant,
            _Refused(
                "too late",
                details={"entry_date": date(2026, 3, 2), "amount": Decimal("1.50")},
            ),
        )

        assert job.status == BackgroundJob.STATUS_FAILED
        assert job.error_code == "test.refused"
        assert job.error_details == {"entry_date": "2026-03-02", "amount": "1.50"}

    def test_any_other_error_gets_the_generic_code(self, tenant):
        job = self._run_failing(tenant, RuntimeError("SMTP said no"))

        assert job.status == BackgroundJob.STATUS_FAILED
        assert job.error == "SMTP said no"
        assert job.error_code == "background_job.failed"
        assert job.error_details is None
