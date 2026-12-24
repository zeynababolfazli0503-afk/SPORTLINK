"""Stage 2 stdlib-only unit & security regression tests (runnable without Django/PostgreSQL)."""

from __future__ import annotations

import ast
import logging
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from apps.accounts.rate_limit import (  # noqa: E402
    AUTH_RATE_LIMITS,
    RateLimitRule,
    check_rate_limit,
)
from apps.accounts.sms_provider import (  # noqa: E402
    ConsoleSmsProvider,
    GenericHttpSmsProvider,
    SmsDeliveryError,
    UnconfiguredSmsProvider,
    build_sms_provider,
    mask_mobile,
)
from apps.core.storage import (  # noqa: E402
    S3CompatibleStorageBackend,
    StorageError,
    UnconfiguredStorageBackend,
    build_storage_backend,
    can_access_stored_file,
    sanitize_original_filename,
    validate_upload,
)
from config.env_validation import (  # noqa: E402
    ConfigValidationError,
    build_cache_config,
    validate_env_config,
)


class _FakeHttpTransport:
    def __init__(self, status_code: int = 200, body: str = '{"message_id": "msg-42"}', exc: Exception | None = None) -> None:
        self.status_code = status_code
        self.body = body
        self.exc = exc
        self.calls: list[dict[str, object]] = []

    def post_json(self, *, url, payload, headers, timeout):  # type: ignore[no-untyped-def]
        self.calls.append({"url": url, "payload": payload, "headers": headers, "timeout": timeout})
        if self.exc is not None:
            raise self.exc
        return self.status_code, self.body


class _AtomicSharedCache:
    """Simulates Django Redis/Memcached `add` + `incr` semantics across workers."""

    def __init__(self) -> None:
        self.store: dict[str, int] = {}

    def get(self, key: str, default: object = None) -> object:
        return self.store.get(key, default)

    def set(self, key: str, value: object, timeout: int | None = None) -> None:
        self.store[key] = int(value)  # type: ignore[arg-type]

    def add(self, key: str, value: object, timeout: int | None = None) -> bool:
        if key in self.store:
            return False
        self.store[key] = int(value)  # type: ignore[arg-type]
        return True

    def incr(self, key: str) -> int:
        if key not in self.store:
            raise ValueError("Key missing")
        self.store[key] += 1
        return self.store[key]

    def delete(self, key: str) -> None:
        self.store.pop(key, None)


class _BrokenCache:
    def get(self, key: str, default: object = None) -> object:
        raise ConnectionError("cache down")

    def set(self, key: str, value: object, timeout: int | None = None) -> None:
        raise ConnectionError("cache down")

    def delete(self, key: str) -> None:
        raise ConnectionError("cache down")


class SmsProviderTests(unittest.TestCase):
    def test_mask_mobile_and_console_provider_never_logs_otp(self) -> None:
        self.assertEqual(mask_mobile("09151234567"), "***4567")
        self.assertEqual(mask_mobile("12"), "***")

        provider = ConsoleSmsProvider()
        with self.assertLogs("sportlink.otp.sms", level=logging.INFO) as ctx:
            res = provider.send_otp(mobile="09151234567", code="987654", purpose="login")
        self.assertTrue(res.accepted)
        joined = "\n".join(ctx.output)
        self.assertNotIn("987654", joined)
        self.assertNotIn("09151234567", joined)
        self.assertIn("***4567", joined)

    def test_unconfigured_provider_fails_safely(self) -> None:
        provider = build_sms_provider(delivery_mode="sms", api_url="", api_key="")
        self.assertIsInstance(provider, UnconfiguredSmsProvider)
        with self.assertRaises(SmsDeliveryError) as err:
            provider.send_otp(mobile="09151234567", code="123456", purpose="register")
        self.assertEqual(err.exception.code, "sms_provider_not_configured")

    def test_http_provider_success_rejection_and_https_enforcement(self) -> None:
        with self.assertRaises(SmsDeliveryError):
            GenericHttpSmsProvider(
                api_url="http://sms.example.com/send",
                api_key="test-key",
                allow_insecure_http=False,
            )

        ok_transport = _FakeHttpTransport(status_code=200, body='{"message_id": "abc-1"}')
        provider = GenericHttpSmsProvider(
            api_url="https://sms.example.com/send",
            api_key="secret-token",
            sender_line="30001234",
            timeout_seconds=5,
            transport=ok_transport,
        )
        res = provider.send_otp(mobile="09151234567", code="112233", purpose="register")
        self.assertEqual(res.message_id, "abc-1")
        self.assertEqual(ok_transport.calls[0]["timeout"], 5.0)
        self.assertEqual(ok_transport.calls[0]["payload"]["from"], "30001234")  # type: ignore[index]

        err_transport = _FakeHttpTransport(status_code=502, body="bad gateway")
        failing = GenericHttpSmsProvider(
            api_url="https://sms.example.com/send",
            api_key="secret-token",
            transport=err_transport,
        )
        with self.assertRaises(SmsDeliveryError) as err:
            failing.send_otp(mobile="09151234567", code="112233", purpose="register")
        self.assertEqual(err.exception.code, "sms_gateway_rejected")
        self.assertFalse(err.exception.retryable)

        net_transport = _FakeHttpTransport(exc=SmsDeliveryError("unreachable", code="sms_gateway_unreachable"))
        net_provider = GenericHttpSmsProvider(
            api_url="https://sms.example.com/send",
            api_key="secret-token",
            transport=net_transport,
        )
        with self.assertRaises(SmsDeliveryError):
            net_provider.send_otp(mobile="09151234567", code="112233", purpose="register")

    def test_otp_service_rolls_back_undelivered_otp_on_sms_failure(self) -> None:
        src = (BACKEND_DIR / "apps" / "accounts" / "otp_service.py").read_text(encoding="utf-8")
        self.assertIn("_rollback_undelivered_otp", src)
        self.assertIn("except SmsDeliveryError", src)
        self.assertIn("FOR UPDATE", src)
        self.assertIn("get_configured_sms_provider", src)


class SharedCacheAndEnvTests(unittest.TestCase):
    def test_atomic_shared_cache_rate_limit(self) -> None:
        cache = _AtomicSharedCache()
        rule = RateLimitRule(scope="atomic_test", limit=2, window_seconds=60)
        d1 = check_rate_limit(cache_backend=cache, rule=rule, subject="09150000000", now=1200.0)
        d2 = check_rate_limit(cache_backend=cache, rule=rule, subject="09150000000", now=1205.0)
        d3 = check_rate_limit(cache_backend=cache, rule=rule, subject="09150000000", now=1210.0)
        d_next = check_rate_limit(cache_backend=cache, rule=rule, subject="09150000000", now=1261.0)

        self.assertTrue(d1.allowed)
        self.assertEqual(d1.remaining, 1)
        self.assertTrue(d2.allowed)
        self.assertEqual(d2.remaining, 0)
        self.assertFalse(d3.allowed)
        self.assertGreater(d3.retry_after_seconds, 0)
        self.assertTrue(d_next.allowed)
        for k in cache.store:
            self.assertNotIn("09150000000", k)

    def test_rate_limit_fails_closed_when_cache_unavailable(self) -> None:
        rule = AUTH_RATE_LIMITS["login"][0]
        decision = check_rate_limit(cache_backend=_BrokenCache(), rule=rule, subject="ip-1", now=1000.0)
        self.assertFalse(decision.allowed)
        self.assertTrue(decision.unavailable)
        self.assertGreater(decision.retry_after_seconds, 0)

    def test_env_validation_cache_and_storage_rules(self) -> None:
        base_env = {
            "DJANGO_DEBUG": "true",
            "APP_TIMEZONE": "Asia/Tehran",
        }
        with self.assertRaises(ConfigValidationError):
            validate_env_config({**base_env, "CACHE_BACKEND": "redis"})
        with self.assertRaises(ConfigValidationError):
            validate_env_config({**base_env, "REQUIRE_SHARED_CACHE": "true", "CACHE_BACKEND": "locmem"})
        with self.assertRaises(ConfigValidationError):
            validate_env_config({**base_env, "SMS_TIMEOUT_SECONDS": "99"})

        redis_cfg = validate_env_config(
            {
                **base_env,
                "CACHE_BACKEND": "redis",
                "CACHE_URL": "redis://127.0.0.1:6379/1",
                "REQUIRE_SHARED_CACHE": "true",
            }
        )
        caches = build_cache_config(redis_cfg)
        self.assertEqual(caches["default"]["BACKEND"], "django.core.cache.backends.redis.RedisCache")
        self.assertFalse(redis_cfg.object_storage_configured)

        mem_cfg = validate_env_config(
            {
                **base_env,
                "CACHE_BACKEND": "memcached",
                "CACHE_URL": "127.0.0.1:11211",
            }
        )
        self.assertEqual(
            build_cache_config(mem_cfg)["default"]["BACKEND"],
            "django.core.cache.backends.memcached.PyMemcacheCache",
        )


class ObjectStorageTests(unittest.TestCase):
    def test_validate_upload_accepts_valid_magic_bytes_and_enforces_privacy(self) -> None:
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
        pdf = b"%PDF-1.7\n%test\n" + b"0" * 64
        jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 64

        avatar = validate_upload(
            purpose="avatar",
            filename="../../evil/my avatar.png",
            declared_mime_type="image/png",
            content=png,
        )
        self.assertFalse(avatar.is_private)
        self.assertNotIn("..", avatar.storage_key)
        self.assertTrue(avatar.storage_key.startswith("avatar/"))
        self.assertNotIn("..", avatar.original_filename)

        doc = validate_upload(
            purpose="management_document",
            filename="license.pdf",
            declared_mime_type="application/pdf",
            content=pdf,
        )
        self.assertTrue(doc.is_private)
        self.assertEqual(doc.mime_type, "application/pdf")

        evidence = validate_upload(
            purpose="report_evidence",
            filename="proof.jpeg",
            declared_mime_type="image/jpeg",
            content=jpeg,
        )
        self.assertTrue(evidence.is_private)

    def test_validate_upload_rejects_svg_exe_mismatch_and_oversize(self) -> None:
        with self.assertRaises(StorageError):
            validate_upload(
                purpose="avatar",
                filename="xss.svg",
                declared_mime_type="image/svg+xml",
                content=b"<svg onload=alert(1)></svg>",
            )
        with self.assertRaises(StorageError):
            validate_upload(
                purpose="report_evidence",
                filename="shell.php",
                declared_mime_type="application/pdf",
                content=b"%PDF-1.7\n",
            )
        with self.assertRaises(StorageError):
            validate_upload(
                purpose="avatar",
                filename="fake.png",
                declared_mime_type="image/png",
                content=b"<script>alert(1)</script>",
            )
        with self.assertRaises(StorageError) as err:
            validate_upload(
                purpose="avatar",
                filename="big.png",
                declared_mime_type="image/png",
                content=b"\x89PNG\r\n\x1a\n" + b"\x00" * (2 * 1024 * 1024 + 10),
            )
        self.assertEqual(err.exception.status_code, 413)

    def test_access_control_and_unconfigured_and_presigned_url(self) -> None:
        self.assertEqual(sanitize_original_filename("..\\..\\test file.png"), "test_file.png")
        self.assertTrue(
            can_access_stored_file(is_private=True, owner_user_id="u1", requester_user_id="u1", requester_role="user")
        )
        self.assertFalse(
            can_access_stored_file(is_private=True, owner_user_id="u1", requester_user_id="u2", requester_role="user")
        )
        self.assertTrue(
            can_access_stored_file(is_private=True, owner_user_id="u1", requester_user_id="a1", requester_role="super_admin")
        )

        unconfigured = build_storage_backend({})
        self.assertIsInstance(unconfigured, UnconfiguredStorageBackend)
        with self.assertRaises(StorageError) as err:
            unconfigured.generate_access_url(storage_key="avatar/a.png", is_private=False)
        self.assertEqual(err.exception.status_code, 501)

        s3 = S3CompatibleStorageBackend(
            endpoint="https://s3.example.com",
            bucket="sportlink-test",
            access_key_id="AKIAEXAMPLE",
            secret_access_key="SECRETEXAMPLE",
            region="us-east-1",
            public_base_url="https://cdn.example.com",
        )
        self.assertTrue(s3.configured)
        signed = s3.generate_access_url(storage_key="report_evidence/2026/01/abc.pdf", is_private=True, expires_in_seconds=300)
        self.assertIn("X-Amz-Signature=", signed)
        self.assertIn("X-Amz-Expires=300", signed)
        self.assertNotIn("SECRETEXAMPLE", signed)
        public_url = s3.generate_access_url(storage_key="avatar/2026/01/abc.png", is_private=False)
        self.assertEqual(public_url, "https://cdn.example.com/avatar/2026/01/abc.png")


class Stage2EndpointsAndFrontendContractTests(unittest.TestCase):
    def test_super_admin_sport_edit_endpoint_and_security(self) -> None:
        urls_src = (BACKEND_DIR / "apps" / "core" / "super_admin_urls.py").read_text(encoding="utf-8")
        views_src = (BACKEND_DIR / "apps" / "core" / "super_admin_views.py").read_text(encoding="utf-8")
        svc_src = (BACKEND_DIR / "apps" / "core" / "super_admin_services.py").read_text(encoding="utf-8")
        adm_svc = (BACKEND_DIR / "apps" / "core" / "admin_services.py").read_text(encoding="utf-8")

        self.assertIn('path("sports/<str:sport_id>/", super_sport_detail_view', urls_src)
        self.assertIn("def super_sport_detail_view", views_src)
        self.assertIn("IsSuperAdmin", views_src)
        self.assertIn("update_super_sport", svc_src)
        self.assertNotIn("DELETE FROM sports", svc_src)
        self.assertIn("s.description", adm_svc)
        self.assertIn("s.image_url", adm_svc)

        # Ensure view enforces CSRF + IsSuperAdmin + rate limit
        tree = ast.parse(views_src)
        found = False
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "super_sport_detail_view":
                found = True
                dec_names = [ast.unparse(d) for d in node.decorator_list]
                self.assertIn("csrf_enforced", dec_names)
                self.assertTrue(any("IsSuperAdmin" in d for d in dec_names))
                body_src = ast.unparse(node)
                self.assertIn("_check_sensitive_limit", body_src)
        self.assertTrue(found)

    def test_club_registration_endpoint_uses_pending_status_and_rate_limit(self) -> None:
        urls_src = (BACKEND_DIR / "apps" / "core" / "user_urls.py").read_text(encoding="utf-8")
        views_src = (BACKEND_DIR / "apps" / "core" / "user_views.py").read_text(encoding="utf-8")
        svc_src = (BACKEND_DIR / "apps" / "core" / "user_services.py").read_text(encoding="utf-8")

        self.assertIn('path(\n        "club-registrations/",\n        user_club_registrations_view,', urls_src)
        self.assertIn("club_registration_create", views_src)
        self.assertIn("allow_club_registration", svc_src)
        self.assertIn("submitted_by_user_id", svc_src)
        self.assertIn("'pending'", svc_src)
        self.assertIn("duplicate_club_registration", svc_src)

    def test_frontend_api_error_states_do_not_silently_fallback(self) -> None:
        root = BACKEND_DIR.parent
        clubs_js = (root / "js" / "pages" / "clubs.js").read_text(encoding="utf-8")
        detail_js = (root / "js" / "pages" / "club-detail.js").read_text(encoding="utf-8")
        sports_js = (root / "js" / "pages" / "sports.js").read_text(encoding="utf-8")
        resolver_js = (root / "js" / "api" / "resolver.js").read_text(encoding="utf-8")
        admin_api = (root / "admin" / "js" / "api.js").read_text(encoding="utf-8")

        self.assertNotIn("داده‌های LocalStorage نمایش داده می‌شوند", clubs_js)
        self.assertIn("resolved.source === 'error'", clubs_js)
        self.assertNotIn("اتصال به API ممکن نیست و از اطلاعات ذخیره‌شده محلی استفاده می‌شود", detail_js)
        self.assertIn("return { byId: new Map(), apiAvailable: false, error };", resolver_js)
        self.assertNotIn("categories = CATEGORIES;", sports_js.split("catch (error)")[1])
        self.assertIn("updateSport:", admin_api)


if __name__ == "__main__":
    unittest.main()
