"""``apps/gdpr/vvt.py`` and ``docs/gdpr/processing-activities.md`` list the
same processing activities and the same processors.

The admin reads the first on the configuration page, an auditor the second;
an activity or a processor added to one alone would leave the other record
incomplete without any other test noticing.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from apps.gdpr.vvt import ACTIVITIES, PROCESSORS

DOCUMENT = (
    Path(__file__).resolve().parents[5] / "docs" / "gdpr" / "processing-activities.md"
)


@pytest.fixture
def document() -> str:
    if not DOCUMENT.is_file():
        pytest.skip("docs/gdpr/processing-activities.md is not in this checkout")
    return DOCUMENT.read_text()


def _table_rows(section: str) -> list[list[str]]:
    """The body rows of the section's table, each as its cells."""
    lines = [line for line in section.splitlines() if line.startswith("|")]
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in lines[2:]]


class TestProcessingActivitiesDocument:
    def test_the_document_has_the_activities_of_the_code_in_their_order(self, document):
        headings = re.findall(r"^### 3\.\d+ (.+)$", document, flags=re.MULTILINE)

        assert headings == [activity.label for activity in ACTIVITIES]

    def test_the_document_names_the_processors_of_the_code(self, document):
        section = document[document.index("## 2. ") : document.index("## 3. ")]
        rows = _table_rows(section)

        assert len(rows) == len(PROCESSORS)
        for (_role, party, _contract), processor in zip(rows, PROCESSORS, strict=True):
            # A row in brackets is one each farm fills in for itself.
            if party.startswith("["):
                continue
            company = processor["party"].split(",")[0]
            assert party.startswith(company)
