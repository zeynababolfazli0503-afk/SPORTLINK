"""Stdlib-only regression tests for defects fixed during the SPORTLINK full-stack audit."""

from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config.env_validation import ConfigValidationError, validate_env_config  # noqa: E402


class AuditRegressionTests(unittest.TestCase):
    def test_otp_login_verifies_outside_outer_atomic_block(self) -> None:
        views_path = BACKEND_DIR / "apps" / "accounts" / "views.py"
        tree = ast.parse(views_path.read_text(encoding="utf-8"))
        fn = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "otp_login_view"
        )

        # Ensure verify_otp_and_issue_token is NOT nested inside any `with transaction.atomic():`
        def contains_call(node: ast.AST, target_name: str) -> bool:
            return any(
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Name)
                and child.func.id == target_name
                for child in ast.walk(node)
            )

        self.assertTrue(contains_call(fn, "verify_otp_and_issue_token"))
        self.assertTrue(contains_call(fn, "consume_verified_otp_token"))

        for node in ast.walk(fn):
            if isinstance(node, ast.With):
                is_atomic = any(
                    isinstance(item.context_expr, ast.Call)
                    and isinstance(item.context_expr.func, ast.Attribute)
                    and item.context_expr.func.attr == "atomic"
                    for item in node.items
                )
                if is_atomic:
                    for stmt in node.body:
                        self.assertFalse(
                            contains_call(stmt, "verify_otp_and_issue_token"),
                            "verify_otp_and_issue_token must run outside transaction.atomic() "
                            "so failed OTP attempt_count increments commit immediately.",
                        )

    def test_env_validation_rejects_django_insecure_prefix_in_production(self) -> None:
        base_env = {
            "DJANGO_DEBUG": "false",
            "DJANGO_ALLOWED_HOSTS": "sportlink.ir",
            "PGHOST": "pg.internal",
            "PGDATABASE": "sportlink",
            "PGUSER": "sportlink_app",
            "PGPASSWORD": "strong-db-password",
            "APP_TIMEZONE": "Asia/Tehran",
            "CACHE_BACKEND": "redis",
            "CACHE_URL": "redis://redis.internal:6379/1",
        }
        with self.assertRaises(ConfigValidationError):
            validate_env_config(
                {
                    **base_env,
                    "DJANGO_SECRET_KEY": "django-insecure-1234567890abcdefghijklmnopqrstuvwxyz",
                }
            )
        cfg = validate_env_config(
            {
                **base_env,
                "DJANGO_SECRET_KEY": "s" * 48,
            }
        )
        self.assertEqual(cfg.secret_key, "s" * 48)

    def test_csrf_trusted_origins_normalizes_leading_dot_wildcards(self) -> None:
        settings_path = BACKEND_DIR / "config" / "settings.py"
        src = settings_path.read_text(encoding="utf-8")
        tree = ast.parse(src)
        fn_node = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "build_csrf_trusted_origins"
        )
        ns: dict[str, object] = {}
        exec(compile(ast.Module(body=[fn_node], type_ignores=[]), str(settings_path), "exec"), ns)
        build_origins = ns["build_csrf_trusted_origins"]

        origins = build_origins(False, [".sportlink.ir", "app.sportlink.ir", "localhost", "*"])
        self.assertEqual(origins, ["https://*.sportlink.ir", "https://app.sportlink.ir"])
        self.assertIn('SECURE_HSTS_SECONDS = 31536000', src)
        self.assertIn('SECURE_CONTENT_TYPE_NOSNIFF = True', src)
        self.assertIn('X_FRAME_OPTIONS = "DENY"', src)

    def test_exception_handler_returns_safe_json_500_for_unhandled_errors(self) -> None:
        exc_src = (BACKEND_DIR / "config" / "exceptions.py").read_text(encoding="utf-8")
        self.assertIn("logger.exception(", exc_src)
        self.assertIn("status.HTTP_500_INTERNAL_SERVER_ERROR", exc_src)
        self.assertNotIn("traceback", exc_src)

    def test_admin_catalog_sports_uses_category_param(self) -> None:
        js_src = (PROJECT_ROOT / "admin" / "js" / "views" / "catalog-sports.js").read_text(
            encoding="utf-8"
        )
        self.assertIn("AdminApi.listSports({ q: sportSearch, category: sportFilterCat })", js_src)
        self.assertNotIn("listSports({ q: sportSearch, category_id:", js_src)

    def test_sports_directory_uses_async_favorite_toggle(self) -> None:
        js_src = (PROJECT_ROOT / "js" / "pages" / "sports.js").read_text(encoding="utf-8")
        self.assertIn("toggleSportFavoriteAsync(", js_src)
        self.assertNotIn("toggleSportFavorite(", js_src)


if __name__ == "__main__":
    unittest.main()
