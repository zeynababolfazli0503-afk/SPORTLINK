"""Stage 4 stdlib-only regression tests (runnable without Django/PostgreSQL/boto3)."""

from __future__ import annotations

import ast
from contextlib import nullcontext
from pathlib import Path
import re
import sys
import unittest
import uuid

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from apps.accounts.sms_provider import GenericHttpSmsProvider, SmsDeliveryError  # noqa: E402
from apps.core import file_services  # noqa: E402
from apps.core.storage import (  # noqa: E402
    S3CompatibleStorageBackend,
    StorageError,
    UnconfiguredStorageBackend,
)
from config.env_validation import ConfigValidationError, validate_env_config  # noqa: E402

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF_BYTES = b"%PDF-1.7\n%stage4\n" + b"0" * 64


class _SequenceTransport:
    def __init__(self, outcomes: list[tuple[int, str] | Exception]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, object]] = []

    def post_json(self, *, url, payload, headers, timeout):  # type: ignore[no-untyped-def]
        self.calls.append({"url": url, "payload": payload, "headers": dict(headers), "timeout": timeout})
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class _MemoryS3Client:
    def __init__(self, *, fail_put: Exception | None = None, fail_delete: Exception | None = None) -> None:
        self.objects: dict[str, bytes] = {}
        self.put_calls: list[dict[str, object]] = []
        self.delete_calls: list[str] = []
        self.fail_put = fail_put
        self.fail_delete = fail_delete

    def put_object(self, **kwargs):  # type: ignore[no-untyped-def]
        if self.fail_put is not None:
            raise self.fail_put
        self.put_calls.append(kwargs)
        self.objects[str(kwargs["Key"])] = bytes(kwargs["Body"])
        return {"ETag": '"etag-stage4"'}

    def delete_object(self, **kwargs):  # type: ignore[no-untyped-def]
        if self.fail_delete is not None:
            raise self.fail_delete
        key = str(kwargs["Key"])
        self.delete_calls.append(key)
        self.objects.pop(key, None)


class _FakeCursor:
    def __init__(self, conn: "_FakeDbConn") -> None:
        self.conn = conn
        self._last_row: tuple[object, ...] | None = None

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, sql: str, params: list[object] | None = None) -> None:
        normalized = " ".join(sql.split())
        self.conn.queries.append((normalized, list(params or [])))
        if self.conn.fail_on_substring and self.conn.fail_on_substring in normalized:
            raise RuntimeError("simulated DB failure")
        handler = self.conn.handler
        self._last_row = handler(normalized, list(params or [])) if handler else None

    def fetchone(self) -> tuple[object, ...] | None:
        return self._last_row


class _FakeDbConn:
    def __init__(self, handler=None, *, fail_on_substring: str = "") -> None:  # type: ignore[no-untyped-def]
        self.handler = handler
        self.fail_on_substring = fail_on_substring
        self.queries: list[tuple[str, list[object]]] = []

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self)


def _prod_base_env(**overrides: str) -> dict[str, str]:
    base = {
        "DJANGO_DEBUG": "false",
        "DJANGO_SECRET_KEY": "z" * 48,
        "DJANGO_ALLOWED_HOSTS": "sportlink.ir",
        "PGHOST": "pg.internal",
        "PGDATABASE": "sportlink",
        "PGUSER": "sportlink_app",
        "PGPASSWORD": "strong-db-password",
        "APP_TIMEZONE": "Asia/Tehran",
    }
    base.update(overrides)
    return base


class Stage4DependenciesAndEnvTests(unittest.TestCase):
    def test_requirements_include_bounded_cache_and_storage_packages(self) -> None:
        req = (BACKEND_DIR / "requirements.txt").read_text(encoding="utf-8")
        for pkg in ("redis", "pymemcache", "boto3"):
            self.assertRegex(req, rf"(?m)^{re.escape(pkg)}>=[\d.]+,<[\d.]+$")

    def test_production_requires_shared_cache_by_default(self) -> None:
        # Omitted CACHE_BACKEND defaults to locmem, which must fail in production.
        with self.assertRaises(ConfigValidationError):
            validate_env_config(_prod_base_env())

        # Explicit locmem also fails in production when REQUIRE_SHARED_CACHE is unset.
        with self.assertRaises(ConfigValidationError):
            validate_env_config(_prod_base_env(CACHE_BACKEND="locmem"))

        # Valid Redis and Memcached configs succeed.
        redis_cfg = validate_env_config(
            _prod_base_env(CACHE_BACKEND="redis", CACHE_URL="rediss://redis.internal:6380/0")
        )
        self.assertTrue(redis_cfg.require_shared_cache)
        self.assertEqual(redis_cfg.cache_backend, "redis")

        unix_cfg = validate_env_config(
            _prod_base_env(CACHE_BACKEND="redis", CACHE_URL="unix:///var/run/redis/redis.sock?db=1")
        )
        self.assertEqual(unix_cfg.cache_backend, "redis")

        mem_cfg = validate_env_config(
            _prod_base_env(CACHE_BACKEND="memcached", CACHE_URL="cache1:11211,cache2:11211")
        )
        self.assertEqual(mem_cfg.cache_backend, "memcached")

    def test_cache_url_validation_and_dev_locmem_allowed(self) -> None:
        dev_cfg = validate_env_config({"DJANGO_DEBUG": "true"})
        self.assertFalse(dev_cfg.require_shared_cache)
        self.assertEqual(dev_cfg.cache_backend, "locmem")

        for bad_redis in ("http://redis:6379", "redis://", "unix://"):
            with self.assertRaises(ConfigValidationError, msg=bad_redis):
                validate_env_config(_prod_base_env(CACHE_BACKEND="redis", CACHE_URL=bad_redis))

        for bad_mem in ("localhost", "localhost:abc", "localhost:99999", ":11211"):
            with self.assertRaises(ConfigValidationError, msg=bad_mem):
                validate_env_config(_prod_base_env(CACHE_BACKEND="memcached", CACHE_URL=bad_mem))

    def test_sms_and_storage_env_validation(self) -> None:
        with self.assertRaises(ConfigValidationError):
            validate_env_config({"DJANGO_DEBUG": "true", "SMS_AUTH_MODE": "custom"})
        with self.assertRaises(ConfigValidationError):
            validate_env_config(
                {"DJANGO_DEBUG": "true", "SMS_AUTH_MODE": "custom", "SMS_AUTH_HEADER_NAME": "Bad Header\r\n"}
            )
        with self.assertRaises(ConfigValidationError):
            validate_env_config({"DJANGO_DEBUG": "true", "SMS_MAX_RETRIES": "5"})
        with self.assertRaises(ConfigValidationError):
            validate_env_config({"DJANGO_DEBUG": "true", "SMS_SUCCESS_FIELD": "bad field"})

        cfg = validate_env_config(
            {
                "DJANGO_DEBUG": "true",
                "SMS_AUTH_MODE": "custom",
                "SMS_AUTH_HEADER_NAME": "X-Gateway-Token",
                "SMS_SUCCESS_FIELD": "data.accepted",
                "SMS_MAX_RETRIES": "1",
                "OBJECT_STORAGE_ENDPOINT": "not-a-url",
                "OBJECT_STORAGE_BUCKET": "b",
                "OBJECT_STORAGE_ACCESS_KEY_ID": "k",
                "OBJECT_STORAGE_SECRET_ACCESS_KEY": "s",
            }
        )
        self.assertEqual(cfg.sms_auth_mode, "custom")
        self.assertEqual(cfg.sms_max_retries, 1)
        self.assertFalse(cfg.object_storage_send_acl)
        self.assertFalse(cfg.object_storage_configured)


class Stage4SmsProviderReliabilityTests(unittest.TestCase):
    def test_auth_header_modes_are_explicit(self) -> None:
        t_bearer = _SequenceTransport([(200, '{"message_id": "1"}')])
        GenericHttpSmsProvider(
            api_url="https://sms.example.com/send",
            api_key="tok",
            auth_mode="bearer",
            transport=t_bearer,
        ).send_otp(mobile="09151234567", code="123456", purpose="login")
        self.assertEqual(t_bearer.calls[0]["headers"], {"Authorization": "Bearer tok"})

        t_xapi = _SequenceTransport([(200, '{"message_id": "2"}')])
        GenericHttpSmsProvider(
            api_url="https://sms.example.com/send",
            api_key="tok",
            auth_mode="x_api_key",
            transport=t_xapi,
        ).send_otp(mobile="09151234567", code="123456", purpose="login")
        self.assertEqual(t_xapi.calls[0]["headers"], {"X-API-Key": "tok"})

        t_custom = _SequenceTransport([(200, '{"message_id": "3"}')])
        GenericHttpSmsProvider(
            api_url="https://sms.example.com/send",
            api_key="tok",
            auth_mode="custom",
            auth_header_name="x-kavenegar-key",
            transport=t_custom,
        ).send_otp(mobile="09151234567", code="123456", purpose="login")
        self.assertEqual(t_custom.calls[0]["headers"], {"x-kavenegar-key": "tok"})

        with self.assertRaises(SmsDeliveryError):
            GenericHttpSmsProvider(
                api_url="https://sms.example.com/send",
                api_key="tok",
                auth_mode="custom",
                auth_header_name="Bad\r\nHeader",
                transport=t_custom,
            )

    def test_response_validation_catches_error_payloads(self) -> None:
        for body in ('{"success": false}', '{"ok": false}', '{"status": "error"}', "{bad json"):
            t = _SequenceTransport([(200, body)])
            with self.assertRaises(SmsDeliveryError, msg=body):
                GenericHttpSmsProvider(
                    api_url="https://sms.example.com/send",
                    api_key="tok",
                    transport=t,
                ).send_otp(mobile="09151234567", code="123456", purpose="login")

        t_ok = _SequenceTransport([(200, '{"data": {"accepted": true}, "tracking_id": "tr-9"}')])
        res = GenericHttpSmsProvider(
            api_url="https://sms.example.com/send",
            api_key="tok",
            success_field="data.accepted",
            transport=t_ok,
        ).send_otp(mobile="09151234567", code="123456", purpose="login")
        self.assertEqual(res.message_id, "tr-9")

        t_missing = _SequenceTransport([(200, '{"data": {"accepted": false}}')])
        with self.assertRaises(SmsDeliveryError):
            GenericHttpSmsProvider(
                api_url="https://sms.example.com/send",
                api_key="tok",
                success_field="data.accepted",
                transport=t_missing,
            ).send_otp(mobile="09151234567", code="123456", purpose="login")

    def test_retry_policy_retries_503_only_not_timeout_or_502(self) -> None:
        sleeps: list[float] = []
        t_503 = _SequenceTransport([(503, "busy"), (200, '{"message_id": "ok-after-retry"}')])
        res = GenericHttpSmsProvider(
            api_url="https://sms.example.com/send",
            api_key="tok",
            max_retries=1,
            transport=t_503,
            sleep_fn=sleeps.append,
        ).send_otp(mobile="09151234567", code="123456", purpose="login")
        self.assertEqual(res.message_id, "ok-after-retry")
        self.assertEqual(len(t_503.calls), 2)
        self.assertEqual(len(sleeps), 1)

        # HTTP 502 must NOT retry automatically (ambiguous outcome -> avoid duplicate SMS).
        t_502 = _SequenceTransport([(502, "bad gateway"), (200, '{"message_id": "should-not-hit"}')])
        with self.assertRaises(SmsDeliveryError) as ctx_502:
            GenericHttpSmsProvider(
                api_url="https://sms.example.com/send",
                api_key="tok",
                max_retries=2,
                transport=t_502,
                sleep_fn=sleeps.append,
            ).send_otp(mobile="09151234567", code="123456", purpose="login")
        self.assertEqual(len(t_502.calls), 1)
        self.assertFalse(ctx_502.exception.retryable)

        # Timeout exception must NOT retry automatically.
        t_timeout = _SequenceTransport(
            [SmsDeliveryError("timeout", code="sms_gateway_timeout", retryable=False)]
        )
        with self.assertRaises(SmsDeliveryError) as ctx_to:
            GenericHttpSmsProvider(
                api_url="https://sms.example.com/send",
                api_key="tok",
                max_retries=2,
                transport=t_timeout,
                sleep_fn=sleeps.append,
            ).send_otp(mobile="09151234567", code="123456", purpose="login")
        self.assertEqual(len(t_timeout.calls), 1)
        self.assertEqual(ctx_to.exception.code, "sms_gateway_timeout")


class Stage4StorageAndFileServicesTests(unittest.TestCase):
    def _make_backend(self, client: _MemoryS3Client | None = None, *, public_base_url: str = "https://cdn.example.com") -> S3CompatibleStorageBackend:
        return S3CompatibleStorageBackend(
            endpoint="https://s3.example.com",
            bucket="sportlink-bucket",
            access_key_id="AKIA",
            secret_access_key="SECRET",
            region="us-east-1",
            public_base_url=public_base_url,
            client=client,
        )

    def test_storage_rejects_bad_public_base_and_wraps_sdk_errors(self) -> None:
        bad_cdn = self._make_backend(_MemoryS3Client(), public_base_url="javascript:alert(1)")
        self.assertFalse(bad_cdn.has_public_base_url())
        self.assertEqual(bad_cdn.public_base_url, "")

        failing_client = _MemoryS3Client(fail_put=RuntimeError("internal credentials leaked"))
        backend = self._make_backend(failing_client)
        from apps.core.storage import validate_upload

        upload = validate_upload(
            purpose="report_evidence",
            filename="doc.pdf",
            declared_mime_type="application/pdf",
            content=PDF_BYTES,
        )
        with self.assertRaises(StorageError) as ctx:
            backend.put_object(upload=upload, content=PDF_BYTES)
        self.assertEqual(ctx.exception.status_code, 502)
        self.assertEqual(ctx.exception.code, "storage_upstream_error")
        self.assertNotIn("credentials", ctx.exception.message)

    def test_upload_cleans_up_remote_object_on_db_failure(self) -> None:
        client = _MemoryS3Client()
        backend = self._make_backend(client)
        db = _FakeDbConn(fail_on_substring="INSERT INTO stored_files")

        with self.assertRaises(RuntimeError):
            file_services.upload_and_record_file(
                user_id=str(uuid.uuid4()),
                purpose="report_evidence",
                filename="proof.pdf",
                declared_mime_type="application/pdf",
                content=PDF_BYTES,
                backend=backend,
                db_conn=db,
                atomic_factory=nullcontext,
            )
        self.assertEqual(len(client.put_calls), 1)
        self.assertEqual(len(client.delete_calls), 1)
        self.assertEqual(client.objects, {})

    def test_private_file_access_enforces_owner_and_scoped_sub_admin_perm(self) -> None:
        file_id = str(uuid.uuid4())
        owner_id = str(uuid.uuid4())
        other_id = str(uuid.uuid4())
        client = _MemoryS3Client()
        backend = self._make_backend(client)

        def fetch_report_evidence(_sql: str, _params: list[object]):  # type: ignore[no-untyped-def]
            return (
                file_id,
                "report_evidence/2026/12/proof.pdf",
                "proof.pdf",
                "application/pdf",
                len(PDF_BYTES),
                "report_evidence",
                owner_id,
                True,
                None,
            )

        db = _FakeDbConn(handler=fetch_report_evidence)

        # Anonymous -> 401
        with self.assertRaises(StorageError) as ctx_anon:
            file_services.get_authorized_file_access(
                file_id=file_id,
                requester_user_id=None,
                requester_role=None,
                backend=backend,
                db_conn=db,
            )
        self.assertEqual(ctx_anon.exception.status_code, 401)

        # Other regular user -> 403
        with self.assertRaises(StorageError) as ctx_other:
            file_services.get_authorized_file_access(
                file_id=file_id,
                requester_user_id=other_id,
                requester_role="user",
                backend=backend,
                db_conn=db,
            )
        self.assertEqual(ctx_other.exception.status_code, 403)

        # Sub-admin WITHOUT 'reports' -> 403
        with self.assertRaises(StorageError) as ctx_sub_denied:
            file_services.get_authorized_file_access(
                file_id=file_id,
                requester_user_id=other_id,
                requester_role="sub_admin",
                backend=backend,
                db_conn=db,
                perm_checker=lambda _uid, key: key == "sports",
            )
        self.assertEqual(ctx_sub_denied.exception.status_code, 403)

        # Sub-admin WITH 'reports' -> signed URL (never public CDN URL!)
        allowed = file_services.get_authorized_file_access(
            file_id=file_id,
            requester_user_id=other_id,
            requester_role="sub_admin",
            backend=backend,
            db_conn=db,
            perm_checker=lambda _uid, key: key == "reports",
        )
        self.assertTrue(allowed["is_private"])
        self.assertIn("X-Amz-Signature=", allowed["url"])
        self.assertNotIn("cdn.example.com", allowed["url"])
        self.assertEqual(allowed["expires_in_seconds"], 300)

        # Uploader -> allowed
        owner_access = file_services.get_authorized_file_access(
            file_id=file_id,
            requester_user_id=owner_id,
            requester_role="user",
            backend=backend,
            db_conn=db,
        )
        self.assertIn("X-Amz-Signature=", owner_access["url"])

    def test_avatar_replace_and_remove_lifecycle_and_unconfigured_501(self) -> None:
        user_id = str(uuid.uuid4())
        old_file_id = str(uuid.uuid4())
        new_file_id = str(uuid.uuid4())

        # Unconfigured backend returns 501
        with self.assertRaises(StorageError) as ctx_501:
            file_services.replace_user_avatar(
                user_id=user_id,
                filename="a.png",
                declared_mime_type="image/png",
                content=PNG_BYTES,
                backend=UnconfiguredStorageBackend(),
            )
        self.assertEqual(ctx_501.exception.status_code, 501)

        # Configured backend without public_base_url returns 501
        no_cdn = self._make_backend(_MemoryS3Client(), public_base_url="")
        with self.assertRaises(StorageError) as ctx_nocdn:
            file_services.replace_user_avatar(
                user_id=user_id,
                filename="a.png",
                declared_mime_type="image/png",
                content=PNG_BYTES,
                backend=no_cdn,
            )
        self.assertEqual(ctx_nocdn.exception.status_code, 501)
        self.assertEqual(ctx_nocdn.exception.code, "storage_public_base_url_required")

        # Full replacement deletes previous remote object AFTER commit
        client = _MemoryS3Client()
        client.objects["avatar/2026/01/old.png"] = b"old"
        backend = self._make_backend(client)

        def db_handler(sql: str, _params: list[object]):  # type: ignore[no-untyped-def]
            if "SELECT u.avatar_file_id" in sql:
                return (old_file_id, "avatar/2026/01/old.png")
            if "INSERT INTO stored_files" in sql:
                return (new_file_id,)
            return None

        db = _FakeDbConn(handler=db_handler)
        res = file_services.replace_user_avatar(
            user_id=user_id,
            filename="new.png",
            declared_mime_type="image/png",
            content=PNG_BYTES,
            backend=backend,
            db_conn=db,
            atomic_factory=nullcontext,
        )
        self.assertEqual(res["avatar_file_id"], new_file_id)
        self.assertTrue(res["avatar_url"].startswith("https://cdn.example.com/avatar/"))
        self.assertEqual(client.delete_calls, ["avatar/2026/01/old.png"])

        # Remove avatar with unconfigured storage still clears DB cleanly
        rem = file_services.remove_user_avatar(
            user_id=user_id,
            backend=UnconfiguredStorageBackend(),
            db_conn=db,
            atomic_factory=nullcontext,
        )
        self.assertTrue(rem["removed"])
        self.assertFalse(rem["remote_deleted"])

    def test_club_image_upload_enforces_ownership_and_attachment_verification(self) -> None:
        club_id = str(uuid.uuid4())
        manager_id = str(uuid.uuid4())
        stranger_id = str(uuid.uuid4())
        client = _MemoryS3Client()
        backend = self._make_backend(client)

        def club_handler(sql: str, _params: list[object]):  # type: ignore[no-untyped-def]
            if "FROM clubs" in sql:
                return (club_id, manager_id)
            return None

        db = _FakeDbConn(handler=club_handler)
        with self.assertRaises(StorageError) as ctx_403:
            file_services.add_club_image_upload(
                club_id=club_id,
                user_id=stranger_id,
                user_role="manager",
                filename="gym.png",
                declared_mime_type="image/png",
                content=PNG_BYTES,
                backend=backend,
                db_conn=db,
                atomic_factory=nullcontext,
            )
        self.assertEqual(ctx_403.exception.status_code, 403)
        self.assertEqual(len(client.put_calls), 0)

        # Attachment verification rejects wrong owner / non-private / wrong purpose
        fid = str(uuid.uuid4())
        att_db = _FakeDbConn(handler=lambda _s, _p: (fid, "doc.pdf", "management_document", stranger_id, True))
        with self.assertRaises(StorageError) as ctx_owner:
            file_services.verify_owned_private_attachment(
                file_id=fid,
                user_id=manager_id,
                expected_purpose="management_document",
                db_conn=att_db,
            )
        self.assertEqual(ctx_owner.exception.status_code, 403)

        pub_db = _FakeDbConn(handler=lambda _s, _p: (fid, "img.png", "avatar", manager_id, False))
        with self.assertRaises(StorageError) as ctx_purpose:
            file_services.verify_owned_private_attachment(
                file_id=fid,
                user_id=manager_id,
                expected_purpose="report_evidence",
                db_conn=pub_db,
            )
        self.assertEqual(ctx_purpose.exception.status_code, 400)


class Stage4ContractAndEnvExampleTests(unittest.TestCase):
    def test_env_example_has_all_required_keys_and_tehran_timezone(self) -> None:
        env_text = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertIn("APP_TIMEZONE=Asia/Tehran", env_text)
        for key in (
            "CACHE_BACKEND=",
            "CACHE_URL=",
            "CACHE_KEY_PREFIX=",
            "REQUIRE_SHARED_CACHE=",
            "SMS_PROVIDER=",
            "SMS_API_URL=",
            "SMS_API_KEY=",
            "SMS_SENDER_LINE=",
            "SMS_AUTH_MODE=",
            "SMS_AUTH_HEADER_NAME=",
            "SMS_MAX_RETRIES=",
            "OBJECT_STORAGE_ENDPOINT=",
            "OBJECT_STORAGE_BUCKET=",
            "OBJECT_STORAGE_ACCESS_KEY_ID=",
            "OBJECT_STORAGE_SECRET_ACCESS_KEY=",
            "OBJECT_STORAGE_REGION=",
            "OBJECT_STORAGE_PUBLIC_BASE_URL=",
            "OBJECT_STORAGE_USE_SSL=",
            "OBJECT_STORAGE_SEND_ACL=",
        ):
            self.assertIn(key, env_text)

    def test_settings_urls_and_views_wire_stage4_safeguards(self) -> None:
        settings_src = (BACKEND_DIR / "config" / "settings.py").read_text(encoding="utf-8")
        self.assertIn("CLUB_IMAGE_STORAGE_CONFIGURED = ENV_CONFIG.object_storage_configured", settings_src)
        self.assertIn("OBJECT_STORAGE_SEND_ACL = ENV_CONFIG.object_storage_send_acl", settings_src)
        self.assertIn("SMS_AUTH_MODE = ENV_CONFIG.sms_auth_mode", settings_src)
        self.assertIn("SMS_MAX_RETRIES = ENV_CONFIG.sms_max_retries", settings_src)

        storage_src = (BACKEND_DIR / "apps" / "core" / "storage.py").read_text(encoding="utf-8")
        self.assertIn('"OBJECT_STORAGE_SEND_ACL":', storage_src)

        urls_src = (BACKEND_DIR / "config" / "urls.py").read_text(encoding="utf-8")
        self.assertIn('path("api/files/", include("apps.core.file_urls"))', urls_src)

        file_views_src = (BACKEND_DIR / "apps" / "core" / "file_views.py").read_text(encoding="utf-8")
        tree = ast.parse(file_views_src)
        upload_fn = next(
            n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "file_upload_view"
        )
        decs = [ast.unparse(d) for d in upload_fn.decorator_list]
        self.assertIn("csrf_enforced", decs)
        self.assertIn("use_dedicated_endpoint", file_views_src)
        self.assertIn("private, no-store", file_views_src)


if __name__ == "__main__":
    unittest.main()
