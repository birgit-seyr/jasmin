"""A deletion request is due one month after it was made, and the nightly
sweep emails the operator the requests that have waited three weeks or longer
for the office's decision, at most once a day per tenant.

A request that ended without an erasure loses its IP addresses after 90 days
and is deleted after three years."""

from __future__ import annotations

import datetime
import uuid
from unittest import mock

import pytest
import time_machine
from auditlog.registry import auditlog
from django.core.cache import cache
from django.utils import timezone

from apps.gdpr.models import DeletionLog, DeletionRequest, DeletionRequestState
from apps.gdpr.services.deletion_request_upkeep import (
    alert_on_waiting_deletion_requests,
    prune_deletion_requests,
)
from apps.gdpr.tasks import anonymise_long_cancelled_members

RUN_FOR_SCHEMA = "apps.gdpr.tasks._run_for_current_schema"

# The timestamp that ends a request of each state without an erasure.
ENDED_AT_FIELD = {
    DeletionRequestState.REJECTED: "admin_confirmed_at",
    DeletionRequestState.CANCELLED: "superseded_at",
    DeletionRequestState.EXPIRED: "token_expires_at",
    DeletionRequestState.PENDING_EMAIL: "token_expires_at",
}
REQUESTED_IP = "203.0.113.7"
CONFIRMED_IP = "203.0.113.8"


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


def _noon(year: int, month: int, day: int) -> datetime.datetime:
    return datetime.datetime(year, month, day, 12, 0, tzinfo=datetime.UTC)


def _stamped(user, state: str, **stamps) -> DeletionRequest:
    """A request in ``state`` with both IP addresses and the given columns."""
    deletion_request = _request(user, state=state)
    values = {"requested_ip": REQUESTED_IP, "email_confirmed_ip": CONFIRMED_IP}
    # ``update()`` because saving a new row stamps ``requested_at`` with now.
    DeletionRequest.objects.filter(pk=deletion_request.pk).update(**(values | stamps))
    deletion_request.refresh_from_db()
    return deletion_request


def _ended(user, state: str, ended_at: datetime.datetime, **fields) -> DeletionRequest:
    """A request made a day before it ended without an erasure."""
    stamps = {
        "requested_at": ended_at - datetime.timedelta(days=1),
        ENDED_AT_FIELD[state]: ended_at,
    }
    return _stamped(user, state, **(stamps | fields))


def _ips(deletion_request: DeletionRequest) -> tuple[str | None, str | None]:
    deletion_request.refresh_from_db()
    return deletion_request.requested_ip, deletion_request.email_confirmed_ip


def _exists(deletion_request: DeletionRequest) -> bool:
    return DeletionRequest.objects.filter(pk=deletion_request.pk).exists()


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


@pytest.mark.django_db
class TestPruneDeletionRequests:
    """On 2026-04-06 the three years reach back to 2023-04-06, the 90 days to
    2026-01-06."""

    @pytest.mark.parametrize("state", ENDED_AT_FIELD)
    def test_deletes_a_request_that_ended_three_years_ago(self, tenant, user, state):
        old = _ended(user, state, _noon(2023, 4, 5))

        assert prune_deletion_requests() == (1, 0)

        assert not _exists(old)

    @pytest.mark.parametrize("state", ENDED_AT_FIELD)
    def test_a_younger_request_loses_only_its_ip_addresses(self, tenant, user, state):
        younger = _ended(
            user, state, _noon(2023, 4, 7), admin_rejection_reason="Open invoice."
        )

        assert prune_deletion_requests() == (0, 1)

        assert _ips(younger) == (None, None)
        assert younger.state == state
        assert younger.requested_email == user.email
        assert younger.admin_rejection_reason == "Open invoice."

    @pytest.mark.parametrize("state", ENDED_AT_FIELD)
    def test_the_ip_addresses_go_after_90_days(self, tenant, user, state):
        past = _ended(user, state, _noon(2026, 1, 5))
        recent = _ended(user, state, _noon(2026, 1, 7))

        assert prune_deletion_requests() == (0, 1)

        assert _ips(past) == (None, None)
        assert _ips(recent) == (REQUESTED_IP, CONFIRMED_IP)

    @pytest.mark.parametrize("kept", ["requested_ip", "email_confirmed_ip"])
    def test_one_ip_address_alone_is_emptied_too(self, tenant, user, kept):
        ips = {"requested_ip": None, "email_confirmed_ip": None, kept: REQUESTED_IP}
        request = _ended(user, DeletionRequestState.REJECTED, _noon(2026, 1, 5), **ips)

        assert prune_deletion_requests() == (0, 1)

        assert _ips(request) == (None, None)

    @pytest.mark.parametrize(
        "state",
        [
            DeletionRequestState.PENDING_ADMIN,
            DeletionRequestState.APPROVED,
            DeletionRequestState.EXECUTED,
        ],
    )
    def test_open_and_executed_requests_stay_as_they_are(self, tenant, user, state):
        long_ago = _noon(2020, 3, 2)
        request = _stamped(
            user,
            state,
            requested_at=long_ago,
            token_expires_at=long_ago,
            email_confirmed_at=long_ago,
            admin_confirmed_at=long_ago,
            superseded_at=long_ago,
            executed_at=long_ago,
        )

        assert prune_deletion_requests() == (0, 0)

        assert _ips(request) == (REQUESTED_IP, CONFIRMED_IP)

    @pytest.mark.parametrize(
        "state", [DeletionRequestState.REJECTED, DeletionRequestState.CANCELLED]
    )
    def test_the_end_counts_and_not_the_request(self, tenant, user, state):
        request = _ended(
            user,
            state,
            _noon(2026, 4, 1),
            requested_at=_noon(2022, 3, 1),
            token_expires_at=_noon(2022, 3, 2),
        )

        assert prune_deletion_requests() == (0, 0)

        assert _ips(request) == (REQUESTED_IP, CONFIRMED_IP)

    @pytest.mark.parametrize(
        "state", [DeletionRequestState.REJECTED, DeletionRequestState.CANCELLED]
    )
    def test_a_request_without_the_date_of_its_end_stays(self, tenant, user, state):
        request = _stamped(
            user,
            state,
            requested_at=_noon(2020, 3, 2),
            token_expires_at=_noon(2020, 3, 3),
        )

        assert prune_deletion_requests() == (0, 0)

        assert _ips(request) == (REQUESTED_IP, CONFIRMED_IP)

    def test_a_second_run_finds_nothing(self, tenant, user):
        _ended(user, DeletionRequestState.REJECTED, _noon(2023, 4, 5))
        _ended(user, DeletionRequestState.REJECTED, _noon(2023, 4, 7))

        assert prune_deletion_requests() == (1, 1)
        assert prune_deletion_requests() == (0, 0)

    def test_the_log_of_an_executed_request_stays_linked(self, tenant, user):
        deletion_log = DeletionLog.objects.create(user_email=user.email)
        executed = _stamped(
            user,
            DeletionRequestState.EXECUTED,
            requested_at=_noon(2020, 3, 2),
            admin_confirmed_at=_noon(2020, 3, 3),
            executed_at=_noon(2020, 3, 3),
            deletion_log=deletion_log,
        )
        _ended(user, DeletionRequestState.CANCELLED, _noon(2020, 3, 2))

        assert prune_deletion_requests() == (1, 0)

        executed.refresh_from_db()
        assert executed.deletion_log_id == deletion_log.pk
        assert DeletionLog.objects.filter(pk=deletion_log.pk).exists()

    def test_the_nightly_sweep_prunes(self, tenant, user):
        old = _ended(user, DeletionRequestState.REJECTED, _noon(2023, 4, 5))

        with mock.patch(RUN_FOR_SCHEMA, return_value=(0, 0)):
            anonymise_long_cancelled_members.call_local()

        assert not _exists(old)

    def test_the_audit_log_keeps_no_copy(self):
        """An audit entry would hold the address of every deleted request."""
        assert not auditlog.contains(DeletionRequest)
