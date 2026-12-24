"""Authenticated user feature REST views and public contact form endpoint.

All private endpoints enforce:
- ``IsAuthenticatedActive`` (valid, active, non-deleted server session)
- ``@csrf_enforced`` on every state-changing method (POST/PATCH/PUT/DELETE)
- Ownership derived strictly from ``request.user.id``
- Privacy-safe rate limiting on profile updates, reports, management requests,
  and contact messages
"""

from __future__ import annotations

from django.conf import settings
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.models import User
from apps.accounts.permissions import (
    IsAuthenticatedActive,
    get_client_ip,
    is_active_authenticated_user,
)
from apps.accounts.rate_limit import enforce_auth_rate_limit
from apps.accounts.serializers import UserPublicSerializer
from apps.accounts.views import csrf_enforced
from apps.core.file_services import remove_user_avatar, replace_user_avatar
from apps.core.storage import StorageError, UPLOAD_POLICIES
from apps.core.user_services import (
    UserFeatureError,
    add_compare_club,
    add_favorite_club,
    add_favorite_sport,
    clear_all_user_notifications,
    clear_compare_clubs,
    create_club_registration_request,
    create_club_report,
    create_contact_message,
    create_management_request,
    delete_user_notification,
    get_user_compare,
    get_user_favorites,
    list_user_club_registrations,
    list_user_management_requests,
    list_user_notifications,
    list_user_reports,
    mark_all_user_notifications_read,
    mark_user_notification_read,
    parse_profile_update,
    remove_compare_club,
    remove_favorite_club,
    remove_favorite_sport,
    replace_compare_clubs,
    update_user_profile,
)


def _feature_error_response(exc: UserFeatureError) -> Response:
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
            "detail": f"تعداد درخواست‌ها بیش از حد مجاز است. لطفاً {wait} ثانیه دیگر دوباره تلاش کنید.",
            "code": "rate_limited",
            "retry_after_seconds": wait,
        },
        status=status.HTTP_429_TOO_MANY_REQUESTS,
    )
    response["Retry-After"] = str(wait)
    return response


def _reload_active_user(user_id: object) -> User:
    return (
        User.objects.select_related("city")
        .get(pk=user_id, deleted_at__isnull=True, is_active=True)
    )


# ---------------------------------------------------------------------------
# Profile & Avatar
# ---------------------------------------------------------------------------

@csrf_enforced
@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticatedActive])
def user_profile_view(request: Request) -> Response:
    """View or update allowlisted profile fields for the signed-in user."""
    if request.method == "GET":
        fresh_user = _reload_active_user(request.user.id)
        return Response({"user": UserPublicSerializer(fresh_user).data}, status=status.HTTP_200_OK)

    limit = enforce_auth_rate_limit(
        action="profile_update",
        ip_address=get_client_ip(request),
        subject=str(request.user.id),
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    try:
        payload = parse_profile_update(request.data)
        update_user_profile(str(request.user.id), payload)
    except UserFeatureError as exc:
        return _feature_error_response(exc)

    fresh_user = _reload_active_user(request.user.id)
    return Response(
        {
            "detail": "اطلاعات پروفایل با موفقیت ذخیره شد.",
            "user": UserPublicSerializer(fresh_user).data,
        },
        status=status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["POST", "DELETE"])
@permission_classes([IsAuthenticatedActive])
def user_avatar_view(request: Request) -> Response:
    """Upload a verified user avatar (when storage is ready) or clear avatar metadata cleanly."""
    user_id = str(request.user.id)
    if request.method == "DELETE":
        try:
            result = remove_user_avatar(user_id=user_id)
        except StorageError as exc:
            return Response({"detail": exc.message, "code": exc.code}, status=exc.status_code)

        fresh_user = _reload_active_user(request.user.id)
        return Response(
            {
                "detail": "تصویر پروفایل حذف شد.",
                "remote_deleted": result["remote_deleted"],
                "user": UserPublicSerializer(fresh_user).data,
            },
            status=status.HTTP_200_OK,
        )

    if not getattr(settings, "AVATAR_STORAGE_CONFIGURED", False):
        return Response(
            {
                "detail": "زیرساخت ذخیره‌سازی امن فایل (Object Storage) هنوز پیکربندی نشده است؛ بارگذاری تصویر پروفایل در حال حاضر غیرفعال است.",
                "code": "storage_not_configured",
            },
            status=status.HTTP_501_NOT_IMPLEMENTED,
        )

    limit = enforce_auth_rate_limit(
        action="avatar_upload",
        ip_address=get_client_ip(request),
        subject=user_id,
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    uploaded = request.FILES.get("file")
    if uploaded is None:
        return Response(
            {"detail": "هیچ فایل تصویری برای پروفایل ارسال نشده است.", "code": "missing_file"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    max_bytes = UPLOAD_POLICIES["avatar"].max_bytes
    if int(getattr(uploaded, "size", 0) or 0) > max_bytes:
        max_mb = max(1, max_bytes // (1024 * 1024))
        return Response(
            {"detail": f"حجم تصویر پروفایل نباید بیشتر از {max_mb} مگابایت باشد.", "code": "file_too_large"},
            status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )

    content = uploaded.read(max_bytes + 1)
    try:
        replace_user_avatar(
            user_id=user_id,
            filename=str(getattr(uploaded, "name", "") or "avatar"),
            declared_mime_type=str(getattr(uploaded, "content_type", "") or ""),
            content=content,
        )
    except StorageError as exc:
        return Response({"detail": exc.message, "code": exc.code}, status=exc.status_code)

    fresh_user = _reload_active_user(request.user.id)
    return Response(
        {
            "detail": "تصویر پروفایل با موفقیت به‌روزرسانی شد.",
            "user": UserPublicSerializer(fresh_user).data,
        },
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticatedActive])
def user_profile_export_view(request: Request) -> Response:
    """Export the authenticated user's own non-sensitive profile, favorites, and comparisons."""
    fresh_user = _reload_active_user(request.user.id)
    favorites = get_user_favorites(str(request.user.id))
    compare = get_user_compare(str(request.user.id))
    return Response(
        {
            "exported_at": timezone.now().isoformat(),
            "profile": UserPublicSerializer(fresh_user).data,
            "favorites": {
                "club_ids": favorites["club_ids"],
                "sport_ids": favorites["sport_ids"],
            },
            "compare": {
                "club_ids": compare["club_ids"],
            },
        },
        status=status.HTTP_200_OK,
    )


# ---------------------------------------------------------------------------
# Favorites (Clubs & Sports)
# ---------------------------------------------------------------------------

@api_view(["GET"])
@permission_classes([IsAuthenticatedActive])
def user_favorites_view(request: Request) -> Response:
    """Return the signed-in user's favorite clubs and sports."""
    return Response(get_user_favorites(str(request.user.id)), status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["POST"])
@permission_classes([IsAuthenticatedActive])
def user_favorite_club_add_view(request: Request) -> Response:
    club_id = request.data.get("club_id") if isinstance(request.data, dict) else None
    try:
        created, data = add_favorite_club(str(request.user.id), club_id)
    except UserFeatureError as exc:
        return _feature_error_response(exc)
    return Response(
        {
            "added": True,
            "created": created,
            **data,
        },
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["DELETE"])
@permission_classes([IsAuthenticatedActive])
def user_favorite_club_remove_view(request: Request, identifier: str) -> Response:
    try:
        deleted, data = remove_favorite_club(str(request.user.id), identifier)
    except UserFeatureError as exc:
        return _feature_error_response(exc)
    return Response(
        {
            "removed": deleted,
            **data,
        },
        status=status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["POST"])
@permission_classes([IsAuthenticatedActive])
def user_favorite_sport_add_view(request: Request) -> Response:
    sport_id = request.data.get("sport_id") if isinstance(request.data, dict) else None
    try:
        created, data = add_favorite_sport(str(request.user.id), sport_id)
    except UserFeatureError as exc:
        return _feature_error_response(exc)
    return Response(
        {
            "added": True,
            "created": created,
            **data,
        },
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["DELETE"])
@permission_classes([IsAuthenticatedActive])
def user_favorite_sport_remove_view(request: Request, identifier: str) -> Response:
    try:
        deleted, data = remove_favorite_sport(str(request.user.id), identifier)
    except UserFeatureError as exc:
        return _feature_error_response(exc)
    return Response(
        {
            "removed": deleted,
            **data,
        },
        status=status.HTTP_200_OK,
    )


# ---------------------------------------------------------------------------
# Club Comparison (Max 2 Clubs)
# ---------------------------------------------------------------------------

@csrf_enforced
@api_view(["GET", "POST", "PUT", "DELETE"])
@permission_classes([IsAuthenticatedActive])
def user_compare_view(request: Request) -> Response:
    """List, add (max 2), replace (max 2), or clear compared clubs for the signed-in user."""
    user_id = str(request.user.id)

    if request.method == "GET":
        return Response(get_user_compare(user_id), status=status.HTTP_200_OK)

    if request.method == "DELETE":
        return Response(clear_compare_clubs(user_id), status=status.HTTP_200_OK)

    if request.method == "PUT":
        club_ids = request.data.get("club_ids") if isinstance(request.data, dict) else None
        try:
            data = replace_compare_clubs(user_id, club_ids)
        except UserFeatureError as exc:
            return _feature_error_response(exc)
        return Response(data, status=status.HTTP_200_OK)

    club_id = request.data.get("club_id") if isinstance(request.data, dict) else None
    try:
        outcome, data = add_compare_club(user_id, club_id)
    except UserFeatureError as exc:
        return _feature_error_response(exc)
    return Response(
        {
            "status": outcome,
            **data,
        },
        status=status.HTTP_201_CREATED if outcome == "added" else status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["DELETE"])
@permission_classes([IsAuthenticatedActive])
def user_compare_remove_view(request: Request, identifier: str) -> Response:
    try:
        data = remove_compare_club(str(request.user.id), identifier)
    except UserFeatureError as exc:
        return _feature_error_response(exc)
    return Response(data, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------

@csrf_enforced
@api_view(["GET", "DELETE"])
@permission_classes([IsAuthenticatedActive])
def user_notifications_view(request: Request) -> Response:
    """List visible notifications or soft-delete all visible notifications for the user."""
    user_id = str(request.user.id)
    if request.method == "DELETE":
        return Response(clear_all_user_notifications(user_id), status=status.HTTP_200_OK)

    try:
        data = list_user_notifications(user_id, type_filter=request.query_params.get("type"))
    except UserFeatureError as exc:
        return _feature_error_response(exc)

    return Response(
        {
            **data,
            "sound_enabled": bool(getattr(request.user, "notification_sound_enabled", False)),
        },
        status=status.HTTP_200_OK,
    )


@csrf_enforced
@api_view(["POST"])
@permission_classes([IsAuthenticatedActive])
def user_notification_read_all_view(request: Request) -> Response:
    return Response(mark_all_user_notifications_read(str(request.user.id)), status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["POST"])
@permission_classes([IsAuthenticatedActive])
def user_notification_read_view(request: Request, notification_id: str) -> Response:
    try:
        data = mark_user_notification_read(str(request.user.id), notification_id)
    except UserFeatureError as exc:
        return _feature_error_response(exc)
    return Response(data, status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["DELETE"])
@permission_classes([IsAuthenticatedActive])
def user_notification_delete_view(request: Request, notification_id: str) -> Response:
    try:
        data = delete_user_notification(str(request.user.id), notification_id)
    except UserFeatureError as exc:
        return _feature_error_response(exc)
    return Response(data, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# Club Reports & Management Requests
# ---------------------------------------------------------------------------

@csrf_enforced
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticatedActive])
def user_reports_view(request: Request) -> Response:
    """List caller's own club reports or submit a new report."""
    user_id = str(request.user.id)
    if request.method == "GET":
        results = list_user_reports(user_id)
        return Response({"count": len(results), "results": results}, status=status.HTTP_200_OK)

    limit = enforce_auth_rate_limit(
        action="report_create",
        ip_address=get_client_ip(request),
        subject=user_id,
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)

    try:
        report = create_club_report(user_id, request.data)
    except UserFeatureError as exc:
        return _feature_error_response(exc)

    return Response(
        {
            "detail": "گزارش شما با موفقیت ثبت شد و در صف بررسی قرار گرفت.",
            "report": report,
        },
        status=status.HTTP_201_CREATED,
    )


@csrf_enforced
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticatedActive])
def user_management_requests_view(request: Request) -> Response:
    """List caller's own management requests or submit a new club management request."""
    user_id = str(request.user.id)
    if request.method == "GET":
        results = list_user_management_requests(user_id)
        return Response({"count": len(results), "results": results}, status=status.HTTP_200_OK)

    limit = enforce_auth_rate_limit(
        action="management_request_create",
        ip_address=get_client_ip(request),
        subject=user_id,
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)

    try:
        record = create_management_request(user_id, request.data)
    except UserFeatureError as exc:
        return _feature_error_response(exc)

    return Response(
        {
            "detail": "درخواست مدیریت باشگاه با موفقیت ثبت شد.",
            "request": record,
        },
        status=status.HTTP_201_CREATED,
    )


@csrf_enforced
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticatedActive])
def user_club_registrations_view(request: Request) -> Response:
    """List caller's submitted new clubs or create a pending club registration request."""
    user_id = str(request.user.id)
    if request.method == "GET":
        results = list_user_club_registrations(user_id)
        return Response({"count": len(results), "results": results}, status=status.HTTP_200_OK)

    limit = enforce_auth_rate_limit(
        action="club_registration_create",
        ip_address=get_client_ip(request),
        subject=user_id,
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)

    try:
        record = create_club_registration_request(user_id, request.data)
    except UserFeatureError as exc:
        return _feature_error_response(exc)

    return Response(
        {
            "detail": "درخواست ثبت مجموعه جدید با موفقیت ارسال شد و پس از بررسی مدیر سامانه منتشر می‌شود.",
            "club_registration": record,
        },
        status=status.HTTP_201_CREATED,
    )


# ---------------------------------------------------------------------------
# Public Contact Messages (Guest & Authenticated)
# ---------------------------------------------------------------------------

@csrf_enforced
@api_view(["POST"])
@permission_classes([AllowAny])
def contact_message_create_view(request: Request) -> Response:
    """Submit a contact message from either a guest or signed-in user."""
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)

    email_subject = str(request.data.get("sender_email") or "").strip().lower()[:120]
    limit = enforce_auth_rate_limit(
        action="contact_create",
        ip_address=get_client_ip(request),
        subject=email_subject or None,
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)

    owner_id = str(request.user.id) if is_active_authenticated_user(request.user) else None
    try:
        created = create_contact_message(request.data, user_id=owner_id)
    except UserFeatureError as exc:
        return _feature_error_response(exc)

    return Response(
        {
            "detail": "پیام شما با موفقیت ثبت شد. تیم پشتیبانی SPORTLINK در اسرع وقت بررسی خواهد کرد.",
            **created,
        },
        status=status.HTTP_201_CREATED,
    )
