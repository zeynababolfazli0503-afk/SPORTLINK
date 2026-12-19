"""Transactional authentication, registration, and session-revocation services."""

from __future__ import annotations

import uuid

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.accounts.models import OtpPurpose, User, UserRole
from apps.accounts.otp_service import consume_verified_otp_token
from apps.accounts.session_store import hash_session_token
from apps.core.models import City


class AuthServiceError(Exception):
    """Domain error with explicit HTTP status and error code."""

    def __init__(self, message: str, *, status_code: int = 400, code: str = "auth_error") -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


def revoke_user_sessions(
    user_id: uuid.UUID | str,
    *,
    exclude_session_key: str | None = None,
) -> int:
    """Revoke all active `user_sessions` rows for `user_id` (optionally keeping one key)."""
    now = timezone.now()
    with connection.cursor() as cursor:
        if exclude_session_key:
            keep_hash = hash_session_token(exclude_session_key)
            cursor.execute(
                """
                UPDATE user_sessions
                SET revoked_at = %s
                WHERE user_id = %s
                  AND revoked_at IS NULL
                  AND token_hash <> %s
                """,
                [now, str(user_id), keep_hash],
            )
        else:
            cursor.execute(
                """
                UPDATE user_sessions
                SET revoked_at = %s
                WHERE user_id = %s
                  AND revoked_at IS NULL
                """,
                [now, str(user_id)],
            )
        return int(cursor.rowcount or 0)


def resolve_registration_city(city_id: int | None) -> City:
    if city_id is not None:
        city = City.objects.filter(pk=city_id, is_active=True).first()
        if city is None:
            raise AuthServiceError("شهر انتخاب‌شده معتبر نیست.", status_code=400, code="invalid_city")
        return city

    default_city = (
        City.objects.filter(slug="mashhad", is_active=True).first()
        or City.objects.filter(is_active=True).order_by("id").first()
    )
    if default_city is None:
        raise AuthServiceError(
            "اطلاعات شهر پیش‌فرض در پایگاه‌داده یافت نشد.",
            status_code=500,
            code="city_unavailable",
        )
    return default_city


def register_user_with_otp(
    *,
    first_name: str,
    last_name: str,
    email: str | None,
    mobile: str,
    password: str,
    city_id: int | None,
    verification_token: str,
) -> User:
    """Atomically verify OTP proof, enforce active uniqueness, and create a new `User`."""
    normalized_email = email.strip().lower() if email else None
    if normalized_email == "":
        normalized_email = None

    with transaction.atomic():
        consume_verified_otp_token(
            verification_token=verification_token,
            mobile=mobile,
            purpose=OtpPurpose.REGISTER,
        )

        if User.objects.filter(mobile=mobile, deleted_at__isnull=True).exists():
            raise AuthServiceError(
                "کاربری با این شماره موبایل قبلاً ثبت‌نام کرده است.",
                status_code=409,
                code="mobile_already_exists",
            )

        if (
            normalized_email is not None
            and User.objects.filter(email__iexact=normalized_email, deleted_at__isnull=True).exists()
        ):
            raise AuthServiceError(
                "کاربری با این ایمیل قبلاً ثبت‌نام کرده است.",
                status_code=409,
                code="email_already_exists",
            )

        city = resolve_registration_city(city_id)

        try:
            user = User.objects.create_user(
                mobile=mobile,
                password=password,
                first_name=first_name,
                last_name=last_name,
                city_id=city.id,
                email=normalized_email,
                role=UserRole.USER,
                is_active=True,
            )
        except IntegrityError as exc:
            raise AuthServiceError(
                "امکان ثبت حساب با این مشخصات وجود ندارد (موبایل یا ایمیل تکراری است).",
                status_code=409,
                code="duplicate_account",
            ) from exc

        user.city = city
        return user


def change_user_password(
    *,
    user: User,
    current_password: str,
    new_password: str,
) -> int:
    """Verify current password, update `password_hash`, and revoke all prior sessions."""
    if not user.check_password(current_password):
        raise AuthServiceError(
            "رمز عبور فعلی نادرست است.",
            status_code=400,
            code="invalid_current_password",
        )

    if current_password == new_password:
        raise AuthServiceError(
            "رمز عبور جدید باید با رمز عبور فعلی متفاوت باشد.",
            status_code=400,
            code="same_password",
        )

    with transaction.atomic():
        locked_user = (
            User.objects.select_for_update()
            .filter(pk=user.id, deleted_at__isnull=True, is_active=True)
            .first()
        )
        if locked_user is None:
            raise AuthServiceError("حساب کاربری فعال نیست.", status_code=403, code="inactive_account")

        locked_user.set_password(new_password)
        locked_user.updated_at = timezone.now()
        locked_user.save(update_fields=["password", "updated_at"])

        revoked_count = revoke_user_sessions(locked_user.id)
        user.password = locked_user.password
        return revoked_count


def reset_user_password_with_otp(
    *,
    mobile: str,
    verification_token: str,
    new_password: str,
) -> int:
    """Consume verified reset OTP, update `password_hash`, and revoke ALL user sessions."""
    with transaction.atomic():
        consume_verified_otp_token(
            verification_token=verification_token,
            mobile=mobile,
            purpose=OtpPurpose.RESET_PASSWORD,
        )

        locked_user = (
            User.objects.select_for_update()
            .filter(mobile=mobile, deleted_at__isnull=True, is_active=True)
            .first()
        )
        if locked_user is None:
            raise AuthServiceError(
                "حساب کاربری فعال با این شماره موبایل یافت نشد.",
                status_code=400,
                code="account_not_found",
            )

        locked_user.set_password(new_password)
        locked_user.updated_at = timezone.now()
        locked_user.save(update_fields=["password", "updated_at"])

        return revoke_user_sessions(locked_user.id)
