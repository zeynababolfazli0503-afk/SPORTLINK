"""One-time production bootstrap command to create the initial ``super_admin``.

Security guarantees:
- Does NOT accept a ``--password`` CLI flag (passwords never appear in shell
  history or process listings). Reads interactively via ``getpass`` or from
  standard input with ``--password-stdin``.
- Refuses to run when any active, non-deleted ``super_admin`` already exists.
- Uses a PostgreSQL transaction-scoped advisory lock (``pg_advisory_xact_lock``)
  to prevent concurrent bootstrap races.
- Never modifies database schema or runs demo seeds.
- Writes a sanitized audit entry to ``admin_activity_logs`` without storing
  passwords, mobile numbers, or email addresses.
"""

from __future__ import annotations

import getpass
import sys
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.accounts.models import User, UserRole
from apps.core.admin_services import log_admin_activity
from apps.core.models import City
from apps.core.validators import (
    evaluate_password_strength,
    validate_email,
    validate_iranian_mobile,
    validate_required_text,
)

_BOOTSTRAP_LOCK_KEY = "sportlink:bootstrap_super_admin"


def _read_password(*, from_stdin: bool) -> str:
    if from_stdin:
        raw = sys.stdin.readline()
        password = raw.rstrip("\r\n")
        if not password:
            raise CommandError("No password was provided on standard input.")
        return password

    if not sys.stdin.isatty():
        raise CommandError(
            "Interactive TTY not detected. Re-run with --password-stdin to provide the password securely."
        )

    password = getpass.getpass("Super Admin password: ")
    confirm = getpass.getpass("Confirm password: ")
    if password != confirm:
        raise CommandError("Passwords do not match.")
    return password


class Command(BaseCommand):
    help = (
        "Safely create the very first production super_admin account once. "
        "Locks itself once an active super_admin exists."
    )

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--mobile",
            required=True,
            help="Iranian mobile number (11 digits starting with 09).",
        )
        parser.add_argument(
            "--first-name",
            required=True,
            dest="first_name",
            help="First name (2 to 50 characters).",
        )
        parser.add_argument(
            "--last-name",
            required=True,
            dest="last_name",
            help="Last name (2 to 50 characters).",
        )
        parser.add_argument(
            "--email",
            default="",
            help="Optional email address.",
        )
        parser.add_argument(
            "--city-slug",
            default="mashhad",
            dest="city_slug",
            help="Existing city slug in `cities` table (default: mashhad).",
        )
        parser.add_argument(
            "--password-stdin",
            action="store_true",
            dest="password_stdin",
            help="Read the password from standard input (first line) instead of prompting interactively.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        mobile_res = validate_iranian_mobile(options["mobile"])
        if not mobile_res.valid:
            raise CommandError(mobile_res.message)

        first_res = validate_required_text(
            options["first_name"], "نام", min_len=2, max_len=50
        )
        if not first_res.valid:
            raise CommandError(first_res.message)

        last_res = validate_required_text(
            options["last_name"], "نام خانوادگی", min_len=2, max_len=50
        )
        if not last_res.valid:
            raise CommandError(last_res.message)

        normalized_email: str | None = None
        raw_email = (options.get("email") or "").strip()
        if raw_email:
            email_res = validate_email(raw_email, required=True)
            if not email_res.valid:
                raise CommandError(email_res.message)
            normalized_email = email_res.normalized

        city_slug = (options.get("city_slug") or "mashhad").strip().lower()
        if not city_slug or len(city_slug) > 80:
            raise CommandError("Invalid --city-slug value.")

        password = _read_password(from_stdin=bool(options.get("password_stdin")))
        pwd_res = evaluate_password_strength(password)
        if not pwd_res.valid:
            raise CommandError(pwd_res.message)

        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtext(%s))",
                    [_BOOTSTRAP_LOCK_KEY],
                )

            if User.objects.filter(
                role=UserRole.SUPER_ADMIN,
                is_active=True,
                deleted_at__isnull=True,
            ).exists():
                raise CommandError(
                    "An active super_admin account already exists. "
                    "One-time bootstrap is locked."
                )

            if User.objects.filter(
                mobile=mobile_res.normalized,
                deleted_at__isnull=True,
            ).exists():
                raise CommandError(
                    "An active account with the provided mobile number already exists."
                )

            city = City.objects.filter(slug=city_slug).first()
            if city is None:
                raise CommandError(
                    f"City with slug '{city_slug}' was not found. "
                    "Run `npm run db:seed` (never `db:seed:dev`) before bootstrapping."
                )

            user = User.objects.create_superuser(
                mobile=mobile_res.normalized,
                password=password,
                first_name=first_res.normalized,
                last_name=last_res.normalized,
                city_id=city.id,
                email=normalized_email,
            )

            log_admin_activity(
                user,
                "ایجاد حساب اولیه مدیر کل سامانه",
                target_type="user",
                target_id=str(user.id),
                metadata={
                    "source": "bootstrap_super_admin",
                    "city_slug": city.slug,
                    "role": UserRole.SUPER_ADMIN,
                },
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Initial super_admin created (user_id={user.id}, city={city.slug})."
            )
        )
