"""Database-backed Club Manager services for SPORTLINK.

Security invariants:
- Every query is strictly parameterized and uses explicit column lists (never ``SELECT *``).
- Ownership is always derived from the authenticated ``user_id`` via
  ``clubs.manager_user_id = %s AND deleted_at IS NULL``. Client-supplied club IDs
  are never trusted to widen access; if supplied and mismatched, HTTP 403 is raised.
- Minor info (description, socials, website, location hint), sports, facilities,
  operating hours, and existing image metadata update immediately and record
  ``club_edit_history``.
- Identity/critical fields (``name``, ``fullAddress``, ``phone``, ``priceInfo``,
  ``customFacility``) always go through ``club_change_requests`` for admin review.
- Binary image uploads are NOT faked when no object storage backend is configured.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
import re
from typing import Any, Mapping, Sequence
from urllib.parse import urlparse
import uuid

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.core.validators import validate_required_text

WEEK_DAYS: tuple[str, ...] = ("sat", "sun", "mon", "tue", "wed", "thu", "fri")
TIME_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
HANDLE_RE = re.compile(r"^@?[A-Za-z0-9._]{2,99}$")
PHONE_RE = re.compile(r"^[0-9+\-\s()]{6,40}$")

ALLOWED_MINOR_FIELDS = frozenset(
    {
        "short_description",
        "description",
        "website_url",
        "instagram_handle",
        "telegram_handle",
        "location_hint",
    }
)

CHANGE_REQUEST_FIELD_LABELS: dict[str, str] = {
    "name": "نام باشگاه",
    "fullAddress": "آدرس مجموعه",
    "phone": "شماره تماس",
    "priceInfo": "قیمت / تعرفه",
    "customFacility": "امکانات سفارشی جدید",
}

CHANGE_REQUEST_STATUS_LABELS: dict[str, str] = {
    "pending": "در انتظار بررسی",
    "approved": "تأیید شده",
    "rejected": "رد شده",
}

EDIT_TYPE_LABELS: dict[str, str] = {
    "instant": "فوری",
    "approval_required": "نیازمند تأیید",
}

CLUB_STATUS_LABELS: dict[str, str] = {
    "pending": "در انتظار تأیید",
    "published": "منتشرشده",
    "rejected": "ردشده",
    "archived": "بایگانی‌شده",
}


class ManagerFeatureError(Exception):
    """Domain error with HTTP status code and machine-readable code."""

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


def _parse_uuid(raw_value: object, *, field_name: str = "id") -> str:
    text = str(raw_value or "").strip()
    try:
        return str(uuid.UUID(text))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ManagerFeatureError(
            "شناسه ارسال‌شده معتبر نیست.",
            status_code=400,
            code="invalid_identifier",
            field=field_name,
        ) from exc


def _validate_safe_url(raw: object, *, field_name: str = "website_url") -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    if len(text) > 500:
        raise ManagerFeatureError(
            "نشانی وب‌سایت بیش از حد طولانی است.",
            status_code=400,
            code="url_too_long",
            field=field_name,
        )
    if not text.startswith(("http://", "https://")):
        text = f"https://{text}" if "://" not in text else text
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or "." not in parsed.netloc:
        raise ManagerFeatureError(
            "نشانی وب‌سایت باید یک لینک معتبر http یا https باشد.",
            status_code=400,
            code="invalid_url",
            field=field_name,
        )
    return text


def _validate_handle(raw: object, *, field_name: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    if not HANDLE_RE.match(text):
        raise ManagerFeatureError(
            "شناسه شبکه اجتماعی معتبر نیست.",
            status_code=400,
            code="invalid_handle",
            field=field_name,
        )
    return text.lstrip("@")


def _iso_or_none(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _format_time(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, time):
        return value.strftime("%H:%M")
    text = str(value).strip()
    if len(text) >= 5 and ":" in text:
        return text[:5]
    return text


def _resolve_owned_club_row(user_id: str, *, requested_club_id: str | None = None) -> tuple[Any, ...]:
    """Fetch the single non-deleted club owned by `user_id` or raise 403/404."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                c.id,
                c.legacy_key,
                c.slug,
                c.name,
                c.club_type_id,
                ct.name,
                c.city_id,
                ci.name,
                c.neighborhood_id,
                n.name,
                c.short_address,
                c.full_address,
                c.location_hint,
                c.short_description,
                c.description,
                c.has_price,
                c.price_min_toman,
                c.price_max_toman,
                c.price_label,
                c.phone,
                c.website_url,
                c.instagram_handle,
                c.telegram_handle,
                c.status,
                c.rejection_reason,
                c.is_featured,
                c.views_count,
                c.search_impressions,
                c.phone_clicks,
                c.published_at,
                c.updated_at,
                c.created_at
            FROM clubs c
            INNER JOIN club_types ct ON ct.id = c.club_type_id
            INNER JOIN cities ci ON ci.id = c.city_id
            INNER JOIN neighborhoods n ON n.city_id = c.city_id AND n.id = c.neighborhood_id
            WHERE c.manager_user_id = %s AND c.deleted_at IS NULL
            ORDER BY c.created_at ASC
            LIMIT 1
            """,
            [str(user_id)],
        )
        row = cursor.fetchone()

    if row is None:
        raise ManagerFeatureError(
            "هیچ باشگاه فعالی به حساب کاربری شما متصل نشده است.",
            status_code=404,
            code="managed_club_not_found",
        )

    owned_id = str(row[0])
    owned_legacy = str(row[1]) if row[1] else None
    owned_slug = str(row[2]) if row[2] else None
    if requested_club_id is not None:
        clean_req = str(requested_club_id).strip()
        if clean_req and clean_req not in {owned_id, owned_legacy, owned_slug}:
            raise ManagerFeatureError(
                "شما مجاز به مشاهده یا ویرایش اطلاعات باشگاه‌های دیگر نیستید.",
                status_code=403,
                code="club_access_denied",
            )
    return row


def _lock_owned_club_row(cursor: Any, club_id: str, user_id: str) -> None:
    """Re-verify ownership under row lock inside a transaction to prevent revoke TOCTOU races."""
    cursor.execute(
        """
        SELECT id
        FROM clubs
        WHERE id = %s AND manager_user_id = %s AND deleted_at IS NULL
        FOR UPDATE
        """,
        [club_id, str(user_id)],
    )
    if cursor.fetchone() is None:
        raise ManagerFeatureError(
            "شما مجوز ویرایش این باشگاه را ندارید.",
            status_code=403,
            code="club_access_denied",
        )


def _fetch_club_relations(club_id: str) -> dict[str, Any]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT s.id, s.name
            FROM club_sports cs
            INNER JOIN sports s ON s.id = cs.sport_id
            WHERE cs.club_id = %s
            ORDER BY s.name ASC
            """,
            [club_id],
        )
        sports = [{"id": str(r[0]), "name": str(r[1])} for r in cursor.fetchall()]

        cursor.execute(
            """
            SELECT f.id, f.name, f.is_standard
            FROM club_facilities cf
            INNER JOIN facilities f ON f.id = cf.facility_id
            WHERE cf.club_id = %s
            ORDER BY f.display_order ASC, f.name ASC
            """,
            [club_id],
        )
        facilities = [
            {"id": str(r[0]), "name": str(r[1]), "is_standard": bool(r[2])}
            for r in cursor.fetchall()
        ]

        cursor.execute(
            """
            SELECT id, image_url, alt_text, sort_order, is_primary, file_id, created_at
            FROM club_images
            WHERE club_id = %s
            ORDER BY sort_order ASC, created_at ASC
            """,
            [club_id],
        )
        images = [
            {
                "id": str(r[0]),
                "url": str(r[1]),
                "alt_text": str(r[2] or ""),
                "sort_order": int(r[3]),
                "is_primary": bool(r[4]),
                "has_stored_file": r[5] is not None,
                "created_at": _iso_or_none(r[6]),
            }
            for r in cursor.fetchall()
        ]

        cursor.execute(
            """
            SELECT day_of_week, is_closed, open_time, close_time, note
            FROM club_operating_hours
            WHERE club_id = %s
            """,
            [club_id],
        )
        hours_map: dict[str, dict[str, Any]] = {}
        for r in cursor.fetchall():
            day = str(r[0])
            hours_map[day] = {
                "day": day,
                "is_closed": bool(r[1]),
                "open_time": _format_time(r[2]),
                "close_time": _format_time(r[3]),
                "note": str(r[4] or ""),
            }
        hours = [
            hours_map.get(
                day,
                {"day": day, "is_closed": False, "open_time": None, "close_time": None, "note": ""},
            )
            for day in WEEK_DAYS
        ]

        cursor.execute(
            """
            SELECT COUNT(*)
            FROM club_change_requests
            WHERE club_id = %s AND status = 'pending'
            """,
            [club_id],
        )
        pending_row = cursor.fetchone()
        pending_count = int(pending_row[0]) if pending_row else 0

    return {
        "sports": sports,
        "facilities": facilities,
        "images": images,
        "hours": hours,
        "pending_changes_count": pending_count,
    }


def _record_edit_history(
    club_id: str,
    actor_user_id: str,
    edit_type: str,
    detail: str,
    related_change_request_id: str | None = None,
) -> None:
    safe_type = edit_type if edit_type in {"instant", "approval_required"} else "instant"
    safe_detail = str(detail or "").strip()[:300]
    if not safe_detail:
        return
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO club_edit_history
                (club_id, actor_user_id, edit_type, detail, related_change_request_id)
            VALUES (%s, %s, %s, %s, %s)
            """,
            [club_id, actor_user_id, safe_type, safe_detail, related_change_request_id],
        )


def _create_manager_notification(
    recipient_user_id: str,
    title: str,
    message: str,
    *,
    notif_type: str = "system",
    target_link: str = "/pages/manager-dashboard.html",
) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO notifications
                (recipient_user_id, type, title, message, target_link, created_by_user_id)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            [
                recipient_user_id,
                notif_type,
                str(title)[:200],
                str(message),
                target_link,
                recipient_user_id,
            ],
        )


def _serialize_managed_club(row: tuple[Any, ...], rels: dict[str, Any]) -> dict[str, Any]:
    status_key = str(row[23])
    return {
        "id": str(row[0]),
        "legacy_key": str(row[1]) if row[1] else None,
        "slug": str(row[2]),
        "name": str(row[3]),
        "type": {"id": int(row[4]), "name": str(row[5])},
        "city": {"id": int(row[6]), "name": str(row[7])},
        "neighborhood": {"id": int(row[8]), "name": str(row[9])},
        "short_address": str(row[10] or ""),
        "full_address": str(row[11] or ""),
        "location_hint": str(row[12] or ""),
        "short_description": str(row[13] or ""),
        "description": str(row[14] or ""),
        "price": {
            "has_price": bool(row[15]),
            "min_toman": int(row[16]) if row[16] is not None else None,
            "max_toman": int(row[17]) if row[17] is not None else None,
            "label": str(row[18] or "استعلام قیمت"),
        },
        "phone": str(row[19] or ""),
        "website_url": str(row[20] or ""),
        "instagram_handle": str(row[21] or ""),
        "telegram_handle": str(row[22] or ""),
        "status": status_key,
        "status_label": CLUB_STATUS_LABELS.get(status_key, status_key),
        "rejection_reason": str(row[24] or ""),
        "is_featured": bool(row[25]),
        "metrics": {
            "views_count": int(row[26] or 0),
            "search_impressions": int(row[27] or 0),
            "phone_clicks": int(row[28] or 0),
            "pending_changes_count": rels["pending_changes_count"],
        },
        "sports": rels["sports"],
        "facilities": rels["facilities"],
        "images": rels["images"],
        "hours": rels["hours"],
        "published_at": _iso_or_none(row[29]),
        "updated_at": _iso_or_none(row[30]),
        "created_at": _iso_or_none(row[31]),
    }


def get_managed_club_for_user(
    user_id: str,
    *,
    requested_club_id: str | None = None,
) -> dict[str, Any]:
    """Return full details and live aggregate metrics for the manager's owned club."""
    row = _resolve_owned_club_row(user_id, requested_club_id=requested_club_id)
    rels = _fetch_club_relations(str(row[0]))
    return _serialize_managed_club(row, rels)


def parse_minor_club_update(data: object) -> dict[str, Any]:
    if not isinstance(data, Mapping):
        raise ManagerFeatureError(
            "بدنه درخواست باید یک شیء معتبر JSON باشد.",
            status_code=400,
            code="invalid_body",
        )

    forbidden = sorted(set(str(k) for k in data.keys()) - ALLOWED_MINOR_FIELDS - {"club_id"})
    if forbidden:
        raise ManagerFeatureError(
            "برخی فیلدها برای ویرایش فوری مجاز نیستند یا نیازمند ارسال درخواست تغییر به ادمین هستند.",
            status_code=400,
            code="field_requires_approval_or_forbidden",
            field=forbidden[0],
        )

    cleaned: dict[str, Any] = {}
    if "short_description" in data:
        val = str(data.get("short_description") or "").strip()
        if len(val) > 300:
            raise ManagerFeatureError(
                "معرفی کوتاه نباید بیش از ۳۰۰ کاراکتر باشد.",
                status_code=400,
                code="max_length_exceeded",
                field="short_description",
            )
        cleaned["short_description"] = val

    if "description" in data:
        val = str(data.get("description") or "").strip()
        if len(val) > 5000:
            raise ManagerFeatureError(
                "توضیحات کامل نباید بیش از ۵۰۰۰ کاراکتر باشد.",
                status_code=400,
                code="max_length_exceeded",
                field="description",
            )
        cleaned["description"] = val

    if "location_hint" in data:
        val = str(data.get("location_hint") or "").strip()
        if len(val) > 250:
            raise ManagerFeatureError(
                "راهنمای دسترسی نباید بیش از ۲۵۰ کاراکتر باشد.",
                status_code=400,
                code="max_length_exceeded",
                field="location_hint",
            )
        cleaned["location_hint"] = val

    if "website_url" in data:
        cleaned["website_url"] = _validate_safe_url(data.get("website_url"), field_name="website_url")

    if "instagram_handle" in data:
        cleaned["instagram_handle"] = _validate_handle(
            data.get("instagram_handle"),
            field_name="instagram_handle",
        )

    if "telegram_handle" in data:
        cleaned["telegram_handle"] = _validate_handle(
            data.get("telegram_handle"),
            field_name="telegram_handle",
        )

    if not cleaned:
        raise ManagerFeatureError(
            "هیچ فیلد معتبری برای به‌روزرسانی ارسال نشده است.",
            status_code=400,
            code="empty_update",
        )
    return cleaned


def update_managed_club_info(user_id: str, data: Mapping[str, Any]) -> dict[str, Any]:
    requested_club_id = data.get("club_id") if isinstance(data, Mapping) else None
    row = _resolve_owned_club_row(
        user_id,
        requested_club_id=str(requested_club_id) if requested_club_id is not None else None,
    )
    club_id = str(row[0])
    cleaned = parse_minor_club_update(data)

    assignments = [f"{col} = %s" for col in cleaned.keys()]
    params: list[Any] = list(cleaned.values())
    params.extend([club_id, str(user_id)])

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                UPDATE clubs
                SET {", ".join(assignments)}, updated_at = NOW()
                WHERE id = %s AND manager_user_id = %s AND deleted_at IS NULL
                """,
                params,
            )
            if cursor.rowcount == 0:
                raise ManagerFeatureError(
                    "شما مجوز ویرایش این باشگاه را ندارید.",
                    status_code=403,
                    code="club_access_denied",
                )
        _record_edit_history(
            club_id,
            str(user_id),
            "instant",
            "ویرایش اطلاعات معرفی و ارتباطی باشگاه",
        )

    return get_managed_club_for_user(user_id)


def update_managed_club_sports_facilities(user_id: str, data: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(data, Mapping):
        raise ManagerFeatureError("بدنه درخواست نامعتبر است.", status_code=400, code="invalid_body")

    requested_club_id = data.get("club_id")
    row = _resolve_owned_club_row(
        user_id,
        requested_club_id=str(requested_club_id) if requested_club_id is not None else None,
    )
    club_id = str(row[0])

    raw_sports = data.get("sport_ids")
    raw_facilities = data.get("facility_ids")
    if raw_sports is not None and not isinstance(raw_sports, list):
        raise ManagerFeatureError("فهرست رشته‌های ورزشی باید آرایه باشد.", field="sport_ids")
    if raw_facilities is not None and not isinstance(raw_facilities, list):
        raise ManagerFeatureError("فهرست امکانات باید آرایه باشد.", field="facility_ids")
    if raw_sports is None and raw_facilities is None:
        raise ManagerFeatureError("رشته‌ها یا امکانات موردنظر را ارسال کنید.", code="empty_update")

    sport_ids = list(dict.fromkeys(str(s).strip() for s in (raw_sports or []) if str(s).strip()))
    facility_ids = list(
        dict.fromkeys(str(f).strip() for f in (raw_facilities or []) if str(f).strip())
    )

    if len(sport_ids) > 100 or len(facility_ids) > 100:
        raise ManagerFeatureError("تعداد موارد انتخاب‌شده بیش از حد مجاز است.")

    with transaction.atomic():
        with connection.cursor() as cursor:
            _lock_owned_club_row(cursor, club_id, user_id)
            if raw_sports is not None:
                if sport_ids:
                    placeholders = ", ".join(["%s"] * len(sport_ids))
                    cursor.execute(
                        f"SELECT id FROM sports WHERE is_active = TRUE AND id IN ({placeholders})",
                        sport_ids,
                    )
                    valid_sports = {str(r[0]) for r in cursor.fetchall()}
                    invalid_sports = [s for s in sport_ids if s not in valid_sports]
                    if invalid_sports:
                        raise ManagerFeatureError(
                            "یک یا چند رشته ورزشی انتخاب‌شده نامعتبر یا غیرفعال است.",
                            status_code=400,
                            code="invalid_sport_id",
                            field="sport_ids",
                        )
                cursor.execute("DELETE FROM club_sports WHERE club_id = %s", [club_id])
                for sid in sport_ids:
                    cursor.execute(
                        "INSERT INTO club_sports (club_id, sport_id) VALUES (%s, %s)",
                        [club_id, sid],
                    )

            if raw_facilities is not None:
                if facility_ids:
                    placeholders = ", ".join(["%s"] * len(facility_ids))
                    cursor.execute(
                        f"SELECT id FROM facilities WHERE is_active = TRUE AND id IN ({placeholders})",
                        facility_ids,
                    )
                    valid_facs = {str(r[0]) for r in cursor.fetchall()}
                    invalid_facs = [f for f in facility_ids if f not in valid_facs]
                    if invalid_facs:
                        raise ManagerFeatureError(
                            "یک یا چند مورد از امکانات انتخاب‌شده نامعتبر یا غیرفعال است.",
                            status_code=400,
                            code="invalid_facility_id",
                            field="facility_ids",
                        )
                cursor.execute("DELETE FROM club_facilities WHERE club_id = %s", [club_id])
                for fid in facility_ids:
                    cursor.execute(
                        "INSERT INTO club_facilities (club_id, facility_id) VALUES (%s, %s)",
                        [club_id, fid],
                    )

            cursor.execute("UPDATE clubs SET updated_at = NOW() WHERE id = %s", [club_id])

        _record_edit_history(
            club_id,
            str(user_id),
            "instant",
            "به‌روزرسانی رشته‌های ورزشی و امکانات باشگاه",
        )

    return get_managed_club_for_user(user_id)


def update_managed_club_hours(user_id: str, data: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(data, Mapping):
        raise ManagerFeatureError("بدنه درخواست نامعتبر است.", status_code=400, code="invalid_body")

    requested_club_id = data.get("club_id")
    row = _resolve_owned_club_row(
        user_id,
        requested_club_id=str(requested_club_id) if requested_club_id is not None else None,
    )
    club_id = str(row[0])

    raw_hours = data.get("hours")
    if not isinstance(raw_hours, list) or not raw_hours:
        raise ManagerFeatureError(
            "فهرست ساعات فعالیت نامعتبر است.",
            status_code=400,
            code="invalid_hours",
            field="hours",
        )

    normalized: dict[str, tuple[bool, str | None, str | None, str]] = {}
    for item in raw_hours:
        if not isinstance(item, Mapping):
            raise ManagerFeatureError("ساختار یکی از روزها نامعتبر است.", field="hours")
        day = str(item.get("day") or "").strip().lower()
        if day not in WEEK_DAYS:
            raise ManagerFeatureError(f"روز هفته نامعتبر است: {day}", field="hours")

        is_closed = bool(item.get("is_closed", False))
        open_raw = str(item.get("open_time") or "").strip()
        close_raw = str(item.get("close_time") or "").strip()
        note = str(item.get("note") or "").strip()[:250]

        if open_raw.lower() == "closed" or close_raw.lower() == "closed":
            is_closed = True

        if is_closed:
            normalized[day] = (True, None, None, note)
            continue

        if not TIME_HHMM_RE.match(open_raw) or not TIME_HHMM_RE.match(close_raw):
            raise ManagerFeatureError(
                "ساعت شروع و پایان باید در قالب HH:MM باشند.",
                status_code=400,
                code="invalid_time_format",
                field="hours",
            )
        if close_raw <= open_raw:
            raise ManagerFeatureError(
                "ساعت پایان باید بعد از ساعت شروع باشد.",
                status_code=400,
                code="invalid_time_range",
                field="hours",
            )
        normalized[day] = (False, f"{open_raw}:00", f"{close_raw}:00", note)

    with transaction.atomic():
        with connection.cursor() as cursor:
            _lock_owned_club_row(cursor, club_id, user_id)
            for day, (is_closed, open_t, close_t, note) in normalized.items():
                cursor.execute(
                    """
                    INSERT INTO club_operating_hours
                        (club_id, day_of_week, is_closed, open_time, close_time, note)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (club_id, day_of_week) DO UPDATE
                    SET
                        is_closed = EXCLUDED.is_closed,
                        open_time = EXCLUDED.open_time,
                        close_time = EXCLUDED.close_time,
                        note = EXCLUDED.note
                    """,
                    [club_id, day, is_closed, open_t, close_t, note],
                )
            cursor.execute("UPDATE clubs SET updated_at = NOW() WHERE id = %s", [club_id])

        _record_edit_history(club_id, str(user_id), "instant", "به‌روزرسانی ساعات فعالیت باشگاه")

    return get_managed_club_for_user(user_id)


# ---------------------------------------------------------------------------
# Images metadata management (binary uploads blocked with HTTP 501 until storage exists)
# ---------------------------------------------------------------------------

def list_managed_club_images(user_id: str) -> list[dict[str, Any]]:
    row = _resolve_owned_club_row(user_id)
    rels = _fetch_club_relations(str(row[0]))
    return rels["images"]


def set_primary_managed_club_image(user_id: str, image_id: str) -> list[dict[str, Any]]:
    row = _resolve_owned_club_row(user_id)
    club_id = str(row[0])
    img_uuid = _parse_uuid(image_id, field_name="image_id")

    with transaction.atomic():
        with connection.cursor() as cursor:
            _lock_owned_club_row(cursor, club_id, user_id)
            cursor.execute(
                "SELECT id FROM club_images WHERE id = %s AND club_id = %s FOR UPDATE",
                [img_uuid, club_id],
            )
            if cursor.fetchone() is None:
                raise ManagerFeatureError(
                    "تصویر موردنظر یافت نشد یا متعلق به باشگاه شما نیست.",
                    status_code=404,
                    code="image_not_found",
                )
            cursor.execute(
                "UPDATE club_images SET is_primary = FALSE WHERE club_id = %s AND is_primary = TRUE",
                [club_id],
            )
            cursor.execute(
                "UPDATE club_images SET is_primary = TRUE WHERE id = %s AND club_id = %s",
                [img_uuid, club_id],
            )
        _record_edit_history(club_id, str(user_id), "instant", "تغییر تصویر اصلی باشگاه")

    return _fetch_club_relations(club_id)["images"]


def reorder_managed_club_images(user_id: str, ordered_ids: object) -> list[dict[str, Any]]:
    if not isinstance(ordered_ids, list) or not ordered_ids:
        raise ManagerFeatureError("ترتیب تصاویر نامعتبر است.", field="image_ids")

    row = _resolve_owned_club_row(user_id)
    club_id = str(row[0])
    parsed_ids = [_parse_uuid(item, field_name="image_ids") for item in ordered_ids]
    if len(set(parsed_ids)) != len(parsed_ids):
        raise ManagerFeatureError("شناسه‌های تکراری در ترتیب تصاویر مجاز نیست.", field="image_ids")

    with transaction.atomic():
        with connection.cursor() as cursor:
            _lock_owned_club_row(cursor, club_id, user_id)
            cursor.execute("SELECT id FROM club_images WHERE club_id = %s FOR UPDATE", [club_id])
            existing = {str(r[0]) for r in cursor.fetchall()}
            if set(parsed_ids) != existing:
                raise ManagerFeatureError(
                    "فهرست ترتیب تصاویر با گالری باشگاه شما مطابقت ندارد.",
                    status_code=400,
                    code="image_list_mismatch",
                    field="image_ids",
                )
            for idx, img_id in enumerate(parsed_ids):
                cursor.execute(
                    "UPDATE club_images SET sort_order = %s WHERE id = %s AND club_id = %s",
                    [idx, img_id, club_id],
                )
        _record_edit_history(club_id, str(user_id), "instant", "مرتب‌سازی ترتیب تصاویر باشگاه")

    return _fetch_club_relations(club_id)["images"]


def delete_managed_club_image(user_id: str, image_id: str) -> list[dict[str, Any]]:
    row = _resolve_owned_club_row(user_id)
    club_id = str(row[0])
    img_uuid = _parse_uuid(image_id, field_name="image_id")

    with transaction.atomic():
        with connection.cursor() as cursor:
            _lock_owned_club_row(cursor, club_id, user_id)
            cursor.execute(
                "SELECT id, is_primary FROM club_images WHERE club_id = %s ORDER BY sort_order ASC, created_at ASC FOR UPDATE",
                [club_id],
            )
            all_images = [(str(r[0]), bool(r[1])) for r in cursor.fetchall()]
            target = next((item for item in all_images if item[0] == img_uuid), None)
            if target is None:
                raise ManagerFeatureError(
                    "تصویر موردنظر یافت نشد یا متعلق به باشگاه شما نیست.",
                    status_code=404,
                    code="image_not_found",
                )
            if len(all_images) <= 1:
                raise ManagerFeatureError(
                    "حذف آخرین تصویر باشگاه مجاز نیست.",
                    status_code=409,
                    code="last_image_protected",
                )

            cursor.execute(
                "DELETE FROM club_images WHERE id = %s AND club_id = %s",
                [img_uuid, club_id],
            )
            if target[1]:
                remaining_id = next(item[0] for item in all_images if item[0] != img_uuid)
                cursor.execute(
                    "UPDATE club_images SET is_primary = TRUE WHERE id = %s AND club_id = %s",
                    [remaining_id, club_id],
                )
        _record_edit_history(club_id, str(user_id), "instant", "حذف یک تصویر از گالری باشگاه")

    return _fetch_club_relations(club_id)["images"]


# ---------------------------------------------------------------------------
# Change Requests (approval required) & Edit History
# ---------------------------------------------------------------------------

def _serialize_change_request_row(row: tuple[Any, ...]) -> dict[str, Any]:
    field_key = str(row[2])
    status_key = str(row[7])
    return {
        "id": str(row[0]),
        "club_id": str(row[1]),
        "field_key": field_key,
        "field_label": str(row[3] or CHANGE_REQUEST_FIELD_LABELS.get(field_key, field_key)),
        "old_value_text": str(row[4] or ""),
        "new_value_text": str(row[5] or ""),
        "proposed_payload": row[6] if isinstance(row[6], dict) else None,
        "status": status_key,
        "status_label": CHANGE_REQUEST_STATUS_LABELS.get(status_key, status_key),
        "review_reason": str(row[8] or ""),
        "reviewer_name": str(row[9] or "").strip(),
        "submitted_at": _iso_or_none(row[10]),
        "reviewed_at": _iso_or_none(row[11]),
    }


def list_managed_club_change_requests(user_id: str) -> list[dict[str, Any]]:
    row = _resolve_owned_club_row(user_id)
    club_id = str(row[0])

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                cr.id,
                cr.club_id,
                cr.field_key,
                cr.field_label,
                cr.old_value_text,
                cr.new_value_text,
                cr.proposed_payload,
                cr.status,
                cr.review_reason,
                COALESCE(NULLIF(TRIM(ru.first_name || ' ' || ru.last_name), ''), ''),
                cr.submitted_at,
                cr.reviewed_at
            FROM club_change_requests cr
            LEFT JOIN users ru ON ru.id = cr.reviewed_by_user_id
            WHERE cr.club_id = %s
            ORDER BY cr.submitted_at DESC
            LIMIT 100
            """,
            [club_id],
        )
        return [_serialize_change_request_row(r) for r in cursor.fetchall()]


def _parse_nonnegative_toman(raw: object, *, field_name: str) -> int | None:
    if raw is None or str(raw).strip() == "":
        return None
    try:
        dec = Decimal(str(raw).strip().replace(",", ""))
    except (InvalidOperation, ValueError) as exc:
        raise ManagerFeatureError("مبلغ تعرفه معتبر نیست.", field=field_name) from exc
    if dec < 0 or dec > Decimal("999999999999"):
        raise ManagerFeatureError("مبلغ تعرفه خارج از بازه مجاز است.", field=field_name)
    return int(dec)


def create_managed_club_change_request(user_id: str, data: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(data, Mapping):
        raise ManagerFeatureError("بدنه درخواست نامعتبر است.", status_code=400, code="invalid_body")

    requested_club_id = data.get("club_id")
    club_row = _resolve_owned_club_row(
        user_id,
        requested_club_id=str(requested_club_id) if requested_club_id is not None else None,
    )
    club_id = str(club_row[0])

    field_key = str(data.get("field_key") or "").strip()
    if field_key not in CHANGE_REQUEST_FIELD_LABELS:
        raise ManagerFeatureError(
            "فیلد انتخاب‌شده برای درخواست تغییر مجاز نیست.",
            status_code=400,
            code="invalid_field_key",
            field="field_key",
        )

    old_value_map = {
        "name": str(club_row[3] or ""),
        "fullAddress": str(club_row[11] or ""),
        "phone": str(club_row[19] or ""),
        "priceInfo": str(club_row[18] or "استعلام قیمت"),
        "customFacility": "—",
    }
    old_value_text = old_value_map[field_key]
    proposed_payload: dict[str, Any] | None = None

    if field_key == "name":
        res = validate_required_text(data.get("new_value_text"), "نام باشگاه", min_len=2, max_len=120)
        if not res.valid:
            raise ManagerFeatureError(res.message, field="new_value_text")
        new_value_text = res.normalized
    elif field_key == "fullAddress":
        res = validate_required_text(data.get("new_value_text"), "آدرس مجموعه", min_len=5, max_len=300)
        if not res.valid:
            raise ManagerFeatureError(res.message, field="new_value_text")
        new_value_text = res.normalized
    elif field_key == "phone":
        phone_text = str(data.get("new_value_text") or "").strip()
        if not PHONE_RE.match(phone_text):
            raise ManagerFeatureError(
                "شماره تماس واردشده معتبر نیست.",
                status_code=400,
                code="invalid_phone",
                field="new_value_text",
            )
        new_value_text = phone_text
    elif field_key == "customFacility":
        res = validate_required_text(data.get("new_value_text"), "عنوان امکان سفارشی", min_len=2, max_len=100)
        if not res.valid:
            raise ManagerFeatureError(res.message, field="new_value_text")
        new_value_text = res.normalized
    else:  # priceInfo
        raw_payload = data.get("proposed_payload")
        raw_label = str(data.get("new_value_text") or "").strip()
        if isinstance(raw_payload, Mapping):
            has_price = bool(raw_payload.get("has_price", False))
            price_min = _parse_nonnegative_toman(raw_payload.get("price_min_toman"), field_name="price_min_toman")
            price_max = _parse_nonnegative_toman(raw_payload.get("price_max_toman"), field_name="price_max_toman")
            price_label = str(raw_payload.get("price_label") or raw_label).strip()[:120]
            if has_price:
                if price_min is None:
                    raise ManagerFeatureError(
                        "در صورت فعال بودن تعرفه عددی، حداقل قیمت الزامی است.",
                        field="price_min_toman",
                    )
                if price_max is not None and price_max < price_min:
                    raise ManagerFeatureError(
                        "حداکثر قیمت نمی‌تواند کمتر از حداقل قیمت باشد.",
                        field="price_max_toman",
                    )
                if not price_label:
                    price_label = raw_label or f"{price_min:,} تومان"
            else:
                price_min = None
                price_max = None
                price_label = price_label or "استعلام قیمت"
            proposed_payload = {
                "has_price": has_price,
                "price_min_toman": price_min,
                "price_max_toman": price_max,
                "price_label": price_label,
            }
            new_value_text = price_label
        else:
            res = validate_required_text(raw_label, "قیمت / تعرفه", min_len=2, max_len=120)
            if not res.valid:
                raise ManagerFeatureError(res.message, field="new_value_text")
            new_value_text = res.normalized

    field_label = CHANGE_REQUEST_FIELD_LABELS[field_key]
    import json

    with transaction.atomic():
        with connection.cursor() as cursor:
            _lock_owned_club_row(cursor, club_id, user_id)
            cursor.execute(
                """
                SELECT id FROM club_change_requests
                WHERE club_id = %s
                  AND field_key = %s
                  AND status = 'pending'
                  AND LOWER(TRIM(new_value_text)) = LOWER(TRIM(%s))
                LIMIT 1
                """,
                [club_id, field_key, new_value_text],
            )
            if cursor.fetchone() is not None:
                raise ManagerFeatureError(
                    "درخواست مشابهی با وضعیت در انتظار بررسی برای این فیلد ثبت شده است.",
                    status_code=409,
                    code="duplicate_pending_change_request",
                )

            cursor.execute(
                """
                INSERT INTO club_change_requests
                    (club_id, requested_by_user_id, field_key, field_label,
                     old_value_text, new_value_text, proposed_payload, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, 'pending')
                RETURNING id, submitted_at
                """,
                [
                    club_id,
                    str(user_id),
                    field_key,
                    field_label,
                    old_value_text,
                    new_value_text,
                    json.dumps(proposed_payload) if proposed_payload is not None else None,
                ],
            )
            created_row = cursor.fetchone()
            req_id = str(created_row[0])
            submitted_at = _iso_or_none(created_row[1])

        _record_edit_history(
            club_id,
            str(user_id),
            "approval_required",
            f"ارسال درخواست تغییر «{field_label}» برای بررسی ادمین",
            related_change_request_id=req_id,
        )
        _create_manager_notification(
            str(user_id),
            f"درخواست تغییر «{field_label}» ثبت شد",
            "درخواست تغییر اطلاعات باشگاه شما در صف بررسی مدیران SPORTLINK قرار گرفت.",
        )

    return {
        "id": req_id,
        "club_id": club_id,
        "field_key": field_key,
        "field_label": field_label,
        "old_value_text": old_value_text,
        "new_value_text": new_value_text,
        "proposed_payload": proposed_payload,
        "status": "pending",
        "status_label": CHANGE_REQUEST_STATUS_LABELS["pending"],
        "review_reason": "",
        "reviewer_name": "",
        "submitted_at": submitted_at,
        "reviewed_at": None,
    }


def delete_pending_change_request(user_id: str, request_id: str) -> None:
    row = _resolve_owned_club_row(user_id)
    club_id = str(row[0])
    req_uuid = _parse_uuid(request_id, field_name="request_id")

    with transaction.atomic():
        with connection.cursor() as cursor:
            _lock_owned_club_row(cursor, club_id, user_id)
            cursor.execute(
                """
                SELECT field_label, status
                FROM club_change_requests
                WHERE id = %s AND club_id = %s
                FOR UPDATE
                """,
                [req_uuid, club_id],
            )
            existing = cursor.fetchone()
            if existing is None:
                raise ManagerFeatureError(
                    "درخواست تغییر یافت نشد یا متعلق به باشگاه شما نیست.",
                    status_code=404,
                    code="change_request_not_found",
                )
            if str(existing[1]) != "pending":
                raise ManagerFeatureError(
                    "فقط درخواست‌هایی که در انتظار بررسی هستند قابل لغو می‌باشند.",
                    status_code=409,
                    code="change_request_not_pending",
                )
            cursor.execute(
                "DELETE FROM club_change_requests WHERE id = %s AND club_id = %s AND status = 'pending'",
                [req_uuid, club_id],
            )
        _record_edit_history(
            club_id,
            str(user_id),
            "instant",
            f"لغو درخواست تغییر «{existing[0]}» پیش از بررسی ادمین",
        )


def list_managed_club_history(user_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
    row = _resolve_owned_club_row(user_id)
    club_id = str(row[0])
    safe_limit = max(1, min(int(limit or 50), 200))

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                h.id,
                h.edit_type,
                h.detail,
                h.related_change_request_id,
                COALESCE(NULLIF(TRIM(u.first_name || ' ' || u.last_name), ''), 'سامانه'),
                h.created_at
            FROM club_edit_history h
            LEFT JOIN users u ON u.id = h.actor_user_id
            WHERE h.club_id = %s
            ORDER BY h.created_at DESC
            LIMIT %s
            """,
            [club_id, safe_limit],
        )
        return [
            {
                "id": str(r[0]),
                "edit_type": str(r[1]),
                "edit_type_label": EDIT_TYPE_LABELS.get(str(r[1]), str(r[1])),
                "detail": str(r[2] or ""),
                "related_change_request_id": str(r[3]) if r[3] else None,
                "actor_name": str(r[4] or "سامانه"),
                "created_at": _iso_or_none(r[5]),
            }
            for r in cursor.fetchall()
        ]


# ---------------------------------------------------------------------------
# Aggregated Analytics (strictly real DB rows — never fabricated series)
# ---------------------------------------------------------------------------

def get_managed_club_analytics(user_id: str, *, period: str = "daily") -> dict[str, Any]:
    clean_period = str(period or "daily").strip().lower()
    if clean_period not in {"daily", "weekly", "monthly"}:
        raise ManagerFeatureError(
            "بازه زمانی آمار باید daily، weekly یا monthly باشد.",
            status_code=400,
            code="invalid_period",
            field="period",
        )

    club_row = _resolve_owned_club_row(user_id)
    club_id = str(club_row[0])
    today = timezone.now().date()

    with connection.cursor() as cursor:
        if clean_period == "daily":
            since = today - timedelta(days=29)
            cursor.execute(
                """
                SELECT
                    metric_date,
                    SUM(views_count),
                    SUM(search_impressions),
                    SUM(phone_clicks)
                FROM club_daily_metrics
                WHERE club_id = %s AND metric_date >= %s
                GROUP BY metric_date
                ORDER BY metric_date ASC
                """,
                [club_id, since],
            )
        elif clean_period == "weekly":
            since = today - timedelta(days=84)
            cursor.execute(
                """
                SELECT
                    DATE_TRUNC('week', metric_date)::date AS bucket,
                    SUM(views_count),
                    SUM(search_impressions),
                    SUM(phone_clicks)
                FROM club_daily_metrics
                WHERE club_id = %s AND metric_date >= %s
                GROUP BY bucket
                ORDER BY bucket ASC
                """,
                [club_id, since],
            )
        else:
            since = today - timedelta(days=365)
            cursor.execute(
                """
                SELECT
                    DATE_TRUNC('month', metric_date)::date AS bucket,
                    SUM(views_count),
                    SUM(search_impressions),
                    SUM(phone_clicks)
                FROM club_daily_metrics
                WHERE club_id = %s AND metric_date >= %s
                GROUP BY bucket
                ORDER BY bucket ASC
                """,
                [club_id, since],
            )
        rows = cursor.fetchall()

    series = [
        {
            "date": _iso_or_none(r[0]),
            "views": int(r[1] or 0),
            "search_impressions": int(r[2] or 0),
            "phone_clicks": int(r[3] or 0),
        }
        for r in rows
    ]

    return {
        "club_id": club_id,
        "period": clean_period,
        "totals": {
            "views_count": int(club_row[26] or 0),
            "search_impressions": int(club_row[27] or 0),
            "phone_clicks": int(club_row[28] or 0),
        },
        "has_time_series": len(series) > 0,
        "series": series,
    }
