"""Count the encrypted values that don't decrypt with FIELD_ENCRYPTION_KEY.

Read-only, and independent of the release that runs: it reads the columns
directly instead of through the encryption library, so it works on a server
whose release doesn't have this file yet. From the repo root:

    git fetch
    git show origin/main:scripts/check_encrypted_values.py \
        | docker compose exec -T backend python manage.py shell

For every field with such values it prints one line:

* plain text: written before the field was encrypted. Only a release whose
  library hands such a value back as it is can encrypt it, with
  ``rotate_field_encryption``; the current one refuses to read it.
* unreadable: encrypted with a key that isn't in FIELD_ENCRYPTION_KEY. Add that
  key back first. Until then don't run ``rotate_field_encryption``: a release
  whose library hands an unreadable value back as it is would encrypt it again.
* encrypted twice: what such a run leaves behind. It needs a look by hand.

No value is printed. The last line is the verdict.
"""

import base64
from collections import Counter

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.apps import apps
from django.conf import settings
from django.db import connection
from django_tenants.utils import schema_context

from apps.shared.super_admin.management.commands.rotate_field_encryption import (
    PUBLIC_SCHEMA_TARGETS,
    TENANT_SCHEMA_TARGETS,
)
from apps.shared.tenants.models import Tenant

keys = settings.FIELD_ENCRYPTION_KEY
crypter = MultiFernet(
    [Fernet(key) for key in ([keys] if isinstance(keys, str) else keys)]
)


def is_token(value):
    """Whether ``value`` is built like a Fernet token: version byte 0x80, then at
    least a timestamp, an IV, one block and an HMAC."""
    try:
        decoded = base64.urlsafe_b64decode(value.encode("ascii"))
    except ValueError:
        return False
    return len(decoded) >= 73 and decoded[0] == 0x80


def state_of(value):
    try:
        plain = crypter.decrypt(value.encode()).decode()
    except InvalidToken:
        return "unreadable" if is_token(value) else "plain text"
    return "encrypted twice" if is_token(plain) else "fine"


def check_schema(schema, targets):
    states = Counter()
    with schema_context(schema):
        for app_label, model_name, field_names in targets:
            meta = apps.get_model(app_label, model_name)._meta
            for field_name in field_names:
                quote = connection.ops.quote_name
                column = quote(meta.get_field(field_name).column)
                with connection.cursor() as cursor:
                    cursor.execute(
                        f"SELECT {column} FROM {quote(meta.db_table)} "
                        f"WHERE {column} IS NOT NULL"
                    )
                    found = Counter(state_of(value) for (value,) in cursor.fetchall())
                states += found
                problems = {k: n for k, n in sorted(found.items()) if k != "fine"}
                if problems:
                    print(f"[{schema}] {meta.label}.{field_name}: {problems}")
    return states


with schema_context("public"):
    tenant_schemas = list(
        Tenant.objects.exclude(schema_name="public").values_list(
            "schema_name", flat=True
        )
    )
total = check_schema("public", PUBLIC_SCHEMA_TARGETS)
for tenant_schema in tenant_schemas:
    total += check_schema(tenant_schema, TENANT_SCHEMA_TARGETS)

if total["unreadable"] or total["encrypted twice"]:
    print("STOP: unreadable values. Don't rotate and don't deploy yet.")
elif total["plain text"]:
    print(
        "Run rotate_field_encryption under a release that still reads plain "
        "text, then this check again."
    )
else:
    print(f"OK: all {total['fine']} encrypted values decrypt.")
