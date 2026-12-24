"""Stdlib-only unit tests for catalog reference APIs (runnable without Django/PostgreSQL)."""

from __future__ import annotations

import ast
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _ensure_django_db_stub() -> None:
    """Provide a minimal `django.db.connection` stub when Django is absent."""
    if "django.db" in sys.modules:
        return
    django_mod = sys.modules.setdefault("django", types.ModuleType("django"))
    db_mod = types.ModuleType("django.db")
    db_mod.connection = types.SimpleNamespace(cursor=None)
    django_mod.db = db_mod
    sys.modules["django.db"] = db_mod


_ensure_django_db_stub()

from apps.core import catalog  # noqa: E402


class FakeCursor:
    def __init__(self, rows: list[tuple], columns: list[str]) -> None:
        self.rows = rows
        self.description = [(col,) for col in columns]
        self.executed: list[tuple[str, tuple]] = []

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, sql: str, params: tuple | list = ()) -> None:
        self.executed.append((sql, tuple(params)))

    def fetchall(self) -> list[tuple]:
        return list(self.rows)

    def fetchone(self) -> tuple | None:
        return self.rows[0] if self.rows else None


class CatalogReferenceQueryTests(unittest.TestCase):
    def test_categories_query_and_serializer(self) -> None:
        cursor = FakeCursor(
            rows=[("cat-1", "آبی", "aquatics", "توضیح", "/img.jpg", 1, 5)],
            columns=["id", "name", "slug", "description", "image_url", "display_order", "sports_count"],
        )
        with mock.patch.object(catalog.connection, "cursor", return_value=cursor):
            result = catalog.fetch_sports_categories()

        self.assertEqual(
            result,
            [
                {
                    "id": "cat-1",
                    "name": "آبی",
                    "slug": "aquatics",
                    "description": "توضیح",
                    "image_url": "/img.jpg",
                    "display_order": 1,
                    "sports_count": 5,
                }
            ],
        )
        sql, params = cursor.executed[0]
        self.assertIn("sc.is_active = TRUE", sql)
        self.assertNotIn("SELECT *", sql)
        self.assertEqual(params, ())

    def test_sports_query_escapes_wildcards_and_parameterizes_values(self) -> None:
        sql, params = catalog._build_sports_query(category="cat-1", q="شنا_100%", city="mashhad")
        self.assertNotIn("cat-1", sql)
        self.assertNotIn("شنا_100%", sql)
        self.assertIn("ESCAPE '\\'", sql)
        self.assertEqual(params[0], "mashhad")
        self.assertEqual(params[1:3], ("cat-1", "cat-1"))
        self.assertEqual(params[3:5], ("%شنا\\_100\\%%", "%شنا\\_100\\%%"))

    def test_sports_query_rejects_oversized_parameters(self) -> None:
        with self.assertRaises(catalog.InvalidQueryParameter) as cat_err:
            catalog._build_sports_query(category="x" * 51)
        self.assertEqual(cat_err.exception.parameter, "category")

        with self.assertRaises(catalog.InvalidQueryParameter) as q_err:
            catalog._build_sports_query(q="x" * (catalog.MAX_Q_LENGTH + 1))
        self.assertEqual(q_err.exception.parameter, "q")

    def test_sport_detail_validates_identifier_and_serializes(self) -> None:
        with self.assertRaises(catalog.InvalidIdentifier):
            catalog.fetch_sport("   ")
        with self.assertRaises(catalog.InvalidIdentifier):
            catalog.fetch_sport("a" * 65)

        cursor = FakeCursor(
            rows=[("swimming", "aquatics", "آبی", "aquatics", "توضیح دسته", "شنا", "خلاصه", "شرح", "/s.jpg", 3)],
            columns=[
                "id",
                "category_id",
                "category_name",
                "category_slug",
                "category_description",
                "name",
                "short_summary",
                "description",
                "image_url",
                "clubs_count",
            ],
        )
        with mock.patch.object(catalog.connection, "cursor", return_value=cursor):
            item = catalog.fetch_sport("swimming")

        self.assertIsNotNone(item)
        assert item is not None
        self.assertEqual(item["id"], "swimming")
        self.assertEqual(item["clubs_count"], 3)
        self.assertEqual(cursor.executed[0][1], ("mashhad", "swimming", "swimming"))

    def test_facilities_neighborhoods_and_club_types_queries(self) -> None:
        fac_cursor = FakeCursor(
            rows=[("parking", "پارکینگ", True, 1)],
            columns=["id", "name", "is_standard", "display_order"],
        )
        with mock.patch.object(catalog.connection, "cursor", return_value=fac_cursor):
            facilities = catalog.fetch_facilities()
        self.assertEqual(facilities[0]["id"], "parking")
        self.assertTrue(facilities[0]["is_standard"])

        hood_cursor = FakeCursor(
            rows=[(1, 1, "mashhad", "مشهد", "سجاد", "sajjad", 1, 4)],
            columns=["id", "city_id", "city_slug", "city_name", "name", "slug", "display_order", "clubs_count"],
        )
        with mock.patch.object(catalog.connection, "cursor", return_value=hood_cursor):
            hoods = catalog.fetch_neighborhoods(city="1")
        self.assertEqual(hoods[0]["slug"], "sajjad")
        self.assertEqual(hoods[0]["clubs_count"], 4)
        self.assertEqual(hood_cursor.executed[0][1], (1,))

        type_cursor = FakeCursor(
            rows=[(2, "باشگاه بدنسازی", "bodybuilding-gym", 2, 7)],
            columns=["id", "name", "slug", "display_order", "clubs_count"],
        )
        with mock.patch.object(catalog.connection, "cursor", return_value=type_cursor):
            club_types = catalog.fetch_club_types(city="mashhad")
        self.assertEqual(club_types[0]["slug"], "bodybuilding-gym")
        self.assertEqual(club_types[0]["clubs_count"], 7)
        self.assertEqual(type_cursor.executed[0][1], ("mashhad",))


class CatalogReferenceRoutingTests(unittest.TestCase):
    def test_urls_register_all_reference_endpoints_under_catalog_prefix(self) -> None:
        urls_src = (BACKEND_DIR / "config" / "urls.py").read_text(encoding="utf-8")
        tree = ast.parse(urls_src)
        routes = [
            str(node.args[0].value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "path"
            and node.args
            and isinstance(node.args[0], ast.Constant)
        ]

        expected = {
            "api/health/",
            "api/catalog/clubs/",
            "api/catalog/clubs/<str:identifier>/",
            "api/catalog/categories/",
            "api/catalog/sports/",
            "api/catalog/sports/<str:identifier>/",
            "api/catalog/facilities/",
            "api/catalog/neighborhoods/",
            "api/catalog/club-types/",
            "api/user/",
            "api/manager/",
            "api/panel/",
            "api/files/",
            "api/support/contact/",
            "api/auth/",
        }
        self.assertEqual(set(routes), expected)

    def test_reference_views_are_get_only_and_allow_any(self) -> None:
        views_src = (BACKEND_DIR / "apps" / "core" / "views.py").read_text(encoding="utf-8")
        tree = ast.parse(views_src)
        target_views = {
            "catalog_category_list",
            "catalog_sport_list",
            "catalog_sport_detail",
            "catalog_facility_list",
            "catalog_neighborhood_list",
            "catalog_club_type_list",
        }
        seen: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in target_views:
                seen.add(node.name)
                decorator_dump = ast.dump(ast.Module(body=node.decorator_list, type_ignores=[]))
                self.assertIn("api_view", decorator_dump)
                self.assertIn("'GET'", decorator_dump)
                self.assertIn("AllowAny", decorator_dump)
        self.assertEqual(seen, target_views)


if __name__ == "__main__":
    unittest.main()
