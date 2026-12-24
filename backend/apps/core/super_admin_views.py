"""Super Admin REST API views (`/api/panel/super/*`).

Every single endpoint enforces ``IsSuperAdmin`` on the server.
Every mutating endpoint enforces ``@csrf_enforced`` and privacy-safe rate limits.
"""

from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.permissions import IsSuperAdmin
from apps.accounts.views import csrf_enforced
from apps.core.admin_services import AdminPanelError
from apps.core.admin_views import _admin_error_response, _check_sensitive_limit
from apps.core.super_admin_services import (
    assign_club_manager,
    create_super_category,
    create_super_club_type,
    create_super_facility,
    create_super_neighborhood,
    create_super_sport,
    get_super_admin_club_detail,
    get_super_admin_overview,
    get_super_admin_user_detail,
    list_super_activity_logs,
    list_super_admin_clubs,
    list_super_admin_managers,
    list_super_categories,
    list_super_club_types,
    list_super_facilities,
    list_super_neighborhoods,
    revoke_club_manager,
    update_super_admin_club,
    update_super_category,
    update_super_club_type,
    update_super_facility,
    update_super_neighborhood,
    update_super_sport,
)


@api_view(["GET"])
@permission_classes([IsSuperAdmin])
def super_overview_view(request: Request) -> Response:
    return Response(get_super_admin_overview(), status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([IsSuperAdmin])
def super_clubs_list_view(request: Request) -> Response:
    qp = request.query_params
    try:
        data = list_super_admin_clubs(
            search=qp.get("q", ""),
            status_filter=qp.get("status", ""),
            sport_id=qp.get("sport", ""),
            neighborhood_id=qp.get("neighborhood_id", ""),
            club_type_id=qp.get("club_type_id", ""),
            price_min=qp.get("price_min", ""),
            price_max=qp.get("price_max", ""),
            has_price=qp.get("has_price", ""),
            sort_by=qp.get("sort", "newest"),
            page=qp.get("page", 1),
            page_size=qp.get("page_size", 20),
        )
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response(data, status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["GET", "PATCH"])
@permission_classes([IsSuperAdmin])
def super_club_detail_view(request: Request, club_id: str) -> Response:
    if request.method == "GET":
        try:
            club = get_super_admin_club_detail(club_id)
        except AdminPanelError as exc:
            return _admin_error_response(exc)
        return Response({"club": club}, status=status.HTTP_200_OK)

    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        club = update_super_admin_club(request.user, club_id, request.data)
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "اطلاعات باشگاه به‌روزرسانی شد.", "club": club}, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([IsSuperAdmin])
def super_user_detail_view(request: Request, user_id: str) -> Response:
    try:
        user_data = get_super_admin_user_detail(user_id)
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"user": user_data}, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([IsSuperAdmin])
def super_managers_list_view(request: Request) -> Response:
    qp = request.query_params
    try:
        data = list_super_admin_managers(
            search=qp.get("q", ""),
            active_filter=qp.get("is_active", ""),
            page=qp.get("page", 1),
            page_size=qp.get("page_size", 20),
        )
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response(data, status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["POST"])
@permission_classes([IsSuperAdmin])
def super_manager_assign_view(request: Request) -> Response:
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        res = assign_club_manager(
            request.user,
            user_id=request.data.get("user_id"),
            club_id=request.data.get("club_id"),
        )
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "مدیریت باشگاه با موفقیت واگذار شد.", "assignment": res}, status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["POST"])
@permission_classes([IsSuperAdmin])
def super_manager_revoke_view(request: Request) -> Response:
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        res = revoke_club_manager(
            request.user,
            user_id=request.data.get("user_id"),
            club_id=request.data.get("club_id"),
        )
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "دسترسی مدیریت باشگاه لغو شد.", "result": res}, status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["GET", "POST"])
@permission_classes([IsSuperAdmin])
def super_categories_view(request: Request) -> Response:
    if request.method == "GET":
        results = list_super_categories()
        return Response({"count": len(results), "results": results}, status=status.HTTP_200_OK)
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        item = create_super_category(request.user, request.data)
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "دسته‌بندی ایجاد شد.", "category": item}, status=status.HTTP_201_CREATED)


@csrf_enforced
@api_view(["PATCH"])
@permission_classes([IsSuperAdmin])
def super_category_detail_view(request: Request, category_id: str) -> Response:
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        item = update_super_category(request.user, category_id, request.data)
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "دسته‌بندی به‌روزرسانی شد.", "category": item}, status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["POST"])
@permission_classes([IsSuperAdmin])
def super_sports_create_view(request: Request) -> Response:
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        item = create_super_sport(request.user, request.data)
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "رشته ورزشی ایجاد شد.", "sport": item}, status=status.HTTP_201_CREATED)


@csrf_enforced
@api_view(["PATCH"])
@permission_classes([IsSuperAdmin])
def super_sport_detail_view(request: Request, sport_id: str) -> Response:
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        item = update_super_sport(request.user, sport_id, request.data)
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "رشته ورزشی به‌روزرسانی شد.", "sport": item}, status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["GET", "POST"])
@permission_classes([IsSuperAdmin])
def super_club_types_view(request: Request) -> Response:
    if request.method == "GET":
        results = list_super_club_types()
        return Response({"count": len(results), "results": results}, status=status.HTTP_200_OK)
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        item = create_super_club_type(request.user, request.data)
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "نوع مجموعه ایجاد شد.", "club_type": item}, status=status.HTTP_201_CREATED)


@csrf_enforced
@api_view(["PATCH"])
@permission_classes([IsSuperAdmin])
def super_club_type_detail_view(request: Request, type_id: str) -> Response:
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        item = update_super_club_type(request.user, type_id, request.data)
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "نوع مجموعه به‌روزرسانی شد.", "club_type": item}, status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["GET", "POST"])
@permission_classes([IsSuperAdmin])
def super_neighborhoods_view(request: Request) -> Response:
    if request.method == "GET":
        results = list_super_neighborhoods()
        return Response({"count": len(results), "results": results}, status=status.HTTP_200_OK)
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        item = create_super_neighborhood(request.user, request.data)
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "محله ایجاد شد.", "neighborhood": item}, status=status.HTTP_201_CREATED)


@csrf_enforced
@api_view(["PATCH"])
@permission_classes([IsSuperAdmin])
def super_neighborhood_detail_view(request: Request, neighborhood_id: str) -> Response:
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        item = update_super_neighborhood(request.user, neighborhood_id, request.data)
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "محله به‌روزرسانی شد.", "neighborhood": item}, status=status.HTTP_200_OK)


@csrf_enforced
@api_view(["GET", "POST"])
@permission_classes([IsSuperAdmin])
def super_facilities_view(request: Request) -> Response:
    if request.method == "GET":
        results = list_super_facilities()
        return Response({"count": len(results), "results": results}, status=status.HTTP_200_OK)
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        item = create_super_facility(request.user, request.data)
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "امکانات ایجاد شد.", "facility": item}, status=status.HTTP_201_CREATED)


@csrf_enforced
@api_view(["PATCH"])
@permission_classes([IsSuperAdmin])
def super_facility_detail_view(request: Request, facility_id: str) -> Response:
    limited = _check_sensitive_limit(request)
    if limited:
        return limited
    if not isinstance(request.data, dict):
        return Response({"detail": "بدنه درخواست نامعتبر است.", "code": "invalid_body"}, status=400)
    try:
        item = update_super_facility(request.user, facility_id, request.data)
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response({"detail": "امکانات به‌روزرسانی شد.", "facility": item}, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([IsSuperAdmin])
def super_activity_logs_view(request: Request) -> Response:
    qp = request.query_params
    try:
        data = list_super_activity_logs(
            search=qp.get("q", ""),
            target_type=qp.get("target_type", ""),
            date_from=qp.get("date_from", ""),
            date_to=qp.get("date_to", ""),
            page=qp.get("page", 1),
            page_size=qp.get("page_size", 30),
        )
    except AdminPanelError as exc:
        return _admin_error_response(exc)
    return Response(data, status=status.HTTP_200_OK)
