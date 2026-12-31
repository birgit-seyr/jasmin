"""Tests for calculate_member_dashboard_statistics — the office member snapshot."""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
from dateutil.relativedelta import relativedelta
from django.utils import timezone

from apps.commissioning.services import calculate_member_dashboard_statistics
from apps.commissioning.tests.factories import CoopShareFactory, MemberFactory


@pytest.mark.django_db
class TestMemberDashboardStatistics:
    def test_member_and_coopshare_aggregates(self, tenant):
        today = timezone.localdate()
        entry = datetime.date(2020, 1, 6)

        confirmed = MemberFactory(
            admin_confirmed=True,
            is_active=True,
            entry_date=entry,
            birth_date=today - relativedelta(years=30),
        )
        MemberFactory(admin_confirmed=False, is_active=True, entry_date=entry)
        MemberFactory(
            admin_confirmed=True, is_trial=True, is_active=True, entry_date=entry
        )
        cancelled = MemberFactory(
            admin_confirmed=True,
            entry_date=entry,
            cancelled_at=timezone.now(),
            cancelled_effective_at=today,
        )

        # Live cooperative shares on the confirmed member: 3 paid + confirmed
        # at 100, 2 unpaid + pending at 120 (the share value changed since).
        CoopShareFactory(
            member=confirmed,
            amount_of_coop_shares=Decimal("3"),
            value_one_coop_share=100,
            admin_confirmed=True,
            paid_at=timezone.now(),
        )
        CoopShareFactory(
            member=confirmed,
            amount_of_coop_shares=Decimal("2"),
            value_one_coop_share=120,
            admin_confirmed=False,
            paid_at=None,
        )
        # The cancelled member's share is owed back (payback due, not paid back).
        CoopShareFactory(
            member=cancelled,
            amount_of_coop_shares=Decimal("5"),
            value_one_coop_share=100,
            admin_confirmed=True,
            paid_at=timezone.now(),
            cancelled_at=timezone.now(),
            cancelled_effective_at=today,
            payback_due_date=today,
            paid_back_date=None,
        )

        stats = calculate_member_dashboard_statistics()

        assert stats["total_members"] == 4
        assert stats["confirmed_members"] == 3  # confirmed, trial, cancelled
        assert stats["pending_members"] == 1
        assert stats["trial_members"] == 1
        assert stats["cancelled_members"] == 1
        assert stats["average_age"] == pytest.approx(30.0, abs=0.1)

        # Live shares (cancelled excluded): 3 + 2 = 5.
        assert stats["total_coop_shares"] == 5.0
        assert stats["confirmed_coop_shares"] == 3.0
        assert stats["pending_coop_shares"] == 2.0
        assert stats["paid_coop_shares"] == 3.0
        assert stats["unpaid_coop_shares"] == 2.0
        # The cancelled share is owed back.
        assert stats["payback_due_coop_shares"] == 5.0
        # Each share counted at the value it was subscribed at.
        assert stats["total_coop_shares_value"] == Decimal("540.00")
        assert stats["confirmed_coop_shares_value"] == Decimal("300.00")
        assert stats["pending_coop_shares_value"] == Decimal("240.00")
        assert stats["paid_coop_shares_value"] == Decimal("300.00")
        assert stats["unpaid_coop_shares_value"] == Decimal("240.00")
        assert stats["payback_due_coop_shares_value"] == Decimal("500.00")

    def test_a_rejected_applicant_waits_for_nothing(self, tenant):
        """Neither the applicant nor the shares they asked for count as pending;
        an undecided applicant's do."""
        rejected = MemberFactory(
            admin_confirmed=False, admin_rejected_at=timezone.now()
        )
        undecided = MemberFactory(admin_confirmed=False)
        for member in (rejected, undecided):
            CoopShareFactory(
                member=member,
                amount_of_coop_shares=Decimal("3"),
                value_one_coop_share=100,
                admin_confirmed=False,
                paid_at=None,
            )

        stats = calculate_member_dashboard_statistics()

        assert stats["pending_members"] == 1
        assert stats["total_coop_shares"] == 3.0
        assert stats["pending_coop_shares"] == 3.0
        assert stats["unpaid_coop_shares"] == 3.0
        assert stats["pending_coop_shares_value"] == Decimal("300.00")

    def test_a_rejected_applicants_paid_shares_stay_in_the_paid_figures(self, tenant):
        """The cooperative still holds the money, so the shares are counted as
        paid and in the total, but not as pending."""
        rejected = MemberFactory(
            admin_confirmed=False, admin_rejected_at=timezone.now()
        )
        CoopShareFactory(
            member=rejected,
            amount_of_coop_shares=Decimal("2"),
            value_one_coop_share=100,
            admin_confirmed=False,
            paid_at=timezone.now(),
        )

        stats = calculate_member_dashboard_statistics()

        assert stats["paid_coop_shares"] == 2.0
        assert stats["total_coop_shares"] == 2.0
        assert stats["pending_coop_shares"] == 0.0
        assert stats["unpaid_coop_shares"] == 0.0

    def test_payback_due_value_nets_per_member(self, tenant):
        today = timezone.localdate()
        due = {
            "admin_confirmed": True,
            "paid_at": timezone.now(),
            "cancelled_at": timezone.now(),
            "cancelled_effective_at": today,
            "payback_due_date": today,
            "paid_back_date": None,
        }
        # Gave all three shares away by a transfer: the negative row nets them.
        gave_away = MemberFactory(admin_confirmed=True)
        CoopShareFactory(
            member=gave_away, amount_of_coop_shares=3, value_one_coop_share=100, **due
        )
        CoopShareFactory(
            member=gave_away, amount_of_coop_shares=-3, value_one_coop_share=100, **due
        )
        owed = MemberFactory(admin_confirmed=True)
        CoopShareFactory(
            member=owed, amount_of_coop_shares=2, value_one_coop_share=120, **due
        )

        stats = calculate_member_dashboard_statistics()

        assert stats["payback_due_coop_shares"] == 2.0
        assert stats["payback_due_coop_shares_value"] == Decimal("240.00")

    def test_a_cancelled_share_is_owed_back_only_once_paid(self, tenant):
        today = timezone.localdate()
        share = CoopShareFactory(
            member=MemberFactory(admin_confirmed=True),
            amount_of_coop_shares=2,
            value_one_coop_share=120,
            admin_confirmed=True,
            paid_at=None,
            cancelled_at=timezone.now(),
            cancelled_effective_at=today,
            payback_due_date=today,
        )

        stats = calculate_member_dashboard_statistics()
        assert stats["payback_due_coop_shares"] == 0.0
        assert stats["payback_due_coop_shares_value"] == Decimal("0.00")

        share.paid_at = timezone.now()
        share.save()

        stats = calculate_member_dashboard_statistics()
        assert stats["payback_due_coop_shares"] == 2.0
        assert stats["payback_due_coop_shares_value"] == Decimal("240.00")

    def test_only_memberships_count_as_cancelled(self, tenant):
        """Not an applicant or a trial member whose erasure stamped one."""
        cancelled = {
            "cancelled_at": timezone.now(),
            "cancelled_effective_at": timezone.localdate(),
        }
        MemberFactory(admin_confirmed=False, **cancelled)
        MemberFactory(admin_confirmed=True, is_trial=True, **cancelled)

        assert calculate_member_dashboard_statistics()["cancelled_members"] == 0

    def test_a_departed_trial_member_is_no_trial_member(self, tenant):
        MemberFactory(admin_confirmed=True, is_trial=True)
        MemberFactory(admin_confirmed=True, is_trial=True, cancelled_at=timezone.now())

        assert calculate_member_dashboard_statistics()["trial_members"] == 1

    def test_empty_tenant_is_zeroed(self, tenant):
        stats = calculate_member_dashboard_statistics()
        assert stats["total_members"] == 0
        assert stats["average_age"] == 0.0
        assert stats["total_coop_shares"] == 0.0
        assert stats["payback_due_coop_shares"] == 0.0
        assert stats["total_coop_shares_value"] == Decimal("0.00")
        assert stats["payback_due_coop_shares_value"] == Decimal("0.00")

    def test_endpoint(self, api_client, tenant):
        from django.urls import reverse
        from rest_framework import status

        MemberFactory(admin_confirmed=True, is_active=True)
        resp = api_client.get(reverse("member_dashboard_statistics"))
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["total_members"] == 1
        assert resp.data["confirmed_members"] == 1
