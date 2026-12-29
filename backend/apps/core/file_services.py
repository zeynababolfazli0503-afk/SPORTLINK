"""Database-backed stored file lifecycle, RBAC, and Object Storage orchestration.

Supported flows (mapped strictly to existing PostgreSQL schema; zero schema changes):
- ``avatar`` -> ``users.avatar_file_id`` + ``users.avatar_url`` (max 2 MB, images only)
- ``club_image`` -> ``club_images.file_id`` + ``club_images.image_url`` (max 5 MB, images only)
- ``report_evidence`` -> ``club_reports.evidence_file_id`` + ``evidence_name`` (max 10 MB, private)
- ``management_document`` -> ``club_management_requests.document_file_id`` + ``document_name`` (max 10 MB, private)

Security & consistency invariants:
- Every query is parameterized with explicit column lists (never ``SELECT *``).
- Remote objects use server-generated UUID keys (never user filenames).
- On DB insert/update failure after upload, the newly uploaded remote object is deleted
  (best effort, logged safely) so orphaned objects are avoided.
- Old remote objects during replacement/deletion are removed ONLY after DB commit so
  the database never points to a deleted object.
- Private files (``report_evidence``, ``management_document``) never return public URLs
  and require uploader ownership or explicit admin permission (``reports`` / ``users`` / ``clubs`` / ``all``).
- Avatar and club image uploads require a configured ``public_base_url`` so expiring
  signed URLs are never persisted in ``users.avatar_url`` or ``club_images.image_url``.
"""

from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime, timezone
import logging
from typing import Any, Callable, ContextManager, Iterable
import uuid

from apps.core.storage import (
    StorageBackend,
    StorageError,
    UPLOAD_POLICIES,
    ValidatedUpload,
    can_access_stored_file,
    get_storage_backend,
    validate_upload,
)

logger = logging.getLogger("sportlink.storage.service")

PRIVATE_FILE_URL_TTL_SECONDS = 300
MAX_CLUB_IMAGES_PER_CLUB = 15

PURPOSE_ADMIN_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "report_evidence": ("reports",),
    "management_document": ("users", "clubs"),
    "club_image": ("clubs",),
    "avatar": ("users",),
}


def _parse_uuid(raw_value: object, *, field_name: str = "file_id") -> str:
    text = str(raw_value or "").strip()
    try:
        return str(uuid.UUID(text))
    except (ValueError, TypeError, AttributeError) as exc:
        raise StorageError(
            "شناسه فایل معتبر نیست.",
            status_code=400,
            code="invalid_file_id",
        ) from exc


def _default_db_conn() -> Any:
    from django.db import connection

    return connection


def _default_atomic() -> ContextManager[Any]:
    from django.db import transaction

    return transaction.atomic()


def _default_has_sub_admin_perm(user_id: str, permission_key: str) -> bool:
    from apps.accounts.models import has_sub_admin_permission

    return has_sub_admin_permission(user_id, permission_key)


def _has_any_permission(
    user_id: str | None,
    user_role: str | None,
    required_keys: Iterable[str],
    *,
    perm_checker: Callable[[str, str], bool],
) -> bool:
    if not user_id:
        return False
    if user_role == "super_admin":
        return True
    if user_role != "sub_admin":
        return False
    return any(perm_checker(str(user_id), key) for key in required_keys)


def _safe_delete_remote(backend: StorageBackend, storage_key: str, *, context: str) -> bool:
    """Best-effort remote object removal; logs failure safely without leaking secrets."""
    if not storage_key or not getattr(backend, "configured", False):
        return False
    try:
        backend.delete_object(storage_key=storage_key)
        return True
    except StorageError as exc:
        logger.warning(
            "SPORTLINK remote object cleanup skipped/failed context=%s code=%s",
            context,
            exc.code,
        )
        return False
    except Exception as exc:
        logger.error(
            "SPORTLINK remote object cleanup error context=%s error_type=%s",
            context,
            type(exc).__name__,
        )
        return False


def _ensure_backend_ready(backend: StorageBackend, *, require_public_url: bool = False) -> None:
    if not getattr(backend, "configured", False):
        raise StorageError(
            "زیرساخت ذخیره‌سازی امن فایل (Object Storage) هنوز پیکربندی نشده است؛ بارگذاری فایل در حال حاضر غیرفعال است.",
            status_code=501,
            code="storage_not_configured",
        )
    ensure_fn = getattr(backend, "ensure_upload_available", None)
    if callable(ensure_fn):
        ensure_fn()
    if require_public_url:
        has_public_fn = getattr(backend, "has_public_base_url", None)
        has_public = bool(has_public_fn()) if callable(has_public_fn) else bool(getattr(backend, "public_base_url", ""))
        if not has_public:
            raise StorageError(
                "نشانی عمومی پایدار (OBJECT_STORAGE_PUBLIC_BASE_URL) برای ذخیره لینک تصویر پیکربندی نشده است.",
                status_code=501,
                code="storage_public_base_url_required",
            )


def _iso_or_none(value: object) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return str(value.isoformat())
    return str(value)


def _serialize_stored_file(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "id": str(row[0]),
        "storage_key": str(row[1]),
        "original_filename": str(row[2]),
        "mime_type": str(row[3]),
        "size_bytes": int(row[4]),
        "purpose": str(row[5]),
        "uploaded_by_user_id": str(row[6]) if row[6] is not None else None,
        "is_private": bool(row[7]),
        "created_at": _iso_or_none(row[8]),
    }


def can_requester_access_file_row(
    *,
    purpose: str,
    is_private: bool,
    owner_user_id: str | None,
    requester_user_id: str | None,
    requester_role: str | None,
    perm_checker: Callable[[str, str], bool] = _default_has_sub_admin_perm,
) -> bool:
    """Enforce both base ownership check and purpose-scoped sub-admin permissions."""
    if not is_private:
        return True
    if not can_access_stored_file(
        is_private=is_private,
        owner_user_id=owner_user_id,
        requester_user_id=requester_user_id,
        requester_role=requester_role,
    ):
        return False
    if requester_role == "super_admin":
        return True
    if requester_user_id and owner_user_id and str(owner_user_id) == str(requester_user_id):
        return True
    if requester_role == "sub_admin":
        required = PURPOSE_ADMIN_PERMISSIONS.get(purpose, ())
        return bool(required) and _has_any_permission(
            requester_user_id,
            requester_role,
            required,
            perm_checker=perm_checker,
        )
    return False


def upload_and_record_file(
    *,
    user_id: str,
    purpose: str,
    filename: str,
    declared_mime_type: str,
    content: bytes,
    require_public_url: bool = False,
    backend: StorageBackend | None = None,
    db_conn: Any | None = None,
    atomic_factory: Callable[[], ContextManager[Any]] = _default_atomic,
) -> tuple[dict[str, Any], str | None]:
    """Validate, upload to Object Storage, and record metadata in ``stored_files``.

    Cleans up the remote object automatically if recording metadata fails.
    """
    policy = UPLOAD_POLICIES.get(str(purpose or "").strip())
    if policy is None:
        raise StorageError("نوع فایل ارسالی پشتیبانی نمی‌شود.", status_code=400, code="invalid_file_purpose")

    storage = backend if backend is not None else get_storage_backend()
    _ensure_backend_ready(storage, require_public_url=require_public_url and not policy.always_private)

    validated: ValidatedUpload = validate_upload(
        purpose=policy.purpose,
        filename=filename,
        declared_mime_type=declared_mime_type,
        content=content,
    )
    stored = storage.put_object(upload=validated, content=content)
    conn = db_conn if db_conn is not None else _default_db_conn()

    try:
        with atomic_factory():
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO stored_files (
                        storage_key,
                        original_filename,
                        mime_type,
                        size_bytes,
                        purpose,
                        uploaded_by_user_id,
                        is_private
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    RETURNING
                        id,
                        storage_key,
                        original_filename,
                        mime_type,
                        size_bytes,
                        purpose,
                        uploaded_by_user_id,
                        is_private,
                        created_at
                    """,
                    [
                        stored.storage_key,
                        validated.original_filename,
                        validated.mime_type,
                        validated.size_bytes,
                        validated.purpose,
                        str(user_id),
                        validated.is_private,
                    ],
                )
                row = cursor.fetchone()
    except Exception:
        _safe_delete_remote(storage, stored.storage_key, context="db_insert_rollback")
        raise

    record = _serialize_stored_file(row)
    return record, stored.public_url


def verify_owned_private_attachment(
    *,
    file_id: str,
    user_id: str,
    expected_purpose: str,
    db_conn: Any | None = None,
    for_update: bool = False,
    check_unused: bool = False,
) -> tuple[str, str]:
    """Verify an uploaded file exists, is private, matches purpose, and belongs to ``user_id``.

    When ``for_update=True`` and called inside ``transaction.atomic()``, locks the
    ``stored_files`` row. When ``check_unused=True``, rejects attachments already
    linked to another report or management request to prevent cross-record reuse.
    """
    parsed_id = _parse_uuid(file_id)
    conn = db_conn if db_conn is not None else _default_db_conn()
    lock_sql = " FOR UPDATE" if for_update else ""
    with conn.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT id, original_filename, purpose, uploaded_by_user_id, is_private
            FROM stored_files
            WHERE id = %s
            LIMIT 1{lock_sql}
            """,
            [parsed_id],
        )
        row = cursor.fetchone()
        if row is None:
            raise StorageError("فایل پیوست‌شده یافت نشد.", status_code=404, code="file_not_found")
        actual_purpose = str(row[2])
        owner_id = str(row[3]) if row[3] is not None else None
        is_private = bool(row[4])
        if actual_purpose != expected_purpose or not is_private:
            raise StorageError("نوع یا سطح دسترسی فایل پیوست‌شده معتبر نیست.", status_code=400, code="invalid_attachment_purpose")
        if owner_id != str(user_id):
            raise StorageError("شما مجوز استفاده از این فایل پیوست را ندارید.", status_code=403, code="file_access_denied")

        if check_unused:
            if expected_purpose == "report_evidence":
                cursor.execute(
                    "SELECT 1 FROM club_reports WHERE evidence_file_id = %s LIMIT 1",
                    [parsed_id],
                )
                if cursor.fetchone() is not None:
                    raise StorageError(
                        "این فایل پیوست قبلاً در گزارش دیگری ثبت شده است.",
                        status_code=409,
                        code="attachment_already_used",
                    )
            elif expected_purpose == "management_document":
                cursor.execute(
                    "SELECT 1 FROM club_management_requests WHERE document_file_id = %s LIMIT 1",
                    [parsed_id],
                )
                if cursor.fetchone() is not None:
                    raise StorageError(
                        "این مدرک پیوست قبلاً در درخواست مدیریت دیگری ثبت شده است.",
                        status_code=409,
                        code="attachment_already_used",
                    )
    return str(row[0]), str(row[1])


def get_authorized_file_access(
    *,
    file_id: str,
    requester_user_id: str | None,
    requester_role: str | None,
    expires_in_seconds: int = PRIVATE_FILE_URL_TTL_SECONDS,
    backend: StorageBackend | None = None,
    db_conn: Any | None = None,
    perm_checker: Callable[[str, str], bool] = _default_has_sub_admin_perm,
) -> dict[str, Any]:
    """Authorize access to a stored file and generate a safe public or short-lived signed URL."""
    parsed_id = _parse_uuid(file_id)
    conn = db_conn if db_conn is not None else _default_db_conn()
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                id,
                storage_key,
                original_filename,
                mime_type,
                size_bytes,
                purpose,
                uploaded_by_user_id,
                is_private,
                created_at
            FROM stored_files
            WHERE id = %s
            LIMIT 1
            """,
            [parsed_id],
        )
        row = cursor.fetchone()

    if row is None:
        raise StorageError("فایل موردنظر یافت نشد.", status_code=404, code="file_not_found")

    record = _serialize_stored_file(row)
    allowed = can_requester_access_file_row(
        purpose=record["purpose"],
        is_private=record["is_private"],
        owner_user_id=record["uploaded_by_user_id"],
        requester_user_id=requester_user_id,
        requester_role=requester_role,
        perm_checker=perm_checker,
    )
    if not allowed:
        if not requester_user_id:
            raise StorageError("برای دسترسی به این فایل باید وارد حساب کاربری شوید.", status_code=401, code="auth_required")
        raise StorageError("شما مجوز دسترسی به این فایل را ندارید.", status_code=403, code="file_access_denied")

    storage = backend if backend is not None else get_storage_backend()
    ttl = max(60, min(int(expires_in_seconds), PRIVATE_FILE_URL_TTL_SECONDS))
    access_url = storage.generate_access_url(
        storage_key=record["storage_key"],
        is_private=record["is_private"],
        expires_in_seconds=ttl,
    )
    is_signed = bool(record["is_private"] or "X-Amz-Signature=" in access_url)
    return {
        "id": record["id"],
        "purpose": record["purpose"],
        "is_private": record["is_private"],
        "original_filename": record["original_filename"],
        "mime_type": record["mime_type"],
        "size_bytes": record["size_bytes"],
        "url": access_url,
        "expires_in_seconds": ttl if is_signed else None,
    }


def delete_stored_file(
    *,
    file_id: str,
    requester_user_id: str,
    requester_role: str,
    backend: StorageBackend | None = None,
    db_conn: Any | None = None,
    atomic_factory: Callable[[], ContextManager[Any]] = _default_atomic,
) -> dict[str, Any]:
    """Delete a stored file owned by the requester (or by super_admin) safely."""
    parsed_id = _parse_uuid(file_id)
    conn = db_conn if db_conn is not None else _default_db_conn()
    storage = backend if backend is not None else get_storage_backend()

    with atomic_factory():
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, storage_key, purpose, uploaded_by_user_id
                FROM stored_files
                WHERE id = %s
                FOR UPDATE
                """,
                [parsed_id],
            )
            row = cursor.fetchone()
            if row is None:
                raise StorageError("فایل موردنظر یافت نشد.", status_code=404, code="file_not_found")
            storage_key = str(row[1])
            owner_id = str(row[3]) if row[3] is not None else None
            if requester_role != "super_admin" and owner_id != str(requester_user_id):
                raise StorageError("شما مجوز حذف این فایل را ندارید.", status_code=403, code="file_delete_denied")

            cursor.execute(
                """
                SELECT 1
                FROM (
                    SELECT 1 WHERE EXISTS (SELECT 1 FROM users WHERE avatar_file_id = %s)
                    UNION ALL
                    SELECT 1 WHERE EXISTS (SELECT 1 FROM club_images WHERE file_id = %s)
                    UNION ALL
                    SELECT 1 WHERE EXISTS (SELECT 1 FROM club_reports WHERE evidence_file_id = %s)
                    UNION ALL
                    SELECT 1 WHERE EXISTS (SELECT 1 FROM club_management_requests WHERE document_file_id = %s)
                ) refs
                LIMIT 1
                """,
                [parsed_id, parsed_id, parsed_id, parsed_id],
            )
            if cursor.fetchone() is not None:
                raise StorageError(
                    "این فایل در حال حاضر به یک پروفایل، تصویر باشگاه، گزارش یا درخواست مدیریت متصل است و امکان حذف مستقیم آن وجود ندارد.",
                    status_code=409,
                    code="file_in_use",
                )

            cursor.execute("DELETE FROM stored_files WHERE id = %s", [parsed_id])

    remote_deleted = _safe_delete_remote(storage, storage_key, context="delete_stored_file")
    return {"id": parsed_id, "deleted": True, "remote_deleted": remote_deleted}


def replace_user_avatar(
    *,
    user_id: str,
    filename: str,
    declared_mime_type: str,
    content: bytes,
    backend: StorageBackend | None = None,
    db_conn: Any | None = None,
    atomic_factory: Callable[[], ContextManager[Any]] = _default_atomic,
) -> dict[str, Any]:
    """Upload a new avatar, atomically update ``users``, and clean up old object after commit."""
    storage = backend if backend is not None else get_storage_backend()
    _ensure_backend_ready(storage, require_public_url=True)

    validated = validate_upload(
        purpose="avatar",
        filename=filename,
        declared_mime_type=declared_mime_type,
        content=content,
    )
    stored = storage.put_object(upload=validated, content=content)
    if not stored.public_url:
        _safe_delete_remote(storage, stored.storage_key, context="missing_public_url")
        raise StorageError(
            "نشانی عمومی پایدار (OBJECT_STORAGE_PUBLIC_BASE_URL) برای ذخیره لینک تصویر پروفایل پیکربندی نشده است.",
            status_code=501,
            code="storage_public_base_url_required",
        )

    conn = db_conn if db_conn is not None else _default_db_conn()
    now = datetime.now(timezone.utc)
    old_file_id: str | None = None
    old_storage_key: str | None = None

    try:
        with atomic_factory():
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT u.avatar_file_id, sf.storage_key
                    FROM users u
                    LEFT JOIN stored_files sf ON sf.id = u.avatar_file_id
                    WHERE u.id = %s AND u.deleted_at IS NULL AND u.is_active = TRUE
                    FOR UPDATE OF u
                    """,
                    [str(user_id)],
                )
                current = cursor.fetchone()
                if current is None:
                    raise StorageError("حساب کاربری فعال یافت نشد.", status_code=404, code="user_not_found")
                old_file_id = str(current[0]) if current[0] is not None else None
                old_storage_key = str(current[1]) if current[1] is not None else None

                cursor.execute(
                    """
                    INSERT INTO stored_files (
                        storage_key,
                        original_filename,
                        mime_type,
                        size_bytes,
                        purpose,
                        uploaded_by_user_id,
                        is_private
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    [
                        stored.storage_key,
                        validated.original_filename,
                        validated.mime_type,
                        validated.size_bytes,
                        "avatar",
                        str(user_id),
                        False,
                    ],
                )
                new_file_id = str(cursor.fetchone()[0])

                cursor.execute(
                    """
                    UPDATE users
                    SET avatar_file_id = %s, avatar_url = %s, updated_at = %s
                    WHERE id = %s AND deleted_at IS NULL AND is_active = TRUE
                    """,
                    [new_file_id, stored.public_url, now, str(user_id)],
                )

                if old_file_id and old_file_id != new_file_id:
                    cursor.execute("DELETE FROM stored_files WHERE id = %s", [old_file_id])
    except Exception:
        _safe_delete_remote(storage, stored.storage_key, context="avatar_replace_rollback")
        raise

    if old_storage_key and old_storage_key != stored.storage_key:
        _safe_delete_remote(storage, old_storage_key, context="avatar_replace_old_cleanup")

    return {
        "avatar_file_id": new_file_id,
        "avatar_url": stored.public_url,
    }


def remove_user_avatar(
    *,
    user_id: str,
    backend: StorageBackend | None = None,
    db_conn: Any | None = None,
    atomic_factory: Callable[[], ContextManager[Any]] = _default_atomic,
) -> dict[str, Any]:
    """Clear user avatar fields and delete previous remote object after DB commit."""
    conn = db_conn if db_conn is not None else _default_db_conn()
    storage = backend if backend is not None else get_storage_backend()
    now = datetime.now(timezone.utc)
    old_file_id: str | None = None
    old_storage_key: str | None = None

    with atomic_factory():
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT u.avatar_file_id, sf.storage_key
                FROM users u
                LEFT JOIN stored_files sf ON sf.id = u.avatar_file_id
                WHERE u.id = %s AND u.deleted_at IS NULL AND u.is_active = TRUE
                FOR UPDATE OF u
                """,
                [str(user_id)],
            )
            row = cursor.fetchone()
            if row is None:
                raise StorageError("حساب کاربری فعال یافت نشد.", status_code=404, code="user_not_found")
            old_file_id = str(row[0]) if row[0] is not None else None
            old_storage_key = str(row[1]) if row[1] is not None else None

            cursor.execute(
                """
                UPDATE users
                SET avatar_file_id = NULL, avatar_url = '', updated_at = %s
                WHERE id = %s AND deleted_at IS NULL AND is_active = TRUE
                """,
                [now, str(user_id)],
            )
            if old_file_id:
                cursor.execute("DELETE FROM stored_files WHERE id = %s", [old_file_id])

    remote_deleted = False
    if old_storage_key:
        remote_deleted = _safe_delete_remote(storage, old_storage_key, context="avatar_delete")

    return {"removed": True, "remote_deleted": remote_deleted}


def add_club_image_upload(
    *,
    club_id: str,
    user_id: str,
    user_role: str,
    filename: str,
    declared_mime_type: str,
    content: bytes,
    alt_text: str = "",
    make_primary: bool = False,
    backend: StorageBackend | None = None,
    db_conn: Any | None = None,
    atomic_factory: Callable[[], ContextManager[Any]] = _default_atomic,
    perm_checker: Callable[[str, str], bool] = _default_has_sub_admin_perm,
) -> dict[str, Any]:
    """Upload and attach a club gallery image with strict ownership/RBAC enforcement."""
    club_uuid = _parse_uuid(club_id, field_name="club_id")
    storage = backend if backend is not None else get_storage_backend()
    _ensure_backend_ready(storage, require_public_url=True)

    conn = db_conn if db_conn is not None else _default_db_conn()
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, manager_user_id
            FROM clubs
            WHERE id = %s AND deleted_at IS NULL
            LIMIT 1
            """,
            [club_uuid],
        )
        club_row = cursor.fetchone()
    if club_row is None:
        raise StorageError("باشگاه موردنظر یافت نشد.", status_code=404, code="club_not_found")

    manager_id = str(club_row[1]) if club_row[1] is not None else None
    is_owner = user_role == "manager" and manager_id == str(user_id)
    is_admin = _has_any_permission(user_id, user_role, ("clubs",), perm_checker=perm_checker)
    if not (is_owner or is_admin):
        raise StorageError("شما مجوز بارگذاری تصویر برای این باشگاه را ندارید.", status_code=403, code="club_access_denied")

    validated = validate_upload(
        purpose="club_image",
        filename=filename,
        declared_mime_type=declared_mime_type,
        content=content,
    )
    stored = storage.put_object(upload=validated, content=content)
    if not stored.public_url:
        _safe_delete_remote(storage, stored.storage_key, context="club_image_missing_public_url")
        raise StorageError(
            "نشانی عمومی پایدار (OBJECT_STORAGE_PUBLIC_BASE_URL) برای ذخیره لینک تصویر باشگاه پیکربندی نشده است.",
            status_code=501,
            code="storage_public_base_url_required",
        )

    clean_alt = str(alt_text or "").strip()[:200]
    try:
        with atomic_factory():
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT COUNT(*), COALESCE(MAX(sort_order), -1), COALESCE(BOOL_OR(is_primary), FALSE) FROM club_images WHERE club_id = %s",
                    [club_uuid],
                )
                count, max_sort, has_primary = cursor.fetchone()
                if int(count) >= MAX_CLUB_IMAGES_PER_CLUB:
                    raise StorageError(
                        f"حداکثر {MAX_CLUB_IMAGES_PER_CLUB} تصویر برای هر باشگاه مجاز است.",
                        status_code=409,
                        code="club_image_limit_reached",
                    )

                cursor.execute(
                    """
                    INSERT INTO stored_files (
                        storage_key,
                        original_filename,
                        mime_type,
                        size_bytes,
                        purpose,
                        uploaded_by_user_id,
                        is_private
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    [
                        stored.storage_key,
                        validated.original_filename,
                        validated.mime_type,
                        validated.size_bytes,
                        "club_image",
                        str(user_id),
                        False,
                    ],
                )
                file_id = str(cursor.fetchone()[0])

                should_primary = bool(make_primary or not has_primary)
                if should_primary and has_primary:
                    cursor.execute(
                        "UPDATE club_images SET is_primary = FALSE WHERE club_id = %s AND is_primary = TRUE",
                        [club_uuid],
                    )
                next_order = max(0, int(max_sort) + 1)
                cursor.execute(
                    """
                    INSERT INTO club_images (club_id, file_id, image_url, alt_text, sort_order, is_primary)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING id, club_id, file_id, image_url, alt_text, sort_order, is_primary, created_at
                    """,
                    [club_uuid, file_id, stored.public_url, clean_alt, next_order, should_primary],
                )
                img_row = cursor.fetchone()
    except Exception:
        _safe_delete_remote(storage, stored.storage_key, context="club_image_insert_rollback")
        raise

    return {
        "id": str(img_row[0]),
        "club_id": str(img_row[1]),
        "file_id": str(img_row[2]) if img_row[2] is not None else None,
        "image_url": str(img_row[3]),
        "alt_text": str(img_row[4] or ""),
        "sort_order": int(img_row[5]),
        "is_primary": bool(img_row[6]),
        "created_at": _iso_or_none(img_row[7]),
    }


def lookup_club_image_storage_ref(
    *,
    club_id: str,
    image_id: str,
    db_conn: Any | None = None,
) -> tuple[str | None, str | None]:
    """Fetch ``(file_id, storage_key)`` linked to a club image before deleting the row."""
    try:
        parsed_club_id = str(uuid.UUID(str(club_id or "").strip()))
        parsed_image_id = str(uuid.UUID(str(image_id or "").strip()))
    except (ValueError, TypeError, AttributeError):
        return None, None
    conn = db_conn if db_conn is not None else _default_db_conn()
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT ci.file_id, sf.storage_key
            FROM club_images ci
            LEFT JOIN stored_files sf ON sf.id = ci.file_id
            WHERE ci.id = %s AND ci.club_id = %s
            LIMIT 1
            """,
            [parsed_image_id, parsed_club_id],
        )
        row = cursor.fetchone()
    if row is None:
        return None, None
    return (
        str(row[0]) if row[0] is not None else None,
        str(row[1]) if row[1] is not None else None,
    )


def cleanup_orphaned_club_image_file(
    *,
    file_id: str | None,
    storage_key: str | None,
    backend: StorageBackend | None = None,
    db_conn: Any | None = None,
    atomic_factory: Callable[[], ContextManager[Any]] = _default_atomic,
) -> bool:
    """Remove unreferenced ``stored_files`` metadata and remote object after club image deletion."""
    if not file_id:
        return False
    conn = db_conn if db_conn is not None else _default_db_conn()
    storage = backend if backend is not None else get_storage_backend()
    with atomic_factory():
        with conn.cursor() as cursor:
            cursor.execute("SELECT 1 FROM club_images WHERE file_id = %s LIMIT 1", [file_id])
            if cursor.fetchone() is not None:
                return False
            cursor.execute("DELETE FROM stored_files WHERE id = %s", [file_id])
    if storage_key:
        return _safe_delete_remote(storage, storage_key, context="club_image_delete")
    return False
