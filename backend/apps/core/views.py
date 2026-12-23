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
    fetch_club_types,
    fetch_clubs,
    fetch_facilities,
    fetch_neighborhoods,
    fetch_sport,
    fetch_sports,
    fetch_sports_categories,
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
def catalog_category_list(request: Request) -> Response:
    """Return active sports categories ordered by display_order."""
    results = fetch_sports_categories()
    return Response({"count": len(results), "results": results})


@api_view(["GET"])
@permission_classes([AllowAny])
def catalog_sport_list(request: Request) -> Response:
    """Return active sports with optional category, search, and city filters."""
    try:
        results = fetch_sports(
            category=request.query_params.get("category"),
            q=request.query_params.get("q"),
            city=request.query_params.get("city"),
        )
    except InvalidQueryParameter as exc:
        return Response(
            {
                "detail": exc.message,
                "code": "invalid_query_parameter",
                "parameter": exc.parameter,
            },
            status=400,
        )

    return Response({"count": len(results), "results": results})


@api_view(["GET"])
@permission_classes([AllowAny])
def catalog_sport_detail(request: Request, identifier: str) -> Response:
    """Return one active sport by id or name."""
    try:
        sport = fetch_sport(identifier, city=request.query_params.get("city"))
    except (InvalidIdentifier, InvalidQueryParameter) as exc:
        code = "invalid_identifier" if isinstance(exc, InvalidIdentifier) else "invalid_query_parameter"
        return Response(
            {
                "detail": exc.message,
                "code": code,
                "parameter": exc.parameter,
            },
            status=400,
        )

    if sport is None:
        return Response(
            {
                "detail": "رشته ورزشی یافت نشد.",
                "code": "not_found",
            },
            status=404,
        )

    return Response(sport)


@api_view(["GET"])
@permission_classes([AllowAny])
def catalog_facility_list(request: Request) -> Response:
    """Return active club facilities ordered by display_order."""
    results = fetch_facilities()
    return Response({"count": len(results), "results": results})


@api_view(["GET"])
@permission_classes([AllowAny])
def catalog_neighborhood_list(request: Request) -> Response:
    """Return active neighborhoods for a city with published club counts."""
    try:
        results = fetch_neighborhoods(city=request.query_params.get("city"))
    except InvalidQueryParameter as exc:
        return Response(
            {
                "detail": exc.message,
                "code": "invalid_query_parameter",
                "parameter": exc.parameter,
            },
            status=400,
        )

    return Response({"count": len(results), "results": results})


@api_view(["GET"])
@permission_classes([AllowAny])
def catalog_club_type_list(request: Request) -> Response:
    """Return active club types with published club counts."""
    try:
        results = fetch_club_types(city=request.query_params.get("city"))
    except InvalidQueryParameter as exc:
        return Response(
            {
                "detail": exc.message,
                "code": "invalid_query_parameter",
                "parameter": exc.parameter,
            },
            status=400,
        )

    return Response({"count": len(results), "results": results})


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
