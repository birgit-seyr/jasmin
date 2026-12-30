"""The files of accounting documents past their retention, for the sweep."""

from __future__ import annotations

import logging

from django.db import transaction
from django.db.models import Model, Q, QuerySet

from apps.commissioning.models import DeliveryNoteReseller, InvoiceReseller
from apps.payments.models import BillingRun
from apps.shared.ops_alerts import alert_operator
from apps.shared.retention import ACCOUNTING_FILE_RETENTION_YEARS, end_of_year_cutoff

log = logging.getLogger("gdpr")


def delete_expired_files(tenant) -> int:
    """Delete the SEPA files of billing runs and the PDF and XML files of
    resellers' invoices and delivery notes past their retention, for everyone,
    erased or not. The rows stay. Returns the number of files deleted.

    A document finalized after its date counts from the later of the two, and
    one without a date keeps its file: its age is unknown. A failure is logged
    per row and doesn't stop the others; the operator gets one email listing
    them, at most once a day.
    """
    cutoff = end_of_year_cutoff(ACCOUNTING_FILE_RETENTION_YEARS)
    document_expired = Q(date__lte=cutoff) & (
        Q(finalized_at__isnull=True) | Q(finalized_at__date__lte=cutoff)
    )
    failed: list[str] = []
    deleted = (
        _delete_files(
            BillingRun.objects.filter(collection_date__lte=cutoff),
            ("sepa_xml_export",),
            failed,
        )
        + _delete_files(
            InvoiceReseller.objects.filter(document_expired),
            ("file", "xml_file"),
            failed,
        )
        + _delete_files(
            DeliveryNoteReseller.objects.filter(document_expired), ("file",), failed
        )
    )
    if failed:
        alert_operator(
            f"{tenant.name}: files of {len(failed)} old document(s) not deleted",
            f"Tenant '{tenant.name}' (schema {tenant.schema_name}): deleting the "
            "files of these billing runs, invoices or delivery notes past their "
            f"retention raised an error: {', '.join(failed)}. The huey container's "
            "log (docker compose logs huey) holds each traceback as "
            "gdpr.expired_file_delete_failed; the sweep tries them again every "
            "night.",
            throttle_key=f"gdpr.expired_files_failed:{tenant.schema_name}",
            throttle_seconds=20 * 3600,
        )
    return deleted


def _delete_files[DocumentT: Model](
    rows: QuerySet[DocumentT], field_names: tuple[str, ...], failed: list[str]
) -> int:
    """Delete the files ``field_names`` hold on ``rows`` and empty the columns,
    adding each row it raised for to ``failed``; returns the number of files."""
    has_file = Q()
    for field_name in field_names:
        has_file |= Q(**{f"{field_name}__gt": ""})
    deleted = 0
    for row in rows.filter(has_file).only("pk", *field_names).iterator():
        row_name = f"{row._meta.model_name} {row.pk}"
        try:
            for field_name in field_names:
                deleted += _delete_file(rows.model, row, field_name, row_name)
        except Exception:
            log.exception("gdpr.expired_file_delete_failed row=%s", row_name)
            failed.append(row_name)
    return deleted


def _delete_file(model: type[Model], row: Model, field_name: str, row_name: str) -> int:
    """Empty the column and delete its file in one transaction, the file last:
    should either fail, the row still names the file and the next night tries
    again. Returns 1, or 0 when there was no file.

    A row whose file isn't found keeps its column: the media folder may only be
    unavailable, and the column is the one place that names the file."""
    stored = getattr(row, field_name)
    if not stored:
        return 0
    if not stored.storage.exists(stored.name):
        log.warning(
            "gdpr.expired_file_missing row=%s field=%s file=%s",
            row_name,
            field_name,
            stored.name,
        )
        return 0
    with transaction.atomic():
        # Not ``save()``, whose validation could refuse an old row.
        model._default_manager.filter(pk=row.pk).update(**{field_name: ""})
        stored.delete(save=False)
    log.info("gdpr.expired_file_deleted row=%s field=%s", row_name, field_name)
    return 1
