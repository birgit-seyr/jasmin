"""A deletion request is due one month after it was made, and the nightly
sweep emails the operator the requests that have waited three weeks or longer
for the office's decision, at most once a day per tenant."""

from __future__ import annotations

import datetime
import uuid
from unittest import mock

import pytest
import time_machine
from django.core.cache import cache
from django.utils import timezone

from apps.gdpr.models import DeletionRequest, DeletionRequestState
from apps.gdpr.services.deletion_request_upkeep import (
    alert_on_waiting_deletion_requests,
)
from apps.gdpr.tasks import anonymise_long_cancelled_members

RUN_FOR_SCHEMA = "apps.gdpr.tasks._run_for_current_schema"


@pytest.fixture(autouse=True)
def _fresh_cache():
    cache.clear()
    yield
    cache.clear()


def _request(
    user,
    *,
    state: str = DeletionRequestState.PENDING_ADMIN,
    age: datetime.timedelta = datetime.timedelta(0),
) -> DeletionRequest:
    """A request in ``state`` whose ``requested_at`` sits ``age`` ago."""
    deletion_request = DeletionRequest.objects.create(
        user=user,
        requested_email=user.email,
        token=uuid.uuid4(),
        token_expires_at=timezone.now() + datetime.timedelta(hours=24),
        state=state,
    )
    if age:
        DeletionRequest.objects.filter(pk=deletion_request.pk).update(
            requested_at=timezone.now() - age
        )
        deletion_request.refresh_from_db()
    return deletion_request


@pytest.mark.django_db
class TestDeletionRequestDueDate:
    def test_due_one_month_after_the_request(self, tenant, user):
        assert _request(user).due_on == datetime.date(2026, 5, 6)

    @time_machine.travel(datetime.datetime(2026, 1, 31, 12, 0), tick=False)
    def test_a_month_end_is_clamped(self, tenant, user):
        assert _request(user).due_on == datetime.date(2026, 2, 28)

    def test_counts_from_the_local_day(self, tenant, user):
        """22:30 UTC on 6 April is already 7 April in ``TIME_ZONE``."""
        deletion_request = _request(user)
        DeletionRequest.objects.filter(pk=deletion_request.pk).update(
            requested_at=datetime.datetime(2026, 4, 6, 22, 30, tzinfo=datetime.UTC)
        )
        deletion_request.refresh_from_db()

        assert deletion_request.due_on == datetime.date(2026, 5, 7)


@pytest.mark.django_db
class TestWaitingDeletionRequestsAlert:
    def test_a_request_waiting_three_weeks_alerts_the_operator(
        self, tenant, user, mailoutbox, django_capture_on_commit_callbacks
    ):
        deletion_request = _request(user, age=datetime.timedelta(days=22))

        with django_capture_on_commit_callbacks(execute=True):
            waiting = alert_on_waiting_deletion_requests(tenant)

        assert waiting == 1
        [mail] = mailoutbox
        assert "1 deletion request(s) waiting for the office" in mail.subject
        assert f"request {deletion_request.pk}, made on 2026-03-15" in mail.body
        assert "answer due by 2026-04-15" in mail.body
        assert "(OVERDUE)" not in mail.body
        assert user.email not in mail.body

    def test_a_younger_request_sends_nothing(
        self, tenant, user, mailoutbox, django_capture_on_commit_callbacks
    ):
        _request(user, age=datetime.timedelta(days=20))

        with django_capture_on_commit_callbacks(execute=True):
            waiting = alert_on_waiting_deletion_requests(tenant)

        assert waiting == 0
        assert mailoutbox == []

    @pytest.mark.parametrize(
        "state",
        [
            DeletionRequestState.PENDING_EMAIL,
            DeletionRequestState.APPROVED,
            DeletionRequestState.REJECTED,
            DeletionRequestState.EXECUTED,
            DeletionRequestState.CANCELLED,
            DeletionRequestState.EXPIRED,
        ],
    )
    def test_only_requests_waiting_on_the_office_count(
        self, tenant, user, mailoutbox, django_capture_on_commit_callbacks, state
    ):
        _request(user, state=state, age=datetime.timedelta(days=40))

        with django_capture_on_commit_callbacks(execute=True):
            waiting = alert_on_waiting_deletion_requests(tenant)

        assert waiting == 0
        assert mailoutbox == []

    def test_an_overdue_request_is_marked(
        self, tenant, user, mailoutbox, django_capture_on_commit_callbacks
    ):
        _request(user, age=datetime.timedelta(days=40))

        with django_capture_on_commit_callbacks(execute=True):
            alert_on_waiting_deletion_requests(tenant)

        [mail] = mailoutbox
        assert "answer due by 2026-03-25 (OVERDUE)" in mail.body

    def test_alerts_at_most_once_a_day(
        self, tenant, user, mailoutbox, django_capture_on_commit_callbacks
    ):
        _request(user, age=datetime.timedelta(days=22))

        for _ in range(2):
            with django_capture_on_commit_callbacks(execute=True):
                alert_on_waiting_deletion_requests(tenant)

        assert len(mailoutbox) == 1

    def test_the_nightly_sweep_runs_the_check(
        self, tenant, user, mailoutbox, django_capture_on_commit_callbacks
    ):
        _request(user, age=datetime.timedelta(days=22))

        with (
            mock.patch(RUN_FOR_SCHEMA, return_value=(0, 0)),
            django_capture_on_commit_callbacks(execute=True),
        ):
            anonymise_long_cancelled_members.call_local()

        assert any("waiting for the office" in m.subject for m in mailoutbox)
