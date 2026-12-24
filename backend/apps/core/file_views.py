"""REST API views for secure stored file upload, authorized URL issuance, and deletion (`/api/files/*`)."""

from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.permissions import (
    IsAuthenticatedActive,
    get_client_ip,
    is_active_authenticated_user,
)
from apps.accounts.rate_limit import enforce_auth_rate_limit
from apps.accounts.views import csrf_enforced
from apps.core.file_services import (
    delete_stored_file,
    get_authorized_file_access,
    upload_and_record_file,
)
from apps.core.storage import StorageError, UPLOAD_POLICIES

_PRIVATE_UPLOAD_PURPOSES = frozenset({"report_evidence", "management_document"})


def _storage_error_response(exc: StorageError) -> Response:
    return Response(
        {"detail": exc.message, "code": exc.code},
        status=exc.status_code,
    )


def _rate_limited_response(retry_after_seconds: int, *, unavailable: bool = False) -> Response:
    wait = max(1, int(retry_after_seconds))
    if unavailable:
        response = Response(
            {
                "detail": "سرویس کنترل درخواست‌ها موقتاً در دسترس نیست. لطفاً کمی بعد دوباره تلاش کنید.",
                "code": "rate_limit_unavailable",
                "retry_after_seconds": wait,
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
        response["Retry-After"] = str(wait)
        return response
    response = Response(
        {
            "detail": f"تعداد درخواست‌ها بیش از حد مجاز است. لطفاً {wait} ثانیه دیگر تلاش کنید.",
            "code": "rate_limited",
            "retry_after_seconds": wait,
        },
        status=status.HTTP_429_TOO_MANY_REQUESTS,
    )
    response["Retry-After"] = str(wait)
    return response


@csrf_enforced
@api_view(["POST"])
@permission_classes([IsAuthenticatedActive])
def file_upload_view(request: Request) -> Response:
    """Upload private supporting files (`report_evidence` or `management_document`).

    `avatar` and `club_image` must use their dedicated owner-checked endpoints.
    """
    purpose = str(request.data.get("purpose") or "").strip()
    if purpose in {"avatar", "club_image"}:
        return Response(
            {
                "detail": "برای بارگذاری تصویر پروفایل یا گالری باشگاه از مسیر اختصاصی آن استفاده کنید.",
                "code": "use_dedicated_endpoint",
            },
            status=status.HTTP_400_BAD_REQUEST,
        )
    if purpose not in _PRIVATE_UPLOAD_PURPOSES:
        return Response(
            {"detail": "نوع فایل ارسالی پشتیبانی نمی‌شود.", "code": "invalid_file_purpose"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    user_id = str(request.user.id)
    limit = enforce_auth_rate_limit(
        action="file_upload",
        ip_address=get_client_ip(request),
        subject=user_id,
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    uploaded = request.FILES.get("file")
    if uploaded is None:
        return Response(
            {"detail": "هیچ فایلی برای بارگذاری ارسال نشده است.", "code": "missing_file"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    max_bytes = UPLOAD_POLICIES[purpose].max_bytes
    if int(getattr(uploaded, "size", 0) or 0) > max_bytes:
        max_mb = max(1, max_bytes // (1024 * 1024))
        return Response(
            {"detail": f"حجم فایل نباید بیشتر از {max_mb} مگابایت باشد.", "code": "file_too_large"},
            status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )

    content = uploaded.read(max_bytes + 1)
    try:
        record, _ = upload_and_record_file(
            user_id=user_id,
            purpose=purpose,
            filename=str(getattr(uploaded, "name", "") or "file"),
            declared_mime_type=str(getattr(uploaded, "content_type", "") or ""),
            content=content,
            require_public_url=False,
        )
    except StorageError as exc:
        return _storage_error_response(exc)

    return Response(
        {
            "detail": "فایل با موفقیت بارگذاری شد.",
            "file": {
                "id": record["id"],
                "purpose": record["purpose"],
                "original_filename": record["original_filename"],
                "mime_type": record["mime_type"],
                "size_bytes": record["size_bytes"],
                "is_private": record["is_private"],
                "created_at": record["created_at"],
            },
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def file_access_view(request: Request, file_id: str) -> Response:
    """Issue a safe public URL or short-lived signed download URL after RBAC check."""
    authenticated = is_active_authenticated_user(request.user)
    requester_id = str(request.user.id) if authenticated else None
    requester_role = str(getattr(request.user, "role", "")) if authenticated else None

    try:
        payload = get_authorized_file_access(
            file_id=file_id,
            requester_user_id=requester_id,
            requester_role=requester_role,
        )
    except StorageError as exc:
        return _storage_error_response(exc)

    response = Response(payload, status=status.HTTP_200_OK)
    if payload["is_private"]:
        response["Cache-Control"] = "private, no-store"
    return response


@csrf_enforced
@api_view(["DELETE"])
@permission_classes([IsAuthenticatedActive])
def file_delete_view(request: Request, file_id: str) -> Response:
    """Delete a stored file owned by the authenticated user (or by super_admin)."""
    try:
        result = delete_stored_file(
            file_id=file_id,
            requester_user_id=str(request.user.id),
            requester_role=str(getattr(request.user, "role", "")),
        )
    except StorageError as exc:
        return _storage_error_response(exc)
    return Response(
        {"detail": "فایل با موفقیت حذف شد.", **result},
        status=status.HTTP_200_OK,
    )
