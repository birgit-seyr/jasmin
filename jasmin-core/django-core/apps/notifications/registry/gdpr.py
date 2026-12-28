"""The data-deletion emails."""

from __future__ import annotations

from apps.notifications.template_spec import EmailTemplateSpec, EmailVariable

from .variables import (
    TENANT_NAME,
    USER_FIRST,
)

GDPR_SPECS: dict[str, EmailTemplateSpec] = {
    "gdpr.deletion_confirm": EmailTemplateSpec(
        slug="gdpr.deletion_confirm",
        label="Löschung bestätigen (DSGVO Art. 17)",
        description=(
            "Wird gesendet, nachdem jemand seine Daten löschen möchte. "
            "Enthält den 24-h-Bestätigungslink, der die Löschung dann "
            "tatsächlich auslöst."
        ),
        default_template="gdpr/emails/deletion_confirm",
        default_subject="Bitte bestätige die Löschung deiner Daten bei {{ tenant_name }}",
        default_subject_en="Please confirm the deletion of your data at {{ tenant_name }}",
        category="office",
        variables=[
            TENANT_NAME,
            USER_FIRST,
            EmailVariable(
                name="confirm_url",
                label="Bestätigungslink",
                description="Einmaliger 24-h-Link, der die Löschung auslöst.",
            ),
            EmailVariable(
                name="requires_admin_approval",
                label="Admin-Freigabe nötig?",
                description=(
                    "True, wenn das Büro nach der E-Mail-Bestätigung "
                    "die Löschung noch manuell freigeben muss."
                ),
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "user": {"first_name": "Maria"},
            "confirm_url": "https://app.example.org/gdpr/confirm-deletion/abc123",
            "requires_admin_approval": True,
        },
    ),
    "gdpr.deletion_pending_admin_office": EmailTemplateSpec(
        slug="gdpr.deletion_pending_admin_office",
        label="Löschanfrage wartet auf Freigabe (Büro)",
        description=(
            "Push-Benachrichtigung an das Büro, wenn jemand seine "
            "DSGVO-Löschanfrage per E-Mail-Link bestätigt hat und die "
            "Anfrage damit in den Status ``PENDING_ADMIN`` übergeht. "
            "Geht an die allgemeine Büro-Mailbox (``Tenant.email``); "
            "ohne diese Mail würde das Büro die Anfrage erst sehen, "
            "wenn jemand unter Mitglieder die Seite „DSGVO-Löschanträge“ "
            "öffnet. Die Antwort ist binnen eines Monats fällig "
            "(Art. 12 Abs. 3 DSGVO)."
            "\n\n"
            "**Bewusst PII-arm**: Die Mail enthält weder Namen noch "
            "E-Mail noch Mitgliedsnummer der antragstellenden Person — "
            "nur einen Link auf die Übersichts-Seite. Die Büro-Mailbox "
            "ist oft eine geteilte Inbox; jede zusätzliche PII dort "
            "wäre eine zweite Datenschutz-Fläche, die wir verwalten "
            "müssten."
        ),
        default_template="gdpr/emails/deletion_pending_admin_office",
        default_subject=("Neue Löschanfrage wartet auf Freigabe — {{ tenant_name }}"),
        default_subject_en="New deletion request awaiting approval — {{ tenant_name }}",
        category="office",
        variables=[
            TENANT_NAME,
            EmailVariable(
                name="review_url",
                label="Link zur Freigabe-Seite",
                description=(
                    "Direkter Link auf ``/members/data-protection`` "
                    "(Mitglieder → DSGVO-Löschanträge), wo die wartenden "
                    "Anfragen aufgelistet sind."
                ),
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "review_url": "https://app.example.org/members/data-protection",
        },
    ),
    "gdpr.deletion_approved": EmailTemplateSpec(
        slug="gdpr.deletion_approved",
        label="Löschung abgeschlossen (DSGVO Art. 17)",
        description=(
            "Wird gesendet, nachdem das Büro die Löschanfrage freigegeben "
            "und die Anonymisierung ausgeführt wurde."
        ),
        default_template="gdpr/emails/deletion_approved",
        default_subject="Deine Daten wurden bei {{ tenant_name }} gelöscht",
        default_subject_en="Your data at {{ tenant_name }} has been deleted",
        category="office",
        variables=[TENANT_NAME, USER_FIRST],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "user": {"first_name": "Maria"},
        },
    ),
    "gdpr.deletion_approved_contact_kept": EmailTemplateSpec(
        slug="gdpr.deletion_approved_contact_kept",
        label="Löschung abgeschlossen, Kontaktdaten bleiben (DSGVO Art. 17)",
        description=(
            "Wird statt „Löschung abgeschlossen“ gesendet, wenn bei der "
            "gelöschten Person auch eine Verteilstation besteht: Die "
            "Kundendaten sind gelöscht, die Kontaktdaten bleiben für die "
            "Verteilstation gespeichert. Die E-Mail muss das sagen."
        ),
        default_template="gdpr/emails/deletion_approved_contact_kept",
        default_subject="Deine Daten wurden bei {{ tenant_name }} gelöscht",
        default_subject_en="Your data at {{ tenant_name }} has been deleted",
        category="office",
        variables=[TENANT_NAME, USER_FIRST],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "user": {"first_name": "Maria"},
        },
    ),
    "gdpr.deletion_rejected": EmailTemplateSpec(
        slug="gdpr.deletion_rejected",
        label="Löschung abgelehnt (DSGVO Art. 17)",
        description=(
            "Wird gesendet, wenn das Büro die Löschanfrage ablehnt — z. B. "
            "wegen offener gesetzlicher Pflichten. Enthält die vom Büro "
            "angegebene Begründung."
        ),
        default_template="gdpr/emails/deletion_rejected",
        default_subject="Deine Löschanfrage bei {{ tenant_name }} wurde abgelehnt",
        default_subject_en="Your deletion request at {{ tenant_name }} was rejected",
        category="office",
        variables=[
            TENANT_NAME,
            USER_FIRST,
            EmailVariable(
                name="reason",
                label="Ablehnungsgrund",
                description="Vom Büro eingegebene Begründung, warum der Antrag jetzt nicht ausgeführt werden kann.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "user": {"first_name": "Maria"},
            "reason": "Es gibt noch 3 offene Genossenschaftsanteile, die zuerst gekündigt werden müssen.",
        },
    ),
}
