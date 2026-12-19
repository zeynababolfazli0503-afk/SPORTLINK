"""Phase 2A real-database auth tests for registration, login, logout, sessions,
RBAC roles, and manager/club ownership. Runs only against ``sportlink_test`` and
rolls every test back so no data is persisted."""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User, UserRole
from apps.accounts.permissions import IsClubManager, IsStaffAdmin, IsSuperAdmin
from apps.accounts.serializers import UserPublicSerializer
from apps.core.models import City


def _assert_test_database() -> None:
    assert connection.settings_dict["NAME"] == "sportlink_test", (
        "Refusing to run against a non-test database"
    )
    assert connection.settings_dict["ENGINE"] == "django.db.backends.postgresql"


@pytest.fixture
def auth_db(django_db_blocker):
    with django_db_blocker.unblock():
        _assert_test_database()
        with transaction.atomic():
            try:
                yield
            finally:
                connection.set_rollback(True)


def _mobile() -> str:
    return f"0915{uuid4().int % 10_000_000:07d}"


def _create_user(
    *,
    mobile: str | None = None,
    password: str = "StrongPass1405!",
    role: str = UserRole.USER,
    email: str | None = None,
    is_active: bool = True,
) -> User:
    city = City.objects.get(slug="mashhad")
    return User.objects.create_user(
        mobile=mobile or _mobile(),
        password=password,
        first_name="سارا",
        last_name="احمدی",
        email=email,
        city_id=city.id,
        role=role,
        is_active=is_active,
    )


@contextmanager
def _capture_otp_codes():
    codes: dict[tuple[str, str], str] = {}

    def fake_deliver(*, mobile: str, purpose: str, code: str) -> None:
        codes[(mobile, purpose)] = code

    with patch("apps.accounts.otp_service.deliver_otp_code", side_effect=fake_deliver):
        yield codes


def _post_otp_request(client: APIClient, mobile: str, purpose: str, csrf_token: str | None = None):
    kwargs = {"HTTP_X_CSRFTOKEN": csrf_token} if csrf_token else {}
    with _capture_otp_codes() as codes:
        response = client.post(
            "/api/auth/otp/request/",
            {"mobile": mobile, "purpose": purpose},
            format="json",
            **kwargs,
        )
    assert response.status_code == 200, response.content
    return codes[(mobile, purpose)], response.json()


def _verify_otp(
    client: APIClient,
    mobile: str,
    purpose: str,
    code: str,
    csrf_token: str | None = None,
) -> str:
    kwargs = {"HTTP_X_CSRFTOKEN": csrf_token} if csrf_token else {}
    response = client.post(
        "/api/auth/otp/verify/",
        {"mobile": mobile, "purpose": purpose, "code": code},
        format="json",
        **kwargs,
    )
    assert response.status_code == 200, response.content
    return response.json()["verification_token"]


def _registration_payload(mobile: str, verification_token: str) -> dict:
    return {
        "first_name": "سارا",
        "last_name": "احمدی",
        "email": f"sara.{uuid4().hex[:8]}@sportlink.ir",
        "mobile": mobile,
        "password": "StrongPass1405!",
        "accept_terms": True,
        "verification_token": verification_token,
    }


def _register_with_otp(
    client: APIClient,
    mobile: str,
    *,
    csrf_token: str | None = None,
    **overrides,
):
    code, _ = _post_otp_request(client, mobile, "register", csrf_token=csrf_token)
    verification_token = _verify_otp(
        client,
        mobile,
        "register",
        code,
        csrf_token=csrf_token,
    )
    payload = _registration_payload(mobile, verification_token)
    payload.update(overrides)
    kwargs = {"HTTP_X_CSRFTOKEN": csrf_token} if csrf_token else {}
    return client.post("/api/auth/register/", payload, format="json", **kwargs)


def test_registration_creates_active_user_and_authenticates(auth_db) -> None:
    client = APIClient()
    mobile = _mobile()

    response = _register_with_otp(client, mobile)
    assert response.status_code == 201, response.content

    body = response.json()
    assert body["user"]["mobile"] == mobile
    assert "password" not in body["user"]
    assert "password_hash" not in body["user"]

    session = client.get("/api/auth/session/")
    assert session.status_code == 200
    assert session.json()["authenticated"] is True

    me = client.get("/api/auth/me/")
    assert me.status_code == 200
    assert me.json()["user"]["mobile"] == mobile


def test_registration_rejects_duplicate_mobile(auth_db) -> None:
    client = APIClient()
    mobile = _mobile()

    first = _register_with_otp(client, mobile)
    assert first.status_code == 201, first.content

    duplicate = _register_with_otp(client, mobile, email="duplicate@example.ir")
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "mobile_already_exists"
    assert User.objects.filter(mobile=mobile, deleted_at__isnull=True).count() == 1


def test_login_logout_and_session_revocation(auth_db) -> None:
    client = APIClient()
    user = _create_user()

    login = client.post(
        "/api/auth/login/",
        {"identifier": user.mobile, "password": "StrongPass1405!"},
        format="json",
    )
    assert login.status_code == 200
    assert login.json()["user"]["mobile"] == user.mobile

    assert client.get("/api/auth/session/").json()["authenticated"] is True
    assert client.get("/api/auth/me/").status_code == 200

    logout = client.post("/api/auth/logout/", format="json")
    assert logout.status_code == 200

    assert client.get("/api/auth/session/").json()["authenticated"] is False
    assert client.get("/api/auth/me/").status_code in (401, 403)


def test_login_rejects_inactive_user(auth_db) -> None:
    client = APIClient()
    user = _create_user(is_active=False)

    response = client.post(
        "/api/auth/login/",
        {"identifier": user.mobile, "password": "StrongPass1405!"},
        format="json",
    )
    assert response.status_code == 401
    assert response.json()["code"] == "invalid_credentials"
    assert client.get("/api/auth/session/").json()["authenticated"] is False


def test_otp_login_creates_session(auth_db) -> None:
    client = APIClient()
    user = _create_user()

    code, _ = _post_otp_request(client, user.mobile, "login")
    response = client.post(
        "/api/auth/otp/login/",
        {"mobile": user.mobile, "code": code},
        format="json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["user"]["mobile"] == user.mobile
    assert client.get("/api/auth/session/").json()["authenticated"] is True


def test_registration_requires_csrf_token(auth_db) -> None:
    client = APIClient(enforce_csrf_checks=True)
    csrf_response = client.get("/api/auth/csrf/")
    token = csrf_response.cookies[settings.CSRF_COOKIE_NAME].value

    mobile = _mobile()
    blocked = client.post(
        "/api/auth/register/",
        _registration_payload(mobile, "proof.token"),
        format="json",
    )
    assert blocked.status_code == 403

    code, _ = _post_otp_request(client, mobile, "register", csrf_token=token)
    verification_token = _verify_otp(client, mobile, "register", code, csrf_token=token)
    response = client.post(
        "/api/auth/register/",
        _registration_payload(mobile, verification_token),
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 201, response.content


def _insert_owned_club(manager: User, slug: str) -> str:
    city_id = City.objects.get(slug="mashhad").id
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO neighborhoods (city_id, name, slug, display_order, is_active) "
            "VALUES (%s, %s, %s, 1, TRUE) "
            "ON CONFLICT (city_id, slug) DO UPDATE SET name = EXCLUDED.name "
            "RETURNING id",
            [city_id, "محله مالکیت", f"ownership-neighborhood-{slug}"],
        )
        neighborhood_id = cursor.fetchone()[0]

        cursor.execute(
            "INSERT INTO club_types (name, slug, display_order, is_active) "
            "VALUES (%s, %s, 1, TRUE) "
            "ON CONFLICT (slug) DO UPDATE SET name = EXCLUDED.name "
            "RETURNING id",
            ["نوع مالکیت", f"ownership-type-{slug}"],
        )
        club_type_id = cursor.fetchone()[0]

        club_id = str(uuid4())
        cursor.execute(
            "INSERT INTO clubs "
            "(id, legacy_key, slug, name, club_type_id, city_id, neighborhood_id, "
            "short_address, full_address, location_hint, short_description, description, "
            "has_price, price_min_toman, price_max_toman, price_label, phone, "
            "website_url, instagram_handle, telegram_handle, manager_user_id, "
            "submitted_by_user_id, status, rejection_reason, is_featured, display_order, "
            "views_count, search_impressions, phone_clicks, published_at, deleted_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, '', 'Short', 'Description', "
            "TRUE, 1000000, 1500000, 'Test price', '09120000000', '', '', '', %s, "
            "NULL, %s::club_status, '', FALSE, 0, 0, 0, 0, %s, NULL) "
            "RETURNING id",
            [
                club_id,
                f"legacy-{slug}",
                slug,
                "کلاب مالکیت",
                club_type_id,
                city_id,
                neighborhood_id,
                "Street 1",
                "Street 1, مشهد",
                str(manager.id),
                "published",
                timezone.now(),
            ],
        )
        return str(cursor.fetchone()[0])


def test_serializer_exposes_only_the_managers_assigned_club(auth_db) -> None:
    manager = _create_user(role=UserRole.MANAGER, email="manager-ownership@test.invalid")
    club_id = _insert_owned_club(manager, "primary")

    assert UserPublicSerializer(manager).data["managed_club_id"] == club_id

    regular = _create_user(email="regular-ownership@test.invalid")
    assert UserPublicSerializer(regular).data["managed_club_id"] is None


def test_manager_cannot_have_two_active_clubs(auth_db) -> None:
    manager = _create_user(role=UserRole.MANAGER, email="manager-two-clubs@test.invalid")
    _insert_owned_club(manager, "first")

    with pytest.raises(IntegrityError):
        _insert_owned_club(manager, "second")


def test_role_permissions_distinguish_manager_staff_and_superadmin(auth_db) -> None:
    manager = _create_user(role=UserRole.MANAGER, email="manager-rbac@test.invalid")
    sub_admin = _create_user(role=UserRole.SUB_ADMIN, email="sub-rbac@test.invalid")
    super_admin = _create_user(role=UserRole.SUPER_ADMIN, email="super-rbac@test.invalid")

    def request_for(user: User) -> SimpleNamespace:
        return SimpleNamespace(user=user)

    assert IsClubManager().has_permission(request_for(manager), None) is True
    assert IsClubManager().has_permission(request_for(sub_admin), None) is False
    assert IsStaffAdmin().has_permission(request_for(sub_admin), None) is True
    assert IsStaffAdmin().has_permission(request_for(manager), None) is False
    assert IsSuperAdmin().has_permission(request_for(super_admin), None) is True