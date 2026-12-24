"""Fail-safe environment validation for SPORTLINK Django configuration."""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from typing import Mapping
from urllib.parse import urlparse

try:
    from django.core.exceptions import ImproperlyConfigured as _ConfigBaseError
except ImportError:
    class _ConfigBaseError(RuntimeError):  # type: ignore[no-redef]
        """Fallback error when Django is not installed in a stdlib-only check."""


class ConfigValidationError(_ConfigBaseError):
    """Raised when required configuration or production secrets are missing/invalid."""


_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off"}
_DISALLOWED_PLACEHOLDER_SECRETS = {
    "changeme",
    "change-me",
    "secret",
    "django-insecure",
    "your-secret-key",
    "replace-me",
}
_SMS_AUTH_MODES = {"bearer", "x_api_key", "both", "custom"}
_SMS_PAYLOAD_MODES = {"generic"}
_HTTP_HEADER_TOKEN_RE = re.compile(r"^[A-Za-z0-9-]+$")
_JSON_FIELD_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,63}$")


def parse_bool(raw: str | None, *, default: bool = False) -> bool:
    if raw is None or not raw.strip():
        return default
    normalized = raw.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise ConfigValidationError(f"Invalid boolean configuration value: {raw!r}")


def _validate_cache_url(cache_backend: str, cache_url: str) -> None:
    if cache_backend == "redis":
        parsed = urlparse(cache_url)
        if parsed.scheme not in {"redis", "rediss", "unix"}:
            raise ConfigValidationError(
                "CACHE_URL for Redis must use redis://, rediss://, or unix:// scheme."
            )
        if parsed.scheme in {"redis", "rediss"} and not parsed.hostname:
            raise ConfigValidationError(
                "CACHE_URL for Redis must include a valid host."
            )
        if parsed.scheme == "unix" and not parsed.path:
            raise ConfigValidationError(
                "CACHE_URL for Redis unix socket must include a socket path."
            )
    elif cache_backend == "memcached":
        entries = [part.strip() for part in cache_url.split(",") if part.strip()]
        if not entries:
            raise ConfigValidationError(
                "CACHE_URL for Memcached must contain at least one host:port entry."
            )
        for entry in entries:
            if entry.startswith("/") or entry.startswith("unix:"):
                continue
            if ":" not in entry:
                raise ConfigValidationError(
                    f"CACHE_URL entry for Memcached must be host:port, got {entry!r}."
                )
            host, raw_port = entry.rsplit(":", 1)
            if not host.strip():
                raise ConfigValidationError(
                    f"CACHE_URL entry for Memcached is missing host: {entry!r}."
                )
            try:
                port = int(raw_port)
            except ValueError as exc:
                raise ConfigValidationError(
                    f"CACHE_URL port for Memcached must be an integer, got {raw_port!r}."
                ) from exc
            if not (1 <= port <= 65535):
                raise ConfigValidationError(
                    f"CACHE_URL port for Memcached must be between 1 and 65535, got {port}."
                )


@dataclass(frozen=True)
class ValidatedEnvConfig:
    debug: bool
    secret_key: str
    allowed_hosts: tuple[str, ...]
    pg_host: str
    pg_port: int
    pg_database: str
    pg_user: str
    pg_password: str
    pg_ssl: bool
    timezone: str
    otp_delivery_mode: str
    trust_proxy_ssl: bool
    cache_backend: str = "locmem"
    cache_url: str = ""
    cache_key_prefix: str = "sportlink"
    require_shared_cache: bool = False
    sms_provider: str = ""
    sms_api_url: str = ""
    sms_api_key: str = ""
    sms_sender_line: str = ""
    sms_timeout_seconds: float = 8.0
    sms_auth_mode: str = "bearer"
    sms_auth_header_name: str = ""
    sms_payload_mode: str = "generic"
    sms_success_field: str = ""
    sms_max_retries: int = 0
    object_storage_endpoint: str = ""
    object_storage_bucket: str = ""
    object_storage_access_key_id: str = ""
    object_storage_secret_access_key: str = ""
    object_storage_region: str = "us-east-1"
    object_storage_public_base_url: str = ""
    object_storage_use_ssl: bool = True
    object_storage_send_acl: bool = False

    @property
    def object_storage_configured(self) -> bool:
        if not (
            self.object_storage_endpoint
            and self.object_storage_bucket
            and self.object_storage_access_key_id
            and self.object_storage_secret_access_key
        ):
            return False
        parsed = urlparse(self.object_storage_endpoint)
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def build_cache_config(config: ValidatedEnvConfig) -> dict[str, dict[str, object]]:
    """Build Django CACHES dict for LocMem (dev), Redis, or Memcached."""
    prefix = config.cache_key_prefix or "sportlink"
    if config.cache_backend == "redis":
        return {
            "default": {
                "BACKEND": "django.core.cache.backends.redis.RedisCache",
                "LOCATION": config.cache_url,
                "KEY_PREFIX": prefix,
                "TIMEOUT": 900,
            }
        }
    if config.cache_backend == "memcached":
        return {
            "default": {
                "BACKEND": "django.core.cache.backends.memcached.PyMemcacheCache",
                "LOCATION": config.cache_url,
                "KEY_PREFIX": prefix,
                "TIMEOUT": 900,
            }
        }
    return {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": f"{prefix}-locmem",
            "KEY_PREFIX": prefix,
            "TIMEOUT": 900,
        }
    }


def validate_env_config(env: Mapping[str, str]) -> ValidatedEnvConfig:
    """Validate runtime configuration.

    Production (`DJANGO_DEBUG=false` or omitted) fails safely if `DJANGO_SECRET_KEY`,
    `DJANGO_ALLOWED_HOSTS`, required PostgreSQL credentials (`PGHOST`, `PGDATABASE`,
    `PGUSER`, `PGPASSWORD`), or a shared cache backend (`redis`/`memcached`) are missing
    or insecure.
    """
    debug = parse_bool(env.get("DJANGO_DEBUG"), default=False)
    trust_proxy_ssl = parse_bool(env.get("DJANGO_TRUST_PROXY_SSL"), default=False)

    raw_secret = (env.get("DJANGO_SECRET_KEY") or "").strip()
    if not debug:
        if not raw_secret:
            raise ConfigValidationError(
                "DJANGO_SECRET_KEY is required when DJANGO_DEBUG is false."
            )
        if len(raw_secret) < 32:
            raise ConfigValidationError(
                "DJANGO_SECRET_KEY must be at least 32 characters in production."
            )
        if (
            raw_secret.lower() in _DISALLOWED_PLACEHOLDER_SECRETS
            or raw_secret.lower().startswith("django-insecure")
        ):
            raise ConfigValidationError(
                "DJANGO_SECRET_KEY cannot use a placeholder or django-insecure value in production."
            )
        secret_key = raw_secret
    else:
        secret_key = raw_secret or secrets.token_urlsafe(48)

    raw_hosts = (env.get("DJANGO_ALLOWED_HOSTS") or "").strip()
    if raw_hosts:
        allowed_hosts = tuple(h.strip() for h in raw_hosts.split(",") if h.strip())
    elif debug:
        allowed_hosts = ("localhost", "127.0.0.1")
    else:
        raise ConfigValidationError(
            "DJANGO_ALLOWED_HOSTS must be explicitly configured when DJANGO_DEBUG is false."
        )

    if not debug and "*" in allowed_hosts:
        raise ConfigValidationError(
            "Wildcard '*' in DJANGO_ALLOWED_HOSTS is not permitted in production."
        )

    pg_host = (env.get("PGHOST") or ("" if not debug else "localhost")).strip()
    pg_database = (env.get("PGDATABASE") or ("" if not debug else "sportlink")).strip()
    pg_user = (env.get("PGUSER") or ("" if not debug else "sportlink_app")).strip()
    pg_password = env.get("PGPASSWORD") or ""

    if not debug:
        missing = [
            name
            for name, val in (
                ("PGHOST", pg_host),
                ("PGDATABASE", pg_database),
                ("PGUSER", pg_user),
                ("PGPASSWORD", pg_password),
            )
            if not val.strip()
        ]
        if missing:
            raise ConfigValidationError(
                f"Missing required PostgreSQL environment variables for production: {', '.join(missing)}"
            )

    raw_port = (env.get("PGPORT") or "5432").strip()
    try:
        pg_port = int(raw_port)
    except ValueError as exc:
        raise ConfigValidationError(f"PGPORT must be an integer, got {raw_port!r}") from exc
    if not (1 <= pg_port <= 65535):
        raise ConfigValidationError(f"PGPORT must be between 1 and 65535, got {pg_port}")

    pg_ssl = parse_bool(env.get("PGSSL"), default=False)

    timezone = (env.get("APP_TIMEZONE") or "Asia/Tehran").strip()
    if timezone != "Asia/Tehran":
        raise ConfigValidationError(
            f"APP_TIMEZONE must be 'Asia/Tehran' for SPORTLINK, got {timezone!r}"
        )

    otp_delivery_mode = (env.get("OTP_DELIVERY_MODE") or ("console" if debug else "sms")).strip().lower()
    if otp_delivery_mode not in {"console", "sms"}:
        raise ConfigValidationError(
            f"OTP_DELIVERY_MODE must be 'console' or 'sms', got {otp_delivery_mode!r}"
        )

    # Shared cache configuration for multi-worker rate limiting.
    # Production (DJANGO_DEBUG=false) requires a shared cache by default so it never
    # silently falls back to process-local LocMemCache.
    cache_backend = (env.get("CACHE_BACKEND") or "locmem").strip().lower()
    if cache_backend not in {"locmem", "redis", "memcached"}:
        raise ConfigValidationError(
            f"CACHE_BACKEND must be 'locmem', 'redis', or 'memcached', got {cache_backend!r}"
        )
    cache_url = (env.get("CACHE_URL") or "").strip()
    cache_key_prefix = (env.get("CACHE_KEY_PREFIX") or "sportlink").strip() or "sportlink"
    require_shared_cache = parse_bool(env.get("REQUIRE_SHARED_CACHE"), default=not debug)

    if cache_backend in {"redis", "memcached"}:
        if not cache_url:
            raise ConfigValidationError(
                f"CACHE_URL is required when CACHE_BACKEND is {cache_backend!r}."
            )
        _validate_cache_url(cache_backend, cache_url)
    if require_shared_cache and cache_backend == "locmem":
        raise ConfigValidationError(
            "Shared cache is required when DJANGO_DEBUG is false or REQUIRE_SHARED_CACHE is true; "
            "set CACHE_BACKEND to 'redis' or 'memcached' with a valid CACHE_URL."
        )

    # SMS provider configuration (credentials remain strictly env-based)
    sms_provider = (env.get("SMS_PROVIDER") or "").strip().lower()
    sms_api_url = (env.get("SMS_API_URL") or "").strip()
    sms_api_key = (env.get("SMS_API_KEY") or "").strip()
    sms_sender_line = (env.get("SMS_SENDER_LINE") or "").strip()
    raw_sms_timeout = (env.get("SMS_TIMEOUT_SECONDS") or "8").strip()
    try:
        sms_timeout_seconds = float(raw_sms_timeout)
    except ValueError as exc:
        raise ConfigValidationError(
            f"SMS_TIMEOUT_SECONDS must be numeric, got {raw_sms_timeout!r}"
        ) from exc
    if not (1.0 <= sms_timeout_seconds <= 30.0):
        raise ConfigValidationError("SMS_TIMEOUT_SECONDS must be between 1 and 30.")

    sms_auth_mode = (env.get("SMS_AUTH_MODE") or "bearer").strip().lower()
    if sms_auth_mode not in _SMS_AUTH_MODES:
        raise ConfigValidationError(
            f"SMS_AUTH_MODE must be one of {sorted(_SMS_AUTH_MODES)}, got {sms_auth_mode!r}"
        )
    sms_auth_header_name = (env.get("SMS_AUTH_HEADER_NAME") or "").strip()
    if sms_auth_mode == "custom":
        if not sms_auth_header_name or not _HTTP_HEADER_TOKEN_RE.match(sms_auth_header_name):
            raise ConfigValidationError(
                "SMS_AUTH_HEADER_NAME must be a valid HTTP header name when SMS_AUTH_MODE is 'custom'."
            )
    elif sms_auth_header_name and not _HTTP_HEADER_TOKEN_RE.match(sms_auth_header_name):
        raise ConfigValidationError("SMS_AUTH_HEADER_NAME contains invalid characters.")

    sms_payload_mode = (env.get("SMS_PAYLOAD_MODE") or "generic").strip().lower()
    if sms_payload_mode not in _SMS_PAYLOAD_MODES:
        raise ConfigValidationError(
            f"SMS_PAYLOAD_MODE must be one of {sorted(_SMS_PAYLOAD_MODES)}, got {sms_payload_mode!r}"
        )
    sms_success_field = (env.get("SMS_SUCCESS_FIELD") or "").strip()
    if sms_success_field and not _JSON_FIELD_NAME_RE.match(sms_success_field):
        raise ConfigValidationError("SMS_SUCCESS_FIELD must be a valid JSON field identifier.")

    raw_sms_retries = (env.get("SMS_MAX_RETRIES") or "0").strip()
    try:
        sms_max_retries = int(raw_sms_retries)
    except ValueError as exc:
        raise ConfigValidationError(
            f"SMS_MAX_RETRIES must be an integer, got {raw_sms_retries!r}"
        ) from exc
    if not (0 <= sms_max_retries <= 2):
        raise ConfigValidationError("SMS_MAX_RETRIES must be between 0 and 2.")

    # Object Storage configuration (optional; honest 501 disabled when incomplete)
    object_storage_endpoint = (env.get("OBJECT_STORAGE_ENDPOINT") or "").strip()
    object_storage_bucket = (env.get("OBJECT_STORAGE_BUCKET") or "").strip()
    object_storage_access_key_id = (env.get("OBJECT_STORAGE_ACCESS_KEY_ID") or "").strip()
    object_storage_secret_access_key = (env.get("OBJECT_STORAGE_SECRET_ACCESS_KEY") or "").strip()
    object_storage_region = (env.get("OBJECT_STORAGE_REGION") or "us-east-1").strip()
    object_storage_public_base_url = (env.get("OBJECT_STORAGE_PUBLIC_BASE_URL") or "").strip()
    object_storage_use_ssl = parse_bool(env.get("OBJECT_STORAGE_USE_SSL"), default=True)
    object_storage_send_acl = parse_bool(env.get("OBJECT_STORAGE_SEND_ACL"), default=False)

    return ValidatedEnvConfig(
        debug=debug,
        secret_key=secret_key,
        allowed_hosts=allowed_hosts,
        pg_host=pg_host,
        pg_port=pg_port,
        pg_database=pg_database,
        pg_user=pg_user,
        pg_password=pg_password,
        pg_ssl=pg_ssl,
        timezone=timezone,
        otp_delivery_mode=otp_delivery_mode,
        trust_proxy_ssl=trust_proxy_ssl,
        cache_backend=cache_backend,
        cache_url=cache_url,
        cache_key_prefix=cache_key_prefix,
        require_shared_cache=require_shared_cache,
        sms_provider=sms_provider,
        sms_api_url=sms_api_url,
        sms_api_key=sms_api_key,
        sms_sender_line=sms_sender_line,
        sms_timeout_seconds=sms_timeout_seconds,
        sms_auth_mode=sms_auth_mode,
        sms_auth_header_name=sms_auth_header_name,
        sms_payload_mode=sms_payload_mode,
        sms_success_field=sms_success_field,
        sms_max_retries=sms_max_retries,
        object_storage_endpoint=object_storage_endpoint,
        object_storage_bucket=object_storage_bucket,
        object_storage_access_key_id=object_storage_access_key_id,
        object_storage_secret_access_key=object_storage_secret_access_key,
        object_storage_region=object_storage_region,
        object_storage_public_base_url=object_storage_public_base_url,
        object_storage_use_ssl=object_storage_use_ssl,
        object_storage_send_acl=object_storage_send_acl,
    )
