"""Stage 3 independent review regression tests (stdlib-only, runnable without Django/PostgreSQL)."""

from __future__ import annotations

import ast
import sys
import unittest
import urllib.error
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from apps.accounts.otp_tokens import OTP_TTL_SECONDS  # noqa: E402
from apps.accounts.sms_provider import _NoRedirectHandler, build_otp_message  # noqa: E402
from apps.core.storage import (  # noqa: E402
    S3CompatibleStorageBackend,
    StorageError,
    build_storage_backend,
    validate_upload,
)


class _RecordingS3Client:
    def __init__(self) -> None:
        self.put_calls: list[dict[str, object]] = []
        self.delete_calls: list[dict[str, object]] = []

    def put_object(self, **kwargs):  # type: ignore[no-untyped-def]
        self.put_calls.append(kwargs)
        return {"ETag": '"etag-1"'}

    def delete_object(self, **kwargs):  # type: ignore[no-untyped-def]
        self.delete_calls.append(kwargs)


class Stage3OtpAndSmsRegressionTests(unittest.TestCase):
    def test_otp_verify_commits_attempt_count_outside_atomic_block(self) -> None:
        src = (BACKEND_DIR / "apps" / "accounts" / "otp_service.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        verify_fn = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "verify_otp_and_issue_token"
        )
        # Ensure `otp_mismatch` error is NOT raised inside `with transaction.atomic():`
        atomic_with = next(
            node
            for node in ast.walk(verify_fn)
            if isinstance(node, ast.With)
            and any("transaction.atomic" in ast.unparse(item.context_expr) for item in node.items)
        )
        atomic_raises = [
            ast.unparse(n) for n in ast.walk(atomic_with) if isinstance(n, ast.Raise)
        ]
        self.assertFalse(
            any("otp_mismatch" in r for r in atomic_raises),
            "Raising otp_mismatch inside transaction.atomic() rolls back attempt_count!",
        )
        self.assertIn("deferred_error", ast.unparse(verify_fn))
        self.assertIn("pg_advisory_xact_lock", src)

    def test_sms_message_matches_otp_ttl_and_blocks_redirects(self) -> None:
        msg = build_otp_message("123456", "login")
        expected_min = str(max(1, OTP_TTL_SECONDS // 60))
        self.assertIn(f"{expected_min} دقیقه", msg)

        handler = _NoRedirectHandler()
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            handler.redirect_request(None, None, 302, "Found", {}, "https://evil.example/steal")
        self.assertEqual(ctx.exception.code, 302)


class Stage3ConcurrencyAndAuditRegressionTests(unittest.TestCase):
    def test_club_registration_uses_advisory_lock_before_duplicate_check(self) -> None:
        src = (BACKEND_DIR / "apps" / "core" / "user_services.py").read_text(encoding="utf-8")
        fn_start = src.index("def create_club_registration_request(")
        fn_body = src[fn_start:]
        lock_pos = fn_body.index("pg_advisory_xact_lock")
        dup_pos = fn_body.index("duplicate_club_registration")
        self.assertLess(lock_pos, dup_pos)

    def test_super_admin_updates_do_not_log_raw_request_dict(self) -> None:
        src = (BACKEND_DIR / "apps" / "core" / "super_admin_services.py").read_text(encoding="utf-8")
        self.assertNotIn("metadata=dict(data)", src)

    def test_fail_closed_rate_limit_maps_unavailable_to_503(self) -> None:
        for rel in (
            "apps/accounts/views.py",
            "apps/core/user_views.py",
            "apps/core/admin_views.py",
            "apps/core/manager_views.py",
        ):
            src = (BACKEND_DIR / rel).read_text(encoding="utf-8")
            self.assertIn("HTTP_503_SERVICE_UNAVAILABLE", src, rel)
            self.assertIn("rate_limit_unavailable", src, rel)
            self.assertIn("unavailable=limit.unavailable", src, rel)


class Stage3StorageHardeningTests(unittest.TestCase):
    def test_private_prefixes_blocked_from_public_access_and_traversal_rejected(self) -> None:
        s3 = S3CompatibleStorageBackend(
            endpoint="https://s3.example.com/minio",
            bucket="sportlink-private",
            access_key_id="AKIA",
            secret_access_key="SECRET",
            region="us-east-1",
            public_base_url="https://cdn.example.com",
        )
        # Private prefix cannot be requested as public
        with self.assertRaises(StorageError) as ctx:
            s3.generate_access_url(storage_key="report_evidence/2026/01/a.pdf", is_private=False)
        self.assertEqual(ctx.exception.status_code, 403)

        with self.assertRaises(StorageError) as ctx:
            s3.generate_access_url(storage_key="management_document/2026/01/b.pdf", is_private=False)
        self.assertEqual(ctx.exception.status_code, 403)

        # Backslash, null byte, empty key rejected
        for bad_key in ("", "avatar\\evil.png", "avatar/a\x00.png", "avatar/../secret.pdf", " avatar/a.png"):
            with self.assertRaises(StorageError, msg=f"Should reject {bad_key!r}"):
                s3.generate_access_url(storage_key=bad_key, is_private=True)

        # Endpoint path prefix preserved in SigV4 URL
        signed = s3.generate_access_url(storage_key="report_evidence/2026/01/a.pdf", is_private=True)
        self.assertTrue(signed.startswith("https://s3.example.com/minio/sportlink-private/report_evidence/2026/01/a.pdf?"))

    def test_invalid_endpoint_and_default_no_acl_and_no_ephemeral_public_url(self) -> None:
        bad = S3CompatibleStorageBackend(
            endpoint="not-a-url",
            bucket="b",
            access_key_id="k",
            secret_access_key="s",
        )
        self.assertFalse(bad.configured)

        fake_client = _RecordingS3Client()
        s3_no_cdn = S3CompatibleStorageBackend(
            endpoint="https://s3.example.com",
            bucket="b",
            access_key_id="k",
            secret_access_key="s",
            client=fake_client,
        )
        upload = validate_upload(
            purpose="avatar",
            filename="ok.png",
            declared_mime_type="image/png",
            content=b"\x89PNG\r\n\x1a\n" + b"\x00" * 32,
        )
        res = s3_no_cdn.put_object(upload=upload, content=b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
        self.assertNotIn("ACL", fake_client.put_calls[0])
        self.assertIsNone(res.public_url)

        built = build_storage_backend(
            {
                "OBJECT_STORAGE_ENDPOINT": "https://s3.example.com",
                "OBJECT_STORAGE_BUCKET": "b",
                "OBJECT_STORAGE_ACCESS_KEY_ID": "k",
                "OBJECT_STORAGE_SECRET_ACCESS_KEY": "s",
                "OBJECT_STORAGE_SEND_ACL": "true",
            }
        )
        self.assertIsInstance(built, S3CompatibleStorageBackend)
        self.assertTrue(built.send_acl)  # type: ignore[attr-defined]


if __name__ == "__main__":
    unittest.main()
