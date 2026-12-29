"""Stdlib-only unit and security audit tests for Club Manager & Admin Panel APIs.

Runnable in Python 3.11 without Django/PostgreSQL installed.
"""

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
    """Register minimal idempotent Django stubs compatible with other stdlib tests."""
    django_mod = sys.modules.get("django")
    if django_mod is None:
        django_mod = types.ModuleType("django")
        sys.modules["django"] = django_mod

    db_mod = sys.modules.get("django.db")
    if db_mod is None:
        db_mod = types.ModuleType("django.db")
        sys.modules["django.db"] = db_mod
    if not hasattr(db_mod, "IntegrityError"):
        db_mod.IntegrityError = type("IntegrityError", (Exception,), {})
    if not hasattr(db_mod, "connection"):
        class _DummyCursor:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def execute(self, *args, **kwargs): pass
            def fetchone(self): return None
            def fetchall(self): return []
            rowcount = 0

        class _DummyConnection:
            def cursor(self): return _DummyCursor()

        db_mod.connection = _DummyConnection()
    if not hasattr(db_mod, "transaction"):
        db_mod.transaction = types.SimpleNamespace(atomic=lambda *a, **kw: nullcontext())
    if not hasattr(db_mod, "models"):
        models_mod = types.ModuleType("django.db.models")
        sys.modules["django.db.models"] = models_mod
        db_mod.models = models_mod
    models_mod = sys.modules["django.db.models"]
    if not hasattr(models_mod, "TextChoices"):
        class _TextChoicesMeta(type):
            def __new__(mcs, name, bases, namespace):
                cls = super().__new__(mcs, name, bases, namespace)
                members = []
                for k, v in namespace.items():
                    if k.isupper() and isinstance(v, tuple):
                        val = v[0]
                        setattr(cls, k, _StrChoice(val))
                        members.append(_StrChoice(val))
                cls._members = members
                return cls

        class _StrChoice(str):
            @property
            def value(self) -> str:
                return str(self)

        class _TextChoices(metaclass=_TextChoicesMeta):
            def __iter__(self):
                return iter(self._members)

        # Make iterating on class itself work too
        class _IterableChoicesMeta(_TextChoicesMeta):
            def __iter__(cls):
                return iter(getattr(cls, "_members", []))

        class TextChoices(metaclass=_IterableChoicesMeta):
            pass

        models_mod.TextChoices = TextChoices
    for attr in ("Model", "Manager", "QuerySet", "UUIDField", "CharField", "TextField", "BooleanField", "DateTimeField", "SmallIntegerField", "GenericIPAddressField", "ForeignKey"):
        if not hasattr(models_mod, attr):
            setattr(models_mod, attr, type(attr, (), {"__init__": lambda self, *a, **kw: None}))
    for attr in ("CASCADE", "RESTRICT", "SET_NULL"):
        if not hasattr(models_mod, attr):
            setattr(models_mod, attr, attr)

    utils_mod = sys.modules.get("django.utils")
    if utils_mod is None:
        utils_mod = types.ModuleType("django.utils")
        sys.modules["django.utils"] = utils_mod
    tz_mod = sys.modules.get("django.utils.timezone")
    if tz_mod is None:
        tz_mod = types.ModuleType("django.utils.timezone")
        sys.modules["django.utils.timezone"] = tz_mod
    if not hasattr(tz_mod, "now"):
        from datetime import datetime, timezone as dt_tz
        tz_mod.now = lambda: datetime(2026, 6, 1, 12, 0, tzinfo=dt_tz.utc)
    utils_mod.timezone = tz_mod

    conf_mod = sys.modules.get("django.conf")
    if conf_mod is None:
        conf_mod = types.ModuleType("django.conf")
        sys.modules["django.conf"] = conf_mod
    if not hasattr(conf_mod, "settings"):
        conf_mod.settings = types.SimpleNamespace(SECURE_PROXY_SSL_HEADER=None)

    auth_base = sys.modules.get("django.contrib.auth.base_user")
    if auth_base is None:
        auth_base = types.ModuleType("django.contrib.auth.base_user")
        sys.modules["django.contrib.auth.base_user"] = auth_base
    if not hasattr(auth_base, "AbstractBaseUser"):
        auth_base.AbstractBaseUser = type("AbstractBaseUser", (), {})
    if not hasattr(auth_base, "BaseUserManager"):
        class _GenericManager:
            def __class_getitem__(cls, item): return cls
        auth_base.BaseUserManager = _GenericManager

    # Stub apps.accounts.models lightly only if Django isn't importable
    if "apps.accounts.models" not in sys.modules:
        am = types.ModuleType("apps.accounts.models")

        class _Role(str):
            @property
            def value(self) -> str:
                return str(self)

        class UserRole:
            USER = _Role("user")
            MANAGER = _Role("manager")
            SUB_ADMIN = _Role("sub_admin")
            SUPER_ADMIN = _Role("super_admin")
            def __iter__(self):
                return iter([self.USER, self.MANAGER, self.SUB_ADMIN, self.SUPER_ADMIN])

        class _UserRoleMeta(type):
            def __iter__(cls):
                return iter([cls.USER, cls.MANAGER, cls.SUB_ADMIN, cls.SUPER_ADMIN])

        class UserRoleCls(metaclass=_UserRoleMeta):
            USER = _Role("user")
            MANAGER = _Role("manager")
            SUB_ADMIN = _Role("sub_admin")
            SUPER_ADMIN = _Role("super_admin")

        class _PermMeta(type):
            def __iter__(cls):
                return iter([
                    cls.USERS, cls.CLUBS, cls.SPORTS, cls.CHANGES, cls.REPORTS,
                    cls.ANNOUNCEMENTS, cls.ANALYTICS, cls.SETTINGS, cls.ACTIVITY_LOG, cls.ALL,
                ])

        class AdminPermissionKey(metaclass=_PermMeta):
            USERS = _Role("users")
            CLUBS = _Role("clubs")
            SPORTS = _Role("sports")
            CHANGES = _Role("changes")
            REPORTS = _Role("reports")
            ANNOUNCEMENTS = _Role("announcements")
            ANALYTICS = _Role("analytics")
            SETTINGS = _Role("settings")
            ACTIVITY_LOG = _Role("activity_log")
            ALL = _Role("all")

        class User:
            pass

        am.UserRole = UserRoleCls
        am.AdminPermissionKey = AdminPermissionKey
        am.User = User
        am.get_sub_admin_permissions = lambda uid: []
        am.has_sub_admin_permission = lambda uid, key: False
        sys.modules["apps.accounts.models"] = am


_ensure_django_stubs()

from apps.core import manager_services, admin_services  # noqa: E402


def _fake_club_row(club_id: str, *, slug: str = "arya-club", name: str = "آریا"):
    return (
        club_id, "legacy-1", slug, name,
        1, "بدنسازی", 1, "مشهد", 2, "سجاد",
        "بلوار سجاد", "مشهد، بلوار سجاد ۱۰", "نزدیک پارک", "کوتاه", "کامل",
        True, 1000000, 2000000, "۱ تا ۲ میلیون", "05137654321",
        "https://example.ir", "arya_club", "arya_tg", "published", "", False,
        120, 450, 25, None, None, None,
    )


class _ScriptCursor:
    def __init__(self, *, fetchone_seq=None, fetchall_seq=None, rowcount: int = 1):
        self.fetchone_seq = list(fetchone_seq or [])
        self.fetchall_seq = list(fetchall_seq or [])
        self.rowcount = rowcount
        self.executed: list[tuple[str, list]] = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql: str, params=None):
        self.executed.append((sql, list(params or [])))

    def fetchone(self):
        return self.fetchone_seq.pop(0) if self.fetchone_seq else None

    def fetchall(self):
        return self.fetchall_seq.pop(0) if self.fetchall_seq else []


class ManagerServicesTests(unittest.TestCase):
    def test_mismatched_club_id_raises_403_ownership_error(self) -> None:
        owned_id = str(uuid.uuid4())
        other_id = str(uuid.uuid4())
        cur = _ScriptCursor(fetchone_seq=[_fake_club_row(owned_id)])
        with mock.patch.object(manager_services.connection, "cursor", return_value=cur):
            with self.assertRaises(manager_services.ManagerFeatureError) as ctx:
                manager_services.get_managed_club_for_user(str(uuid.uuid4()), requested_club_id=other_id)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.code, "club_access_denied")

    def test_minor_update_blocks_approval_required_and_privileged_fields(self) -> None:
        for forbidden_field in ("name", "phone", "full_address", "status", "manager_user_id", "is_featured"):
            with self.assertRaises(manager_services.ManagerFeatureError) as ctx:
                manager_services.parse_minor_club_update({forbidden_field: "hack"})
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertEqual(ctx.exception.code, "field_requires_approval_or_forbidden")

    def test_minor_update_blocks_javascript_url(self) -> None:
        with self.assertRaises(manager_services.ManagerFeatureError) as ctx:
            manager_services.parse_minor_club_update({"website_url": "javascript:alert(1)"})
        self.assertEqual(ctx.exception.code, "invalid_url")

    def test_hours_update_rejects_invalid_range(self) -> None:
        club_id = str(uuid.uuid4())
        cur = _ScriptCursor(fetchone_seq=[_fake_club_row(club_id)])
        with mock.patch.object(manager_services.connection, "cursor", return_value=cur):
            with self.assertRaises(manager_services.ManagerFeatureError) as ctx:
                manager_services.update_managed_club_hours(
                    str(uuid.uuid4()),
                    {"hours": [{"day": "sat", "is_closed": False, "open_time": "22:00", "close_time": "08:00"}]},
                )
        self.assertEqual(ctx.exception.code, "invalid_time_range")

    def test_delete_last_image_returns_409(self) -> None:
        club_id = str(uuid.uuid4())
        img_id = str(uuid.uuid4())
        cur = _ScriptCursor(
            fetchone_seq=[_fake_club_row(club_id), (club_id,)],
            fetchall_seq=[[(img_id, True)]],
        )
        with (
            mock.patch.object(manager_services.connection, "cursor", return_value=cur),
            mock.patch.object(manager_services.transaction, "atomic", side_effect=lambda: nullcontext()),
        ):
            with self.assertRaises(manager_services.ManagerFeatureError) as ctx:
                manager_services.delete_managed_club_image(str(uuid.uuid4()), img_id)
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(ctx.exception.code, "last_image_protected")

    def test_change_request_rejects_invalid_field_and_duplicates(self) -> None:
        club_id = str(uuid.uuid4())
        cur = _ScriptCursor(fetchone_seq=[_fake_club_row(club_id)])
        with mock.patch.object(manager_services.connection, "cursor", return_value=cur):
            with self.assertRaises(manager_services.ManagerFeatureError) as ctx:
                manager_services.create_managed_club_change_request(
                    str(uuid.uuid4()),
                    {"field_key": "status", "new_value_text": "published"},
                )
        self.assertEqual(ctx.exception.code, "invalid_field_key")

        cur2 = _ScriptCursor(fetchone_seq=[_fake_club_row(club_id), (club_id,), (str(uuid.uuid4()),)])
        with (
            mock.patch.object(manager_services.connection, "cursor", return_value=cur2),
            mock.patch.object(manager_services.transaction, "atomic", side_effect=lambda: nullcontext()),
        ):
            with self.assertRaises(manager_services.ManagerFeatureError) as ctx2:
                manager_services.create_managed_club_change_request(
                    str(uuid.uuid4()),
                    {"field_key": "name", "new_value_text": "باشگاه جدید"},
                )
        self.assertEqual(ctx2.exception.status_code, 409)
        self.assertEqual(ctx2.exception.code, "duplicate_pending_change_request")

    def test_analytics_never_fabricates_empty_time_series(self) -> None:
        from datetime import datetime, timezone as dt_tz

        club_id = str(uuid.uuid4())
        cur = _ScriptCursor(fetchone_seq=[_fake_club_row(club_id)], fetchall_seq=[[]])
        with (
            mock.patch.object(manager_services.connection, "cursor", return_value=cur),
            mock.patch.object(manager_services.timezone, "now", return_value=datetime(2026, 6, 1, 12, 0, tzinfo=dt_tz.utc)),
        ):
            data = manager_services.get_managed_club_analytics(str(uuid.uuid4()), period="daily")
        self.assertFalse(data["has_time_series"])
        self.assertEqual(data["series"], [])
        self.assertEqual(data["totals"]["views_count"], 120)


class AdminServicesTests(unittest.TestCase):
    def _make_actor(self, role: str, *, uid: str | None = None):
        actor = types.SimpleNamespace(
            id=uid or str(uuid.uuid4()),
            role=role,
            first_name="مدیر",
            last_name="تست",
            mobile="09150000001",
            get_admin_permissions=lambda: [],
        )
        return actor

    def test_admin_cannot_suspend_self(self) -> None:
        uid = str(uuid.uuid4())
        actor = self._make_actor("super_admin", uid=uid)
        with self.assertRaises(admin_services.AdminPanelError) as ctx:
            admin_services.update_admin_user_status(actor, uid, False)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.code, "cannot_suspend_self")

    def test_sub_admin_cannot_suspend_super_admin_or_sub_admin(self) -> None:
        sub_actor = self._make_actor("sub_admin")
        target_id = str(uuid.uuid4())

        cur_super = _ScriptCursor(fetchone_seq=[(target_id, "سوپر", "ادمین", "super_admin", True)])
        with (
            mock.patch.object(admin_services.connection, "cursor", return_value=cur_super),
            mock.patch.object(admin_services.transaction, "atomic", side_effect=lambda: nullcontext()),
        ):
            with self.assertRaises(admin_services.AdminPanelError) as ctx1:
                admin_services.update_admin_user_status(sub_actor, target_id, False)
        self.assertEqual(ctx1.exception.status_code, 403)

        cur_sub = _ScriptCursor(fetchone_seq=[(target_id, "ساب", "ادمین", "sub_admin", True)])
        with (
            mock.patch.object(admin_services.connection, "cursor", return_value=cur_sub),
            mock.patch.object(admin_services.transaction, "atomic", side_effect=lambda: nullcontext()),
        ):
            with self.assertRaises(admin_services.AdminPanelError) as ctx2:
                admin_services.update_admin_user_status(sub_actor, target_id, False)
        self.assertEqual(ctx2.exception.status_code, 403)

    def test_only_super_admin_can_modify_sub_admin_permissions(self) -> None:
        sub_actor = self._make_actor("sub_admin")
        with self.assertRaises(admin_services.AdminPanelError) as ctx:
            admin_services.update_sub_admin_permissions(sub_actor, str(uuid.uuid4()), ["clubs"])
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.code, "super_admin_required")

    def test_sub_admin_permissions_reject_invalid_or_all_keys(self) -> None:
        super_actor = self._make_actor("super_admin")
        with self.assertRaises(admin_services.AdminPanelError) as ctx:
            admin_services.update_sub_admin_permissions(super_actor, str(uuid.uuid4()), ["all"])
        self.assertEqual(ctx.exception.code, "invalid_permission_key")

    def test_announcement_blocks_javascript_link(self) -> None:
        super_actor = self._make_actor("super_admin")
        with self.assertRaises(admin_services.AdminPanelError) as ctx:
            admin_services.create_admin_announcement(
                super_actor,
                {"title": "اطلاعیه تست", "message": "متن اطلاعیه رسمی سامانه", "target_link": "javascript:alert(1)"},
            )
        self.assertEqual(ctx.exception.code, "invalid_link")

    def test_review_change_request_rejects_malformed_price_payload(self) -> None:
        super_actor = self._make_actor("super_admin")
        req_id = str(uuid.uuid4())
        club_id = str(uuid.uuid4())
        requester_id = str(uuid.uuid4())

        for bad_payload in (
            {"has_price": True, "price_min_toman": None},
            {"has_price": True, "price_min_toman": "not-a-number"},
            {"has_price": True, "price_min_toman": 500000, "price_max_toman": 200000},
            {"has_price": True, "price_min_toman": -1000},
            {"has_price": True, "price_min_toman": True},
        ):
            cur = _ScriptCursor(
                fetchone_seq=[
                    (req_id, club_id, requester_id, "priceInfo", "تعرفه", "500000", bad_payload, "pending", "باشگاه تست")
                ]
            )
            with (
                mock.patch.object(admin_services.connection, "cursor", return_value=cur),
                mock.patch.object(admin_services.transaction, "atomic", side_effect=lambda: nullcontext()),
            ):
                with self.assertRaises(admin_services.AdminPanelError) as ctx:
                    admin_services.review_admin_change_request(
                        super_actor,
                        req_id,
                        "approved",
                        review_reason="",
                    )
            self.assertEqual(ctx.exception.status_code, 400, bad_payload)
            self.assertEqual(ctx.exception.code, "invalid_price_payload", bad_payload)


class ManagerAdminStaticSecurityTests(unittest.TestCase):
    def _code_without_module_docstring(self, path: Path) -> str:
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src)
        doc = ast.get_docstring(tree, clean=False)
        if doc and tree.body and isinstance(tree.body[0], ast.Expr):
            lines = src.splitlines()
            end_line = tree.body[0].end_lineno or 0
            return "\n".join(lines[end_line:])
        return src

    def test_no_select_star_in_manager_or_admin_services(self) -> None:
        for rel in ("apps/core/manager_services.py", "apps/core/admin_services.py"):
            code = self._code_without_module_docstring(BACKEND_DIR / rel)
            self.assertNotIn("SELECT *", code, rel)

    def test_manager_views_require_club_manager_and_image_upload_returns_501(self) -> None:
        src = (BACKEND_DIR / "apps" / "core" / "manager_views.py").read_text(encoding="utf-8")
        self.assertIn("IsClubManager", src)
        self.assertIn("HTTP_501_NOT_IMPLEMENTED", src)
        self.assertIn("storage_not_configured", src)
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("manager_"):
                dec = ast.dump(ast.Module(body=node.decorator_list, type_ignores=[]))
                self.assertIn("IsClubManager", dec, node.name)
                if any(m in dec for m in ("'POST'", "'PUT'", "'PATCH'", "'DELETE'")):
                    self.assertIn("csrf_enforced", dec, node.name)

    def test_admin_views_enforce_csrf_and_super_admin_for_sub_admins(self) -> None:
        src = (BACKEND_DIR / "apps" / "core" / "admin_views.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("admin_"):
                dec = ast.dump(ast.Module(body=node.decorator_list, type_ignores=[]))
                self.assertIn("permission_classes", dec, node.name)
                if node.name in {"admin_sub_admins_list_view", "admin_sub_admin_permissions_view"}:
                    self.assertIn("IsSuperAdmin", dec, node.name)
                if any(m in dec for m in ("'POST'", "'PUT'", "'PATCH'", "'DELETE'")):
                    self.assertIn("csrf_enforced", dec, node.name)

    def test_root_urls_mount_manager_and_panel_prefixes(self) -> None:
        src = (BACKEND_DIR / "config" / "urls.py").read_text(encoding="utf-8")
        self.assertIn('path("api/manager/", include("apps.core.manager_urls"))', src)
        self.assertIn('path("api/panel/", include("apps.core.admin_urls"))', src)


if __name__ == "__main__":
    unittest.main()
