"""List the member records that hold bank details of their own.

A member's bank details are those of their billing profile: the SEPA export and
the mandate read them there, and it is what the office and the member edit. The
member record holds a second IBAN and account holder that no page shows and no
direct debit reads. For each member record holding an IBAN this lists, by
member number and with every IBAN masked (country code and last four
characters):

* another account than the billing profile's. Collection runs from the
  profile's account; where the record's IBAN was entered to move the debit, the
  mandate still has to be moved, on the member's page;
* no billing profile: no direct debit is set up for the member;
* a billing profile without an IBAN.

A record naming the same account as its profile is not listed. Nothing is
changed: an IBAN is never copied into a profile, because no mandate was signed
for it.

A tenant that fails (a stored value no key decrypts) is named at the end and
the others still run; the command then exits with an error.

Usage:
    python manage.py report_member_record_bank_details                # all tenants
    python manage.py report_member_record_bank_details --tenant <schema>
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.core.management.base import BaseCommand, CommandError
from django_tenants.utils import schema_context

from apps.commissioning.models import Member
from apps.payments.models import BillingProfile
from apps.shared.iban_validator import normalized_iban
from apps.shared.pii_masking import mask_iban
from apps.shared.tenants.sweep import command_tenants


@dataclass
class _TenantReport:
    another_account: list[str] = field(default_factory=list)
    no_profile: list[str] = field(default_factory=list)
    profile_without_iban: list[str] = field(default_factory=list)


def _report_tenant() -> _TenantReport:
    report = _TenantReport()
    # The column is encrypted at rest: SQL can only ask whether it holds
    # anything, and the values are compared once the model has decrypted them.
    members = (
        Member.objects.filter(iban__isnull=False)
        .select_related("billing_profile")
        .order_by("member_number", "pk")
    )
    for member in members.iterator(chunk_size=500):
        member_iban = normalized_iban(member.iban or "")
        if not member_iban:
            continue
        label = f"member {member.member_number or '-'} (id {member.pk})"
        profile: BillingProfile | None = getattr(member, "billing_profile", None)
        if profile is None:
            report.no_profile.append(f"{label}: {mask_iban(member_iban)}")
            continue
        profile_iban = normalized_iban(profile.iban or "")
        if not profile_iban:
            report.profile_without_iban.append(f"{label}: {mask_iban(member_iban)}")
        elif profile_iban != member_iban:
            report.another_account.append(
                f"{label}: member record {mask_iban(member_iban)}, "
                f"billing profile {mask_iban(profile_iban)}"
            )
    return report


class Command(BaseCommand):
    help = (
        "List the member records whose own IBAN names another account than "
        "the member's billing profile, or that have no billing profile. "
        "Changes nothing."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--tenant",
            help="Limit to one tenant (schema_name). Default: all active tenants.",
            default=None,
        )

    def handle(self, *args, **options):
        failed: list[str] = []
        for tenant in command_tenants(options.get("tenant")):
            try:
                with schema_context(tenant.schema_name):
                    report = _report_tenant()
            except Exception as exc:
                # Whatever fails here, the other tenants are still read. The
                # exception's class only: its message can carry row values.
                failed.append(f"{tenant.schema_name} ({type(exc).__name__})")
                continue
            self._write(tenant.schema_name, report)
        if failed:
            raise CommandError(f"Not read: {', '.join(failed)}.")

    def _write(self, schema: str, report: _TenantReport) -> None:
        self.stdout.write(
            self.style.SUCCESS(
                f"Tenant {schema}: {len(report.another_account)} with another "
                f"account than the billing profile, {len(report.no_profile)} "
                f"without a billing profile, {len(report.profile_without_iban)} "
                "with a billing profile that has no IBAN"
            )
        )
        for heading, lines in (
            ("another account than the billing profile", report.another_account),
            ("no billing profile", report.no_profile),
            ("billing profile without an IBAN", report.profile_without_iban),
        ):
            for line in lines:
                self.stdout.write(self.style.WARNING(f"  {heading}: {line}"))
