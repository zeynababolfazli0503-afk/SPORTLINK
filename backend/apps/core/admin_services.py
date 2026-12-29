"""Database-backed Admin Panel services with server-side RBAC and audit logging.

Security invariants:
- No ``SELECT *``; explicit safe column projections (never returns ``password_hash``).
- Every SQL statement is strictly parameterized.
- Every state-changing admin action writes a record to ``admin_activity_logs``.
- Role hierarchy enforced on the server:
  * ``sub_admin`` cannot suspend or alter ``super_admin`` or other ``sub_admin`` accounts.
  * Only ``super_admin`` may view or modify ``sub_admin_permissions``.
  * Administrators cannot suspend their own active account.
- Approving management or change requests runs atomically inside ``transaction.atomic()``
  with ``FOR UPDATE`` row locking and sends real notifications to the affected user.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import json
import re
from typing import Any, Mapping
from urllib.parse import urlparse
import uuid

from django.db import IntegrityError, connection, transaction

from apps.accounts.models import AdminPermissionKey, User, UserRole, get_sub_admin_permissions
from apps.core.manager_services import (
    CHANGE_REQUEST_FIELD_LABELS,
    CHANGE_REQUEST_STATUS_LABELS,
    CLUB_STATUS_LABELS,
    PHONE_RE,
    _validate_safe_url,
)
from apps.core.user_services import (
    MANAGEMENT_STATUS_LABELS,
    REPORT_CATEGORY_LABELS,
    REPORT_STATUS_LABELS,
)
from apps.core.validators import validate_required_text

VALID_CLUB_STATUSES = frozenset({"pending", "published", "rejected", "archived"})
VALID_REPORT_STATUSES = frozenset({"submitted", "in_review", "needs_more_info", "resolved", "rejected"})
VALID_MANAGEMENT_REVIEW_STATUSES = frozenset({"approved", "needs_revision", "rejected"})
VALID_CHANGE_REVIEW_STATUSES = frozenset({"approved", "rejected"})
VALID_CONTACT_STATUSES = frozenset({"new", "in_progress", "resolved", "closed"})
VALID_ASSIGNABLE_SUB_ADMIN_PERMS = frozenset(
    {k.value for k in AdminPermissionKey if k != AdminPermissionKey.ALL}
)

SLUG_CLEAN_RE = re.compile(r"[^a-z0-9]+")


class AdminPanelError(Exception):
    """Domain error carrying HTTP status code and machine-readable code."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        code: str = "validation_error",
        field: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.field = field


def _iso_or_none(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _parse_uuid(raw: object, *, field_name: str = "id") -> str:
    try:
        return str(uuid.UUID(str(raw or "").strip()))
    except (ValueError, TypeError, AttributeError) as exc:
        raise AdminPanelError(
            "شناسه ارسال‌شده معتبر نیست.",
            status_code=400,
            code="invalid_identifier",
            field=field_name,
        ) from exc


def _parse_pagination(page_raw: object, page_size_raw: object, *, default_size: int = 25) -> tuple[int, int, int]:
    try:
        page = max(1, int(page_raw or 1))
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = max(1, min(int(page_size_raw or default_size), 100))
    except (TypeError, ValueError):
        page_size = default_size
    offset = (page - 1) * page_size
    return page, page_size, offset


def _actor_display_name(actor: User) -> str:
    full = f"{getattr(actor, 'first_name', '')} {getattr(actor, 'last_name', '')}".strip()
    return (full or str(getattr(actor, "mobile", "مدیر")))[:120]


def _actor_has_perm(actor: User, key: str) -> bool:
    if getattr(actor, "role", None) == UserRole.SUPER_ADMIN:
        return True
    if getattr(actor, "role", None) != UserRole.SUB_ADMIN:
        return False
    perms = set(actor.get_admin_permissions())
    return "all" in perms or key in perms


def log_admin_activity(
    actor: User,
    action: str,
    *,
    target_type: str = "",
    target_id: str = "",
    metadata: dict[str, Any] | None = None,
) -> None:
    """Persist an auditable record of an administrative action."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO admin_activity_logs
                (actor_user_id, actor_display_name, action, target_type, target_id, metadata)
            VALUES (%s, %s, %s, %s, %s, %s::jsonb)
            """,
            [
                str(actor.id),
                _actor_display_name(actor),
                str(action)[:500],
                str(target_type)[:60],
                str(target_id)[:200],
                json.dumps(metadata or {}, ensure_ascii=False),
            ],
        )


def _send_notification(
    *,
    recipient_user_id: str | None,
    notif_type: str,
    title: str,
    message: str,
    target_link: str,
    created_by_user_id: str,
) -> str:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO notifications
                (recipient_user_id, type, title, message, target_link, created_by_user_id)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            [
                recipient_user_id,
                notif_type,
                str(title)[:200],
                str(message),
                target_link,
                created_by_user_id,
            ],
        )
        row = cursor.fetchone()
        return str(row[0]) if row else ""


def _validate_internal_or_https_link(raw: object) -> str:
    text = str(raw or "").strip() or "/pages/notifications.html"
    if len(text) > 500:
        raise AdminPanelError("نشانی لینک بیش از حد طولانی است.", field="target_link")
    if text.startswith("/") and not text.startswith(("//", "/\\")):
        return text
    parsed = urlparse(text)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return text
    raise AdminPanelError(
        "نشانی لینک فقط می‌تواند مسیر داخلی یا آدرس معتبر http/https باشد.",
        code="invalid_link",
        field="target_link",
    )


def _make_slug(base_text: str) -> str:
    ascii_part = SLUG_CLEAN_RE.sub("-", base_text.lower()).strip("-")[:48]
    suffix = uuid.uuid4().hex[:8]
    return f"{ascii_part}-{suffix}" if ascii_part else f"club-{suffix}"


# ---------------------------------------------------------------------------
# Dashboard Summary (RBAC-filtered real counts)
# ---------------------------------------------------------------------------

def get_admin_dashboard_summary(actor: User) -> dict[str, Any]:
    with connection.cursor() as cursor:
        cursor.execute("SELECT COUNT(*) FROM users WHERE deleted_at IS NULL")
        total_users = int(cursor.fetchone()[0] or 0)

        cursor.execute(
            """
            SELECT
                COUNT(*) FILTER (WHERE status = 'published'),
                COUNT(*) FILTER (WHERE status = 'pending'),
                COALESCE(SUM(views_count), 0),
                COALESCE(SUM(search_impressions), 0),
                COALESCE(SUM(phone_clicks), 0)
            FROM clubs
            WHERE deleted_at IS NULL
            """
        )
        club_stats = cursor.fetchone()

        cursor.execute("SELECT COUNT(*) FROM club_management_requests WHERE status IN ('pending', 'needs_revision')")
        pending_mgmt_count = int(cursor.fetchone()[0] or 0)

        cursor.execute("SELECT COUNT(*) FROM club_change_requests WHERE status = 'pending'")
        pending_changes_count = int(cursor.fetchone()[0] or 0)

        cursor.execute("SELECT COUNT(*) FROM club_reports")
        total_reports_count = int(cursor.fetchone()[0] or 0)

        recent_reports: list[dict[str, Any]] = []
        if _actor_has_perm(actor, AdminPermissionKey.REPORTS):
            cursor.execute(
                """
                SELECT r.id, c.name, r.category, r.status, r.submitted_at
                FROM club_reports r
                INNER JOIN clubs c ON c.id = r.club_id
                ORDER BY r.submitted_at DESC
                LIMIT 5
                """
            )
            recent_reports = [
                {
                    "id": str(r[0]),
                    "club_name": str(r[1]),
                    "category": str(r[2]),
                    "category_label": REPORT_CATEGORY_LABELS.get(str(r[2]), str(r[2])),
                    "status": str(r[3]),
                    "status_label": REPORT_STATUS_LABELS.get(str(r[3]), str(r[3])),
                    "submitted_at": _iso_or_none(r[4]),
                }
                for r in cursor.fetchall()
            ]

    return {
        "counts": {
            "users_total": total_users,
            "clubs_published": int(club_stats[0] or 0),
            "clubs_pending": int(club_stats[1] or 0),
            "total_views": int(club_stats[2] or 0),
            "total_search_impressions": int(club_stats[3] or 0),
            "total_phone_clicks": int(club_stats[4] or 0),
            "management_requests_pending": pending_mgmt_count,
            "change_requests_pending": pending_changes_count,
            "reports_total": total_reports_count,
        },
        "recent_reports": recent_reports,
    }


# ---------------------------------------------------------------------------
# Users Management
# ---------------------------------------------------------------------------

def list_admin_users(
    *,
    search: str = "",
    role_filter: str = "",
    active_filter: str = "",
    page: object = 1,
    page_size: object = 25,
) -> dict[str, Any]:
    page_num, size, offset = _parse_pagination(page, page_size)
    clauses = ["u.deleted_at IS NULL"]
    params: list[Any] = []

    clean_q = str(search or "").strip()
    if clean_q:
        like_q = f"%{clean_q}%"
        clauses.append(
            "(u.first_name ILIKE %s OR u.last_name ILIKE %s OR u.mobile ILIKE %s OR COALESCE(u.email, '') ILIKE %s)"
        )
        params.extend([like_q, like_q, like_q, like_q])

    clean_role = str(role_filter or "").strip()
    if clean_role:
        if clean_role not in {r.value for r in UserRole}:
            raise AdminPanelError("فیلتر نقش نامعتبر است.", field="role")
        clauses.append("u.role = %s")
        params.append(clean_role)

    clean_active = str(active_filter or "").strip().lower()
    if clean_active == "true":
        clauses.append("u.is_active = TRUE")
    elif clean_active == "false":
        clauses.append("u.is_active = FALSE")

    where_sql = " AND ".join(clauses)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT COUNT(*) FROM users u WHERE {where_sql}", params)
        total = int(cursor.fetchone()[0] or 0)

        cursor.execute(
            f"""
            SELECT
                u.id,
                u.first_name,
                u.last_name,
                u.mobile,
                u.email,
                u.role,
                u.is_active,
                ci.name,
                u.created_at
            FROM users u
            INNER JOIN cities ci ON ci.id = u.city_id
            WHERE {where_sql}
            ORDER BY u.created_at DESC
            LIMIT %s OFFSET %s
            """,
            [*params, size, offset],
        )
        results = [
            {
                "id": str(r[0]),
                "first_name": str(r[1]),
                "last_name": str(r[2]),
                "full_name": f"{r[1]} {r[2]}".strip(),
                "mobile": str(r[3]),
                "email": str(r[4] or ""),
                "role": str(r[5]),
                "is_active": bool(r[6]),
                "city": str(r[7]),
                "created_at": _iso_or_none(r[8]),
            }
            for r in cursor.fetchall()
        ]

    return {
        "count": total,
        "page": page_num,
        "page_size": size,
        "results": results,
    }


def update_admin_user_status(actor: User, target_user_id: str, is_active: object) -> dict[str, Any]:
    target_uuid = _parse_uuid(target_user_id, field_name="user_id")
    if not isinstance(is_active, bool):
        raise AdminPanelError("مقدار وضعیت فعال بودن باید boolean باشد.", field="is_active")

    if target_uuid == str(actor.id) and not is_active:
        raise AdminPanelError(
            "نمی‌توانید حساب کاربری فعال خودتان را تعلیق کنید.",
            status_code=400,
            code="cannot_suspend_self",
        )

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, first_name, last_name, role, is_active
                FROM users
                WHERE id = %s AND deleted_at IS NULL
                FOR UPDATE
                """,
                [target_uuid],
            )
            row = cursor.fetchone()
            if row is None:
                raise AdminPanelError("کاربر موردنظر یافت نشد.", status_code=404, code="user_not_found")

            target_role = str(row[3])
            if target_role == UserRole.SUPER_ADMIN:
                raise AdminPanelError(
                    "تغییر وضعیت حساب مدیر کل سامانه مجاز نیست.",
                    status_code=403,
                    code="protected_super_admin",
                )
            if target_role == UserRole.SUB_ADMIN and actor.role != UserRole.SUPER_ADMIN:
                raise AdminPanelError(
                    "فقط مدیر کل سامانه مجاز به تغییر وضعیت مدیران فرعی است.",
                    status_code=403,
                    code="super_admin_required",
                )

            cursor.execute(
                "UPDATE users SET is_active = %s, updated_at = NOW() WHERE id = %s",
                [is_active, target_uuid],
            )
            if not is_active:
                cursor.execute(
                    "UPDATE user_sessions SET revoked_at = NOW() WHERE user_id = %s AND revoked_at IS NULL",
                    [target_uuid],
                )

        action_label = "فعال‌سازی حساب کاربر" if is_active else "تعلیق حساب کاربر"
        log_admin_activity(
            actor,
            f"{action_label}: {row[1]} {row[2]}",
            target_type="user",
            target_id=target_uuid,
            metadata={"is_active": is_active, "target_role": target_role},
        )

    return {
        "id": target_uuid,
        "full_name": f"{row[1]} {row[2]}".strip(),
        "role": target_role,
        "is_active": is_active,
    }


def list_sub_admins() -> list[dict[str, Any]]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, first_name, last_name, email, mobile, is_active, created_at
            FROM users
            WHERE role = 'sub_admin' AND deleted_at IS NULL
            ORDER BY created_at ASC
            """
        )
        rows = cursor.fetchall()

    results: list[dict[str, Any]] = []
    for r in rows:
        uid = str(r[0])
        results.append(
            {
                "id": uid,
                "first_name": str(r[1]),
                "last_name": str(r[2]),
                "full_name": f"{r[1]} {r[2]}".strip(),
                "email": str(r[3] or ""),
                "mobile": str(r[4]),
                "is_active": bool(r[5]),
                "permissions": get_sub_admin_permissions(uid),
                "created_at": _iso_or_none(r[6]),
            }
        )
    return results


def update_sub_admin_permissions(actor: User, target_user_id: str, permissions: object) -> dict[str, Any]:
    if actor.role != UserRole.SUPER_ADMIN:
        raise AdminPanelError(
            "فقط مدیر کل سامانه مجاز به تغییر دسترسی مدیران فرعی است.",
            status_code=403,
            code="super_admin_required",
        )
    target_uuid = _parse_uuid(target_user_id, field_name="user_id")
    if not isinstance(permissions, list):
        raise AdminPanelError("فهرست مجوزها باید آرایه باشد.", field="permissions")

    clean_perms = sorted(set(str(p).strip() for p in permissions if str(p).strip()))
    invalid = [p for p in clean_perms if p not in VALID_ASSIGNABLE_SUB_ADMIN_PERMS]
    if invalid:
        raise AdminPanelError(
            f"کلید مجوز نامعتبر است: {invalid[0]}",
            status_code=400,
            code="invalid_permission_key",
            field="permissions",
        )

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, first_name, last_name, role FROM users WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
                [target_uuid],
            )
            row = cursor.fetchone()
            if row is None:
                raise AdminPanelError("مدیر فرعی یافت نشد.", status_code=404, code="user_not_found")
            if str(row[3]) != UserRole.SUB_ADMIN:
                raise AdminPanelError(
                    "تنظیم مجوز فقط برای کاربران با نقش مدیر فرعی مجاز است.",
                    status_code=400,
                    code="target_not_sub_admin",
                )

            cursor.execute("DELETE FROM sub_admin_permissions WHERE user_id = %s", [target_uuid])
            for perm_key in clean_perms:
                cursor.execute(
                    """
                    INSERT INTO sub_admin_permissions (user_id, permission_key, granted_by_user_id)
                    VALUES (%s, %s, %s)
                    """,
                    [target_uuid, perm_key, str(actor.id)],
                )

        log_admin_activity(
            actor,
            f"به‌روزرسانی دسترسی‌های مدیر فرعی: {row[1]} {row[2]}",
            target_type="sub_admin_permissions",
            target_id=target_uuid,
            metadata={"permissions": clean_perms},
        )

    return {
        "id": target_uuid,
        "full_name": f"{row[1]} {row[2]}".strip(),
        "permissions": clean_perms,
    }


# ---------------------------------------------------------------------------
# Clubs Management & Registration Review
# ---------------------------------------------------------------------------

def list_admin_clubs(
    *,
    status_filter: str = "",
    search: str = "",
    page: object = 1,
    page_size: object = 25,
) -> dict[str, Any]:
    page_num, size, offset = _parse_pagination(page, page_size)
    clauses = ["c.deleted_at IS NULL"]
    params: list[Any] = []

    clean_status = str(status_filter or "").strip()
    if clean_status:
        if clean_status not in VALID_CLUB_STATUSES:
            raise AdminPanelError("فیلتر وضعیت باشگاه نامعتبر است.", field="status")
        clauses.append("c.status = %s")
        params.append(clean_status)

    clean_q = str(search or "").strip()
    if clean_q:
        like_q = f"%{clean_q}%"
        clauses.append("(c.name ILIKE %s OR c.short_address ILIKE %s OR n.name ILIKE %s)")
        params.extend([like_q, like_q, like_q])

    where_sql = " AND ".join(clauses)
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT COUNT(*)
            FROM clubs c
            INNER JOIN neighborhoods n ON n.city_id = c.city_id AND n.id = c.neighborhood_id
            WHERE {where_sql}
            """,
            params,
        )
        total = int(cursor.fetchone()[0] or 0)

        cursor.execute(
            f"""
            SELECT
                c.id,
                c.legacy_key,
                c.slug,
                c.name,
                ct.name,
                n.name,
                c.full_address,
                c.phone,
                c.status,
                c.rejection_reason,
                c.views_count,
                c.search_impressions,
                c.phone_clicks,
                COALESCE(NULLIF(TRIM(mu.first_name || ' ' || mu.last_name), ''), ''),
                c.updated_at,
                c.created_at
            FROM clubs c
            INNER JOIN club_types ct ON ct.id = c.club_type_id
            INNER JOIN neighborhoods n ON n.city_id = c.city_id AND n.id = c.neighborhood_id
            LEFT JOIN users mu ON mu.id = c.manager_user_id
            WHERE {where_sql}
            ORDER BY c.created_at DESC
            LIMIT %s OFFSET %s
            """,
            [*params, size, offset],
        )
        results = [
            {
                "id": str(r[0]),
                "legacy_key": str(r[1]) if r[1] else None,
                "slug": str(r[2]),
                "name": str(r[3]),
                "type_name": str(r[4]),
                "neighborhood_name": str(r[5]),
                "full_address": str(r[6] or ""),
                "phone": str(r[7] or ""),
                "status": str(r[8]),
                "status_label": CLUB_STATUS_LABELS.get(str(r[8]), str(r[8])),
                "rejection_reason": str(r[9] or ""),
                "views_count": int(r[10] or 0),
                "search_impressions": int(r[11] or 0),
                "phone_clicks": int(r[12] or 0),
                "manager_name": str(r[13] or ""),
                "updated_at": _iso_or_none(r[14]),
                "created_at": _iso_or_none(r[15]),
            }
            for r in cursor.fetchall()
        ]

    return {
        "count": total,
        "page": page_num,
        "page_size": size,
        "results": results,
    }


def create_admin_club(actor: User, data: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(data, Mapping):
        raise AdminPanelError("بدنه درخواست نامعتبر است.", code="invalid_body")

    name_res = validate_required_text(data.get("name"), "نام باشگاه", min_len=2, max_len=120)
    if not name_res.valid:
        raise AdminPanelError(name_res.message, field="name")
    addr_res = validate_required_text(data.get("full_address"), "آدرس کامل", min_len=5, max_len=300)
    if not addr_res.valid:
        raise AdminPanelError(addr_res.message, field="full_address")

    phone = str(data.get("phone") or "").strip()
    if not PHONE_RE.match(phone):
        raise AdminPanelError("شماره تماس معتبر نیست.", field="phone")

    try:
        neighborhood_id = int(data.get("neighborhood_id"))
    except (TypeError, ValueError) as exc:
        raise AdminPanelError("شناسه محله معتبر نیست.", field="neighborhood_id") from exc

    try:
        club_type_id = int(data.get("club_type_id"))
    except (TypeError, ValueError) as exc:
        raise AdminPanelError("شناسه نوع مجموعه معتبر نیست.", field="club_type_id") from exc

    short_address = str(data.get("short_address") or addr_res.normalized).strip()[:200]
    short_description = str(data.get("short_description") or "").strip()[:300]
    description = str(data.get("description") or "").strip()[:5000]
    website_url = _validate_safe_url(data.get("website_url") or "") if data.get("website_url") else ""
    target_status = str(data.get("status") or "published").strip()
    if target_status not in VALID_CLUB_STATUSES:
        raise AdminPanelError("وضعیت انتشار باشگاه نامعتبر است.", field="status")

    slug = _make_slug(name_res.normalized)

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, city_id, name FROM neighborhoods WHERE id = %s AND is_active = TRUE LIMIT 1",
                [neighborhood_id],
            )
            hood = cursor.fetchone()
            if hood is None:
                raise AdminPanelError("محله انتخاب‌شده یافت نشد.", status_code=400, field="neighborhood_id")
            city_id = int(hood[1])

            cursor.execute(
                "SELECT id, name FROM club_types WHERE id = %s AND is_active = TRUE LIMIT 1",
                [club_type_id],
            )
            ctype = cursor.fetchone()
            if ctype is None:
                raise AdminPanelError("نوع مجموعه انتخاب‌شده یافت نشد.", status_code=400, field="club_type_id")

            published_sql = "NOW()" if target_status == "published" else "NULL"
            cursor.execute(
                f"""
                INSERT INTO clubs (
                    slug, name, club_type_id, city_id, neighborhood_id,
                    short_address, full_address, short_description, description,
                    phone, website_url, submitted_by_user_id, status, published_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, {published_sql})
                RETURNING id, created_at
                """,
                [
                    slug,
                    name_res.normalized,
                    club_type_id,
                    city_id,
                    neighborhood_id,
                    short_address,
                    addr_res.normalized,
                    short_description,
                    description,
                    phone,
                    website_url,
                    str(actor.id),
                    target_status,
                ],
            )
            created = cursor.fetchone()
            club_id = str(created[0])

            cursor.execute(
                """
                INSERT INTO club_edit_history (club_id, actor_user_id, edit_type, detail)
                VALUES (%s, %s, 'instant', %s)
                """,
                [club_id, str(actor.id), "ثبت مستقیم باشگاه توسط تیم مدیریت"],
            )

        log_admin_activity(
            actor,
            f"ثبت مستقیم باشگاه «{name_res.normalized}»",
            target_type="club",
            target_id=club_id,
            metadata={"status": target_status},
        )

    return {
        "id": club_id,
        "slug": slug,
        "name": name_res.normalized,
        "type_name": str(ctype[1]),
        "neighborhood_name": str(hood[2]),
        "full_address": addr_res.normalized,
        "phone": phone,
        "status": target_status,
        "status_label": CLUB_STATUS_LABELS.get(target_status, target_status),
        "created_at": _iso_or_none(created[1]),
    }


def update_admin_club_status(
    actor: User,
    club_id: str,
    new_status: object,
    *,
    rejection_reason: str = "",
) -> dict[str, Any]:
    club_uuid = _parse_uuid(club_id, field_name="club_id")
    status_str = str(new_status or "").strip()
    if status_str not in VALID_CLUB_STATUSES:
        raise AdminPanelError("وضعیت انتخاب‌شده برای باشگاه معتبر نیست.", field="status")

    reason = str(rejection_reason or "").strip()[:1000]
    if status_str == "rejected" and len(reason) < 5:
        raise AdminPanelError("برای رد درخواست ثبت باشگاه، وارد کردن دلیل الزامی است.", field="rejection_reason")

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, name, status, submitted_by_user_id, manager_user_id,
                       full_address, phone, neighborhood_id, club_type_id
                FROM clubs
                WHERE id = %s AND deleted_at IS NULL
                FOR UPDATE
                """,
                [club_uuid],
            )
            row = cursor.fetchone()
            if row is None:
                raise AdminPanelError("باشگاه موردنظر یافت نشد.", status_code=404, code="club_not_found")

            if status_str == "published":
                missing_fields = []
                if len(str(row[1] or "").strip()) < 2:
                    missing_fields.append("نام باشگاه")
                if len(str(row[5] or "").strip()) < 5:
                    missing_fields.append("آدرس کامل")
                if not PHONE_RE.match(str(row[6] or "").strip()):
                    missing_fields.append("شماره تماس معتبر")
                if row[7] is None:
                    missing_fields.append("محله")
                if row[8] is None:
                    missing_fields.append("نوع مجموعه")
                if missing_fields:
                    raise AdminPanelError(
                        f"برای انتشار باشگاه، تکمیل این موارد الزامی است: {'، '.join(missing_fields)}",
                        status_code=400,
                        code="incomplete_club_record",
                    )
                cursor.execute(
                    """
                    UPDATE clubs
                    SET status = 'published',
                        rejection_reason = '',
                        published_at = COALESCE(published_at, NOW()),
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    [club_uuid],
                )
            else:
                cursor.execute(
                    """
                    UPDATE clubs
                    SET status = %s,
                        rejection_reason = %s,
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    [status_str, reason if status_str == "rejected" else "", club_uuid],
                )

            cursor.execute(
                """
                INSERT INTO club_edit_history (club_id, actor_user_id, edit_type, detail)
                VALUES (%s, %s, 'instant', %s)
                """,
                [club_uuid, str(actor.id), f"تغییر وضعیت باشگاه به «{CLUB_STATUS_LABELS[status_str]}»"],
            )

        notify_user = str(row[3] or row[4]) if (row[3] or row[4]) else None
        if notify_user:
            _send_notification(
                recipient_user_id=notify_user,
                notif_type="club_registration_status",
                title=f"وضعیت باشگاه «{row[1]}»: {CLUB_STATUS_LABELS[status_str]}",
                message=reason or f"وضعیت انتشار باشگاه به «{CLUB_STATUS_LABELS[status_str]}» تغییر یافت.",
                target_link=f"/pages/club-detail.html?id={club_uuid}" if status_str == "published" else "/pages/manager-dashboard.html",
                created_by_user_id=str(actor.id),
            )

        log_admin_activity(
            actor,
            f"تغییر وضعیت باشگاه «{row[1]}» به {status_str}",
            target_type="club",
            target_id=club_uuid,
            metadata={"previous_status": str(row[2]), "new_status": status_str},
        )

    return {
        "id": club_uuid,
        "name": str(row[1]),
        "status": status_str,
        "status_label": CLUB_STATUS_LABELS[status_str],
        "rejection_reason": reason if status_str == "rejected" else "",
    }


# ---------------------------------------------------------------------------
# Sports Catalog Management
# ---------------------------------------------------------------------------

def list_admin_sports(*, search: str = "", category_id: str = "") -> list[dict[str, Any]]:
    clauses = ["1 = 1"]
    params: list[Any] = []
    if category_id:
        clauses.append("s.category_id = %s")
        params.append(str(category_id).strip())
    if search:
        clauses.append("s.name ILIKE %s")
        params.append(f"%{str(search).strip()}%")

    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT
                s.id,
                s.name,
                s.category_id,
                sc.name,
                s.short_summary,
                s.description,
                s.image_url,
                s.is_active,
                COUNT(DISTINCT cs.club_id) FILTER (WHERE c.deleted_at IS NULL)
            FROM sports s
            INNER JOIN sports_categories sc ON sc.id = s.category_id
            LEFT JOIN club_sports cs ON cs.sport_id = s.id
            LEFT JOIN clubs c ON c.id = cs.club_id
            WHERE {" AND ".join(clauses)}
            GROUP BY s.id, s.name, s.category_id, sc.name, s.short_summary, s.description, s.image_url, s.is_active
            ORDER BY s.name ASC
            """,
            params,
        )
        return [
            {
                "id": str(r[0]),
                "name": str(r[1]),
                "category_id": str(r[2]),
                "category_name": str(r[3]),
                "short_summary": str(r[4] or ""),
                "description": str(r[5] or ""),
                "image_url": str(r[6] or ""),
                "is_active": bool(r[7]),
                "clubs_count": int(r[8] or 0),
            }
            for r in cursor.fetchall()
        ]


def update_admin_sport_active(actor: User, sport_id: str, is_active: object) -> dict[str, Any]:
    if not isinstance(is_active, bool):
        raise AdminPanelError("مقدار وضعیت فعال بودن باید boolean باشد.", field="is_active")
    clean_id = str(sport_id or "").strip()
    if not clean_id:
        raise AdminPanelError("شناسه رشته ورزشی الزامی است.", field="sport_id")

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, name FROM sports WHERE id = %s FOR UPDATE",
                [clean_id],
            )
            row = cursor.fetchone()
            if row is None:
                raise AdminPanelError("رشته ورزشی یافت نشد.", status_code=404, code="sport_not_found")
            cursor.execute(
                "UPDATE sports SET is_active = %s, updated_at = NOW() WHERE id = %s",
                [is_active, clean_id],
            )
        log_admin_activity(
            actor,
            f"{'فعال‌سازی' if is_active else 'غیرفعال‌سازی'} رشته ورزشی «{row[1]}»",
            target_type="sport",
            target_id=clean_id,
            metadata={"is_active": is_active},
        )
    return {"id": clean_id, "name": str(row[1]), "is_active": is_active}


# ---------------------------------------------------------------------------
# Club Management Requests Review
# ---------------------------------------------------------------------------

def list_admin_management_requests(
    *,
    status_filter: str = "",
    page: object = 1,
    page_size: object = 25,
) -> dict[str, Any]:
    page_num, size, offset = _parse_pagination(page, page_size)
    clauses = ["1 = 1"]
    params: list[Any] = []
    if status_filter:
        if status_filter not in MANAGEMENT_STATUS_LABELS:
            raise AdminPanelError("فیلتر وضعیت درخواست مدیریت نامعتبر است.", field="status")
        clauses.append("mr.status = %s")
        params.append(status_filter)

    where_sql = " AND ".join(clauses)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT COUNT(*) FROM club_management_requests mr WHERE {where_sql}", params)
        total = int(cursor.fetchone()[0] or 0)

        cursor.execute(
            f"""
            SELECT
                mr.id,
                mr.user_id,
                mr.club_id,
                mr.applicant_first_name,
                mr.applicant_last_name,
                mr.applicant_mobile,
                mr.requested_club_name,
                mr.document_file_id,
                mr.document_name,
                mr.status,
                mr.review_reason,
                COALESCE(NULLIF(TRIM(ru.first_name || ' ' || ru.last_name), ''), ''),
                mr.submitted_at,
                mr.reviewed_at
            FROM club_management_requests mr
            LEFT JOIN users ru ON ru.id = mr.reviewed_by_user_id
            WHERE {where_sql}
            ORDER BY mr.submitted_at DESC
            LIMIT %s OFFSET %s
            """,
            [*params, size, offset],
        )
        results = [
            {
                "id": str(r[0]),
                "user_id": str(r[1]),
                "club_id": str(r[2]) if r[2] else None,
                "applicant_first_name": str(r[3]),
                "applicant_last_name": str(r[4]),
                "applicant_mobile": str(r[5]),
                "requested_club_name": str(r[6]),
                "document_file_id": str(r[7]) if r[7] else None,
                "document_name": str(r[8] or ""),
                "status": str(r[9]),
                "status_label": MANAGEMENT_STATUS_LABELS.get(str(r[9]), str(r[9])),
                "review_reason": str(r[10] or ""),
                "reviewer_name": str(r[11] or ""),
                "submitted_at": _iso_or_none(r[12]),
                "reviewed_at": _iso_or_none(r[13]),
            }
            for r in cursor.fetchall()
        ]

    return {"count": total, "page": page_num, "page_size": size, "results": results}


def review_admin_management_request(
    actor: User,
    request_id: str,
    new_status: object,
    *,
    review_reason: str = "",
) -> dict[str, Any]:
    req_uuid = _parse_uuid(request_id, field_name="request_id")
    status_str = str(new_status or "").strip()
    if status_str not in VALID_MANAGEMENT_REVIEW_STATUSES:
        raise AdminPanelError("وضعیت بررسی درخواست مدیریت معتبر نیست.", field="status")

    reason = str(review_reason or "").strip()[:1000]
    if status_str in {"needs_revision", "rejected"} and len(reason) < 5:
        raise AdminPanelError(
            "برای وضعیت نیازمند اصلاح یا رد، ثبت دلیل الزامی است.",
            field="review_reason",
        )

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, user_id, club_id, requested_club_name, status
                FROM club_management_requests
                WHERE id = %s
                FOR UPDATE
                """,
                [req_uuid],
            )
            req = cursor.fetchone()
            if req is None:
                raise AdminPanelError("درخواست مدیریت یافت نشد.", status_code=404, code="management_request_not_found")

            applicant_id = str(req[1])
            club_id = str(req[2]) if req[2] else None
            club_name = str(req[3])
            prev_status = str(req[4])

            if prev_status in {"approved", "rejected"}:
                raise AdminPanelError(
                    "این درخواست قبلاً تعیین تکلیف شده است.",
                    status_code=409,
                    code="management_request_finalized",
                )

            if status_str == "approved":
                if not club_id:
                    raise AdminPanelError(
                        "این درخواست به باشگاه موجودی متصل نیست و باید ابتدا باشگاه ثبت و متصل شود.",
                        status_code=409,
                        code="club_link_required",
                    )
                cursor.execute(
                    "SELECT id, manager_user_id FROM clubs WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
                    [club_id],
                )
                club_row = cursor.fetchone()
                if club_row is None:
                    raise AdminPanelError("باشگاه مرتبط یافت نشد.", status_code=404, code="club_not_found")
                if club_row[1] is not None and str(club_row[1]) != applicant_id:
                    raise AdminPanelError(
                        "این باشگاه هم‌اکنون مدیر تأییدشده دیگری دارد.",
                        status_code=409,
                        code="club_already_managed",
                    )

                cursor.execute(
                    "SELECT id FROM clubs WHERE manager_user_id = %s AND id <> %s AND deleted_at IS NULL LIMIT 1",
                    [applicant_id, club_id],
                )
                if cursor.fetchone() is not None:
                    raise AdminPanelError(
                        "این کاربر هم‌اکنون مدیریت باشگاه دیگری را بر عهده دارد.",
                        status_code=409,
                        code="user_already_manages_club",
                    )

                cursor.execute(
                    "SELECT role, is_active FROM users WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
                    [applicant_id],
                )
                user_row = cursor.fetchone()
                if user_row is None:
                    raise AdminPanelError("کاربر متقاضی یافت نشد.", status_code=404, code="user_not_found")
                if not bool(user_row[1]):
                    raise AdminPanelError(
                        "امکان تأیید درخواست مدیریت برای حساب کاربری غیرفعال وجود ندارد.",
                        status_code=400,
                        code="user_inactive",
                    )
                if str(user_row[0]) in {UserRole.SUPER_ADMIN, UserRole.SUB_ADMIN}:
                    raise AdminPanelError(
                        "امکان انتساب مستقیم باشگاه به حساب مدیر سامانه وجود ندارد.",
                        status_code=400,
                        code="invalid_target_role",
                    )

                try:
                    cursor.execute(
                        "UPDATE clubs SET manager_user_id = %s, updated_at = NOW() WHERE id = %s",
                        [applicant_id, club_id],
                    )
                    if str(user_row[0]) == UserRole.USER:
                        cursor.execute(
                            "UPDATE users SET role = 'manager', updated_at = NOW() WHERE id = %s",
                            [applicant_id],
                        )
                except IntegrityError as exc:
                    raise AdminPanelError(
                        "تعارض در انتساب مدیر به باشگاه وجود دارد.",
                        status_code=409,
                        code="manager_assignment_conflict",
                    ) from exc

            try:
                cursor.execute(
                    """
                    UPDATE club_management_requests
                    SET status = %s,
                        review_reason = %s,
                        reviewed_by_user_id = %s,
                        reviewed_at = NOW(),
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    [status_str, reason if status_str != "approved" else "", str(actor.id), req_uuid],
                )
            except IntegrityError as exc:
                raise AdminPanelError(
                    "امکان تأیید هم‌زمان بیش از یک درخواست مدیریت برای یک باشگاه وجود ندارد.",
                    status_code=409,
                    code="management_request_conflict",
                ) from exc

        _send_notification(
            recipient_user_id=applicant_id,
            notif_type="management_request_status",
            title=f"وضعیت درخواست مدیریت «{club_name}»: {MANAGEMENT_STATUS_LABELS[status_str]}",
            message=reason or "درخواست مدیریت باشگاه شما بررسی و به‌روزرسانی شد.",
            target_link="/pages/manager-dashboard.html" if status_str == "approved" else "/pages/management-request.html",
            created_by_user_id=str(actor.id),
        )
        log_admin_activity(
            actor,
            f"بررسی درخواست مدیریت «{club_name}» ({MANAGEMENT_STATUS_LABELS[status_str]})",
            target_type="management_request",
            target_id=req_uuid,
            metadata={"status": status_str, "club_id": club_id},
        )

    return {
        "id": req_uuid,
        "status": status_str,
        "status_label": MANAGEMENT_STATUS_LABELS[status_str],
        "review_reason": reason if status_str != "approved" else "",
    }


# ---------------------------------------------------------------------------
# Club Change Requests Review
# ---------------------------------------------------------------------------

def list_admin_change_requests(
    *,
    status_filter: str = "",
    page: object = 1,
    page_size: object = 25,
) -> dict[str, Any]:
    page_num, size, offset = _parse_pagination(page, page_size)
    clauses = ["1 = 1"]
    params: list[Any] = []
    if status_filter:
        if status_filter not in CHANGE_REQUEST_STATUS_LABELS:
            raise AdminPanelError("فیلتر وضعیت درخواست تغییر نامعتبر است.", field="status")
        clauses.append("cr.status = %s")
        params.append(status_filter)

    where_sql = " AND ".join(clauses)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT COUNT(*) FROM club_change_requests cr WHERE {where_sql}", params)
        total = int(cursor.fetchone()[0] or 0)

        cursor.execute(
            f"""
            SELECT
                cr.id,
                cr.club_id,
                c.name,
                cr.field_key,
                cr.field_label,
                cr.old_value_text,
                cr.new_value_text,
                cr.proposed_payload,
                cr.status,
                cr.review_reason,
                COALESCE(NULLIF(TRIM(req_u.first_name || ' ' || req_u.last_name), ''), ''),
                cr.submitted_at,
                cr.reviewed_at
            FROM club_change_requests cr
            INNER JOIN clubs c ON c.id = cr.club_id
            LEFT JOIN users req_u ON req_u.id = cr.requested_by_user_id
            WHERE {where_sql}
            ORDER BY cr.submitted_at DESC
            LIMIT %s OFFSET %s
            """,
            [*params, size, offset],
        )
        results = [
            {
                "id": str(r[0]),
                "club_id": str(r[1]),
                "club_name": str(r[2]),
                "field_key": str(r[3]),
                "field_label": str(r[4] or CHANGE_REQUEST_FIELD_LABELS.get(str(r[3]), str(r[3]))),
                "old_value_text": str(r[5] or ""),
                "new_value_text": str(r[6] or ""),
                "proposed_payload": r[7] if isinstance(r[7], dict) else None,
                "status": str(r[8]),
                "status_label": CHANGE_REQUEST_STATUS_LABELS.get(str(r[8]), str(r[8])),
                "review_reason": str(r[9] or ""),
                "requester_name": str(r[10] or ""),
                "submitted_at": _iso_or_none(r[11]),
                "reviewed_at": _iso_or_none(r[12]),
            }
            for r in cursor.fetchall()
        ]

    return {"count": total, "page": page_num, "page_size": size, "results": results}


def review_admin_change_request(
    actor: User,
    request_id: str,
    new_status: object,
    *,
    review_reason: str = "",
) -> dict[str, Any]:
    req_uuid = _parse_uuid(request_id, field_name="request_id")
    status_str = str(new_status or "").strip()
    if status_str not in VALID_CHANGE_REVIEW_STATUSES:
        raise AdminPanelError("وضعیت بررسی درخواست تغییر معتبر نیست.", field="status")

    reason = str(review_reason or "").strip()[:1000]
    if status_str == "rejected" and len(reason) < 3:
        raise AdminPanelError("برای رد درخواست تغییر، ثبت دلیل الزامی است.", field="review_reason")

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    cr.id, cr.club_id, cr.requested_by_user_id,
                    cr.field_key, cr.field_label, cr.new_value_text,
                    cr.proposed_payload, cr.status, c.name
                FROM club_change_requests cr
                INNER JOIN clubs c ON c.id = cr.club_id
                WHERE cr.id = %s
                FOR UPDATE
                """,
                [req_uuid],
            )
            row = cursor.fetchone()
            if row is None:
                raise AdminPanelError("درخواست تغییر یافت نشد.", status_code=404, code="change_request_not_found")
            if str(row[7]) != "pending":
                raise AdminPanelError(
                    "این درخواست تغییر قبلاً بررسی شده است.",
                    status_code=409,
                    code="change_request_already_reviewed",
                )

            club_id = str(row[1])
            requester_id = str(row[2])
            field_key = str(row[3])
            field_label = str(row[4])
            new_value_text = str(row[5])
            proposed_payload = row[6] if isinstance(row[6], dict) else None
            club_name = str(row[8])

            if status_str == "approved":
                if field_key == "name":
                    name_res = validate_required_text(new_value_text, "نام باشگاه", min_len=2, max_len=120)
                    if not name_res.valid:
                        raise AdminPanelError(name_res.message, status_code=400, code="invalid_change_payload")
                    cursor.execute(
                        "SELECT id FROM clubs WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
                        [club_id],
                    )
                    if cursor.fetchone() is None:
                        raise AdminPanelError("باشگاه مرتبط یافت نشد یا حذف شده است.", status_code=404, code="club_not_found")
                    cursor.execute("UPDATE clubs SET name = %s, updated_at = NOW() WHERE id = %s", [name_res.normalized, club_id])
                elif field_key == "fullAddress":
                    addr_res = validate_required_text(new_value_text, "آدرس مجموعه", min_len=5, max_len=300)
                    if not addr_res.valid:
                        raise AdminPanelError(addr_res.message, status_code=400, code="invalid_change_payload")
                    cursor.execute(
                        "SELECT id FROM clubs WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
                        [club_id],
                    )
                    if cursor.fetchone() is None:
                        raise AdminPanelError("باشگاه مرتبط یافت نشد یا حذف شده است.", status_code=404, code="club_not_found")
                    cursor.execute("UPDATE clubs SET full_address = %s, updated_at = NOW() WHERE id = %s", [addr_res.normalized, club_id])
                elif field_key == "phone":
                    clean_phone = new_value_text.strip()
                    if not PHONE_RE.match(clean_phone):
                        raise AdminPanelError(
                            "شماره تماس ثبت‌شده در درخواست تغییر معتبر نیست.",
                            status_code=400,
                            code="invalid_change_payload",
                        )
                    cursor.execute(
                        "SELECT id FROM clubs WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
                        [club_id],
                    )
                    if cursor.fetchone() is None:
                        raise AdminPanelError("باشگاه مرتبط یافت نشد یا حذف شده است.", status_code=404, code="club_not_found")
                    cursor.execute("UPDATE clubs SET phone = %s, updated_at = NOW() WHERE id = %s", [clean_phone, club_id])
                elif field_key == "priceInfo":
                    if proposed_payload and proposed_payload.get("has_price"):
                        pmin_raw = proposed_payload.get("price_min_toman")
                        pmax_raw = proposed_payload.get("price_max_toman")
                        try:
                            if pmin_raw is None or isinstance(pmin_raw, bool):
                                raise ValueError("missing price_min_toman")
                            pmin = int(Decimal(str(pmin_raw)))
                            if pmax_raw is not None:
                                if isinstance(pmax_raw, bool):
                                    raise ValueError("invalid price_max_toman")
                                pmax = int(Decimal(str(pmax_raw)))
                            else:
                                pmax = None
                        except (InvalidOperation, ValueError, TypeError) as exc:
                            raise AdminPanelError(
                                "مقادیر تعرفه ثبت‌شده در درخواست تغییر نامعتبر است.",
                                status_code=400,
                                code="invalid_price_payload",
                            ) from exc
                        if pmin < 0 or (pmax is not None and pmax < pmin):
                            raise AdminPanelError(
                                "حداقل یا حداکثر تعرفه ثبت‌شده در درخواست تغییر معتبر نیست.",
                                status_code=400,
                                code="invalid_price_payload",
                            )
                        cursor.execute(
                            "SELECT id FROM clubs WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
                            [club_id],
                        )
                        if cursor.fetchone() is None:
                            raise AdminPanelError("باشگاه مرتبط یافت نشد یا حذف شده است.", status_code=404, code="club_not_found")
                        plabel = str(proposed_payload.get("price_label") or new_value_text)[:120]
                        cursor.execute(
                            """
                            UPDATE clubs
                            SET has_price = TRUE, price_min_toman = %s, price_max_toman = %s,
                                price_label = %s, updated_at = NOW()
                            WHERE id = %s
                            """,
                            [pmin, pmax, plabel, club_id],
                        )
                    elif proposed_payload is not None and proposed_payload.get("has_price") is False:
                        cursor.execute(
                            "SELECT id FROM clubs WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
                            [club_id],
                        )
                        if cursor.fetchone() is None:
                            raise AdminPanelError("باشگاه مرتبط یافت نشد یا حذف شده است.", status_code=404, code="club_not_found")
                        plabel = str(proposed_payload.get("price_label") or new_value_text or "استعلام قیمت")[:120]
                        cursor.execute(
                            """
                            UPDATE clubs
                            SET has_price = FALSE, price_min_toman = NULL, price_max_toman = NULL,
                                price_label = %s, updated_at = NOW()
                            WHERE id = %s
                            """,
                            [plabel, club_id],
                        )
                    else:
                        cursor.execute(
                            "SELECT id FROM clubs WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
                            [club_id],
                        )
                        if cursor.fetchone() is None:
                            raise AdminPanelError("باشگاه مرتبط یافت نشد یا حذف شده است.", status_code=404, code="club_not_found")
                        cursor.execute(
                            """
                            UPDATE clubs
                            SET price_label = %s, updated_at = NOW()
                            WHERE id = %s
                            """,
                            [new_value_text[:120], club_id],
                        )
                elif field_key == "customFacility":
                    fac_res = validate_required_text(new_value_text, "عنوان امکان سفارشی", min_len=2, max_len=100)
                    if not fac_res.valid:
                        raise AdminPanelError(fac_res.message, status_code=400, code="invalid_change_payload")
                    cursor.execute(
                        "SELECT id FROM clubs WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
                        [club_id],
                    )
                    if cursor.fetchone() is None:
                        raise AdminPanelError("باشگاه مرتبط یافت نشد یا حذف شده است.", status_code=404, code="club_not_found")
                    cursor.execute("SELECT id FROM facilities WHERE LOWER(name) = LOWER(%s) LIMIT 1", [fac_res.normalized])
                    existing_fac = cursor.fetchone()
                    if existing_fac:
                        fac_id = str(existing_fac[0])
                    else:
                        fac_id = f"custom-{uuid.uuid4().hex[:10]}"
                        cursor.execute(
                            """
                            INSERT INTO facilities (id, name, is_standard, display_order, is_active)
                            VALUES (%s, %s, FALSE, 99, TRUE)
                            """,
                            [fac_id, fac_res.normalized],
                        )
                    cursor.execute(
                        """
                        INSERT INTO club_facilities (club_id, facility_id)
                        VALUES (%s, %s)
                        ON CONFLICT (club_id, facility_id) DO NOTHING
                        """,
                        [club_id, fac_id],
                    )
                    cursor.execute("UPDATE clubs SET updated_at = NOW() WHERE id = %s", [club_id])

                cursor.execute(
                    """
                    INSERT INTO club_edit_history
                        (club_id, actor_user_id, edit_type, detail, related_change_request_id)
                    VALUES (%s, %s, 'approval_required', %s, %s)
                    """,
                    [club_id, str(actor.id), f"تأیید و اعمال تغییر «{field_label}»", req_uuid],
                )

            cursor.execute(
                """
                UPDATE club_change_requests
                SET status = %s,
                    review_reason = %s,
                    reviewed_by_user_id = %s,
                    reviewed_at = NOW(),
                    updated_at = NOW()
                WHERE id = %s
                """,
                [status_str, reason if status_str == "rejected" else "", str(actor.id), req_uuid],
            )

        _send_notification(
            recipient_user_id=requester_id,
            notif_type="system",
            title=f"نتیجه بررسی تغییر «{field_label}» ({club_name})",
            message=(
                f"درخواست تغییر «{field_label}» تأیید و روی صفحه باشگاه اعمال شد."
                if status_str == "approved"
                else f"درخواست تغییر «{field_label}» رد شد. دلیل: {reason}"
            ),
            target_link="/pages/manager-dashboard.html",
            created_by_user_id=str(actor.id),
        )
        log_admin_activity(
            actor,
            f"{'تأیید' if status_str == 'approved' else 'رد'} درخواست تغییر «{field_label}» باشگاه «{club_name}»",
            target_type="change_request",
            target_id=req_uuid,
            metadata={"club_id": club_id, "field_key": field_key, "status": status_str},
        )

    return {
        "id": req_uuid,
        "status": status_str,
        "status_label": CHANGE_REQUEST_STATUS_LABELS[status_str],
        "review_reason": reason if status_str == "rejected" else "",
    }


# ---------------------------------------------------------------------------
# Reports & Contact Messages
# ---------------------------------------------------------------------------

def list_admin_reports(
    *,
    status_filter: str = "",
    page: object = 1,
    page_size: object = 25,
) -> dict[str, Any]:
    page_num, size, offset = _parse_pagination(page, page_size)
    clauses = ["1 = 1"]
    params: list[Any] = []
    if status_filter:
        if status_filter not in VALID_REPORT_STATUSES:
            raise AdminPanelError("فیلتر وضعیت گزارش نامعتبر است.", field="status")
        clauses.append("r.status = %s")
        params.append(status_filter)

    where_sql = " AND ".join(clauses)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT COUNT(*) FROM club_reports r WHERE {where_sql}", params)
        total = int(cursor.fetchone()[0] or 0)

        cursor.execute(
            f"""
            SELECT
                r.id,
                r.club_id,
                c.name,
                r.reporter_user_id,
                COALESCE(NULLIF(TRIM(u.first_name || ' ' || u.last_name), ''), ''),
                r.category,
                r.description,
                r.evidence_file_id,
                r.evidence_name,
                r.status,
                r.admin_reply,
                r.submitted_at,
                r.reviewed_at
            FROM club_reports r
            INNER JOIN clubs c ON c.id = r.club_id
            LEFT JOIN users u ON u.id = r.reporter_user_id
            WHERE {where_sql}
            ORDER BY r.submitted_at DESC
            LIMIT %s OFFSET %s
            """,
            [*params, size, offset],
        )
        results = [
            {
                "id": str(r[0]),
                "club_id": str(r[1]),
                "club_name": str(r[2]),
                "reporter_user_id": str(r[3]),
                "reporter_name": str(r[4] or ""),
                "category": str(r[5]),
                "category_label": REPORT_CATEGORY_LABELS.get(str(r[5]), str(r[5])),
                "description": str(r[6] or ""),
                "evidence_file_id": str(r[7]) if r[7] else None,
                "evidence_name": str(r[8] or ""),
                "status": str(r[9]),
                "status_label": REPORT_STATUS_LABELS.get(str(r[9]), str(r[9])),
                "admin_reply": str(r[10] or ""),
                "submitted_at": _iso_or_none(r[11]),
                "reviewed_at": _iso_or_none(r[12]),
            }
            for r in cursor.fetchall()
        ]

    return {"count": total, "page": page_num, "page_size": size, "results": results}


def review_admin_report(
    actor: User,
    report_id: str,
    new_status: object,
    *,
    admin_reply: str = "",
) -> dict[str, Any]:
    report_uuid = _parse_uuid(report_id, field_name="report_id")
    status_str = str(new_status or "").strip()
    if status_str not in VALID_REPORT_STATUSES:
        raise AdminPanelError("وضعیت انتخاب‌شده برای گزارش معتبر نیست.", field="status")
    reply_text = str(admin_reply or "").strip()[:1000]

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT r.id, r.reporter_user_id, c.name
                FROM club_reports r
                INNER JOIN clubs c ON c.id = r.club_id
                WHERE r.id = %s
                FOR UPDATE
                """,
                [report_uuid],
            )
            row = cursor.fetchone()
            if row is None:
                raise AdminPanelError("گزارش موردنظر یافت نشد.", status_code=404, code="report_not_found")

            cursor.execute(
                """
                UPDATE club_reports
                SET status = %s,
                    admin_reply = %s,
                    reviewed_by_user_id = %s,
                    reviewed_at = NOW(),
                    updated_at = NOW()
                WHERE id = %s
                """,
                [status_str, reply_text, str(actor.id), report_uuid],
            )

        _send_notification(
            recipient_user_id=str(row[1]),
            notif_type="report_status",
            title=f"وضعیت گزارش «{row[2]}»: {REPORT_STATUS_LABELS[status_str]}",
            message=reply_text or "وضعیت گزارش شما توسط تیم پشتیبانی بررسی شد.",
            target_link="/pages/report.html",
            created_by_user_id=str(actor.id),
        )
        log_admin_activity(
            actor,
            f"رسیدگی به گزارش «{row[2]}» ({REPORT_STATUS_LABELS[status_str]})",
            target_type="report",
            target_id=report_uuid,
            metadata={"status": status_str},
        )

    return {
        "id": report_uuid,
        "status": status_str,
        "status_label": REPORT_STATUS_LABELS[status_str],
        "admin_reply": reply_text,
    }


def list_admin_contact_messages(*, status_filter: str = "", page: object = 1, page_size: object = 25) -> dict[str, Any]:
    page_num, size, offset = _parse_pagination(page, page_size)
    clauses = ["1 = 1"]
    params: list[Any] = []
    if status_filter:
        if status_filter not in VALID_CONTACT_STATUSES:
            raise AdminPanelError("فیلتر وضعیت پیام تماس نامعتبر است.", field="status")
        clauses.append("status = %s")
        params.append(status_filter)

    where_sql = " AND ".join(clauses)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT COUNT(*) FROM contact_messages WHERE {where_sql}", params)
        total = int(cursor.fetchone()[0] or 0)
        cursor.execute(
            f"""
            SELECT id, sender_name, sender_email, subject, message, status, created_at
            FROM contact_messages
            WHERE {where_sql}
            ORDER BY created_at DESC
            LIMIT %s OFFSET %s
            """,
            [*params, size, offset],
        )
        results = [
            {
                "id": str(r[0]),
                "sender_name": str(r[1]),
                "sender_email": str(r[2]),
                "subject": str(r[3]),
                "message": str(r[4]),
                "status": str(r[5]),
                "created_at": _iso_or_none(r[6]),
            }
            for r in cursor.fetchall()
        ]
    return {"count": total, "page": page_num, "page_size": size, "results": results}


def update_admin_contact_message_status(actor: User, message_id: str, new_status: object) -> dict[str, Any]:
    msg_uuid = _parse_uuid(message_id, field_name="message_id")
    status_str = str(new_status or "").strip()
    if status_str not in VALID_CONTACT_STATUSES:
        raise AdminPanelError("وضعیت پیام تماس معتبر نیست.", field="status")

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE contact_messages SET status = %s, assigned_to_user_id = %s, updated_at = NOW() WHERE id = %s RETURNING id",
                [status_str, str(actor.id), msg_uuid],
            )
            if cursor.fetchone() is None:
                raise AdminPanelError("پیام تماس یافت نشد.", status_code=404, code="contact_message_not_found")
        log_admin_activity(
            actor,
            f"تغییر وضعیت پیام تماس به {status_str}",
            target_type="contact_message",
            target_id=msg_uuid,
            metadata={"status": status_str},
        )
    return {"id": msg_uuid, "status": status_str}


# ---------------------------------------------------------------------------
# Official Broadcast Announcements
# ---------------------------------------------------------------------------

def list_admin_announcements(*, limit: int = 30) -> list[dict[str, Any]]:
    safe_limit = max(1, min(int(limit or 30), 100))
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                n.id,
                n.title,
                n.message,
                n.target_link,
                COALESCE(NULLIF(TRIM(u.first_name || ' ' || u.last_name), ''), 'سامانه'),
                n.created_at
            FROM notifications n
            LEFT JOIN users u ON u.id = n.created_by_user_id
            WHERE n.recipient_user_id IS NULL
            ORDER BY n.created_at DESC
            LIMIT %s
            """,
            [safe_limit],
        )
        return [
            {
                "id": str(r[0]),
                "title": str(r[1]),
                "message": str(r[2]),
                "target_link": str(r[3] or "/pages/notifications.html"),
                "created_by_name": str(r[4] or "سامانه"),
                "created_at": _iso_or_none(r[5]),
            }
            for r in cursor.fetchall()
        ]


def create_admin_announcement(actor: User, data: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(data, Mapping):
        raise AdminPanelError("بدنه درخواست نامعتبر است.", code="invalid_body")
    title_res = validate_required_text(data.get("title"), "عنوان اطلاعیه", min_len=3, max_len=200)
    if not title_res.valid:
        raise AdminPanelError(title_res.message, field="title")
    msg_res = validate_required_text(data.get("message"), "متن اطلاعیه", min_len=5, max_len=2000)
    if not msg_res.valid:
        raise AdminPanelError(msg_res.message, field="message")
    link = _validate_internal_or_https_link(data.get("target_link"))

    with transaction.atomic():
        notif_id = _send_notification(
            recipient_user_id=None,
            notif_type="official_announcement",
            title=title_res.normalized,
            message=msg_res.normalized,
            target_link=link,
            created_by_user_id=str(actor.id),
        )
        log_admin_activity(
            actor,
            f"ارسال اطلاعیه همگانی: {title_res.normalized}",
            target_type="announcement",
            target_id=notif_id,
        )

    return {
        "id": notif_id,
        "title": title_res.normalized,
        "message": msg_res.normalized,
        "target_link": link,
        "created_by_name": _actor_display_name(actor),
    }


# ---------------------------------------------------------------------------
# Analytics, Settings & Activity Log
# ---------------------------------------------------------------------------

def get_admin_analytics_summary() -> dict[str, Any]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                c.id,
                c.name,
                n.name,
                ct.name,
                c.status,
                c.views_count,
                c.search_impressions,
                c.phone_clicks
            FROM clubs c
            INNER JOIN neighborhoods n ON n.city_id = c.city_id AND n.id = c.neighborhood_id
            INNER JOIN club_types ct ON ct.id = c.club_type_id
            WHERE c.deleted_at IS NULL
            ORDER BY c.views_count DESC, c.name ASC
            """
        )
        clubs = [
            {
                "id": str(r[0]),
                "name": str(r[1]),
                "neighborhood": str(r[2]),
                "type": str(r[3]),
                "status": str(r[4]),
                "views_count": int(r[5] or 0),
                "search_impressions": int(r[6] or 0),
                "phone_clicks": int(r[7] or 0),
            }
            for r in cursor.fetchall()
        ]
    totals = {
        "views_count": sum(c["views_count"] for c in clubs),
        "search_impressions": sum(c["search_impressions"] for c in clubs),
        "phone_clicks": sum(c["phone_clicks"] for c in clubs),
        "clubs_count": len(clubs),
    }
    return {"totals": totals, "results": clubs}


def get_platform_settings() -> dict[str, Any]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT site_notice, allow_club_registration, session_timeout_minutes,
                   notification_sound_enabled, updated_at
            FROM platform_settings
            WHERE id = 1
            LIMIT 1
            """
        )
        row = cursor.fetchone()
    if row is None:
        return {
            "exists": False,
            "site_notice": "",
            "allow_club_registration": True,
            "session_timeout_minutes": 30,
            "notification_sound_enabled": False,
            "updated_at": None,
        }
    return {
        "exists": True,
        "site_notice": str(row[0] or ""),
        "allow_club_registration": bool(row[1]),
        "session_timeout_minutes": int(row[2] or 30),
        "notification_sound_enabled": bool(row[3]),
        "updated_at": _iso_or_none(row[4]),
    }


def update_platform_settings(actor: User, data: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(data, Mapping):
        raise AdminPanelError("بدنه درخواست نامعتبر است.", code="invalid_body")

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT site_notice, allow_club_registration, session_timeout_minutes,
                       notification_sound_enabled
                FROM platform_settings
                WHERE id = 1
                FOR UPDATE
                """
            )
            row = cursor.fetchone()
            current = {
                "site_notice": str(row[0] or "") if row else "",
                "allow_club_registration": bool(row[1]) if row else True,
                "session_timeout_minutes": int(row[2] or 30) if row else 30,
                "notification_sound_enabled": bool(row[3]) if row else False,
            }

            site_notice = str(data.get("site_notice", current["site_notice"]) or "").strip()
            if len(site_notice) > 500:
                raise AdminPanelError("متن اطلاع‌رسانی پلتفرم نباید بیش از ۵۰۰ کاراکتر باشد.", field="site_notice")

            allow_reg = data.get("allow_club_registration", current["allow_club_registration"])
            if not isinstance(allow_reg, bool):
                raise AdminPanelError("فیلد allow_club_registration باید boolean باشد.", field="allow_club_registration")

            sound_enabled = data.get("notification_sound_enabled", current["notification_sound_enabled"])
            if not isinstance(sound_enabled, bool):
                raise AdminPanelError("فیلد notification_sound_enabled باید boolean باشد.", field="notification_sound_enabled")

            raw_timeout = data.get("session_timeout_minutes", current["session_timeout_minutes"])
            if isinstance(raw_timeout, bool):
                raise AdminPanelError("مدت انقضای نشست معتبر نیست.", field="session_timeout_minutes")
            try:
                timeout_mins = int(raw_timeout)
            except (TypeError, ValueError) as exc:
                raise AdminPanelError("مدت انقضای نشست معتبر نیست.", field="session_timeout_minutes") from exc
            if timeout_mins < 5 or timeout_mins > 1440:
                raise AdminPanelError("مدت انقضای نشست باید بین ۵ تا ۱۴۴۰ دقیقه باشد.", field="session_timeout_minutes")

            cursor.execute(
                """
                INSERT INTO platform_settings (
                    id, site_notice, allow_club_registration,
                    session_timeout_minutes, notification_sound_enabled, updated_by_user_id
                )
                VALUES (1, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE
                SET
                    site_notice = EXCLUDED.site_notice,
                    allow_club_registration = EXCLUDED.allow_club_registration,
                    session_timeout_minutes = EXCLUDED.session_timeout_minutes,
                    notification_sound_enabled = EXCLUDED.notification_sound_enabled,
                    updated_by_user_id = EXCLUDED.updated_by_user_id,
                    updated_at = NOW()
                """,
                [site_notice, allow_reg, timeout_mins, sound_enabled, str(actor.id)],
            )
        log_admin_activity(
            actor,
            "به‌روزرسانی تنظیمات عمومی پلتفرم",
            target_type="platform_settings",
            target_id="1",
            metadata={
                "previous": {
                    "allow_club_registration": current["allow_club_registration"],
                    "session_timeout_minutes": current["session_timeout_minutes"],
                    "notification_sound_enabled": current["notification_sound_enabled"],
                },
                "new": {
                    "allow_club_registration": allow_reg,
                    "session_timeout_minutes": timeout_mins,
                    "notification_sound_enabled": sound_enabled,
                },
                "site_notice_changed": site_notice != current["site_notice"],
            },
        )
    return get_platform_settings()


def list_admin_activity_logs(*, search: str = "", page: object = 1, page_size: object = 30) -> dict[str, Any]:
    page_num, size, offset = _parse_pagination(page, page_size, default_size=30)
    clauses = ["1 = 1"]
    params: list[Any] = []
    if search:
        like_q = f"%{str(search).strip()}%"
        clauses.append("(actor_display_name ILIKE %s OR action ILIKE %s OR target_type ILIKE %s)")
        params.extend([like_q, like_q, like_q])

    where_sql = " AND ".join(clauses)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT COUNT(*) FROM admin_activity_logs WHERE {where_sql}", params)
        total = int(cursor.fetchone()[0] or 0)
        cursor.execute(
            f"""
            SELECT id, actor_user_id, actor_display_name, action, target_type, target_id, metadata, created_at
            FROM admin_activity_logs
            WHERE {where_sql}
            ORDER BY created_at DESC
            LIMIT %s OFFSET %s
            """,
            [*params, size, offset],
        )
        results = [
            {
                "id": str(r[0]),
                "actor_user_id": str(r[1]) if r[1] else None,
                "actor_name": str(r[2]),
                "action": str(r[3]),
                "target_type": str(r[4] or ""),
                "target_id": str(r[5] or ""),
                "metadata": r[6] if isinstance(r[6], dict) else {},
                "created_at": _iso_or_none(r[7]),
            }
            for r in cursor.fetchall()
        ]
    return {"count": total, "page": page_num, "page_size": size, "results": results}
