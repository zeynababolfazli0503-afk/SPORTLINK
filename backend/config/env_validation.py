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
        if raw_secret.lower() in _DISALLOWED_PLACEHOLDER_SECRETS:
            raise ConfigValidationError(
                "DJANGO_SECRET_KEY cannot use a placeholder value in production."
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
    )
