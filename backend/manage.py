#!/usr/bin/env python3
"""SPORTLINK Django management entry point."""

import os
import sys


def main() -> None:
    blocked_commands = {"migrate", "makemigrations", "squashmigrations"}
    if blocked_commands & set(sys.argv[1:]):
        raise SystemExit(
            "Blocked: SPORTLINK manages PostgreSQL DDL exclusively via db/migrations/*.sql. "
            "Do not run Django schema migrations against the existing 30-table database."
        )

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
