"""``scripts/check_invoice_seals.py`` counts the invoices whose hash doesn't verify
with the configured keys. It runs through ``manage.py shell``, which executes it
as below."""

from __future__ import annotations

from pathlib import Path

import pytest

from apps.commissioning.tests.tests_services.test_check_invoice_hashes_command import (
    TAMPERED_HASH,
    _finalized_invoice,
)
from apps.commissioning.tests.tests_services.test_invoice_service import (
    _corrupt_document_hash,
)

SCRIPT = Path(__file__).resolve().parents[6] / "scripts/check_invoice_seals.py"

pytestmark = pytest.mark.skipif(not SCRIPT.exists(), reason="no repository checkout")


@pytest.fixture
def check(capsys):
    """Runs the script and returns the lines it prints."""

    def run() -> list[str]:
        exec(compile(SCRIPT.read_text(), str(SCRIPT), "exec"), {})
        return capsys.readouterr().out.splitlines()

    return run


@pytest.mark.django_db
class TestCheckInvoiceSeals:
    def test_an_intact_invoice_is_counted(self, tenant, check):
        _finalized_invoice(tenant)

        verdict = check()[-1]

        assert verdict.startswith("OK: all ")
        assert not verdict.startswith("OK: all 0 ")

    def test_a_tampered_invoice_is_counted_for_its_tenant(self, tenant, check):
        _corrupt_document_hash(_finalized_invoice(tenant), TAMPERED_HASH)

        output = check()

        assert any(line.startswith(f"[{tenant.schema_name}] 1 of ") for line in output)
        assert output[-1].startswith("STOP:")

    @pytest.mark.parametrize(
        ("keeps_the_old_key", "verdict"), [(False, "STOP:"), (True, "OK:")]
    )
    def test_an_earlier_key_has_to_be_among_the_fallbacks(
        self, tenant, check, settings, keeps_the_old_key, verdict
    ):
        _finalized_invoice(tenant)
        old_key = settings.INVOICE_HASH_KEY
        settings.INVOICE_HASH_KEY = "another-key"
        settings.INVOICE_HASH_KEY_FALLBACKS = [old_key] if keeps_the_old_key else []

        assert check()[-1].startswith(verdict)
