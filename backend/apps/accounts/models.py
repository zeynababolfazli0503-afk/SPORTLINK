"""Unmanaged Django ORM models mapping `users`, `user_sessions`, and `otp_verifications`.

Notes:
- `users` has NO `last_login` column (`last_login = None` on `User`).
- `users.mobile` uses partial unique index `uq_users_mobile_active ON users (mobile) WHERE deleted_at IS NULL`,
  so `mobile` sets `unique=False` in Django with `SILENCED_SYSTEM_CHECKS = ['auth.E003']`.
- `sub_admin_permissions` has a composite primary key `(user_id, permission_key)` and is
  queried via parameterized SQL helpers rather than a single-PK Django model.
"""

from __future__ import annotations

import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import connection, models
from django.utils import timezone

from apps.core.validators import validate_email, validate_iranian_mobile


class UserRole(models.TextChoices):
    USER = "user", "User"
    MANAGER = "manager", "Club Manager"
    SUB_ADMIN = "sub_admin", "Sub Admin"
    SUPER_ADMIN = "super_admin", "Super Admin"


class AdminPermissionKey(models.TextChoices):
    USERS = "users", "Users"
    CLUBS = "clubs", "Clubs"
    SPORTS = "sports", "Sports"
    CHANGES = "changes", "Changes"
    REPORTS = "reports", "Reports"
    ANNOUNCEMENTS = "announcements", "Announcements"
    ANALYTICS = "analytics", "Analytics"
    SETTINGS = "settings", "Settings"
    ACTIVITY_LOG = "activity_log", "Activity Log"
    ALL = "all", "All"


class OtpPurpose(models.TextChoices):
    REGISTER = "register", "Register"
    LOGIN = "login", "Login"
    RESET_PASSWORD = "reset_password", "Reset Password"
    VERIFY_MOBILE = "verify_mobile", "Verify Mobile"


def get_sub_admin_permissions(user_id: uuid.UUID | str) -> list[str]:
    """Fetch granted `admin_permission_key` values from `sub_admin_permissions`."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT permission_key FROM sub_admin_permissions WHERE user_id = %s ORDER BY permission_key",
            [str(user_id)],
        )
        return [str(row[0]) for row in cursor.fetchall()]


def has_sub_admin_permission(user_id: uuid.UUID | str, permission_key: str) -> bool:
    """Return True if sub-admin holds `permission_key` or `'all'`."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT 1
            FROM sub_admin_permissions
            WHERE user_id = %s AND permission_key IN (%s, 'all')
            LIMIT 1
            """,
            [str(user_id), permission_key],
        )
        return cursor.fetchone() is not None


class SportlinkUserManager(BaseUserManager["User"]):
    """User manager respecting soft-deletion partial unique indexes and city FK."""

    use_in_migrations = False

    def active(self) -> models.QuerySet["User"]:
        return self.get_queryset().filter(deleted_at__isnull=True, is_active=True)

    def create_user(
        self,
        mobile: str,
        password: str | None = None,
        *,
        first_name: str = "",
        last_name: str = "",
        city_id: int | None = None,
        email: str | None = None,
        role: str = UserRole.USER,
        **extra_fields: object,
    ) -> "User":
        mobile_res = validate_iranian_mobile(mobile)
        if not mobile_res.valid:
            raise ValueError(mobile_res.message)

        normalized_email: str | None = None
        if email is not None and str(email).strip():
            email_res = validate_email(email, required=True)
            if not email_res.valid:
                raise ValueError(email_res.message)
            normalized_email = email_res.normalized

        if city_id is None:
            from apps.core.models import City

            default_city = City.objects.filter(slug="mashhad").first() or City.objects.order_by("id").first()
            if default_city is None:
                raise ValueError("No city record exists in `cities` table.")
            city_id = default_city.id

        user = self.model(
            mobile=mobile_res.normalized,
            email=normalized_email,
            first_name=first_name.strip(),
            last_name=last_name.strip(),
            city_id=city_id,
            role=role,
            **extra_fields,
        )
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(
        self,
        mobile: str,
        password: str,
        *,
        first_name: str = "مدیر",
        last_name: str = "کل",
        city_id: int | None = None,
        email: str | None = None,
        **extra_fields: object,
    ) -> "User":
        if not password:
            raise ValueError("Superuser must have a password.")
        extra_fields["is_active"] = True
        return self.create_user(
            mobile=mobile,
            password=password,
            first_name=first_name,
            last_name=last_name,
            city_id=city_id,
            email=email,
            role=UserRole.SUPER_ADMIN,
            **extra_fields,
        )


class User(AbstractBaseUser):
    """Unmanaged mapping to existing `users` PostgreSQL table."""

    # Explicitly disable Django's `last_login` field because `users` has no `last_login` column.
    last_login = None

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    first_name = models.CharField(max_length=50)
    last_name = models.CharField(max_length=50)
    email = models.TextField(null=True, blank=True)
    mobile = models.CharField(max_length=11)
    password = models.TextField(db_column="password_hash")
    role = models.CharField(max_length=20, choices=UserRole.choices, default=UserRole.USER)
    city = models.ForeignKey(
        "core.City",
        on_delete=models.RESTRICT,
        db_column="city_id",
        related_name="users",
    )
    bio = models.CharField(max_length=500, default="", blank=True)
    avatar_file = models.ForeignKey(
        "core.StoredFile",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        db_column="avatar_file_id",
        related_name="avatar_users",
    )
    avatar_url = models.TextField(default="", blank=True)
    notification_sound_enabled = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)
    deleted_at = models.DateTimeField(null=True, blank=True)

    objects = SportlinkUserManager()

    USERNAME_FIELD = "mobile"
    REQUIRED_FIELDS = ["first_name", "last_name"]

    class Meta:
        managed = False
        db_table = "users"

    def __str__(self) -> str:
        return f"{self.first_name} {self.last_name} ({self.mobile})".strip()

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None

    @property
    def is_staff(self) -> bool:
        return (
            self.is_active
            and self.deleted_at is None
            and self.role in {UserRole.SUB_ADMIN, UserRole.SUPER_ADMIN}
        )

    @property
    def is_superuser(self) -> bool:
        return (
            self.is_active
            and self.deleted_at is None
            and self.role == UserRole.SUPER_ADMIN
        )

    def get_admin_permissions(self) -> list[str]:
        if not self.is_active or self.deleted_at is not None:
            return []
        if self.role == UserRole.SUPER_ADMIN:
            return [AdminPermissionKey.ALL]
        if self.role != UserRole.SUB_ADMIN:
            return []
        return get_sub_admin_permissions(self.id)

    def has_perm(self, perm: str, obj: object = None) -> bool:
        if not self.is_active or self.deleted_at is not None:
            return False
        if self.role == UserRole.SUPER_ADMIN:
            return True
        if self.role == UserRole.SUB_ADMIN:
            perm_key = perm.split(".")[-1]
            return has_sub_admin_permission(self.id, perm_key)
        return False

    def has_module_perms(self, app_label: str) -> bool:
        return self.is_staff


class UserSession(models.Model):
    """Unmanaged mapping to existing `user_sessions` PostgreSQL table."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        db_column="user_id",
        related_name="sessions",
    )
    token_hash = models.TextField(unique=True)
    user_agent = models.TextField(default="", blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    login_at = models.DateTimeField(default=timezone.now)
    last_activity_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "user_sessions"

    def __str__(self) -> str:
        return f"UserSession({self.id}, user={self.user_id})"


class OtpVerification(models.Model):
    """Unmanaged mapping to existing `otp_verifications` PostgreSQL table."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    user = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        db_column="user_id",
        related_name="otp_verifications",
    )
    mobile = models.CharField(max_length=11)
    purpose = models.CharField(max_length=32, choices=OtpPurpose.choices)
    code_hash = models.TextField()
    attempt_count = models.SmallIntegerField(default=0)
    max_attempts = models.SmallIntegerField(default=5)
    expires_at = models.DateTimeField()
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        managed = False
        db_table = "otp_verifications"

    def __str__(self) -> str:
        return f"OtpVerification({self.mobile}, {self.purpose})"
