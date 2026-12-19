"""Django + Pytest verification suite for Phase 1 — Step 1.1.

Designed to run via `pytest` in the target Python + Django + PostgreSQL environment.
Pure unit checks run without requiring live writes; DB-backed session/auth checks verify
against PostgreSQL when reachable or via mocked cursors when offline.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
from unittest.mock import MagicMock, patch
import uuid

import pytest
from django.conf import settings
from django.contrib.auth.signals import user_logged_in

from apps.accounts.backends import SportlinkAuthBackend
from apps.accounts.hashers import ScryptNodePasswordHasher
from apps.accounts.models import OtpVerification, User, UserRole, UserSession
from apps.accounts.session_store import (
    AUTH_BACKEND_PATH,
    DEFAULT_SESSION_TIMEOUT_MINUTES,
    SessionStore,
    clamp_session_timeout_minutes,
    compute_expires_at,
    hash_session_token,
    should_refresh_sliding_expiry,
)
from apps.core.models import City, ClubType, Neighborhood, PlatformSetting, StoredFile


def test_settings_enforces_no_migrations_and_custom_engines() -> None:
    assert settings.AUTH_USER_MODEL == "accounts.User"
    assert settings.SESSION_ENGINE == "apps.accounts.session_store"
    assert settings.SESSION_COOKIE_HTTPONLY is True
    assert settings.CSRF_USE_SESSIONS is False
    assert "auth.E003" in settings.SILENCED_SYSTEM_CHECKS
    assert settings.TIME_ZONE == "Asia/Tehran"
    for app_key in ("admin", "auth", "contenttypes", "sessions", "core", "accounts"):
        assert settings.MIGRATION_MODULES[app_key] is None


def test_all_step1_1_models_are_unmanaged_and_user_has_no_last_login() -> None:
    models_to_check = (
        City,
        Neighborhood,
        ClubType,
        StoredFile,
        PlatformSetting,
        User,
        UserSession,
        OtpVerification,
    )
    for model in models_to_check:
        assert model._meta.managed is False

    assert User.last_login is None
    assert User._meta.get_field("password").column == "password_hash"
    assert User._meta.db_table == "users"
    assert UserSession._meta.db_table == "user_sessions"
    assert OtpVerification._meta.db_table == "otp_verifications"


def test_update_last_login_signal_is_disconnected() -> None:
    receiver_names = [
        getattr(ref(), "__name__", "")
        for _, ref, _ in user_logged_in.receivers
        if ref() is not None
    ]
    assert "update_last_login" not in receiver_names


def test_scrypt_node_password_hasher_roundtrip() -> None:
    hasher = ScryptNodePasswordHasher()
    salt = hasher.salt()
    assert len(salt) == 32
    encoded = hasher.encode("MashhadSport#1405", salt)
    assert encoded.startswith(f"scrypt${salt}$")
    assert hasher.verify("MashhadSport#1405", encoded) is True
    assert hasher.verify("WrongPassword", encoded) is False
    assert hasher.must_update(encoded) is False
    summary = hasher.safe_summary(encoded)
    assert summary["algorithm"] == "scrypt"


def test_user_role_derived_staff_and_superuser_properties() -> None:
    regular = User(role=UserRole.USER, is_active=True, deleted_at=None)
    assert regular.is_staff is False
    assert regular.is_superuser is False

    sub_admin = User(role=UserRole.SUB_ADMIN, is_active=True, deleted_at=None)
    assert sub_admin.is_staff is True
    assert sub_admin.is_superuser is False

    super_admin = User(role=UserRole.SUPER_ADMIN, is_active=True, deleted_at=None)
    assert super_admin.is_staff is True
    assert super_admin.is_superuser is True

    deleted_admin = User(
        role=UserRole.SUPER_ADMIN,
        is_active=True,
        deleted_at=datetime.now(dt_timezone.utc),
    )
    assert deleted_admin.is_staff is False
    assert deleted_admin.is_superuser is False


def test_session_store_token_hash_and_timeout_helpers() -> None:
    digest = hash_session_token("raw-session-token")
    assert len(digest) == 64
    assert digest != "raw-session-token"

    assert clamp_session_timeout_minutes(None) == DEFAULT_SESSION_TIMEOUT_MINUTES
    assert clamp_session_timeout_minutes(1) == 5
    assert clamp_session_timeout_minutes(2000) == 1440

    anchor = datetime(2026, 1, 1, 12, 0, tzinfo=dt_timezone.utc)
    expires = compute_expires_at(anchor, 30)
    assert expires == anchor + timedelta(minutes=30)
    assert expires >= anchor

    assert should_refresh_sliding_expiry(anchor, anchor + timedelta(seconds=30)) is False
    assert should_refresh_sliding_expiry(anchor, anchor + timedelta(seconds=65)) is True


def test_session_store_skips_db_write_for_anonymous_sessions() -> None:
    store = SessionStore()
    with patch("apps.accounts.session_store.connection.cursor") as mock_cursor:
        store.save()
        mock_cursor.assert_not_called()


def test_session_store_load_reconstructs_auth_dict_from_user_sessions_row() -> None:
    user_id = uuid.uuid4()
    hasher = ScryptNodePasswordHasher()
    pwd_hash = hasher.encode("ValidPass123", hasher.salt())
    now = datetime.now(dt_timezone.utc)

    mock_cursor = MagicMock()
    mock_cursor.fetchone.side_effect = [
        (uuid.uuid4(), user_id, now - timedelta(minutes=5), now - timedelta(seconds=10), pwd_hash),
    ]
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_cursor

    store = SessionStore(session_key="raw-token-abc")
    with patch("apps.accounts.session_store.connection.cursor", return_value=mock_cm):
        data = store.load()

    assert data["_auth_user_id"] == str(user_id)
    assert data["_auth_user_backend"] == AUTH_BACKEND_PATH
    expected_auth_hash = User(id=user_id, password=pwd_hash).get_session_auth_hash()
    assert data["_auth_user_hash"] == expected_auth_hash


def test_auth_backend_authenticates_valid_user_with_normalized_identifier() -> None:
    hasher = ScryptNodePasswordHasher()
    pwd_hash = hasher.encode("ClubManager99", hasher.salt())
    fake_user = User(
        id=uuid.uuid4(),
        mobile="09151234567",
        email="manager@sportlink.ir",
        first_name="رضا",
        last_name="رضایی",
        password=pwd_hash,
        is_active=True,
        deleted_at=None,
    )

    mock_qs = MagicMock()
    mock_qs.filter.return_value = mock_qs
    mock_qs.first.return_value = fake_user

    with patch.object(User.objects, "select_related", return_value=mock_qs):
        backend = SportlinkAuthBackend()
        authed = backend.authenticate(identifier="۰۹۱۵-۱۲۳-۴۵۶۷", password="ClubManager99")
        assert authed is fake_user

        rejected = backend.authenticate(identifier="09151234567", password="wrong")
        assert rejected is None
        assert backend.get_user("not-a-uuid") is None


def test_session_store_rejects_non_auth_keys_loudly() -> None:
    store = SessionStore()
    with pytest.raises(TypeError):
        store["custom_non_auth_key"] = "should-not-silently-drop"
