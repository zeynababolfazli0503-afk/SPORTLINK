"""Secure Object Storage abstraction & upload validation for SPORTLINK.

Maps directly to the existing ``stored_files`` table and ``file_purpose`` enum:
- ``avatar`` (public-readable via safe CDN/bucket URL, max 2 MB, images only)
- ``club_image`` (public-readable via safe CDN/bucket URL, max 5 MB, images only)
- ``report_evidence`` (ALWAYS private, signed short-lived URLs only, max 10 MB, images/PDF)
- ``management_document`` (ALWAYS private, signed short-lived URLs only, max 10 MB, images/PDF)

Security invariants:
- Rejects executables, scripts, SVG, HTML, ZIP, and mismatched MIME/extension/magic bytes.
- Never stores user-supplied filenames on disk/bucket; builds UUID-based object keys.
- Honest disabled default: returns HTTP 501 ``storage_not_configured`` when object storage
  credentials are absent.
- Zero hardcoded keys or endpoints.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import logging
import os
from pathlib import PurePosixPath
import re
from typing import Mapping, Protocol
import urllib.parse
import uuid

logger = logging.getLogger("sportlink.storage")

IMAGE_MIME_TO_EXT: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}

DOC_MIME_TO_EXT: dict[str, str] = {
    **IMAGE_MIME_TO_EXT,
    "application/pdf": ".pdf",
}

DISALLOWED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".svg",
        ".svgz",
        ".html",
        ".htm",
        ".js",
        ".mjs",
        ".ts",
        ".php",
        ".py",
        ".sh",
        ".bash",
        ".exe",
        ".dll",
        ".bat",
        ".cmd",
        ".ps1",
        ".jsp",
        ".asp",
        ".aspx",
        ".xml",
    }
)


@dataclass(frozen=True)
class UploadPolicy:
    purpose: str
    max_bytes: int
    allowed_mime_types: Mapping[str, str]
    always_private: bool


UPLOAD_POLICIES: dict[str, UploadPolicy] = {
    "avatar": UploadPolicy(
        purpose="avatar",
        max_bytes=2 * 1024 * 1024,
        allowed_mime_types=IMAGE_MIME_TO_EXT,
        always_private=False,
    ),
    "club_image": UploadPolicy(
        purpose="club_image",
        max_bytes=5 * 1024 * 1024,
        allowed_mime_types=IMAGE_MIME_TO_EXT,
        always_private=False,
    ),
    "report_evidence": UploadPolicy(
        purpose="report_evidence",
        max_bytes=10 * 1024 * 1024,
        allowed_mime_types=DOC_MIME_TO_EXT,
        always_private=True,
    ),
    "management_document": UploadPolicy(
        purpose="management_document",
        max_bytes=10 * 1024 * 1024,
        allowed_mime_types=DOC_MIME_TO_EXT,
        always_private=True,
    ),
}

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._\u0600-\u06FF-]+")


class StorageError(RuntimeError):
    """Domain error carrying HTTP status and machine-readable code."""

    def __init__(self, message: str, *, status_code: int = 400, code: str = "storage_error") -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


@dataclass(frozen=True)
class ValidatedUpload:
    purpose: str
    original_filename: str
    storage_key: str
    mime_type: str
    size_bytes: int
    is_private: bool
    sha256_hex: str


@dataclass(frozen=True)
class StoredObjectResult:
    storage_key: str
    public_url: str | None
    is_private: bool
    etag: str | None = None


class StorageBackend(Protocol):
    name: str
    configured: bool

    def put_object(self, *, upload: ValidatedUpload, content: bytes) -> StoredObjectResult: ...
    def delete_object(self, *, storage_key: str) -> None: ...
    def generate_access_url(
        self,
        *,
        storage_key: str,
        is_private: bool,
        expires_in_seconds: int = 300,
    ) -> str: ...


def sanitize_original_filename(filename: str) -> str:
    """Strip directory traversal and dangerous characters for display metadata only."""
    raw = str(filename or "").replace("\\", "/").strip()
    basename = PurePosixPath(raw).name.strip(" .")
    if not basename:
        return "file"
    cleaned = _SAFE_NAME_RE.sub("_", basename)
    cleaned = re.sub(r"_+", "_", cleaned).strip("._") or "file"
    return cleaned[:160]


def _detect_magic_mime(header: bytes) -> str | None:
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "image/webp"
    if header.startswith(b"%PDF-"):
        return "application/pdf"
    return None


def _looks_like_text_markup(header: bytes) -> bool:
    sample = header[:256].lstrip().lower()
    return sample.startswith((b"<svg", b"<?xml", b"<html", b"<!doctype", b"<script"))


def generate_storage_key(purpose: str, extension: str) -> str:
    if purpose not in UPLOAD_POLICIES:
        raise StorageError("نوع فایل نامعتبر است.", status_code=400, code="invalid_file_purpose")
    now = datetime.now(timezone.utc)
    clean_ext = extension.lower()
    return f"{purpose}/{now.year:04d}/{now.month:02d}/{uuid.uuid4().hex}{clean_ext}"


def validate_upload(
    *,
    purpose: str,
    filename: str,
    declared_mime_type: str,
    content: bytes,
) -> ValidatedUpload:
    """Validate upload size, extension, declared MIME, and magic bytes."""
    policy = UPLOAD_POLICIES.get(str(purpose or "").strip())
    if policy is None:
        raise StorageError("نوع فایل ارسالی پشتیبانی نمی‌شود.", status_code=400, code="invalid_file_purpose")

    if not isinstance(content, (bytes, bytearray)) or len(content) == 0:
        raise StorageError("فایل ارسالی خالی است.", status_code=400, code="empty_file")

    size = len(content)
    if size > policy.max_bytes:
        max_mb = max(1, policy.max_bytes // (1024 * 1024))
        raise StorageError(
            f"حجم فایل نباید بیشتر از {max_mb} مگابایت باشد.",
            status_code=413,
            code="file_too_large",
        )

    safe_name = sanitize_original_filename(filename)
    ext = PurePosixPath(safe_name).suffix.lower()
    if ext in DISALLOWED_EXTENSIONS:
        raise StorageError("پسوند این فایل به دلایل امنیتی مجاز نیست.", status_code=400, code="disallowed_extension")

    raw_mime = str(declared_mime_type or "").split(";", 1)[0].strip().lower()
    if raw_mime not in policy.allowed_mime_types:
        raise StorageError("فرمت فایل مجاز نیست.", status_code=400, code="unsupported_mime_type")

    header = bytes(content[:256])
    if _looks_like_text_markup(header):
        raise StorageError("محتوای فایل مجاز نیست.", status_code=400, code="disallowed_content")

    detected = _detect_magic_mime(header)
    if detected is None or detected != raw_mime:
        raise StorageError(
            "محتوای واقعی فایل با فرمت اعلام‌شده مطابقت ندارد.",
            status_code=400,
            code="mime_signature_mismatch",
        )

    canonical_ext = policy.allowed_mime_types[detected]
    allowed_exts = {canonical_ext}
    if detected == "image/jpeg":
        allowed_exts.add(".jpeg")
    if ext and ext not in allowed_exts:
        raise StorageError(
            "پسوند فایل با نوع واقعی آن مطابقت ندارد.",
            status_code=400,
            code="extension_mime_mismatch",
        )

    return ValidatedUpload(
        purpose=policy.purpose,
        original_filename=safe_name,
        storage_key=generate_storage_key(policy.purpose, canonical_ext),
        mime_type=detected,
        size_bytes=size,
        is_private=policy.always_private,
        sha256_hex=hashlib.sha256(content).hexdigest(),
    )


def can_access_stored_file(
    *,
    is_private: bool,
    owner_user_id: str | None,
    requester_user_id: str | None,
    requester_role: str | None,
) -> bool:
    """Strict access control check for stored files.

    Private evidence/management documents are ONLY accessible to their uploader
    or Super Admin / Sub Admin reviewers.
    """
    if not is_private:
        return True
    if not requester_user_id:
        return False
    if requester_role in {"super_admin", "sub_admin"}:
        return True
    return bool(owner_user_id and str(owner_user_id) == str(requester_user_id))


class UnconfiguredStorageBackend:
    """Honest disabled storage backend when Object Storage credentials are absent."""

    name = "unconfigured"
    configured = False

    def has_public_base_url(self) -> bool:
        return False

    def ensure_upload_available(self) -> None:
        raise StorageError(
            "زیرساخت ذخیره‌سازی امن فایل (Object Storage) هنوز پیکربندی نشده است؛ بارگذاری فایل در حال حاضر غیرفعال است.",
            status_code=501,
            code="storage_not_configured",
        )

    def put_object(self, *, upload: ValidatedUpload, content: bytes) -> StoredObjectResult:
        del upload, content
        self.ensure_upload_available()
        raise AssertionError("unreachable")

    def delete_object(self, *, storage_key: str) -> None:
        del storage_key
        raise StorageError(
            "زیرساخت ذخیره‌سازی امن فایل پیکربندی نشده است.",
            status_code=501,
            code="storage_not_configured",
        )

    def generate_access_url(
        self,
        *,
        storage_key: str,
        is_private: bool,
        expires_in_seconds: int = 300,
    ) -> str:
        del storage_key, is_private, expires_in_seconds
        raise StorageError(
            "زیرساخت ذخیره‌سازی امن فایل پیکربندی نشده است.",
            status_code=501,
            code="storage_not_configured",
        )


_PRIVATE_PURPOSE_PREFIXES: tuple[str, ...] = tuple(
    f"{purpose}/" for purpose, policy in UPLOAD_POLICIES.items() if policy.always_private
)


def _validate_storage_key(storage_key: str, *, is_private: bool | None = None) -> str:
    raw = str(storage_key or "")
    if not raw or raw != raw.strip() or "\x00" in raw or "\\" in raw:
        raise StorageError("کلید فایل نامعتبر است.", status_code=400, code="invalid_storage_key")
    if any(ord(ch) < 32 for ch in raw):
        raise StorageError("کلید فایل نامعتبر است.", status_code=400, code="invalid_storage_key")
    clean_key = raw.lstrip("/")
    if not clean_key or ".." in PurePosixPath(clean_key).parts:
        raise StorageError("کلید فایل نامعتبر است.", status_code=400, code="invalid_storage_key")
    if is_private is False and clean_key.startswith(_PRIVATE_PURPOSE_PREFIXES):
        raise StorageError(
            "دسترسی عمومی به فایل‌های محرمانه مجاز نیست.",
            status_code=403,
            code="private_object_access_denied",
        )
    return clean_key


def _sigv4_hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _is_valid_http_url(url: str) -> bool:
    if not url:
        return False
    parsed = urllib.parse.urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


class S3CompatibleStorageBackend:
    """Environment-driven S3-compatible object storage adapter (MinIO / Arvan / S3).

    Provides AWS SigV4 presigned URL generation without requiring third-party SDKs,
    and requires an injected/configured client (or installed ``boto3``) for live
    PUT/DELETE operations.
    """

    name = "s3"

    def __init__(
        self,
        *,
        endpoint: str,
        bucket: str,
        access_key_id: str,
        secret_access_key: str,
        region: str = "us-east-1",
        public_base_url: str = "",
        use_ssl: bool = True,
        send_acl: bool = False,
        client: object | None = None,
    ) -> None:
        self.endpoint = str(endpoint or "").strip().rstrip("/")
        self.bucket = str(bucket or "").strip()
        self.access_key_id = str(access_key_id or "").strip()
        self.secret_access_key = str(secret_access_key or "").strip()
        self.region = str(region or "us-east-1").strip()
        raw_public = str(public_base_url or "").strip().rstrip("/")
        self.public_base_url = raw_public if _is_valid_http_url(raw_public) else ""
        self.use_ssl = bool(use_ssl)
        self.send_acl = bool(send_acl)
        self._client = client
        endpoint_valid = _is_valid_http_url(self.endpoint)
        self.configured = bool(
            endpoint_valid and self.bucket and self.access_key_id and self.secret_access_key
        )

    def has_public_base_url(self) -> bool:
        return bool(self.public_base_url)

    def ensure_upload_available(self) -> None:
        self._get_client()

    def _get_client(self) -> object:
        if not self.configured:
            raise StorageError(
                "پیکربندی Object Storage کامل نیست.",
                status_code=501,
                code="storage_not_configured",
            )
        if self._client is not None:
            return self._client
        try:
            import boto3  # type: ignore[import-not-found]
        except ImportError as exc:
            raise StorageError(
                "کتابخانه boto3 برای اتصال به Object Storage در این محیط نصب نشده است.",
                status_code=501,
                code="storage_sdk_unavailable",
            ) from exc
        self._client = boto3.client(
            "s3",
            endpoint_url=self.endpoint,
            aws_access_key_id=self.access_key_id,
            aws_secret_access_key=self.secret_access_key,
            region_name=self.region,
            use_ssl=self.use_ssl,
        )
        return self._client

    def put_object(self, *, upload: ValidatedUpload, content: bytes) -> StoredObjectResult:
        clean_key = _validate_storage_key(upload.storage_key, is_private=upload.is_private)
        client = self._get_client()
        put_kwargs: dict[str, object] = {
            "Bucket": self.bucket,
            "Key": clean_key,
            "Body": content,
            "ContentType": upload.mime_type,
            "Metadata": {
                "purpose": upload.purpose,
                "sha256": upload.sha256_hex,
            },
        }
        # Only pass ACL when explicitly enabled; modern S3 BucketOwnerEnforced buckets reject ACL headers.
        if self.send_acl:
            put_kwargs["ACL"] = "private" if upload.is_private else "public-read"
        try:
            res = client.put_object(**put_kwargs)  # type: ignore[attr-defined]
        except StorageError:
            raise
        except Exception as exc:
            logger.error("SPORTLINK object storage PUT failed purpose=%s error_type=%s", upload.purpose, type(exc).__name__)
            raise StorageError(
                "بارگذاری فایل در سرویس ذخیره‌سازی ناموفق بود.",
                status_code=502,
                code="storage_upstream_error",
            ) from exc
        etag = str(res.get("ETag", "")).strip('"') if isinstance(res, dict) else None
        public_url = None
        if not upload.is_private and self.public_base_url:
            public_url = self.generate_access_url(storage_key=clean_key, is_private=False)
        return StoredObjectResult(
            storage_key=clean_key,
            public_url=public_url,
            is_private=upload.is_private,
            etag=etag or None,
        )

    def delete_object(self, *, storage_key: str) -> None:
        clean_key = _validate_storage_key(storage_key)
        client = self._get_client()
        try:
            client.delete_object(Bucket=self.bucket, Key=clean_key)  # type: ignore[attr-defined]
        except StorageError:
            raise
        except Exception as exc:
            logger.error("SPORTLINK object storage DELETE failed error_type=%s", type(exc).__name__)
            raise StorageError(
                "حذف فایل از سرویس ذخیره‌سازی ناموفق بود.",
                status_code=502,
                code="storage_upstream_error",
            ) from exc

    def generate_access_url(
        self,
        *,
        storage_key: str,
        is_private: bool,
        expires_in_seconds: int = 300,
    ) -> str:
        if not self.configured:
            raise StorageError(
                "پیکربندی Object Storage کامل نیست.",
                status_code=501,
                code="storage_not_configured",
            )
        clean_key = _validate_storage_key(storage_key, is_private=is_private)

        if not is_private and self.public_base_url:
            return f"{self.public_base_url}/{urllib.parse.quote(clean_key, safe='/-_.~')}"

        # AWS SigV4 presigned GET URL (works with S3, MinIO, Arvan, R2 without SDK overhead)
        ttl = max(60, min(int(expires_in_seconds), 3600))
        parsed = urllib.parse.urlparse(self.endpoint)
        host = parsed.netloc
        scheme = parsed.scheme or ("https" if self.use_ssl else "http")
        base_path = parsed.path.rstrip("/")
        now = datetime.now(timezone.utc)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        scope = f"{date_stamp}/{self.region}/s3/aws4_request"
        path_segments = [
            *(urllib.parse.quote(p, safe="-_.~") for p in base_path.split("/") if p),
            urllib.parse.quote(self.bucket, safe="-_.~"),
            *(urllib.parse.quote(p, safe="-_.~") for p in clean_key.split("/")),
        ]
        canonical_uri = "/" + "/".join(path_segments)
        query_params = [
            ("X-Amz-Algorithm", "AWS4-HMAC-SHA256"),
            ("X-Amz-Credential", f"{self.access_key_id}/{scope}"),
            ("X-Amz-Date", amz_date),
            ("X-Amz-Expires", str(ttl)),
            ("X-Amz-SignedHeaders", "host"),
        ]
        canonical_qs = "&".join(
            f"{urllib.parse.quote(k, safe='-_.~')}={urllib.parse.quote(v, safe='-_.~')}"
            for k, v in sorted(query_params)
        )
        canonical_request = "\n".join(
            [
                "GET",
                canonical_uri,
                canonical_qs,
                f"host:{host}\n",
                "host",
                "UNSIGNED-PAYLOAD",
            ]
        )
        string_to_sign = "\n".join(
            [
                "AWS4-HMAC-SHA256",
                amz_date,
                scope,
                hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
            ]
        )
        k_date = _sigv4_hmac(("AWS4" + self.secret_access_key).encode("utf-8"), date_stamp)
        k_region = _sigv4_hmac(k_date, self.region)
        k_service = _sigv4_hmac(k_region, "s3")
        k_signing = _sigv4_hmac(k_service, "aws4_request")
        signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{scheme}://{host}{canonical_uri}?{canonical_qs}&X-Amz-Signature={signature}"


def build_storage_backend(env: Mapping[str, str]) -> StorageBackend:
    endpoint = (env.get("OBJECT_STORAGE_ENDPOINT") or "").strip()
    bucket = (env.get("OBJECT_STORAGE_BUCKET") or "").strip()
    access_key = (env.get("OBJECT_STORAGE_ACCESS_KEY_ID") or "").strip()
    secret_key = (env.get("OBJECT_STORAGE_SECRET_ACCESS_KEY") or "").strip()
    region = (env.get("OBJECT_STORAGE_REGION") or "us-east-1").strip()
    public_base = (env.get("OBJECT_STORAGE_PUBLIC_BASE_URL") or "").strip()
    use_ssl_raw = (env.get("OBJECT_STORAGE_USE_SSL") or "true").strip().lower()
    use_ssl = use_ssl_raw not in {"0", "false", "no", "off"}
    send_acl_raw = (env.get("OBJECT_STORAGE_SEND_ACL") or "false").strip().lower()
    send_acl = send_acl_raw in {"1", "true", "yes", "on"}

    if not (endpoint and bucket and access_key and secret_key):
        return UnconfiguredStorageBackend()

    return S3CompatibleStorageBackend(
        endpoint=endpoint,
        bucket=bucket,
        access_key_id=access_key,
        secret_access_key=secret_key,
        region=region,
        public_base_url=public_base,
        use_ssl=use_ssl,
        send_acl=send_acl,
    )


def get_storage_backend() -> StorageBackend:
    try:
        from django.conf import settings

        env_map: dict[str, str] = {
            "OBJECT_STORAGE_ENDPOINT": str(getattr(settings, "OBJECT_STORAGE_ENDPOINT", "")),
            "OBJECT_STORAGE_BUCKET": str(getattr(settings, "OBJECT_STORAGE_BUCKET", "")),
            "OBJECT_STORAGE_ACCESS_KEY_ID": str(getattr(settings, "OBJECT_STORAGE_ACCESS_KEY_ID", "")),
            "OBJECT_STORAGE_SECRET_ACCESS_KEY": str(getattr(settings, "OBJECT_STORAGE_SECRET_ACCESS_KEY", "")),
            "OBJECT_STORAGE_REGION": str(getattr(settings, "OBJECT_STORAGE_REGION", "us-east-1")),
            "OBJECT_STORAGE_PUBLIC_BASE_URL": str(getattr(settings, "OBJECT_STORAGE_PUBLIC_BASE_URL", "")),
            "OBJECT_STORAGE_USE_SSL": "true" if getattr(settings, "OBJECT_STORAGE_USE_SSL", True) else "false",
            "OBJECT_STORAGE_SEND_ACL": "true" if getattr(settings, "OBJECT_STORAGE_SEND_ACL", False) else "false",
        }
        return build_storage_backend(env_map)
    except Exception:
        return build_storage_backend(os.environ)
