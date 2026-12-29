"""Stdlib-only verification for the read-only club detail endpoint.

Django/DRF/PostgreSQL are not required in this environment. The catalog module
only needs ``django.db.connection`` at import time, so a tiny fake is installed
before import. The tests assert identifier resolution, SQL predicates, single
query execution, public-field serialization, and URL/view wiring.
"""

from __future__ import annotations

import ast
import importlib.util
import sys
import types
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


class _FakeCursor:
    def __init__(self, row=None, columns=None):
        self.row = row
        self.columns = list(columns or [])
        self.executed = []
        self.description = [(column,) for column in self.columns]

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql, params=None):
        self.executed.append((sql, params))

    def fetchone(self):
        return self.row

    def fetchall(self):
        return []


class _FakeConnection:
    def __init__(self, row=None, columns=None):
        self.cursor_obj = _FakeCursor(row=row, columns=columns)

    def cursor(self):
        return self.cursor_obj


def _load_catalog_module():
    """Load catalog.py with a temporary django.db.connection stub.

    The stub is removed afterward so this stdlib test cannot leak a fake
    ``django`` module into other tests discovered in the same process.
    """

    saved_django = sys.modules.get("django")
    saved_db = sys.modules.get("django.db")
    django = types.ModuleType("django")
    db = types.ModuleType("django.db")
    db.connection = _FakeConnection()
    django.db = db
    sys.modules["django"] = django
    sys.modules["django.db"] = db
    try:
        spec = importlib.util.spec_from_file_location(
            "sportlink_catalog_under_test",
            BACKEND_DIR / "apps" / "core" / "catalog.py",
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)
            return module
        finally:
            sys.modules.pop(spec.name, None)
    finally:
        if saved_django is None:
            sys.modules.pop("django", None)
        else:
            sys.modules["django"] = saved_django
        if saved_db is None:
            sys.modules.pop("django.db", None)
        else:
            sys.modules["django.db"] = saved_db


catalog_module = _load_catalog_module()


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

FORBIDDEN_SQL_FRAGMENTS = (
    "manager_user_id",
    "submitted_by_user_id",
    "rejection_reason",
)


def detail_row(**overrides):
    row = {
        "id": uuid.UUID("11111111-1111-4111-8111-111111111111"),
        "legacy_key": "club-test-1",
        "slug": "club-test-1",
        "name": "Club Test 1",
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
        "display_order": 100,
        "views_count": 10,
        "search_impressions": 20,
        "phone_clicks": 3,
        "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 1, 2, tzinfo=timezone.utc),
        "published_at": datetime(2026, 1, 3, tzinfo=timezone.utc),
        "sports": [{"id": "futsal", "name": "Futsal", "category_id": "ball"}],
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
    row.update(overrides)
    return row


def use_row(row):
        if row is None:
            values = None
            columns = list(COLUMNS)
        else:
            values = tuple(row[column] for column in COLUMNS)
            columns = list(COLUMNS)
        connection = _FakeConnection(row=values, columns=columns)
        catalog_module.connection = connection
        return connection


def _urlpatterns(source: str):
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "urlpatterns" for target in node.targets
        ):
            routes = []
            for element in node.value.elts:
                if not (
                    isinstance(element, ast.Call)
                    and isinstance(element.func, ast.Name)
                    and element.func.id == "path"
                ):
                    continue
                pattern = (
                    element.args[0].value
                    if element.args and isinstance(element.args[0], ast.Constant)
                    else None
                )
                view = element.args[1].id if len(element.args) > 1 and isinstance(element.args[1], ast.Name) else None
                routes.append((pattern, view))
            return routes
    return []


def _api_view_decorators(source: str, function_name: str):
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or node.name != function_name:
            continue
        decorators = []
        for decorator in node.decorator_list:
            if (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Name)
                and decorator.func.id == "api_view"
            ):
                decorators.append(decorator)
        return decorators
    return []


class ClubDetailLookupTests(unittest.TestCase):
    def test_uuid_lookup_uses_id_parameter_and_public_columns(self):
        row = detail_row()
        connection = use_row(row)

        result = catalog_module.fetch_club(str(row["id"]))

        self.assertIsNotNone(result)
        self.assertEqual(result["id"], str(row["id"]))
        self.assertEqual(result["legacy_key"], "club-test-1")
        self.assertEqual(len(connection.cursor_obj.executed), 1)

        sql, params = connection.cursor_obj.executed[0]
        self.assertIn("c.id = %s", sql)
        self.assertNotIn("(c.legacy_key = %s OR c.slug = %s)", sql)
        self.assertEqual(params, (row["id"],))
        self.assertIn("c.status = 'published'", sql)
        self.assertIn("c.deleted_at IS NULL", sql)
        for forbidden in FORBIDDEN_SQL_FRAGMENTS:
            self.assertNotIn(forbidden, sql)
            self.assertNotIn(forbidden, result)

    def test_compact_uuid_is_accepted(self):
        row = detail_row()
        connection = use_row(row)
        compact = str(row["id"]).replace("-", "")

        result = catalog_module.fetch_club(compact)

        self.assertEqual(result["id"], str(row["id"]))
        sql, params = connection.cursor_obj.executed[0]
        self.assertIn("c.id = %s", sql)
        self.assertEqual(params, (row["id"],))

    def test_legacy_key_and_slug_use_identifier_parameters(self):
        row = detail_row()
        for identifier in ("club-test-1", "club-test-1-slug"):
            connection = use_row(row)

            result = catalog_module.fetch_club(identifier)

            self.assertEqual(result["id"], str(row["id"]))
            sql, params = connection.cursor_obj.executed[0]
            self.assertIn("(c.legacy_key = %s OR c.slug = %s)", sql)
            self.assertNotIn("c.id = %s", sql)
            self.assertEqual(params, (identifier, identifier))

    def test_missing_identifier_returns_none_with_one_query(self):
        connection = use_row(None)

        self.assertIsNone(catalog_module.fetch_club("missing-club"))
        self.assertEqual(len(connection.cursor_obj.executed), 1)

    def test_empty_and_oversized_identifiers_reject_before_database(self):
        connection = use_row(detail_row())

        for identifier in ("", "x" * 201):
            with self.assertRaises(catalog_module.InvalidIdentifier):
                catalog_module.fetch_club(identifier)

        self.assertEqual(connection.cursor_obj.executed, [])

    def test_detail_response_has_only_public_fields(self):
        row = detail_row()
        use_row(row)

        result = catalog_module.fetch_club(str(row["id"]))

        self.assertEqual(
            set(result),
            {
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
            },
        )
        self.assertNotIn("manager_user_id", result)
        self.assertNotIn("submitted_by_user_id", result)
        self.assertNotIn("rejection_reason", result)
        self.assertNotIn("deleted_at", result)

    def test_list_query_refactor_keeps_pagination_and_public_fields(self):
        row = detail_row()
        connection = use_row(row)
        connection.cursor_obj.fetchone = lambda: (15,)
        connection.cursor_obj.fetchall = lambda: [tuple(row[column] for column in COLUMNS)]

        query = catalog_module.parse_catalog_query(
            q=None,
            city="mashhad",
            neighborhood=None,
            sport=None,
            type=None,
            price="all",
            fac=(),
            sort="relevant",
            page="1",
            page_size="12",
        )
        total, clubs = catalog_module.fetch_clubs(query)

        self.assertEqual(total, 15)
        self.assertEqual(len(clubs), 1)
        self.assertEqual(len(connection.cursor_obj.executed), 2)

        count_sql, _ = connection.cursor_obj.executed[0]
        page_sql, page_params = connection.cursor_obj.executed[1]
        self.assertIn("c.status = 'published'", count_sql)
        self.assertIn("c.deleted_at IS NULL", count_sql)
        self.assertIn("LIMIT %s OFFSET %s", page_sql)
        self.assertEqual(page_params[-2:], (12, 0))
        self.assertNotIn("manager_user_id", page_sql)
        self.assertNotIn("submitted_by_user_id", page_sql)
        self.assertNotIn("rejection_reason", page_sql)
        self.assertEqual(clubs[0]["id"], str(row["id"]))
        self.assertEqual(clubs[0]["legacy_key"], "club-test-1")
        self.assertEqual(set(clubs[0]), set(catalog_module.serialize_club(row)))


class CatalogSearchQTests(unittest.TestCase):
    def test_q_search_includes_sport_names_with_five_parameters(self):
        row = detail_row()
        connection = use_row(row)
        connection.cursor_obj.fetchone = lambda: (1,)
        connection.cursor_obj.fetchall = lambda: [tuple(row[column] for column in COLUMNS)]

        query = catalog_module.parse_catalog_query(
            q="futsal",
            city="mashhad",
            neighborhood=None,
            sport=None,
            type=None,
            price="all",
            fac=(),
            sort="relevant",
            page="1",
            page_size="12",
        )
        total, clubs = catalog_module.fetch_clubs(query)

        self.assertEqual(total, 1)
        self.assertEqual(len(clubs), 1)
        self.assertEqual(len(connection.cursor_obj.executed), 2)

        count_sql, count_params = connection.cursor_obj.executed[0]
        page_sql, page_params = connection.cursor_obj.executed[1]

        self.assertEqual(page_sql.count("ILIKE %s"), 5)
        self.assertIn("s.name ILIKE %s ESCAPE '\\'", page_sql)
        self.assertIn("JOIN sports s ON s.id = cs.sport_id", page_sql)
        self.assertIn("cs.club_id = c.id", page_sql)

        pattern = "%futsal%"
        self.assertEqual(count_params[:1], ("mashhad",))
        self.assertEqual(count_params[1:6], (pattern,) * 5)
        self.assertEqual(page_params[0], "mashhad")
        self.assertEqual(page_params[1:6], (pattern,) * 5)
        self.assertEqual(page_params[-2:], (12, 0))

        for forbidden in FORBIDDEN_SQL_FRAGMENTS:
            self.assertNotIn(forbidden, page_sql)
            self.assertNotIn(forbidden, count_sql)

    def test_q_like_wildcards_are_escaped_for_every_parameter(self):
        row = detail_row()
        connection = use_row(row)
        connection.cursor_obj.fetchone = lambda: (0,)
        connection.cursor_obj.fetchall = lambda: []

        query = catalog_module.parse_catalog_query(
            q="50%_off",
            city="mashhad",
            neighborhood=None,
            sport=None,
            type=None,
            price="all",
            fac=(),
            sort="alpha_asc",
            page="1",
            page_size="12",
        )
        catalog_module.fetch_clubs(query)

        count_params = connection.cursor_obj.executed[0][1]
        pattern = "%50\\%\\_off%"
        self.assertEqual(count_params[1:6], (pattern,) * 5)
        self.assertEqual(len(set(count_params[1:6])), 1)

    def test_q_search_does_not_interpolate_values_into_sql(self):
        row = detail_row()
        connection = use_row(row)
        connection.cursor_obj.fetchone = lambda: (0,)
        connection.cursor_obj.fetchall = lambda: []

        query = catalog_module.parse_catalog_query(
            q="x'; DROP TABLE clubs; --",
            city="mashhad",
            neighborhood=None,
            sport=None,
            type=None,
            price="all",
            fac=(),
            sort="alpha_asc",
            page="1",
            page_size="12",
        )
        catalog_module.fetch_clubs(query)

        for sql, _params in connection.cursor_obj.executed:
            self.assertNotIn("DROP TABLE", sql)
            self.assertNotIn("x';", sql)


class CatalogDetailWiringTests(unittest.TestCase):
    def test_detail_route_is_registered_after_list_route(self):
        source = (BACKEND_DIR / "config" / "urls.py").read_text(encoding="utf-8")
        routes = _urlpatterns(source)

        self.assertEqual(
            routes,
            [
                ("api/health/", "health_check"),
                ("api/catalog/clubs/", "catalog_club_list"),
                ("api/catalog/clubs/<str:identifier>/", "catalog_club_detail"),
                ("api/catalog/categories/", "catalog_category_list"),
                ("api/catalog/sports/", "catalog_sport_list"),
                ("api/catalog/sports/<str:identifier>/", "catalog_sport_detail"),
                ("api/catalog/facilities/", "catalog_facility_list"),
                ("api/catalog/neighborhoods/", "catalog_neighborhood_list"),
                ("api/catalog/club-types/", "catalog_club_type_list"),
                ("api/user/", None),
                ("api/manager/", None),
                ("api/panel/", None),
                ("api/files/", None),
                ("api/support/contact/", "contact_message_create_view"),
                ("api/auth/", None),
            ],
        )

    def test_detail_and_list_views_are_get_only(self):
        views_source = (BACKEND_DIR / "apps" / "core" / "views.py").read_text(encoding="utf-8")

        for function_name in ("catalog_club_list", "catalog_club_detail"):
            decorators = _api_view_decorators(views_source, function_name)
            self.assertEqual(len(decorators), 1, function_name)
            decorator = decorators[0]
            self.assertTrue(decorator.args, function_name)
            allowed_methods = decorator.args[0]
            self.assertIsInstance(allowed_methods, ast.List)
            methods = {
                element.value for element in allowed_methods.elts if isinstance(element, ast.Constant)
            }
            self.assertEqual(methods, {"GET"}, function_name)


class InactiveSportsFilteringTests(unittest.TestCase):
    def test_public_club_card_and_detail_exclude_inactive_sports(self):
        row = detail_row()
        connection = use_row(row)

        catalog_module.fetch_club(str(row["id"]))
        detail_sql, _ = connection.cursor_obj.executed[0]
        self.assertIn("WHERE cs.club_id = c.id AND s.is_active = TRUE", detail_sql)

        list_conn = use_row(row)
        list_conn.cursor_obj.fetchone = lambda: (1,)
        list_conn.cursor_obj.fetchall = lambda: [tuple(row[column] for column in COLUMNS)]
        query = catalog_module.parse_catalog_query(
            q=None,
            city="mashhad",
            neighborhood=None,
            sport=None,
            type=None,
            price="all",
            fac=(),
            sort="relevant",
            page="1",
            page_size="12",
        )
        catalog_module.fetch_clubs(query)
        page_sql, _ = list_conn.cursor_obj.executed[1]
        self.assertIn("WHERE cs.club_id = c.id AND s.is_active = TRUE", page_sql)

    def test_public_club_search_and_sport_filter_exclude_inactive_sports(self):
        row = detail_row()
        connection = use_row(row)
        connection.cursor_obj.fetchone = lambda: (1,)
        connection.cursor_obj.fetchall = lambda: [tuple(row[column] for column in COLUMNS)]

        query = catalog_module.parse_catalog_query(
            q="futsal",
            city="mashhad",
            neighborhood=None,
            sport="futsal",
            type=None,
            price="all",
            fac=(),
            sort="relevant",
            page="1",
            page_size="12",
        )
        catalog_module.fetch_clubs(query)

        count_sql, count_params = connection.cursor_obj.executed[0]
        page_sql, page_params = connection.cursor_obj.executed[1]

        for sql in (count_sql, page_sql):
            self.assertIn(
                "WHERE cs.club_id = c.id AND s.is_active = TRUE AND s.name ILIKE %s ESCAPE '\\'",
                sql,
            )
            self.assertIn(
                "WHERE cs.club_id = c.id AND s.is_active = TRUE AND (s.id = %s OR s.name = %s)",
                sql,
            )
        self.assertEqual(count_params[:1], ("mashhad",))
        self.assertEqual(count_params[1:6], ("%futsal%",) * 5)
        self.assertEqual(count_params[6:8], ("futsal", "futsal"))
        self.assertEqual(page_params[:8], count_params[:8])

    def test_admin_deactivation_preserves_club_sports_and_super_admin_retains_history(self):
        admin_src = (BACKEND_DIR / "apps" / "core" / "admin_services.py").read_text(encoding="utf-8")
        tree = ast.parse(admin_src)
        toggle_fn = next(
            n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "update_admin_sport_active"
        )
        toggle_src = ast.get_source_segment(admin_src, toggle_fn) or ""
        self.assertIn("UPDATE sports SET is_active = %s", toggle_src)
        self.assertNotIn("DELETE FROM club_sports", toggle_src)

        super_src = (BACKEND_DIR / "apps" / "core" / "super_admin_services.py").read_text(encoding="utf-8")
        super_tree = ast.parse(super_src)
        detail_fn = next(
            n for n in ast.walk(super_tree) if isinstance(n, ast.FunctionDef) and n.name == "get_super_admin_club_detail"
        )
        detail_src = ast.get_source_segment(super_src, detail_fn) or ""
        self.assertIn("FROM club_sports cs", detail_src)
        self.assertNotIn("is_active = TRUE", detail_src)


if __name__ == "__main__":
    unittest.main()