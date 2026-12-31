"""``scripts/check_encrypted_values.py`` tells the states of an encrypted value
apart. It runs through ``manage.py shell``, which executes it as below."""

from __future__ import annotations

from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from django.conf import settings
from django.db import connection

from apps.commissioning.models import ContactEntity
from apps.commissioning.tests.factories.basics import ContactEntityFactory

SCRIPT = Path(__file__).resolve().parents[6] / "scripts/check_encrypted_values.py"

pytestmark = pytest.mark.skipif(not SCRIPT.exists(), reason="no repository checkout")


@pytest.fixture
def check(tenant, capsys):
    """Stores one raw IBAN and returns what the script prints about it."""
    ContactEntity.objects.update(iban=None)
    contact = ContactEntityFactory(iban=None)

    def run(raw: str) -> str:
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE commissioning_contactentity SET iban = %s WHERE id = %s",
                [raw, contact.pk],
            )
        exec(compile(SCRIPT.read_text(), str(SCRIPT), "exec"), {})
        return capsys.readouterr().out

    return run


def _encrypted(value: str, key: str | bytes | None = None) -> str:
    keys = settings.FIELD_ENCRYPTION_KEY
    own_key = keys if isinstance(keys, str) else keys[0]
    return Fernet(key or own_key).encrypt(value.encode()).decode()


@pytest.mark.django_db
class TestCheckEncryptedValues:
    def test_a_value_under_a_current_key_is_fine(self, check):
        output = check(_encrypted("DE89370400440532013000"))

        assert "ContactEntity.iban" not in output
        assert output.splitlines()[-1].startswith("OK:")

    @pytest.mark.parametrize(
        ("raw", "state", "verdict"),
        [
            ("DE89370400440532013000", "plain text", "Run rotate_field_encryption"),
            (_encrypted("DE89", Fernet.generate_key()), "unreadable", "STOP:"),
        ],
    )
    def test_a_value_that_does_not_decrypt_is_named(self, check, raw, state, verdict):
        output = check(raw)

        assert f"commissioning.ContactEntity.iban: {{'{state}': 1}}" in output
        assert output.splitlines()[-1].startswith(verdict)
        assert raw not in output

    def test_a_value_encrypted_twice_is_named(self, check):
        output = check(_encrypted(_encrypted("DE89", Fernet.generate_key())))

        assert "commissioning.ContactEntity.iban: {'encrypted twice': 1}" in output
        assert output.splitlines()[-1].startswith("STOP:")
