"""``backups/restore.sh`` reads with its own SQL which billing runs and documents
a database has sent out. The query has to know the tables' columns and leave out
drafts and names."""

from __future__ import annotations

import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from django.db import connection

from apps.commissioning.tests.factories import (
    DeliveryNoteResellerFactory,
    InvoiceResellerFactory,
)
from apps.payments.constants import PaymentMethodOptions
from apps.payments.models import BillingRun, BillingRunStatus

RESTORE_SH = Path(__file__).resolve().parents[5] / "backups" / "restore.sh"
DAY = datetime.date(2026, 4, 6)


def _billing_run(status: str) -> BillingRun:
    return BillingRun.objects.create(
        period_start=datetime.date(2026, 4, 1),
        period_end=datetime.date(2026, 4, 30),
        collection_date=DAY,
        payment_method=PaymentMethodOptions.SEPA_DIRECT_DEBIT,
        status=status,
        total_amount=Decimal("25.00"),
        charge_count=1,
    )


def _finalized(document, **numbering):
    type(document).objects.filter(pk=document.pk).update(
        is_finalized=True,
        finalized_at=datetime.datetime(2026, 4, 6, 9, 30, tzinfo=datetime.UTC),
        **numbering,
    )
    return document


def _lines_sent_out(schema_name: str) -> list[str]:
    """What the script prints for this tenant. psql runs each statement the
    first query returns (\\gexec); here the test does."""
    if not RESTORE_SH.is_file():
        pytest.skip("backups/restore.sh is not in this checkout")
    script = RESTORE_SH.read_text()
    start = script.index("SELECT format(source.query")
    query = script[start : script.index("\\gexec", start)]
    lines: list[str] = []
    with connection.cursor() as cursor:
        cursor.execute(query)
        statements = [row[0] for row in cursor.fetchall()]
        for statement in statements:
            cursor.execute(statement)
            lines.extend(row[0] for row in cursor.fetchall())
    return [line for line in lines if line.startswith(f"{schema_name}: ")]


@pytest.mark.django_db
def test_it_lists_what_was_sent_out_and_no_draft(tenant):
    before = set(_lines_sent_out(tenant.schema_name))
    exported = _billing_run(BillingRunStatus.EXPORTED)
    draft = _billing_run(BillingRunStatus.DRAFT)
    invoice = _finalized(InvoiceResellerFactory(date=DAY), prefix="RE", number=7001)
    InvoiceResellerFactory(date=DAY)
    _finalized(DeliveryNoteResellerFactory(date=DAY), prefix="", number=7002)

    lines = set(_lines_sent_out(tenant.schema_name)) - before

    assert len(lines) == 3
    [run] = [line for line in lines if "billing run" in line]
    assert exported.pk in run
    assert "collection date 2026-04-06" in run
    assert "1 charges, 25.00 EUR" in run
    assert not any(draft.pk in line for line in lines)
    farm = tenant.schema_name
    assert (
        f"{farm}: invoice, finalized 2026-04-06 09:30 UTC: RE-7001 of 2026-04-06"
        in lines
    )
    assert (
        f"{farm}: delivery note, finalized 2026-04-06 09:30 UTC: 7002 of 2026-04-06"
        in lines
    )
    assert not any(str(invoice.reseller) in line for line in lines)
