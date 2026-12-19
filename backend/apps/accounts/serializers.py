"""DRF serializers for authentication, OTP, password management, and user state."""

from __future__ import annotations

from django.db import connection
from rest_framework import serializers

from apps.accounts.models import OtpPurpose, User, UserRole
from apps.core.validators import (
    evaluate_password_strength,
    validate_email,
    validate_identifier,
    validate_iranian_mobile,
    validate_otp_code,
    validate_required_text,
)


class UserPublicSerializer(serializers.Serializer):
    """Safe representation of `User` (never exposes `password_hash` or `deleted_at`)."""

    def to_representation(self, instance: User) -> dict[str, object]:
        city_obj = getattr(instance, "city", None)
        city_payload = (
            {
                "id": city_obj.id,
                "name": city_obj.name,
                "slug": city_obj.slug,
            }
            if city_obj is not None
            else {"id": instance.city_id, "name": "", "slug": ""}
        )

        managed_club_id: str | None = None
        if instance.role == UserRole.MANAGER:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id
                    FROM clubs
                    WHERE manager_user_id = %s AND deleted_at IS NULL
                    ORDER BY created_at ASC
                    LIMIT 1
                    """,
                    [str(instance.id)],
                )
                row = cursor.fetchone()
                if row:
                    managed_club_id = str(row[0])

        permissions: list[str] = []
        if instance.role in {UserRole.SUB_ADMIN, UserRole.SUPER_ADMIN}:
            permissions = instance.get_admin_permissions()

        return {
            "id": str(instance.id),
            "first_name": instance.first_name,
            "last_name": instance.last_name,
            "full_name": instance.full_name,
            "email": instance.email,
            "mobile": instance.mobile,
            "role": instance.role,
            "city": city_payload,
            "bio": instance.bio,
            "avatar_url": instance.avatar_url,
            "notification_sound_enabled": instance.notification_sound_enabled,
            "is_active": instance.is_active,
            "is_staff": instance.is_staff,
            "is_superuser": instance.is_superuser,
            "admin_permissions": permissions,
            "managed_club_id": managed_club_id,
            "created_at": instance.created_at.isoformat() if instance.created_at else None,
        }


class LoginSerializer(serializers.Serializer):
    identifier = serializers.CharField(allow_blank=False, trim_whitespace=True)
    password = serializers.CharField(allow_blank=False, trim_whitespace=False, write_only=True)

    def validate_identifier(self, value: str) -> str:
        res = validate_identifier(value)
        if not res.valid:
            raise serializers.ValidationError(res.message)
        return res.normalized


class OtpRequestSerializer(serializers.Serializer):
    mobile = serializers.CharField(allow_blank=False, trim_whitespace=True)
    purpose = serializers.ChoiceField(choices=OtpPurpose.values)

    def validate_mobile(self, value: str) -> str:
        res = validate_iranian_mobile(value)
        if not res.valid:
            raise serializers.ValidationError(res.message)
        return res.normalized


class OtpVerifySerializer(serializers.Serializer):
    mobile = serializers.CharField(allow_blank=False, trim_whitespace=True)
    purpose = serializers.ChoiceField(choices=OtpPurpose.values)
    code = serializers.CharField(allow_blank=False, trim_whitespace=True)

    def validate_mobile(self, value: str) -> str:
        res = validate_iranian_mobile(value)
        if not res.valid:
            raise serializers.ValidationError(res.message)
        return res.normalized

    def validate_code(self, value: str) -> str:
        res = validate_otp_code(value)
        if not res.valid:
            raise serializers.ValidationError(res.message)
        return res.normalized


class OtpLoginSerializer(serializers.Serializer):
    mobile = serializers.CharField(allow_blank=False, trim_whitespace=True)
    code = serializers.CharField(allow_blank=False, trim_whitespace=True)

    def validate_mobile(self, value: str) -> str:
        res = validate_iranian_mobile(value)
        if not res.valid:
            raise serializers.ValidationError(res.message)
        return res.normalized

    def validate_code(self, value: str) -> str:
        res = validate_otp_code(value)
        if not res.valid:
            raise serializers.ValidationError(res.message)
        return res.normalized


class RegisterSerializer(serializers.Serializer):
    first_name = serializers.CharField(allow_blank=False, trim_whitespace=True)
    last_name = serializers.CharField(allow_blank=False, trim_whitespace=True)
    email = serializers.CharField(required=False, allow_blank=True, allow_null=True, default="")
    mobile = serializers.CharField(allow_blank=False, trim_whitespace=True)
    password = serializers.CharField(allow_blank=False, trim_whitespace=False, write_only=True)
    accept_terms = serializers.BooleanField()
    city_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    verification_token = serializers.CharField(allow_blank=False, trim_whitespace=True)

    def validate_first_name(self, value: str) -> str:
        res = validate_required_text(value, "نام", min_len=2, max_len=50)
        if not res.valid:
            raise serializers.ValidationError(res.message)
        return res.normalized

    def validate_last_name(self, value: str) -> str:
        res = validate_required_text(value, "نام خانوادگی", min_len=2, max_len=50)
        if not res.valid:
            raise serializers.ValidationError(res.message)
        return res.normalized

    def validate_email(self, value: str | None) -> str | None:
        raw = "" if value is None else value
        res = validate_email(raw, required=False)
        if not res.valid:
            raise serializers.ValidationError(res.message)
        return res.normalized or None

    def validate_mobile(self, value: str) -> str:
        res = validate_iranian_mobile(value)
        if not res.valid:
            raise serializers.ValidationError(res.message)
        return res.normalized

    def validate_password(self, value: str) -> str:
        res = evaluate_password_strength(value)
        if not res.valid:
            raise serializers.ValidationError(res.message)
        return value

    def validate_accept_terms(self, value: bool) -> bool:
        if not value:
            raise serializers.ValidationError("پذیرش قوانین و سیاست حفظ حریم خصوصی الزامی است.")
        return value


class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(allow_blank=False, trim_whitespace=False, write_only=True)
    new_password = serializers.CharField(allow_blank=False, trim_whitespace=False, write_only=True)

    def validate_new_password(self, value: str) -> str:
        res = evaluate_password_strength(value)
        if not res.valid:
            raise serializers.ValidationError(res.message)
        return value


class PasswordResetSerializer(serializers.Serializer):
    mobile = serializers.CharField(allow_blank=False, trim_whitespace=True)
    verification_token = serializers.CharField(allow_blank=False, trim_whitespace=True)
    new_password = serializers.CharField(allow_blank=False, trim_whitespace=False, write_only=True)

    def validate_mobile(self, value: str) -> str:
        res = validate_iranian_mobile(value)
        if not res.valid:
            raise serializers.ValidationError(res.message)
        return res.normalized

    def validate_new_password(self, value: str) -> str:
        res = evaluate_password_strength(value)
        if not res.valid:
            raise serializers.ValidationError(res.message)
        return value
