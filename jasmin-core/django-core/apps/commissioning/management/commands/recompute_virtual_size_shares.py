"""Recompute the virtual sizes' shares and those their demand lands on.

A virtual size packs as the member of each component's succession chain running
in the week (``VirtualComponents``). Theoreticals and SHARECONTENT movements
stored for the physical sizes of those chains can still book a component on the
size it names instead, leaving the virtual demand off a successor's shares, and
those stored for the virtual size itself can still book its own demand, which
its components carry too; this rebuilds both. Weeks already read-only keep
their figures.

Idempotent (``recompute_shares`` is). Recomputes per (year, week) so each
transaction stays bounded.

Usage:
    python manage.py recompute_virtual_size_shares                  # all tenants
    python manage.py recompute_virtual_size_shares --tenant <slug>  # one tenant
"""

from __future__ import annotations

from collections import defaultdict

from django.core.management.base import BaseCommand
from django_tenants.utils import schema_context

from apps.shared.tenants.sweep import command_tenants


class Command(BaseCommand):
    help = (
        "Recompute the writable-week shares of the virtual sizes and of the "
        "physical sizes they pack as, so stored theoreticals/movements carry a "
        "virtual size's demand once, on the size running in the week."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--tenant",
            help="Limit to one tenant (schema_name). Default: all active tenants.",
            default=None,
        )

    def handle(self, *args, **options):
        for tenant in command_tenants(options.get("tenant")):
            with schema_context(tenant.schema_name):
                self._recompute_tenant(tenant.schema_name)

    def _recompute_tenant(self, schema_name: str) -> None:
        from apps.commissioning.models import VirtualVariationComponent
        from apps.commissioning.services.recompute import (
            recompute_shares,
            writable_chain_shares,
        )

        named = {
            variation_id
            for component in VirtualVariationComponent.objects.values_list(
                "virtual_variation_id", "physical_variation_id"
            )
            for variation_id in component
        }
        if not named:
            self.stdout.write(f"Tenant {schema_name}: no virtual sizes — skip.")
            return

        shares_by_week: defaultdict[tuple[int, int], list[str]] = defaultdict(list)
        for share_id, year, week in writable_chain_shares(named).values_list(
            "id", "year", "delivery_week"
        ):
            shares_by_week[(year, week)].append(share_id)
        for share_ids in shares_by_week.values():
            recompute_shares(share_ids)
        total = sum(len(share_ids) for share_ids in shares_by_week.values())
        self.stdout.write(
            self.style.SUCCESS(
                f"Tenant {schema_name}: recomputed {total} share(s) across "
                f"{len(shares_by_week)} week(s)."
            )
        )
