"""The sign-in and account emails."""

from __future__ import annotations

from apps.notifications.template_spec import EmailTemplateSpec, EmailVariable

from .variables import (
    APPLICANT_FIRST,
    MEMBER_EMAIL,
    MEMBER_FIRST,
    MEMBER_NUMBER,
    MEMBER_REJECTION_REASON,
    TENANT_NAME,
    USER_EMAIL,
    USER_FIRST,
)

ACCOUNTS_SPECS: dict[str, EmailTemplateSpec] = {
    "accounts.invitation": EmailTemplateSpec(
        slug="accounts.invitation",
        label="Einladung",
        description="Wird gesendet, wenn ein Admin eine neue Person einlädt, ein Passwort zu setzen.",
        default_template="accounts/emails/invitation",
        default_subject="Du wurdest zu {{ tenant_name }} eingeladen",
        default_subject_en="You've been invited to {{ tenant_name }}",
        category="users",
        variables=[
            TENANT_NAME,
            USER_FIRST,
            USER_EMAIL,
            EmailVariable(
                name="accept_url",
                label="Einladungslink",
                description="Einmaliger Link, um das Passwort zu setzen.",
            ),
            EmailVariable(
                name="expires_at",
                label="Gültig bis",
                description="Zeitpunkt, zu dem der Einladungslink abläuft.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "user": {"first_name": "Maria", "email": "maria@example.org"},
            "accept_url": "https://app.example.org/invite/abc123",
            "expires_at": "31.12.2026, 23:59",
        },
    ),
    "accounts.email_verification_code": EmailTemplateSpec(
        slug="accounts.email_verification_code",
        label="Registrierung: E-Mail-Code",
        description=(
            "Wird während der öffentlichen Registrierung gesendet, um die "
            "E-Mail-Adresse der antragstellenden Person zu bestätigen."
        ),
        default_template="accounts/emails/email_verification_code",
        default_subject="Dein Bestätigungscode — {{ tenant_name }}",
        default_subject_en="Your verification code — {{ tenant_name }}",
        category="members",
        variables=[
            TENANT_NAME,
            EmailVariable(
                name="first_name",
                label="Vorname",
                description="Vorname aus dem Registrierungsformular (kann leer sein).",
            ),
            EmailVariable(
                name="code",
                label="Bestätigungscode",
                description="Der sechsstellige Code, den die Person eingeben muss.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "first_name": "Lukas",
            "code": "428913",
        },
    ),
    "accounts.password_reset": EmailTemplateSpec(
        slug="accounts.password_reset",
        label="Passwort zurücksetzen",
        description="Wird gesendet, wenn jemand auf 'Passwort vergessen?' klickt.",
        default_template="accounts/emails/password_reset",
        default_subject="Setze dein Passwort für {{ tenant_name }} zurück",
        default_subject_en="Reset your password for {{ tenant_name }}",
        category="users",
        variables=[
            TENANT_NAME,
            USER_FIRST,
            EmailVariable(
                name="reset_url",
                label="Reset-Link",
                description="Einmaliger Link zum Setzen eines neuen Passworts.",
            ),
            EmailVariable(
                name="expires_minutes",
                label="Gültigkeit (Minuten)",
                description="Wie lange der Link gültig ist (in Minuten).",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "user": {"first_name": "Maria"},
            "reset_url": "https://app.example.org/reset/xyz789",
            "expires_minutes": "60",
        },
    ),
    "accounts.application_received": EmailTemplateSpec(
        slug="accounts.application_received",
        label="Mitgliedsantrag eingegangen",
        description="Automatische Bestätigung nach Absenden des öffentlichen Beitrittsformulars.",
        default_template="accounts/emails/application_received",
        default_subject="Wir haben deinen Antrag erhalten — {{ tenant_name }}",
        default_subject_en="We've received your application — {{ tenant_name }}",
        category="members",
        variables=[
            TENANT_NAME,
            MEMBER_FIRST,
            MEMBER_EMAIL,
            APPLICANT_FIRST,
            EmailVariable(
                name="applicant.email",
                label="E-Mail Antragsteller:in",
                description="E-Mail-Adresse aus dem Antragsformular.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "member": {"first_name": "Lukas", "email": "lukas@example.org"},
            "applicant": {"first_name": "Lukas", "email": "lukas@example.org"},
        },
    ),
    "accounts.application_approved": EmailTemplateSpec(
        slug="accounts.application_approved",
        label="Mitgliedsantrag angenommen",
        description="Wird versendet, nachdem das Büro einen offenen Antrag bestätigt.",
        default_template="accounts/emails/application_approved",
        default_subject="Willkommen als Mitglied bei {{ tenant_name }}!",
        default_subject_en="Welcome as a member of {{ tenant_name }}!",
        category="members",
        variables=[
            TENANT_NAME,
            MEMBER_FIRST,
            MEMBER_NUMBER,
            APPLICANT_FIRST,
            EmailVariable(
                name="next_steps_url",
                label="Onboarding-Link",
                description="Link zur Onboarding-Seite mit nächsten Schritten.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "member": {"first_name": "Lukas", "member_number": "204"},
            "applicant": {"first_name": "Lukas"},
            "next_steps_url": "https://app.example.org/onboarding",
        },
    ),
    "accounts.application_rejected": EmailTemplateSpec(
        slug="accounts.application_rejected",
        label="Mitgliedsantrag abgelehnt",
        description="Wird versendet, wenn das Büro einen Antrag nicht annehmen kann.",
        default_template="accounts/emails/application_rejected",
        default_subject="Zu deinem Antrag bei {{ tenant_name }}",
        default_subject_en="About your application to {{ tenant_name }}",
        category="members",
        variables=[
            TENANT_NAME,
            MEMBER_FIRST,
            MEMBER_NUMBER,
            MEMBER_REJECTION_REASON,
            APPLICANT_FIRST,
            EmailVariable(
                name="reason",
                label="Begründung",
                description="Optionaler Freitext mit der Begründung der Ablehnung.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "member": {
                "first_name": "Lukas",
                "member_number": "204",
                "admin_rejection_reason": "Für diese Saison sind alle Anteile vergeben.",
            },
            "applicant": {"first_name": "Lukas"},
            "reason": "Für diese Saison sind alle Anteile vergeben.",
        },
    ),
    "accounts.welcome_user": EmailTemplateSpec(
        slug="accounts.welcome_user",
        label="Konto aktiviert",
        description=(
            "Wird gesendet, sobald ein Benutzerkonto aktiv geschaltet "
            "wurde (z. B. nach Annahme einer Einladung). Trifft jedes "
            "neue Konto — Mitglied, Büro, Admin — nicht nur Mitglieder."
        ),
        default_template="accounts/emails/welcome_user",
        default_subject="Dein Konto bei {{ tenant_name }} ist aktiv",
        default_subject_en="Your account at {{ tenant_name }} is active",
        category="users",
        variables=[
            TENANT_NAME,
            USER_FIRST,
            EmailVariable(
                name="portal_url",
                label="Portal-Link",
                description="Login-Adresse des Mitgliederportals.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "user": {"first_name": "Maria"},
            "portal_url": "https://app.example.org",
        },
    ),
    "accounts.two_factor_enrolled": EmailTemplateSpec(
        slug="accounts.two_factor_enrolled",
        label="Zwei-Faktor-Anmeldung eingerichtet",
        description=(
            "Wird gesendet, sobald für ein Konto eine Authenticator-App "
            "eingerichtet wurde. Wer das nicht selbst war, merkt so, dass "
            "jemand das eigene Passwort kennt."
        ),
        default_template="accounts/emails/two_factor_enrolled",
        default_subject=(
            "Zwei-Faktor-Anmeldung für dein Konto bei {{ tenant_name }} eingerichtet"
        ),
        default_subject_en=(
            "Two-factor sign-in set up for your account at {{ tenant_name }}"
        ),
        category="users",
        variables=[
            TENANT_NAME,
            USER_FIRST,
            EmailVariable(
                name="enrolled_at",
                label="Zeitpunkt",
                description="Wann die Authenticator-App eingerichtet wurde.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "user": {"first_name": "Maria"},
            "enrolled_at": "13.12.2026, 14:05",
        },
    ),
    "accounts.two_factor_removed": EmailTemplateSpec(
        slug="accounts.two_factor_removed",
        label="Zwei-Faktor-Anmeldung ausgeschaltet",
        description=(
            "Wird gesendet, sobald die Zwei-Faktor-Anmeldung eines Kontos "
            "ausgeschaltet wurde, selbst im Profil oder vom Büro zurückgesetzt. "
            "Wer das nicht veranlasst hat, merkt so, dass das Konto nur noch "
            "durch das Passwort geschützt ist."
        ),
        default_template="accounts/emails/two_factor_removed",
        default_subject=(
            "Zwei-Faktor-Anmeldung für dein Konto bei {{ tenant_name }} ausgeschaltet"
        ),
        default_subject_en=(
            "Two-factor sign-in turned off for your account at {{ tenant_name }}"
        ),
        category="users",
        variables=[
            TENANT_NAME,
            USER_FIRST,
            EmailVariable(
                name="removed_at",
                label="Zeitpunkt",
                description="Wann die Zwei-Faktor-Anmeldung ausgeschaltet wurde.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "user": {"first_name": "Maria"},
            "removed_at": "20.12.2026, 09:15",
        },
    ),
    "accounts.signed_in": EmailTemplateSpec(
        slug="accounts.signed_in",
        label="Anmeldung am Konto",
        description=(
            "Wird nach jeder Anmeldung an einem Konto mit der Rolle Büro, "
            "Vorstand oder Admin an dessen Inhaber*in gesendet. Wer sich nicht "
            "selbst angemeldet hat, merkt so, dass jemand das eigene Passwort "
            "kennt."
        ),
        default_template="accounts/emails/signed_in",
        default_subject="Anmeldung an deinem Konto bei {{ tenant_name }}",
        default_subject_en="Sign-in to your account at {{ tenant_name }}",
        category="users",
        variables=[
            TENANT_NAME,
            USER_FIRST,
            EmailVariable(
                name="signed_in_at",
                label="Zeitpunkt",
                description="Wann die Anmeldung war.",
            ),
            EmailVariable(
                name="ip_address",
                label="IP-Adresse",
                description="Von welcher IP-Adresse die Anmeldung kam.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "user": {"first_name": "Maria"},
            "signed_in_at": "30.12.2026, 08:40",
            "ip_address": "203.0.113.7",
        },
    ),
}
