"""Stdlib regression tests for production infrastructure & readiness hardening.

Covers:
1. Vite config uses ``loadEnv`` and reads ``VITE_API_PROXY_TARGET`` / ``DISABLE_HMR``.
2. ``deploy/DEPLOY_VPS.md`` uses real backend env var names (no stale names).
3. ``deploy/nginx-sportlink.conf.example`` MPA routing, 404 handling, and repeated
   security headers inside ``location /assets/``.
4. ``deploy/sportlink-gunicorn.service.example`` uses ``Type=simple``.
5. ``bootstrap_super_admin`` management command safety invariants.
6. ``config.logging_config`` redacts credentials, OTPs, tokens, cookies, emails,
   and Iranian mobile numbers, and is wired into ``config/settings.py``.
7. ``deploy/backup-postgres.sh.example`` and
   ``deploy/cleanup-expired-sessions.sh.example`` exist, use safe shell defaults,
   and pass ``bash -n`` syntax validation.
"""

from __future__ import annotations

import ast
import logging
import re
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config.logging_config import (  # noqa: E402
    REDACTED,
    REDACTED_EMAIL,
    REDACTED_MOBILE,
    RedactingFormatter,
    SensitiveDataFilter,
    build_logging_config,
    redact_text,
)


class LoggingConfigTests(unittest.TestCase):
    def test_redact_text_scrubs_secrets_and_pii(self) -> None:
        raw = (
            'password="MyStrongSecret!99" otp=482910 code: 912345 '
            "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig "
            "sportlink_sessionid=abc123def456 csrftoken=csrf9988 "
            "sms_api_key=live_key_xyz mobile=09123456789 "
            "contact admin@sportlink.ir or +98 915 111 2233"
        )
        cleaned = redact_text(raw)
        for forbidden in (
            "MyStrongSecret!99",
            "482910",
            "912345",
            "eyJhbGciOiJIUzI1NiJ9.payload.sig",
            "abc123def456",
            "csrf9988",
            "live_key_xyz",
            "09123456789",
            "admin@sportlink.ir",
            "915 111 2233",
        ):
            self.assertNotIn(forbidden, cleaned, f"Leaked sensitive value: {forbidden}")

        self.assertIn(REDACTED, cleaned)
        self.assertIn(REDACTED_MOBILE, cleaned)
        self.assertIn(REDACTED_EMAIL, cleaned)

    def test_filter_scrubs_dict_and_tuple_args(self) -> None:
        log_filter = SensitiveDataFilter()
        record_dict = logging.LogRecord(
            name="sportlink.auth",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="login payload=%(password)s user=%(mobile)s",
            args={"password": "TopSecretPassword", "mobile": "09351234567", "status": "ok"},
            exc_info=None,
        )
        self.assertTrue(log_filter.filter(record_dict))
        msg_dict = record_dict.getMessage()
        self.assertNotIn("TopSecretPassword", msg_dict)
        self.assertNotIn("09351234567", msg_dict)
        self.assertIn(REDACTED, msg_dict)

        record_tuple = logging.LogRecord(
            name="sportlink.otp",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="sent otp=%s to %s",
            args=("654321", "09120001122"),
            exc_info=None,
        )
        self.assertTrue(log_filter.filter(record_tuple))
        msg_tuple = record_tuple.getMessage()
        self.assertNotIn("654321", msg_tuple)
        self.assertNotIn("09120001122", msg_tuple)
        self.assertIn(REDACTED_MOBILE, msg_tuple)

    def test_formatter_redacts_exception_tracebacks(self) -> None:
        formatter = RedactingFormatter("%(levelname)s %(message)s")
        try:
            raise RuntimeError("SMS failed with api_key=sk_live_secret mobile=09129998877")
        except RuntimeError:
            exc_info = sys.exc_info()

        record = logging.LogRecord(
            name="sportlink.sms",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="dispatch failed",
            args=(),
            exc_info=exc_info,
        )
        rendered = formatter.format(record)
        self.assertNotIn("sk_live_secret", rendered)
        self.assertNotIn("09129998877", rendered)
        self.assertIn(REDACTED, rendered)
        self.assertNotIn("09129998877", rendered)

    def test_build_logging_config_uses_console_only_and_hides_db_sql(self) -> None:
        prod_cfg = build_logging_config(debug=False)
        dev_cfg = build_logging_config(debug=True)

        self.assertEqual(prod_cfg["version"], 1)
        self.assertFalse(prod_cfg["disable_existing_loggers"])
        self.assertIn("sensitive_data", prod_cfg["filters"])
        self.assertEqual(prod_cfg["handlers"]["console"]["class"], "logging.StreamHandler")
        self.assertEqual(prod_cfg["handlers"]["console"]["filters"], ["sensitive_data"])
        self.assertEqual(prod_cfg["loggers"]["sportlink"]["level"], "INFO")
        self.assertEqual(prod_cfg["loggers"]["django.request"]["level"], "WARNING")
        self.assertEqual(prod_cfg["loggers"]["django.security"]["level"], "WARNING")
        self.assertEqual(prod_cfg["loggers"]["django.db.backends"]["level"], "WARNING")
        self.assertEqual(dev_cfg["loggers"]["sportlink"]["level"], "DEBUG")

        # Ensure no unrotated FileHandler exists in prod config
        for handler_cfg in prod_cfg["handlers"].values():
            self.assertNotIn("FileHandler", str(handler_cfg.get("class", "")))

    def test_settings_wires_logging_config(self) -> None:
        settings_src = (BACKEND_DIR / "config" / "settings.py").read_text(encoding="utf-8")
        tree = ast.parse(settings_src)
        imports_ok = any(
            isinstance(node, ast.ImportFrom)
            and node.module == "config.logging_config"
            and any(alias.name == "build_logging_config" for alias in node.names)
            for node in ast.walk(tree)
        )
        self.assertTrue(imports_ok)
        self.assertIn("LOGGING = build_logging_config(debug=DEBUG)", settings_src)


class BootstrapSuperAdminTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cmd_path = (
            BACKEND_DIR / "apps" / "accounts" / "management" / "commands" / "bootstrap_super_admin.py"
        )
        self.source = self.cmd_path.read_text(encoding="utf-8")
        self.tree = ast.parse(self.source)

    def test_package_markers_exist(self) -> None:
        self.assertTrue((BACKEND_DIR / "apps" / "accounts" / "management" / "__init__.py").is_file())
        self.assertTrue(
            (BACKEND_DIR / "apps" / "accounts" / "management" / "commands" / "__init__.py").is_file()
        )

    def test_no_cli_password_flag(self) -> None:
        self.assertNotIn('"--password"', self.source)
        self.assertNotIn("'--password'", self.source)
        self.assertIn('"--password-stdin"', self.source)
        self.assertIn("getpass.getpass", self.source)

    def test_enforces_lock_existing_check_and_sanitized_audit(self) -> None:
        self.assertIn("transaction.atomic()", self.source)
        self.assertIn("pg_advisory_xact_lock", self.source)
        self.assertIn("role=UserRole.SUPER_ADMIN", self.source)
        self.assertIn("User.objects.create_superuser", self.source)
        self.assertIn("log_admin_activity(", self.source)
        self.assertIn("evaluate_password_strength(", self.source)

        # Ensure audit metadata dict passed to log_admin_activity never contains secret/PII keys.
        audit_calls = [
            node
            for node in ast.walk(self.tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "log_admin_activity"
        ]
        self.assertEqual(len(audit_calls), 1)
        metadata_kw = next((kw for kw in audit_calls[0].keywords if kw.arg == "metadata"), None)
        self.assertIsNotNone(metadata_kw)
        assert metadata_kw is not None and isinstance(metadata_kw.value, ast.Dict)
        keys = {
            k.value for k in metadata_kw.value.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)
        }
        for forbidden_key in ("password", "mobile", "email", "token"):
            self.assertNotIn(forbidden_key, keys)


class DeployTemplatesAndViteTests(unittest.TestCase):
    def test_vite_config_uses_load_env_and_disable_hmr(self) -> None:
        src = (REPO_ROOT / "vite.config.ts").read_text(encoding="utf-8")
        self.assertIn("loadEnv", src)
        self.assertIn("fileEnv.VITE_API_PROXY_TARGET", src)
        self.assertIn("fileEnv.DISABLE_HMR", src)
        self.assertIn("hmr: !disableHmr", src)
        self.assertIn("watch: disableHmr ? null : {}", src)

    def test_deploy_vps_doc_matches_real_env_names(self) -> None:
        doc = (REPO_ROOT / "deploy" / "DEPLOY_VPS.md").read_text(encoding="utf-8")
        self.assertIn("DJANGO_TRUST_PROXY_SSL", doc)
        self.assertIn("CACHE_BACKEND=redis", doc)
        self.assertIn("CACHE_URL=", doc)
        self.assertIn("REQUIRE_SHARED_CACHE=true", doc)
        self.assertIn("OTP_DELIVERY_MODE=sms", doc)
        self.assertIn("bootstrap_super_admin", doc)
        self.assertIn("backup-postgres.sh.example", doc)
        self.assertIn("cleanup-expired-sessions.sh.example", doc)
        self.assertIn("Type=simple", doc)
        # Ensure stale/incorrect env var names are gone
        self.assertIsNone(re.search(r"(?<!DJANGO_)TRUST_PROXY_SSL\s*=", doc))
        self.assertNotIn("REDIS_URL=", doc)

    def test_nginx_template_routing_404_and_security_headers(self) -> None:
        conf = (REPO_ROOT / "deploy" / "nginx-sportlink.conf.example").read_text(encoding="utf-8")
        self.assertIn("error_page 404 /pages/404.html;", conf)
        self.assertIn("location = /pages/404.html", conf)
        self.assertIn("try_files $uri /pages$uri.html =404;", conf)
        self.assertIn("proxy_set_header X-Forwarded-Proto $scheme;", conf)
        self.assertIn("DJANGO_TRUST_PROXY_SSL", conf)

        assets_match = re.search(r"location\s+/assets/\s*\{([^}]*)\}", conf, re.DOTALL)
        self.assertIsNotNone(assets_match)
        assert assets_match is not None
        assets_block = assets_match.group(1)
        for header in (
            'add_header Cache-Control "public, immutable" always;',
            'add_header X-Content-Type-Options "nosniff" always;',
            'add_header X-Frame-Options "DENY" always;',
            'add_header Referrer-Policy "strict-origin-when-cross-origin" always;',
        ):
            self.assertIn(header, assets_block)

    def test_gunicorn_service_uses_type_simple(self) -> None:
        unit = (REPO_ROOT / "deploy" / "sportlink-gunicorn.service.example").read_text(encoding="utf-8")
        self.assertIn("Type=simple", unit)
        self.assertIsNone(re.search(r"^\s*Type=notify\b", unit, re.MULTILINE))
        self.assertIn("--graceful-timeout 30", unit)
        self.assertIn("--capture-output", unit)

    def test_shell_example_scripts_safety_and_syntax(self) -> None:
        backup_script = REPO_ROOT / "deploy" / "backup-postgres.sh.example"
        cleanup_script = REPO_ROOT / "deploy" / "cleanup-expired-sessions.sh.example"
        self.assertTrue(backup_script.is_file())
        self.assertTrue(cleanup_script.is_file())

        backup_src = backup_script.read_text(encoding="utf-8")
        cleanup_src = cleanup_script.read_text(encoding="utf-8")

        self.assertIn("set -euo pipefail", backup_src)
        self.assertIn("umask 077", backup_src)
        self.assertIn("pg_dump", backup_src)
        self.assertIn("--format=custom", backup_src)
        self.assertIn("sha256sum", backup_src)
        self.assertIn("RETENTION_DAYS", backup_src)
        self.assertNotIn("echo \"$PGPASSWORD\"", backup_src)

        self.assertIn("set -euo pipefail", cleanup_src)
        self.assertIn("umask 077", cleanup_src)
        self.assertIn("SessionStore.clear_expired()", cleanup_src)

        res = subprocess.run(
            ["bash", "-n", str(backup_script), str(cleanup_script)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, f"bash -n failed: {res.stderr}")


if __name__ == "__main__":
    unittest.main()
