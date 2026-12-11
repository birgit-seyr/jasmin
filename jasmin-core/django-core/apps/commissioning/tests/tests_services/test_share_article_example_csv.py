"""The example share-article list the import dialog offers imports cleanly.

The office downloads it, edits it and uploads it, so a column the importer
doesn't know would be dropped without a word and a row it refuses would fail
on the office's first upload.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest

from apps.commissioning.serializers import ShareArticleSerializer
from apps.commissioning.services.data_import import import_rows_from_csv

# This file is apps/commissioning/tests/tests_services/<file>, so parents[4] is
# django-core, and react-core sits beside it.
EXAMPLE_CSV = (
    Path(__file__).resolve().parents[4].parent
    / "react-core"
    / "src/features/commissioning/assets/share_articles_example.csv"
)


def test_every_field_name_is_one_the_import_writes():
    rows = list(csv.reader(io.StringIO(EXAMPLE_CSV.read_text(encoding="utf-8-sig"))))
    writable = {
        name
        for name, field in ShareArticleSerializer().fields.items()
        if not field.read_only
    }

    assert set(rows[1]) <= writable


@pytest.mark.django_db
def test_the_preview_accepts_every_row(tenant):
    result = import_rows_from_csv(
        "share_article", EXAMPLE_CSV.read_bytes(), dry_run=True
    )

    assert result.failed == 0, result.errors
    assert result.successful > 0
