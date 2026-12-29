"""Database-backed user feature services for SPORTLINK.

Covers:
- Profile read, allowlisted update, safe JSON export, avatar clear (and honest
  storage-unavailable guard when no object storage backend is configured)
- User favorite clubs & sports (strictly scoped to authenticated user)
- Club comparison (strictly max 2 slots per user, transactional slot allocation)
- Notifications & per-user read/delete states (including broadcast announcements)
- Club reports, management requests, and public contact messages

Security invariants:
- No ``SELECT *``; explicit public/owner column selection only.
- All SQL queries are strictly parameterized.
- Ownership (`user_id` / `reporter_user_id`) is always derived from the verified
  server-side session user, never from request bodies or query strings.
- Unknown or privileged fields (`role`, `is_active`, `deleted_at`, `mobile`, etc.)
  are never writable through user-facing endpoints.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence
import uuid

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.core.catalog import (
    InvalidIdentifier,
    _parse_uuid_identifier,
    serialize_club,
    _club_select_sql,
)
from apps.core.validators import (
    validate_email,
    validate_iranian_mobile,
    validate_required_text,
)

MAX_COMPARE_SLOTS = 2
MAX_IDENTIFIER_LENGTH = 200
MAX_BIO_LENGTH = 500
MAX_PROFILE_ALLOWED_FIELDS = frozenset(
    {"first_name", "last_name", "email", "bio", "notification_sound_enabled"}
)

REPORT_CATEGORY_LABELS: dict[str, str] = {
    "invalid_info": "اطلاعات نادرست",
    "invalid_phone": "شماره تماس نامعتبر",
    "closed_club": "تعطیلی یا فعالیت نداشتن باشگاه",
    "violation": "تخلف",
    "other": "سایر موارد",
}
REPORT_CATEGORY_FROM_LABEL: dict[str, str] = {
    label: key for key, label in REPORT_CATEGORY_LABELS.items()
}

REPORT_STATUS_LABELS: dict[str, str] = {
    "submitted": "ثبت‌شده",
    "in_review": "در حال بررسی",
    "needs_more_info": "نیازمند اطلاعات بیشتر",
    "resolved": "رسیدگی‌شده",
    "rejected": "ردشده",
}

MANAGEMENT_STATUS_LABELS: dict[str, str] = {
    "pending": "در انتظار بررسی",
    "needs_revision": "نیازمند اصلاح",
    "approved": "تأیید شده",
    "rejected": "رد شده",
}

NOTIFICATION_TYPE_LABELS: dict[str, str] = {
    "system": "اعلان‌های سیستمی",
    "management_request_status": "تغییر وضعیت درخواست مدیریت",
    "report_status": "تغییر وضعیت گزارش",
    "club_registration_status": "تغییر وضعیت درخواست ثبت باشگاه",
    "official_announcement": "اطلاعیه‌های رسمی SPORTLINK",
}
NOTIFICATION_TYPE_FROM_LABEL: dict[str, str] = {
    label: key for key, label in NOTIFICATION_TYPE_LABELS.items()
}


class UserFeatureError(Exception):
    """Domain error carrying explicit HTTP status code and machine-readable code."""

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


@dataclass(frozen=True)
class ProfileUpdatePayload:
    updates: dict[str, Any]


def _normalize_identifier(raw: object, label: str = "شناسه") -> str:
    value = str(raw or "").strip()
    if not value:
        raise UserFeatureError(f"{label} الزامی است.", status_code=400, code="invalid_identifier")
    if len(value) > MAX_IDENTIFIER_LENGTH:
        raise UserFeatureError(
            f"{label} نباید بیشتر از {MAX_IDENTIFIER_LENGTH} کاراکتر باشد.",
            status_code=400,
            code="invalid_identifier",
        )
    return value


def _parse_strict_uuid(raw: object, label: str = "شناسه") -> str:
    clean = _normalize_identifier(raw, label)
    try:
        parsed = uuid.UUID(clean)
    except ValueError as exc:
        raise UserFeatureError(
            f"{label} معتبر نیست.",
            status_code=400,
            code="invalid_identifier",
        ) from exc
    return str(parsed)


def _normalize_report_category(raw: object) -> str:
    text = str(raw or "").strip()
    if text in REPORT_CATEGORY_LABELS:
        return text
    if text in REPORT_CATEGORY_FROM_LABEL:
        return REPORT_CATEGORY_FROM_LABEL[text]
    raise UserFeatureError(
        "دسته‌بندی گزارش معتبر نیست.",
        status_code=400,
        code="invalid_category",
        field="category",
    )


def _normalize_notification_type_filter(raw: object) -> str | None:
    text = str(raw or "").strip()
    if not text or text == "all":
        return None
    if text in NOTIFICATION_TYPE_LABELS:
        return text
    if text in NOTIFICATION_TYPE_FROM_LABEL:
        return NOTIFICATION_TYPE_FROM_LABEL[text]
    raise UserFeatureError(
        "نوع اعلان برای فیلتر معتبر نیست.",
        status_code=400,
        code="invalid_notification_type",
        field="type",
    )


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None and hasattr(value, "isoformat") else None


def resolve_published_club_id(identifier: object) -> tuple[str, str]:
    """Resolve UUID, legacy_key, or slug to ``(club_uuid, club_name)`` for published clubs."""
    clean = _normalize_identifier(identifier, "شناسه باشگاه")
    try:
        parsed_uuid = _parse_uuid_identifier(clean)
    except InvalidIdentifier as exc:
        raise UserFeatureError(exc.message, status_code=400, code="invalid_identifier") from exc

    with connection.cursor() as cursor:
        if parsed_uuid is not None:
            cursor.execute(
                """
                SELECT id, name
                FROM clubs
                WHERE id = %s AND status = 'published' AND deleted_at IS NULL
                LIMIT 1
                """,
                [str(parsed_uuid)],
            )
        else:
            cursor.execute(
                """
                SELECT id, name
                FROM clubs
                WHERE (legacy_key = %s OR slug = %s)
                  AND status = 'published'
                  AND deleted_at IS NULL
                LIMIT 1
                """,
                [clean, clean],
            )
        row = cursor.fetchone()
    if row is None:
        raise UserFeatureError(
            "باشگاه انتخاب‌شده یافت نشد یا هنوز منتشر نشده است.",
            status_code=404,
            code="club_not_found",
        )
    return str(row[0]), str(row[1])


def resolve_active_sport_id(identifier: object) -> tuple[str, str]:
    """Resolve active sport id or name to ``(sport_id, sport_name)``."""
    clean = _normalize_identifier(identifier, "شناسه رشته ورزشی")
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, name
            FROM sports
            WHERE (id = %s OR name = %s) AND is_active = TRUE
            LIMIT 1
            """,
            [clean, clean],
        )
        row = cursor.fetchone()
    if row is None:
        raise UserFeatureError(
            "رشته ورزشی انتخاب‌شده یافت نشد.",
            status_code=404,
            code="sport_not_found",
        )
    return str(row[0]), str(row[1])


def _fetch_serialized_clubs_by_ids(club_ids: Sequence[str]) -> list[dict[str, Any]]:
    """Fetch full public serialized club dicts preserving the order of ``club_ids``."""
    if not club_ids:
        return []
    unique_ids = list(dict.fromkeys(str(cid) for cid in club_ids if cid))
    sql = (
        f"{_club_select_sql()} "
        "WHERE c.id = ANY(%s::uuid[]) AND c.status = 'published' AND c.deleted_at IS NULL"
    )
    with connection.cursor() as cursor:
        cursor.execute(sql, [unique_ids])
        columns = [col[0] for col in cursor.description]
        rows = [serialize_club(dict(zip(columns, row))) for row in cursor.fetchall()]

    by_uuid = {str(item["id"]): item for item in rows}
    return [by_uuid[cid] for cid in unique_ids if cid in by_uuid]


def _serialize_sport_summary(row_dict: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row_dict["id"]),
        "category_id": str(row_dict["category_id"]),
        "category_name": str(row_dict.get("category_name") or ""),
        "name": str(row_dict["name"]),
        "short_summary": str(row_dict.get("short_summary") or ""),
        "description": str(row_dict.get("description") or ""),
        "image_url": str(row_dict.get("image_url") or ""),
    }


def _fetch_sports_by_ids(sport_ids: Sequence[str]) -> list[dict[str, Any]]:
    if not sport_ids:
        return []
    unique_ids = list(dict.fromkeys(str(sid) for sid in sport_ids if sid))
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
              s.id,
              s.category_id,
              sc.name AS category_name,
              s.name,
              s.short_summary,
              s.description,
              s.image_url
            FROM sports s
            JOIN sports_categories sc ON sc.id = s.category_id
            WHERE s.id = ANY(%s::varchar[]) AND s.is_active = TRUE
            """,
            [unique_ids],
        )
        columns = [col[0] for col in cursor.description]
        rows = [_serialize_sport_summary(dict(zip(columns, row))) for row in cursor.fetchall()]

    by_id = {item["id"]: item for item in rows}
    return [by_id[sid] for sid in unique_ids if sid in by_id]


# ---------------------------------------------------------------------------
# Profile & Avatar
# ---------------------------------------------------------------------------

def parse_profile_update(data: Mapping[str, Any]) -> ProfileUpdatePayload:
    """Validate strictly allowlisted profile fields."""
    if not isinstance(data, Mapping):
        raise UserFeatureError("بدنه درخواست باید یک شیء JSON باشد.", status_code=400, code="invalid_body")

    disallowed = sorted(set(data.keys()) - MAX_PROFILE_ALLOWED_FIELDS)
    if disallowed:
        raise UserFeatureError(
            "فیلدهای غیرمجاز در درخواست ویرایش پروفایل وجود دارد.",
            status_code=400,
            code="forbidden_fields",
            field=disallowed[0],
        )

    updates: dict[str, Any] = {}

    if "first_name" in data:
        res = validate_required_text(data.get("first_name"), "نام", min_len=2, max_len=50)
        if not res.valid:
            raise UserFeatureError(res.message, status_code=400, code="invalid_first_name", field="first_name")
        updates["first_name"] = res.normalized

    if "last_name" in data:
        res = validate_required_text(data.get("last_name"), "نام خانوادگی", min_len=2, max_len=50)
        if not res.valid:
            raise UserFeatureError(res.message, status_code=400, code="invalid_last_name", field="last_name")
        updates["last_name"] = res.normalized

    if "email" in data:
        raw_email = data.get("email")
        if raw_email is None or str(raw_email).strip() == "":
            updates["email"] = None
        else:
            res = validate_email(raw_email, required=False)
            if not res.valid:
                raise UserFeatureError(res.message, status_code=400, code="invalid_email", field="email")
            updates["email"] = res.normalized or None

    if "bio" in data:
        raw_bio = data.get("bio")
        if raw_bio is None:
            updates["bio"] = ""
        elif not isinstance(raw_bio, str):
            raise UserFeatureError("متن توضیحات تکمیلی معتبر نیست.", status_code=400, code="invalid_bio", field="bio")
        else:
            clean_bio = raw_bio.strip()
            if len(clean_bio) > MAX_BIO_LENGTH:
                raise UserFeatureError(
                    f"توضیحات تکمیلی نباید بیشتر از {MAX_BIO_LENGTH} کاراکتر باشد.",
                    status_code=400,
                    code="invalid_bio",
                    field="bio",
                )
            updates["bio"] = clean_bio

    if "notification_sound_enabled" in data:
        raw_sound = data.get("notification_sound_enabled")
        if not isinstance(raw_sound, bool):
            raise UserFeatureError(
                "مقدار تنظیم صدای اعلان باید منطقی (true/false) باشد.",
                status_code=400,
                code="invalid_sound_setting",
                field="notification_sound_enabled",
            )
        updates["notification_sound_enabled"] = raw_sound

    if not updates:
        raise UserFeatureError("هیچ فیلدی برای به‌روزرسانی ارسال نشده است.", status_code=400, code="empty_update")

    return ProfileUpdatePayload(updates=updates)


def update_user_profile(user_id: str, payload: ProfileUpdatePayload) -> None:
    """Update allowlisted columns on ``users`` for ``user_id`` with active email uniqueness."""
    updates = payload.updates
    now = timezone.now()

    try:
        with transaction.atomic():
            if "email" in updates and updates["email"] is not None:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT 1
                        FROM users
                        WHERE LOWER(email) = LOWER(%s)
                          AND deleted_at IS NULL
                          AND id <> %s
                        LIMIT 1
                        """,
                        [updates["email"], str(user_id)],
                    )
                    if cursor.fetchone() is not None:
                        raise UserFeatureError(
                            "این ایمیل قبلاً برای حساب دیگری ثبت شده است.",
                            status_code=409,
                            code="email_already_exists",
                            field="email",
                        )

            assignments: list[str] = []
            params: list[Any] = []
            column_order = (
                "first_name",
                "last_name",
                "email",
                "bio",
                "notification_sound_enabled",
            )
            for col in column_order:
                if col in updates:
                    assignments.append(f"{col} = %s")
                    params.append(updates[col])

            assignments.append("updated_at = %s")
            params.append(now)
            params.append(str(user_id))

            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    UPDATE users
                    SET {', '.join(assignments)}
                    WHERE id = %s AND deleted_at IS NULL AND is_active = TRUE
                    """,
                    params,
                )
                if (cursor.rowcount or 0) == 0:
                    raise UserFeatureError("حساب کاربری فعال یافت نشد.", status_code=404, code="user_not_found")
    except IntegrityError as exc:
        raise UserFeatureError(
            "امکان ذخیره تغییرات با این ایمیل وجود ندارد (ایمیل تکراری است).",
            status_code=409,
            code="email_already_exists",
            field="email",
        ) from exc


def clear_user_avatar(user_id: str) -> None:
    """Safely clear avatar metadata fields on the authenticated user's row."""
    now = timezone.now()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE users
            SET avatar_file_id = NULL, avatar_url = '', updated_at = %s
            WHERE id = %s AND deleted_at IS NULL AND is_active = TRUE
            """,
            [now, str(user_id)],
        )
        if (cursor.rowcount or 0) == 0:
            raise UserFeatureError("حساب کاربری فعال یافت نشد.", status_code=404, code="user_not_found")


# ---------------------------------------------------------------------------
# Favorites (Clubs & Sports)
# ---------------------------------------------------------------------------

def get_user_favorites(user_id: str) -> dict[str, Any]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT ufc.club_id
            FROM user_favorite_clubs ufc
            JOIN clubs c ON c.id = ufc.club_id
            WHERE ufc.user_id = %s
              AND c.status = 'published'
              AND c.deleted_at IS NULL
            ORDER BY ufc.created_at DESC
            """,
            [str(user_id)],
        )
        club_ids = [str(row[0]) for row in cursor.fetchall()]

        cursor.execute(
            """
            SELECT ufs.sport_id
            FROM user_favorite_sports ufs
            JOIN sports s ON s.id = ufs.sport_id
            WHERE ufs.user_id = %s
              AND s.is_active = TRUE
            ORDER BY ufs.created_at DESC
            """,
            [str(user_id)],
        )
        sport_ids = [str(row[0]) for row in cursor.fetchall()]

    clubs = _fetch_serialized_clubs_by_ids(club_ids)
    sports = _fetch_sports_by_ids(sport_ids)
    return {
        "club_ids": [str(c["id"]) for c in clubs],
        "sport_ids": [str(s["id"]) for s in sports],
        "clubs": clubs,
        "sports": sports,
    }


def add_favorite_club(user_id: str, identifier: object) -> tuple[bool, dict[str, Any]]:
    club_uuid, _ = resolve_published_club_id(identifier)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO user_favorite_clubs (user_id, club_id)
            VALUES (%s, %s)
            ON CONFLICT (user_id, club_id) DO NOTHING
            """,
            [str(user_id), club_uuid],
        )
        created = bool(cursor.rowcount)
    return created, get_user_favorites(user_id)


def remove_favorite_club(user_id: str, identifier: object) -> tuple[bool, dict[str, Any]]:
    clean = _normalize_identifier(identifier, "شناسه باشگاه")
    try:
        parsed_uuid = _parse_uuid_identifier(clean)
    except InvalidIdentifier as exc:
        raise UserFeatureError(exc.message, status_code=400, code="invalid_identifier") from exc

    with connection.cursor() as cursor:
        if parsed_uuid is not None:
            cursor.execute(
                "DELETE FROM user_favorite_clubs WHERE user_id = %s AND club_id = %s",
                [str(user_id), str(parsed_uuid)],
            )
        else:
            cursor.execute(
                """
                DELETE FROM user_favorite_clubs ufc
                USING clubs c
                WHERE ufc.club_id = c.id
                  AND ufc.user_id = %s
                  AND (c.legacy_key = %s OR c.slug = %s)
                """,
                [str(user_id), clean, clean],
            )
        deleted = bool(cursor.rowcount)
    return deleted, get_user_favorites(user_id)


def add_favorite_sport(user_id: str, identifier: object) -> tuple[bool, dict[str, Any]]:
    sport_id, _ = resolve_active_sport_id(identifier)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO user_favorite_sports (user_id, sport_id)
            VALUES (%s, %s)
            ON CONFLICT (user_id, sport_id) DO NOTHING
            """,
            [str(user_id), sport_id],
        )
        created = bool(cursor.rowcount)
    return created, get_user_favorites(user_id)


def remove_favorite_sport(user_id: str, identifier: object) -> tuple[bool, dict[str, Any]]:
    clean = _normalize_identifier(identifier, "شناسه رشته ورزشی")
    with connection.cursor() as cursor:
        cursor.execute(
            """
            DELETE FROM user_favorite_sports
            WHERE user_id = %s AND sport_id = %s
            """,
            [str(user_id), clean],
        )
        deleted = bool(cursor.rowcount)
    return deleted, get_user_favorites(user_id)


# ---------------------------------------------------------------------------
# Club Comparison (Strict Max 2 Slots)
# ---------------------------------------------------------------------------

def get_user_compare(user_id: str) -> dict[str, Any]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT uc.slot_index, uc.club_id
            FROM user_comparisons uc
            JOIN clubs c ON c.id = uc.club_id
            WHERE uc.user_id = %s
              AND c.status = 'published'
              AND c.deleted_at IS NULL
            ORDER BY uc.slot_index ASC
            """,
            [str(user_id)],
        )
        rows = cursor.fetchall()

    club_ids = [str(row[1]) for row in rows][:MAX_COMPARE_SLOTS]
    clubs = _fetch_serialized_clubs_by_ids(club_ids)
    return {
        "max_compare": MAX_COMPARE_SLOTS,
        "club_ids": [str(c["id"]) for c in clubs],
        "clubs": clubs,
    }


def add_compare_club(user_id: str, identifier: object) -> tuple[str, dict[str, Any]]:
    club_uuid, _ = resolve_published_club_id(identifier)
    with transaction.atomic():
        with connection.cursor() as cursor:
            # Lock the user row so concurrent compare additions cannot exceed 2 slots.
            cursor.execute(
                "SELECT id FROM users WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
                [str(user_id)],
            )
            cursor.execute(
                """
                SELECT uc.slot_index, uc.club_id
                FROM user_comparisons uc
                JOIN clubs c ON c.id = uc.club_id
                WHERE uc.user_id = %s
                  AND c.status = 'published'
                  AND c.deleted_at IS NULL
                ORDER BY uc.slot_index ASC
                """,
                [str(user_id)],
            )
            current = [(int(r[0]), str(r[1])) for r in cursor.fetchall()]

            # Clean stale unpublished/deleted entries if any existed
            cursor.execute(
                """
                DELETE FROM user_comparisons uc
                WHERE uc.user_id = %s
                  AND NOT EXISTS (
                    SELECT 1 FROM clubs c
                    WHERE c.id = uc.club_id
                      AND c.status = 'published'
                      AND c.deleted_at IS NULL
                  )
                """,
                [str(user_id)],
            )

            if any(cid == club_uuid for _, cid in current):
                return "already_exists", get_user_compare(user_id)

            if len(current) >= MAX_COMPARE_SLOTS:
                raise UserFeatureError(
                    "حداکثر ۲ باشگاه را می‌توانید هم‌زمان مقایسه کنید. ابتدا یکی را حذف کنید.",
                    status_code=409,
                    code="compare_limit_reached",
                )

            used_slots = {slot for slot, _ in current}
            free_slot = 1 if 1 not in used_slots else 2
            cursor.execute(
                """
                INSERT INTO user_comparisons (user_id, slot_index, club_id)
                VALUES (%s, %s, %s)
                """,
                [str(user_id), free_slot, club_uuid],
            )

    return "added", get_user_compare(user_id)


def replace_compare_clubs(user_id: str, identifiers: object) -> dict[str, Any]:
    if not isinstance(identifiers, list):
        raise UserFeatureError(
            "فهرست باشگاه‌ها باید به صورت آرایه ارسال شود.",
            status_code=400,
            code="invalid_club_ids",
            field="club_ids",
        )

    cleaned: list[str] = []
    for raw_id in identifiers:
        if raw_id is None or str(raw_id).strip() == "":
            continue
        club_uuid, _ = resolve_published_club_id(raw_id)
        if club_uuid not in cleaned:
            cleaned.append(club_uuid)

    if len(cleaned) > MAX_COMPARE_SLOTS:
        raise UserFeatureError(
            "حداکثر ۲ باشگاه را می‌توانید برای مقایسه انتخاب کنید.",
            status_code=400,
            code="compare_limit_reached",
            field="club_ids",
        )

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id FROM users WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
                [str(user_id)],
            )
            cursor.execute("DELETE FROM user_comparisons WHERE user_id = %s", [str(user_id)])
            for idx, club_uuid in enumerate(cleaned, start=1):
                cursor.execute(
                    """
                    INSERT INTO user_comparisons (user_id, slot_index, club_id)
                    VALUES (%s, %s, %s)
                    """,
                    [str(user_id), idx, club_uuid],
                )

    return get_user_compare(user_id)


def remove_compare_club(user_id: str, identifier: object) -> dict[str, Any]:
    clean = _normalize_identifier(identifier, "شناسه باشگاه")
    try:
        parsed_uuid = _parse_uuid_identifier(clean)
    except InvalidIdentifier as exc:
        raise UserFeatureError(exc.message, status_code=400, code="invalid_identifier") from exc

    with transaction.atomic():
        with connection.cursor() as cursor:
            if parsed_uuid is not None:
                cursor.execute(
                    "DELETE FROM user_comparisons WHERE user_id = %s AND club_id = %s",
                    [str(user_id), str(parsed_uuid)],
                )
            else:
                cursor.execute(
                    """
                    DELETE FROM user_comparisons uc
                    USING clubs c
                    WHERE uc.club_id = c.id
                      AND uc.user_id = %s
                      AND (c.legacy_key = %s OR c.slug = %s)
                    """,
                    [str(user_id), clean, clean],
                )
    return get_user_compare(user_id)


def clear_compare_clubs(user_id: str) -> dict[str, Any]:
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM user_comparisons WHERE user_id = %s", [str(user_id)])
    return {"max_compare": MAX_COMPARE_SLOTS, "club_ids": [], "clubs": []}


# ---------------------------------------------------------------------------
# Notifications (Private + Broadcast with Per-User Read/Delete States)
# ---------------------------------------------------------------------------

def _serialize_notification(row_dict: Mapping[str, Any]) -> dict[str, Any]:
    notif_type = str(row_dict["type"])
    return {
        "id": str(row_dict["id"]),
        "type": notif_type,
        "type_label": NOTIFICATION_TYPE_LABELS.get(notif_type, notif_type),
        "title": str(row_dict["title"]),
        "message": str(row_dict["message"]),
        "target_link": str(row_dict.get("target_link") or "/pages/notifications.html"),
        "is_broadcast": row_dict.get("recipient_user_id") is None,
        "is_read": bool(row_dict.get("is_read", False)),
        "read_at": _iso(row_dict.get("read_at")),
        "created_at": _iso(row_dict.get("created_at")),
    }


def list_user_notifications(user_id: str, *, type_filter: str | None = None) -> dict[str, Any]:
    normalized_type = _normalize_notification_type_filter(type_filter)
    params: list[Any] = [str(user_id), str(user_id)]
    type_clause = ""
    if normalized_type is not None:
        type_clause = "AND n.type = %s"
        params.append(normalized_type)

    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT
              n.id,
              n.recipient_user_id,
              n.type,
              n.title,
              n.message,
              n.target_link,
              n.created_at,
              COALESCE(ns.is_read, FALSE) AS is_read,
              ns.read_at
            FROM notifications n
            LEFT JOIN notification_user_states ns
              ON ns.notification_id = n.id AND ns.user_id = %s
            WHERE (n.recipient_user_id = %s OR n.recipient_user_id IS NULL)
              AND COALESCE(ns.is_deleted, FALSE) = FALSE
              {type_clause}
            ORDER BY n.created_at DESC
            LIMIT 100
            """,
            params,
        )
        columns = [col[0] for col in cursor.description]
        items = [_serialize_notification(dict(zip(columns, row))) for row in cursor.fetchall()]

        cursor.execute(
            """
            SELECT COUNT(*)
            FROM notifications n
            LEFT JOIN notification_user_states ns
              ON ns.notification_id = n.id AND ns.user_id = %s
            WHERE (n.recipient_user_id = %s OR n.recipient_user_id IS NULL)
              AND COALESCE(ns.is_deleted, FALSE) = FALSE
              AND COALESCE(ns.is_read, FALSE) = FALSE
            """,
            [str(user_id), str(user_id)],
        )
        unread_count = int((cursor.fetchone() or (0,))[0] or 0)

    return {
        "count": len(items),
        "unread_count": unread_count,
        "results": items,
    }


def _assert_notification_accessible(cursor: Any, notification_id: str, user_id: str) -> None:
    cursor.execute(
        """
        SELECT 1
        FROM notifications n
        LEFT JOIN notification_user_states ns
          ON ns.notification_id = n.id AND ns.user_id = %s
        WHERE n.id = %s
          AND (n.recipient_user_id = %s OR n.recipient_user_id IS NULL)
          AND COALESCE(ns.is_deleted, FALSE) = FALSE
        LIMIT 1
        """,
        [str(user_id), notification_id, str(user_id)],
    )
    if cursor.fetchone() is None:
        raise UserFeatureError("اعلان موردنظر یافت نشد.", status_code=404, code="notification_not_found")


def mark_user_notification_read(user_id: str, raw_notification_id: object) -> dict[str, Any]:
    notif_id = _parse_strict_uuid(raw_notification_id, "شناسه اعلان")
    now = timezone.now()
    with transaction.atomic():
        with connection.cursor() as cursor:
            _assert_notification_accessible(cursor, notif_id, user_id)
            cursor.execute(
                """
                INSERT INTO notification_user_states (notification_id, user_id, is_read, read_at, is_deleted)
                VALUES (%s, %s, TRUE, %s, FALSE)
                ON CONFLICT (notification_id, user_id)
                DO UPDATE SET is_read = TRUE, read_at = COALESCE(notification_user_states.read_at, EXCLUDED.read_at)
                """,
                [notif_id, str(user_id), now],
            )
    return list_user_notifications(user_id)


def mark_all_user_notifications_read(user_id: str) -> dict[str, Any]:
    now = timezone.now()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO notification_user_states (notification_id, user_id, is_read, read_at, is_deleted)
            SELECT n.id, %s, TRUE, %s, FALSE
            FROM notifications n
            LEFT JOIN notification_user_states ns
              ON ns.notification_id = n.id AND ns.user_id = %s
            WHERE (n.recipient_user_id = %s OR n.recipient_user_id IS NULL)
              AND COALESCE(ns.is_deleted, FALSE) = FALSE
              AND COALESCE(ns.is_read, FALSE) = FALSE
            ON CONFLICT (notification_id, user_id)
            DO UPDATE SET is_read = TRUE, read_at = COALESCE(notification_user_states.read_at, EXCLUDED.read_at)
            """,
            [str(user_id), now, str(user_id), str(user_id)],
        )
    return list_user_notifications(user_id)


def delete_user_notification(user_id: str, raw_notification_id: object) -> dict[str, Any]:
    notif_id = _parse_strict_uuid(raw_notification_id, "شناسه اعلان")
    now = timezone.now()
    with transaction.atomic():
        with connection.cursor() as cursor:
            _assert_notification_accessible(cursor, notif_id, user_id)
            cursor.execute(
                """
                INSERT INTO notification_user_states (notification_id, user_id, is_deleted, deleted_at)
                VALUES (%s, %s, TRUE, %s)
                ON CONFLICT (notification_id, user_id)
                DO UPDATE SET is_deleted = TRUE, deleted_at = EXCLUDED.deleted_at
                """,
                [notif_id, str(user_id), now],
            )
    return list_user_notifications(user_id)


def clear_all_user_notifications(user_id: str) -> dict[str, Any]:
    now = timezone.now()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO notification_user_states (notification_id, user_id, is_deleted, deleted_at)
            SELECT n.id, %s, TRUE, %s
            FROM notifications n
            LEFT JOIN notification_user_states ns
              ON ns.notification_id = n.id AND ns.user_id = %s
            WHERE (n.recipient_user_id = %s OR n.recipient_user_id IS NULL)
              AND COALESCE(ns.is_deleted, FALSE) = FALSE
            ON CONFLICT (notification_id, user_id)
            DO UPDATE SET is_deleted = TRUE, deleted_at = EXCLUDED.deleted_at
            """,
            [str(user_id), now, str(user_id), str(user_id)],
        )
    return {"count": 0, "unread_count": 0, "results": []}


# ---------------------------------------------------------------------------
# Club Reports
# ---------------------------------------------------------------------------

def _serialize_report(row_dict: Mapping[str, Any]) -> dict[str, Any]:
    cat = str(row_dict["category"])
    st = str(row_dict["status"])
    return {
        "id": str(row_dict["id"]),
        "club_id": str(row_dict["club_id"]),
        "club_name": str(row_dict.get("club_name") or ""),
        "club_identifier": str(row_dict.get("club_legacy_key") or row_dict["club_id"]),
        "category": cat,
        "category_label": REPORT_CATEGORY_LABELS.get(cat, cat),
        "description": str(row_dict["description"]),
        "evidence_file_id": str(row_dict["evidence_file_id"]) if row_dict.get("evidence_file_id") is not None else None,
        "evidence_name": str(row_dict.get("evidence_name") or ""),
        "status": st,
        "status_label": REPORT_STATUS_LABELS.get(st, st),
        "admin_reply": str(row_dict.get("admin_reply") or ""),
        "submitted_at": _iso(row_dict.get("submitted_at")),
        "reviewed_at": _iso(row_dict.get("reviewed_at")),
    }


def list_user_reports(user_id: str) -> list[dict[str, Any]]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
              r.id,
              r.club_id,
              c.name AS club_name,
              c.legacy_key AS club_legacy_key,
              r.category,
              r.description,
              r.evidence_file_id,
              r.evidence_name,
              r.status,
              r.admin_reply,
              r.submitted_at,
              r.reviewed_at
            FROM club_reports r
            JOIN clubs c ON c.id = r.club_id
            WHERE r.reporter_user_id = %s
            ORDER BY r.submitted_at DESC
            LIMIT 100
            """,
            [str(user_id)],
        )
        columns = [col[0] for col in cursor.description]
        return [_serialize_report(dict(zip(columns, row))) for row in cursor.fetchall()]


def create_club_report(user_id: str, data: Mapping[str, Any]) -> dict[str, Any]:
    club_uuid, club_name = resolve_published_club_id(data.get("club_id"))
    category = _normalize_report_category(data.get("category"))
    desc_res = validate_required_text(data.get("description"), "توضیحات گزارش", min_len=10, max_len=800)
    if not desc_res.valid:
        raise UserFeatureError(desc_res.message, status_code=400, code="invalid_description", field="description")

    raw_evidence_id = data.get("evidence_file_id")
    evidence_file_id: str | None = None
    evidence_name = ""
    with transaction.atomic():
        if raw_evidence_id is not None and str(raw_evidence_id).strip() != "":
            from apps.core.file_services import verify_owned_private_attachment
            from apps.core.storage import StorageError

            try:
                evidence_file_id, evidence_name = verify_owned_private_attachment(
                    file_id=str(raw_evidence_id),
                    user_id=str(user_id),
                    expected_purpose="report_evidence",
                    for_update=True,
                    check_unused=True,
                )
            except StorageError as exc:
                raise UserFeatureError(
                    exc.message,
                    status_code=exc.status_code,
                    code=exc.code,
                    field="evidence_file_id",
                ) from exc

        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO club_reports (
                  club_id,
                  reporter_user_id,
                  category,
                  description,
                  evidence_file_id,
                  evidence_name,
                  status
                )
                VALUES (%s, %s, %s, %s, %s, %s, 'submitted')
                RETURNING id, club_id, category, description, evidence_file_id, evidence_name, status, admin_reply, submitted_at, reviewed_at
                """,
                [club_uuid, str(user_id), category, desc_res.normalized, evidence_file_id, evidence_name[:255]],
            )
            row = cursor.fetchone()
            columns = [col[0] for col in cursor.description]
    record = dict(zip(columns, row))
    record["club_name"] = club_name
    record["club_legacy_key"] = ""
    return _serialize_report(record)


# ---------------------------------------------------------------------------
# Club Management Requests
# ---------------------------------------------------------------------------

def _serialize_management_request(row_dict: Mapping[str, Any]) -> dict[str, Any]:
    st = str(row_dict["status"])
    return {
        "id": str(row_dict["id"]),
        "club_id": str(row_dict["club_id"]) if row_dict.get("club_id") is not None else None,
        "requested_club_name": str(row_dict["requested_club_name"]),
        "applicant_first_name": str(row_dict["applicant_first_name"]),
        "applicant_last_name": str(row_dict["applicant_last_name"]),
        "applicant_mobile": str(row_dict["applicant_mobile"]),
        "document_file_id": str(row_dict["document_file_id"]) if row_dict.get("document_file_id") is not None else None,
        "document_name": str(row_dict.get("document_name") or ""),
        "status": st,
        "status_label": MANAGEMENT_STATUS_LABELS.get(st, st),
        "review_reason": str(row_dict.get("review_reason") or ""),
        "submitted_at": _iso(row_dict.get("submitted_at")),
        "reviewed_at": _iso(row_dict.get("reviewed_at")),
    }


def list_user_management_requests(user_id: str) -> list[dict[str, Any]]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
              mr.id,
              mr.club_id,
              mr.requested_club_name,
              mr.applicant_first_name,
              mr.applicant_last_name,
              mr.applicant_mobile,
              mr.document_file_id,
              mr.document_name,
              mr.status,
              mr.review_reason,
              mr.submitted_at,
              mr.reviewed_at
            FROM club_management_requests mr
            WHERE mr.user_id = %s
            ORDER BY mr.submitted_at DESC
            LIMIT 100
            """,
            [str(user_id)],
        )
        columns = [col[0] for col in cursor.description]
        return [_serialize_management_request(dict(zip(columns, row))) for row in cursor.fetchall()]


def create_management_request(user_id: str, data: Mapping[str, Any]) -> dict[str, Any]:
    fn = validate_required_text(data.get("applicant_first_name"), "نام", min_len=2, max_len=50)
    if not fn.valid:
        raise UserFeatureError(fn.message, status_code=400, code="invalid_first_name", field="applicant_first_name")

    ln = validate_required_text(data.get("applicant_last_name"), "نام خانوادگی", min_len=2, max_len=50)
    if not ln.valid:
        raise UserFeatureError(ln.message, status_code=400, code="invalid_last_name", field="applicant_last_name")

    mob = validate_iranian_mobile(data.get("applicant_mobile"))
    if not mob.valid:
        raise UserFeatureError(mob.message, status_code=400, code="invalid_mobile", field="applicant_mobile")

    club_name_res = validate_required_text(
        data.get("requested_club_name"),
        "نام باشگاه",
        min_len=2,
        max_len=120,
    )
    if not club_name_res.valid:
        raise UserFeatureError(
            club_name_res.message,
            status_code=400,
            code="invalid_club_name",
            field="requested_club_name",
        )

    raw_club_id = data.get("club_id")
    club_uuid: str | None = None
    if raw_club_id is not None and str(raw_club_id).strip() != "":
        club_uuid, _ = resolve_published_club_id(raw_club_id)

    document_file_id: str | None = None
    document_name = ""
    raw_doc_id = data.get("document_file_id")

    try:
        with transaction.atomic():
            if raw_doc_id is not None and str(raw_doc_id).strip() != "":
                from apps.core.file_services import verify_owned_private_attachment
                from apps.core.storage import StorageError

                try:
                    document_file_id, document_name = verify_owned_private_attachment(
                        file_id=str(raw_doc_id),
                        user_id=str(user_id),
                        expected_purpose="management_document",
                        for_update=True,
                        check_unused=True,
                    )
                except StorageError as exc:
                    raise UserFeatureError(
                        exc.message,
                        status_code=exc.status_code,
                        code=exc.code,
                        field="document_file_id",
                    ) from exc

            if club_uuid is not None:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT manager_user_id
                        FROM clubs
                        WHERE id = %s AND status = 'published' AND deleted_at IS NULL
                        FOR UPDATE
                        """,
                        [club_uuid],
                    )
                    club_row = cursor.fetchone()
                    if club_row is None:
                        raise UserFeatureError(
                            "باشگاه انتخاب‌شده یافت نشد یا هنوز منتشر نشده است.",
                            status_code=404,
                            code="club_not_found",
                        )
                    if club_row[0] is not None:
                        raise UserFeatureError(
                            "این باشگاه هم‌اکنون مدیر تأییدشده دارد.",
                            status_code=409,
                            code="club_already_managed",
                        )
                    cursor.execute(
                        """
                        SELECT status
                        FROM club_management_requests
                        WHERE club_id = %s AND status = 'approved'
                        LIMIT 1
                        """,
                        [club_uuid],
                    )
                    if cursor.fetchone() is not None:
                        raise UserFeatureError(
                            "برای این باشگاه قبلاً یک درخواست مدیریت تأیید شده است.",
                            status_code=409,
                            code="club_already_managed",
                        )
                    cursor.execute(
                        """
                        SELECT 1
                        FROM club_management_requests
                        WHERE user_id = %s AND club_id = %s AND status IN ('pending', 'needs_revision')
                        LIMIT 1
                        """,
                        [str(user_id), club_uuid],
                    )
                    if cursor.fetchone() is not None:
                        raise UserFeatureError(
                            "شما قبلاً یک درخواست فعال برای مدیریت این باشگاه ثبت کرده‌اید.",
                            status_code=409,
                            code="duplicate_management_request",
                        )

            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO club_management_requests (
                      user_id,
                      club_id,
                      applicant_first_name,
                      applicant_last_name,
                      applicant_mobile,
                      requested_club_name,
                      document_file_id,
                      document_name,
                      status
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'pending')
                    RETURNING
                      id,
                      club_id,
                      requested_club_name,
                      applicant_first_name,
                      applicant_last_name,
                      applicant_mobile,
                      document_file_id,
                      document_name,
                      status,
                      review_reason,
                      submitted_at,
                      reviewed_at
                    """,
                    [
                        str(user_id),
                        club_uuid,
                        fn.normalized,
                        ln.normalized,
                        mob.normalized,
                        club_name_res.normalized,
                        document_file_id,
                        document_name[:255],
                    ],
                )
                row = cursor.fetchone()
                columns = [col[0] for col in cursor.description]
    except IntegrityError as exc:
        raise UserFeatureError(
            "درخواست مدیریت فعال یا تأییدشده مشابهی برای این باشگاه وجود دارد.",
            status_code=409,
            code="management_request_conflict",
        ) from exc

    return _serialize_management_request(dict(zip(columns, row)))


# ---------------------------------------------------------------------------
# Contact Messages (Guest & Authenticated)
# ---------------------------------------------------------------------------

def validate_contact_message(data: Mapping[str, Any]) -> dict[str, str]:
    name_res = validate_required_text(data.get("sender_name"), "نام و نام خانوادگی", min_len=2, max_len=80)
    if not name_res.valid:
        raise UserFeatureError(name_res.message, status_code=400, code="invalid_sender_name", field="sender_name")

    email_res = validate_email(data.get("sender_email"), required=True)
    if not email_res.valid:
        raise UserFeatureError(email_res.message, status_code=400, code="invalid_sender_email", field="sender_email")

    subject_res = validate_required_text(data.get("subject"), "موضوع پیام", min_len=3, max_len=120)
    if not subject_res.valid:
        raise UserFeatureError(subject_res.message, status_code=400, code="invalid_subject", field="subject")

    msg_res = validate_required_text(data.get("message"), "متن پیام", min_len=10, max_len=1000)
    if not msg_res.valid:
        raise UserFeatureError(msg_res.message, status_code=400, code="invalid_message", field="message")

    return {
        "sender_name": name_res.normalized,
        "sender_email": email_res.normalized,
        "subject": subject_res.normalized,
        "message": msg_res.normalized,
    }


def create_contact_message(
    data: Mapping[str, Any],
    *,
    user_id: str | None = None,
) -> dict[str, Any]:
    clean = validate_contact_message(data)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO contact_messages (
              user_id,
              sender_name,
              sender_email,
              subject,
              message,
              status
            )
            VALUES (%s, %s, %s, %s, %s, 'new')
            RETURNING id, status, created_at
            """,
            [
                str(user_id) if user_id else None,
                clean["sender_name"],
                clean["sender_email"],
                clean["subject"],
                clean["message"],
            ],
        )
        row = cursor.fetchone()
    return {
        "id": str(row[0]),
        "status": str(row[1]),
        "created_at": _iso(row[2]),
    }


# ---------------------------------------------------------------------------
# Public/User New Club Registration Requests (uses existing `clubs` table)
# ---------------------------------------------------------------------------

CLUB_REGISTRATION_STATUS_LABELS: dict[str, str] = {
    "pending": "در انتظار بررسی",
    "published": "تأیید و منتشرشده",
    "rejected": "رد شده",
    "archived": "بایگانی‌شده",
}


def _generate_pending_club_slug(name: str) -> str:
    """Create a collision-resistant ASCII slug matching the `clubs.slug` UNIQUE constraint."""
    base = "".join(ch.lower() if ch.isascii() and ch.isalnum() else "-" for ch in str(name or ""))
    base = "-".join(part for part in base.split("-") if part)[:48] or "club"
    suffix = uuid.uuid4().hex[:10]
    return f"{base}-{suffix}"


def _serialize_club_registration(row_dict: Mapping[str, Any]) -> dict[str, Any]:
    st = str(row_dict["status"])
    return {
        "id": str(row_dict["id"]),
        "name": str(row_dict["name"]),
        "club_type_name": str(row_dict.get("club_type_name") or ""),
        "neighborhood_name": str(row_dict.get("neighborhood_name") or ""),
        "full_address": str(row_dict.get("full_address") or ""),
        "phone": str(row_dict.get("phone") or ""),
        "description": str(row_dict.get("description") or ""),
        "status": st,
        "status_label": CLUB_REGISTRATION_STATUS_LABELS.get(st, st),
        "rejection_reason": str(row_dict.get("rejection_reason") or ""),
        "created_at": _iso(row_dict.get("created_at")),
        "updated_at": _iso(row_dict.get("updated_at")),
    }


def _is_club_registration_enabled(cursor: Any) -> bool:
    cursor.execute("SELECT allow_club_registration FROM platform_settings WHERE id = 1 LIMIT 1")
    row = cursor.fetchone()
    if row is None:
        return True
    return bool(row[0])


def list_user_club_registrations(user_id: str) -> list[dict[str, Any]]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
              c.id,
              c.name,
              ct.name AS club_type_name,
              n.name AS neighborhood_name,
              c.full_address,
              c.phone,
              c.description,
              c.status,
              c.rejection_reason,
              c.created_at,
              c.updated_at
            FROM clubs c
            JOIN club_types ct ON ct.id = c.club_type_id
            JOIN neighborhoods n ON n.city_id = c.city_id AND n.id = c.neighborhood_id
            WHERE c.submitted_by_user_id = %s AND c.deleted_at IS NULL
            ORDER BY c.created_at DESC
            LIMIT 50
            """,
            [str(user_id)],
        )
        columns = [col[0] for col in cursor.description]
        return [_serialize_club_registration(dict(zip(columns, row))) for row in cursor.fetchall()]


def create_club_registration_request(user_id: str, data: Mapping[str, Any]) -> dict[str, Any]:
    """Submit a new club registration request stored with ``status='pending'`` for admin review."""
    if not isinstance(data, Mapping):
        raise UserFeatureError("بدنه درخواست نامعتبر است.", status_code=400, code="invalid_body")

    name_res = validate_required_text(data.get("name"), "نام مجموعه", min_len=2, max_len=120)
    if not name_res.valid:
        raise UserFeatureError(name_res.message, status_code=400, code="invalid_name", field="name")

    addr_res = validate_required_text(data.get("full_address"), "آدرس در مشهد", min_len=5, max_len=300)
    if not addr_res.valid:
        raise UserFeatureError(addr_res.message, status_code=400, code="invalid_address", field="full_address")

    phone_res = validate_required_text(data.get("phone"), "شماره تماس", min_len=6, max_len=40)
    if not phone_res.valid:
        raise UserFeatureError(phone_res.message, status_code=400, code="invalid_phone", field="phone")

    clean_phone = phone_res.normalized
    digits_only = "".join(ch for ch in clean_phone if ch.isdigit())
    if len(digits_only) < 6 or len(digits_only) > 15:
        raise UserFeatureError(
            "شماره تماس باید شامل ۶ تا ۱۵ رقم معتبر باشد.",
            status_code=400,
            code="invalid_phone",
            field="phone",
        )

    desc_res = validate_required_text(data.get("description"), "توضیحات", min_len=10, max_len=2000)
    if not desc_res.valid:
        raise UserFeatureError(desc_res.message, status_code=400, code="invalid_description", field="description")

    raw_neighborhood = str(data.get("neighborhood") or data.get("neighborhood_name") or "").strip()
    raw_neighborhood_id = data.get("neighborhood_id")
    raw_club_type = str(data.get("club_type") or data.get("club_type_name") or "").strip()
    raw_club_type_id = data.get("club_type_id")

    if not raw_neighborhood and raw_neighborhood_id in (None, ""):
        raise UserFeatureError("انتخاب محله الزامی است.", status_code=400, code="invalid_neighborhood", field="neighborhood")
    if not raw_club_type and raw_club_type_id in (None, ""):
        raise UserFeatureError("انتخاب نوع مجموعه الزامی است.", status_code=400, code="invalid_club_type", field="club_type")

    short_address = addr_res.normalized[:200]
    short_description = desc_res.normalized[:300]
    slug = _generate_pending_club_slug(name_res.normalized)

    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                if not _is_club_registration_enabled(cursor):
                    raise UserFeatureError(
                        "ثبت درخواست مجموعه جدید در حال حاضر توسط مدیریت سامانه غیرفعال شده است.",
                        status_code=403,
                        code="club_registration_disabled",
                    )

                if raw_neighborhood_id not in (None, ""):
                    try:
                        nid_int = int(raw_neighborhood_id)
                    except (TypeError, ValueError) as exc:
                        raise UserFeatureError(
                            "شناسه محله نامعتبر است.",
                            status_code=400,
                            code="invalid_neighborhood",
                            field="neighborhood_id",
                        ) from exc
                    cursor.execute(
                        """
                        SELECT n.city_id, n.id, n.name
                        FROM neighborhoods n
                        JOIN cities ci ON ci.id = n.city_id AND ci.is_active = TRUE
                        WHERE n.id = %s AND n.is_active = TRUE
                        LIMIT 1
                        """,
                        [nid_int],
                    )
                else:
                    cursor.execute(
                        """
                        SELECT n.city_id, n.id, n.name
                        FROM neighborhoods n
                        JOIN cities ci ON ci.id = n.city_id AND ci.is_active = TRUE
                        WHERE (n.name = %s OR n.slug = %s) AND n.is_active = TRUE
                        ORDER BY CASE WHEN ci.slug = 'mashhad' THEN 0 ELSE 1 END
                        LIMIT 1
                        """,
                        [raw_neighborhood, raw_neighborhood],
                    )
                hood_row = cursor.fetchone()
                if hood_row is None:
                    raise UserFeatureError(
                        "محله انتخاب‌شده معتبر یا فعال نیست.",
                        status_code=400,
                        code="invalid_neighborhood",
                        field="neighborhood",
                    )
                city_id, neighborhood_id, neighborhood_name = int(hood_row[0]), int(hood_row[1]), str(hood_row[2])

                if raw_club_type_id not in (None, ""):
                    try:
                        ctid_int = int(raw_club_type_id)
                    except (TypeError, ValueError) as exc:
                        raise UserFeatureError(
                            "شناسه نوع مجموعه نامعتبر است.",
                            status_code=400,
                            code="invalid_club_type",
                            field="club_type_id",
                        ) from exc
                    cursor.execute(
                        "SELECT id, name FROM club_types WHERE id = %s AND is_active = TRUE LIMIT 1",
                        [ctid_int],
                    )
                else:
                    cursor.execute(
                        "SELECT id, name FROM club_types WHERE (name = %s OR slug = %s) AND is_active = TRUE LIMIT 1",
                        [raw_club_type, raw_club_type],
                    )
                type_row = cursor.fetchone()
                if type_row is None:
                    raise UserFeatureError(
                        "نوع مجموعه انتخاب‌شده معتبر یا فعال نیست.",
                        status_code=400,
                        code="invalid_club_type",
                        field="club_type",
                    )
                club_type_id, club_type_name = int(type_row[0]), str(type_row[1])

                # Serialize concurrent submissions for the same city+neighborhood+name;
                # `clubs` has no partial unique index preventing duplicate pending rows.
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtext(%s))",
                    [f"sportlink:club_reg:{city_id}:{neighborhood_id}:{name_res.normalized.lower()}"],
                )

                cursor.execute(
                    """
                    SELECT id, status
                    FROM clubs
                    WHERE deleted_at IS NULL
                      AND city_id = %s
                      AND neighborhood_id = %s
                      AND LOWER(TRIM(name)) = LOWER(TRIM(%s))
                      AND status IN ('pending', 'published')
                    LIMIT 1
                    """,
                    [city_id, neighborhood_id, name_res.normalized],
                )
                duplicate = cursor.fetchone()
                if duplicate is not None:
                    raise UserFeatureError(
                        "باشگاهی با این نام در همین محله قبلاً ثبت شده یا در صف بررسی قرار دارد.",
                        status_code=409,
                        code="duplicate_club_registration",
                        field="name",
                    )

                cursor.execute(
                    """
                    INSERT INTO clubs (
                      slug,
                      name,
                      club_type_id,
                      city_id,
                      neighborhood_id,
                      short_address,
                      full_address,
                      short_description,
                      description,
                      has_price,
                      price_min_toman,
                      price_max_toman,
                      price_label,
                      phone,
                      manager_user_id,
                      submitted_by_user_id,
                      status,
                      is_featured
                    )
                    VALUES (
                      %s, %s, %s, %s, %s,
                      %s, %s, %s, %s,
                      FALSE, NULL, NULL, 'استعلام قیمت', %s,
                      NULL, %s, 'pending', FALSE
                    )
                    RETURNING
                      id,
                      name,
                      full_address,
                      phone,
                      description,
                      status,
                      rejection_reason,
                      created_at,
                      updated_at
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
                        desc_res.normalized,
                        clean_phone,
                        str(user_id),
                    ],
                )
                row = cursor.fetchone()
                columns = [col[0] for col in cursor.description]
    except IntegrityError as exc:
        raise UserFeatureError(
            "ثبت درخواست مجموعه به دلیل تداخل داده‌ها ممکن نشد. لطفاً دوباره تلاش کنید.",
            status_code=409,
            code="club_registration_conflict",
        ) from exc

    record = dict(zip(columns, row))
    record["club_type_name"] = club_type_name
    record["neighborhood_name"] = neighborhood_name
    return _serialize_club_registration(record)

