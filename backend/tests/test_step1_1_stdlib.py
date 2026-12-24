"""Stdlib-only Step 1.1 verification tests runnable in Python 3.11 without Django/PostgreSQL."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from apps.accounts.scrypt_utils import (  # noqa: E402
    hash_node_scrypt,
    is_valid_node_scrypt_format,
    verify_node_scrypt,
)
from apps.core.validators import (  # noqa: E402
    evaluate_password_strength,
    normalize_digits,
    validate_email,
    validate_identifier,
    validate_iranian_mobile,
    validate_optional_url,
    validate_otp_code,
    validate_required_text,
)
from config.env_validation import ConfigValidationError, validate_env_config  # noqa: E402


class ScryptNodeCompatibilityTests(unittest.TestCase):
    def test_python_and_node_scrypt_match_bidirectionally(self) -> None:
        secret = "Sportlink@Mashhad#2026"
        py_hash = hash_node_scrypt(secret)
        self.assertTrue(is_valid_node_scrypt_format(py_hash))
        self.assertTrue(verify_node_scrypt(secret, py_hash))
        self.assertFalse(verify_node_scrypt("wrong-password", py_hash))

        # Cross-verify directly against Node.js `crypto.scryptSync` using exact `db/ids.ts` formula
        node_script = (
            "const crypto = require('node:crypto');"
            "const secret = process.argv[1];"
            "const pyHash = process.argv[2];"
            "const [, salt, expected] = pyHash.split('$');"
            "const pyCheck = crypto.scryptSync(secret, salt, 64).toString('hex') === expected;"
            "const nodeSalt = crypto.randomBytes(16).toString('hex');"
            "const nodeHash = 'scrypt$' + nodeSalt + '$' + crypto.scryptSync(secret, nodeSalt, 64).toString('hex');"
            "console.log(JSON.stringify({ pyCheck, nodeHash }));"
        )
        proc = subprocess.run(
            ["node", "-e", node_script, secret, py_hash],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        import json

        result = json.loads(proc.stdout.strip())
        self.assertTrue(result["pyCheck"])
        self.assertTrue(is_valid_node_scrypt_format(result["nodeHash"]))
        self.assertTrue(verify_node_scrypt(secret, result["nodeHash"]))
        self.assertFalse(verify_node_scrypt(secret + "!", result["nodeHash"]))


class EnvValidationTests(unittest.TestCase):
    def test_production_fails_safely_when_secret_or_pg_missing(self) -> None:
        # Missing DJANGO_DEBUG defaults to production (False) and fails safely
        with self.assertRaises(ConfigValidationError):
            validate_env_config({})

        with self.assertRaises(ConfigValidationError):
            validate_env_config(
                {
                    "DJANGO_DEBUG": "false",
                    "DJANGO_SECRET_KEY": "short-key",
                    "DJANGO_ALLOWED_HOSTS": "sportlink.ir",
                    "PGHOST": "localhost",
                    "PGDATABASE": "sportlink",
                    "PGUSER": "sportlink_app",
                    "PGPASSWORD": "strong-db-password",
                }
            )

        with self.assertRaises(ConfigValidationError):
            validate_env_config(
                {
                    "DJANGO_DEBUG": "false",
                    "DJANGO_SECRET_KEY": "x" * 40,
                    "DJANGO_ALLOWED_HOSTS": "sportlink.ir",
                    "PGHOST": "localhost",
                    "PGDATABASE": "sportlink",
                    "PGUSER": "sportlink_app",
                    "PGPASSWORD": "",
                }
            )

        with self.assertRaises(ConfigValidationError):
            validate_env_config(
                {
                    "DJANGO_DEBUG": "false",
                    "DJANGO_SECRET_KEY": "x" * 40,
                    "DJANGO_ALLOWED_HOSTS": "*",
                    "PGHOST": "localhost",
                    "PGDATABASE": "sportlink",
                    "PGUSER": "sportlink_app",
                    "PGPASSWORD": "strong-db-password",
                }
            )

    def test_production_accepts_complete_secure_config(self) -> None:
        cfg = validate_env_config(
            {
                "DJANGO_DEBUG": "false",
                "DJANGO_SECRET_KEY": "a" * 48,
                "DJANGO_ALLOWED_HOSTS": "sportlink.ir,www.sportlink.ir",
                "PGHOST": "pg.internal",
                "PGPORT": "5432",
                "PGDATABASE": "sportlink",
                "PGUSER": "sportlink_app",
                "PGPASSWORD": "strong-db-password",
                "PGSSL": "true",
                "APP_TIMEZONE": "Asia/Tehran",
                "CACHE_BACKEND": "redis",
                "CACHE_URL": "redis://redis.internal:6379/1",
            }
        )
        self.assertFalse(cfg.debug)
        self.assertTrue(cfg.pg_ssl)
        self.assertFalse(cfg.trust_proxy_ssl)
        self.assertEqual(cfg.allowed_hosts, ("sportlink.ir", "www.sportlink.ir"))
        self.assertEqual(cfg.timezone, "Asia/Tehran")

    def test_debug_mode_generates_in_memory_secret(self) -> None:
        cfg = validate_env_config({"DJANGO_DEBUG": "true"})
        self.assertTrue(cfg.debug)
        self.assertGreaterEqual(len(cfg.secret_key), 32)
        self.assertEqual(cfg.timezone, "Asia/Tehran")


class ValidatorParityTests(unittest.TestCase):
    def test_digit_normalization_and_mobile(self) -> None:
        self.assertEqual(normalize_digits("۰۹۱۲۳۴۵۶۷۸۹"), "09123456789")
        res = validate_iranian_mobile("۰۹۱۵-۱۲۳-۴۵۶۷")
        self.assertTrue(res.valid)
        self.assertEqual(res.normalized, "09151234567")

        bad = validate_iranian_mobile("08151234567")
        self.assertFalse(bad.valid)

    def test_email_and_identifier(self) -> None:
        id_mobile = validate_identifier("۰۹۳۵۱۱۱۲۲۳۳")
        self.assertTrue(id_mobile.valid)
        self.assertEqual(id_mobile.identifier_type, "mobile")

        id_email = validate_identifier("User@Example.com ")
        self.assertTrue(id_email.valid)
        self.assertEqual(id_email.identifier_type, "email")
        self.assertEqual(id_email.normalized, "user@example.com")

        opt_empty = validate_email("", required=False)
        self.assertTrue(opt_empty.valid)

    def test_password_strength_matches_frontend_policy(self) -> None:
        self.assertFalse(evaluate_password_strength("1234567").valid)
        self.assertFalse(evaluate_password_strength("12345678").valid)
        self.assertFalse(evaluate_password_strength("sportlink").valid)
        self.assertFalse(evaluate_password_strength("aaaaaaaa").valid)
        # Allows non-symbol, lowercase-only passphrases >= 8 chars if not common
        fair = evaluate_password_strength("sportgym")
        self.assertTrue(fair.valid)
        self.assertEqual(fair.level, "fair")
        good = evaluate_password_strength("mashhadgym")
        self.assertTrue(good.valid)
        self.assertEqual(good.level, "good")
        strong = evaluate_password_strength("باشگاه_مشهد_1405")
        self.assertTrue(strong.valid)
        self.assertEqual(strong.level, "strong")

    def test_otp_required_text_and_url(self) -> None:
        self.assertEqual(validate_otp_code("۱۲۳۴۵۶").normalized, "123456")
        self.assertFalse(validate_otp_code("12345").valid)
        self.assertTrue(validate_required_text("علی", "نام", min_len=2).valid)
        self.assertFalse(validate_optional_url("javascript:alert(1)").valid)
        self.assertTrue(validate_optional_url("https://sportlink.ir").valid)


class SchemaAndNoMigrationGuardTests(unittest.TestCase):
    def test_all_models_are_unmanaged_and_user_disables_last_login(self) -> None:
        model_files = [
            BACKEND_DIR / "apps" / "core" / "models.py",
            BACKEND_DIR / "apps" / "accounts" / "models.py",
        ]
        found_models = 0
        for path in model_files:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    base_names = {
                        b.id if isinstance(b, ast.Name) else getattr(b, "attr", "")
                        for b in node.bases
                    }
                    if base_names & {"Model", "AbstractBaseUser"}:
                        found_models += 1
                        meta = next(
                            (
                                item
                                for item in node.body
                                if isinstance(item, ast.ClassDef) and item.name == "Meta"
                            ),
                            None,
                        )
                        self.assertIsNotNone(meta, f"{node.name} missing Meta class")
                        managed_val = None
                        db_table_val = None
                        for stmt in meta.body:
                            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                                target = stmt.targets[0]
                                if isinstance(target, ast.Name) and isinstance(stmt.value, ast.Constant):
                                    if target.id == "managed":
                                        managed_val = stmt.value.value
                                    elif target.id == "db_table":
                                        db_table_val = stmt.value.value
                        self.assertIs(managed_val, False, f"{node.name}.Meta.managed must be False")
                        self.assertTrue(db_table_val, f"{node.name}.Meta.db_table must be set")

                        if node.name == "User":
                            last_login_val = "UNSET"
                            for stmt in node.body:
                                if (
                                    isinstance(stmt, ast.Assign)
                                    and len(stmt.targets) == 1
                                    and isinstance(stmt.targets[0], ast.Name)
                                    and stmt.targets[0].id == "last_login"
                                    and isinstance(stmt.value, ast.Constant)
                                ):
                                    last_login_val = stmt.value.value
                            self.assertIsNone(last_login_val, "User.last_login must be None")

        self.assertEqual(found_models, 8)

    def test_manage_py_blocks_migrate_and_makemigrations(self) -> None:
        for args in (["migrate"], ["makemigrations"], ["squashmigrations"], ["--verbosity", "1", "migrate"]):
            proc = subprocess.run(
                [sys.executable, str(BACKEND_DIR / "manage.py"), *args],
                cwd=str(BACKEND_DIR),
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("Blocked", proc.stderr)

    def test_settings_disables_all_migration_modules_and_uses_safe_csrf(self) -> None:
        settings_src = (BACKEND_DIR / "config" / "settings.py").read_text(encoding="utf-8")
        self.assertIn('AUTH_USER_MODEL = "accounts.User"', settings_src)
        self.assertIn('SESSION_ENGINE = "apps.accounts.session_store"', settings_src)
        self.assertIn("SESSION_COOKIE_HTTPONLY = True", settings_src)
        self.assertIn("CSRF_USE_SESSIONS = False", settings_src)
        self.assertIn("apps.accounts.apps.AccountsConfig", settings_src)
        self.assertNotIn("django.contrib.messages", settings_src)
        self.assertIn("if not DEBUG and ENV_CONFIG.trust_proxy_ssl:", settings_src)
        for app_key in ("admin", "auth", "contenttypes", "sessions", "core", "accounts"):
            self.assertRegex(settings_src, rf'"{app_key}"\s*:\s*None')

        apps_src = (BACKEND_DIR / "apps" / "accounts" / "apps.py").read_text(encoding="utf-8")
        self.assertIn("user_logged_in.disconnect(update_last_login)", apps_src)

    def test_mapped_tables_exist_in_sql_migrations(self) -> None:
        sql_002 = (PROJECT_ROOT / "db" / "migrations" / "002_core_geography_files_auth.up.sql").read_text(
            encoding="utf-8"
        )
        sql_004 = (
            PROJECT_ROOT / "db" / "migrations" / "004_personalization_workflows_governance.up.sql"
        ).read_text(encoding="utf-8")
        combined_sql = sql_002 + "\n" + sql_004
        for table in (
            "cities",
            "neighborhoods",
            "club_types",
            "stored_files",
            "users",
            "sub_admin_permissions",
            "user_sessions",
            "otp_verifications",
            "platform_settings",
        ):
            self.assertRegex(combined_sql, rf"CREATE TABLE {re.escape(table)}\s*\(")


if __name__ == "__main__":
    unittest.main()
