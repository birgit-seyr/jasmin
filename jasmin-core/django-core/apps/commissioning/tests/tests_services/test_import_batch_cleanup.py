"""The weekly sweep of stale import batches (``prune_stale_import_batches``).

Abandoned upload/preview rows are swept once they pass the retention
window. ``APPLIED`` rows never are, at any age: they record which
membership changes actually happened, so they are the audit trail.
"""

from __future__ import annotations

import datetime
from unittest import mock

import pytest
from django.core.files.base import ContentFile
from django.utils import timezone

from apps.commissioning.models import ShareImportBatch
from apps.commissioning.services.scheduled_upkeep import prune_stale_import_batches
from apps.shared.retention import IMPORT_BATCH_RETENTION_DAYS
from apps.shared.tenants.models import Tenant

# The sweep measures its cutoff against the real clock, so the fixtures are
# positioned relative to it rather than at a fixed date.
_STALE = IMPORT_BATCH_RETENTION_DAYS + 1
_FRESH = IMPORT_BATCH_RETENTION_DAYS - 1


def _batch(status: str, *, checksum: str, age_days: int) -> ShareImportBatch:
    return ShareImportBatch.objects.create(
        year=timezone.localdate().year,
        delivery_week=15,
        file_checksum=checksum * 64,
        original_filename=f"{checksum}.csv",
        status=status,
        created_at=timezone.now() - datetime.timedelta(days=age_days),
    )


@pytest.mark.django_db
class TestCleanupStaleImportBatches:
    def test_only_abandoned_rows_past_the_window_are_pruned(self, tenant):
        _batch(ShareImportBatch.STATUS_FAILED, checksum="a", age_days=_STALE)
        _batch(ShareImportBatch.STATUS_PREVIEW_READY, checksum="b", age_days=_STALE)
        _batch(ShareImportBatch.STATUS_FAILED, checksum="c", age_days=_FRESH)
        _batch(ShareImportBatch.STATUS_APPLIED, checksum="d", age_days=_STALE)

        prune_stale_import_batches()

        survivors = set(
            ShareImportBatch.objects.values_list("file_checksum", flat=True)
        )
        assert survivors == {"c" * 64, "d" * 64}

    def test_a_deactivated_tenants_batches_are_pruned_too(self, tenant):
        _batch(ShareImportBatch.STATUS_FAILED, checksum="a", age_days=_STALE)
        Tenant.objects.filter(pk=tenant.pk).update(is_active=False)

        prune_stale_import_batches()

        assert not ShareImportBatch.objects.exists()

    def test_the_uploaded_file_goes_with_its_row(self, tenant, settings, tmp_path):
        settings.MEDIA_ROOT = str(tmp_path)
        pruned = _batch(ShareImportBatch.STATUS_FAILED, checksum="a", age_days=_STALE)
        kept = _batch(ShareImportBatch.STATUS_APPLIED, checksum="b", age_days=_STALE)
        for batch in (pruned, kept):
            batch.file.save("shares.csv", ContentFile(b"year"))
        storage = pruned.file.storage

        prune_stale_import_batches()

        assert not storage.exists(pruned.file.name)
        assert storage.exists(kept.file.name)

    def test_a_batch_applied_during_the_sweep_survives(
        self, tenant, settings, tmp_path
    ):
        settings.MEDIA_ROOT = str(tmp_path)
        for checksum in "ab":
            _batch(
                ShareImportBatch.STATUS_PREVIEW_READY,
                checksum=checksum,
                age_days=_STALE,
            ).file.save("shares.csv", ContentFile(b"year"))
        delete = ShareImportBatch.delete

        def delete_while_the_office_applies_the_other(batch, *args, **kwargs):
            ShareImportBatch.objects.exclude(pk=batch.pk).update(
                status=ShareImportBatch.STATUS_APPLIED
            )
            return delete(batch, *args, **kwargs)

        with mock.patch.object(
            ShareImportBatch,
            "delete",
            autospec=True,
            side_effect=delete_while_the_office_applies_the_other,
        ):
            prune_stale_import_batches()

        survivor = ShareImportBatch.objects.get()
        assert survivor.status == ShareImportBatch.STATUS_APPLIED
        assert survivor.file.storage.exists(survivor.file.name)

    def test_an_applied_batch_survives_however_old(self, tenant):
        _batch(
            ShareImportBatch.STATUS_APPLIED,
            checksum="e",
            age_days=IMPORT_BATCH_RETENTION_DAYS * 10,
        )

        prune_stale_import_batches()

        assert ShareImportBatch.objects.filter(
            status=ShareImportBatch.STATUS_APPLIED
        ).exists()

    @pytest.mark.parametrize(
        "kept_status",
        [
            ShareImportBatch.STATUS_UPLOADED,
            ShareImportBatch.STATUS_VALIDATED,
            ShareImportBatch.STATUS_SUPERSEDED,
        ],
    )
    def test_a_status_outside_the_deletable_set_survives(self, tenant, kept_status):
        _batch(kept_status, checksum="f", age_days=_STALE)

        prune_stale_import_batches()

        assert ShareImportBatch.objects.filter(status=kept_status).exists()
