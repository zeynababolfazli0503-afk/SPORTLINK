"""Admin Panel REST API views (`/api/panel/*`) with real server-side RBAC.

Permission mapping:
- Dashboard summary: ``IsStaffAdmin`` (recent reports preview gated by ``reports`` inside service)
- Users list & status: ``users``
- Sub-admins list & permissions: ``IsSuperAdmin`` ONLY
- Clubs list, create & status: ``clubs``
- Sports list & toggle: ``sports``
- Management requests: ``users`` OR ``clubs`` (or ``super_admin``)
- Change requests: ``changes``
- Reports & contact messages: ``reports``
- Broadcast announcements: ``announcements``
- Analytics: ``analytics``
- Platform settings: ``settings``
- Activity logs: ``activity_log``

Every state-changing endpoint enforces ``@csrf_enforced``, privacy-safe rate limits,
and writes an audit record to ``admin_activity_logs``.
"""

from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.permissions import (
    IsStaffAdmin,
    IsSuperAdmin,
    get_client_ip,
    make_admin_permission_class,
    make_any_admin_permission_class,
)
from apps.accounts.rate_limit import enforce_auth_rate_limit
from apps.accounts.views import csrf_enforced
from apps.core.admin_services import (
    AdminPanelError,
    create_admin_announcement,
    create_admin_club,
    get_admin_analytics_summary,
    get_admin_dashboard_summary,
    get_platform_settings,
    list_admin_activity_logs,
    list_admin_announcements,
    list_admin_change_requests,
    list_admin_clubs,
    list_admin_contact_messages,
    list_admin_management_requests,
    list_admin_reports,
    list_admin_sports,
    list_admin_users,
    list_sub_admins,
    review_admin_change_request,
    review_admin_management_request,
    review_admin_report,
    update_admin_club_status,
    update_admin_contact_message_status,
    update_admin_sport_active,
    update_admin_user_status,
    update_platform_settings,
    update_sub_admin_permissions,
)

CanManageUsers = make_admin_permission_class("users")
CanManageClubs = make_admin_permission_class("clubs")
CanManageSports = make_admin_permission_class("sports")
CanManageMgmtRequests = make_any_admin_permission_class("users", "clubs")
CanManageChanges = make_admin_permission_class("changes")
CanManageReports = make_admin_permission_class("reports")
CanManageAnnouncements = make_admin_permission_class("announcements")
CanViewAnalytics = make_admin_permission_class("analytics")
CanManageSettings = make_admin_permission_class("settings")
CanViewActivityLog = make_admin_permission_class("activity_log")


def _admin_error_response(exc: AdminPanelError) -> Response:
    payload: dict[str, object] = {"detail": exc.message, "code": exc.code}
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
            "detail": f"تعداد عملیات مدیریتی بیش از حد مجاز است. لطفاً {wait} ثانیه دیگر تلاش کنید.",
            "code": "rate_limited",
            "retry_after_seconds": wait,
        },
        status=status.HTTP_429_TOO_MANY_REQUESTS,
    )
    response["Retry-After"] = str(wait)
    return response


def _check_sensitive_limit(request: Request, *, action: str = "admin_sensitive_action") -> Response | None:
    limit = enforce_auth_rate_limit(
        action=action,
        ip_address=get_client_ip(request),
        subject=str(request.user.id),
    )
    if not limit.allowed:
        return _rate_limited_response(limit.retry_after_seconds, unavailable=limit.unavailable)
    return None


@api_view(["GET"])
@permission_classes([IsStaffAdmin])
def admin_dashboard_summary_view(request: Request) -> Response:
    return Response(get_admin_dashboard_summary(request.user), status=status.HTTP_200_OK)


# --- Users ---
@api_view(["GET"])
@permission_classes([CanManageUsers])
def admin_users_list_view(request: Request) -> Response:
    try:
        data = list_admin_users(
            search=request.query_params.get("q", ""),
            role_filter=request.query_params.get("role", ""),
            active_filter=request.query_params.get("is_active", ""),
            page=request.query_params.get("page", 1),
            page_size=request.query_params.get("page_size", 25),
        )
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response(data, status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["PATCH"])
@permission_classes([CanManageUsers])
def admin_user_status_view(request: Request, user_id: str) -> Response:
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        result = update_admin_user_status(request.user, user_id, request.data.get("is_active"))
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "وضعیت کاربر به‌روزرسانی شد.", "user": result}, status=status.HTTP_200_OK)


# --- Sub-Admins RBAC (Super Admin ONLY) ---
@api_view(["GET"])
@permission_classes([IsSuperAdmin])
def admin_sub_admins_list_view(request: Request) -> Response:
    results = list_sub_admins()
    return Response({"count": len(results), "results": results}, status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["PUT"])
@permission_classes([IsSuperAdmin])
def admin_sub_admin_permissions_view(request: Request, user_id: str) -> Response:
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        result = update_sub_admin_permissions(request.user, user_id, request.data.get("permissions"))
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "سطح دسترسی مدیر فرعی به‌روزرسانی شد.", "sub_admin": result}, status=status.HTTP_200_OK)


# --- Clubs ---
@csrf_enforced
@api_view(["GET", "POST"])
@permission_classes([CanManageClubs])
def admin_clubs_view(request: Request) -> Response:
    if request.method == "GET":
        try:
            data = list_admin_clubs(
                status_filter=request.query_params.get("status", ""),
                search=request.query_params.get("q", ""),
                page=request.query_params.get("page", 1),
                page_size=request.query_params.get("page_size", 25),
            )
        except AdminPanelError as exc:
            return _admin_error_response(exc)
        return Response(data, status=status.HTTP_200_OK)

    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        club = create_admin_club(request.user, request.data)
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "باشگاه با موفقیت ثبت شد.", "club": club}, status=status.HTTP_201_CREATED)


@csrf_enforced
@api_view(["PATCH"])
@permission_classes([CanManageClubs])
def admin_club_status_view(request: Request, club_id: str) -> Response:
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        result = update_admin_club_status(
            request.user,
            club_id,
            request.data.get("status"),
            rejection_reason=str(request.data.get("rejection_reason") or ""),
        )
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "وضعیت انتشار باشگاه تغییر یافت.", "club": result}, status=status.HTTP_200_OK)


# --- Sports ---
@api_view(["GET"])
@permission_classes([CanManageSports])
def admin_sports_list_view(request: Request) -> Response:
    results = list_admin_sports(
        search=request.query_params.get("q", ""),
        category_id=request.query_params.get("category", ""),
    )
    return Response({"count": len(results), "results": results}, status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["PATCH"])
@permission_classes([CanManageSports])
def admin_sport_status_view(request: Request, sport_id: str) -> Response:
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        result = update_admin_sport_active(request.user, sport_id, request.data.get("is_active"))
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "وضعیت رشته ورزشی به‌روزرسانی شد.", "sport": result}, status=status.HTTP_200_OK)


# --- Management Requests ---
@api_view(["GET"])
@permission_classes([CanManageMgmtRequests])
def admin_management_requests_list_view(request: Request) -> Response:
    try:
        data = list_admin_management_requests(
            status_filter=request.query_params.get("status", ""),
            page=request.query_params.get("page", 1),
            page_size=request.query_params.get("page_size", 25),
        )
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response(data, status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["PATCH"])
@permission_classes([CanManageMgmtRequests])
def admin_management_request_review_view(request: Request, request_id: str) -> Response:
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        result = review_admin_management_request(
            request.user,
            request_id,
            request.data.get("status"),
            review_reason=str(request.data.get("review_reason") or ""),
        )
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "نتیجه بررسی درخواست مدیریت ثبت شد.", "request": result}, status=status.HTTP_200_OK)


# --- Change Requests ---
@api_view(["GET"])
@permission_classes([CanManageChanges])
def admin_change_requests_list_view(request: Request) -> Response:
    try:
        data = list_admin_change_requests(
            status_filter=request.query_params.get("status", ""),
            page=request.query_params.get("page", 1),
            page_size=request.query_params.get("page_size", 25),
        )
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response(data, status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["PATCH"])
@permission_classes([CanManageChanges])
def admin_change_request_review_view(request: Request, request_id: str) -> Response:
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        result = review_admin_change_request(
            request.user,
            request_id,
            request.data.get("status"),
            review_reason=str(request.data.get("review_reason") or ""),
        )
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "نتیجه بررسی درخواست تغییر ثبت شد.", "request": result}, status=status.HTTP_200_OK)


# --- Reports & Contact Messages ---
@api_view(["GET"])
@permission_classes([CanManageReports])
def admin_reports_list_view(request: Request) -> Response:
    try:
        data = list_admin_reports(
            status_filter=request.query_params.get("status", ""),
            page=request.query_params.get("page", 1),
            page_size=request.query_params.get("page_size", 25),
        )
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response(data, status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["PATCH"])
@permission_classes([CanManageReports])
def admin_report_review_view(request: Request, report_id: str) -> Response:
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        result = review_admin_report(
            request.user,
            report_id,
            request.data.get("status"),
            admin_reply=str(request.data.get("admin_reply") or ""),
        )
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "وضعیت و پاسخ گزارش ثبت شد.", "report": result}, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([CanManageReports])
def admin_contact_messages_list_view(request: Request) -> Response:
    try:
        data = list_admin_contact_messages(
            status_filter=request.query_params.get("status", ""),
            page=request.query_params.get("page", 1),
            page_size=request.query_params.get("page_size", 25),
        )
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response(data, status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["PATCH"])
@permission_classes([CanManageReports])
def admin_contact_message_status_view(request: Request, message_id: str) -> Response:
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        result = update_admin_contact_message_status(request.user, message_id, request.data.get("status"))
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "وضعیت پیام تماس به‌روزرسانی شد.", "message": result}, status=status.HTTP_200_OK)


# --- Official Broadcast Announcements ---
@csrf_enforced
@api_view(["GET", "POST"])
@permission_classes([CanManageAnnouncements])
def admin_announcements_view(request: Request) -> Response:
    if request.method == "GET":
        results = list_admin_announcements()
        return Response({"count": len(results), "results": results}, status=status.HTTP_200_OK)

    limited = _check_sensitive_limit(request, action="admin_announcement_create")
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        created = create_admin_announcement(request.user, request.data)
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response(
        {"detail": "اطلاعیه رسمی برای همه کاربران منتشر شد.", "announcement": created},
        status=status.HTTP_201_CREATED,
    )


# --- Analytics, Settings & Activity Log ---
@api_view(["GET"])
@permission_classes([CanViewAnalytics])
def admin_analytics_view(request: Request) -> Response:
    return Response(get_admin_analytics_summary(), status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["GET", "PATCH"])
@permission_classes([CanManageSettings])
def admin_settings_view(request: Request) -> Response:
    if request.method == "GET":
        return Response({"settings": get_platform_settings()}, status=status.HTTP_200_OK)

    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        updated = update_platform_settings(request.user, request.data)
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "تنظیمات عمومی پلتفرم ذخیره شد.", "settings": updated}, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([CanViewActivityLog])
def admin_activity_logs_view(request: Request) -> Response:
    data = list_admin_activity_logs(
        search=request.query_params.get("q", ""),
        page=request.query_params.get("page", 1),
        page_size=request.query_params.get("page_size", 30),
    )
    return Response(data, status=status.HTTP_200_OK)
