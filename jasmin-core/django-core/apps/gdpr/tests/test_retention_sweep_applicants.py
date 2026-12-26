"""The retention sweep on rejected applicants and trial members who never joined:
six months after the rejection or the end of the trial, ten years for whoever
was charged or paid for a share, and nobody who still waits for an answer."""

from __future__ import annotations

import datetime
from decimal import Decimal
from unittest import mock

import pytest
import time_machine
from django.utils import timezone

from apps.commissioning.models import CoopShare, Member, MemberLoan, UserInvitation
from apps.commissioning.models.choices import InvitationStatus
from apps.commissioning.services.member_service import MemberService
from apps.commissioning.tests.factories import (
    CoopShareFactory,
    JasminUserFactory,
    MemberFactory,
    SubscriptionFactory,
)
from apps.gdpr.services.lapsed_applicants import lapsed_applicants
from apps.gdpr.tasks import (
    _erase_if_still_due,
    _retention_cutoff,
    _run_for_current_schema,
)
from apps.payments.constants import ChargeStatus
from apps.payments.models import ChargeSchedule

LONG_AGO = datetime.datetime(2026, 1, 12, 12, 0, tzinfo=datetime.UTC)
# Six months before the sweep's Monday, 2026-09-07.
CUTOFF = datetime.date(2026, 3, 7)
# Sundays on either side of it.
ENDED, STILL_RECENT = datetime.date(2026, 3, 1), datetime.date(2026, 3, 8)
TEN_YEARS_ON = datetime.datetime(2036, 3, 10, 3, 0, tzinfo=datetime.UTC)


@pytest.fixture(autouse=True)
def _frozen_clock():
    with time_machine.travel(
        datetime.datetime(2026, 9, 7, 3, 0, tzinfo=datetime.UTC), tick=False
    ):
        yield


def _noon(day: datetime.date) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time(12, 0)))


def _member(**fields) -> Member:
    values = {
        "member_number": None,
        "entry_date": None,
        "created_at": LONG_AGO,
        **fields,
    }
    return MemberFactory(**values)


def _rejected(on: datetime.date = CUTOFF, **fields) -> Member:
    return _member(admin_rejected_at=_noon(on), admin_confirmed=False, **fields)


def _trial(**fields) -> Member:
    values = {"admin_confirmed": True, "admin_confirmed_at": LONG_AGO, **fields}
    return _member(is_trial=True, **values)


def _subscribe(member: Member, ends: datetime.date = ENDED, **fields):
    values = {
        "is_trial": True,
        "admin_confirmed": True,
        "admin_confirmed_at": LONG_AGO,
        "created_at": LONG_AGO,
        **fields,
    }
    return SubscriptionFactory(
        member=member,
        valid_from=datetime.date(2026, 1, 19),
        valid_until=ends,
        **values,
    )


def _charge(subscription, amount: str, status=ChargeStatus.PAID) -> None:
    ChargeSchedule.objects.create(
        member=subscription.member,
        subscription=subscription,
        period_start=subscription.valid_from,
        period_end=subscription.valid_until,
        due_date=subscription.valid_from,
        expected_amount=Decimal(amount),
        status=status,
    )


def _sweep() -> tuple[int, int]:
    return _run_for_current_schema(_retention_cutoff())


def _erased(member: Member) -> bool:
    member.refresh_from_db()
    return member.first_name == "Gelöscht" and not member.email


@pytest.mark.django_db
@pytest.mark.usefixtures("tenant")
class TestRejectedApplicants:
    @pytest.mark.parametrize(
        ("rejected_on", "erased"),
        [(CUTOFF, True), (CUTOFF + datetime.timedelta(days=1), False)],
    )
    def test_six_months_after_the_rejection(self, rejected_on, erased):
        member = _rejected(rejected_on)

        assert _sweep() == (int(erased), 0)

        assert _erased(member) is erased

    def test_their_login_goes_too(self):
        user = JasminUserFactory(email="declined@example.com")
        _rejected(user=user)

        _sweep()

        user.refresh_from_db()
        assert user.email.endswith("@deleted.invalid")

    def test_a_reopened_application_stays(self):
        member = _rejected()
        MemberService.reopen_application(member)

        assert _sweep() == (0, 0)

        assert not _erased(member)

    def test_an_application_reopened_during_the_sweep_stays(self):
        member = _rejected()
        due = lapsed_applicants()
        assert list(due) == [member]
        MemberService.reopen_application(Member.objects.get(pk=member.pk))

        assert _erase_if_still_due(member, due.all()) is None

        assert not _erased(member)

    def test_an_unpaid_share_request_goes_with_them(self):
        member = _rejected()
        CoopShareFactory(member=member)

        assert _sweep() == (1, 0)

        assert not CoopShare.objects.filter(member=member).exists()

    def test_a_paid_share_request_keeps_them_for_ten_years(self):
        member = _rejected()
        CoopShareFactory(member=member, paid_at=LONG_AGO)

        assert _sweep() == (0, 0)

        with time_machine.travel(TEN_YEARS_ON, tick=False):
            assert _sweep() == (0, 1), "the farm still owes the money back"

    def test_a_share_paid_back_is_settled_after_ten_years(self):
        member = _rejected()
        share = CoopShareFactory(member=member, paid_at=LONG_AGO, paid_back_date=ENDED)

        assert _sweep() == (0, 0)

        with time_machine.travel(TEN_YEARS_ON, tick=False):
            assert _sweep() == (1, 0)

        share.refresh_from_db()
        assert share.cancelled_effective_at == ENDED
        assert share.payback_due_date is None

    @pytest.mark.parametrize(
        ("applied", "erased"),
        [(CUTOFF - datetime.timedelta(days=1), True), (CUTOFF, False)],
        ids=["before-the-rejection", "after-it"],
    )
    def test_only_a_subscription_requested_since_keeps_them(self, applied, erased):
        member = _rejected(CUTOFF - datetime.timedelta(days=1))
        Member.objects.filter(pk=member.pk).update(
            admin_rejected_at=_noon(CUTOFF - datetime.timedelta(days=1))
            + datetime.timedelta(hours=1)
        )
        _subscribe(
            member,
            admin_confirmed=False,
            admin_confirmed_at=None,
            created_at=_noon(applied),
        )

        assert _sweep() == (int(erased), 0)

    @pytest.mark.parametrize(
        ("invited_on", "status", "erased"),
        [
            (STILL_RECENT, InvitationStatus.SENT, False),
            (ENDED, InvitationStatus.SENT, True),
            (ENDED, InvitationStatus.ACCEPTED, False),
            (LONG_AGO.date(), InvitationStatus.ACCEPTED, True),
        ],
        ids=["lately", "never-answered", "accepted", "accepted-before-the-rejection"],
    )
    def test_an_applicant_invited_again(self, invited_on, status, erased):
        """One who accepted stays rejected while their shares are missing."""
        member = _rejected(datetime.date(2026, 2, 2))
        UserInvitation.objects.create(
            member=member,
            email="again@example.com",
            status=status,
            created_at=_noon(invited_on),
        )

        assert _sweep() == (int(erased), 0)

        assert _erased(member) is erased


@pytest.mark.django_db
@pytest.mark.usefixtures("tenant")
class TestTrialMembers:
    @pytest.mark.parametrize(("ends", "erased"), [(ENDED, True), (STILL_RECENT, False)])
    def test_six_months_after_the_last_subscription(self, ends, erased):
        member = _trial()
        _subscribe(member, ends=ends)

        assert _sweep() == (int(erased), 0)

        assert _erased(member) is erased

    def test_a_cancelled_term_ends_with_the_cancellation(self):
        member = _trial()
        _subscribe(
            member,
            ends=datetime.date(2026, 6, 28),
            cancelled_at=LONG_AGO,
            cancelled_effective_at=ENDED,
        )

        assert _sweep() == (1, 0)

    def test_a_cancelled_trial_membership_counts_from_the_exit(self):
        recent = _trial(cancelled_at=LONG_AGO, cancelled_effective_at=STILL_RECENT)
        over = _trial(cancelled_at=LONG_AGO, cancelled_effective_at=ENDED)

        assert _sweep() == (1, 0)

        assert _erased(over)
        assert not _erased(recent)

    @pytest.mark.parametrize(
        ("since", "erased"), [(LONG_AGO, True), (_noon(STILL_RECENT), False)]
    )
    def test_without_a_subscription_from_the_admission(self, since, erased):
        member = _trial(admin_confirmed_at=since)

        assert _sweep() == (int(erased), 0)

        assert _erased(member) is erased

    def test_a_record_entered_lately_stays(self):
        """An old trial the office has only just entered."""
        _subscribe(_trial(created_at=_noon(STILL_RECENT)))

        assert _sweep() == (0, 0)

    @pytest.mark.parametrize(
        "fields",
        [
            {"admin_confirmed": False, "admin_confirmed_at": None},
            {"on_waiting_list": True},
            {"is_trial": False},
        ],
        ids=["undecided", "waiting-list", "full-member"],
    )
    def test_who_is_not_a_lapsed_trial_stays(self, fields):
        member = _trial()
        Member.objects.filter(pk=member.pk).update(**fields)

        assert _sweep() == (0, 0)

    def test_requested_shares_keep_them(self):
        CoopShareFactory(member=_trial())

        assert _sweep() == (0, 0)

    def test_an_undecided_subscription_keeps_them(self):
        member = _trial()
        ended = _subscribe(member)
        _subscribe(
            member,
            admin_confirmed=False,
            admin_confirmed_at=None,
            share_type_variation=ended.share_type_variation,
            default_delivery_station_day=ended.default_delivery_station_day,
            payment_cycle=ended.payment_cycle,
        )

        assert _sweep() == (0, 0)

    def test_a_subscription_declined_lately_keeps_them(self):
        member = _trial()
        _subscribe(
            member,
            admin_confirmed=False,
            admin_confirmed_at=None,
            admin_rejected_at=_noon(STILL_RECENT),
        )

        assert _sweep() == (0, 0)

    def test_an_unpaid_share_request_cancelled_with_the_exit_goes_too(self):
        member = _trial(cancelled_at=LONG_AGO, cancelled_effective_at=ENDED)
        CoopShareFactory(
            member=member,
            cancelled_at=LONG_AGO,
            cancelled_effective_at=ENDED,
            payback_due_date=ENDED,
        )

        assert _sweep() == (1, 0)

        assert not CoopShare.objects.filter(member=member).exists()

    def test_a_loan_keeps_them(self):
        MemberLoan.objects.create(
            member=_trial(), amount=100, interest_rate=0, start_date=ENDED
        )

        assert _sweep() == (0, 0)


@pytest.mark.django_db
@pytest.mark.usefixtures("tenant")
class TestCharges:
    @pytest.mark.parametrize(
        ("amount", "status", "erased"),
        [
            ("25.00", ChargeStatus.PAID, False),
            ("25.00", ChargeStatus.FAILED, False),
            ("25.00", ChargeStatus.WAIVED, True),
            # This farm has collected nothing through jasmin.
            ("25.00", ChargeStatus.PLANNED, True),
            ("0.00", ChargeStatus.PLANNED, True),
        ],
    )
    def test_a_charge_keeps_a_trial_member(self, amount, status, erased):
        member = _trial()
        _charge(_subscribe(member), amount, status)

        assert _sweep() == (int(erased), 0)

        assert _erased(member) is erased

    def test_a_planned_charge_keeps_them_at_a_farm_that_bills_here(self):
        billed, planned = _trial(), _trial()
        subscription = _subscribe(billed)
        _charge(subscription, "25.00")
        _charge(
            _subscribe(
                planned,
                share_type_variation=subscription.share_type_variation,
                default_delivery_station_day=subscription.default_delivery_station_day,
                payment_cycle=subscription.payment_cycle,
            ),
            "25.00",
            ChargeStatus.PLANNED,
        )

        assert _sweep() == (0, 0)

    def test_for_ten_years(self):
        member = _trial()
        _charge(_subscribe(member), "25.00")

        with time_machine.travel(TEN_YEARS_ON, tick=False):
            assert _sweep() == (1, 0)


@pytest.mark.django_db
@pytest.mark.usefixtures("tenant")
def test_onboarding_mode_erases_no_applicant():
    member = _rejected()

    with mock.patch("apps.gdpr.tasks.onboarding_mode_enabled", return_value=True):
        assert _sweep() == (0, 0)

    assert not _erased(member)


@pytest.mark.django_db
@pytest.mark.usefixtures("tenant")
class TestRegularSubscribers:
    def test_they_are_customers_kept_for_ten_years(self):
        """Subscribing leaves the membership a trial until the cooperative shares
        come, and a farm that collects outside jasmin has no charge to show."""
        member = _trial()
        _subscribe(member, is_trial=False)

        assert _sweep() == (0, 0)

        with time_machine.travel(TEN_YEARS_ON, tick=False):
            assert _sweep() == (1, 0)
        assert _erased(member)
