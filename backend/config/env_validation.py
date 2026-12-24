"""Fail-safe environment validation for SPORTLINK Django configuration."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Mapping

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


def parse_bool(raw: str | None, *, default: bool = False) -> bool:
    if raw is None or not raw.strip():
        return default
    normalized = raw.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise ConfigValidationError(f"Invalid boolean configuration value: {raw!r}")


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
    object_storage_endpoint: str = ""
    object_storage_bucket: str = ""
    object_storage_access_key_id: str = ""
    object_storage_secret_access_key: str = ""
    object_storage_region: str = "us-east-1"
    object_storage_public_base_url: str = ""
    object_storage_use_ssl: bool = True

    @property
    def object_storage_configured(self) -> bool:
        return bool(
            self.object_storage_endpoint
            and self.object_storage_bucket
            and self.object_storage_access_key_id
            and self.object_storage_secret_access_key
        )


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
    `DJANGO_ALLOWED_HOSTS`, or required PostgreSQL credentials (`PGHOST`, `PGDATABASE`,
    `PGUSER`, `PGPASSWORD`) are missing or insecure.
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

    # Shared cache configuration for multi-worker rate limiting
    cache_backend = (env.get("CACHE_BACKEND") or "locmem").strip().lower()
    if cache_backend not in {"locmem", "redis", "memcached"}:
        raise ConfigValidationError(
            f"CACHE_BACKEND must be 'locmem', 'redis', or 'memcached', got {cache_backend!r}"
        )
    cache_url = (env.get("CACHE_URL") or "").strip()
    cache_key_prefix = (env.get("CACHE_KEY_PREFIX") or "sportlink").strip() or "sportlink"
    require_shared_cache = parse_bool(env.get("REQUIRE_SHARED_CACHE"), default=False)

    if cache_backend in {"redis", "memcached"} and not cache_url:
        raise ConfigValidationError(
            f"CACHE_URL is required when CACHE_BACKEND is {cache_backend!r}."
        )
    if require_shared_cache and cache_backend == "locmem":
        raise ConfigValidationError(
            "REQUIRE_SHARED_CACHE is enabled, so CACHE_BACKEND must be 'redis' or 'memcached'."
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

    # Object Storage configuration (optional; honest 501 disabled when incomplete)
    object_storage_endpoint = (env.get("OBJECT_STORAGE_ENDPOINT") or "").strip()
    object_storage_bucket = (env.get("OBJECT_STORAGE_BUCKET") or "").strip()
    object_storage_access_key_id = (env.get("OBJECT_STORAGE_ACCESS_KEY_ID") or "").strip()
    object_storage_secret_access_key = (env.get("OBJECT_STORAGE_SECRET_ACCESS_KEY") or "").strip()
    object_storage_region = (env.get("OBJECT_STORAGE_REGION") or "us-east-1").strip()
    object_storage_public_base_url = (env.get("OBJECT_STORAGE_PUBLIC_BASE_URL") or "").strip()
    object_storage_use_ssl = parse_bool(env.get("OBJECT_STORAGE_USE_SSL"), default=True)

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
        object_storage_endpoint=object_storage_endpoint,
        object_storage_bucket=object_storage_bucket,
        object_storage_access_key_id=object_storage_access_key_id,
        object_storage_secret_access_key=object_storage_secret_access_key,
        object_storage_region=object_storage_region,
        object_storage_public_base_url=object_storage_public_base_url,
        object_storage_use_ssl=object_storage_use_ssl,
    )
