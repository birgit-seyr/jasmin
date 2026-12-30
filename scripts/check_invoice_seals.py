"""Count the finalized invoices whose hash doesn't verify with INVOICE_HASH_KEY.

Read-only, over every tenant; ``check_invoice_hashes`` names the invoices of one.
From the repo root:

    docker compose exec -T backend python manage.py shell \
        < scripts/check_invoice_seals.py

For every tenant with such invoices it prints one line. All of its invoices: the
key is the wrong one. Those up to some day: they were sealed with an earlier key,
which belongs in INVOICE_HASH_KEY_FALLBACKS. Single ones: they were changed after
they were finalized. The last line is the verdict.
"""

from django_tenants.utils import schema_context

from apps.commissioning.models import InvoiceReseller
from apps.commissioning.services.invoice_hash import find_drifted_invoices
from apps.shared.tenants.models import Tenant

with schema_context("public"):
    tenant_schemas = list(
        Tenant.objects.exclude(schema_name="public").values_list(
            "schema_name", flat=True
        )
    )
checked = failed = 0
for tenant_schema in tenant_schemas:
    with schema_context(tenant_schema):
        finalized = InvoiceReseller.objects.filter(is_finalized=True).count()
        drifted = len(find_drifted_invoices())
    checked += finalized
    failed += drifted
    if drifted:
        print(
            f"[{tenant_schema}] {drifted} of {finalized} finalized invoices "
            "don't verify"
        )

if failed:
    print(f"STOP: {failed} of {checked} invoice hashes don't verify.")
else:
    print(f"OK: all {checked} invoice hashes verify.")
