"""Django + DRF + Pytest integration test suite for Phase 1 — Step 1.2."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import logging
import uuid

from django.conf import settings
from django.db import DatabaseError
from django.test import override_settings
import pytest
from rest_framework.test import APIClient

from config.settings import build_csrf_trusted_origins
from apps.accounts.models import OtpPurpose, User, UserRole
from apps.accounts.otp_service import (
    OtpError,
    OtpRequestOutcome,
    OtpVerifyOutcome,
    deliver_otp_code,
    consume_verified_otp_token,
    request_otp,
    verify_otp_and_issue_token,
)
from apps.accounts.otp_tokens import create_otp_proof_token, hash_otp_code
from apps.accounts.permissions import (
    IsAuthenticatedActive,
    IsClubManager,
    IsStaffAdmin,
    IsSuperAdmin,
    get_client_ip,
    make_admin_permission_class,
)
from apps.accounts.serializers import UserPublicSerializer
from apps.accounts.services import change_user_password, reset_user_password_with_otp
from apps.accounts.session_store import SessionStore
from apps.core.models import City


def _make_user(role: str = UserRole.USER, *, is_active: bool = True, deleted_at=None) -> User:
    city = City(id=1, name="مشهد", slug="mashhad", is_active=True)
    user = User(
        id=uuid.uuid4(),
        first_name="سارا",
        last_name="احمدی",
        email="sara@sportlink.ir",
        mobile="09151234567",
        password="scrypt$00112233445566778899aabbccddeeff$" + "0" * 128,
        role=role,
        city=city,
        bio="",
        avatar_url="",
        notification_sound_enabled=False,
        is_active=is_active,
        deleted_at=deleted_at,
        created_at=datetime(2026, 1, 1, tzinfo=dt_timezone.utc),
    )
    return user


def _mock_cursor_cm(cursor: MagicMock) -> MagicMock:
    cm = MagicMock()
    cm.__enter__.return_value = cursor
    cm.__exit__.return_value = False
    return cm


def test_health_endpoint_handles_connected_and_unavailable_db() -> None:
    client = APIClient()
    mock_cursor = MagicMock()
    mock_cursor.fetchone.return_value = ("Asia/Tehran", "UTF8")
    with patch("apps.core.views.connection.cursor", return_value=_mock_cursor_cm(mock_cursor)):
        ok_res = client.get("/api/health/")
    assert ok_res.status_code == 200
    assert ok_res.json() == {
        "status": "ok",
        "database": "connected",
        "timezone": "Asia/Tehran",
        "encoding": "UTF8",
    }

    with patch("apps.core.views.connection.cursor", side_effect=DatabaseError("offline")):
        down_res = client.get("/api/health/")
    assert down_res.status_code == 503
    assert down_res.json() == {"status": "degraded", "database": "unavailable"}


def test_csrf_enforced_on_post_and_cookie_issued_for_static_mpa() -> None:
    client = APIClient(enforce_csrf_checks=True)

    # POST without CSRF cookie/header must be blocked (403)
    blocked = client.post(
        "/api/auth/login/",
        {"identifier": "09151234567", "password": "ValidPassword123"},
        format="json",
    )
    assert blocked.status_code == 403

    # GET /api/auth/csrf/ issues CSRF cookie cleanly
    csrf_res = client.get("/api/auth/csrf/")
    assert csrf_res.status_code == 200
    assert settings.CSRF_COOKIE_NAME in csrf_res.cookies
    csrf_token = csrf_res.cookies[settings.CSRF_COOKIE_NAME].value

    user = _make_user()
    with (
        patch("apps.accounts.views.authenticate", return_value=user),
        patch("apps.accounts.views.login"),
    ):
        allowed = client.post(
            "/api/auth/login/",
            {"identifier": "09151234567", "password": "ValidPassword123"},
            format="json",
            HTTP_X_CSRFTOKEN=csrf_token,
        )
    assert allowed.status_code == 200


def test_guest_session_endpoint_and_strict_me_endpoint() -> None:
    client = APIClient()
    sess_res = client.get("/api/auth/session/")
    assert sess_res.status_code == 200
    assert sess_res.json() == {"authenticated": False, "user": None}
    assert settings.CSRF_COOKIE_NAME in sess_res.cookies

    anon_me = client.get("/api/auth/me/")
    assert anon_me.status_code in {401, 403}

    user = _make_user()
    client.force_authenticate(user=user)
    with patch("apps.accounts.serializers.connection.cursor"):
        ok_me = client.get("/api/auth/me/")
    assert ok_me.status_code == 200
    body = ok_me.json()
    assert body["authenticated"] is True
    assert body["user"]["mobile"] == "09151234567"
    assert "password" not in body["user"]
    assert "password_hash" not in body["user"]


def test_login_supports_mobile_and_email_and_logout_revokes_session() -> None:
    client = APIClient()
    with patch("apps.accounts.views.authenticate", return_value=None):
        bad_res = client.post(
            "/api/auth/login/",
            {"identifier": "09151234567", "password": "wrong-password"},
            format="json",
        )
    assert bad_res.status_code == 401
    assert bad_res.json()["code"] == "invalid_credentials"

    user = _make_user()
    for identifier in ("۰۹۱۵-۱۲۳-۴۵۶۷", "Sara@Sportlink.ir"):
        with (
            patch("apps.accounts.views.authenticate", return_value=user) as mock_auth,
            patch("apps.accounts.views.login") as mock_login,
        ):
            ok_res = client.post(
                "/api/auth/login/",
                {"identifier": identifier, "password": "ValidPassword123"},
                format="json",
            )
        assert ok_res.status_code == 200
        assert ok_res.json()["user"]["id"] == str(user.id)
        mock_auth.assert_called_once()
        mock_login.assert_called_once()

    with patch("apps.accounts.views.logout") as mock_logout:
        out_res = client.post("/api/auth/logout/")
    assert out_res.status_code == 200
    mock_logout.assert_called_once()


def test_otp_rate_limit_expiry_attempt_limit_and_one_time_token_consumption() -> None:
    mock_cursor = MagicMock()
    cm = _mock_cursor_cm(mock_cursor)

    # 1) Cooldown / rate limit blocks immediate resend
    mock_cursor.fetchone.return_value = (datetime.now(dt_timezone.utc) - timedelta(seconds=10),)
    with (
        patch("apps.accounts.otp_service.transaction.atomic"),
        patch("apps.accounts.otp_service.User.objects.filter") as mock_ufilter,
        patch("apps.accounts.otp_service.connection.cursor", return_value=cm),
    ):
        mock_ufilter.return_value.only.return_value.first.return_value = None
        with pytest.raises(OtpError) as exc_rl:
            request_otp(raw_mobile="09151234567", purpose=OtpPurpose.REGISTER)
        assert exc_rl.value.status_code == 429
        assert exc_rl.value.code == "otp_rate_limited"

    # 2) Expired OTP rejected
    otp_id = uuid.uuid4()
    code_hash = hash_otp_code(mobile="09151234567", purpose=OtpPurpose.REGISTER, code="123456")
    mock_cursor.fetchone.return_value = (
        otp_id,
        code_hash,
        0,
        5,
        datetime.now(dt_timezone.utc) - timedelta(seconds=5),
    )
    with (
        patch("apps.accounts.otp_service.transaction.atomic"),
        patch("apps.accounts.otp_service.connection.cursor", return_value=cm),
    ):
        with pytest.raises(OtpError) as exc_exp:
            verify_otp_and_issue_token(
                raw_mobile="09151234567",
                purpose=OtpPurpose.REGISTER,
                raw_code="123456",
            )
        assert exc_exp.value.code == "otp_expired"

    # 3) Max attempts reached blocks further checks
    mock_cursor.fetchone.return_value = (
        otp_id,
        code_hash,
        5,
        5,
        datetime.now(dt_timezone.utc) + timedelta(seconds=60),
    )
    with (
        patch("apps.accounts.otp_service.transaction.atomic"),
        patch("apps.accounts.otp_service.connection.cursor", return_value=cm),
    ):
        with pytest.raises(OtpError) as exc_max:
            verify_otp_and_issue_token(
                raw_mobile="09151234567",
                purpose=OtpPurpose.REGISTER,
                raw_code="123456",
            )
        assert exc_max.value.status_code == 429
        assert exc_max.value.code == "otp_attempts_exceeded"

    # 4) Wrong code increments attempt_count atomically
    mock_cursor.fetchone.return_value = (
        otp_id,
        code_hash,
        1,
        5,
        datetime.now(dt_timezone.utc) + timedelta(seconds=60),
    )
    with (
        patch("apps.accounts.otp_service.transaction.atomic"),
        patch("apps.accounts.otp_service.connection.cursor", return_value=cm),
    ):
        with pytest.raises(OtpError) as exc_mis:
            verify_otp_and_issue_token(
                raw_mobile="09151234567",
                purpose=OtpPurpose.REGISTER,
                raw_code="999999",
            )
        assert exc_mis.value.code == "otp_mismatch"
        assert any("attempt_count = attempt_count + 1" in str(c.args[0]) for c in mock_cursor.execute.call_args_list)

    # 5) verification_token cannot be reused after expiration/consumption
    token = create_otp_proof_token(
        otp_id=str(otp_id),
        mobile="09151234567",
        purpose=OtpPurpose.REGISTER,
        secret_key=settings.SECRET_KEY,
    )
    # First consumption succeeds while expires_at > now; second fails once expired
    mock_cursor.fetchone.side_effect = [
        (otp_id, datetime.now(dt_timezone.utc), datetime.now(dt_timezone.utc) + timedelta(seconds=300)),
        (otp_id, datetime.now(dt_timezone.utc), datetime.now(dt_timezone.utc) - timedelta(seconds=1)),
    ]
    with patch("apps.accounts.otp_service.connection.cursor", return_value=cm):
        consumed_id = consume_verified_otp_token(
            verification_token=token,
            mobile="09151234567",
            purpose=OtpPurpose.REGISTER,
        )
        assert consumed_id == str(otp_id)

        with pytest.raises(OtpError) as exc_reuse:
            consume_verified_otp_token(
                verification_token=token,
                mobile="09151234567",
                purpose=OtpPurpose.REGISTER,
            )
        assert exc_reuse.value.code == "otp_already_used_or_expired"


def test_otp_request_and_verify_endpoints_never_leak_raw_code() -> None:
    client = APIClient()
    with patch(
        "apps.accounts.views.request_otp",
        return_value=OtpRequestOutcome(
            mobile="09151234567",
            purpose=OtpPurpose.REGISTER,
            expires_in_seconds=180,
            resend_after_seconds=60,
            dispatched=True,
        ),
    ):
        req_res = client.post(
            "/api/auth/otp/request/",
            {"mobile": "09151234567", "purpose": "register"},
            format="json",
        )
    assert req_res.status_code == 200
    assert "code" not in req_res.json()

    with patch(
        "apps.accounts.views.verify_otp_and_issue_token",
        return_value=OtpVerifyOutcome(
            otp_id=str(uuid.uuid4()),
            mobile="09151234567",
            purpose=OtpPurpose.REGISTER,
            verification_token="signed.token",
            expires_in_seconds=600,
        ),
    ):
        ver_res = client.post(
            "/api/auth/otp/verify/",
            {"mobile": "09151234567", "purpose": "register", "code": "482910"},
            format="json",
        )
    assert ver_res.status_code == 200
    assert ver_res.json()["verified"] is True
    assert ver_res.json()["verification_token"] == "signed.token"


def test_otp_delivery_never_logs_code_or_full_mobile(caplog) -> None:
    with (
        override_settings(DEBUG=True),
        caplog.at_level(logging.INFO, logger="sportlink.otp"),
    ):
        deliver_otp_code(mobile="09151234567", purpose="register", code="123456")

    assert "123456" not in caplog.text
    assert "09151234567" not in caplog.text


def test_csrf_trusted_origins_include_local_3001_only_in_debug() -> None:
    debug_origins = build_csrf_trusted_origins(True, ["localhost", "127.0.0.1"])
    assert "http://localhost:3001" in debug_origins
    assert "http://127.0.0.1:3001" in debug_origins

    prod_origins = build_csrf_trusted_origins(False, ["sportlink.example"])
    assert "http://localhost:3001" not in prod_origins
    assert "https://sportlink.example" in prod_origins


def test_register_creates_user_and_logs_in() -> None:
    client = APIClient()
    user = _make_user()
    with (
        patch("apps.accounts.views.register_user_with_otp", return_value=user) as mock_reg,
        patch("apps.accounts.views.login") as mock_login,
    ):
        res = client.post(
            "/api/auth/register/",
            {
                "first_name": "سارا",
                "last_name": "احمدی",
                "email": "sara@sportlink.ir",
                "mobile": "۰۹۱۵۱۲۳۴۵۶۷",
                "password": "MashhadSport1405",
                "accept_terms": True,
                "verification_token": "signed.token",
            },
            format="json",
        )
    assert res.status_code == 201
    mock_reg.assert_called_once()
    mock_login.assert_called_once()


def test_session_store_lifecycle_create_load_extend_and_revoke() -> None:
    user_id = uuid.uuid4()
    store = SessionStore()
    store["_auth_user_id"] = str(user_id)

    mock_cursor = MagicMock()
    cm = _mock_cursor_cm(mock_cursor)
    with patch("apps.accounts.session_store.connection.cursor", return_value=cm):
        store.create()
    assert store.session_key
    assert any("INSERT INTO user_sessions" in str(c.args[0]) for c in mock_cursor.execute.call_args_list)

    # load() with >= 60s inactivity triggers sliding UPDATE
    mock_cursor.reset_mock()
    old_now = datetime.now(dt_timezone.utc) - timedelta(minutes=5)
    mock_cursor.fetchone.side_effect = [
        (uuid.uuid4(), user_id, old_now, old_now, "scrypt$00112233445566778899aabbccddeeff$" + "0" * 128),
        (45,),
    ]
    with patch("apps.accounts.session_store.connection.cursor", return_value=cm):
        loaded = store.load()
    assert loaded["_auth_user_id"] == str(user_id)
    assert any("UPDATE user_sessions" in str(c.args[0]) for c in mock_cursor.execute.call_args_list)

    # delete() revokes row via revoked_at = NOW()
    mock_cursor.reset_mock()
    with patch("apps.accounts.session_store.connection.cursor", return_value=cm):
        store.delete()
    assert any("SET revoked_at = NOW()" in str(c.args[0]) for c in mock_cursor.execute.call_args_list)


def test_password_change_and_reset_revoke_all_prior_user_sessions() -> None:
    user = _make_user()
    from apps.accounts.hashers import ScryptNodePasswordHasher

    hasher = ScryptNodePasswordHasher()
    user.password = hasher.encode("OldPassword123", hasher.salt())

    mock_qs = MagicMock()
    mock_qs.filter.return_value = mock_qs
    mock_qs.first.return_value = user

    with (
        patch("apps.accounts.services.transaction.atomic"),
        patch("apps.accounts.services.User.objects.select_for_update", return_value=mock_qs),
        patch.object(user, "save"),
        patch("apps.accounts.services.revoke_user_sessions", return_value=4) as mock_revoke,
    ):
        revoked = change_user_password(
            user=user,
            current_password="OldPassword123",
            new_password="NewPassword1405",
        )
    assert revoked == 4
    mock_revoke.assert_called_once_with(user.id)

    with (
        patch("apps.accounts.services.transaction.atomic"),
        patch("apps.accounts.services.consume_verified_otp_token"),
        patch("apps.accounts.services.User.objects.select_for_update", return_value=mock_qs),
        patch.object(user, "save"),
        patch("apps.accounts.services.revoke_user_sessions", return_value=5) as mock_revoke_reset,
    ):
        revoked_reset = reset_user_password_with_otp(
            mobile="09151234567",
            verification_token="signed.token",
            new_password="ResetPassword1405",
        )
    assert revoked_reset == 5
    mock_revoke_reset.assert_called_once_with(user.id)


def test_rbac_permission_classes_enforce_roles_and_sub_admin_keys() -> None:
    regular = _make_user(UserRole.USER)
    manager = _make_user(UserRole.MANAGER)
    sub_admin = _make_user(UserRole.SUB_ADMIN)
    super_admin = _make_user(UserRole.SUPER_ADMIN)
    deleted_admin = _make_user(UserRole.SUPER_ADMIN, deleted_at=datetime.now(dt_timezone.utc))

    req = lambda u: SimpleNamespace(user=u)  # noqa: E731

    assert IsAuthenticatedActive().has_permission(req(regular), None) is True
    assert IsAuthenticatedActive().has_permission(req(deleted_admin), None) is False
    assert IsClubManager().has_permission(req(manager), None) is True
    assert IsClubManager().has_permission(req(regular), None) is False
    assert IsStaffAdmin().has_permission(req(sub_admin), None) is True
    assert IsStaffAdmin().has_permission(req(manager), None) is False
    assert IsSuperAdmin().has_permission(req(super_admin), None) is True
    assert IsSuperAdmin().has_permission(req(sub_admin), None) is False

    ClubsPerm = make_admin_permission_class("clubs")
    with patch("apps.accounts.permissions.has_sub_admin_permission", return_value=True):
        assert ClubsPerm().has_permission(req(sub_admin), None) is True
    with patch("apps.accounts.permissions.has_sub_admin_permission", return_value=False):
        assert ClubsPerm().has_permission(req(sub_admin), None) is False
    assert ClubsPerm().has_permission(req(super_admin), None) is True


def test_client_ip_only_trusts_xff_when_proxy_ssl_header_enabled() -> None:
    fake_req = SimpleNamespace(
        META={
            "REMOTE_ADDR": "10.0.0.5",
            "HTTP_X_FORWARDED_FOR": "198.51.100.42, 10.0.0.5",
        }
    )
    with override_settings(SECURE_PROXY_SSL_HEADER=None):
        assert get_client_ip(fake_req) == "10.0.0.5"

    with override_settings(SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https")):
        assert get_client_ip(fake_req) == "198.51.100.42"


def test_user_public_serializer_never_exposes_sensitive_fields() -> None:
    user = _make_user(UserRole.USER)
    data = UserPublicSerializer(user).data
    assert "password" not in data
    assert "password_hash" not in data
    assert "deleted_at" not in data
    assert data["role"] == "user"
