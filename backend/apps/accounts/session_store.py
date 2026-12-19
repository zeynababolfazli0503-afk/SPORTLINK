"""Custom Django SessionStore backed directly by the existing `user_sessions` table.

Design contract:
- Raw session key (`secrets.token_urlsafe(32)`) is stored ONLY in the HttpOnly cookie.
- PostgreSQL `user_sessions.token_hash` stores `sha256(session_key).hexdigest()`.
- `user_sessions.user_id` is `NOT NULL REFERENCES users(id)`, so anonymous/unauthenticated
  requests NEVER insert rows into `user_sessions` (`CSRF_USE_SESSIONS` remains `False`).
- `expires_at` is computed from `platform_settings.session_timeout_minutes` (default 30,
  clamped [5, 1440]) and always satisfies `expires_at >= login_at`.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta

from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY
from django.contrib.sessions.backends.base import CreateError, SessionBase
from django.db import DatabaseError, IntegrityError, connection
from django.utils import timezone

DEFAULT_SESSION_TIMEOUT_MINUTES = 30
MIN_SESSION_TIMEOUT_MINUTES = 5
MAX_SESSION_TIMEOUT_MINUTES = 1440
SLIDING_REFRESH_INTERVAL_SECONDS = 60
AUTH_BACKEND_PATH = "apps.accounts.backends.SportlinkAuthBackend"
ALLOWED_SESSION_KEYS = frozenset({SESSION_KEY, BACKEND_SESSION_KEY, HASH_SESSION_KEY})
MAX_CREATE_RETRIES = 5


def hash_session_token(session_key: str) -> str:
    """Hash raw session token with SHA-256 before storing or querying `user_sessions.token_hash`."""
    if not isinstance(session_key, str) or not session_key:
        raise ValueError("session_key must be a non-empty string")
    return hashlib.sha256(session_key.encode("utf-8")).hexdigest()


def clamp_session_timeout_minutes(minutes: int | None) -> int:
    """Enforce `platform_settings.session_timeout_minutes` bounds [5, 1440]."""
    if minutes is None:
        return DEFAULT_SESSION_TIMEOUT_MINUTES
    return max(MIN_SESSION_TIMEOUT_MINUTES, min(MAX_SESSION_TIMEOUT_MINUTES, int(minutes)))


def compute_expires_at(anchor: datetime, timeout_minutes: int | None) -> datetime:
    """Compute session expiration >= anchor."""
    minutes = clamp_session_timeout_minutes(timeout_minutes)
    return anchor + timedelta(minutes=minutes)


def should_refresh_sliding_expiry(
    last_activity_at: datetime | None,
    now: datetime,
    *,
    min_interval_seconds: int = SLIDING_REFRESH_INTERVAL_SECONDS,
) -> bool:
    if last_activity_at is None:
        return True
    return (now - last_activity_at).total_seconds() >= min_interval_seconds


class SessionStore(SessionBase):
    """Django session engine mapped to `user_sessions` + `users` + `platform_settings`."""

    def __init__(
        self,
        session_key: str | None = None,
        *,
        user_agent: str = "",
        ip_address: str | None = None,
    ) -> None:
        super().__init__(session_key)
        self._client_user_agent = (user_agent or "")[:512]
        self._client_ip_address = ip_address

    def __setitem__(self, key: str, value: object) -> None:
        if key not in ALLOWED_SESSION_KEYS:
            raise TypeError(
                f"SportlinkSessionStore only persists authentication keys {sorted(ALLOWED_SESSION_KEYS)}; "
                f"cannot store non-auth key {key!r} in `user_sessions` (no `session_data` column)."
            )
        super().__setitem__(key, value)

    def set_client_metadata(
        self,
        *,
        user_agent: str = "",
        ip_address: str | None = None,
    ) -> None:
        self._client_user_agent = (user_agent or "")[:512]
        self._client_ip_address = ip_address

    def _get_new_session_key(self) -> str:
        return secrets.token_urlsafe(32)

    def _get_session_timeout_minutes(self) -> int:
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT session_timeout_minutes FROM platform_settings WHERE id = 1 LIMIT 1"
                )
                row = cursor.fetchone()
                if row and row[0] is not None:
                    return clamp_session_timeout_minutes(int(row[0]))
        except DatabaseError:
            pass
        return DEFAULT_SESSION_TIMEOUT_MINUTES

    def exists(self, session_key: str) -> bool:
        if not session_key:
            return False
        token_digest = hash_session_token(session_key)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM user_sessions s
                INNER JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = %s
                  AND s.revoked_at IS NULL
                  AND s.expires_at > NOW()
                  AND u.deleted_at IS NULL
                  AND u.is_active = TRUE
                LIMIT 1
                """,
                [token_digest],
            )
            return cursor.fetchone() is not None

    def create(self) -> None:
        for _ in range(MAX_CREATE_RETRIES):
            self._session_key = self._get_new_session_key()
            self.modified = True
            if not self.get(SESSION_KEY):
                return
            try:
                self.save(must_create=True)
                return
            except CreateError:
                continue
        raise RuntimeError("Unable to allocate a unique session key in `user_sessions`.")

    def load(self) -> dict[str, object]:
        if not self.session_key:
            return {}

        token_digest = hash_session_token(self.session_key)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    s.id,
                    s.user_id,
                    s.login_at,
                    s.last_activity_at,
                    u.password_hash
                FROM user_sessions s
                INNER JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = %s
                  AND s.revoked_at IS NULL
                  AND s.expires_at > NOW()
                  AND u.deleted_at IS NULL
                  AND u.is_active = TRUE
                LIMIT 1
                """,
                [token_digest],
            )
            row = cursor.fetchone()

        if not row:
            self._session_key = None
            return {}

        session_id, user_id, login_at, last_activity_at, password_hash = row
        now = timezone.now()

        if should_refresh_sliding_expiry(last_activity_at, now):
            timeout_minutes = self._get_session_timeout_minutes()
            new_expires_at = max(login_at, compute_expires_at(now, timeout_minutes))
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE user_sessions
                    SET last_activity_at = %s,
                        expires_at = %s
                    WHERE id = %s AND revoked_at IS NULL
                    """,
                    [now, new_expires_at, session_id],
                )

        from apps.accounts.models import User

        ephemeral_user = User(id=user_id, password=password_hash)
        return {
            SESSION_KEY: str(user_id),
            BACKEND_SESSION_KEY: AUTH_BACKEND_PATH,
            HASH_SESSION_KEY: ephemeral_user.get_session_auth_hash(),
        }

    def save(self, must_create: bool = False) -> None:
        user_id = self.get(SESSION_KEY)
        if not user_id:
            # `user_sessions.user_id` is NOT NULL; anonymous sessions are never persisted.
            return

        if not self.session_key:
            self._session_key = self._get_new_session_key()
            must_create = True

        token_digest = hash_session_token(self.session_key)
        now = timezone.now()
        timeout_minutes = self._get_session_timeout_minutes()
        expires_at = compute_expires_at(now, timeout_minutes)

        if must_create:
            try:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO user_sessions (
                            user_id,
                            token_hash,
                            user_agent,
                            ip_address,
                            login_at,
                            last_activity_at,
                            expires_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        [
                            str(user_id),
                            token_digest,
                            self._client_user_agent,
                            self._client_ip_address,
                            now,
                            now,
                            expires_at,
                        ],
                    )
            except IntegrityError as exc:
                raise CreateError from exc
            return

        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE user_sessions
                SET user_id = %s,
                    last_activity_at = %s,
                    expires_at = GREATEST(login_at, %s)
                WHERE token_hash = %s
                  AND revoked_at IS NULL
                  AND expires_at > NOW()
                """,
                [str(user_id), now, expires_at, token_digest],
            )
            if cursor.rowcount == 0:
                cursor.execute(
                    """
                    INSERT INTO user_sessions (
                        user_id,
                        token_hash,
                        user_agent,
                        ip_address,
                        login_at,
                        last_activity_at,
                        expires_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        str(user_id),
                        token_digest,
                        self._client_user_agent,
                        self._client_ip_address,
                        now,
                        now,
                        expires_at,
                    ],
                )

    def delete(self, session_key: str | None = None) -> None:
        key = session_key if session_key is not None else self.session_key
        if not key:
            return
        token_digest = hash_session_token(key)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE user_sessions
                SET revoked_at = NOW()
                WHERE token_hash = %s AND revoked_at IS NULL
                """,
                [token_digest],
            )

    @classmethod
    def clear_expired(cls) -> None:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM user_sessions
                WHERE expires_at < NOW() - INTERVAL '30 days'
                   OR (revoked_at IS NOT NULL AND revoked_at < NOW() - INTERVAL '30 days')
                """
            )
