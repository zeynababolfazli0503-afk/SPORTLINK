"""Stdlib-only unit and security tests for user feature services and routing."""

from __future__ import annotations

import ast
from contextlib import nullcontext
import sys
import types
import unittest
from unittest import mock
import uuid
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _ensure_django_stubs() -> None:
    """Install lightweight Django stubs when Django is absent in the test container."""
    django_mod = sys.modules.get("django")
    if django_mod is None:
        django_mod = types.ModuleType("django")
        sys.modules["django"] = django_mod

    db_mod = sys.modules.get("django.db")
    if db_mod is None:
        db_mod = types.ModuleType("django.db")
        sys.modules["django.db"] = db_mod

    if not hasattr(db_mod, "IntegrityError"):
        class _IntegrityError(Exception):
            pass

        db_mod.IntegrityError = _IntegrityError

    if not hasattr(db_mod, "transaction"):
        class _FakeTransaction:
            @staticmethod
            def atomic():
                return nullcontext()

        db_mod.transaction = _FakeTransaction()

    if not hasattr(db_mod, "connection"):
        class _FakeConnection:
            def cursor(self):
                raise RuntimeError("Cursor must be patched in stdlib tests")

        db_mod.connection = _FakeConnection()

    utils_mod = sys.modules.get("django.utils")
    if utils_mod is None:
        utils_mod = types.ModuleType("django.utils")
        sys.modules["django.utils"] = utils_mod

    tz_mod = sys.modules.get("django.utils.timezone")
    if tz_mod is None:
        tz_mod = types.ModuleType("django.utils.timezone")
        tz_mod.now = lambda: "2026-12-23T01:00:00+00:00"
        sys.modules["django.utils.timezone"] = tz_mod

    utils_mod.timezone = tz_mod
    django_mod.db = db_mod
    django_mod.utils = utils_mod


_ensure_django_stubs()

from apps.core import user_services  # noqa: E402
from apps.accounts.rate_limit import AUTH_RATE_LIMITS  # noqa: E402


class FakeCursor:
    def __init__(self, handler=None):
        self.executed: list[tuple[str, object]] = []
        self.description: list[tuple[str]] = []
        self.rowcount = 1
        self._handler = handler
        self._rows: list[tuple] = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, sql, params=None):
        self.executed.append((str(sql), tuple(params) if params is not None else ()))
        if self._handler:
            result = self._handler(str(sql), params)
            if isinstance(result, dict):
                self.description = [(c,) for c in result.get("columns", [])]
                self._rows = list(result.get("rows", []))
                self.rowcount = result.get("rowcount", len(self._rows))
            else:
                self._rows = []

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


def _patch_db(cursor: FakeCursor):
    return (
        mock.patch.object(user_services.connection, "cursor", return_value=cursor),
        mock.patch.object(user_services.transaction, "atomic", return_value=nullcontext()),
    )


class UserProfileServiceTests(unittest.TestCase):
    def test_profile_update_rejects_privileged_and_unknown_fields(self) -> None:
        for forbidden in ("role", "mobile", "is_active", "deleted_at", "password", "password_hash", "id"):
            with self.assertRaises(user_services.UserFeatureError) as ctx:
                user_services.parse_profile_update({forbidden: "hacked"})
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertEqual(ctx.exception.code, "forbidden_fields")

    def test_profile_update_validates_fields_and_allows_empty_email_clear(self) -> None:
        payload = user_services.parse_profile_update(
            {
                "first_name": "  زهرا  ",
                "last_name": "  رضایی  ",
                "email": "",
                "bio": "  ورزشکار آماتور  ",
                "notification_sound_enabled": True,
            }
        )
        self.assertEqual(payload.updates["first_name"], "زهرا")
        self.assertEqual(payload.updates["last_name"], "رضایی")
        self.assertIsNone(payload.updates["email"])
        self.assertEqual(payload.updates["bio"], "ورزشکار آماتور")
        self.assertIs(payload.updates["notification_sound_enabled"], True)

        with self.assertRaises(user_services.UserFeatureError):
            user_services.parse_profile_update({"bio": "x" * 501})

        with self.assertRaises(user_services.UserFeatureError):
            user_services.parse_profile_update({"notification_sound_enabled": "yes"})

    def test_profile_update_checks_active_email_conflict(self) -> None:
        def handler(sql, _params):
            if "SELECT 1" in sql and "LOWER(email)" in sql:
                return {"rows": [(1,)]}
            return {"rows": []}

        cursor = FakeCursor(handler)
        p_cur, p_tx = _patch_db(cursor)
        payload = user_services.parse_profile_update({"email": "taken@example.com"})
        with p_cur, p_tx:
            with self.assertRaises(user_services.UserFeatureError) as ctx:
                user_services.update_user_profile(str(uuid.uuid4()), payload)
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(ctx.exception.code, "email_already_exists")

    def test_clear_user_avatar_updates_only_owner_row(self) -> None:
        user_id = str(uuid.uuid4())
        cursor = FakeCursor(lambda _sql, _params: {"rowcount": 1})
        p_cur, p_tx = _patch_db(cursor)
        with p_cur, p_tx:
            user_services.clear_user_avatar(user_id)
        sql, params = cursor.executed[0]
        self.assertIn("avatar_file_id = NULL", sql)
        self.assertIn("avatar_url = ''", sql)
        self.assertIn("WHERE id = %s", sql)
        self.assertEqual(params[1], user_id)


class UserCompareAndFavoritesTests(unittest.TestCase):
    def test_compare_add_enforces_max_two_limit_and_row_lock(self) -> None:
        club_a = str(uuid.uuid4())
        club_b = str(uuid.uuid4())
        club_c = str(uuid.uuid4())
        user_id = str(uuid.uuid4())

        def handler(sql, _params):
            if "SELECT id, name" in sql and "FROM clubs" in sql:
                return {"rows": [(club_c, "باشگاه سوم")]}
            if "SELECT uc.slot_index, uc.club_id" in sql:
                return {"rows": [(1, club_a), (2, club_b)]}
            return {"rows": [], "rowcount": 0}

        cursor = FakeCursor(handler)
        p_cur, p_tx = _patch_db(cursor)
        with p_cur, p_tx:
            with self.assertRaises(user_services.UserFeatureError) as ctx:
                user_services.add_compare_club(user_id, club_c)
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(ctx.exception.code, "compare_limit_reached")
        executed_sql = "\n".join(s for s, _ in cursor.executed)
        self.assertIn("FOR UPDATE", executed_sql)

    def test_compare_replace_rejects_more_than_two_clubs(self) -> None:
        ids = [str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())]
        cursor = FakeCursor(lambda _sql, params: {"rows": [(params[0], "Club")]})
        p_cur, p_tx = _patch_db(cursor)
        with p_cur, p_tx:
            with self.assertRaises(user_services.UserFeatureError) as ctx:
                user_services.replace_compare_clubs(str(uuid.uuid4()), ids)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.code, "compare_limit_reached")

    def test_add_favorite_club_rejects_unpublished_or_missing_club(self) -> None:
        cursor = FakeCursor(lambda _sql, _params: {"rows": []})
        p_cur, p_tx = _patch_db(cursor)
        with p_cur, p_tx:
            with self.assertRaises(user_services.UserFeatureError) as ctx:
                user_services.add_favorite_club(str(uuid.uuid4()), "missing-club")
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(ctx.exception.code, "club_not_found")


class NotificationsAndFormsTests(unittest.TestCase):
    def test_notification_delete_checks_access_and_soft_deletes_per_user(self) -> None:
        notif_id = str(uuid.uuid4())
        user_id = str(uuid.uuid4())
        cursor = FakeCursor(lambda _sql, _params: {"rows": []})
        p_cur, p_tx = _patch_db(cursor)
        with p_cur, p_tx:
            with self.assertRaises(user_services.UserFeatureError) as ctx:
                user_services.delete_user_notification(user_id, notif_id)
        self.assertEqual(ctx.exception.status_code, 404)

        def ok_handler(sql, _params):
            if "SELECT 1" in sql:
                return {"rows": [(1,)]}
            if "SELECT COUNT(*)" in sql:
                return {"rows": [(0,)]}
            return {"columns": [], "rows": [], "rowcount": 1}

        cursor2 = FakeCursor(ok_handler)
        p_cur2, p_tx2 = _patch_db(cursor2)
        with p_cur2, p_tx2:
            result = user_services.delete_user_notification(user_id, notif_id)
        self.assertEqual(result["unread_count"], 0)
        all_sql = "\n".join(s for s, _ in cursor2.executed)
        self.assertIn("INSERT INTO notification_user_states", all_sql)
        self.assertNotIn("DELETE FROM notifications", all_sql)

    def test_report_creation_accepts_persian_and_english_categories(self) -> None:
        club_id = str(uuid.uuid4())
        user_id = str(uuid.uuid4())
        report_id = str(uuid.uuid4())

        def handler(sql, params):
            if "SELECT id, name" in sql:
                return {"rows": [(club_id, "باشگاه آریا")]}
            if "INSERT INTO club_reports" in sql:
                return {
                    "columns": [
                        "id", "club_id", "category", "description", "evidence_name",
                        "status", "admin_reply", "submitted_at", "reviewed_at",
                    ],
                    "rows": [(
                        report_id, club_id, params[2], params[3], "",
                        "submitted", "", None, None,
                    )],
                }
            return {"rows": []}

        cursor = FakeCursor(handler)
        p_cur, p_tx = _patch_db(cursor)
        with p_cur, p_tx:
            report = user_services.create_club_report(
                user_id,
                {
                    "club_id": club_id,
                    "category": "شماره تماس نامعتبر",
                    "description": "شماره تماس درج‌شده برای این مجموعه پاسخگو نیست.",
                },
            )
        self.assertEqual(report["category"], "invalid_phone")
        self.assertEqual(report["status"], "submitted")
        self.assertEqual(report["evidence_name"], "")

    def test_management_request_detects_already_managed_club(self) -> None:
        club_id = str(uuid.uuid4())
        user_id = str(uuid.uuid4())

        def handler(sql, _params):
            if "SELECT id, name" in sql:
                return {"rows": [(club_id, "باشگاه نمونه")]}
            if "SELECT manager_user_id" in sql:
                return {"rows": [(None,)]}
            if "WHERE club_id = %s AND status = 'approved'" in sql:
                return {"rows": [("approved",)]}
            return {"rows": []}

        cursor = FakeCursor(handler)
        p_cur, p_tx = _patch_db(cursor)
        with p_cur, p_tx:
            with self.assertRaises(user_services.UserFeatureError) as ctx:
                user_services.create_management_request(
                    user_id,
                    {
                        "club_id": club_id,
                        "applicant_first_name": "علی",
                        "applicant_last_name": "کریمی",
                        "applicant_mobile": "۰۹۱۵۱۲۳۴۵۶۷",
                        "requested_club_name": "باشگاه نمونه",
                    },
                )
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(ctx.exception.code, "club_already_managed")

    def test_contact_validation_and_rate_limit_rules_exist(self) -> None:
        with self.assertRaises(user_services.UserFeatureError):
            user_services.validate_contact_message(
                {
                    "sender_name": "ع",
                    "sender_email": "bad-email",
                    "subject": "ت",
                    "message": "کوتاه",
                }
            )
        clean = user_services.validate_contact_message(
            {
                "sender_name": " سارا محمدی ",
                "sender_email": "SARA@Example.COM ",
                "subject": "پیشنهاد همکاری",
                "message": "سلام، لطفاً درباره همکاری باشگاه‌ها راهنمایی کنید.",
            }
        )
        self.assertEqual(clean["sender_email"], "sara@example.com")
        for action in ("profile_update", "report_create", "management_request_create", "contact_create"):
            self.assertIn(action, AUTH_RATE_LIMITS)


class UserFeatureSecurityAuditTests(unittest.TestCase):
    def test_private_views_require_auth_and_csrf_and_no_select_star(self) -> None:
        views_src = (BACKEND_DIR / "apps" / "core" / "user_views.py").read_text(encoding="utf-8")
        tree = ast.parse(views_src)
        checked_private = 0

        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef) or not node.name.endswith("_view"):
                continue
            dec_src = [ast.unparse(d) for d in node.decorator_list]
            if node.name == "contact_message_create_view":
                self.assertIn("csrf_enforced", dec_src)
                self.assertTrue(any("AllowAny" in d for d in dec_src))
            else:
                checked_private += 1
                self.assertTrue(any("IsAuthenticatedActive" in d for d in dec_src), node.name)
                if node.name not in {"user_profile_export_view", "user_favorites_view"}:
                    self.assertIn("csrf_enforced", dec_src, node.name)

        self.assertGreaterEqual(checked_private, 10)
        self.assertIn("storage_not_configured", views_src)
        self.assertIn("501", views_src)

        services_src = (BACKEND_DIR / "apps" / "core" / "user_services.py").read_text(encoding="utf-8")
        services_ast = ast.parse(services_src)
        docstring = ast.get_docstring(services_ast) or ""
        code_without_module_doc = services_src.replace(docstring, "", 1)
        self.assertNotIn("SELECT *", code_without_module_doc)
        self.assertNotIn("password_hash", code_without_module_doc)


if __name__ == "__main__":
    unittest.main()
