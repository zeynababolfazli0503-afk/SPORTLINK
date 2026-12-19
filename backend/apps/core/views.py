"""Health check view verifying PostgreSQL connectivity, timezone, and UTF-8 encoding."""

from __future__ import annotations

from django.db import DatabaseError, connection
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from apps.core.catalog import (
    InvalidIdentifier,
    InvalidQueryParameter,
    fetch_club,
    fetch_clubs,
    parse_catalog_query,
)


@api_view(["GET"])
@permission_classes([AllowAny])
def catalog_club_list(request: Request) -> Response:
    """Return a paginated, read-only list of published public clubs."""

    try:
        query = parse_catalog_query(
            q=request.query_params.get("q"),
            city=request.query_params.get("city"),
            neighborhood=request.query_params.get("neighborhood"),
            sport=request.query_params.get("sport"),
            type=request.query_params.get("type"),
            price=request.query_params.get("price"),
            fac=request.query_params.getlist("fac"),
            sort=request.query_params.get("sort"),
            page=request.query_params.get("page"),
            page_size=request.query_params.get("page_size"),
        )
        total, results = fetch_clubs(query)
    except InvalidQueryParameter as exc:
        return Response(
            {
                "detail": exc.message,
                "code": "invalid_query_parameter",
                "parameter": exc.parameter,
            },
            status=400,
        )

    total_pages = (total + query.page_size - 1) // query.page_size if total else 0
    return Response(
        {
            "count": total,
            "total_pages": total_pages,
            "current_page": query.page,
            "page_size": query.page_size,
            "results": results,
        }
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def catalog_club_detail(request: Request, identifier: str) -> Response:
    """Return one published, non-deleted club by UUID, legacy_key, or slug."""

    try:
        club = fetch_club(identifier)
    except InvalidIdentifier as exc:
        return Response(
            {
                "detail": exc.message,
                "code": "invalid_identifier",
                "parameter": exc.parameter,
            },
            status=400,
        )

    if club is None:
        return Response(
            {
                "detail": "باشگاه یافت نشد.",
                "code": "not_found",
            },
            status=404,
        )

    return Response(club)


@api_view(["GET"])
@permission_classes([AllowAny])
def health_check(request: Request) -> Response:
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT current_setting('TimeZone'), current_setting('server_encoding')"
            )
            row = cursor.fetchone()
    except DatabaseError:
        return Response(
            {
                "status": "degraded",
                "database": "unavailable",
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    tz_name = row[0] if row and len(row) > 0 else "unknown"
    encoding = row[1] if row and len(row) > 1 else "unknown"
    return Response(
        {
            "status": "ok",
            "database": "connected",
            "timezone": tz_name,
            "encoding": encoding,
        },
        status=status.HTTP_200_OK,
    )
