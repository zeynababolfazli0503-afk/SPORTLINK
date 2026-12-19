"""AppConfig for `apps.accounts` ensuring auth signals match `users` schema at startup."""

from __future__ import annotations

from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.accounts"

    def ready(self) -> None:
        from django.contrib.auth.models import update_last_login
        from django.contrib.auth.signals import user_logged_in

        # `users` table has no `last_login` column (sessions store `login_at`).
        user_logged_in.disconnect(update_last_login)
