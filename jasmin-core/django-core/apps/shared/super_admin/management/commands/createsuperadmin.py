"""Bootstrap a SuperAdmin account from the CLI.

Django's built-in ``createsuperuser`` targets ``AUTH_USER_MODEL`` —
``accounts.JasminUser`` — which lives in tenant schemas. SuperAdmins are
a separate model in the public schema (``apps.shared.super_admin.SuperAdmin``)
and have no built-in management command, so this one provides the equivalent.

Usage::

    # Interactive (prompts for password twice, no echo)
    poetry run python manage.py createsuperadmin --email=admin@example.com

    # Scripted (do NOT use in shell history; prefer the interactive form)
    poetry run python manage.py createsuperadmin \\
        --email=admin@example.com \\
        --password='supersecret' \\
        --first-name=Bia --last-name=Seyr

    # Explicit reset: pass --update-if-exists to refresh password / names
    # on an existing account (and re-activate it) instead of erroring.
    poetry run python manage.py createsuperadmin \\
        --email=admin@example.com --update-if-exists

    # Container boot (docker_entrypoint.sh): create the first SuperAdmin only
    # while none exists; never touches an existing account.
    poetry run python manage.py createsuperadmin --bootstrap \\
        --email=admin@example.com --password='supersecret'

    # Every account with its state and last sign-in; changes nothing.
    poetry run python manage.py createsuperadmin --list

    # Deactivate an account; --update-if-exists activates it again.
    poetry run python manage.py createsuperadmin --deactivate \\
        --email=admin@example.com
"""

from __future__ import annotations

import getpass
import logging
import os
import re
import sys
from typing import Any

from django.contrib.auth.hashers import check_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.utils import timezone

from apps.shared.ops_alerts import alert_operator
from apps.shared.super_admin.models import SuperAdmin

_MIN_PASSWORD_LENGTH = 10

# Routed to the auth log, beside the super-admin sign-ins.
logger = logging.getLogger("super_admin")


class Command(BaseCommand):
    help = "Create (or update) a public-schema SuperAdmin account."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--email", default="", help="SuperAdmin email (USERNAME_FIELD)."
        )
        parser.add_argument(
            "--password",
            default=None,
            help=(
                "Plaintext password. If omitted, you'll be prompted "
                "interactively (no echo). Prefer the interactive form so "
                "the password doesn't end up in your shell history."
            ),
        )
        parser.add_argument("--first-name", default="", help="Optional display name.")
        parser.add_argument("--last-name", default="", help="Optional display name.")
        parser.add_argument(
            "--update-if-exists",
            action="store_true",
            help=(
                "If an account with this email already exists, refresh "
                "its password / first / last name instead of erroring. "
                "Useful after a dev-DB reset."
            ),
        )
        parser.add_argument(
            "--bootstrap",
            action="store_true",
            help=(
                "Create the SuperAdmin only while no SuperAdmin exists at all, "
                "and leave every existing account untouched — so a password "
                "rotated in the UI or an account deactivated during an incident "
                "survives the next container start. Without --password it reads "
                "DJANGO_SUPERUSER_PASSWORD. Missing an email or a password with "
                "no SuperAdmin yet prints a hint instead of failing. While a "
                "SuperAdmin exists and DJANGO_SUPERUSER_PASSWORD is still set, "
                "it says so."
            ),
        )
        parser.add_argument(
            "--list",
            action="store_true",
            help=(
                "List every SuperAdmin with its state, creation date and last "
                "sign-in, and change nothing."
            ),
        )
        parser.add_argument(
            "--deactivate",
            action="store_true",
            help=(
                "Deactivate the SuperAdmin given with --email. "
                "--update-if-exists activates it again."
            ),
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if options["list"] or options["deactivate"]:
            self._list_or_deactivate(options)
            return

        if options["bootstrap"]:
            if options["update_if_exists"]:
                raise CommandError(
                    "--bootstrap never updates an existing SuperAdmin; "
                    "drop --update-if-exists."
                )
            # The container start passes no password: on the command line, ps
            # would show it on every start.
            if options["password"] is None:
                options["password"] = (
                    os.environ.get("DJANGO_SUPERUSER_PASSWORD") or None
                )
            if self._bootstrap_is_done(options):
                return

        email = options["email"].strip().lower()
        if not email:
            raise CommandError("--email is required.")
        first_name = options["first_name"]
        last_name = options["last_name"]
        update_if_exists = options["update_if_exists"]

        try:
            validate_email(email)
        except ValidationError as exc:
            raise CommandError(f"Invalid email '{email}': {exc.messages[0]}") from exc

        password = options["password"] or self._prompt_password()
        self._validate_password(password)

        existing = SuperAdmin.objects.filter(email=email).first()
        if existing is None:
            super_admin = SuperAdmin.objects.create_user(
                email=email,
                password=password,
                first_name=first_name,
                last_name=last_name,
            )
            self._record("created", super_admin.email, alert=not options["bootstrap"])
            self.stdout.write(
                self.style.SUCCESS(f"Created SuperAdmin {super_admin.email}")
            )
            return

        if not update_if_exists:
            raise CommandError(
                f"A SuperAdmin with email '{email}' already exists. "
                f"Pass --update-if-exists to refresh password / names."
            )

        existing.set_password(password)
        existing.first_name = first_name or existing.first_name
        existing.last_name = last_name or existing.last_name
        existing.is_active = True
        existing.sessions_revoked_at = timezone.now()
        existing.save()
        self._record("reset", existing.email)
        self.stdout.write(
            self.style.SUCCESS(f"Updated existing SuperAdmin {existing.email}")
        )

    def _list_or_deactivate(self, options: dict[str, Any]) -> None:
        if (
            options["bootstrap"]
            or options["update_if_exists"]
            or (options["list"] and options["deactivate"])
        ):
            raise CommandError("--list and --deactivate each run on their own.")
        if options["list"]:
            self._list()
            return
        email = options["email"].strip().lower()
        if not email:
            raise CommandError("--deactivate needs --email.")
        # ``iexact``: an account may be stored with capitals.
        deactivated = SuperAdmin.objects.filter(email__iexact=email).update(
            is_active=False
        )
        if not deactivated:
            raise CommandError(f"No SuperAdmin with email '{email}'.")
        self._record("deactivated", email)
        self.stdout.write(self.style.SUCCESS(f"Deactivated SuperAdmin {email}"))
        if not SuperAdmin.objects.filter(is_active=True).exists():
            self.stderr.write(
                "No active SuperAdmin is left. 'createsuperadmin --email <email> "
                "--update-if-exists' activates one again."
            )

    def _list(self) -> None:
        accounts = SuperAdmin.objects.order_by("email")
        if not accounts:
            self.stdout.write("No SuperAdmin exists.")
        for account in accounts:
            last_sign_in = (
                f"{timezone.localtime(account.last_login):%Y-%m-%d %H:%M}"
                if account.last_login
                else "never"
            )
            self.stdout.write(
                f"{account.email}  {'active' if account.is_active else 'inactive'}  "
                f"created {timezone.localtime(account.created_at):%Y-%m-%d}  "
                f"last sign-in {last_sign_in}"
            )

    @staticmethod
    def _record(event: str, email: str, *, alert: bool = True) -> None:
        """Leave the change where someone other than the caller sees it.

        Run through ``docker compose exec``, the log line goes to the caller's
        terminal and, in production, to the day's log file, but not to the
        container's log, so the operator gets an email as well. It names no account; ``--list`` shows them. The boot-time
        bootstrap only logs: its output is the container's log, and on a new
        installation no mail server may be set up yet.
        """
        logger.warning("superadmin.account.%s user=%s", event, email)
        if alert:
            alert_operator(
                f"Super-admin account {event}",
                f"A super-admin account was {event} with the createsuperadmin "
                "command. 'manage.py createsuperadmin --list' shows every "
                "account. If nobody on the team ran it, someone else has a "
                "shell on the server.",
            )

    def _bootstrap_is_done(self, options: dict[str, Any]) -> bool:
        """True when the boot-time bootstrap has nothing to create.

        The check is "any SuperAdmin at all", not "this email": an operator who
        retired the bootstrap account in favour of another must not see it come
        back on the next start.
        """
        if SuperAdmin.objects.exists():
            self.stdout.write(
                "A SuperAdmin already exists; leaving every account untouched."
            )
            self._warn_about_a_leftover_password()
            return True
        if not options["email"].strip() or not options["password"]:
            self.stderr.write(
                "No SuperAdmin exists yet and DJANGO_SUPERUSER_EMAIL / "
                "DJANGO_SUPERUSER_PASSWORD are not both set, so none was "
                "created. Set both in .env and restart the backend, or run "
                "'docker compose exec backend python manage.py createsuperadmin "
                "--email <email>' (it asks for the password)."
            )
            return True
        return False

    def _warn_about_a_leftover_password(self) -> None:
        """Say so when DJANGO_SUPERUSER_PASSWORD is still set although a
        SuperAdmin exists, and name the active accounts it still signs in.

        The variable is read only while no SuperAdmin exists, and stays in .env
        and in the backend's and huey's environment until someone empties it.
        Compared through the hashers, not ``SuperAdmin.check_password``, which
        saves the account when its hash is due an upgrade.
        """
        password = os.environ.get("DJANGO_SUPERUSER_PASSWORD")
        if not password:
            return
        signs_in = [
            admin.email
            for admin in SuperAdmin.objects.filter(is_active=True)
            if check_password(password, admin.password)
        ]
        if signs_in:
            self.stderr.write(
                "WARNING: DJANGO_SUPERUSER_PASSWORD is still the password of "
                f"{', '.join(signs_in)}. Change that password (in the platform, "
                "or with 'createsuperadmin --email <email> --update-if-exists'), "
                "then empty DJANGO_SUPERUSER_PASSWORD in .env; the next deploy "
                "takes it out of the containers."
            )
        else:
            self.stderr.write(
                "DJANGO_SUPERUSER_PASSWORD is still set, and is read only while "
                "no SuperAdmin exists: empty it in .env; the next deploy takes "
                "it out of the containers."
            )

    @staticmethod
    def _prompt_password() -> str:
        if not sys.stdin.isatty():
            raise CommandError(
                "No --password given and stdin is not a TTY. "
                "Pass --password explicitly when running non-interactively."
            )
        first = getpass.getpass("Password: ")
        second = getpass.getpass("Password (again): ")
        if first != second:
            raise CommandError("Passwords did not match.")
        return first

    @staticmethod
    def _validate_password(password: str) -> None:
        if not password:
            raise CommandError("Password is required.")
        if len(password) < _MIN_PASSWORD_LENGTH:
            raise CommandError(
                f"Password must be at least {_MIN_PASSWORD_LENGTH} characters."
            )
        if re.fullmatch(r"\d+", password):
            raise CommandError("Password cannot be entirely numeric.")
