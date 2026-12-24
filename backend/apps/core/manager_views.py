"""Club Manager REST API views (`/api/manager/*`).

All endpoints enforce:
- ``IsClubManager`` (active, non-deleted user with role == 'manager')
- Strict server-side ownership scoped to ``request.user.id`` in ``manager_services``
- ``@csrf_enforced`` on every state-changing method
- Rate limiting on updates and change request creation
"""

from __future__ import annotations

from django.conf import settings
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.permissions import IsClubManager, get_client_ip
from apps.accounts.rate_limit import enforce_auth_rate_limit
from apps.accounts.views import csrf_enforced
from apps.core.file_services import (
    add_club_image_upload,
    cleanup_orphaned_club_image_file,
    lookup_club_image_storage_ref,
)
from apps.core.manager_services import (
    ManagerFeatureError,
    create_managed_club_change_request,
    delete_managed_club_image,
    delete_pending_change_request,
    get_managed_club_analytics,
    get_managed_club_for_user,
    list_managed_club_change_requests,
    list_managed_club_history,
    list_managed_club_images,
    reorder_managed_club_images,
    set_primary_managed_club_image,
    update_managed_club_hours,
    update_managed_club_info,
    update_managed_club_sports_facilities,
)
from apps.core.storage import StorageError, UPLOAD_POLICIES


def _manager_error_response(exc: ManagerFeatureError) -> Response:
    payload: dict[str, object] = {
        "detail": exc.message,
        "code": exc.code,
    }
    if exc.field:
        payload["field"] = exc.field
    return Response(payload, status=exc.status_code)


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
@api_view(["GET", "PATCH"])
@permission_classes([IsClubManager])
def manager_club_view(request: Request) -> Response:
    """View or instantly update allowlisted minor info for the manager's owned club."""
    user_id = str(request.user.id)
    if request.method == "GET":
        requested_club_id = request.query_params.get("club_id")
        try:
            club = get_managed_club_for_user(user_id, requested_club_id=requested_club_id)
        except ManagerFeatureError as exc:
            return _manager_error_response(exc)
        return Response(
            {
                "club": club,
                "storage_upload_available": bool(getattr(settings, "CLUB_IMAGE_STORAGE_CONFIGURED", False)),
            },
            status=status.HTTP_200_OK,
        )

    limit = enforce_auth_rate_limit(
        action="manager_club_update",
        ip_address=get_client_ip(request),
        subject=user_id,
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)

    try:
        club = update_managed_club_info(user_id, request.data)
    except ManagerFeatureError as exc:
        return _manager_error_response(exc)
    return Response(
        {
            "detail": "تغییرات اطلاعات باشگاه با موفقیت ذخیره و منتشر شد.",
            "club": club,
        },
        status=status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["PUT"])
@permission_classes([IsClubManager])
def manager_club_sports_facilities_view(request: Request) -> Response:
    """Replace active sports and standard facilities linked to the manager's club."""
    user_id = str(request.user.id)
    limit = enforce_auth_rate_limit(
        action="manager_club_update",
        ip_address=get_client_ip(request),
        subject=user_id,
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)

    try:
        club = update_managed_club_sports_facilities(user_id, request.data)
    except ManagerFeatureError as exc:
        return _manager_error_response(exc)
    return Response(
        {
            "detail": "رشته‌های ورزشی و امکانات باشگاه با موفقیت به‌روزرسانی شد.",
            "club": club,
        },
        status=status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["PUT"])
@permission_classes([IsClubManager])
def manager_club_hours_view(request: Request) -> Response:
    """Update operating hours for the manager's club."""
    user_id = str(request.user.id)
    limit = enforce_auth_rate_limit(
        action="manager_club_update",
        ip_address=get_client_ip(request),
        subject=user_id,
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)

    try:
        club = update_managed_club_hours(user_id, request.data)
    except ManagerFeatureError as exc:
        return _manager_error_response(exc)
    return Response(
        {
            "detail": "ساعات فعالیت باشگاه با موفقیت ذخیره شد.",
            "club": club,
        },
        status=status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["GET", "POST"])
@permission_classes([IsClubManager])
def manager_club_images_view(request: Request) -> Response:
    """List club images or upload a new verified image when Object Storage is ready."""
    user_id = str(request.user.id)
    if request.method == "GET":
        try:
            images = list_managed_club_images(user_id)
        except ManagerFeatureError as exc:
            return _manager_error_response(exc)
        return Response(
            {
                "count": len(images),
                "results": images,
                "storage_upload_available": bool(getattr(settings, "CLUB_IMAGE_STORAGE_CONFIGURED", False)),
            },
            status=status.HTTP_200_OK,
        )

    if not getattr(settings, "CLUB_IMAGE_STORAGE_CONFIGURED", False):
        return Response(
            {
                "detail": "زیرساخت ذخیره‌سازی امن فایل (Object Storage) و پردازش تصویر هنوز پیکربندی نشده است؛ بارگذاری تصویر جدید در حال حاضر غیرفعال است.",
                "code": "storage_not_configured",
            },
            status=status.HTTP_501_NOT_IMPLEMENTED,
        )

    limit = enforce_auth_rate_limit(
        action="club_image_upload",
        ip_address=get_client_ip(request),
        subject=user_id,
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    try:
        club = get_managed_club_for_user(user_id)
    except ManagerFeatureError as exc:
        return _manager_error_response(exc)

    uploaded = request.FILES.get("file")
    if uploaded is None:
        return Response(
            {"detail": "هیچ فایل تصویری برای گالری ارسال نشده است.", "code": "missing_file"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    max_bytes = UPLOAD_POLICIES["club_image"].max_bytes
    if int(getattr(uploaded, "size", 0) or 0) > max_bytes:
        max_mb = max(1, max_bytes // (1024 * 1024))
        return Response(
            {"detail": f"حجم تصویر باشگاه نباید بیشتر از {max_mb} مگابایت باشد.", "code": "file_too_large"},
            status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )

    alt_text = str(request.data.get("alt_text") or "").strip()[:200]
    raw_primary = request.data.get("is_primary")
    make_primary = str(raw_primary).strip().lower() in {"1", "true", "yes", "on"} if raw_primary is not None else False
    content = uploaded.read(max_bytes + 1)

    try:
        image = add_club_image_upload(
            club_id=club["id"],
            user_id=user_id,
            user_role=str(getattr(request.user, "role", "")),
            filename=str(getattr(uploaded, "name", "") or "club-image"),
            declared_mime_type=str(getattr(uploaded, "content_type", "") or ""),
            content=content,
            alt_text=alt_text,
            make_primary=make_primary,
        )
    except StorageError as exc:
        return Response({"detail": exc.message, "code": exc.code}, status=exc.status_code)

    return Response(
        {
            "detail": "تصویر با موفقیت به گالری باشگاه اضافه شد.",
            "image": image,
        },
        status=status.HTTP_201_CREATED,
    )


@csrf_enforced
@api_view(["PUT"])
@permission_classes([IsClubManager])
def manager_club_images_reorder_view(request: Request) -> Response:
    """Reorder existing club images owned by the signed-in manager."""
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        images = reorder_managed_club_images(str(request.user.id), request.data.get("image_ids"))
    except ManagerFeatureError as exc:
        return _manager_error_response(exc)
    return Response(
        {
            "detail": "ترتیب تصاویر با موفقیت ذخیره شد.",
            "results": images,
        },
        status=status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["POST"])
@permission_classes([IsClubManager])
def manager_club_image_primary_view(request: Request, image_id: str) -> Response:
    """Set one existing club image as primary."""
    try:
        images = set_primary_managed_club_image(str(request.user.id), image_id)
    except ManagerFeatureError as exc:
        return _manager_error_response(exc)
    return Response(
        {
            "detail": "تصویر اصلی مجموعه به‌روزرسانی شد.",
            "results": images,
        },
        status=status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["DELETE"])
@permission_classes([IsClubManager])
def manager_club_image_delete_view(request: Request, image_id: str) -> Response:
    """Delete an existing club image and clean up its unreferenced remote file."""
    user_id = str(request.user.id)
    file_id: str | None = None
    storage_key: str | None = None
    try:
        club = get_managed_club_for_user(user_id)
        file_id, storage_key = lookup_club_image_storage_ref(club_id=club["id"], image_id=image_id)
        images = delete_managed_club_image(user_id, image_id)
    except ManagerFeatureError as exc:
        return _manager_error_response(exc)
    cleanup_orphaned_club_image_file(file_id=file_id, storage_key=storage_key)
    return Response(
        {
            "detail": "تصویر با موفقیت حذف شد.",
            "results": images,
        },
        status=status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["GET", "POST"])
@permission_classes([IsClubManager])
def manager_change_requests_view(request: Request) -> Response:
    """List or submit approval-required change requests for the manager's owned club."""
    user_id = str(request.user.id)
    if request.method == "GET":
        try:
            results = list_managed_club_change_requests(user_id)
        except ManagerFeatureError as exc:
            return _manager_error_response(exc)
        return Response({"count": len(results), "results": results}, status=status.HTTP_200_OK)

    limit = enforce_auth_rate_limit(
        action="manager_change_request_create",
        ip_address=get_client_ip(request),
        subject=user_id,
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)

    try:
        record = create_managed_club_change_request(user_id, request.data)
    except ManagerFeatureError as exc:
        return _manager_error_response(exc)
    return Response(
        {
            "detail": "درخواست تغییر با موفقیت ثبت شد و برای بررسی ادمین ارسال گردید.",
            "request": record,
        },
        status=status.HTTP_201_CREATED,
    )


@csrf_enforced
@api_view(["DELETE"])
@permission_classes([IsClubManager])
def manager_change_request_delete_view(request: Request, request_id: str) -> Response:
    """Cancel a still-pending change request belonging to the manager's owned club."""
    try:
        delete_pending_change_request(str(request.user.id), request_id)
    except ManagerFeatureError as exc:
        return _manager_error_response(exc)
    return Response(
        {"detail": "درخواست تغییر با موفقیت لغو شد."},
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsClubManager])
def manager_history_view(request: Request) -> Response:
    """List edit history for the manager's owned club."""
    try:
        limit_raw = int(request.query_params.get("limit", "50"))
    except (TypeError, ValueError):
        limit_raw = 50
    try:
        results = list_managed_club_history(str(request.user.id), limit=limit_raw)
    except ManagerFeatureError as exc:
        return _manager_error_response(exc)
    return Response({"count": len(results), "results": results}, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([IsClubManager])
def manager_analytics_view(request: Request) -> Response:
    """Return real aggregated analytics for the manager's owned club (never fabricated)."""
    period = request.query_params.get("period", "daily")
    try:
        payload = get_managed_club_analytics(str(request.user.id), period=period)
    except ManagerFeatureError as exc:
        return _manager_error_response(exc)
    return Response(payload, status=status.HTTP_200_OK)
