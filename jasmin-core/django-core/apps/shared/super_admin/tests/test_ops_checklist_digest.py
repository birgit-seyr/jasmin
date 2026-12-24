"""The weekly email of overdue ops checklist items."""

from __future__ import annotations

import datetime

import pytest
from django.utils import timezone
from django_tenants.utils import schema_context

from apps.shared.super_admin.models import OpsChecklistItem
from apps.shared.super_admin.tasks import email_overdue_ops_items


@pytest.fixture
def overdue_item(_tenant_schema):
    with schema_context("public"):
        item = OpsChecklistItem.objects.create(
            kind="custom",
            title="Digest test item",
            description="On the host:\n  sudo do-the-thing\nThen check it worked.",
            interval_days=1,
        )
        OpsChecklistItem.objects.filter(pk=item.pk).update(
            created_at=timezone.now() - datetime.timedelta(days=10)
        )
    yield item
    with schema_context("public"):
        OpsChecklistItem.objects.filter(pk=item.pk).delete()


@pytest.mark.django_db
class TestOverdueDigest:
    def test_carries_the_whole_runbook_of_an_overdue_item(
        self, overdue_item, mailoutbox, django_capture_on_commit_callbacks
    ):
        with (
            schema_context("public"),
            django_capture_on_commit_callbacks(execute=True),
        ):
            email_overdue_ops_items.call_local()

        assert len(mailoutbox) == 1
        assert "- Digest test item\n    last run: never\n" in mailoutbox[0].body
        assert (
            "    runbook:\n"
            "      On the host:\n"
            "        sudo do-the-thing\n"
            "      Then check it worked.\n"
        ) in mailoutbox[0].body
