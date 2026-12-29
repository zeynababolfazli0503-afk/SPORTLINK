"""Stdlib-only tests for privacy-safe auth rate limiting (runnable without Django/PostgreSQL)."""

from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from apps.accounts.rate_limit import (  # noqa: E402
    AUTH_RATE_LIMITS,
    RateLimitRule,
    build_hashed_rate_key,
    check_rate_limit,
    clear_auth_subject_limit,
    enforce_auth_rate_limit,
)


class InMemoryCache:
    def __init__(self) -> None:
        self.data: dict[str, object] = {}

    def get(self, key: str, default: object = None) -> object:
        return self.data.get(key, default)

    def set(self, key: str, value: object, timeout: int | None = None) -> None:
        self.data[key] = value

    def delete(self, key: str) -> None:
        self.data.pop(key, None)


class RateLimitTests(unittest.TestCase):
    def test_hashed_key_never_contains_raw_subject(self) -> None:
        key = build_hashed_rate_key("login_id", "09151234567")
        self.assertNotIn("09151234567", key)
        self.assertTrue(key.startswith("sportlink:rl:login_id:"))
        # Case/whitespace normalization produces identical key
        self.assertEqual(
            build_hashed_rate_key("login_id", "  User@Example.IR "),
            build_hashed_rate_key("login_id", "user@example.ir"),
        )

    def test_fixed_window_blocks_after_limit_and_resets_after_expiry(self) -> None:
        cache = InMemoryCache()
        rule = RateLimitRule(scope="test_login", limit=3, window_seconds=60)

        for expected_remaining in (2, 1, 0):
            decision = check_rate_limit(cache_backend=cache, rule=rule, subject="s1", now=1000.0)
            self.assertTrue(decision.allowed)
            self.assertEqual(decision.remaining, expected_remaining)

        blocked = check_rate_limit(cache_backend=cache, rule=rule, subject="s1", now=1010.0)
        self.assertFalse(blocked.allowed)
        self.assertEqual(blocked.remaining, 0)
        self.assertEqual(blocked.retry_after_seconds, 50)

        # Window resets cleanly after expiry
        after_expiry = check_rate_limit(cache_backend=cache, rule=rule, subject="s1", now=1061.0)
        self.assertTrue(after_expiry.allowed)
        self.assertEqual(after_expiry.remaining, 2)

    def test_enforce_auth_rate_limit_isolates_subjects_and_clears_subject_only(self) -> None:
        cache = InMemoryCache()
        _, login_id_rule = AUTH_RATE_LIMITS["login"]

        for _ in range(login_id_rule.limit):
            d = enforce_auth_rate_limit(
                action="login",
                ip_address="203.0.113.10",
                subject="09150000001",
                cache_backend=cache,
                now=2000.0,
            )
            self.assertTrue(d.allowed)

        # Same account blocked
        blocked = enforce_auth_rate_limit(
            action="login",
            ip_address="203.0.113.10",
            subject="09150000001",
            cache_backend=cache,
            now=2005.0,
        )
        self.assertFalse(blocked.allowed)
        self.assertGreater(blocked.retry_after_seconds, 0)

        # Different account on same IP is still allowed (under IP cap)
        other = enforce_auth_rate_limit(
            action="login",
            ip_address="203.0.113.10",
            subject="09150000002",
            cache_backend=cache,
            now=2005.0,
        )
        self.assertTrue(other.allowed)

        # Clearing subject resets account bucket
        clear_auth_subject_limit(action="login", subject="09150000001", cache_backend=cache)
        after_clear = enforce_auth_rate_limit(
            action="login",
            ip_address="203.0.113.10",
            subject="09150000001",
            cache_backend=cache,
            now=2006.0,
        )
        self.assertTrue(after_clear.allowed)

    def test_views_wire_rate_limiting_for_all_auth_mutations(self) -> None:
        views_src = (BACKEND_DIR / "apps" / "accounts" / "views.py").read_text(encoding="utf-8")
        tree = ast.parse(views_src)
        self.assertIn("HTTP_429_TOO_MANY_REQUESTS", views_src)
        self.assertIn('response["Retry-After"]', views_src)

        protected_actions: dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                for sub in ast.walk(node):
                    if (
                        isinstance(sub, ast.Call)
                        and isinstance(sub.func, ast.Name)
                        and sub.func.id == "enforce_auth_rate_limit"
                    ):
                        for kw in sub.keywords:
                            if kw.arg == "action" and isinstance(kw.value, ast.Constant):
                                protected_actions[node.name] = str(kw.value.value)

        self.assertEqual(
            protected_actions,
            {
                "login_view": "login",
                "register_view": "register",
                "otp_request_view": "otp_request",
                "otp_verify_view": "otp_verify",
                "otp_login_view": "otp_login",
                "password_change_view": "password_change",
                "password_reset_view": "password_reset",
            },
        )


if __name__ == "__main__":
    unittest.main()
