"""``POST /api/commissioning/members/{id}/correct_exit_date/`` — the office moves
the exit date of a cancelled membership that was entered wrongly.

The shares cancelled with the membership move along, with the retention their
payback due date was computed with. Everything settled apart from the exit —
shares cancelled earlier, shares given to another member — stays. Subscriptions
past an earlier date block it, or end with it on ``force``.
"""

from __future__ import annotations

import datetime
from unittest import mock

import pytest
import time_machine
from auditlog.models import LogEntry
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.commissioning.models import (
    CoopShare,
    CoopShareTransfer,
    Member,
    ShareDelivery,
    Subscription,
)
from apps.commissioning.services.coop_share_service import CoopShareService
from apps.commissioning.services.member_cancellation import (
    cancel_member_with_coop_shares,
)
from apps.commissioning.services.subscription_service import SubscriptionService
from apps.commissioning.tests.factories import (
    CoopShareFactory,
    MemberFactory,
    SubscriptionFactory,
)
from apps.shared.tenants.models import TenantSettings

ENTRY_DATE = datetime.date(2024, 1, 8)
PAID_AT = datetime.datetime(2024, 2, 1, 9, 0, tzinfo=datetime.UTC)
EXIT_DATE = datetime.date(2026, 12, 31)


def _correct(client: APIClient, member: Member, exit_date: datetime.date, **body):
    return client.post(
        reverse("member-correct-exit-date", kwargs={"pk": member.pk}),
        {"effective_at": exit_date.isoformat(), **body},
        format="json",
    )


def _cancel(member: Member, exit_date: datetime.date = EXIT_DATE) -> None:
    cancel_member_with_coop_shares(
        member, cancelled_effective_at=exit_date, notify=False
    )
    member.refresh_from_db()


def _settings(tenant, **kwargs) -> TenantSettings:
    return TenantSettings.objects.create(
        tenant=tenant,
        valid_from=timezone.now() - datetime.timedelta(seconds=1),
        **kwargs,
    )


def _logged_change(row, field: str) -> list[str]:
    entry = (
        LogEntry.objects.get_for_object(row)
        .filter(action=LogEntry.Action.UPDATE)
        .latest("timestamp")
    )
    return entry.changes_dict[field]


@pytest.fixture
def member(tenant) -> Member:
    return MemberFactory(entry_date=ENTRY_DATE)


@pytest.mark.django_db
class TestCorrectingAnExitDate:
    def test_the_member_and_the_shares_of_the_exit_move(
        self, api_client, tenant, member
    ):
        """Paid and unpaid shares keep the six months of retention they were
        cancelled with, although the setting has changed since."""
        paid = CoopShareFactory(member=member, paid_at=PAID_AT)
        unpaid = CoopShareFactory(member=member)
        settings = _settings(
            tenant, retention_period_cancelled_members_coop_shares_in_months=6
        )
        _cancel(member)
        cancelled_at = member.cancelled_at
        settings.retention_period_cancelled_members_coop_shares_in_months = 24
        settings.save()

        resp = _correct(api_client, member, datetime.date(2027, 12, 31))

        assert resp.status_code == 200, resp.data
        assert resp.data["cancelled_effective_at"] == "2027-12-31"
        member.refresh_from_db()
        assert member.cancelled_effective_at == datetime.date(2027, 12, 31)
        assert member.cancelled_at == cancelled_at
        for share in (paid, unpaid):
            share.refresh_from_db()
            assert share.cancelled_effective_at == datetime.date(2027, 12, 31)
            assert share.payback_due_date == datetime.date(2028, 6, 30)
            assert share.cancelled_at == cancelled_at

    def test_shares_cancelled_earlier_keep_their_dates(self, api_client, member):
        """Even a paid-back one, which doesn't block the correction either."""
        earlier = CoopShareFactory(member=member, paid_at=PAID_AT)
        CoopShare.objects.filter(pk=earlier.pk).update(
            cancelled_at=datetime.datetime(2025, 3, 3, 9, 0, tzinfo=datetime.UTC),
            cancelled_effective_at=datetime.date(2025, 3, 31),
            payback_due_date=datetime.date(2025, 9, 30),
            paid_back_date=datetime.date(2025, 10, 1),
        )
        CoopShareFactory(member=member, paid_at=PAID_AT)
        _cancel(member)

        resp = _correct(api_client, member, datetime.date(2026, 6, 30))

        assert resp.status_code == 200, resp.data
        earlier.refresh_from_db()
        assert earlier.cancelled_effective_at == datetime.date(2025, 3, 31)
        assert earlier.payback_due_date == datetime.date(2025, 9, 30)

    def test_both_changes_are_in_the_audit_log_and_no_email_goes_out(
        self, api_client, member
    ):
        share = CoopShareFactory(member=member, paid_at=PAID_AT)
        _cancel(member)

        with mock.patch(
            "apps.commissioning.services.member_email.schedule_member_email"
        ) as schedule_email:
            resp = _correct(api_client, member, datetime.date(2026, 6, 30))

        assert resp.status_code == 200, resp.data
        schedule_email.assert_not_called()
        for row in (member, share):
            assert _logged_change(row, "cancelled_effective_at") == [
                "2026-12-31",
                "2026-06-30",
            ]

    def test_a_member_who_has_not_cancelled_is_refused(self, api_client, member):
        resp = _correct(api_client, member, EXIT_DATE)

        assert resp.status_code == 409, resp.data
        assert resp.data["code"] == "member.not_cancelled"
        member.refresh_from_db()
        assert member.cancelled_effective_at is None

    def test_a_paid_back_share_of_the_exit_blocks_it(self, api_client, member):
        paid_back = CoopShareFactory(member=member, paid_at=PAID_AT)
        open_share = CoopShareFactory(member=member, paid_at=PAID_AT)
        _cancel(member)
        CoopShare.objects.filter(pk=paid_back.pk).update(
            paid_back_date=datetime.date(2027, 1, 4)
        )

        resp = _correct(api_client, member, datetime.date(2027, 6, 30))

        assert resp.status_code == 409, resp.data
        assert resp.data["code"] == "member.exit_shares_paid_back"
        for row in (member, open_share):
            row.refresh_from_db()
            assert row.cancelled_effective_at == EXIT_DATE

    def test_a_date_before_the_entry_date_is_refused(self, api_client, member):
        _cancel(member)

        resp = _correct(api_client, member, ENTRY_DATE - datetime.timedelta(days=1))

        assert resp.status_code == 400, resp.data
        member.refresh_from_db()
        assert member.cancelled_effective_at == EXIT_DATE

    def test_the_date_is_required(self, api_client, member):
        _cancel(member)

        resp = api_client.post(
            reverse("member-correct-exit-date", kwargs={"pk": member.pk}),
            {},
            format="json",
        )

        assert resp.status_code == 400, resp.data
        assert resp.data["code"] == "member.cancel.effective_at_required"

    def test_a_member_can_t_correct_their_own_exit(self, member_user, member):
        Member.objects.filter(pk=member.pk).update(user=member_user)
        _cancel(member)
        client = APIClient()
        client.force_authenticate(user=member_user)

        resp = _correct(client, member, datetime.date(2026, 6, 30))

        assert resp.status_code == 403
        member.refresh_from_db()
        assert member.cancelled_effective_at == EXIT_DATE


@pytest.mark.django_db
class TestCorrectingAnExitAroundATransfer:
    def test_a_date_before_a_transfer_is_refused(self, api_client, member):
        transfer_date = datetime.date(2026, 3, 2)
        CoopShareTransfer.objects.create(
            from_member=member,
            to_member=MemberFactory(entry_date=ENTRY_DATE),
            amount_of_coop_shares=1,
            transfer_date=transfer_date,
        )
        _cancel(member)

        refused = _correct(
            api_client, member, transfer_date - datetime.timedelta(days=1)
        )

        assert refused.status_code == 400, refused.data
        assert refused.data["code"] == "member.exit_before_transfer"
        member.refresh_from_db()
        assert member.cancelled_effective_at == EXIT_DATE

        assert _correct(api_client, member, transfer_date).status_code == 200

    @time_machine.travel(datetime.datetime(2026, 4, 6, 12, 0), tick=False)
    def test_shares_a_transfer_settled_keep_its_date(self, api_client, user, tenant):
        giver, receiver = (MemberFactory(entry_date=ENTRY_DATE) for _ in range(2))
        for row in (giver, receiver):
            CoopShareFactory(
                member=row,
                amount_of_coop_shares=3,
                paid_at=PAID_AT,
                admin_confirmed=True,
            )
        Member.objects.filter(pk__in=[giver.pk, receiver.pk]).update(
            admin_confirmed=True
        )
        _settings(tenant, min_number_coop_shares=1, max_number_coop_shares=10)
        transfer_date = datetime.date(2026, 3, 2)
        CoopShareService.transfer(
            from_member=giver,
            to_member=receiver,
            amount=3,
            transfer_date=transfer_date,
            actor=user,
            confirm_member_cancellation=True,
        )

        resp = _correct(api_client, giver, EXIT_DATE)

        assert resp.status_code == 200, resp.data
        giver.refresh_from_db()
        assert giver.cancelled_effective_at == EXIT_DATE
        settled = CoopShare.objects.filter(member=giver)
        assert settled.count() == 2
        for row in settled:
            assert row.cancelled_effective_at == transfer_date
            assert row.payback_due_date is None


@pytest.mark.django_db
class TestCorrectingAnExitWithSubscriptions:
    def _subscription(self, member: Member, **fields) -> Subscription:
        subscription = SubscriptionFactory(member=member)
        Subscription.objects.filter(pk=subscription.pk).update(
            admin_confirmed=True, **fields
        )
        subscription.refresh_from_db()
        return subscription

    def test_a_subscription_past_the_new_date_blocks_it(self, api_client, member):
        """One that ends in the exit week doesn't."""
        subscription = self._subscription(
            member, valid_until=datetime.date(2026, 6, 28)
        )
        cancel_member_with_coop_shares(
            member, cancelled_effective_at=EXIT_DATE, force=True, notify=False
        )

        refused = _correct(api_client, member, datetime.date(2026, 5, 31))

        assert refused.status_code == 400, refused.data
        assert refused.data["code"] == "member.has_active_subscriptions"
        member.refresh_from_db()
        assert member.cancelled_effective_at == EXIT_DATE

        corrected = _correct(api_client, member, datetime.date(2026, 6, 24))

        assert corrected.status_code == 200, corrected.data
        subscription.refresh_from_db()
        assert subscription.valid_until == datetime.date(2026, 6, 28)

    def test_a_notice_past_the_new_date_blocks_it(self, api_client, member):
        self._subscription(
            member,
            valid_until=datetime.date(2026, 11, 1),
            cancelled_at=timezone.now(),
            cancelled_effective_at=datetime.date(2026, 11, 1),
        )
        _cancel(member)

        resp = _correct(api_client, member, datetime.date(2026, 10, 25))

        assert resp.status_code == 400, resp.data
        assert resp.data["code"] == "member.subscription_under_notice"
        assert resp.data["details"] == {"runs_until": "2026-11-01"}

    def test_a_past_exit_moves_back_although_this_week_still_delivers(
        self, api_client, member
    ):
        """An exit in the past ends the subscriptions with the running week, so
        that week's Sunday is no obstacle."""
        this_sunday = datetime.date(2026, 4, 12)
        subscription = self._subscription(
            member,
            valid_until=this_sunday,
            cancelled_at=timezone.now(),
            cancelled_effective_at=this_sunday,
        )
        _cancel(member, datetime.date(2026, 4, 9))

        resp = _correct(api_client, member, datetime.date(2026, 3, 15))

        assert resp.status_code == 200, resp.data
        subscription.refresh_from_db()
        assert subscription.cancelled_effective_at == this_sunday


@pytest.mark.django_db
class TestForcingAnEarlierExitDate:
    """A subscription delivering every Wednesday from this week (ISO week 15) to
    2026-06-28, and an exit recorded for the Sunday of week 22."""

    WRONG_EXIT = datetime.date(2026, 5, 31)
    NEW_EXIT = datetime.date(2026, 4, 22)  # Wednesday of week 17
    NEW_END = datetime.date(2026, 4, 26)

    @pytest.fixture
    def subscription(self, member, user) -> Subscription:
        subscription = SubscriptionFactory(
            member=member,
            valid_from=datetime.date(2026, 4, 6),
            valid_until=datetime.date(2026, 6, 28),
        )
        subscription.confirm(admin_user=user, save=True)
        member.refresh_from_db()
        return subscription

    def _exit_ends_it(self, member: Member) -> None:
        cancel_member_with_coop_shares(
            member, cancelled_effective_at=self.WRONG_EXIT, force=True, notify=False
        )

    def _weeks(self, subscription: Subscription) -> list[int]:
        return sorted(
            ShareDelivery.objects.filter(subscription=subscription).values_list(
                "share__delivery_week", flat=True
            )
        )

    def test_a_subscription_the_exit_ended_is_shortened(
        self, api_client, user, member, subscription
    ):
        share = CoopShareFactory(member=member, paid_at=PAID_AT)
        self._exit_ends_it(member)
        assert self._weeks(subscription) == list(range(15, 23))

        resp = _correct(api_client, member, self.NEW_EXIT, force=True)

        assert resp.status_code == 200, resp.data
        assert resp.data["cancelled_effective_at"] == "2026-04-22"
        share.refresh_from_db()
        assert share.cancelled_effective_at == self.NEW_EXIT
        subscription.refresh_from_db()
        assert subscription.cancelled_effective_at == self.NEW_END
        assert subscription.cancelled_by_id == user.pk
        assert self._weeks(subscription) == [15, 16, 17]

    def test_a_subscription_the_office_ended_before_the_exit_is_shortened(
        self, api_client, user, member, subscription
    ):
        SubscriptionService().cancel_subscription(
            subscription, cancelled_by=user, effective_at=self.WRONG_EXIT
        )
        _cancel(member, self.WRONG_EXIT)

        resp = _correct(api_client, member, self.NEW_EXIT, force=True)

        assert resp.status_code == 200, resp.data
        subscription.refresh_from_db()
        assert subscription.cancelled_effective_at == self.NEW_END
        assert self._weeks(subscription) == [15, 16, 17]

    def test_a_subscription_that_was_to_expire_before_the_exit_is_cancelled(
        self, api_client, member, subscription
    ):
        cancel_member_with_coop_shares(
            member, cancelled_effective_at=EXIT_DATE, force=True, notify=False
        )
        subscription.refresh_from_db()
        assert subscription.cancelled_at is None

        resp = _correct(api_client, member, self.NEW_EXIT, force=True)

        assert resp.status_code == 200, resp.data
        subscription.refresh_from_db()
        assert subscription.cancelled_at is not None
        assert subscription.valid_until == self.NEW_END
        assert self._weeks(subscription) == [15, 16, 17]

    def test_the_recorded_date_ends_a_subscription_the_exit_left_running(
        self, api_client, member, subscription
    ):
        """A forced exit that can't end a subscription goes through all the
        same, so one can still run past the date on record."""
        Member.objects.filter(pk=member.pk).update(
            cancelled_at=timezone.now(), cancelled_effective_at=self.NEW_EXIT
        )

        resp = _correct(api_client, member, self.NEW_EXIT, force=True)

        assert resp.status_code == 200, resp.data
        subscription.refresh_from_db()
        assert subscription.cancelled_at is not None
        assert subscription.valid_until == self.NEW_END
        assert self._weeks(subscription) == [15, 16, 17]

    def test_an_exit_in_the_past_keeps_this_week(
        self, api_client, member, subscription
    ):
        self._exit_ends_it(member)

        resp = _correct(api_client, member, datetime.date(2026, 3, 15), force=True)

        assert resp.status_code == 200, resp.data
        assert resp.data["cancelled_effective_at"] == "2026-03-15"
        subscription.refresh_from_db()
        assert subscription.cancelled_effective_at == datetime.date(2026, 4, 12)
        assert self._weeks(subscription) == [15]

    def test_a_later_date_leaves_the_subscription_alone(
        self, api_client, member, subscription
    ):
        self._exit_ends_it(member)
        subscription.refresh_from_db()
        cancelled_at = subscription.cancelled_at

        resp = _correct(api_client, member, EXIT_DATE, force=True)

        assert resp.status_code == 200, resp.data
        subscription.refresh_from_db()
        assert subscription.cancelled_at == cancelled_at
        assert subscription.cancelled_effective_at == self.WRONG_EXIT
        assert self._weeks(subscription) == list(range(15, 23))

    @pytest.mark.parametrize("body", [{}, {"force": False}, {"force": "false"}])
    def test_without_force_it_is_refused(self, api_client, member, subscription, body):
        self._exit_ends_it(member)

        resp = _correct(api_client, member, self.NEW_EXIT, **body)

        assert resp.status_code == 400, resp.data
        assert resp.data["code"] == "member.subscription_under_notice"
        subscription.refresh_from_db()
        assert subscription.cancelled_effective_at == self.WRONG_EXIT

    def test_nothing_changes_when_a_subscription_can_t_be_ended(
        self, api_client, member, subscription
    ):
        share = CoopShareFactory(member=member, paid_at=PAID_AT)
        self._exit_ends_it(member)

        with mock.patch(
            "apps.commissioning.services.member_cancellation._force_end_subscription",
            side_effect=ValueError("charges"),
        ):
            resp = _correct(api_client, member, self.NEW_EXIT, force=True)

        assert resp.status_code == 409, resp.data
        assert resp.data["code"] == "member.exit_subscriptions_not_ended"
        for row in (member, share, subscription):
            row.refresh_from_db()
            assert row.cancelled_effective_at == self.WRONG_EXIT
