"""Phase 3 stdlib-only security and business-logic regression tests.

Runnable in Python 3.11 without Django/PostgreSQL installed.
"""

from __future__ import annotations

import ast
from contextlib import nullcontext
from pathlib import Path
import sys
import types
import unittest
from unittest import mock
import uuid

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from test_manager_admin_stdlib import _ensure_django_stubs, _ScriptCursor  # noqa: E402

_ensure_django_stubs()


def _ensure_session_stubs() -> None:
    """Register minimal idempotent stubs for session_store imports."""
    db_mod = sys.modules["django.db"]
    if not hasattr(db_mod, "DatabaseError"):
        db_mod.DatabaseError = type("DatabaseError", (Exception,), {})

    contrib_mod = sys.modules.setdefault("django.contrib", types.ModuleType("django.contrib"))
    auth_mod = sys.modules.setdefault("django.contrib.auth", types.ModuleType("django.contrib.auth"))
    if not hasattr(auth_mod, "BACKEND_SESSION_KEY"):
        auth_mod.BACKEND_SESSION_KEY = "_auth_user_backend"
    if not hasattr(auth_mod, "HASH_SESSION_KEY"):
        auth_mod.HASH_SESSION_KEY = "_auth_user_hash"
    if not hasattr(auth_mod, "SESSION_KEY"):
        auth_mod.SESSION_KEY = "_auth_user_id"
    contrib_mod.auth = auth_mod

    sessions_mod = sys.modules.setdefault("django.contrib.sessions", types.ModuleType("django.contrib.sessions"))
    backends_mod = sys.modules.setdefault(
        "django.contrib.sessions.backends", types.ModuleType("django.contrib.sessions.backends")
    )
    base_mod = sys.modules.setdefault(
        "django.contrib.sessions.backends.base", types.ModuleType("django.contrib.sessions.backends.base")
    )
    if not hasattr(base_mod, "CreateError"):
        base_mod.CreateError = type("CreateError", (Exception,), {})
    if not hasattr(base_mod, "UpdateError"):
        base_mod.UpdateError = type("UpdateError", (Exception,), {})
    if not hasattr(base_mod, "SessionBase"):
        class _SessionBase(dict):
            def __init__(self, session_key=None):
                super().__init__()
                self._session_key = session_key
                self.modified = False

            @property
            def session_key(self):
                return self._session_key

            def get(self, key, default=None):
                return super().get(key, default)

        base_mod.SessionBase = _SessionBase
    backends_mod.base = base_mod
    sessions_mod.backends = backends_mod
    contrib_mod.sessions = sessions_mod


_ensure_session_stubs()

from apps.accounts import rate_limit, session_store  # noqa: E402
from apps.core import admin_services, file_services, manager_services, user_services  # noqa: E402
from apps.core.storage import StorageError  # noqa: E402


class _FakeDb:
    def __init__(self, cursor: _ScriptCursor) -> None:
        self._cursor = cursor

    def cursor(self) -> _ScriptCursor:
        return self._cursor


class Phase3SessionAndRateLimitTests(unittest.TestCase):
    def test_session_save_raises_update_error_instead_of_resurrecting_revoked_row(self) -> None:
        cur = _ScriptCursor(fetchone_seq=[(30,)], rowcount=0)
        store = session_store.SessionStore(session_key="raw-revoked-session-key")
        store[session_store.SESSION_KEY] = str(uuid.uuid4())

        with mock.patch.object(session_store.connection, "cursor", return_value=cur):
            with self.assertRaises(session_store.UpdateError):
                store.save(must_create=False)

        self.assertIsNone(store.session_key)
        self.assertFalse(any("INSERT INTO user_sessions" in sql for sql, _ in cur.executed))
        self.assertTrue(any("UPDATE user_sessions" in sql for sql, _ in cur.executed))

    def test_register_rate_limit_rule_and_view_wiring(self) -> None:
        self.assertIn("register", rate_limit.AUTH_RATE_LIMITS)
        ip_rule, mobile_rule = rate_limit.AUTH_RATE_LIMITS["register"]
        self.assertGreater(ip_rule.limit, 0)
        self.assertGreater(mobile_rule.limit, 0)

        views_src = (BACKEND_DIR / "apps" / "accounts" / "views.py").read_text(encoding="utf-8")
        tree = ast.parse(views_src)
        register_fn = next(
            n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "register_view"
        )
        found = False
        for node in ast.walk(register_fn):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "enforce_auth_rate_limit"
            ):
                for kw in node.keywords:
                    if kw.arg == "action" and isinstance(kw.value, ast.Constant) and kw.value.value == "register":
                        found = True
        self.assertTrue(found)


class Phase3FileSecurityTests(unittest.TestCase):
    def test_verify_owned_private_attachment_locks_and_blocks_reuse(self) -> None:
        fid = str(uuid.uuid4())
        uid = str(uuid.uuid4())

        for purpose, table in (
            ("report_evidence", "club_reports"),
            ("management_document", "club_management_requests"),
        ):
            cur = _ScriptCursor(
                fetchone_seq=[
                    (fid, "doc.pdf", purpose, uid, True),
                    (1,),
                ]
            )
            with self.assertRaises(StorageError) as ctx:
                file_services.verify_owned_private_attachment(
                    file_id=fid,
                    user_id=uid,
                    expected_purpose=purpose,
                    db_conn=_FakeDb(cur),
                    for_update=True,
                    check_unused=True,
                )
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertEqual(ctx.exception.code, "attachment_already_used")
            self.assertIn("FOR UPDATE", cur.executed[0][0])
            self.assertIn(table, cur.executed[1][0])

    def test_delete_stored_file_blocks_referenced_file_with_409(self) -> None:
        fid = str(uuid.uuid4())
        uid = str(uuid.uuid4())
        cur = _ScriptCursor(
            fetchone_seq=[
                (fid, "evidence/2026/12/doc.pdf", "report_evidence", uid),
                (1,),
            ]
        )
        with self.assertRaises(StorageError) as ctx:
            file_services.delete_stored_file(
                file_id=fid,
                requester_user_id=uid,
                requester_role="user",
                backend=object(),
                db_conn=_FakeDb(cur),
                atomic_factory=nullcontext,
            )
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(ctx.exception.code, "file_in_use")
        self.assertIn("FOR UPDATE", cur.executed[0][0])
        self.assertIn("club_reports", cur.executed[1][0])
        self.assertIn("club_management_requests", cur.executed[1][0])
        self.assertFalse(any("DELETE FROM stored_files" in sql for sql, _ in cur.executed))

    def test_lookup_club_image_storage_ref_handles_malformed_uuids_without_db_query(self) -> None:
        cur = _ScriptCursor()
        result = file_services.lookup_club_image_storage_ref(
            club_id="not-a-uuid",
            image_id=str(uuid.uuid4()),
            db_conn=_FakeDb(cur),
        )
        self.assertEqual(result, (None, None))
        self.assertEqual(cur.executed, [])

        result2 = file_services.lookup_club_image_storage_ref(
            club_id=str(uuid.uuid4()),
            image_id="bad-image-id",
            db_conn=_FakeDb(cur),
        )
        self.assertEqual(result2, (None, None))
        self.assertEqual(cur.executed, [])


class Phase3OwnershipAndWorkflowTests(unittest.TestCase):
    def test_lock_owned_club_row_denies_when_ownership_revoked(self) -> None:
        cur = _ScriptCursor(fetchone_seq=[None])
        with self.assertRaises(manager_services.ManagerFeatureError) as ctx:
            manager_services._lock_owned_club_row(cur, str(uuid.uuid4()), str(uuid.uuid4()))
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.code, "club_access_denied")
        self.assertIn("FOR UPDATE", cur.executed[0][0])

    def test_all_seven_manager_mutations_lock_owned_club_row_inside_atomic(self) -> None:
        src = (BACKEND_DIR / "apps" / "core" / "manager_services.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        required_fns = {
            "update_managed_club_sports_facilities",
            "update_managed_club_hours",
            "set_primary_managed_club_image",
            "reorder_managed_club_images",
            "delete_managed_club_image",
            "create_managed_club_change_request",
            "delete_pending_change_request",
        }
        seen = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in required_fns:
                seen.add(node.name)
                found_inside_atomic = False
                for sub in ast.walk(node):
                    if isinstance(sub, ast.With):
                        ctx_src = " ".join(ast.unparse(item.context_expr) for item in sub.items)
                        if "transaction.atomic" in ctx_src:
                            if "_lock_owned_club_row(" in ast.unparse(sub):
                                found_inside_atomic = True
                self.assertTrue(found_inside_atomic, f"{node.name} missing _lock_owned_club_row inside atomic")
        self.assertEqual(seen, required_fns)

    def test_create_management_request_blocks_club_with_direct_manager_user_id(self) -> None:
        club_id = str(uuid.uuid4())
        manager_id = str(uuid.uuid4())
        cur = _ScriptCursor(
            fetchone_seq=[
                (club_id, "باشگاه تست"),
                (manager_id,),
            ]
        )
        with (
            mock.patch.object(user_services.connection, "cursor", return_value=cur),
            mock.patch.object(user_services.transaction, "atomic", side_effect=lambda: nullcontext()),
        ):
            with self.assertRaises(user_services.UserFeatureError) as ctx:
                user_services.create_management_request(
                    str(uuid.uuid4()),
                    {
                        "club_id": club_id,
                        "applicant_first_name": "سارا",
                        "applicant_last_name": "رضایی",
                        "applicant_mobile": "09151234567",
                        "requested_club_name": "باشگاه تست",
                    },
                )
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(ctx.exception.code, "club_already_managed")
        self.assertIn("FOR UPDATE", cur.executed[1][0])

    def test_create_club_report_verifies_evidence_with_lock_and_unused_check(self) -> None:
        club_id = str(uuid.uuid4())
        uid = str(uuid.uuid4())
        fid = str(uuid.uuid4())
        report_id = str(uuid.uuid4())

        class _DescCursor(_ScriptCursor):
            description = [
                ("id",), ("club_id",), ("category",), ("description",),
                ("evidence_file_id",), ("evidence_name",), ("status",),
                ("admin_reply",), ("submitted_at",), ("reviewed_at",),
            ]

        cur = _DescCursor(
            fetchone_seq=[
                (club_id, "باشگاه تست"),
                (report_id, club_id, "invalid_info", "اطلاعات آدرس این باشگاه نادرست ثبت شده است", fid, "proof.pdf", "submitted", "", None, None),
            ]
        )
        with (
            mock.patch.object(user_services.connection, "cursor", return_value=cur),
            mock.patch.object(user_services.transaction, "atomic", side_effect=lambda: nullcontext()),
            mock.patch.object(
                file_services,
                "verify_owned_private_attachment",
                return_value=(fid, "proof.pdf"),
            ) as verify_mock,
        ):
            res = user_services.create_club_report(
                uid,
                {
                    "club_id": club_id,
                    "category": "invalid_info",
                    "description": "اطلاعات آدرس این باشگاه نادرست ثبت شده است",
                    "evidence_file_id": fid,
                },
            )
        self.assertEqual(res["evidence_file_id"], fid)
        verify_mock.assert_called_once_with(
            file_id=fid,
            user_id=uid,
            expected_purpose="report_evidence",
            for_update=True,
            check_unused=True,
        )


class Phase3AdminSecurityTests(unittest.TestCase):
    def _actor(self, role: str = "super_admin"):
        return types.SimpleNamespace(
            id=str(uuid.uuid4()),
            role=role,
            first_name="ادمین",
            last_name="تست",
            mobile="09150000009",
            get_admin_permissions=lambda: [],
        )

    def test_validate_internal_or_https_link_blocks_protocol_relative_and_backslash(self) -> None:
        for bad in ("//evil.example/phish", "/\\evil.example/phish", "javascript:alert(1)", "data:text/html,hi"):
            with self.assertRaises(admin_services.AdminPanelError, msg=bad) as ctx:
                admin_services._validate_internal_or_https_link(bad)
            self.assertEqual(ctx.exception.code, "invalid_link")
        self.assertEqual(admin_services._validate_internal_or_https_link("/pages/clubs.html"), "/pages/clubs.html")

    def test_review_management_request_rejects_inactive_and_admin_roles(self) -> None:
        actor = self._actor()
        req_id = str(uuid.uuid4())
        applicant_id = str(uuid.uuid4())
        club_id = str(uuid.uuid4())

        # Inactive applicant
        cur_inactive = _ScriptCursor(
            fetchone_seq=[
                (req_id, applicant_id, club_id, "باشگاه تست", "pending"),
                (club_id, None),
                None,
                ("user", False),
            ]
        )
        with (
            mock.patch.object(admin_services.connection, "cursor", return_value=cur_inactive),
            mock.patch.object(admin_services.transaction, "atomic", side_effect=lambda: nullcontext()),
        ):
            with self.assertRaises(admin_services.AdminPanelError) as ctx1:
                admin_services.review_admin_management_request(actor, req_id, "approved")
        self.assertEqual(ctx1.exception.status_code, 400)
        self.assertEqual(ctx1.exception.code, "user_inactive")

        # Super admin or sub admin target
        for role in ("super_admin", "sub_admin"):
            cur_role = _ScriptCursor(
                fetchone_seq=[
                    (req_id, applicant_id, club_id, "باشگاه تست", "pending"),
                    (club_id, None),
                    None,
                    (role, True),
                ]
            )
            with (
                mock.patch.object(admin_services.connection, "cursor", return_value=cur_role),
                mock.patch.object(admin_services.transaction, "atomic", side_effect=lambda: nullcontext()),
            ):
                with self.assertRaises(admin_services.AdminPanelError) as ctx2:
                    admin_services.review_admin_management_request(actor, req_id, "approved")
            self.assertEqual(ctx2.exception.status_code, 400)
            self.assertEqual(ctx2.exception.code, "invalid_target_role")

    def test_review_change_request_clears_stale_price_rejects_bad_phone_and_deleted_club(self) -> None:
        actor = self._actor()
        req_id = str(uuid.uuid4())
        club_id = str(uuid.uuid4())
        requester_id = str(uuid.uuid4())

        # Clearing price resets numeric columns to FALSE, NULL, NULL
        cur_price = _ScriptCursor(
            fetchone_seq=[
                (req_id, club_id, requester_id, "priceInfo", "تعرفه", "استعلام قیمت", {"has_price": False}, "pending", "باشگاه تست"),
                (club_id,),
                (str(uuid.uuid4()),),
            ]
        )
        with (
            mock.patch.object(admin_services.connection, "cursor", return_value=cur_price),
            mock.patch.object(admin_services.transaction, "atomic", side_effect=lambda: nullcontext()),
        ):
            admin_services.review_admin_change_request(actor, req_id, "approved")
        update_sqls = [sql for sql, _ in cur_price.executed if "UPDATE clubs" in sql]
        self.assertTrue(update_sqls)
        self.assertIn("has_price = FALSE", update_sqls[0])
        self.assertIn("price_min_toman = NULL", update_sqls[0])
        self.assertIn("price_max_toman = NULL", update_sqls[0])

        # Invalid phone rejected
        cur_phone = _ScriptCursor(
            fetchone_seq=[
                (req_id, club_id, requester_id, "phone", "شماره تماس", "invalid!", None, "pending", "باشگاه تست"),
            ]
        )
        with (
            mock.patch.object(admin_services.connection, "cursor", return_value=cur_phone),
            mock.patch.object(admin_services.transaction, "atomic", side_effect=lambda: nullcontext()),
        ):
            with self.assertRaises(admin_services.AdminPanelError) as ctx_p:
                admin_services.review_admin_change_request(actor, req_id, "approved")
        self.assertEqual(ctx_p.exception.status_code, 400)
        self.assertEqual(ctx_p.exception.code, "invalid_change_payload")

        # Soft-deleted club returns 404
        cur_del = _ScriptCursor(
            fetchone_seq=[
                (req_id, club_id, requester_id, "name", "نام باشگاه", "نام جدید معتبر", None, "pending", "باشگاه تست"),
                None,
            ]
        )
        with (
            mock.patch.object(admin_services.connection, "cursor", return_value=cur_del),
            mock.patch.object(admin_services.transaction, "atomic", side_effect=lambda: nullcontext()),
        ):
            with self.assertRaises(admin_services.AdminPanelError) as ctx_d:
                admin_services.review_admin_change_request(actor, req_id, "approved")
        self.assertEqual(ctx_d.exception.status_code, 404)
        self.assertEqual(ctx_d.exception.code, "club_not_found")

    def test_update_platform_settings_locks_row_rejects_bool_timeout_and_audits_diff(self) -> None:
        actor = self._actor()

        # Boolean timeout rejected
        cur_bool = _ScriptCursor(fetchone_seq=[("اطلاعیه", True, 30, False)])
        with (
            mock.patch.object(admin_services.connection, "cursor", return_value=cur_bool),
            mock.patch.object(admin_services.transaction, "atomic", side_effect=lambda: nullcontext()),
        ):
            with self.assertRaises(admin_services.AdminPanelError) as ctx_b:
                admin_services.update_platform_settings(actor, {"session_timeout_minutes": True})
        self.assertEqual(ctx_b.exception.status_code, 400)
        self.assertIn("FOR UPDATE", cur_bool.executed[0][0])

        # Successful partial PATCH writes previous/new audit diff and site_notice_changed
        cur_ok = _ScriptCursor(
            fetchone_seq=[
                ("قدیمی", True, 30, False),
                ("جدید", True, 45, False, None),
            ]
        )
        with (
            mock.patch.object(admin_services.connection, "cursor", return_value=cur_ok),
            mock.patch.object(admin_services.transaction, "atomic", side_effect=lambda: nullcontext()),
        ):
            res = admin_services.update_platform_settings(
                actor,
                {"site_notice": "جدید", "session_timeout_minutes": 45},
            )
        self.assertEqual(res["session_timeout_minutes"], 45)
        self.assertIn("FOR UPDATE", cur_ok.executed[0][0])
        audit_calls = [params for sql, params in cur_ok.executed if "INSERT INTO admin_activity_logs" in sql]
        self.assertEqual(len(audit_calls), 1)
        meta_json = audit_calls[0][5]
        self.assertIn('"previous"', meta_json)
        self.assertIn('"new"', meta_json)
        self.assertIn('"site_notice_changed": true', meta_json)


if __name__ == "__main__":
    unittest.main()
