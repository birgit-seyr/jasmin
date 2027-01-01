"""Tests for AdminConfirmableMixin — confirm, reject."""

from __future__ import annotations

import pytest

from apps.commissioning.tests.factories import JasminUserFactory, MemberFactory


@pytest.mark.django_db
class TestConfirm:
    def test_sets_confirmed_fields(self, tenant):
        member = MemberFactory()
        admin = JasminUserFactory()

        member.confirm(admin)

        assert member.admin_confirmed is True
        assert member.admin_confirmed_by == admin
        assert member.admin_confirmed_at is not None

    def test_clears_rejection_reason(self, tenant):
        member = MemberFactory()
        admin = JasminUserFactory()
        member.admin_rejection_reason = "Some old reason"

        member.confirm(admin)

        assert member.admin_rejection_reason is None

    def test_save_false_skips_db(self, tenant):
        member = MemberFactory()
        admin = JasminUserFactory()

        member.confirm(admin, save=False)
        member.refresh_from_db()

        # DB should still have the old value
        assert member.admin_confirmed is False


@pytest.mark.django_db
class TestReject:
    def test_sets_rejection_fields(self, tenant):
        member = MemberFactory()
        admin = JasminUserFactory()

        member.reject(admin, reason="Not approved")

        assert member.admin_confirmed is False
        assert member.admin_confirmed_by == admin
        assert member.admin_rejection_reason == "Not approved"

    def test_save_false_skips_db(self, tenant):
        member = MemberFactory()
        admin = JasminUserFactory()

        member.reject(admin, reason="Rejected", save=False)
        member.refresh_from_db()

        assert member.admin_rejection_reason is None
