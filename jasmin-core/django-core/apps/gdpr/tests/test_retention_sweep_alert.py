"""The retention sweep emails the operator: blocked erasures per tenant at most
weekly, failed erasures per tenant at most daily, and a tenant whose sweep
raises through ``for_each_tenant``."""

from __future__ import annotations

import datetime
from unittest import mock

import pytest
from django.core.cache import cache

from apps.commissioning.models import OrganicCertificate
from apps.commissioning.tests.factories import PurchaseFactory, ResellerFactory
from apps.gdpr.services import GDPRService
from apps.gdpr.services.subjects import ErasureSubject
from apps.gdpr.tasks import (
    _delete_certificates_kept_by_erasure,
    anonymise_long_cancelled_members,
)

RUN_FOR_SCHEMA = "apps.gdpr.tasks._run_for_current_schema"


@pytest.fixture(autouse=True)
def _fresh_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.mark.django_db
class TestRetentionSweepAlert:
    def test_blocked_erasures_alert_once_a_week(
        self, tenant, mailoutbox, django_capture_on_commit_callbacks
    ):
        with mock.patch(RUN_FOR_SCHEMA, return_value=(0, 2)):
            with django_capture_on_commit_callbacks(execute=True):
                anonymise_long_cancelled_members.call_local()
            first_run = len(mailoutbox)
            with django_capture_on_commit_callbacks(execute=True):
                anonymise_long_cancelled_members.call_local()

        assert first_run >= 1
        assert len(mailoutbox) == first_run
        assert all("2 ex-member erasure(s) blocked" in m.subject for m in mailoutbox)

    def test_nothing_blocked_sends_nothing(
        self, tenant, mailoutbox, django_capture_on_commit_callbacks
    ):
        with (
            mock.patch(RUN_FOR_SCHEMA, return_value=(3, 0)),
            django_capture_on_commit_callbacks(execute=True),
        ):
            anonymise_long_cancelled_members.call_local()

        assert mailoutbox == []

    def test_failed_erasures_alert_and_are_counted(
        self, tenant, mailoutbox, django_capture_on_commit_callbacks
    ):
        def two_failures(_cutoff, *, failed_member_ids):
            failed_member_ids.extend(["member-a", "member-b"])
            return (0, 0)

        with (
            mock.patch(RUN_FOR_SCHEMA, side_effect=two_failures),
            django_capture_on_commit_callbacks(execute=True),
        ):
            result = anonymise_long_cancelled_members.call_local()

        failed_mails = [
            m for m in mailoutbox if "2 ex-member erasure(s) failed" in m.subject
        ]
        assert failed_mails
        assert "member-a, member-b" in failed_mails[0].body
        assert result["failed"] == 2 * len(failed_mails)

    def test_certificates_that_could_not_be_deleted_alert_once_a_day(
        self, tenant, mailoutbox, django_capture_on_commit_callbacks
    ):
        reseller = ResellerFactory(linked_user=None, is_seller=True)
        GDPRService.anonymize_subject(ErasureSubject.of_reseller(reseller))
        OrganicCertificate.objects.create(
            reseller=reseller,
            certificate_number="C-1",
            valid_from=datetime.date(2010, 1, 4),
        )
        PurchaseFactory(seller=reseller, year=2010, delivery_week=3)

        with mock.patch.object(
            GDPRService,
            "_delete_organic_certificates",
            side_effect=RuntimeError("delete failed"),
        ):
            for _ in range(2):
                with django_capture_on_commit_callbacks(execute=True):
                    assert _delete_certificates_kept_by_erasure(tenant) == 0

        [mail] = mailoutbox
        assert "certificates of 1 erased reseller(s) not deleted" in mail.subject
        assert reseller.pk in mail.body

    @pytest.mark.parametrize(
        "clean_up", ["_delete_certificates_kept_by_erasure", "delete_expired_files"]
    )
    def test_a_clean_up_crash_keeps_the_blocked_alert_and_fails_the_tenant(
        self, tenant, mailoutbox, django_capture_on_commit_callbacks, clean_up
    ):
        with (
            mock.patch(RUN_FOR_SCHEMA, return_value=(0, 2)),
            mock.patch(
                f"apps.gdpr.tasks.{clean_up}",
                side_effect=RuntimeError("clean-up failed"),
            ),
            django_capture_on_commit_callbacks(execute=True),
        ):
            result = anonymise_long_cancelled_members.call_local()

        subjects = [m.subject for m in mailoutbox]
        assert any("2 ex-member erasure(s) blocked" in s for s in subjects)
        assert any(
            "gdpr.retention_sweep:" in s and "tenant(s) failed" in s for s in subjects
        )
        assert result["tenants_scanned"] == 0
        assert result["tenants_failed"] >= 1
