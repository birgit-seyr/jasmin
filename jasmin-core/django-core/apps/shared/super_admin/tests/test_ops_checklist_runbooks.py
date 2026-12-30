"""The ops-checklist rows the migrations seed in the public schema."""

from __future__ import annotations

import pytest
from django_tenants.utils import schema_context

from apps.shared.super_admin.models import OpsChecklistItem


@pytest.mark.django_db
class TestSeededRunbooks:
    def test_every_rotation_has_a_checklist_item(self, _tenant_schema):
        rotations = {
            kind
            for kind, _label in OpsChecklistItem.KIND_CHOICES
            if kind.startswith("rotate_")
        }
        with schema_context("public"):
            seeded = set(OpsChecklistItem.objects.values_list("kind", flat=True))

        assert rotations <= seeded

    @pytest.mark.parametrize(
        ("kind", "expected"),
        [
            ("restore_drill", "./scripts/restore_drill.sh"),
            ("restore_drill", "two copies of the database"),
            ("restore_drill", "one unpacked copy of the media"),
            ("restore_drill", "huey container"),
            ("restore_drill", "OFFSERVER_FIELD_ENCRYPTION_KEY"),
            ("restore_drill", "verifies every invoice hash"),
            ("restore_drill", "The erasure replay, the keys and the media archive"),
            ("csp_audit", "nginx/security_headers.conf"),
            ("csp_audit", "sudo journalctl"),
            ("rotate_django_secret", "DJANGO_SECRET_KEY_FALLBACK"),
            ("rotate_db_password", "docker compose exec postgres"),
            ("rotate_db_password", "APP_DB_PASSWORD"),
            ("rotate_backup_encryption_key", "old key"),
            ("rotate_bunny_token", "BUNNY_ORIGIN_SECRET_NEXT"),
            ("rotate_bunny_token", "./scripts/validate_gateway_config.sh"),
            ("user_account_review", "createsuperadmin --list"),
            ("postgres_security_upgrade", "docker-compose.yml"),
            ("rotate_redis_password", "up -d redis backend huey"),
        ],
    )
    def test_runbook_names_the_current_procedure(self, _tenant_schema, kind, expected):
        assert any(expected in description for description in self._descriptions(kind))

    @pytest.mark.parametrize(
        ("kind", "stale"),
        [
            ("rotate_redis_password", "glitchtip"),
            ("rotate_field_encryption", "6 fields"),
            ("rotate_backup_encryption_key", "monthly ones for good"),
            ("postgres_security_upgrade", "Postgres 15"),
        ],
    )
    def test_runbook_names_nothing_the_stack_lacks(self, _tenant_schema, kind, stale):
        descriptions = self._descriptions(kind)

        assert descriptions
        assert not any(stale in description for description in descriptions)

    def _descriptions(self, kind):
        with schema_context("public"):
            return list(
                OpsChecklistItem.objects.filter(kind=kind).values_list(
                    "description", flat=True
                )
            )
