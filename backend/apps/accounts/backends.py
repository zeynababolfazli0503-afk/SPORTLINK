"""Custom Django authentication backend supporting mobile or email login."""

from __future__ import annotations

from django.contrib.auth.backends import BaseBackend
from django.contrib.auth.models import update_last_login
from django.contrib.auth.signals import user_logged_in

from apps.accounts.models import User
from apps.accounts.scrypt_utils import verify_node_scrypt
from apps.core.validators import validate_identifier

# `users` table does not have a `last_login` column (login time is recorded on `user_sessions.login_at`).
user_logged_in.disconnect(update_last_login)

_DUMMY_SCRYPT_HASH = (
    "scrypt$00000000000000000000000000000000$"
    + "0" * 128
)


class SportlinkAuthBackend(BaseBackend):
    """Authenticate active, non-deleted users via Iranian mobile or email."""

    def authenticate(
        self,
        request: object = None,
        username: str | None = None,
        password: str | None = None,
        *,
        identifier: str | None = None,
        **kwargs: object,
    ) -> User | None:
        raw_identifier = identifier if identifier is not None else username
        if not raw_identifier or password is None:
            return None

        parsed = validate_identifier(raw_identifier)
        if not parsed.valid:
            return None

        qs = User.objects.select_related("city").filter(
            deleted_at__isnull=True,
            is_active=True,
        )
        if parsed.identifier_type == "email":
            user = qs.filter(email__iexact=parsed.normalized).first()
        else:
            user = qs.filter(mobile=parsed.normalized).first()

        if user is None:
            # Constant-work mitigation against timing user enumeration.
            verify_node_scrypt(password, _DUMMY_SCRYPT_HASH)
            return None

        if user.check_password(password):
            return user
        return None

    def get_user(self, user_id: object) -> User | None:
        if not user_id:
            return None
        import uuid
        from django.core.exceptions import ValidationError

        try:
            normalized_uuid = uuid.UUID(str(user_id))
            return (
                User.objects.select_related("city")
                .filter(pk=normalized_uuid, deleted_at__isnull=True, is_active=True)
                .first()
            )
        except (ValueError, ValidationError):
            return None
