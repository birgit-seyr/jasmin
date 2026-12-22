"""The payment emails."""

from __future__ import annotations

from apps.notifications.template_spec import EmailTemplateSpec, EmailVariable

from .variables import TENANT_NAME

PAYMENTS_SPECS: dict[str, EmailTemplateSpec] = {
    "payments.sepa_mandate_confirmed": EmailTemplateSpec(
        slug="payments.sepa_mandate_confirmed",
        label="SEPA-Mandat bestätigt",
        description=(
            "Wird gesendet, wenn ein Mitglied ein SEPA-Lastschriftmandat "
            "unterschreibt oder das Büro eines einträgt oder ersetzt."
        ),
        default_template="payments/emails/sepa_mandate_confirmed",
        default_subject="Dein SEPA-Lastschriftmandat bei {{ tenant_name }}",
        default_subject_en="Your SEPA direct debit mandate at {{ tenant_name }}",
        category="members",
        variables=[
            TENANT_NAME,
            EmailVariable(
                name="member.first_name",
                label="Vorname Mitglied",
                description="Vorname des Mitglieds.",
            ),
            EmailVariable(
                name="mandate_reference",
                label="Mandatsreferenz",
                description="Referenz, unter der die Lastschriften eingezogen werden.",
            ),
            EmailVariable(
                name="creditor_id",
                label="Gläubiger-ID",
                description=(
                    "Gläubiger-Identifikationsnummer aus den Einstellungen "
                    "(leer, solange keine hinterlegt ist)."
                ),
            ),
            EmailVariable(
                name="iban_masked",
                label="IBAN (verkürzt)",
                description="Länderkürzel und die letzten vier Stellen der IBAN.",
            ),
            EmailVariable(
                name="signed_at",
                label="Unterschrieben am",
                description="Datum der Unterschrift.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "member": {"first_name": "Maria"},
            "mandate_reference": "MND-4F1A9C27B0D35E68A1",
            "creditor_id": "DE98ZZZ09999999999",
            "iban_masked": "DE •••• 3000",
            "signed_at": "01.06.2026",
        },
    ),
}
