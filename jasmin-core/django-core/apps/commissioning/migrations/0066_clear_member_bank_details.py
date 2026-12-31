"""Clears the member record's own bank details and removes the two fields from
the model, keeping their columns.

A member's bank account is the one of their SEPA mandate
(``payments.BillingProfile``). The columns stay for now: the release before
still selects and writes them, while the deploy migrates and after a rollback.
Both are nullable, so an insert that leaves them out works. Dropping them is a
later migration.

Irreversible on purpose: the reverse brings the fields back empty.
"""

from django.db import migrations

CLEAR_BANK_DETAILS = (
    "UPDATE commissioning_member SET iban = NULL, account_owner = NULL "
    "WHERE iban IS NOT NULL OR account_owner IS NOT NULL;"
)


class Migration(migrations.Migration):
    dependencies = [
        ("commissioning", "0065_subscription_renewal_declined_at"),
    ]

    operations = [
        migrations.RunSQL(CLEAR_BANK_DETAILS, migrations.RunSQL.noop),
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RemoveField(model_name="member", name="account_owner"),
                migrations.RemoveField(model_name="member", name="iban"),
            ],
        ),
    ]
