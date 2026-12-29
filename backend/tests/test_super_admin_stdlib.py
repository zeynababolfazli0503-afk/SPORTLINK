"""Stdlib-only unit and security audit tests for the Super Admin Panel backend."""

from __future__ import annotations

import ast
from pathlib import Path
import sys
import types
import unittest
from unittest import mock
import uuid

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from tests.test_manager_admin_stdlib import _ensure_django_stubs

_ensure_django_stubs()

from apps.core import admin_services, super_admin_services


class FakeCursor:
    def __init__(self, responses):
        self.responses = list(responses)
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params=None):
        self.queries.append((sql, list(params or [])))

    def fetchone(self):
        if not self.responses:
            return None
        return self.responses.pop(0)

    def fetchall(self):
        if not self.responses:
            return []
        item = self.responses.pop(0)
        return item if isinstance(item, list) else []


def _make_actor(role="super_admin"):
    return types.SimpleNamespace(
        id=str(uuid.uuid4()),
        first_name="مدیر",
        last_name="کل",
        mobile="09151234567",
        role=role,
        is_active=True,
    )


class SuperAdminSecurityAuditTests(unittest.TestCase):
    def test_every_super_admin_view_enforces_is_super_admin_and_csrf_on_mutations(self):
        src = (BACKEND_DIR / "apps/core/super_admin_views.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        views = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.endswith("_view")]
        self.assertGreaterEqual(len(views), 17)

        for fn in views:
            decos = [ast.unparse(d) for d in fn.decorator_list]
            self.assertTrue(
                any("IsSuperAdmin" in d for d in decos),
                f"{fn.name} must enforce IsSuperAdmin",
            )
            mutating = any(
                any(m in d for m in ('"POST"', '"PATCH"', '"PUT"', '"DELETE"'))
                for d in decos
                if "api_view" in d
            )
            if mutating:
                self.assertTrue(
                    any(d == "csrf_enforced" for d in decos),
                    f"Mutating view {fn.name} must enforce @csrf_enforced",
                )

    def test_super_admin_services_has_no_select_star_or_sensitive_columns(self):
        src = (BACKEND_DIR / "apps/core/super_admin_services.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        doc = ast.get_docstring(tree, clean=False) or ""
        body_src = src.replace(doc, "")
        self.assertNotIn("SELECT *", body_src.upper())
        for forbidden in ("password_hash", "token_hash", "code_hash"):
            self.assertNotIn(forbidden, body_src)

    def test_admin_urls_mounts_super_routes(self):
        src = (BACKEND_DIR / "apps/core/admin_urls.py").read_text(encoding="utf-8")
        self.assertIn('path("super/", include("apps.core.super_admin_urls"))', src)


class SuperAdminServiceUnitTests(unittest.TestCase):
    def test_publish_rejects_incomplete_club_record(self):
        club_id = str(uuid.uuid4())
        actor = _make_actor()
        cursor = FakeCursor([
            (club_id, "باشگاه تست", "pending", None, None, "کوچه", "invalid", None, None)
        ])
        with mock.patch.object(admin_services.connection, "cursor", return_value=cursor):
            with self.assertRaises(admin_services.AdminPanelError) as ctx:
                admin_services.update_admin_club_status(actor, club_id, "published")
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.code, "incomplete_club_record")

    def test_update_club_rejects_price_max_below_price_min(self):
        club_id = str(uuid.uuid4())
        actor = _make_actor()
        cursor = FakeCursor([
            (
                club_id, "باشگاه آفتاب", 1, 2, 3,
                "آدرس", "مشهد بلوار وکیل‌آباد", "",
                "", "", "05138451234", "",
                "", "", False, None, None, "استعلام قیمت",
                False, 0,
            )
        ])
        with mock.patch.object(super_admin_services.connection, "cursor", return_value=cursor):
            with self.assertRaises(admin_services.AdminPanelError) as ctx:
                super_admin_services.update_super_admin_club(
                    actor,
                    club_id,
                    {"has_price": True, "price_min_toman": 500000, "price_max_toman": 200000},
                )
        self.assertEqual(ctx.exception.field, "price_max_toman")

    def test_assign_manager_rejects_user_already_managing_other_club(self):
        actor = _make_actor()
        user_id = str(uuid.uuid4())
        club_id = str(uuid.uuid4())
        other_club_id = str(uuid.uuid4())
        cursor = FakeCursor([
            (user_id, "علی", "رضایی", "user", True),
            (club_id, "باشگاه جدید", None),
            (other_club_id, "باشگاه قبلی"),
        ])
        with mock.patch.object(super_admin_services.connection, "cursor", return_value=cursor):
            with self.assertRaises(admin_services.AdminPanelError) as ctx:
                super_admin_services.assign_club_manager(actor, user_id=user_id, club_id=club_id)
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(ctx.exception.code, "manager_already_assigned")

    def test_revoke_manager_rejects_non_matching_manager(self):
        actor = _make_actor()
        user_id = str(uuid.uuid4())
        other_id = str(uuid.uuid4())
        club_id = str(uuid.uuid4())
        cursor = FakeCursor([
            (club_id, "باشگاه تست", other_id),
        ])
        with mock.patch.object(super_admin_services.connection, "cursor", return_value=cursor):
            with self.assertRaises(admin_services.AdminPanelError) as ctx:
                super_admin_services.revoke_club_manager(actor, user_id=user_id, club_id=club_id)
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(ctx.exception.code, "not_club_manager")

    def test_activity_logs_rejects_invalid_date(self):
        with self.assertRaises(admin_services.AdminPanelError) as ctx:
            super_admin_services.list_super_activity_logs(date_from="not-a-date")
        self.assertEqual(ctx.exception.field, "date_from")

    def test_create_category_rejects_unsafe_slug(self):
        actor = _make_actor()
        with self.assertRaises(admin_services.AdminPanelError) as ctx:
            super_admin_services.create_super_category(actor, {"id": "../bad!", "name": "تست"})
        self.assertEqual(ctx.exception.code, "invalid_slug")


class InactiveReferenceRulesTests(unittest.TestCase):
    def _club_row(self, club_id: str, *, city_id: int = 1, hood_id: int = 2, type_id: int = 3):
        return (
            club_id, "باشگاه آفتاب", city_id, hood_id, type_id,
            "آدرس", "مشهد بلوار وکیل‌آباد", "",
            "", "", "05138451234", "",
            "", "", False, None, None, "استعلام قیمت",
            False, 0,
        )

    def test_create_admin_club_rejects_inactive_neighborhood_and_club_type(self):
        actor = _make_actor()
        payload = {
            "name": "باشگاه جدید تست",
            "full_address": "مشهد، بلوار سجاد، پلاک ۱۰",
            "phone": "05138451234",
            "neighborhood_id": 9,
            "club_type_id": 8,
        }

        cur_hood = FakeCursor([None])
        with mock.patch.object(admin_services.connection, "cursor", return_value=cur_hood):
            with self.assertRaises(admin_services.AdminPanelError) as ctx_h:
                admin_services.create_admin_club(actor, payload)
        self.assertEqual(ctx_h.exception.status_code, 400)
        self.assertEqual(ctx_h.exception.field, "neighborhood_id")
        self.assertIn("is_active = TRUE", cur_hood.queries[0][0])

        cur_type = FakeCursor([(9, 1, "محله فعال"), None])
        with mock.patch.object(admin_services.connection, "cursor", return_value=cur_type):
            with self.assertRaises(admin_services.AdminPanelError) as ctx_t:
                admin_services.create_admin_club(actor, payload)
        self.assertEqual(ctx_t.exception.status_code, 400)
        self.assertEqual(ctx_t.exception.field, "club_type_id")
        self.assertIn("is_active = TRUE", cur_type.queries[1][0])

    def test_update_club_rejects_newly_assigning_inactive_neighborhood_or_club_type(self):
        club_id = str(uuid.uuid4())
        actor = _make_actor()

        cur_hood = FakeCursor([self._club_row(club_id, hood_id=2, type_id=3), (9, False)])
        with mock.patch.object(super_admin_services.connection, "cursor", return_value=cur_hood):
            with self.assertRaises(admin_services.AdminPanelError) as ctx_h:
                super_admin_services.update_super_admin_club(actor, club_id, {"neighborhood_id": 9})
        self.assertEqual(ctx_h.exception.status_code, 400)
        self.assertEqual(ctx_h.exception.code, "inactive_neighborhood")
        self.assertEqual(ctx_h.exception.field, "neighborhood_id")

        cur_type = FakeCursor([self._club_row(club_id, hood_id=2, type_id=3), (8, False)])
        with mock.patch.object(super_admin_services.connection, "cursor", return_value=cur_type):
            with self.assertRaises(admin_services.AdminPanelError) as ctx_t:
                super_admin_services.update_super_admin_club(actor, club_id, {"club_type_id": 8})
        self.assertEqual(ctx_t.exception.status_code, 400)
        self.assertEqual(ctx_t.exception.code, "inactive_club_type")
        self.assertEqual(ctx_t.exception.field, "club_type_id")

    def test_update_club_allows_retaining_currently_assigned_inactive_references(self):
        club_id = str(uuid.uuid4())
        actor = _make_actor()
        cursor = FakeCursor([
            self._club_row(club_id, hood_id=2, type_id=3),
            (2, False),  # currently assigned neighborhood is inactive
            (3, False),  # currently assigned club type is inactive
        ])
        with (
            mock.patch.object(super_admin_services.connection, "cursor", return_value=cursor),
            mock.patch.object(super_admin_services, "get_super_admin_club_detail", return_value={"id": club_id}) as detail_mock,
            mock.patch.object(super_admin_services, "log_admin_activity") as log_mock,
        ):
            res = super_admin_services.update_super_admin_club(
                actor,
                club_id,
                {"neighborhood_id": 2, "club_type_id": 3},
            )
        self.assertEqual(res, {"id": club_id})
        detail_mock.assert_called_once_with(club_id)
        log_mock.assert_called_once()
        self.assertEqual(log_mock.call_args.kwargs["metadata"], {"changes": {}})

    def test_update_club_rejects_boolean_reference_ids(self):
        club_id = str(uuid.uuid4())
        actor = _make_actor()
        cur_h = FakeCursor([self._club_row(club_id)])
        with mock.patch.object(super_admin_services.connection, "cursor", return_value=cur_h):
            with self.assertRaises(admin_services.AdminPanelError) as ctx_h:
                super_admin_services.update_super_admin_club(actor, club_id, {"neighborhood_id": True})
        self.assertEqual(ctx_h.exception.field, "neighborhood_id")

        cur_t = FakeCursor([self._club_row(club_id)])
        with mock.patch.object(super_admin_services.connection, "cursor", return_value=cur_t):
            with self.assertRaises(admin_services.AdminPanelError) as ctx_t:
                super_admin_services.update_super_admin_club(actor, club_id, {"club_type_id": False})
        self.assertEqual(ctx_t.exception.field, "club_type_id")

    def test_historical_references_remain_visible_and_admin_modal_filters_replacements(self):
        src = (BACKEND_DIR / "apps" / "core" / "super_admin_services.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        for fn_name in (
            "list_super_admin_clubs",
            "get_super_admin_club_detail",
            "list_super_neighborhoods",
            "list_super_club_types",
            "update_super_neighborhood",
            "update_super_club_type",
        ):
            fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == fn_name)
            seg = ast.get_source_segment(src, fn) or ""
            self.assertNotIn("DELETE FROM clubs", seg, fn_name)
            if fn_name in {"list_super_admin_clubs", "get_super_admin_club_detail"}:
                self.assertNotIn("n.is_active = TRUE", seg, fn_name)
                self.assertNotIn("ct.is_active = TRUE", seg, fn_name)

        clubs_js = (BACKEND_DIR.parent / "admin" / "js" / "views" / "clubs.js").read_text(encoding="utf-8")
        self.assertIn("n.is_active || Number(n.id) === Number(club.neighborhood_id)", clubs_js)
        self.assertIn("t.is_active || Number(t.id) === Number(club.club_type_id)", clubs_js)
        self.assertIn("(غیرفعال)", clubs_js)


if __name__ == "__main__":
    unittest.main()
