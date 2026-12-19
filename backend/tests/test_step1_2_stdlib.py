"""Stdlib-only Step 1.2 verification tests runnable in Python 3.11 without Django/PostgreSQL."""

from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone as dt_timezone
import sys
import unittest
import uuid
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from apps.accounts.otp_tokens import (  # noqa: E402
    OtpError,
    create_otp_proof_token,
    generate_otp_code,
    hash_otp_code,
    verify_otp_hash,
    verify_otp_proof_token,
)


class OtpTokensTests(unittest.TestCase):
    def test_generate_otp_code_is_6_digits(self) -> None:
        for _ in range(50):
            code = generate_otp_code()
            self.assertEqual(len(code), 6)
            self.assertTrue(code.isdigit())
            self.assertGreaterEqual(int(code), 100000)

    def test_otp_hash_binds_mobile_and_purpose(self) -> None:
        encoded = hash_otp_code(mobile="09151234567", purpose="register", code="482910")
        self.assertTrue(
            verify_otp_hash(
                mobile="09151234567",
                purpose="register",
                code="482910",
                encoded_hash=encoded,
            )
        )
        # Wrong code
        self.assertFalse(
            verify_otp_hash(
                mobile="09151234567",
                purpose="register",
                code="000000",
                encoded_hash=encoded,
            )
        )
        # Cross-mobile replay rejected
        self.assertFalse(
            verify_otp_hash(
                mobile="09159998877",
                purpose="register",
                code="482910",
                encoded_hash=encoded,
            )
        )
        # Cross-purpose replay rejected
        self.assertFalse(
            verify_otp_hash(
                mobile="09151234567",
                purpose="reset_password",
                code="482910",
                encoded_hash=encoded,
            )
        )

    def test_otp_proof_token_roundtrip_and_security_guards(self) -> None:
        secret = "unit-test-secret-key-at-least-32-chars-long"
        otp_id = str(uuid.uuid4())
        now = datetime(2026, 6, 1, 12, 0, tzinfo=dt_timezone.utc)

        token = create_otp_proof_token(
            otp_id=otp_id,
            mobile="09151234567",
            purpose="register",
            secret_key=secret,
            now=now,
            ttl_seconds=600,
        )

        parsed_id = verify_otp_proof_token(
            token,
            expected_mobile="09151234567",
            expected_purpose="register",
            secret_key=secret,
            now=now + timedelta(seconds=100),
        )
        self.assertEqual(parsed_id, otp_id)

        # Tampered signature rejected
        payload_b64, sig_b64 = token.split(".")
        tampered = f"{payload_b64}.{'A' if sig_b64[0] != 'A' else 'B'}{sig_b64[1:]}"
        with self.assertRaises(OtpError):
            verify_otp_proof_token(
                tampered,
                expected_mobile="09151234567",
                expected_purpose="register",
                secret_key=secret,
                now=now,
            )

        # Expired token rejected
        with self.assertRaises(OtpError) as ctx_exp:
            verify_otp_proof_token(
                token,
                expected_mobile="09151234567",
                expected_purpose="register",
                secret_key=secret,
                now=now + timedelta(seconds=601),
            )
        self.assertEqual(ctx_exp.exception.code, "otp_token_expired")

        # Mobile mismatch rejected
        with self.assertRaises(OtpError) as ctx_mob:
            verify_otp_proof_token(
                token,
                expected_mobile="09150000000",
                expected_purpose="register",
                secret_key=secret,
                now=now,
            )
        self.assertEqual(ctx_mob.exception.code, "otp_token_mismatch")

        # Purpose mismatch rejected
        with self.assertRaises(OtpError) as ctx_pur:
            verify_otp_proof_token(
                token,
                expected_mobile="09151234567",
                expected_purpose="reset_password",
                secret_key=secret,
                now=now,
            )
        self.assertEqual(ctx_pur.exception.code, "otp_token_mismatch")


class Step12ScopeAndSecurityAuditTests(unittest.TestCase):
    def test_step1_2_urls_stay_strictly_within_auth_scope(self) -> None:
        root_urls = (BACKEND_DIR / "config" / "urls.py").read_text(encoding="utf-8")
        self.assertIn('path("api/health/"', root_urls)
        self.assertIn('path("api/auth/", include("apps.accounts.urls"))', root_urls)
        self.assertIn('path("api/catalog/clubs/"', root_urls)
        self.assertNotIn('path("api/clubs/"', root_urls)
        for out_of_scope in ("sports", "favorites", "admin", "profile"):
            self.assertNotIn(f"api/{out_of_scope}", root_urls)

        auth_urls_src = (BACKEND_DIR / "apps" / "accounts" / "urls.py").read_text(encoding="utf-8")
        tree = ast.parse(auth_urls_src)
        routes: list[str] = []
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "path"
                and node.args
                and isinstance(node.args[0], ast.Constant)
            ):
                routes.append(str(node.args[0].value))

        self.assertEqual(
            set(routes),
            {
                "csrf/",
                "session/",
                "me/",
                "register/",
                "login/",
                "logout/",
                "otp/request/",
                "otp/verify/",
                "otp/login/",
                "password/change/",
                "password/reset/",
            },
        )

    def test_views_enforce_csrf_cookies_and_never_leak_otp_in_response(self) -> None:
        views_src = (BACKEND_DIR / "apps" / "accounts" / "views.py").read_text(encoding="utf-8")
        self.assertIn("@ensure_csrf_cookie", views_src)
        self.assertNotIn('"code": outcome', views_src)
        self.assertNotIn("password_hash", views_src)

    def test_password_change_and_reset_revoke_prior_sessions(self) -> None:
        services_src = (BACKEND_DIR / "apps" / "accounts" / "services.py").read_text(encoding="utf-8")
        self.assertIn("UPDATE user_sessions", services_src)
        self.assertGreaterEqual(services_src.count("revoke_user_sessions("), 2)


if __name__ == "__main__":
    unittest.main()
