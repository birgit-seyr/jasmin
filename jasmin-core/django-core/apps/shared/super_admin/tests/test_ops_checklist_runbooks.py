"""The ops-checklist rows the migrations seed in the public schema."""

from __future__ import annotations

import datetime
import importlib

import pytest
from django.apps import apps as django_apps
from django_tenants.utils import schema_context

from apps.shared.super_admin.models import OpsChecklistItem

review_migration = importlib.import_module(
    "apps.shared.super_admin.migrations.0015_yearly_operator_review_item"
)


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


@pytest.mark.django_db
class TestYearlyOperatorReview:
    TITLE = "Yearly operator review"

    def _reviews(self):
        return OpsChecklistItem.objects.filter(kind="custom", title=self.TITLE)

    def test_is_first_due_a_year_after_it_was_added(self, _tenant_schema):
        with schema_context("public"):
            review = self._reviews().get()

            assert review.is_active
            assert review.next_due_at == review.created_at + datetime.timedelta(
                days=365
            )

    @pytest.mark.parametrize(
        "expected",
        [
            "two-factor login",
            "phone numbers",
            "Lost server",
            "data-processing agreement",
            "Bunny settings",
        ],
    )
    def test_names_each_part_of_the_review(self, _tenant_schema, expected):
        with schema_context("public"):
            assert expected in self._reviews().get().description

    def test_adding_it_again_keeps_the_one_row_as_it_is(self, _tenant_schema):
        with schema_context("public"):
            self._reviews().update(description="My own notes", interval_days=180)

            review_migration._add_item(django_apps, None)

            review = self._reviews().get()
            assert review.description == "My own notes"
            assert review.interval_days == 180

    def test_going_back_removes_only_this_item(self, _tenant_schema):
        with schema_context("public"):
            other = OpsChecklistItem.objects.create(
                kind="custom", title="Another reminder", interval_days=30
            )

            review_migration._remove_item(django_apps, None)

            assert not self._reviews().exists()
            assert OpsChecklistItem.objects.filter(pk=other.pk).exists()

            review_migration._add_item(django_apps, None)

            assert self._reviews().get().interval_days == 365
