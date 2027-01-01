"""The member, subscription and reseller emails."""

from __future__ import annotations

from apps.notifications.template_spec import EmailTemplateSpec, EmailVariable

from .variables import (
    INVOICE_NUMBER,
    INVOICE_TOTAL,
    MEMBER_FIRST,
    RESELLER_NAME,
    TENANT_BANK,
    TENANT_NAME,
)

# What both trial-subscription emails can print.
_TRIAL_SUBSCRIPTION_VARIABLES = (
    TENANT_NAME,
    MEMBER_FIRST,
    EmailVariable(
        name="share_type_name",
        label="Anteil",
        description="Name des Anteils, der probiert wird.",
    ),
    EmailVariable(
        name="valid_from",
        label="Beginn",
        description="Erster Tag des Probe-Abos.",
    ),
    EmailVariable(
        name="valid_until",
        label="Ende",
        description="Letzter Tag des Probe-Abos.",
    ),
    EmailVariable(
        name="portal_url",
        label="Portal-Link",
        description="Login-Adresse des Mitgliederportals.",
    ),
)
_TRIAL_SUBSCRIPTION_SAMPLE: dict[str, object] = {
    "tenant_name": "Beispiel-Solawi",
    "member": {"first_name": "Maria"},
    "share_type_name": "Gemüse",
    "valid_from": "01.06.2026",
    "valid_until": "28.06.2026",
    "portal_url": "https://app.example.org",
}

_COOP_SHARE_AMOUNT = EmailVariable(
    name="amount_of_coop_shares",
    label="Anzahl Anteile",
    description="Anzahl der Genossenschaftsanteile.",
)

COMMISSIONING_SPECS: dict[str, EmailTemplateSpec] = {
    "commissioning.waiting_list_offer": EmailTemplateSpec(
        slug="commissioning.waiting_list_offer",
        label="Warteliste: Platz frei",
        description=(
            "Wird an ein Wartelisten-Mitglied gesendet, wenn das Büro einen "
            "frei gewordenen Platz anbietet. Enthält einen Einmal-Link zum "
            "Annehmen oder Ablehnen — ohne Login."
        ),
        default_template="commissioning/emails/waiting_list_offer",
        default_subject="Ein Platz ist frei geworden bei {{ tenant_name }}",
        default_subject_en="A spot has opened up at {{ tenant_name }}",
        category="members",
        variables=[
            TENANT_NAME,
            MEMBER_FIRST,
            EmailVariable(
                name="variation_name",
                label="Anteil",
                description="Name des angebotenen Anteils mit seiner Größe.",
            ),
            EmailVariable(
                name="delivery_station_name",
                label="Ort der Abholung",
                description="Wo und an welchem Tag das Abo abgeholt wird.",
            ),
            EmailVariable(
                name="valid_from",
                label="Startdatum",
                description="Startdatum des Abos.",
            ),
            EmailVariable(
                name="accept_url",
                label="Annehmen-Link",
                description="Einmaliger Link zum Annehmen oder Ablehnen des Platzes.",
            ),
            EmailVariable(
                name="expires_at",
                label="Frist",
                description="Bis wann das Angebot gültig ist.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "member": {"first_name": "Maria"},
            "variation_name": "Ernteanteil M",
            "delivery_station_name": "Mo - Markthalle",
            "valid_from": "06.07.2026",
            "accept_url": "https://app.example.org/waiting_list-offer/abc123",
            "expires_at": "13.07.2026, 23:59",
        },
    ),
    "commissioning.trial_subscription_started": EmailTemplateSpec(
        slug="commissioning.trial_subscription_started",
        label="Probe-Abo bestätigt",
        description=(
            "Wird gesendet, sobald das Büro ein Probe-Abo bestätigt hat: "
            "welcher Anteil probiert wird und von wann bis wann."
        ),
        default_template="commissioning/emails/trial_subscription_started",
        default_subject="Dein Probe-Abo bei {{ tenant_name }}",
        default_subject_en="Your trial subscription at {{ tenant_name }}",
        category="members",
        variables=[*_TRIAL_SUBSCRIPTION_VARIABLES],
        sample=dict(_TRIAL_SUBSCRIPTION_SAMPLE),
    ),
    "commissioning.trial_subscription_ending": EmailTemplateSpec(
        slug="commissioning.trial_subscription_ending",
        label="Probe-Abo endet bald",
        description=(
            "Wird einmal je Probe-Abo in seiner letzten Woche gesendet, außer "
            "es dauert nur eine Woche oder ist gekündigt, oder das Mitglied ist "
            "ausgetreten oder hat schon ein weiteres Abo beantragt."
        ),
        default_template="commissioning/emails/trial_subscription_ending",
        default_subject="Dein Probe-Abo bei {{ tenant_name }} endet bald",
        default_subject_en="Your trial subscription at {{ tenant_name }} ends soon",
        category="members",
        variables=[*_TRIAL_SUBSCRIPTION_VARIABLES],
        sample=dict(_TRIAL_SUBSCRIPTION_SAMPLE),
    ),
    "commissioning.trial_converted": EmailTemplateSpec(
        slug="commissioning.trial_converted",
        label="Vollmitgliedschaft erreicht",
        description=(
            "Wird gesendet, sobald ein Probemitglied seinen ersten "
            "Geschäftsanteil erworben hat und damit Mitglied der Genossenschaft wird."
        ),
        default_template="commissioning/emails/trial_converted",
        default_subject="Du bist jetzt Mitglied bei {{ tenant_name }}",
        default_subject_en="You're now a member of {{ tenant_name }}",
        category="members",
        variables=[
            TENANT_NAME,
            EmailVariable(
                name="member.first_name",
                label="Vorname Mitglied",
                description="Vorname des neuen Vollmitglieds.",
            ),
            EmailVariable(
                name="member.member_number",
                label="Mitgliedsnummer",
                description=(
                    "Mit der Umwandlung vergebene laufende Mitgliedsnummer (§ 30 GenG)."
                ),
            ),
            EmailVariable(
                name="entry_date",
                label="Eintrittsdatum",
                description=(
                    "Lokales Kalenderdatum des Eintritts in die "
                    "Genossenschaft (Eintrittsdatum nach § 30 GenG)."
                ),
            ),
            EmailVariable(
                name="portal_url",
                label="Portal-Link",
                description="Login-Adresse des Mitgliederportals.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "member": {
                "first_name": "Lukas",
                "member_number": "204",
            },
            "entry_date": "01.06.2026",
            "portal_url": "https://app.example.org",
        },
    ),
    "commissioning.member_cancelled": EmailTemplateSpec(
        slug="commissioning.member_cancelled",
        label="Austritt bestätigt",
        description=(
            "Wird gesendet, nachdem das Büro einen Austritt aus der "
            "Genossenschaft eingetragen hat (Kündigung nach § 65 GenG). "
            "Bestätigt das Austrittsdatum und nennt die Mitglieds"
            "nummer für die Akte."
        ),
        default_template="commissioning/emails/member_cancelled",
        default_subject="Bestätigung deines Austritts aus {{ tenant_name }}",
        default_subject_en="Confirmation of your withdrawal from {{ tenant_name }}",
        category="members",
        variables=[
            TENANT_NAME,
            EmailVariable(
                name="shares_transferred",
                label="Anteile übertragen",
                description=(
                    "Wahr, wenn das Mitglied ausgetreten ist, weil es alle "
                    "Genossenschaftsanteile an ein anderes Mitglied übertragen "
                    "hat. Dann findet keine Auseinandersetzung des "
                    "Geschäftsguthabens statt."
                ),
            ),
            EmailVariable(
                name="member.first_name",
                label="Vorname Mitglied",
                description="Vorname der austretenden Person.",
            ),
            EmailVariable(
                name="member.member_number",
                label="Mitgliedsnummer",
                description=(
                    "Bestehende Mitgliedsnummer der austretenden "
                    "Person (für Akte und Auseinandersetzungs"
                    "guthaben relevant)."
                ),
            ),
            EmailVariable(
                name="cancelled_effective_at",
                label="Austrittsdatum",
                description=(
                    "Lokales Kalenderdatum, zu dem die Mitgliedschaft "
                    "endet (Austrittsdatum nach § 30 GenG, typischerweise "
                    "ein Jahresende nach Kündigungsfrist)."
                ),
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "member": {
                "first_name": "Lukas",
                "member_number": "204",
            },
            "cancelled_effective_at": "31.12.2026",
        },
    ),
    "commissioning.subscription_cancelled": EmailTemplateSpec(
        slug="commissioning.subscription_cancelled",
        label="Abo gekündigt",
        description=(
            "Wird gesendet, wenn das Büro ein Abo kündigt. Nennt den letzten "
            "Tag und die Zusatzanteile, die mit dem Abo enden. Bei einem "
            "Austritt geht stattdessen die Austrittsbestätigung raus."
        ),
        default_template="commissioning/emails/subscription_cancelled",
        default_subject="Dein Abo bei {{ tenant_name }} ist gekündigt",
        default_subject_en="Your subscription at {{ tenant_name }} is canceled",
        category="members",
        variables=[
            TENANT_NAME,
            MEMBER_FIRST,
            EmailVariable(
                name="share_type_name",
                label="Anteil",
                description="Name des Anteils, dessen Abo endet.",
            ),
            EmailVariable(
                name="cancelled_effective_at",
                label="Ende",
                description="Letzter Tag des Abos.",
            ),
            EmailVariable(
                name="ended_with_it",
                label="Mit beendete Zusatzanteile",
                description=(
                    "Zusatzanteile, die mit dem Abo enden, mit ihrem letzten "
                    "Tag (leer, wenn es keine gibt)."
                ),
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "member": {"first_name": "Maria"},
            "share_type_name": "Gemüse",
            "cancelled_effective_at": "28.06.2026",
            "ended_with_it": "Brot (28.06.2026)",
        },
    ),
    "commissioning.coop_shares_confirmed": EmailTemplateSpec(
        slug="commissioning.coop_shares_confirmed",
        label="Weitere Genossenschaftsanteile bestätigt",
        description=(
            "Wird gesendet, wenn das Büro einem Mitglied weitere "
            "Genossenschaftsanteile bestätigt. Wer damit erst aufgenommen "
            "wird, bekommt stattdessen die Aufnahme-E-Mail."
        ),
        default_template="commissioning/emails/coop_shares_confirmed",
        default_subject="Deine Genossenschaftsanteile bei {{ tenant_name }}",
        default_subject_en="Your cooperative shares at {{ tenant_name }}",
        category="members",
        variables=[
            TENANT_NAME,
            MEMBER_FIRST,
            _COOP_SHARE_AMOUNT,
            EmailVariable(
                name="total_value",
                label="Gesamtwert",
                description="Wert der bestätigten Anteile.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "member": {"first_name": "Maria"},
            "amount_of_coop_shares": "3",
            "total_value": "300,00 €",
        },
    ),
    "commissioning.coop_shares_repaid": EmailTemplateSpec(
        slug="commissioning.coop_shares_repaid",
        label="Genossenschaftsanteile ausgezahlt",
        description=(
            "Wird gesendet, wenn das Büro das Auszahlungsdatum von "
            "Genossenschaftsanteilen zum ersten Mal einträgt."
        ),
        default_template="commissioning/emails/coop_shares_repaid",
        default_subject="Auszahlung deiner Genossenschaftsanteile",
        default_subject_en="Your cooperative shares have been paid back",
        category="members",
        variables=[
            TENANT_NAME,
            MEMBER_FIRST,
            _COOP_SHARE_AMOUNT,
            EmailVariable(
                name="paid_back_date",
                label="Auszahlungsdatum",
                description="Tag der Auszahlung.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "member": {"first_name": "Lukas"},
            "amount_of_coop_shares": "3",
            "paid_back_date": "15.06.2027",
        },
    ),
    "commissioning.member_self_cancelled_office": EmailTemplateSpec(
        slug="commissioning.member_self_cancelled_office",
        label="Selbstkündigung eines Mitglieds (Büro)",
        description=(
            "Wird an das Büro gesendet, wenn ein Mitglied seine "
            "Mitgliedschaft selbst über das Portal kündigt — damit das "
            "Büro den Austritt prüfen kann."
        ),
        default_template="commissioning/emails/member_self_cancelled_office",
        default_subject=(
            "Selbstkündigung: {{ member.first_name }} {{ member.last_name }}"
        ),
        default_subject_en=(
            "Self-cancellation: {{ member.first_name }} {{ member.last_name }}"
        ),
        category="office",
        variables=[
            TENANT_NAME,
            EmailVariable(
                name="member.first_name",
                label="Vorname Mitglied",
                description="Vorname der austretenden Person.",
            ),
            EmailVariable(
                name="member.last_name",
                label="Nachname Mitglied",
                description="Nachname der austretenden Person.",
            ),
            EmailVariable(
                name="member.member_number",
                label="Mitgliedsnummer",
                description="Mitgliedsnummer der austretenden Person.",
            ),
            EmailVariable(
                name="cancelled_effective_at",
                label="Austrittsdatum",
                description=(
                    "Lokales Kalenderdatum, zu dem die Mitgliedschaft endet "
                    "(Austrittsdatum nach § 30 GenG)."
                ),
            ),
            EmailVariable(
                name="review_url",
                label="Link zur Mitgliederverwaltung",
                description="Link zum Mitglied für die Prüfung des Austritts.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "member": {
                "first_name": "Lukas",
                "last_name": "Meyer",
                "member_number": "204",
            },
            "cancelled_effective_at": "31.12.2026",
            "review_url": "https://beispiel.example/members/members/204",
        },
    ),
    "commissioning.consent_withdrawn_office": EmailTemplateSpec(
        slug="commissioning.consent_withdrawn_office",
        label="Einwilligung widerrufen (Büro)",
        description=(
            "Wird an das Büro gesendet, wenn ein Mitglied seine Einwilligung "
            "in die Datenschutzerklärung oder die Widerrufsbelehrung "
            "widerruft. Das Büro prüft, ob die Verarbeitung auf einer anderen "
            "Rechtsgrundlage weiterlaufen darf oder eingeschränkt werden muss."
            "\n\n"
            "**Bewusst PII-arm**: Die Mail nennt weder Namen noch E-Mail noch "
            "Mitgliedsnummer — nur die Art der Einwilligung und einen Link "
            "zum Mitglied, der eine Anmeldung erfordert."
        ),
        default_template="commissioning/emails/consent_withdrawn_office",
        default_subject="Einwilligung widerrufen — {{ tenant_name }}",
        default_subject_en="Consent withdrawn — {{ tenant_name }}",
        category="office",
        variables=[
            TENANT_NAME,
            EmailVariable(
                name="consent_kind",
                label="Art der Einwilligung",
                description=(
                    "``privacy`` (Datenschutzerklärung) oder ``withdrawal`` "
                    "(Widerrufsbelehrung)."
                ),
            ),
            EmailVariable(
                name="review_url",
                label="Link zum Mitglied",
                description="Link zur Mitgliederseite für die Prüfung.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "consent_kind": "privacy",
            "review_url": "https://beispiel.example/members/members/aBc123XyZ456",
        },
    ),
    "commissioning.subscription_renewal_failures_office": EmailTemplateSpec(
        slug="commissioning.subscription_renewal_failures_office",
        label="Automatische Verlängerung: Abos zum Prüfen (Büro)",
        description=(
            "Wird an das Büro gesendet, wenn beim nächtlichen automatischen "
            "Verlängerungslauf ein oder mehrere Abos NICHT verlängert werden "
            "konnten (z. B. keine passende Größe des Anteils deckt die neue "
            "Laufzeit ab, für sie ist kein Preis hinterlegt, oder der "
            "Abholtag reicht nicht hinein) oder am Abholort für das Folge-Abo "
            "kein Platz frei ist — damit das Büro die betroffenen Mitglieder "
            "prüfen und ggf. manuell verlängern kann."
        ),
        default_template="commissioning/emails/subscription_renewal_failures_office",
        default_subject=(
            "Automatische Verlängerung: {{ failure_count }} Abo(s) prüfen"
        ),
        default_subject_en=(
            "Auto-renewal: {{ failure_count }} subscription(s) to review"
        ),
        category="office",
        variables=[
            TENANT_NAME,
            EmailVariable(
                name="failure_count",
                label="Anzahl der Abos zum Prüfen",
                description="Anzahl der Abos, die in diesem Lauf nicht verlängert werden konnten oder deren Folge-Abo keinen Platz am Abholort hat.",
            ),
            EmailVariable(
                name="run_date",
                label="Datum des Laufs",
                description="Lokales Kalenderdatum des Verlängerungslaufs.",
            ),
            EmailVariable(
                name="renewal_failures_html",
                label="Liste (HTML)",
                description=(
                    "Server-erzeugte, bereits escapte HTML-Liste der "
                    "fehlgeschlagenen Abos (Mitglied, Abo-Nummer, Grund). Als "
                    "``{{ renewal_failures_html }}`` in einer ``<ul>`` einfügen."
                ),
            ),
            EmailVariable(
                name="renewal_failures_text",
                label="Liste (Text)",
                description=(
                    "Text-Variante der fehlgeschlagenen Abos. Als "
                    "``{{ renewal_failures_text }}`` einfügen."
                ),
            ),
            EmailVariable(
                name="review_url",
                label="Link zur Abo-Verwaltung",
                description="Link zur Aboliste im Büro-Bereich.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "failure_count": "2",
            "run_date": "01.07.2026",
            "renewal_failures_html": (
                "<li><strong>Lukas Meyer</strong> (Mitglied #204) — Abo 17: "
                "Keine passende Größe des Anteils deckt die neue Laufzeit ab.</li>"
                "<li><strong>Anja Kern</strong> (Mitglied #88) — Abo 23: "
                "Der Abholtag reicht nicht in die neue Laufzeit.</li>"
            ),
            "renewal_failures_text": (
                "- Lukas Meyer (Mitglied #204) — Abo 17: Keine passende "
                "Größe des Anteils deckt die neue Laufzeit ab.\n"
                "- Anja Kern (Mitglied #88) — Abo 23: Der Abholtag reicht "
                "nicht in die neue Laufzeit."
            ),
            "review_url": "https://beispiel.example/abos/abos",
        },
    ),
    "commissioning.offer": EmailTemplateSpec(
        slug="commissioning.offer",
        label="Wochenangebot an Wiederverkäufer",
        description="Wird an Wiederverkäufer:innen gesendet, sobald ein neues Bestellformular freigegeben ist.",
        default_template="commissioning/emails/offer",
        default_subject="{{ tenant_name }}: Dein Angebot für {{ offer.period }}",
        default_subject_en="{{ tenant_name }}: Your offer for {{ offer.period }}",
        category="resellers",
        variables=[
            TENANT_NAME,
            RESELLER_NAME,
            EmailVariable(
                name="offer.period",
                label="Angebotszeitraum",
                description="Bezeichnung der Bestellperiode, z. B. 'KW 24 / 2026'.",
            ),
            EmailVariable(
                name="offer_url",
                label="Bestelllink",
                description="Direkter Link zum Bestellformular.",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "reseller": {"name": "Bio Laden Müller"},
            "offer": {"period": "KW 24 / 2026"},
            "offer_url": "https://app.example.org/offer/2026-24",
        },
        # Resellers have no login inside a host, so no order form to open:
        # their email holds the offers.
        hosted_template="commissioning/emails/offer_with_list",
    ),
    "commissioning.delivery_note": EmailTemplateSpec(
        slug="commissioning.delivery_note",
        label="Lieferschein",
        description=(
            "Wird manuell vom Büro gesendet, "
            "wenn der Lieferschein als PDF vorab oder zur Abgleichung "
            "gewünscht ist. Der gedruckte Lieferschein begleitet die "
            "Ware in der Lieferkiste — die E-Mail ist optional und "
            "wird mit dem Senden-Knopf auf der Lieferscheinseite verschickt."
        ),
        default_template="commissioning/emails/delivery_note",
        default_subject="Lieferschein {{ delivery_note.number }} — {{ tenant_name }}",
        default_subject_en="Delivery note {{ delivery_note.number }} — {{ tenant_name }}",
        category="resellers",
        variables=[
            TENANT_NAME,
            RESELLER_NAME,
            EmailVariable(
                name="delivery_note.number",
                label="Lieferschein-Nummer",
                description="Vollständige Lieferschein-Nummer (Präfix-Nummer).",
            ),
            EmailVariable(
                name="delivery_note.date",
                label="Lieferschein-Datum",
                description="Datum, das auf dem Lieferschein steht.",
            ),
            EmailVariable(
                name="delivery_note.order_number",
                label="Bestellnummer",
                description="Bestellung, zu der dieser Lieferschein gehört (falls vorhanden).",
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "reseller": {"name": "Bio Laden Müller"},
            "delivery_note": {
                "number": "LS-2026-0042",
                "date": "12.06.2026",
                "order_number": "B-2026-0123",
            },
        },
    ),
    "commissioning.invoice": EmailTemplateSpec(
        slug="commissioning.invoice",
        label="Rechnung",
        description="Wird mit der monatlichen/wöchentlichen Rechnung als PDF an Wiederverkäufer:innen gesendet.",
        default_template="commissioning/emails/invoice",
        default_subject="Rechnung {{ invoice.number }} — {{ tenant_name }}",
        default_subject_en="Invoice {{ invoice.number }} — {{ tenant_name }}",
        category="resellers",
        variables=[
            TENANT_NAME,
            RESELLER_NAME,
            INVOICE_NUMBER,
            EmailVariable(
                name="invoice.period",
                label="Abrechnungszeitraum",
                description="Zeitraum, der mit dieser Rechnung abgerechnet wird.",
            ),
            INVOICE_TOTAL,
            EmailVariable(
                name="invoice.due_date",
                label="Fälligkeitsdatum",
                description="Bis zu diesem Datum ist die Rechnung zu begleichen.",
            ),
            TENANT_BANK,
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "reseller": {"name": "Bio Laden Müller"},
            "invoice": {
                "number": "2026-0042",
                "period": "05/2026",
                "total": "1.234,56 €",
                "due_date": "30.06.2026",
            },
            "tenant": {"bank_details": "DE12 3456 7890 1234 5678 90 — GENODEF1XXX"},
        },
    ),
    "commissioning.invoice_cancellation": EmailTemplateSpec(
        slug="commissioning.invoice_cancellation",
        label="Stornorechnung",
        description=(
            "Wird mit der Stornorechnung als PDF an Wiederverkäufer:innen und "
            "an die Buchhaltung gesendet, anstelle der Vorlage „Rechnung“."
        ),
        default_template="commissioning/emails/invoice_cancellation",
        default_subject="Stornorechnung {{ invoice.number }} — {{ tenant_name }}",
        default_subject_en=(
            "Cancellation invoice {{ invoice.number }} — {{ tenant_name }}"
        ),
        category="resellers",
        variables=[
            TENANT_NAME,
            RESELLER_NAME,
            EmailVariable(
                name="invoice.number",
                label="Stornonummer",
                description="Eindeutige Nummer der Stornorechnung.",
            ),
            EmailVariable(
                name="invoice.cancelled_number",
                label="Stornierte Rechnung",
                description=(
                    "Nummer der Rechnung, die storniert wird. Steht keine fest, "
                    "erscheint ein Strich (–)."
                ),
            ),
            EmailVariable(
                name="invoice.total",
                label="Stornobetrag",
                description=(
                    "Gesamtbetrag der Stornorechnung inklusive Währung, wie im "
                    "PDF ein Minusbetrag."
                ),
            ),
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "reseller": {"name": "Bio Laden Müller"},
            "invoice": {
                "number": "RK-2026-0003",
                "cancelled_number": "RE-2026-0042",
                "total": "-1.234,56 €",
            },
        },
    ),
    "commissioning.invoice_reminder": EmailTemplateSpec(
        slug="commissioning.invoice_reminder",
        label="Zahlungserinnerung",
        description=(
            "Konsolidierte Zahlungserinnerung an Wiederverkäufer:innen — "
            "EINE E-Mail pro Empfänger:in, die alle offenen Rechnungen "
            "aus dem Bulk-Versand auflistet. Wird über den Knopf "
            "'Erinnerungen versenden' auf der Zahlungs-Übersicht "
            "ausgelöst."
        ),
        default_template="commissioning/emails/invoice_reminder",
        default_subject="Zahlungserinnerung — {{ tenant_name }}",
        default_subject_en="Payment reminder — {{ tenant_name }}",
        category="resellers",
        variables=[
            TENANT_NAME,
            RESELLER_NAME,
            EmailVariable(
                name="invoices_table",
                label="Tabelle offener Rechnungen",
                description=(
                    "Vorgefertigte HTML-Tabellenzeilen der überfälligen "
                    "Rechnungen (Nummer, Betrag, Ausstellungs-/Fälligkeitsdatum, "
                    "Tage überfällig). Einfach mit ``{{ invoices_table }}`` "
                    "innerhalb des ``<tbody>`` einfügen — keine Schleife nötig "
                    "(die sichere Vorlagen-Engine kann keine Schleifen)."
                ),
            ),
            EmailVariable(
                name="invoices_text",
                label="Liste offener Rechnungen (Text)",
                description=(
                    "Dieselbe Liste als Klartext, eine Zeile pro Rechnung — "
                    "für die Text-Variante der E-Mail. Mit "
                    "``{{ invoices_text }}`` einfügen."
                ),
            ),
            TENANT_BANK,
        ],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "reseller": {"name": "Bio Laden Müller"},
            "invoices_table": (
                "<tr><td><strong>2026-0042</strong></td><td>1.234,56 €</td>"
                "<td>01.05.2026</td><td>31.05.2026</td><td>9 Tage</td></tr>"
                "<tr><td><strong>2026-0058</strong></td><td>612,30 €</td>"
                "<td>08.05.2026</td><td>07.06.2026</td><td>2 Tage</td></tr>"
            ),
            "invoices_text": (
                "- 2026-0042 (1.234,56 €), ausgestellt am 01.05.2026, "
                "fällig am 31.05.2026 (9 Tage überfällig)\n"
                "- 2026-0058 (612,30 €), ausgestellt am 08.05.2026, "
                "fällig am 07.06.2026 (2 Tage überfällig)"
            ),
            "tenant": {"bank_details": "DE12 3456 7890 1234 5678 90 — GENODEF1XXX"},
        },
    ),
    "commissioning.invoice_paid": EmailTemplateSpec(
        slug="commissioning.invoice_paid",
        label="Zahlung erhalten",
        description=(
            "Wird an Wiederverkäufer:innen gesendet, wenn das Büro ihre "
            "Rechnung als bezahlt markiert — eine E-Mail pro Rechnung."
        ),
        default_template="commissioning/emails/invoice_paid",
        default_subject="Zahlung erhalten: Rechnung {{ invoice.number }}",
        default_subject_en="Payment received: invoice {{ invoice.number }}",
        category="resellers",
        variables=[TENANT_NAME, RESELLER_NAME, INVOICE_NUMBER, INVOICE_TOTAL],
        sample={
            "tenant_name": "Beispiel-Solawi",
            "reseller": {"name": "Bio Laden Müller"},
            "invoice": {"number": "2026-0042", "total": "1.234,56 €"},
        },
    ),
}
