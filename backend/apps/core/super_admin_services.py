"""Super Admin database services (`/api/panel/super/*`).

Security and integrity invariants:
- No schema or migration changes; targets the exact PostgreSQL schema in `db/migrations/001..004`.
- No ``SELECT *``; explicit column projections (never returns ``password_hash``, ``token_hash``, or OTP codes).
- Every SQL statement is strictly parameterized (dynamic clauses only use static allowlisted SQL fragments).
- Every state-changing operation runs inside ``transaction.atomic()`` with ``FOR UPDATE`` where applicable
  and records an audit entry in ``admin_activity_logs`` with previous/new values.
- All views calling these services enforce ``IsSuperAdmin`` + ``@csrf_enforced`` + rate limiting.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re
from typing import Any, Mapping
import uuid

from django.db import IntegrityError, connection, transaction

from apps.accounts.models import User, UserRole
from apps.core.admin_services import (
    AdminPanelError,
    VALID_CLUB_STATUSES,
    _iso_or_none,
    _parse_pagination,
    _parse_uuid,
    _send_notification,
    log_admin_activity,
)
from apps.core.manager_services import CLUB_STATUS_LABELS, PHONE_RE, _validate_safe_url
from apps.core.user_services import MANAGEMENT_STATUS_LABELS
from apps.core.validators import validate_required_text

SLUG_SAFE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
ID_SAFE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,62}$")

ALLOWED_CLUB_SORTS: dict[str, str] = {
    "newest": "c.created_at DESC",
    "oldest": "c.created_at ASC",
    "name": "c.name ASC",
    "views": "c.views_count DESC, c.name ASC",
    "price_asc": "c.price_min_toman ASC NULLS LAST, c.name ASC",
    "price_desc": "c.price_min_toman DESC NULLS LAST, c.name ASC",
}

ROLE_LABELS: dict[str, str] = {
    "user": "کاربر عادی",
    "manager": "مدیر باشگاه",
    "sub_admin": "مدیر فرعی",
    "super_admin": "مدیر کل",
}


def _clean_slug_or_id(raw: object, *, field: str, pattern: re.Pattern[str], label: str) -> str:
    value = str(raw or "").strip().lower()
    if not pattern.match(value):
        raise AdminPanelError(
            f"شناسه یا نامک «{label}» باید شامل حروف کوچک انگلیسی، عدد یا خط تیره باشد.",
            status_code=400,
            code="invalid_slug",
            field=field,
        )
    return value


def _parse_optional_price(raw: object, *, field: str) -> int | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool):
        raise AdminPanelError("مقدار تعرفه نامعتبر است.", field=field)
    try:
        value = int(Decimal(str(raw)))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise AdminPanelError("مقدار تعرفه باید عدد معتبر باشد.", field=field) from exc
    if value < 0:
        raise AdminPanelError("مقدار تعرفه نمی‌تواند منفی باشد.", field=field)
    return value


def _parse_optional_date(raw: object, *, field: str) -> str | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise AdminPanelError("فرمت تاریخ نامعتبر است (YYYY-MM-DD).", field=field) from exc


def _check_club_completeness(
    *,
    name: str,
    full_address: str,
    phone: str,
    neighborhood_id: int | None,
    club_type_id: int | None,
    sports_count: int = 0,
    images_count: int = 0,
) -> dict[str, Any]:
    checks = {
        "name": len((name or "").strip()) >= 2,
        "full_address": len((full_address or "").strip()) >= 5,
        "phone": bool(PHONE_RE.match((phone or "").strip())),
        "neighborhood": neighborhood_id is not None,
        "club_type": club_type_id is not None,
        "has_sports": sports_count > 0,
        "has_images": images_count > 0,
    }
    required_ok = (
        checks["name"]
        and checks["full_address"]
        and checks["phone"]
        and checks["neighborhood"]
        and checks["club_type"]
    )
    filled = sum(1 for v in checks.values() if v)
    return {
        "checks": checks,
        "required_complete": required_ok,
        "filled_count": filled,
        "total_count": len(checks),
    }


def _get_default_mashhad_city_id(cursor: Any) -> int:
    cursor.execute("SELECT id FROM cities WHERE slug = 'mashhad' LIMIT 1")
    row = cursor.fetchone()
    if row is not None:
        return int(row[0])
    cursor.execute("SELECT id FROM cities WHERE is_active = TRUE ORDER BY id ASC LIMIT 1")
    fallback = cursor.fetchone()
    if fallback is None:
        raise AdminPanelError("هیچ شهر فعالی در سامانه ثبت نشده است.", status_code=400, code="city_not_found")
    return int(fallback[0])


# ---------------------------------------------------------------------------
# Super Admin Overview & Real Analytics
# ---------------------------------------------------------------------------

def get_super_admin_overview() -> dict[str, Any]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                COUNT(*),
                COUNT(*) FILTER (WHERE is_active = TRUE),
                COUNT(*) FILTER (WHERE role = 'manager' AND is_active = TRUE)
            FROM users
            WHERE deleted_at IS NULL
            """
        )
        u_row = cursor.fetchone()

        cursor.execute(
            """
            SELECT
                COUNT(*),
                COUNT(*) FILTER (WHERE status = 'published'),
                COUNT(*) FILTER (WHERE status = 'pending'),
                COUNT(*) FILTER (WHERE status = 'rejected'),
                COUNT(*) FILTER (WHERE status = 'archived'),
                COALESCE(SUM(views_count), 0),
                COALESCE(SUM(search_impressions), 0),
                COALESCE(SUM(phone_clicks), 0)
            FROM clubs
            WHERE deleted_at IS NULL
            """
        )
        c_row = cursor.fetchone()

        cursor.execute("SELECT COUNT(*) FROM sports_categories WHERE is_active = TRUE")
        categories_count = int(cursor.fetchone()[0] or 0)

        cursor.execute("SELECT COUNT(*) FROM sports WHERE is_active = TRUE")
        sports_count = int(cursor.fetchone()[0] or 0)

        cursor.execute("SELECT COUNT(*) FROM neighborhoods WHERE is_active = TRUE")
        neighborhoods_count = int(cursor.fetchone()[0] or 0)

        cursor.execute("SELECT COUNT(*) FROM facilities WHERE is_active = TRUE")
        facilities_count = int(cursor.fetchone()[0] or 0)

        cursor.execute("SELECT COUNT(*) FROM club_management_requests WHERE status IN ('pending', 'needs_revision')")
        pending_mgmt = int(cursor.fetchone()[0] or 0)

        cursor.execute("SELECT COUNT(*) FROM club_change_requests WHERE status = 'pending'")
        pending_changes = int(cursor.fetchone()[0] or 0)

        cursor.execute("SELECT COUNT(*) FROM club_reports WHERE status IN ('submitted', 'in_review', 'needs_more_info')")
        open_reports = int(cursor.fetchone()[0] or 0)

        cursor.execute("SELECT COUNT(*) FROM contact_messages WHERE status IN ('new', 'in_progress')")
        open_contacts = int(cursor.fetchone()[0] or 0)

        # Real trend: user registrations (last 30 days)
        cursor.execute(
            """
            SELECT
                TO_CHAR(DATE_TRUNC('day', created_at AT TIME ZONE 'Asia/Tehran'), 'YYYY-MM-DD') AS bucket,
                COUNT(*)
            FROM users
            WHERE deleted_at IS NULL
              AND created_at >= NOW() - INTERVAL '30 days'
            GROUP BY bucket
            ORDER BY bucket ASC
            """
        )
        user_trend = [{"date": str(r[0]), "count": int(r[1] or 0)} for r in cursor.fetchall()]

        # Real trend: club registrations (last 180 days, monthly)
        cursor.execute(
            """
            SELECT
                TO_CHAR(DATE_TRUNC('month', created_at AT TIME ZONE 'Asia/Tehran'), 'YYYY-MM') AS bucket,
                COUNT(*)
            FROM clubs
            WHERE deleted_at IS NULL
              AND created_at >= NOW() - INTERVAL '180 days'
            GROUP BY bucket
            ORDER BY bucket ASC
            """
        )
        club_trend = [{"date": str(r[0]), "count": int(r[1] or 0)} for r in cursor.fetchall()]

        # Real distribution: clubs by status
        club_status_dist = [
            {"key": "published", "label": CLUB_STATUS_LABELS["published"], "count": int(c_row[1] or 0)},
            {"key": "pending", "label": CLUB_STATUS_LABELS["pending"], "count": int(c_row[2] or 0)},
            {"key": "rejected", "label": CLUB_STATUS_LABELS["rejected"], "count": int(c_row[3] or 0)},
            {"key": "archived", "label": CLUB_STATUS_LABELS["archived"], "count": int(c_row[4] or 0)},
        ]

        # Real distribution: clubs by sport (top 10)
        cursor.execute(
            """
            SELECT s.id, s.name, COUNT(DISTINCT cs.club_id) AS cnt
            FROM sports s
            INNER JOIN club_sports cs ON cs.sport_id = s.id
            INNER JOIN clubs c ON c.id = cs.club_id AND c.deleted_at IS NULL
            GROUP BY s.id, s.name
            ORDER BY cnt DESC, s.name ASC
            LIMIT 10
            """
        )
        clubs_by_sport = [{"id": str(r[0]), "label": str(r[1]), "count": int(r[2] or 0)} for r in cursor.fetchall()]

        # Real distribution: clubs by neighborhood (top 10)
        cursor.execute(
            """
            SELECT n.id, n.name, COUNT(c.id) AS cnt
            FROM neighborhoods n
            INNER JOIN clubs c ON c.city_id = n.city_id AND c.neighborhood_id = n.id AND c.deleted_at IS NULL
            GROUP BY n.id, n.name
            ORDER BY cnt DESC, n.name ASC
            LIMIT 10
            """
        )
        clubs_by_neighborhood = [{"id": int(r[0]), "label": str(r[1]), "count": int(r[2] or 0)} for r in cursor.fetchall()]

        # Real platform activity trend from club_daily_metrics (last 30 days)
        cursor.execute(
            """
            SELECT
                TO_CHAR(metric_date, 'YYYY-MM-DD') AS d,
                COALESCE(SUM(views_count), 0),
                COALESCE(SUM(search_impressions), 0),
                COALESCE(SUM(phone_clicks), 0)
            FROM club_daily_metrics
            WHERE metric_date >= (CURRENT_DATE - INTERVAL '30 days')
            GROUP BY d
            ORDER BY d ASC
            """
        )
        activity_trend = [
            {
                "date": str(r[0]),
                "views": int(r[1] or 0),
                "impressions": int(r[2] or 0),
                "phone_clicks": int(r[3] or 0),
            }
            for r in cursor.fetchall()
        ]

        # Recent users
        cursor.execute(
            """
            SELECT id, first_name, last_name, mobile, role, is_active, created_at
            FROM users
            WHERE deleted_at IS NULL
            ORDER BY created_at DESC
            LIMIT 6
            """
        )
        recent_users = [
            {
                "id": str(r[0]),
                "full_name": f"{r[1]} {r[2]}".strip(),
                "mobile": str(r[3]),
                "role": str(r[4]),
                "role_label": ROLE_LABELS.get(str(r[4]), str(r[4])),
                "is_active": bool(r[5]),
                "created_at": _iso_or_none(r[6]),
            }
            for r in cursor.fetchall()
        ]

        # Recent pending club applications
        cursor.execute(
            """
            SELECT c.id, c.name, n.name, ct.name, c.created_at
            FROM clubs c
            INNER JOIN neighborhoods n ON n.city_id = c.city_id AND n.id = c.neighborhood_id
            INNER JOIN club_types ct ON ct.id = c.club_type_id
            WHERE c.deleted_at IS NULL AND c.status = 'pending'
            ORDER BY c.created_at DESC
            LIMIT 5
            """
        )
        recent_pending = [
            {
                "id": str(r[0]),
                "name": str(r[1]),
                "neighborhood": str(r[2]),
                "type_name": str(r[3]),
                "created_at": _iso_or_none(r[4]),
            }
            for r in cursor.fetchall()
        ]

        # Recently published clubs
        cursor.execute(
            """
            SELECT c.id, c.name, n.name, COALESCE(c.published_at, c.updated_at)
            FROM clubs c
            INNER JOIN neighborhoods n ON n.city_id = c.city_id AND n.id = c.neighborhood_id
            WHERE c.deleted_at IS NULL AND c.status = 'published'
            ORDER BY COALESCE(c.published_at, c.updated_at) DESC
            LIMIT 5
            """
        )
        recent_approved = [
            {
                "id": str(r[0]),
                "name": str(r[1]),
                "neighborhood": str(r[2]),
                "published_at": _iso_or_none(r[3]),
            }
            for r in cursor.fetchall()
        ]

        # Recently rejected clubs
        cursor.execute(
            """
            SELECT c.id, c.name, c.rejection_reason, c.updated_at
            FROM clubs c
            WHERE c.deleted_at IS NULL AND c.status = 'rejected'
            ORDER BY c.updated_at DESC
            LIMIT 5
            """
        )
        recent_rejected = [
            {
                "id": str(r[0]),
                "name": str(r[1]),
                "rejection_reason": str(r[2] or ""),
                "updated_at": _iso_or_none(r[3]),
            }
            for r in cursor.fetchall()
        ]

        # Recent admin actions
        cursor.execute(
            """
            SELECT id, actor_display_name, action, target_type, target_id, created_at
            FROM admin_activity_logs
            ORDER BY created_at DESC
            LIMIT 8
            """
        )
        recent_actions = [
            {
                "id": str(r[0]),
                "actor_name": str(r[1]),
                "action": str(r[2]),
                "target_type": str(r[3] or ""),
                "target_id": str(r[4] or ""),
                "created_at": _iso_or_none(r[5]),
            }
            for r in cursor.fetchall()
        ]

    return {
        "counts": {
            "users_total": int(u_row[0] or 0),
            "users_active": int(u_row[1] or 0),
            "managers_active": int(u_row[2] or 0),
            "clubs_total": int(c_row[0] or 0),
            "clubs_published": int(c_row[1] or 0),
            "clubs_pending": int(c_row[2] or 0),
            "clubs_rejected": int(c_row[3] or 0),
            "clubs_archived": int(c_row[4] or 0),
            "total_views": int(c_row[5] or 0),
            "total_search_impressions": int(c_row[6] or 0),
            "total_phone_clicks": int(c_row[7] or 0),
            "sports_categories_count": categories_count,
            "sports_count": sports_count,
            "neighborhoods_count": neighborhoods_count,
            "facilities_count": facilities_count,
            "management_requests_pending": pending_mgmt,
            "change_requests_pending": pending_changes,
            "reports_open": open_reports,
            "contact_messages_open": open_contacts,
        },
        "charts": {
            "user_registration_trend": user_trend,
            "club_registration_trend": club_trend,
            "club_status_distribution": club_status_dist,
            "clubs_by_sport": clubs_by_sport,
            "clubs_by_neighborhood": clubs_by_neighborhood,
            "platform_activity_trend": activity_trend,
        },
        "recent": {
            "users": recent_users,
            "pending_clubs": recent_pending,
            "approved_clubs": recent_approved,
            "rejected_clubs": recent_rejected,
            "admin_actions": recent_actions,
        },
    }


# ---------------------------------------------------------------------------
# Enhanced Club Directory, Detail & Edit
# ---------------------------------------------------------------------------

def list_super_admin_clubs(
    *,
    search: str = "",
    status_filter: str = "",
    sport_id: str = "",
    neighborhood_id: str = "",
    club_type_id: str = "",
    price_min: str = "",
    price_max: str = "",
    has_price: str = "",
    sort_by: str = "newest",
    page: object = 1,
    page_size: object = 20,
) -> dict[str, Any]:
    page_num, size, offset = _parse_pagination(page, page_size, default_size=20)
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
        clauses.append("(c.name ILIKE %s OR c.short_address ILIKE %s OR c.full_address ILIKE %s OR n.name ILIKE %s OR c.phone ILIKE %s)")
        params.extend([like_q, like_q, like_q, like_q, like_q])

    clean_sport = str(sport_id or "").strip()
    if clean_sport:
        clauses.append(
            "EXISTS (SELECT 1 FROM club_sports cs_f WHERE cs_f.club_id = c.id AND cs_f.sport_id = %s)"
        )
        params.append(clean_sport)

    if str(neighborhood_id or "").strip():
        try:
            nid = int(neighborhood_id)
        except (TypeError, ValueError) as exc:
            raise AdminPanelError("شناسه محله نامعتبر است.", field="neighborhood_id") from exc
        clauses.append("c.neighborhood_id = %s")
        params.append(nid)

    if str(club_type_id or "").strip():
        try:
            ctid = int(club_type_id)
        except (TypeError, ValueError) as exc:
            raise AdminPanelError("شناسه نوع مجموعه نامعتبر است.", field="club_type_id") from exc
        clauses.append("c.club_type_id = %s")
        params.append(ctid)

    clean_has_price = str(has_price or "").strip().lower()
    if clean_has_price == "true":
        clauses.append("c.has_price = TRUE")
    elif clean_has_price == "false":
        clauses.append("c.has_price = FALSE")

    pmin = _parse_optional_price(price_min, field="price_min")
    if pmin is not None:
        clauses.append("c.has_price = TRUE AND COALESCE(c.price_max_toman, c.price_min_toman) >= %s")
        params.append(pmin)

    pmax = _parse_optional_price(price_max, field="price_max")
    if pmax is not None:
        clauses.append("c.has_price = TRUE AND c.price_min_toman <= %s")
        params.append(pmax)

    order_sql = ALLOWED_CLUB_SORTS.get(str(sort_by or "newest").strip(), ALLOWED_CLUB_SORTS["newest"])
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
                c.id, c.legacy_key, c.slug, c.name,
                c.club_type_id, ct.name,
                c.neighborhood_id, n.name,
                c.full_address, c.phone, c.status, c.rejection_reason,
                c.has_price, c.price_min_toman, c.price_max_toman, c.price_label,
                c.is_featured, c.display_order,
                c.views_count, c.search_impressions, c.phone_clicks,
                c.manager_user_id,
                COALESCE(NULLIF(TRIM(mu.first_name || ' ' || mu.last_name), ''), ''),
                (SELECT COUNT(*) FROM club_sports cs WHERE cs.club_id = c.id),
                (SELECT COUNT(*) FROM club_images ci WHERE ci.club_id = c.id),
                c.published_at, c.updated_at, c.created_at
            FROM clubs c
            INNER JOIN club_types ct ON ct.id = c.club_type_id
            INNER JOIN neighborhoods n ON n.city_id = c.city_id AND n.id = c.neighborhood_id
            LEFT JOIN users mu ON mu.id = c.manager_user_id
            WHERE {where_sql}
            ORDER BY {order_sql}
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
                "club_type_id": int(r[4]),
                "type_name": str(r[5]),
                "neighborhood_id": int(r[6]),
                "neighborhood_name": str(r[7]),
                "full_address": str(r[8] or ""),
                "phone": str(r[9] or ""),
                "status": str(r[10]),
                "status_label": CLUB_STATUS_LABELS.get(str(r[10]), str(r[10])),
                "rejection_reason": str(r[11] or ""),
                "has_price": bool(r[12]),
                "price_min_toman": int(r[13]) if r[13] is not None else None,
                "price_max_toman": int(r[14]) if r[14] is not None else None,
                "price_label": str(r[15] or "استعلام قیمت"),
                "is_featured": bool(r[16]),
                "display_order": int(r[17] or 0),
                "views_count": int(r[18] or 0),
                "search_impressions": int(r[19] or 0),
                "phone_clicks": int(r[20] or 0),
                "manager_user_id": str(r[21]) if r[21] else None,
                "manager_name": str(r[22] or ""),
                "sports_count": int(r[23] or 0),
                "images_count": int(r[24] or 0),
                "completeness": _check_club_completeness(
                    name=str(r[3]),
                    full_address=str(r[8] or ""),
                    phone=str(r[9] or ""),
                    neighborhood_id=int(r[6]) if r[6] is not None else None,
                    club_type_id=int(r[4]) if r[4] is not None else None,
                    sports_count=int(r[23] or 0),
                    images_count=int(r[24] or 0),
                ),
                "published_at": _iso_or_none(r[25]),
                "updated_at": _iso_or_none(r[26]),
                "created_at": _iso_or_none(r[27]),
            }
            for r in cursor.fetchall()
        ]

    return {"count": total, "page": page_num, "page_size": size, "results": results}


def get_super_admin_club_detail(club_id: str) -> dict[str, Any]:
    club_uuid = _parse_uuid(club_id, field_name="club_id")
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                c.id, c.legacy_key, c.slug, c.name,
                c.club_type_id, ct.name,
                c.city_id, c.neighborhood_id, n.name,
                c.short_address, c.full_address, c.location_hint,
                c.short_description, c.description,
                c.has_price, c.price_min_toman, c.price_max_toman, c.price_label,
                c.phone, c.website_url, c.instagram_handle, c.telegram_handle,
                c.status, c.rejection_reason, c.is_featured, c.display_order,
                c.views_count, c.search_impressions, c.phone_clicks,
                c.manager_user_id,
                COALESCE(NULLIF(TRIM(mu.first_name || ' ' || mu.last_name), ''), ''),
                COALESCE(mu.mobile, ''),
                c.submitted_by_user_id,
                COALESCE(NULLIF(TRIM(su.first_name || ' ' || su.last_name), ''), ''),
                c.published_at, c.updated_at, c.created_at
            FROM clubs c
            INNER JOIN club_types ct ON ct.id = c.club_type_id
            INNER JOIN neighborhoods n ON n.city_id = c.city_id AND n.id = c.neighborhood_id
            LEFT JOIN users mu ON mu.id = c.manager_user_id
            LEFT JOIN users su ON su.id = c.submitted_by_user_id
            WHERE c.id = %s AND c.deleted_at IS NULL
            LIMIT 1
            """,
            [club_uuid],
        )
        r = cursor.fetchone()
        if r is None:
            raise AdminPanelError("باشگاه موردنظر یافت نشد.", status_code=404, code="club_not_found")

        cursor.execute(
            """
            SELECT s.id, s.name
            FROM club_sports cs
            INNER JOIN sports s ON s.id = cs.sport_id
            WHERE cs.club_id = %s
            ORDER BY s.name ASC
            """,
            [club_uuid],
        )
        sports = [{"id": str(x[0]), "name": str(x[1])} for x in cursor.fetchall()]

        cursor.execute(
            """
            SELECT f.id, f.name
            FROM club_facilities cf
            INNER JOIN facilities f ON f.id = cf.facility_id
            WHERE cf.club_id = %s
            ORDER BY f.display_order ASC, f.name ASC
            """,
            [club_uuid],
        )
        facilities = [{"id": str(x[0]), "name": str(x[1])} for x in cursor.fetchall()]

        cursor.execute(
            """
            SELECT id, image_url, alt_text, sort_order, is_primary
            FROM club_images
            WHERE club_id = %s
            ORDER BY is_primary DESC, sort_order ASC
            """,
            [club_uuid],
        )
        images = [
            {
                "id": str(x[0]),
                "image_url": str(x[1]),
                "alt_text": str(x[2] or ""),
                "sort_order": int(x[3] or 0),
                "is_primary": bool(x[4]),
            }
            for x in cursor.fetchall()
        ]

        cursor.execute(
            """
            SELECT day_of_week, is_closed, open_time, close_time, note
            FROM club_operating_hours
            WHERE club_id = %s
            """,
            [club_uuid],
        )
        hours = [
            {
                "day": str(x[0]),
                "is_closed": bool(x[1]),
                "open_time": x[2].strftime("%H:%M") if x[2] else None,
                "close_time": x[3].strftime("%H:%M") if x[3] else None,
                "note": str(x[4] or ""),
            }
            for x in cursor.fetchall()
        ]

        cursor.execute(
            """
            SELECT eh.id, eh.edit_type, eh.detail, eh.created_at,
                   COALESCE(NULLIF(TRIM(u.first_name || ' ' || u.last_name), ''), 'سامانه')
            FROM club_edit_history eh
            LEFT JOIN users u ON u.id = eh.actor_user_id
            WHERE eh.club_id = %s
            ORDER BY eh.created_at DESC
            LIMIT 15
            """,
            [club_uuid],
        )
        edit_history = [
            {
                "id": str(x[0]),
                "edit_type": str(x[1]),
                "detail": str(x[2]),
                "created_at": _iso_or_none(x[3]),
                "actor_name": str(x[4]),
            }
            for x in cursor.fetchall()
        ]

    return {
        "id": str(r[0]),
        "legacy_key": str(r[1]) if r[1] else None,
        "slug": str(r[2]),
        "name": str(r[3]),
        "club_type_id": int(r[4]),
        "type_name": str(r[5]),
        "city_id": int(r[6]),
        "neighborhood_id": int(r[7]),
        "neighborhood_name": str(r[8]),
        "short_address": str(r[9] or ""),
        "full_address": str(r[10] or ""),
        "location_hint": str(r[11] or ""),
        "short_description": str(r[12] or ""),
        "description": str(r[13] or ""),
        "has_price": bool(r[14]),
        "price_min_toman": int(r[15]) if r[15] is not None else None,
        "price_max_toman": int(r[16]) if r[16] is not None else None,
        "price_label": str(r[17] or "استعلام قیمت"),
        "phone": str(r[18] or ""),
        "website_url": str(r[19] or ""),
        "instagram_handle": str(r[20] or ""),
        "telegram_handle": str(r[21] or ""),
        "status": str(r[22]),
        "status_label": CLUB_STATUS_LABELS.get(str(r[22]), str(r[22])),
        "rejection_reason": str(r[23] or ""),
        "is_featured": bool(r[24]),
        "display_order": int(r[25] or 0),
        "views_count": int(r[26] or 0),
        "search_impressions": int(r[27] or 0),
        "phone_clicks": int(r[28] or 0),
        "manager_user_id": str(r[29]) if r[29] else None,
        "manager_name": str(r[30] or ""),
        "manager_mobile": str(r[31] or ""),
        "submitted_by_user_id": str(r[32]) if r[32] else None,
        "submitted_by_name": str(r[33] or ""),
        "published_at": _iso_or_none(r[34]),
        "updated_at": _iso_or_none(r[35]),
        "created_at": _iso_or_none(r[36]),
        "sports": sports,
        "facilities": facilities,
        "images": images,
        "hours": hours,
        "edit_history": edit_history,
        "completeness": _check_club_completeness(
            name=str(r[3]),
            full_address=str(r[10] or ""),
            phone=str(r[18] or ""),
            neighborhood_id=int(r[7]) if r[7] is not None else None,
            club_type_id=int(r[4]) if r[4] is not None else None,
            sports_count=len(sports),
            images_count=len(images),
        ),
    }


def update_super_admin_club(actor: User, club_id: str, data: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(data, Mapping):
        raise AdminPanelError("بدنه درخواست نامعتبر است.", code="invalid_body")
    club_uuid = _parse_uuid(club_id, field_name="club_id")

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, name, city_id, neighborhood_id, club_type_id,
                       short_address, full_address, location_hint,
                       short_description, description, phone, website_url,
                       instagram_handle, telegram_handle,
                       has_price, price_min_toman, price_max_toman, price_label,
                       is_featured, display_order
                FROM clubs
                WHERE id = %s AND deleted_at IS NULL
                FOR UPDATE
                """,
                [club_uuid],
            )
            cur_row = cursor.fetchone()
            if cur_row is None:
                raise AdminPanelError("باشگاه موردنظر یافت نشد.", status_code=404, code="club_not_found")

            assignments: list[str] = []
            params: list[Any] = []
            changes: dict[str, Any] = {}

            if "name" in data:
                res = validate_required_text(data.get("name"), "نام باشگاه", min_len=2, max_len=120)
                if not res.valid:
                    raise AdminPanelError(res.message, field="name")
                assignments.append("name = %s")
                params.append(res.normalized)
                if res.normalized != str(cur_row[1]):
                    changes["name"] = {"old": str(cur_row[1]), "new": res.normalized}

            if "full_address" in data:
                res = validate_required_text(data.get("full_address"), "آدرس کامل", min_len=5, max_len=300)
                if not res.valid:
                    raise AdminPanelError(res.message, field="full_address")
                assignments.append("full_address = %s")
                params.append(res.normalized)
                if res.normalized != str(cur_row[6] or ""):
                    changes["full_address"] = {"old": str(cur_row[6] or ""), "new": res.normalized}

            if "short_address" in data:
                val = str(data.get("short_address") or "").strip()[:200]
                if len(val) < 2:
                    raise AdminPanelError("آدرس کوتاه معتبر نیست.", field="short_address")
                assignments.append("short_address = %s")
                params.append(val)

            if "location_hint" in data:
                assignments.append("location_hint = %s")
                params.append(str(data.get("location_hint") or "").strip()[:250])

            if "short_description" in data:
                assignments.append("short_description = %s")
                params.append(str(data.get("short_description") or "").strip()[:300])

            if "description" in data:
                assignments.append("description = %s")
                params.append(str(data.get("description") or "").strip()[:5000])

            if "phone" in data:
                phone = str(data.get("phone") or "").strip()
                if not PHONE_RE.match(phone):
                    raise AdminPanelError("شماره تماس معتبر نیست.", field="phone")
                assignments.append("phone = %s")
                params.append(phone)
                if phone != str(cur_row[10] or ""):
                    changes["phone"] = {"old": str(cur_row[10] or ""), "new": phone}

            if "website_url" in data:
                raw_url = str(data.get("website_url") or "").strip()
                clean_url = _validate_safe_url(raw_url) if raw_url else ""
                assignments.append("website_url = %s")
                params.append(clean_url)

            if "instagram_handle" in data:
                assignments.append("instagram_handle = %s")
                params.append(str(data.get("instagram_handle") or "").strip()[:100])

            if "telegram_handle" in data:
                assignments.append("telegram_handle = %s")
                params.append(str(data.get("telegram_handle") or "").strip()[:100])

            if "neighborhood_id" in data:
                raw_nid = data.get("neighborhood_id")
                if isinstance(raw_nid, bool):
                    raise AdminPanelError("شناسه محله نامعتبر است.", field="neighborhood_id")
                try:
                    nid = int(raw_nid)
                except (TypeError, ValueError) as exc:
                    raise AdminPanelError("شناسه محله نامعتبر است.", field="neighborhood_id") from exc
                cursor.execute(
                    "SELECT id, is_active FROM neighborhoods WHERE id = %s AND city_id = %s LIMIT 1",
                    [nid, int(cur_row[2])],
                )
                hood_row = cursor.fetchone()
                if hood_row is None:
                    raise AdminPanelError("محله انتخاب‌شده متعلق به این شهر نیست.", field="neighborhood_id")
                if not bool(hood_row[1]) and nid != int(cur_row[3]):
                    raise AdminPanelError(
                        "امکان انتساب محله غیرفعال به باشگاه وجود ندارد.",
                        status_code=400,
                        code="inactive_neighborhood",
                        field="neighborhood_id",
                    )
                assignments.append("neighborhood_id = %s")
                params.append(nid)
                if nid != int(cur_row[3]):
                    changes["neighborhood_id"] = {"old": int(cur_row[3]), "new": nid}

            if "club_type_id" in data:
                raw_ctid = data.get("club_type_id")
                if isinstance(raw_ctid, bool):
                    raise AdminPanelError("شناسه نوع مجموعه نامعتبر است.", field="club_type_id")
                try:
                    ctid = int(raw_ctid)
                except (TypeError, ValueError) as exc:
                    raise AdminPanelError("شناسه نوع مجموعه نامعتبر است.", field="club_type_id") from exc
                cursor.execute("SELECT id, is_active FROM club_types WHERE id = %s LIMIT 1", [ctid])
                ct_row = cursor.fetchone()
                if ct_row is None:
                    raise AdminPanelError("نوع مجموعه انتخاب‌شده یافت نشد.", field="club_type_id")
                if not bool(ct_row[1]) and ctid != int(cur_row[4]):
                    raise AdminPanelError(
                        "امکان انتساب نوع مجموعه غیرفعال به باشگاه وجود ندارد.",
                        status_code=400,
                        code="inactive_club_type",
                        field="club_type_id",
                    )
                assignments.append("club_type_id = %s")
                params.append(ctid)
                if ctid != int(cur_row[4]):
                    changes["club_type_id"] = {"old": int(cur_row[4]), "new": ctid}

            if "is_featured" in data:
                if not isinstance(data.get("is_featured"), bool):
                    raise AdminPanelError("مقدار is_featured باید boolean باشد.", field="is_featured")
                assignments.append("is_featured = %s")
                params.append(data["is_featured"])
                if data["is_featured"] != bool(cur_row[18]):
                    changes["is_featured"] = {"old": bool(cur_row[18]), "new": data["is_featured"]}

            if "display_order" in data:
                try:
                    dorder = int(data.get("display_order"))
                except (TypeError, ValueError) as exc:
                    raise AdminPanelError("ترتیب نمایش باید عدد صحیح باشد.", field="display_order") from exc
                assignments.append("display_order = %s")
                params.append(dorder)

            if "has_price" in data or "price_min_toman" in data or "price_max_toman" in data or "price_label" in data:
                has_price_val = data.get("has_price", bool(cur_row[14]))
                if not isinstance(has_price_val, bool):
                    raise AdminPanelError("فیلد has_price باید boolean باشد.", field="has_price")
                if not has_price_val:
                    next_price_label = str(data.get("price_label") or "استعلام قیمت").strip()[:120] or "استعلام قیمت"
                    assignments.extend(["has_price = FALSE", "price_min_toman = NULL", "price_max_toman = NULL", "price_label = %s"])
                    params.append(next_price_label)
                else:
                    pmin = _parse_optional_price(data.get("price_min_toman", cur_row[15]), field="price_min_toman")
                    pmax = _parse_optional_price(data.get("price_max_toman", cur_row[16]), field="price_max_toman")
                    if pmin is None:
                        raise AdminPanelError("برای ثبت تعرفه، وارد کردن حداقل قیمت الزامی است.", field="price_min_toman")
                    if pmax is not None and pmax < pmin:
                        raise AdminPanelError("حداکثر قیمت نمی‌تواند کمتر از حداقل قیمت باشد.", field="price_max_toman")
                    plabel = str(data.get("price_label") or "").strip()[:120]
                    if not plabel:
                        plabel = f"{pmin:,} تا {pmax:,} تومان" if pmax is not None and pmax > pmin else f"{pmin:,} تومان"
                    next_price_label = plabel
                    assignments.extend(["has_price = TRUE", "price_min_toman = %s", "price_max_toman = %s", "price_label = %s"])
                    params.extend([pmin, pmax, plabel])
                changes["price"] = {"old": str(cur_row[17] or ""), "new": next_price_label}

            had_updates = bool(assignments)
            if assignments:
                assignments.append("updated_at = NOW()")
                params.append(club_uuid)
                cursor.execute(
                    f"UPDATE clubs SET {', '.join(assignments)} WHERE id = %s",
                    params,
                )

            if "sport_ids" in data:
                had_updates = True
                sport_ids = data.get("sport_ids")
                if not isinstance(sport_ids, list):
                    raise AdminPanelError("فهرست رشته‌ها باید آرایه باشد.", field="sport_ids")
                clean_sports = sorted(set(str(s).strip() for s in sport_ids if str(s).strip()))
                if clean_sports:
                    placeholders = ", ".join(["%s"] * len(clean_sports))
                    cursor.execute(
                        f"SELECT id FROM sports WHERE id IN ({placeholders})",
                        clean_sports,
                    )
                    found = {str(r[0]) for r in cursor.fetchall()}
                    missing = [s for s in clean_sports if s not in found]
                    if missing:
                        raise AdminPanelError(f"رشته ورزشی نامعتبر: {missing[0]}", field="sport_ids")
                cursor.execute("DELETE FROM club_sports WHERE club_id = %s", [club_uuid])
                for sid in clean_sports:
                    cursor.execute(
                        "INSERT INTO club_sports (club_id, sport_id) VALUES (%s, %s)",
                        [club_uuid, sid],
                    )
                changes["sport_ids"] = clean_sports

            if had_updates:
                cursor.execute(
                    """
                    INSERT INTO club_edit_history (club_id, actor_user_id, edit_type, detail)
                    VALUES (%s, %s, 'instant', %s)
                    """,
                    [club_uuid, str(actor.id), "ویرایش اطلاعات باشگاه توسط مدیر کل"],
                )

        log_admin_activity(
            actor,
            f"ویرایش اطلاعات باشگاه «{cur_row[1]}»",
            target_type="club",
            target_id=club_uuid,
            metadata={"changes": changes},
        )

    return get_super_admin_club_detail(club_uuid)


# ---------------------------------------------------------------------------
# User Detail (strictly safe projection)
# ---------------------------------------------------------------------------

def get_super_admin_user_detail(user_id: str) -> dict[str, Any]:
    target_uuid = _parse_uuid(user_id, field_name="user_id")
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT u.id, u.first_name, u.last_name, u.mobile, u.email,
                   u.role, u.is_active, u.bio, ci.name, u.created_at, u.updated_at
            FROM users u
            INNER JOIN cities ci ON ci.id = u.city_id
            WHERE u.id = %s AND u.deleted_at IS NULL
            LIMIT 1
            """,
            [target_uuid],
        )
        u = cursor.fetchone()
        if u is None:
            raise AdminPanelError("کاربر موردنظر یافت نشد.", status_code=404, code="user_not_found")

        cursor.execute(
            "SELECT COUNT(*) FROM user_sessions WHERE user_id = %s AND revoked_at IS NULL AND expires_at > NOW()",
            [target_uuid],
        )
        active_sessions = int(cursor.fetchone()[0] or 0)

        cursor.execute("SELECT COUNT(*) FROM user_favorite_clubs WHERE user_id = %s", [target_uuid])
        fav_clubs = int(cursor.fetchone()[0] or 0)

        cursor.execute("SELECT COUNT(*) FROM user_favorite_sports WHERE user_id = %s", [target_uuid])
        fav_sports = int(cursor.fetchone()[0] or 0)

        cursor.execute("SELECT COUNT(*) FROM club_reports WHERE reporter_user_id = %s", [target_uuid])
        reports_count = int(cursor.fetchone()[0] or 0)

        cursor.execute(
            "SELECT id, name, status FROM clubs WHERE manager_user_id = %s AND deleted_at IS NULL LIMIT 1",
            [target_uuid],
        )
        mc = cursor.fetchone()
        managed_club = (
            {
                "id": str(mc[0]),
                "name": str(mc[1]),
                "status": str(mc[2]),
                "status_label": CLUB_STATUS_LABELS.get(str(mc[2]), str(mc[2])),
            }
            if mc
            else None
        )

        cursor.execute(
            """
            SELECT id, requested_club_name, status, submitted_at
            FROM club_management_requests
            WHERE user_id = %s
            ORDER BY submitted_at DESC
            LIMIT 10
            """,
            [target_uuid],
        )
        mgmt_requests = [
            {
                "id": str(x[0]),
                "requested_club_name": str(x[1]),
                "status": str(x[2]),
                "status_label": MANAGEMENT_STATUS_LABELS.get(str(x[2]), str(x[2])),
                "submitted_at": _iso_or_none(x[3]),
            }
            for x in cursor.fetchall()
        ]

    return {
        "id": str(u[0]),
        "first_name": str(u[1]),
        "last_name": str(u[2]),
        "full_name": f"{u[1]} {u[2]}".strip(),
        "mobile": str(u[3]),
        "email": str(u[4] or ""),
        "role": str(u[5]),
        "role_label": ROLE_LABELS.get(str(u[5]), str(u[5])),
        "is_active": bool(u[6]),
        "bio": str(u[7] or ""),
        "city": str(u[8]),
        "created_at": _iso_or_none(u[9]),
        "updated_at": _iso_or_none(u[10]),
        "activity": {
            "active_sessions": active_sessions,
            "favorite_clubs_count": fav_clubs,
            "favorite_sports_count": fav_sports,
            "reports_count": reports_count,
        },
        "managed_club": managed_club,
        "management_requests": mgmt_requests,
    }


# ---------------------------------------------------------------------------
# Club Managers Management (Assign / Revoke)
# ---------------------------------------------------------------------------

def list_super_admin_managers(
    *,
    search: str = "",
    active_filter: str = "",
    page: object = 1,
    page_size: object = 20,
) -> dict[str, Any]:
    page_num, size, offset = _parse_pagination(page, page_size, default_size=20)
    clauses = ["u.deleted_at IS NULL", "(u.role = 'manager' OR c.id IS NOT NULL)"]
    params: list[Any] = []

    clean_q = str(search or "").strip()
    if clean_q:
        like_q = f"%{clean_q}%"
        clauses.append("(u.first_name ILIKE %s OR u.last_name ILIKE %s OR u.mobile ILIKE %s OR COALESCE(c.name, '') ILIKE %s)")
        params.extend([like_q, like_q, like_q, like_q])

    clean_active = str(active_filter or "").strip().lower()
    if clean_active == "true":
        clauses.append("u.is_active = TRUE")
    elif clean_active == "false":
        clauses.append("u.is_active = FALSE")

    where_sql = " AND ".join(clauses)
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT COUNT(*)
            FROM users u
            LEFT JOIN clubs c ON c.manager_user_id = u.id AND c.deleted_at IS NULL
            WHERE {where_sql}
            """,
            params,
        )
        total = int(cursor.fetchone()[0] or 0)

        cursor.execute(
            f"""
            SELECT u.id, u.first_name, u.last_name, u.mobile, u.email, u.role, u.is_active, u.created_at,
                   c.id, c.name, c.status, n.name
            FROM users u
            LEFT JOIN clubs c ON c.manager_user_id = u.id AND c.deleted_at IS NULL
            LEFT JOIN neighborhoods n ON n.city_id = c.city_id AND n.id = c.neighborhood_id
            WHERE {where_sql}
            ORDER BY u.created_at DESC
            LIMIT %s OFFSET %s
            """,
            [*params, size, offset],
        )
        results = [
            {
                "id": str(r[0]),
                "full_name": f"{r[1]} {r[2]}".strip(),
                "mobile": str(r[3]),
                "email": str(r[4] or ""),
                "role": str(r[5]),
                "role_label": ROLE_LABELS.get(str(r[5]), str(r[5])),
                "is_active": bool(r[6]),
                "created_at": _iso_or_none(r[7]),
                "club": (
                    {
                        "id": str(r[8]),
                        "name": str(r[9]),
                        "status": str(r[10]),
                        "status_label": CLUB_STATUS_LABELS.get(str(r[10]), str(r[10])),
                        "neighborhood": str(r[11] or ""),
                    }
                    if r[8]
                    else None
                ),
            }
            for r in cursor.fetchall()
        ]

    return {"count": total, "page": page_num, "page_size": size, "results": results}


def assign_club_manager(actor: User, *, user_id: object, club_id: object) -> dict[str, Any]:
    target_uid = _parse_uuid(user_id, field_name="user_id")
    target_cid = _parse_uuid(club_id, field_name="club_id")

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, first_name, last_name, role, is_active FROM users WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
                [target_uid],
            )
            u_row = cursor.fetchone()
            if u_row is None:
                raise AdminPanelError("کاربر موردنظر یافت نشد.", status_code=404, code="user_not_found")
            if not bool(u_row[4]):
                raise AdminPanelError("امکان انتساب باشگاه به حساب غیرفعال وجود ندارد.", status_code=400, code="user_inactive")
            if str(u_row[3]) in {UserRole.SUPER_ADMIN, UserRole.SUB_ADMIN}:
                raise AdminPanelError("امکان انتساب مستقیم باشگاه به حساب مدیر سامانه وجود ندارد.", status_code=400, code="invalid_target_role")

            cursor.execute(
                "SELECT id, name, manager_user_id FROM clubs WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
                [target_cid],
            )
            c_row = cursor.fetchone()
            if c_row is None:
                raise AdminPanelError("باشگاه موردنظر یافت نشد.", status_code=404, code="club_not_found")

            cursor.execute(
                "SELECT id, name FROM clubs WHERE manager_user_id = %s AND id <> %s AND deleted_at IS NULL LIMIT 1",
                [target_uid, target_cid],
            )
            other_club = cursor.fetchone()
            if other_club is not None:
                raise AdminPanelError(
                    f"این کاربر در حال حاضر مدیر باشگاه «{other_club[1]}» است. ابتدا انتساب قبلی را لغو کنید.",
                    status_code=409,
                    code="manager_already_assigned",
                )

            previous_manager_id = str(c_row[2]) if c_row[2] else None
            if previous_manager_id and previous_manager_id != target_uid:
                cursor.execute(
                    "UPDATE users SET role = 'user', updated_at = NOW() WHERE id = %s AND role = 'manager'",
                    [previous_manager_id],
                )

            cursor.execute(
                "UPDATE clubs SET manager_user_id = %s, updated_at = NOW() WHERE id = %s",
                [target_uid, target_cid],
            )
            cursor.execute(
                "UPDATE users SET role = 'manager', updated_at = NOW() WHERE id = %s",
                [target_uid],
            )

        _send_notification(
            recipient_user_id=target_uid,
            notif_type="management_request_status",
            title=f"انتساب مدیریت باشگاه «{c_row[1]}»",
            message=f"شما از سوی مدیر کل سامانه به‌عنوان مدیر باشگاه «{c_row[1]}» منصوب شدید.",
            target_link="/pages/manager-dashboard.html",
            created_by_user_id=str(actor.id),
        )

        log_admin_activity(
            actor,
            f"انتساب مدیریت باشگاه «{c_row[1]}» به {u_row[1]} {u_row[2]}",
            target_type="club_manager",
            target_id=target_cid,
            metadata={"previous_manager_id": previous_manager_id, "new_manager_id": target_uid},
        )

    return {"club_id": target_cid, "club_name": str(c_row[1]), "manager_user_id": target_uid}


def revoke_club_manager(actor: User, *, user_id: object, club_id: object) -> dict[str, Any]:
    target_uid = _parse_uuid(user_id, field_name="user_id")
    target_cid = _parse_uuid(club_id, field_name="club_id")

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, name, manager_user_id FROM clubs WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
                [target_cid],
            )
            c_row = cursor.fetchone()
            if c_row is None:
                raise AdminPanelError("باشگاه موردنظر یافت نشد.", status_code=404, code="club_not_found")
            if str(c_row[2] or "") != target_uid:
                raise AdminPanelError("این کاربر مدیر فعلی باشگاه انتخاب‌شده نیست.", status_code=409, code="not_club_manager")

            cursor.execute(
                "UPDATE clubs SET manager_user_id = NULL, updated_at = NOW() WHERE id = %s",
                [target_cid],
            )
            cursor.execute(
                "UPDATE users SET role = 'user', updated_at = NOW() WHERE id = %s AND role = 'manager'",
                [target_uid],
            )

        _send_notification(
            recipient_user_id=target_uid,
            notif_type="management_request_status",
            title=f"لغو دسترسی مدیریت باشگاه «{c_row[1]}»",
            message=f"دسترسی مدیریت شما بر باشگاه «{c_row[1]}» توسط مدیر کل سامانه لغو شد.",
            target_link="/pages/notifications.html",
            created_by_user_id=str(actor.id),
        )

        log_admin_activity(
            actor,
            f"لغو مدیریت باشگاه «{c_row[1]}»",
            target_type="club_manager",
            target_id=target_cid,
            metadata={"revoked_manager_id": target_uid},
        )

    return {"club_id": target_cid, "club_name": str(c_row[1]), "revoked_manager_id": target_uid}


# ---------------------------------------------------------------------------
# Catalog Management: Categories, Sports, Club Types, Neighborhoods, Facilities
# ---------------------------------------------------------------------------

def list_super_categories() -> list[dict[str, Any]]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT sc.id, sc.name, sc.slug, sc.description, sc.image_url, sc.display_order, sc.is_active,
                   COUNT(s.id)
            FROM sports_categories sc
            LEFT JOIN sports s ON s.category_id = sc.id
            GROUP BY sc.id, sc.name, sc.slug, sc.description, sc.image_url, sc.display_order, sc.is_active
            ORDER BY sc.display_order ASC, sc.name ASC
            """
        )
        return [
            {
                "id": str(r[0]),
                "name": str(r[1]),
                "slug": str(r[2]),
                "description": str(r[3] or ""),
                "image_url": str(r[4] or ""),
                "display_order": int(r[5] or 0),
                "is_active": bool(r[6]),
                "sports_count": int(r[7] or 0),
            }
            for r in cursor.fetchall()
        ]


def create_super_category(actor: User, data: Mapping[str, Any]) -> dict[str, Any]:
    cid = _clean_slug_or_id(data.get("id") or data.get("slug"), field="id", pattern=ID_SAFE_RE, label="دسته‌بندی")
    slug = _clean_slug_or_id(data.get("slug") or cid, field="slug", pattern=SLUG_SAFE_RE, label="نامک")
    name_res = validate_required_text(data.get("name"), "نام دسته‌بندی", min_len=2, max_len=100)
    if not name_res.valid:
        raise AdminPanelError(name_res.message, field="name")
    desc = str(data.get("description") or "").strip()[:500]
    order = int(data.get("display_order") or 0) if str(data.get("display_order") or "0").strip().lstrip("-").isdigit() else 0

    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO sports_categories (id, name, slug, description, display_order, is_active)
                    VALUES (%s, %s, %s, %s, %s, TRUE)
                    """,
                    [cid, name_res.normalized, slug, desc, order],
                )
            log_admin_activity(actor, f"ایجاد دسته‌بندی ورزش «{name_res.normalized}»", target_type="sports_category", target_id=cid)
    except IntegrityError as exc:
        raise AdminPanelError("شناسه، نامک یا نام دسته‌بندی تکراری است.", status_code=409, code="duplicate_entry") from exc
    return {"id": cid, "name": name_res.normalized, "slug": slug, "description": desc, "display_order": order, "is_active": True}


def update_super_category(actor: User, category_id: str, data: Mapping[str, Any]) -> dict[str, Any]:
    cid = str(category_id or "").strip()
    if not cid:
        raise AdminPanelError("شناسه دسته‌بندی الزامی است.", field="id")
    assignments: list[str] = []
    params: list[Any] = []
    if "name" in data:
        res = validate_required_text(data.get("name"), "نام دسته‌بندی", min_len=2, max_len=100)
        if not res.valid:
            raise AdminPanelError(res.message, field="name")
        assignments.append("name = %s")
        params.append(res.normalized)
    if "description" in data:
        assignments.append("description = %s")
        params.append(str(data.get("description") or "").strip()[:500])
    if "display_order" in data:
        try:
            assignments.append("display_order = %s")
            params.append(int(data["display_order"]))
        except (TypeError, ValueError) as exc:
            raise AdminPanelError("ترتیب نمایش نامعتبر است.", field="display_order") from exc
    if "is_active" in data:
        if not isinstance(data["is_active"], bool):
            raise AdminPanelError("مقدار is_active باید boolean باشد.", field="is_active")
        assignments.append("is_active = %s")
        params.append(data["is_active"])
    if not assignments:
        raise AdminPanelError("هیچ فیلدی برای ویرایش ارسال نشده است.", code="no_changes")
    params.append(cid)
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    f"UPDATE sports_categories SET {', '.join(assignments)} WHERE id = %s RETURNING id, name, is_active",
                    params,
                )
                row = cursor.fetchone()
                if row is None:
                    raise AdminPanelError("دسته‌بندی یافت نشد.", status_code=404, code="not_found")
            safe_meta = {k: data[k] for k in ("name", "description", "display_order", "is_active") if k in data}
            log_admin_activity(actor, f"ویرایش دسته‌بندی ورزش «{row[1]}»", target_type="sports_category", target_id=cid, metadata={"fields": sorted(safe_meta.keys()), "name": str(row[1]), "is_active": bool(row[2])})
    except IntegrityError as exc:
        raise AdminPanelError("نام دسته‌بندی تکراری است.", status_code=409, code="duplicate_entry") from exc
    return {"id": str(row[0]), "name": str(row[1]), "is_active": bool(row[2])}


def create_super_sport(actor: User, data: Mapping[str, Any]) -> dict[str, Any]:
    sid = _clean_slug_or_id(data.get("id"), field="id", pattern=ID_SAFE_RE, label="رشته ورزشی")
    cat_id = str(data.get("category_id") or "").strip()
    if not cat_id:
        raise AdminPanelError("انتخاب دسته‌بندی الزامی است.", field="category_id")
    name_res = validate_required_text(data.get("name"), "نام رشته ورزشی", min_len=2, max_len=100)
    if not name_res.valid:
        raise AdminPanelError(name_res.message, field="name")
    summary_res = validate_required_text(data.get("short_summary"), "خلاصه معرفی", min_len=3, max_len=300)
    if not summary_res.valid:
        raise AdminPanelError(summary_res.message, field="short_summary")
    desc = str(data.get("description") or "").strip()[:2000]
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT id FROM sports_categories WHERE id = %s LIMIT 1", [cat_id])
                if cursor.fetchone() is None:
                    raise AdminPanelError("دسته‌بندی انتخاب‌شده یافت نشد.", field="category_id")
                cursor.execute(
                    """
                    INSERT INTO sports (id, category_id, name, short_summary, description, is_active)
                    VALUES (%s, %s, %s, %s, %s, TRUE)
                    """,
                    [sid, cat_id, name_res.normalized, summary_res.normalized, desc],
                )
            log_admin_activity(actor, f"ایجاد رشته ورزشی «{name_res.normalized}»", target_type="sport", target_id=sid)
    except IntegrityError as exc:
        raise AdminPanelError("شناسه یا نام رشته ورزشی تکراری است.", status_code=409, code="duplicate_entry") from exc
    return {"id": sid, "category_id": cat_id, "name": name_res.normalized, "is_active": True}


def update_super_sport(actor: User, sport_id: str, data: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(data, Mapping):
        raise AdminPanelError("بدنه درخواست نامعتبر است.", code="invalid_body")
    sid = str(sport_id or "").strip()
    if not sid:
        raise AdminPanelError("شناسه رشته ورزشی الزامی است.", field="id")

    assignments: list[str] = []
    params: list[Any] = []
    pending_changes: dict[str, Any] = {}

    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, category_id, name, short_summary, description, image_url, is_active
                    FROM sports
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    [sid],
                )
                current = cursor.fetchone()
                if current is None:
                    raise AdminPanelError("رشته ورزشی یافت نشد.", status_code=404, code="not_found")

                if "category_id" in data:
                    cat_id = str(data.get("category_id") or "").strip()
                    if not cat_id:
                        raise AdminPanelError("انتخاب دسته‌بندی الزامی است.", field="category_id")
                    cursor.execute("SELECT id FROM sports_categories WHERE id = %s LIMIT 1", [cat_id])
                    if cursor.fetchone() is None:
                        raise AdminPanelError("دسته‌بندی انتخاب‌شده یافت نشد.", field="category_id")
                    assignments.append("category_id = %s")
                    params.append(cat_id)
                    if cat_id != str(current[1]):
                        pending_changes["category_id"] = {"old": str(current[1]), "new": cat_id}

                if "name" in data:
                    res = validate_required_text(data.get("name"), "نام رشته ورزشی", min_len=2, max_len=100)
                    if not res.valid:
                        raise AdminPanelError(res.message, field="name")
                    assignments.append("name = %s")
                    params.append(res.normalized)
                    if res.normalized != str(current[2]):
                        pending_changes["name"] = {"old": str(current[2]), "new": res.normalized}

                if "short_summary" in data:
                    res = validate_required_text(data.get("short_summary"), "خلاصه معرفی", min_len=3, max_len=300)
                    if not res.valid:
                        raise AdminPanelError(res.message, field="short_summary")
                    assignments.append("short_summary = %s")
                    params.append(res.normalized)
                    if res.normalized != str(current[3] or ""):
                        pending_changes["short_summary"] = {"old": str(current[3] or ""), "new": res.normalized}

                if "description" in data:
                    desc = str(data.get("description") or "").strip()[:2000]
                    assignments.append("description = %s")
                    params.append(desc)
                    if desc != str(current[4] or ""):
                        pending_changes["description"] = {"updated": True}

                if "image_url" in data:
                    raw_url = str(data.get("image_url") or "").strip()
                    clean_url = _validate_safe_url(raw_url) if raw_url else ""
                    assignments.append("image_url = %s")
                    params.append(clean_url)
                    if clean_url != str(current[5] or ""):
                        pending_changes["image_url"] = {"old": str(current[5] or ""), "new": clean_url}

                if "is_active" in data:
                    if not isinstance(data["is_active"], bool):
                        raise AdminPanelError("مقدار is_active باید boolean باشد.", field="is_active")
                    assignments.append("is_active = %s")
                    params.append(data["is_active"])
                    if data["is_active"] != bool(current[6]):
                        pending_changes["is_active"] = {"old": bool(current[6]), "new": data["is_active"]}

                if not assignments:
                    raise AdminPanelError("هیچ فیلدی برای ویرایش ارسال نشده است.", code="no_changes")

                assignments.append("updated_at = NOW()")
                params.append(sid)
                cursor.execute(
                    f"""
                    UPDATE sports
                    SET {', '.join(assignments)}
                    WHERE id = %s
                    RETURNING id, category_id, name, short_summary, description, image_url, is_active
                    """,
                    params,
                )
                row = cursor.fetchone()

            log_admin_activity(
                actor,
                f"ویرایش رشته ورزشی «{row[2]}»",
                target_type="sport",
                target_id=sid,
                metadata={"changes": pending_changes},
            )
    except IntegrityError as exc:
        raise AdminPanelError("نام رشته ورزشی تکراری است.", status_code=409, code="duplicate_entry") from exc

    return {
        "id": str(row[0]),
        "category_id": str(row[1]),
        "name": str(row[2]),
        "short_summary": str(row[3] or ""),
        "description": str(row[4] or ""),
        "image_url": str(row[5] or ""),
        "is_active": bool(row[6]),
    }


def list_super_club_types() -> list[dict[str, Any]]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT ct.id, ct.name, ct.slug, ct.display_order, ct.is_active,
                   COUNT(c.id) FILTER (WHERE c.deleted_at IS NULL)
            FROM club_types ct
            LEFT JOIN clubs c ON c.club_type_id = ct.id
            GROUP BY ct.id, ct.name, ct.slug, ct.display_order, ct.is_active
            ORDER BY ct.display_order ASC, ct.name ASC
            """
        )
        return [
            {
                "id": int(r[0]),
                "name": str(r[1]),
                "slug": str(r[2]),
                "display_order": int(r[3] or 0),
                "is_active": bool(r[4]),
                "clubs_count": int(r[5] or 0),
            }
            for r in cursor.fetchall()
        ]


def create_super_club_type(actor: User, data: Mapping[str, Any]) -> dict[str, Any]:
    name_res = validate_required_text(data.get("name"), "نام نوع مجموعه", min_len=2, max_len=100)
    if not name_res.valid:
        raise AdminPanelError(name_res.message, field="name")
    slug = _clean_slug_or_id(data.get("slug"), field="slug", pattern=SLUG_SAFE_RE, label="نامک نوع مجموعه")
    try:
        order = int(data.get("display_order") or 0)
    except (TypeError, ValueError):
        order = 0
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO club_types (name, slug, display_order, is_active) VALUES (%s, %s, %s, TRUE) RETURNING id",
                    [name_res.normalized, slug, order],
                )
                new_id = int(cursor.fetchone()[0])
            log_admin_activity(actor, f"ایجاد نوع مجموعه «{name_res.normalized}»", target_type="club_type", target_id=str(new_id))
    except IntegrityError as exc:
        raise AdminPanelError("نام یا نامک نوع مجموعه تکراری است.", status_code=409, code="duplicate_entry") from exc
    return {"id": new_id, "name": name_res.normalized, "slug": slug, "display_order": order, "is_active": True}


def update_super_club_type(actor: User, type_id: str, data: Mapping[str, Any]) -> dict[str, Any]:
    try:
        tid = int(type_id)
    except (TypeError, ValueError) as exc:
        raise AdminPanelError("شناسه نوع مجموعه نامعتبر است.", field="id") from exc
    assignments: list[str] = []
    params: list[Any] = []
    if "name" in data:
        res = validate_required_text(data.get("name"), "نام نوع مجموعه", min_len=2, max_len=100)
        if not res.valid:
            raise AdminPanelError(res.message, field="name")
        assignments.append("name = %s")
        params.append(res.normalized)
    if "display_order" in data:
        try:
            assignments.append("display_order = %s")
            params.append(int(data["display_order"]))
        except (TypeError, ValueError) as exc:
            raise AdminPanelError("ترتیب نمایش نامعتبر است.", field="display_order") from exc
    if "is_active" in data:
        if not isinstance(data["is_active"], bool):
            raise AdminPanelError("مقدار is_active باید boolean باشد.", field="is_active")
        assignments.append("is_active = %s")
        params.append(data["is_active"])
    if not assignments:
        raise AdminPanelError("هیچ فیلدی برای ویرایش ارسال نشده است.", code="no_changes")
    params.append(tid)
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    f"UPDATE club_types SET {', '.join(assignments)} WHERE id = %s RETURNING id, name, is_active",
                    params,
                )
                row = cursor.fetchone()
                if row is None:
                    raise AdminPanelError("نوع مجموعه یافت نشد.", status_code=404, code="not_found")
            safe_fields = sorted(k for k in ("name", "display_order", "is_active") if k in data)
            log_admin_activity(actor, f"ویرایش نوع مجموعه «{row[1]}»", target_type="club_type", target_id=str(tid), metadata={"fields": safe_fields, "name": str(row[1]), "is_active": bool(row[2])})
    except IntegrityError as exc:
        raise AdminPanelError("نام نوع مجموعه تکراری است.", status_code=409, code="duplicate_entry") from exc
    return {"id": int(row[0]), "name": str(row[1]), "is_active": bool(row[2])}


def list_super_neighborhoods() -> list[dict[str, Any]]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT n.id, n.city_id, ci.name, n.name, n.slug, n.display_order, n.is_active,
                   COUNT(c.id) FILTER (WHERE c.deleted_at IS NULL)
            FROM neighborhoods n
            INNER JOIN cities ci ON ci.id = n.city_id
            LEFT JOIN clubs c ON c.city_id = n.city_id AND c.neighborhood_id = n.id
            GROUP BY n.id, n.city_id, ci.name, n.name, n.slug, n.display_order, n.is_active
            ORDER BY n.display_order ASC, n.name ASC
            """
        )
        return [
            {
                "id": int(r[0]),
                "city_id": int(r[1]),
                "city_name": str(r[2]),
                "name": str(r[3]),
                "slug": str(r[4]),
                "display_order": int(r[5] or 0),
                "is_active": bool(r[6]),
                "clubs_count": int(r[7] or 0),
            }
            for r in cursor.fetchall()
        ]


def create_super_neighborhood(actor: User, data: Mapping[str, Any]) -> dict[str, Any]:
    name_res = validate_required_text(data.get("name"), "نام محله", min_len=2, max_len=100)
    if not name_res.valid:
        raise AdminPanelError(name_res.message, field="name")
    slug = _clean_slug_or_id(data.get("slug"), field="slug", pattern=SLUG_SAFE_RE, label="نامک محله")
    try:
        order = int(data.get("display_order") or 0)
    except (TypeError, ValueError):
        order = 0
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                city_id = _get_default_mashhad_city_id(cursor)
                cursor.execute(
                    """
                    INSERT INTO neighborhoods (city_id, name, slug, display_order, is_active)
                    VALUES (%s, %s, %s, %s, TRUE)
                    RETURNING id
                    """,
                    [city_id, name_res.normalized, slug, order],
                )
                new_id = int(cursor.fetchone()[0])
            log_admin_activity(actor, f"ایجاد محله «{name_res.normalized}»", target_type="neighborhood", target_id=str(new_id))
    except IntegrityError as exc:
        raise AdminPanelError("نام یا نامک محله تکراری است.", status_code=409, code="duplicate_entry") from exc
    return {"id": new_id, "name": name_res.normalized, "slug": slug, "display_order": order, "is_active": True}


def update_super_neighborhood(actor: User, neighborhood_id: str, data: Mapping[str, Any]) -> dict[str, Any]:
    try:
        nid = int(neighborhood_id)
    except (TypeError, ValueError) as exc:
        raise AdminPanelError("شناسه محله نامعتبر است.", field="id") from exc
    assignments: list[str] = []
    params: list[Any] = []
    if "name" in data:
        res = validate_required_text(data.get("name"), "نام محله", min_len=2, max_len=100)
        if not res.valid:
            raise AdminPanelError(res.message, field="name")
        assignments.append("name = %s")
        params.append(res.normalized)
    if "display_order" in data:
        try:
            assignments.append("display_order = %s")
            params.append(int(data["display_order"]))
        except (TypeError, ValueError) as exc:
            raise AdminPanelError("ترتیب نمایش نامعتبر است.", field="display_order") from exc
    if "is_active" in data:
        if not isinstance(data["is_active"], bool):
            raise AdminPanelError("مقدار is_active باید boolean باشد.", field="is_active")
        assignments.append("is_active = %s")
        params.append(data["is_active"])
    if not assignments:
        raise AdminPanelError("هیچ فیلدی برای ویرایش ارسال نشده است.", code="no_changes")
    params.append(nid)
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    f"UPDATE neighborhoods SET {', '.join(assignments)} WHERE id = %s RETURNING id, name, is_active",
                    params,
                )
                row = cursor.fetchone()
                if row is None:
                    raise AdminPanelError("محله یافت نشد.", status_code=404, code="not_found")
            safe_fields = sorted(k for k in ("name", "display_order", "is_active") if k in data)
            log_admin_activity(actor, f"ویرایش محله «{row[1]}»", target_type="neighborhood", target_id=str(nid), metadata={"fields": safe_fields, "name": str(row[1]), "is_active": bool(row[2])})
    except IntegrityError as exc:
        raise AdminPanelError("نام محله تکراری است.", status_code=409, code="duplicate_entry") from exc
    return {"id": int(row[0]), "name": str(row[1]), "is_active": bool(row[2])}


def list_super_facilities() -> list[dict[str, Any]]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT f.id, f.name, f.is_standard, f.display_order, f.is_active,
                   COUNT(DISTINCT cf.club_id) FILTER (WHERE c.deleted_at IS NULL)
            FROM facilities f
            LEFT JOIN club_facilities cf ON cf.facility_id = f.id
            LEFT JOIN clubs c ON c.id = cf.club_id
            GROUP BY f.id, f.name, f.is_standard, f.display_order, f.is_active
            ORDER BY f.display_order ASC, f.name ASC
            """
        )
        return [
            {
                "id": str(r[0]),
                "name": str(r[1]),
                "is_standard": bool(r[2]),
                "display_order": int(r[3] or 0),
                "is_active": bool(r[4]),
                "clubs_count": int(r[5] or 0),
            }
            for r in cursor.fetchall()
        ]


def create_super_facility(actor: User, data: Mapping[str, Any]) -> dict[str, Any]:
    fid = _clean_slug_or_id(data.get("id"), field="id", pattern=ID_SAFE_RE, label="امکانات")
    name_res = validate_required_text(data.get("name"), "نام امکانات", min_len=2, max_len=100)
    if not name_res.valid:
        raise AdminPanelError(name_res.message, field="name")
    is_standard = bool(data.get("is_standard", True))
    try:
        order = int(data.get("display_order") or 0)
    except (TypeError, ValueError):
        order = 0
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO facilities (id, name, is_standard, display_order, is_active) VALUES (%s, %s, %s, %s, TRUE)",
                    [fid, name_res.normalized, is_standard, order],
                )
            log_admin_activity(actor, f"ایجاد امکانات «{name_res.normalized}»", target_type="facility", target_id=fid)
    except IntegrityError as exc:
        raise AdminPanelError("شناسه یا نام امکانات تکراری است.", status_code=409, code="duplicate_entry") from exc
    return {"id": fid, "name": name_res.normalized, "is_standard": is_standard, "display_order": order, "is_active": True}


def update_super_facility(actor: User, facility_id: str, data: Mapping[str, Any]) -> dict[str, Any]:
    fid = str(facility_id or "").strip()
    if not fid:
        raise AdminPanelError("شناسه امکانات الزامی است.", field="id")
    assignments: list[str] = []
    params: list[Any] = []
    if "name" in data:
        res = validate_required_text(data.get("name"), "نام امکانات", min_len=2, max_len=100)
        if not res.valid:
            raise AdminPanelError(res.message, field="name")
        assignments.append("name = %s")
        params.append(res.normalized)
    if "is_standard" in data:
        if not isinstance(data["is_standard"], bool):
            raise AdminPanelError("مقدار is_standard باید boolean باشد.", field="is_standard")
        assignments.append("is_standard = %s")
        params.append(data["is_standard"])
    if "display_order" in data:
        try:
            assignments.append("display_order = %s")
            params.append(int(data["display_order"]))
        except (TypeError, ValueError) as exc:
            raise AdminPanelError("ترتیب نمایش نامعتبر است.", field="display_order") from exc
    if "is_active" in data:
        if not isinstance(data["is_active"], bool):
            raise AdminPanelError("مقدار is_active باید boolean باشد.", field="is_active")
        assignments.append("is_active = %s")
        params.append(data["is_active"])
    if not assignments:
        raise AdminPanelError("هیچ فیلدی برای ویرایش ارسال نشده است.", code="no_changes")
    params.append(fid)
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    f"UPDATE facilities SET {', '.join(assignments)} WHERE id = %s RETURNING id, name, is_active",
                    params,
                )
                row = cursor.fetchone()
                if row is None:
                    raise AdminPanelError("امکانات یافت نشد.", status_code=404, code="not_found")
            safe_fields = sorted(k for k in ("name", "is_standard", "display_order", "is_active") if k in data)
            log_admin_activity(actor, f"ویرایش امکانات «{row[1]}»", target_type="facility", target_id=fid, metadata={"fields": safe_fields, "name": str(row[1]), "is_active": bool(row[2])})
    except IntegrityError as exc:
        raise AdminPanelError("نام امکانات تکراری است.", status_code=409, code="duplicate_entry") from exc
    return {"id": str(row[0]), "name": str(row[1]), "is_active": bool(row[2])}


# ---------------------------------------------------------------------------
# Filterable Audit Logs
# ---------------------------------------------------------------------------

def list_super_activity_logs(
    *,
    search: str = "",
    target_type: str = "",
    date_from: str = "",
    date_to: str = "",
    page: object = 1,
    page_size: object = 30,
) -> dict[str, Any]:
    page_num, size, offset = _parse_pagination(page, page_size, default_size=30)
    clauses = ["1 = 1"]
    params: list[Any] = []

    if search:
        like_q = f"%{str(search).strip()}%"
        clauses.append("(actor_display_name ILIKE %s OR action ILIKE %s OR target_id ILIKE %s)")
        params.extend([like_q, like_q, like_q])
    if target_type:
        clauses.append("target_type = %s")
        params.append(str(target_type).strip()[:60])
    d_from = _parse_optional_date(date_from, field="date_from")
    if d_from:
        clauses.append("created_at >= %s::date")
        params.append(d_from)
    d_to = _parse_optional_date(date_to, field="date_to")
    if d_to:
        clauses.append("created_at < (%s::date + INTERVAL '1 day')")
        params.append(d_to)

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
