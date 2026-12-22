"""Regenerate PLANNED ChargeSchedule rows for all subscriptions.

Idempotent. Nothing schedules it: a subscription change re-plans its own
charges (``notify_subscription_changed``), and the office can regenerate them
through the API (``ChargeScheduleViewSet.regenerate``). Run it by hand when
every tenant's schedules need re-planning at once.

Usage:
    python manage.py regenerate_charge_schedules                 # all tenants
    python manage.py regenerate_charge_schedules --tenant <slug>  # one tenant
"""

from __future__ import annotations

from django.core.management.base import BaseCommand
from django_tenants.utils import schema_context

from apps.payments.services import ChargeScheduleService
from apps.shared.tenants.sweep import command_tenants


class Command(BaseCommand):
    help = "Regenerate PLANNED ChargeSchedule rows for all active subscriptions."

    def add_arguments(self, parser):
        parser.add_argument(
            "--tenant",
            help="Limit to one tenant (schema_name). Default: all active tenants.",
            default=None,
        )

    def handle(self, *args, **options):
        for tenant in command_tenants(options.get("tenant")):
            with schema_context(tenant.schema_name):
                self.stdout.write(f"Tenant {tenant.schema_name}: regenerating...")
                result = ChargeScheduleService.regenerate_all()
                self.stdout.write(
                    self.style.SUCCESS(
                        f"  done: {len(result)} subscriptions processed."
                    )
                )
