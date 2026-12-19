"""Mocked-cursor tests for the read-only public club catalog endpoint.

These tests intentionally avoid pytest-django's database fixtures. They assert
the generated SQL/parameters and the serialized response, so they run without
connecting to PostgreSQL or creating a test database.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import uuid
from unittest.mock import MagicMock, patch

import pytest
from rest_framework.test import APIClient

from apps.core import catalog as catalog_module


COLUMNS = [
    "id",
    "legacy_key",
    "slug",
    "name",
    "club_type_id",
    "club_type_name",
    "club_type_slug",
    "city_id",
    "city_name",
    "city_slug",
    "neighborhood_id",
    "neighborhood_name",
    "neighborhood_slug",
    "short_address",
    "full_address",
    "location_hint",
    "short_description",
    "description",
    "has_price",
    "price_min_toman",
    "price_max_toman",
    "price_label",
    "phone",
    "website_url",
    "instagram_handle",
    "telegram_handle",
    "is_featured",
    "display_order",
    "views_count",
    "search_impressions",
    "phone_clicks",
    "created_at",
    "updated_at",
    "published_at",
    "sports",
    "facilities",
    "images",
    "hours",
]

ALLOWED_RESULT_KEYS = {
    "id",
    "legacy_key",
    "slug",
    "name",
    "type",
    "city",
    "neighborhood",
    "short_address",
    "full_address",
    "location_hint",
    "short_description",
    "description",
    "sports",
    "facilities",
    "images",
    "hours",
    "price",
    "phone",
    "website_url",
    "instagram_handle",
    "telegram_handle",
    "is_featured",
    "display_order",
    "views_count",
    "search_impressions",
    "phone_clicks",
    "created_at",
    "updated_at",
    "published_at",
}

FORBIDDEN_KEYS = {
    "manager_user_id",
    "submitted_by_user_id",
    "rejection_reason",
    "deleted_at",
    "password",
    "password_hash",
    "token_hash",
    "email",
    "mobile",
}


def club_row(index: int = 1) -> tuple:
    row = {
        "id": f"11111111-1111-4111-8111-{index:012d}",
        "legacy_key": f"club-test-{index}",
        "slug": f"club-test-{index}",
        "name": f"Club Test {index}",
        "club_type_id": 1,
        "club_type_name": "Club Sportif",
        "club_type_slug": "club-sportif",
        "city_id": 1,
        "city_name": "Mashhad",
        "city_slug": "mashhad",
        "neighborhood_id": 2,
        "neighborhood_name": "Sajjad",
        "neighborhood_slug": "sajjad",
        "short_address": "Street 1",
        "full_address": "Street 1, Mashhad",
        "location_hint": "Near the mall",
        "short_description": "Short description",
        "description": "Full description",
        "has_price": True,
        "price_min_toman": 1_000_000,
        "price_max_toman": 2_000_000,
        "price_label": "1,000,000 to 2,000,000 Toman",
        "phone": "09120000000",
        "website_url": "https://example.invalid/club",
        "instagram_handle": "@club-test",
        "telegram_handle": "@club_test",
        "is_featured": False,
        "display_order": 100 - index,
        "views_count": 10,
        "search_impressions": 20,
        "phone_clicks": 3,
        "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 1, 2, tzinfo=timezone.utc),
        "published_at": datetime(2026, 1, 3, tzinfo=timezone.utc),
        "sports": [{"id": "bodybuilding", "name": "Bodybuilding", "category_id": "strength"}],
        "facilities": [{"id": "parking", "name": "Private Parking"}],
        "images": [{"url": "https://example.invalid/1.jpg", "alt_text": "Club", "is_primary": True, "sort_order": 0}],
        "hours": [
            {
                "day": "sat",
                "is_closed": False,
                "open_time": "09:00",
                "close_time": "20:00",
                "note": "",
            }
        ],
    }
    return tuple(row[column] for column in COLUMNS)


def mock_cursor(total: int, rows: list[tuple]) -> tuple[MagicMock, MagicMock]:
    cursor = MagicMock()
    cursor.fetchone.return_value = (total,)
    cursor.fetchall.return_value = rows
    cursor.description = [(column,) for column in COLUMNS]
    context = MagicMock()
    context.__enter__.return_value = cursor
    context.__exit__.return_value = False
    return cursor, context


def get_clubs(params: dict | None = None, total: int = 1, rows: list[tuple] | None = None):
    params = params or {}
    rows = rows if rows is not None else [club_row(1)]
    cursor, context = mock_cursor(total, rows)
    client = APIClient()
    with patch.object(catalog_module.connection, "cursor", return_value=context):
        response = client.get("/api/catalog/clubs/", params)
    return response, cursor


def executed_queries(cursor: MagicMock) -> list[tuple[str, tuple]]:
    return [(call.args[0], call.args[1]) for call in cursor.execute.call_args_list]


def detail_cursor(row: tuple | None) -> tuple[MagicMock, MagicMock]:
    cursor = MagicMock()
    cursor.fetchone.return_value = row
    cursor.description = [(column,) for column in COLUMNS]
    context = MagicMock()
    context.__enter__.return_value = cursor
    context.__exit__.return_value = False
    return cursor, context


_UNSET = object()


def get_club(identifier: str, row=_UNSET):
    if row is _UNSET:
        row = club_row(1)
    cursor, context = detail_cursor(row)
    client = APIClient()
    with patch.object(catalog_module.connection, "cursor", return_value=context):
        response = client.get(f"/api/catalog/clubs/{identifier}/")
    return response, cursor


def test_default_listing_uses_mashhad_page_size_and_public_fields() -> None:
    response, cursor = get_clubs(total=15, rows=[club_row(i) for i in range(1, 13)])
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 15
    assert body["total_pages"] == 2
    assert body["current_page"] == 1
    assert body["page_size"] == 12
    assert len(body["results"]) == 12

    count_sql, count_params = executed_queries(cursor)[0]
    page_sql, page_params = executed_queries(cursor)[1]
    assert len(executed_queries(cursor)) == 2
    assert "c.status = 'published'" in count_sql
    assert "c.deleted_at IS NULL" in count_sql
    assert "ci.slug = %s" in count_sql
    assert count_params == ("mashhad",)
    assert page_params[-2:] == (12, 0)
    assert "LIMIT %s OFFSET %s" in page_sql
    assert "SELECT *" not in page_sql
    assert "manager_user_id" not in page_sql
    assert "submitted_by_user_id" not in page_sql
    assert "rejection_reason" not in page_sql

    result = body["results"][0]
    assert set(result) == ALLOWED_RESULT_KEYS
    assert not FORBIDDEN_KEYS.intersection(result)
    assert "manager_user_id" not in response.json()


def test_pending_and_deleted_are_excluded_by_sql_predicates() -> None:
    response, cursor = get_clubs(total=1, rows=[club_row(1)])
    assert response.status_code == 200
    count_sql, _ = executed_queries(cursor)[0]
    page_sql, _ = executed_queries(cursor)[1]
    assert "c.status = 'published'" in count_sql
    assert "c.deleted_at IS NULL" in count_sql
    assert "c.status = 'published'" in page_sql
    assert "c.deleted_at IS NULL" in page_sql


@pytest.mark.parametrize(
    "params, fragments, extra_params",
    [
        ({"sport": "bodybuilding"}, ["s.id = %s OR s.name = %s"], ["bodybuilding", "bodybuilding"]),
        ({"type": "1"}, ["ct.id = %s"], [1]),
        ({"type": "club-sportif"}, ["(ct.slug = %s OR ct.name = %s)"], ["club-sportif", "club-sportif"]),
        ({"neighborhood": "2"}, ["n.id = %s"], [2]),
        ({"neighborhood": "sajjad"}, ["(n.slug = %s OR n.name = %s)"], ["sajjad", "sajjad"]),
        (
            {"fac": ["parking", "locker"]},
            ["unnest(%s::varchar[])", "NOT EXISTS", "requested.facility_id"],
            [["parking", "locker"]],
        ),
    ],
)
def test_sport_type_neighborhood_and_facility_filters(params, fragments, extra_params) -> None:
    response, cursor = get_clubs(params=params, total=0, rows=[])
    assert response.status_code == 200
    count_sql, count_params = executed_queries(cursor)[0]
    for fragment in fragments:
        assert fragment in count_sql
    for value in extra_params:
        assert value in count_params


@pytest.mark.parametrize(
    "price, fragment, expected_tail",
    [
        ("under_1m", "c.price_min_toman <= %s", (1_000_000,)),
        (
            "1m_2m",
            "COALESCE(c.price_max_toman, c.price_min_toman) >= %s",
            (2_000_000, 1_000_000),
        ),
        ("over_2m", "COALESCE(c.price_max_toman, c.price_min_toman) > %s", (2_000_000,)),
        ("inquiry_only", "c.has_price = FALSE", ()),
    ],
)
def test_price_boundaries_and_null_maximum(price, fragment, expected_tail) -> None:
    response, cursor = get_clubs(params={"price": price}, total=1, rows=[club_row(1)])
    assert response.status_code == 200
    count_sql, count_params = executed_queries(cursor)[0]
    assert fragment in count_sql
    if expected_tail:
        assert count_params[-len(expected_tail):] == expected_tail
    else:
        assert count_params == ("mashhad",)
    if price in {"1m_2m", "over_2m"}:
        assert "COALESCE(c.price_max_toman, c.price_min_toman)" in count_sql


def test_pagination_second_page_uses_offset_and_stable_total() -> None:
    response, cursor = get_clubs(
        params={"page": "2", "page_size": "12"},
        total=15,
        rows=[club_row(i) for i in range(13, 16)],
    )
    assert response.status_code == 200
    body = response.json()
    assert body["current_page"] == 2
    assert body["page_size"] == 12
    assert body["count"] == 15
    assert body["total_pages"] == 2
    assert len(body["results"]) == 3
    _, page_params = executed_queries(cursor)[1]
    assert page_params[-2:] == (12, 12)


def test_page_beyond_total_returns_empty_without_page_query() -> None:
    response, cursor = get_clubs(params={"page": "99"}, total=15, rows=[])
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 15
    assert body["total_pages"] == 2
    assert body["current_page"] == 99
    assert body["results"] == []
    assert len(executed_queries(cursor)) == 1


@pytest.mark.parametrize(
    "sort, expected_order",
    [
        ("relevant", "c.is_featured DESC, c.display_order DESC, c.published_at DESC NULLS LAST, c.id"),
        ("newest", "c.published_at DESC NULLS LAST, c.id"),
        ("oldest", "c.published_at ASC NULLS LAST, c.id"),
        ("alpha_asc", "c.name ASC, c.id"),
        ("alpha_desc", "c.name DESC, c.id"),
    ],
)
def test_sort_allowlist_and_unique_tie_breaker(sort, expected_order) -> None:
    response, cursor = get_clubs(params={"sort": sort}, total=1, rows=[club_row(1)])
    assert response.status_code == 200
    page_sql, _ = executed_queries(cursor)[1]
    assert expected_order in page_sql
    assert page_sql.count("c.id") >= 1


def test_q_is_parameterized_and_like_wildcards_are_escaped() -> None:
    raw_q = "100%_x'; DROP TABLE clubs; --"
    response, cursor = get_clubs(params={"q": raw_q}, total=0, rows=[])
    assert response.status_code == 200
    count_sql, count_params = executed_queries(cursor)[0]
    assert "ILIKE %s ESCAPE '\\'" in count_sql
    assert "DROP TABLE" not in count_sql
    assert raw_q not in count_sql
    escaped = raw_q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    assert f"%{escaped}%" in count_params


@pytest.mark.parametrize(
    "query_string",
    [
        "/api/catalog/clubs/?price=invalid",
        "/api/catalog/clubs/?sort=invalid",
        "/api/catalog/clubs/?page=0",
        "/api/catalog/clubs/?page=abc",
        "/api/catalog/clubs/?page_size=0",
        "/api/catalog/clubs/?page_size=abc",
        "/api/catalog/clubs/?page_size=51",
        "/api/catalog/clubs/?fac=",
        "/api/catalog/clubs/?fac=parking,,locker",
    ],
)
def test_invalid_query_parameters_return_400_without_database_access(query_string) -> None:
    client = APIClient()
    with patch.object(catalog_module.connection, "cursor") as cursor:
        response = client.get(query_string)
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_query_parameter"
    cursor.assert_not_called()


def test_non_get_methods_are_rejected() -> None:
    client = APIClient()
    for method in ("post", "put", "patch", "delete"):
        response = getattr(client, method)("/api/catalog/clubs/")
        assert response.status_code == 405


def test_detail_accepts_uuid_legacy_key_and_slug_with_public_fields() -> None:
    row = club_row(1)
    identifiers = [
        str(row[COLUMNS.index("id")]),
        row[COLUMNS.index("legacy_key")],
        row[COLUMNS.index("slug")],
    ]

    for identifier in identifiers:
        response, cursor = get_club(identifier)
        assert response.status_code == 200
        body = response.json()
        assert body["id"] == str(row[COLUMNS.index("id")])
        assert body["legacy_key"] == "club-test-1"
        assert set(body) == ALLOWED_RESULT_KEYS
        assert not FORBIDDEN_KEYS.intersection(body)

        sql, params = executed_queries(cursor)[0]
        assert "c.status = 'published'" in sql
        assert "c.deleted_at IS NULL" in sql
        if identifier == str(row[COLUMNS.index("id")]):
            assert "c.id = %s" in sql
        else:
            assert "(c.legacy_key = %s OR c.slug = %s)" in sql


def test_detail_missing_identifier_returns_404_without_private_leak() -> None:
    response, cursor = get_club("missing-club", row=None)
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
    assert len(executed_queries(cursor)) == 1
    sql = executed_queries(cursor)[0][0]
    assert "manager_user_id" not in sql
    assert "submitted_by_user_id" not in sql
    assert "rejection_reason" not in sql


def test_detail_oversized_identifier_returns_400_without_database() -> None:
    client = APIClient()
    with patch.object(catalog_module.connection, "cursor") as cursor:
        response = client.get(f"/api/catalog/clubs/{'x' * 201}/")
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_identifier"
    cursor.assert_not_called()


def test_detail_non_get_methods_are_rejected() -> None:
    client = APIClient()
    for method in ("post", "put", "patch", "delete"):
        response = getattr(client, method)("/api/catalog/clubs/club-test-1/")
        assert response.status_code == 405


def test_detail_uses_published_not_deleted_predicates_and_single_row_limit() -> None:
    response, cursor = get_club("club-test-1")
    assert response.status_code == 200
    sql = executed_queries(cursor)[0][0]
    assert "c.status = 'published'" in sql
    assert "c.deleted_at IS NULL" in sql
    assert "LIMIT 1" in sql
    assert "manager_user_id" not in sql
    assert "submitted_by_user_id" not in sql
    assert "rejection_reason" not in sql


def test_detail_accepts_uppercase_uuid() -> None:
    row = club_row(1)
    identifier = str(row[COLUMNS.index("id")]).upper()
    response, cursor = get_club(identifier)
    assert response.status_code == 200
    sql, params = executed_queries(cursor)[0]
    assert "c.id = %s" in sql
    assert params == (uuid.UUID(identifier),)