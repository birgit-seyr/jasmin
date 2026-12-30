"""What the platform operator is emailed about the super-admin accounts and the
tenant logins the super-admin pages change.

The mails go through a mail provider, so they name the tenant's schema and the
kind of event, never an account, a person or an address: the auth log has those.
"""

from __future__ import annotations

from django.conf import settings

from apps.shared.ops_alerts import alert_operator
from apps.shared.tenants.models import Tenant


def alert_super_admin_sign_in() -> None:
    alert_operator(
        "Super-admin sign-in",
        "Someone signed in to the super-admin pages. The auth log has the line "
        "'superadmin.login.success' with the account and the address it came "
        "from. If nobody on the team signed in, someone else knows the "
        "password: 'manage.py createsuperadmin --email <email> "
        "--update-if-exists' sets a new one and ends the account's sessions.",
    )


def alert_super_admin_locked() -> None:
    minutes = settings.SUPER_ADMIN_LOGIN_LOCKOUT_SECONDS // 60
    alert_operator(
        "Super-admin account locked",
        f"A super-admin account can't sign in for {minutes} minutes: its "
        "password was entered wrong too often. The auth log has the lines "
        "'superadmin.login.failed' (at the sign-in) and "
        "'superadmin.step_up.verify_failed' (inside a running session) with the "
        "account and the addresses. If it was nobody on the team, someone is "
        "guessing the password.",
    )


def alert_tenant_login_change(event: str, tenant: Tenant) -> None:
    alert_operator(
        f"{event}: {tenant.schema_name}",
        f"{event} on the super-admin pages, for the tenant "
        f"{tenant.schema_name}. The auth log has the super-admin, the login "
        "and the address it came from. If nobody on the team did this, a "
        "super-admin account is in someone else's hands.",
    )
