"""Real PostgreSQL integration tests for the public club listing endpoint.

The tests run against the explicitly isolated ``sportlink_test`` database only.
Each test opens a transaction, inserts its own reference/club fixtures, and rolls
the transaction back so no data is persisted. No migration or seed is executed.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from django.db import connection, transaction
from rest_framework.test import APIClient


def _assert_test_database() -> None:
    name = connection.settings_dict["NAME"]
    assert name == "sportlink_test", f"Refusing to run against non-test database: {name}"
    assert connection.settings_dict["ENGINE"] == "django.db.backends.postgresql"


@contextmanager
def _rollback_atomically():
    with transaction.atomic():
        try:
            yield
        finally:
            connection.set_rollback(True)


@pytest.fixture
def db_access(django_db_blocker):
    with django_db_blocker.unblock():
        yield


def _fetchone(sql: str, params: tuple | list | None = None):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        row = cursor.fetchone()
    assert row is not None
    return row[0]


def _insert_city(slug: str, name: str) -> int:
    return _fetchone(
        "INSERT INTO cities (name, slug, is_active) VALUES (%s, %s, TRUE) "
        "ON CONFLICT (slug) DO UPDATE SET name = EXCLUDED.name, is_active = TRUE "
        "RETURNING id",
        [name, slug],
    )


def _insert_neighborhood(city_id: int, slug: str, name: str, display_order: int) -> int:
    return _fetchone(
        "INSERT INTO neighborhoods "
        "(city_id, name, slug, display_order, is_active) "
        "VALUES (%s, %s, %s, %s, TRUE) "
        "ON CONFLICT (city_id, slug) DO UPDATE "
        "SET name = EXCLUDED.name, display_order = EXCLUDED.display_order, is_active = TRUE "
        "RETURNING id",
        [city_id, name, slug, display_order],
    )


def _insert_club_type(slug: str, name: str, display_order: int) -> int:
    return _fetchone(
        "INSERT INTO club_types (name, slug, display_order, is_active) "
        "VALUES (%s, %s, %s, TRUE) "
        "ON CONFLICT (slug) DO UPDATE "
        "SET name = EXCLUDED.name, display_order = EXCLUDED.display_order, is_active = TRUE "
        "RETURNING id",
        [name, slug, display_order],
    )


def _insert_sport_category(slug: str, name: str) -> str:
    return _fetchone(
        "INSERT INTO sports_categories "
        "(id, name, slug, description, image_url, display_order, is_active) "
        "VALUES (%s, %s, %s, %s, %s, 1, TRUE) "
        "ON CONFLICT (id) DO UPDATE "
        "SET name = EXCLUDED.name, slug = EXCLUDED.slug, "
        "description = EXCLUDED.description, image_url = EXCLUDED.image_url, "
        "display_order = EXCLUDED.display_order, is_active = TRUE "
        "RETURNING id",
        [slug, name, slug, "", "", ],
    )


def _insert_sport(sport_id: str, category_id: str, name: str) -> str:
    return _fetchone(
        "INSERT INTO sports "
        "(id, category_id, name, short_summary, description, image_url, is_active) "
        "VALUES (%s, %s, %s, %s, %s, %s, TRUE) "
        "ON CONFLICT (id) DO UPDATE "
        "SET category_id = EXCLUDED.category_id, name = EXCLUDED.name, "
        "short_summary = EXCLUDED.short_summary, description = EXCLUDED.description, "
        "image_url = EXCLUDED.image_url, is_active = TRUE "
        "RETURNING id",
        [sport_id, category_id, name, "", "", ""],
    )


def _insert_facility(facility_id: str, name: str, display_order: int) -> str:
    return _fetchone(
        "INSERT INTO facilities "
        "(id, name, is_standard, display_order, is_active) "
        "VALUES (%s, %s, TRUE, %s, TRUE) "
        "ON CONFLICT (id) DO UPDATE "
        "SET name = EXCLUDED.name, is_standard = EXCLUDED.is_standard, "
        "display_order = EXCLUDED.display_order, is_active = EXCLUDED.is_active "
        "RETURNING id",
        [facility_id, name, display_order],
    )


def _insert_user(city_id: int, email: str) -> str:
    mobile = f"0915{uuid4().int % 10**7:07d}"
    return _fetchone(
        "INSERT INTO users "
        "(first_name, last_name, email, mobile, password_hash, role, city_id, "
        "bio, avatar_url, notification_sound_enabled, is_active, deleted_at) "
        "VALUES (%s, %s, %s, %s, 'scrypt$test$test', 'user'::user_role, %s, "
        "'', '', FALSE, TRUE, NULL) "
        "RETURNING id",
        ["Manager", "Test", email, mobile, city_id],
    )


def _insert_club(
    *,
    slug: str,
    name: str,
    club_type_id: int,
    city_id: int,
    neighborhood_id: int,
    status: str = "published",
    price_min: int | None = None,
    price_max: int | None = None,
    has_price: bool = True,
    published_at: datetime | None = None,
    deleted_at: datetime | None = None,
    manager_user_id: str | None = None,
    submitted_by_user_id: str | None = None,
    display_order: int = 0,
    is_featured: bool = False,
    sport_ids: tuple[str, ...] = (),
    facility_ids: tuple[str, ...] = (),
    image_url: str | None = None,
    with_hours: bool = False,
    short_address: str = "Street 1",
    full_address: str | None = None,
    description: str = "Description",
) -> str:
    club_id = str(uuid4())
    if has_price and price_min is None and price_max is None:
        price_min = 1_000_000
        price_max = 1_500_000
    _execute(
        "INSERT INTO clubs "
        "(id, legacy_key, slug, name, club_type_id, city_id, neighborhood_id, "
        "short_address, full_address, location_hint, short_description, description, "
        "has_price, price_min_toman, price_max_toman, price_label, phone, "
        "website_url, instagram_handle, telegram_handle, manager_user_id, "
        "submitted_by_user_id, status, rejection_reason, is_featured, display_order, "
        "views_count, search_impressions, phone_clicks, published_at, deleted_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, '', '', 'Short', %s, %s, %s, "
        "'Test price', '09120000000', '', '', '', %s, %s, %s::club_status, '', "
        "%s, %s, 0, 0, 0, %s, %s) "
        "RETURNING id",
        [
            club_id,
            f"legacy-{slug}",
            slug,
            name,
            club_type_id,
            city_id,
            neighborhood_id,
            short_address,
            full_address or f"Street 1, {short_address}",
            has_price,
            price_min,
            price_max,
            manager_user_id,
            submitted_by_user_id,
            status,
            is_featured,
            display_order,
            published_at,
            deleted_at,
        ],
    )
    for sport_id in sport_ids:
        _execute(
            "INSERT INTO club_sports (club_id, sport_id) VALUES (%s, %s) "
            "ON CONFLICT DO NOTHING",
            [club_id, sport_id],
        )
    for facility_id in facility_ids:
        _execute(
            "INSERT INTO club_facilities (club_id, facility_id) VALUES (%s, %s) "
            "ON CONFLICT DO NOTHING",
            [club_id, facility_id],
        )
    if image_url is not None:
        _execute(
            "INSERT INTO club_images "
            "(club_id, file_id, image_url, alt_text, sort_order, is_primary) "
            "VALUES (%s, NULL, %s, 'Test image', 0, TRUE)",
            [club_id, image_url],
        )
    if with_hours:
        _execute(
            "INSERT INTO club_operating_hours "
            "(club_id, day_of_week, is_closed, open_time, close_time, note) "
            "VALUES (%s, 'sat'::week_day, FALSE, TIME '09:00', TIME '20:00', ''), "
            "(%s, 'sun'::week_day, TRUE, NULL, NULL, '') "
            "ON CONFLICT (club_id, day_of_week) DO UPDATE "
            "SET is_closed = EXCLUDED.is_closed, open_time = EXCLUDED.open_time, "
            "close_time = EXCLUDED.close_time, note = EXCLUDED.note",
            [club_id, club_id],
        )
    return club_id


def _execute(sql: str, params: tuple | list | None = None):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        if "RETURNING" in sql.upper():
            return cursor.fetchall()
        return None


def _ids(response) -> set[str]:
    assert response.status_code == 200, response.content
    return {row["id"] for row in response.json()["results"]}


def _seed_core() -> dict[str, str | int]:
    city = _insert_city("mashhad", "مشهد")
    other_city = _insert_city("test-other-city", "شهر تست")
    nbh1 = _insert_neighborhood(city, "test-neighborhood-1", "محله یک", 1)
    nbh2 = _insert_neighborhood(city, "test-neighborhood-2", "محله دو", 2)
    nbh_other = _insert_neighborhood(other_city, "test-other-neighborhood", "محله دیگر", 1)
    type1 = _insert_club_type("test-type-1", "نوع یک", 1)
    type2 = _insert_club_type("test-type-2", "نوع دو", 2)
    category = _insert_sport_category("test-category", "دسته تست")
    sport1 = _insert_sport("test-sport-1", category, "ورزش یک")
    sport2 = _insert_sport("test-sport-2", category, "ورزش دو")
    fac1 = _insert_facility("test-facility-1", "امکان یک", 1)
    fac2 = _insert_facility("test-facility-2", "امکان دو", 2)
    user = _insert_user(city, "manager@test.invalid")

    club_a = _insert_club(
        slug="test-club-a",
        name="کلاب الف",
        club_type_id=type1,
        city_id=city,
        neighborhood_id=nbh1,
        sport_ids=(sport1,),
        facility_ids=(fac1, fac2),
        price_min=1_500_000,
        price_max=2_500_000,
    )
    club_b = _insert_club(
        slug="test-club-b",
        name="کلاب ب",
        club_type_id=type2,
        city_id=city,
        neighborhood_id=nbh2,
        sport_ids=(sport2,),
        facility_ids=(fac1,),
        price_min=2_000_000,
        price_max=3_000_000,
    )
    club_c = _insert_club(
        slug="test-club-c",
        name="کلاب ج",
        club_type_id=type1,
        city_id=other_city,
        neighborhood_id=nbh_other,
        sport_ids=(sport1,),
        facility_ids=(fac1, fac2),
        price_min=1_000_000,
        price_max=2_000_000,
    )
    club_pending = _insert_club(
        slug="test-club-pending",
        name="کلاب در انتظار",
        club_type_id=type1,
        city_id=city,
        neighborhood_id=nbh1,
        status="pending",
        published_at=None,
        price_min=1_000_000,
        price_max=1_500_000,
    )
    club_deleted = _insert_club(
        slug="test-club-deleted",
        name="کلاب حذفشده",
        club_type_id=type1,
        city_id=city,
        neighborhood_id=nbh1,
        deleted_at=datetime.now(timezone.utc),
    )
    club_private = _insert_club(
        slug="test-club-private",
        name="کلاب خصوصی",
        club_type_id=type1,
        city_id=city,
        neighborhood_id=nbh1,
        sport_ids=(sport1,),
        facility_ids=(fac1, fac2),
        price_min=1_200_000,
        price_max=1_800_000,
        manager_user_id=user,
        submitted_by_user_id=user,
        published_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        image_url="https://example.invalid/private.jpg",
        with_hours=True,
    )

    return {
        "city": city,
        "other_city": other_city,
        "nbh1": nbh1,
        "nbh2": nbh2,
        "nbh_other": nbh_other,
        "type1": type1,
        "type2": type2,
        "sport1": sport1,
        "sport2": sport2,
        "fac1": fac1,
        "fac2": fac2,
        "user": user,
        "club_a": club_a,
        "club_b": club_b,
        "club_c": club_c,
        "club_pending": club_pending,
        "club_deleted": club_deleted,
        "club_private": club_private,
    }


@pytest.fixture
def core_data(db_access):
    _assert_test_database()
    with _rollback_atomically():
        yield _seed_core()


@pytest.fixture
def price_data(db_access):
    _assert_test_database()
    with _rollback_atomically():
        city = _insert_city("mashhad", "مشهد")
        nbh = _insert_neighborhood(city, "test-price-neighborhood", "محله قیمت", 1)
        type1 = _insert_club_type("test-price-type", "نوع قیمت", 1)
        p1 = _insert_club(
            slug="test-price-1m-2m",
            name="قیمت یک تا دو",
            club_type_id=type1,
            city_id=city,
            neighborhood_id=nbh,
            price_min=1_000_000,
            price_max=2_000_000,
        )
        p2 = _insert_club(
            slug="test-price-2m-3m",
            name="قیمت دو تا سه",
            club_type_id=type1,
            city_id=city,
            neighborhood_id=nbh,
            price_min=2_000_000,
            price_max=3_000_000,
        )
        p3 = _insert_club(
            slug="test-price-null-2-5",
            name="قیمت دو و نیم بدون کران",
            club_type_id=type1,
            city_id=city,
            neighborhood_id=nbh,
            price_min=2_500_000,
            price_max=None,
        )
        p4 = _insert_club(
            slug="test-price-null-1-5",
            name="قیمت یک و نیم بدون کران",
            club_type_id=type1,
            city_id=city,
            neighborhood_id=nbh,
            price_min=1_500_000,
            price_max=None,
        )
        p5 = _insert_club(
            slug="test-price-inquiry",
            name="استعلام قیمت",
            club_type_id=type1,
            city_id=city,
            neighborhood_id=nbh,
            has_price=False,
            price_min=None,
            price_max=None,
        )
        yield {
            "p1": p1,
            "p2": p2,
            "p3": p3,
            "p4": p4,
            "p5": p5,
        }


@pytest.fixture
def search_data(db_access):
    _assert_test_database()
    with _rollback_atomically():
        city = _insert_city("mashhad", "مشهد")
        nbh = _insert_neighborhood(city, "test-search-neighborhood", "محله جستوجو", 1)
        type1 = _insert_club_type("test-search-type", "نوع جستوجو", 1)
        farsi = _insert_club(
            slug="test-search-farsi",
            name="استودیو ورزشی",
            club_type_id=type1,
            city_id=city,
            neighborhood_id=nbh,
            short_address="خیابان 100%_test",
            full_address="خیابان 100%_test، مشهد",
            description="توضیح فارسی",
        )
        other = _insert_club(
            slug="test-search-other",
            name="کلاب دیگر",
            club_type_id=type1,
            city_id=city,
            neighborhood_id=nbh,
            short_address="خیابان 200",
            full_address="خیابان 200، مشهد",
            description="توضیح دیگر",
        )
        yield {"farsi": farsi, "other": other}


@pytest.fixture
def pagination_data(db_access):
    _assert_test_database()
    with _rollback_atomically():
        city = _insert_city("mashhad", "مشهد")
        nbh = _insert_neighborhood(city, "test-pagination-neighborhood", "محله صفحهبندی", 1)
        type1 = _insert_club_type("test-pagination-type", "نوع صفحهبندی", 1)
        ids = []
        for index in range(1, 16):
            club_id = _insert_club(
                slug=f"test-page-{index:02d}",
                name=f"Club {index:02d}",
                club_type_id=type1,
                city_id=city,
                neighborhood_id=nbh,
                display_order=15 - index,
            )
            ids.append(club_id)
        yield {"ids": ids}


def test_integration_default_city_returns_only_published_non_deleted(core_data) -> None:
    response = APIClient().get("/api/catalog/clubs/", {"city": "mashhad"})
    assert response.status_code == 200
    body = response.json()
    ids = {row["id"] for row in body["results"]}
    assert core_data["club_pending"] not in ids
    assert core_data["club_deleted"] not in ids
    # The default city is mashhad, so the other-city fixture is not included.
    assert core_data["club_c"] not in ids
    assert {
        core_data["club_a"],
        core_data["club_b"],
        core_data["club_private"],
    } <= ids
    assert body["count"] == len(ids)


def test_integration_filters_city_neighborhood_sport_type_and_facilities(core_data) -> None:
    client = APIClient()

    response = client.get("/api/catalog/clubs/", {"city": "test-other-city"})
    assert _ids(response) == {core_data["club_c"]}

    response = client.get("/api/catalog/clubs/", {"neighborhood": "test-neighborhood-1"})
    assert _ids(response) == {core_data["club_a"], core_data["club_private"]}

    response = client.get("/api/catalog/clubs/", {"sport": "test-sport-1"})
    assert _ids(response) == {core_data["club_a"], core_data["club_private"]}

    response = client.get(
        "/api/catalog/clubs/",
        {"city": "test-other-city", "sport": "test-sport-1"},
    )
    assert _ids(response) == {core_data["club_c"]}

    response = client.get("/api/catalog/clubs/", {"type": "test-type-2"})
    assert _ids(response) == {core_data["club_b"]}

    response = client.get(
        "/api/catalog/clubs/",
        {"city": "mashhad", "fac": f'{core_data["fac1"]},{core_data["fac2"]}'},
    )
    assert _ids(response) == {
        core_data["club_a"],
        core_data["club_private"],
    }

    response = client.get(
        "/api/catalog/clubs/",
        {"city": "mashhad", "fac": core_data["fac1"]},
    )
    assert _ids(response) == {
        core_data["club_a"],
        core_data["club_b"],
        core_data["club_private"],
    }

    response = client.get(
        "/api/catalog/clubs/",
        {"city": "test-other-city", "fac": f'{core_data["fac1"]},{core_data["fac2"]}'},
    )
    assert _ids(response) == {core_data["club_c"]}


def test_integration_price_boundaries_and_null_maximum(price_data) -> None:
    client = APIClient()

    response = client.get("/api/catalog/clubs/", {"price": "under_1m"})
    assert _ids(response) == {price_data["p1"]}

    response = client.get("/api/catalog/clubs/", {"price": "1m_2m"})
    assert _ids(response) == {
        price_data["p1"],
        price_data["p2"],
        price_data["p4"],
    }

    response = client.get("/api/catalog/clubs/", {"price": "over_2m"})
    assert _ids(response) == {price_data["p2"], price_data["p3"]}

    response = client.get("/api/catalog/clubs/", {"price": "inquiry_only"})
    assert _ids(response) == {price_data["p5"]}


def test_integration_farsi_search_and_percent_underscore_escaping(search_data) -> None:
    client = APIClient()

    response = client.get("/api/catalog/clubs/", {"q": "ورزشی"})
    assert _ids(response) == {search_data["farsi"]}

    response = client.get("/api/catalog/clubs/", {"q": "%"})
    assert _ids(response) == {search_data["farsi"]}

    response = client.get("/api/catalog/clubs/", {"q": "_"})
    assert _ids(response) == {search_data["farsi"]}

    response = client.get("/api/catalog/clubs/", {"q": "100%_test"})
    assert _ids(response) == {search_data["farsi"]}

    response = client.get("/api/catalog/clubs/", {"q": "%'; DROP TABLE clubs; --"})
    assert response.status_code == 200
    assert response.json()["results"] == []


def test_integration_sorting_pagination_and_out_of_range_page(pagination_data) -> None:
    client = APIClient()

    response = client.get(
        "/api/catalog/clubs/",
        {"sort": "alpha_asc", "page": "1", "page_size": "12"},
    )
    body = response.json()
    assert body["count"] == 15
    assert body["total_pages"] == 2
    assert [row["name"] for row in body["results"]] == [f"Club {index:02d}" for index in range(1, 13)]

    response = client.get(
        "/api/catalog/clubs/",
        {"sort": "alpha_asc", "page": "2", "page_size": "12"},
    )
    body = response.json()
    assert body["current_page"] == 2
    assert [row["name"] for row in body["results"]] == ["Club 13", "Club 14", "Club 15"]

    response = client.get(
        "/api/catalog/clubs/",
        {"sort": "alpha_asc", "page": "3", "page_size": "12"},
    )
    body = response.json()
    assert body["count"] == 15
    assert body["total_pages"] == 2
    assert body["current_page"] == 3
    assert body["results"] == []

    response = client.get(
        "/api/catalog/clubs/",
        {"sort": "alpha_desc", "page": "1", "page_size": "12"},
    )
    assert response.json()["results"][0]["name"] == "Club 15"


def test_integration_does_not_expose_private_fields(core_data) -> None:
    response = APIClient().get("/api/catalog/clubs/", {"q": "کلاب خصوصی"})
    assert response.status_code == 200
    results = response.json()["results"]
    assert len(results) == 1
    result = results[0]
    assert result["id"] == core_data["club_private"]

    forbidden = {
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
    assert not forbidden.intersection(result)
    assert "manager@test.invalid" not in response.content.decode()
    assert "scrypt$test$test" not in response.content.decode()


def test_integration_returns_nested_json_and_public_fields(core_data) -> None:
    response = APIClient().get("/api/catalog/clubs/", {"q": "کلاب خصوصی"})
    assert response.status_code == 200
    result = response.json()["results"][0]
    assert result["id"] == core_data["club_private"]
    assert any(item["id"] == core_data["sport1"] for item in result["sports"])
    assert {item["id"] for item in result["facilities"]} == {
        core_data["fac1"],
        core_data["fac2"],
    }
    assert result["images"]
    assert result["images"][0]["url"] == "https://example.invalid/private.jpg"
    assert result["hours"]
    assert isinstance(result["created_at"], str)
    assert isinstance(result["updated_at"], str)
    assert isinstance(result["published_at"], str)
    assert result["price"]["has_price"] is True
    assert result["price"]["min_toman"] == 1_200_000
    assert result["price"]["max_toman"] == 1_800_000