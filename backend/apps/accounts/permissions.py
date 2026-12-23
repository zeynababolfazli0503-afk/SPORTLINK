"""Server-side RBAC permission classes and client network metadata helpers."""

from __future__ import annotations

import ipaddress

from django.conf import settings
from rest_framework.permissions import BasePermission
from rest_framework.request import Request

from apps.accounts.models import User, UserRole, has_sub_admin_permission


def get_client_user_agent(request: Request | object) -> str:
    meta = getattr(request, "META", {}) or {}
    return str(meta.get("HTTP_USER_AGENT") or "")[:512]


def get_client_ip(request: Request | object) -> str | None:
    """Extract and validate client IP suitable for PostgreSQL `INET` column."""
    meta = getattr(request, "META", {}) or {}
    candidates: list[str] = []

    # Trust X-Forwarded-For ONLY when explicitly running behind a trusted reverse proxy.
    if getattr(settings, "SECURE_PROXY_SSL_HEADER", None):
        xff = str(meta.get("HTTP_X_FORWARDED_FOR") or "").strip()
        if xff:
            candidates.append(xff.split(",")[0].strip())

    remote_addr = str(meta.get("REMOTE_ADDR") or "").strip()
    if remote_addr:
        candidates.append(remote_addr)

    for raw_ip in candidates:
        try:
            return str(ipaddress.ip_address(raw_ip))
        except ValueError:
            continue
    return None


def is_active_authenticated_user(user: object) -> bool:
    return bool(
        isinstance(user, User)
        and user.is_authenticated
        and user.is_active
        and user.deleted_at is None
    )


class IsAuthenticatedActive(BasePermission):
    """Require an authenticated, active, non-deleted user."""

    message = "برای دسترسی به این بخش باید وارد حساب کاربری خود شوید."

    def has_permission(self, request: Request, view: object) -> bool:
        return is_active_authenticated_user(request.user)


class IsStaffAdmin(BasePermission):
    """Require active `sub_admin` or `super_admin` user."""

    message = "شما مجوز دسترسی به پنل مدیریت را ندارید."

    def has_permission(self, request: Request, view: object) -> bool:
        user = request.user
        return is_active_authenticated_user(user) and user.role in {
            UserRole.SUB_ADMIN,
            UserRole.SUPER_ADMIN,
        }


class IsSuperAdmin(BasePermission):
    """Require active `super_admin` user."""

    message = "این عملیات فقط برای مدیر کل سامانه مجاز است."

    def has_permission(self, request: Request, view: object) -> bool:
        user = request.user
        return is_active_authenticated_user(user) and user.role == UserRole.SUPER_ADMIN


class IsClubManager(BasePermission):
    """Require active `manager` user."""

    message = "این بخش فقط برای مدیران باشگاه در دسترس است."

    def has_permission(self, request: Request, view: object) -> bool:
        user = request.user
        return is_active_authenticated_user(user) and user.role == UserRole.MANAGER


def make_admin_permission_class(permission_key: str) -> type[BasePermission]:
    """Build a DRF permission class enforcing `super_admin` or `sub_admin_permissions`."""

    class _AdminKeyPermission(BasePermission):
        message = "شما مجوز لازم برای انجام این عملیات مدیریتی را ندارید."

        def has_permission(self, request: Request, view: object) -> bool:
            user = request.user
            if not is_active_authenticated_user(user):
                return False
            if user.role == UserRole.SUPER_ADMIN:
                return True
            if user.role == UserRole.SUB_ADMIN:
                return has_sub_admin_permission(user.id, permission_key)
            return False

    _AdminKeyPermission.__name__ = f"HasAdminPermission_{permission_key}"
    return _AdminKeyPermission


def make_any_admin_permission_class(*permission_keys: str) -> type[BasePermission]:
    """Build a DRF permission class allowing `super_admin` or `sub_admin` with any listed key."""
    keys = tuple(dict.fromkeys(str(k).strip() for k in permission_keys if str(k).strip()))
    if not keys:
        raise ValueError("At least one admin permission key is required.")

    class _AdminAnyKeyPermission(BasePermission):
        message = "شما مجوز لازم برای انجام این عملیات مدیریتی را ندارید."

        def has_permission(self, request: Request, view: object) -> bool:
            user = request.user
            if not is_active_authenticated_user(user):
                return False
            if user.role == UserRole.SUPER_ADMIN:
                return True
            if user.role == UserRole.SUB_ADMIN:
                return any(has_sub_admin_permission(user.id, key) for key in keys)
            return False

    _AdminAnyKeyPermission.__name__ = f"HasAnyAdminPermission_{'_'.join(keys)}"
    return _AdminAnyKeyPermission

