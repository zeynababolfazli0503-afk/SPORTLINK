"""Production-safe Django logging configuration with sensitive-data redaction.

Ensures passwords, OTP codes, authentication/CSRF/session tokens, API keys,
secrets, cookies, emails, and Iranian mobile numbers are never emitted to
application logs, including inside exception tracebacks.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Mapping

REDACTED = "[REDACTED]"
REDACTED_MOBILE = "[REDACTED_MOBILE]"
REDACTED_EMAIL = "[REDACTED_EMAIL]"

_SENSITIVE_KEY_NAMES: frozenset[str] = frozenset(
    {
        "password",
        "password_hash",
        "new_password",
        "old_password",
        "current_password",
        "confirm_password",
        "passwd",
        "pwd",
        "otp",
        "otp_code",
        "verification_code",
        "code",
        "token",
        "access_token",
        "refresh_token",
        "id_token",
        "auth_token",
        "sessionid",
        "session_id",
        "session_key",
        "sportlink_sessionid",
        "csrf",
        "csrftoken",
        "csrf_token",
        "sportlink_csrftoken",
        "x-csrftoken",
        "cookie",
        "set-cookie",
        "authorization",
        "api_key",
        "apikey",
        "x-api-key",
        "sms_api_key",
        "secret",
        "secret_key",
        "django_secret_key",
        "private_key",
        "pgpassword",
        "database_url",
        "object_storage_access_key_id",
        "object_storage_secret_access_key",
        "mobile",
        "phone",
        "phone_number",
        "email",
    }
)

_SENSITIVE_KEY_PATTERN = (
    r"(?:password_hash|new_password|old_password|current_password|confirm_password|"
    r"password|passwd|pwd|otp_code|otp|verification_code|code|"
    r"access_token|refresh_token|id_token|auth_token|token|"
    r"sportlink_sessionid|session_id|session_key|sessionid|"
    r"sportlink_csrftoken|x-csrftoken|csrf_token|csrftoken|csrf|"
    r"set-cookie|cookie|authorization|"
    r"sms_api_key|x-api-key|api_key|apikey|"
    r"django_secret_key|secret_key|private_key|secret|"
    r"pgpassword|object_storage_access_key_id|object_storage_secret_access_key|"
    r"phone_number|mobile|phone|email)"
)

_AUTH_SCHEME_RE = re.compile(
    r"(?i)\b(Bearer|Basic)\s+(?!\[REDACTED\])[A-Za-z0-9._~+/=-]+"
)
_JSON_KV_RE = re.compile(
    rf'(?i)(["\']?{_SENSITIVE_KEY_PATTERN}["\']?\s*[:=]\s*)(["\'])([^"\']*)(\2)'
)
_UNQUOTED_KV_RE = re.compile(
    rf'(?i)(\b{_SENSITIVE_KEY_PATTERN}\s*[:=]\s*)(?!["\'])(?!\[REDACTED\])([^\s,;\]\}}\)]+)'
)
_HEADER_COOKIE_RE = re.compile(
    r"(?im)^((?:set-cookie|cookie|authorization|x-api-key|x-csrftoken)\s*:\s*)(.+)$"
)
_MOBILE_RE = re.compile(r"(?<!\d)(?:\+?98[\s-]?|0)9\d{2}[\s-]?\d{3}[\s-]?\d{4}(?!\d)")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _is_sensitive_key(key: object) -> bool:
    if not isinstance(key, str):
        return False
    return key.strip().lower() in _SENSITIVE_KEY_NAMES


def redact_text(value: str) -> str:
    """Redact credentials, tokens, OTP codes, cookies, emails, and mobile numbers."""
    if not value:
        return value
    cleaned = _HEADER_COOKIE_RE.sub(rf"\1{REDACTED}", value)
    cleaned = _AUTH_SCHEME_RE.sub(rf"\1 {REDACTED}", cleaned)
    cleaned = _JSON_KV_RE.sub(rf"\1\2{REDACTED}\4", cleaned)
    cleaned = _UNQUOTED_KV_RE.sub(rf"\1{REDACTED}", cleaned)
    cleaned = _MOBILE_RE.sub(REDACTED_MOBILE, cleaned)
    cleaned = _EMAIL_RE.sub(REDACTED_EMAIL, cleaned)
    return cleaned


def redact_value(value: Any, *, key_hint: str | None = None) -> Any:
    """Recursively redact sensitive mapping entries and string values."""
    if key_hint is not None and _is_sensitive_key(key_hint):
        return REDACTED
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        return {
            k: (REDACTED if _is_sensitive_key(k) else redact_value(v))
            for k, v in value.items()
        }
    if isinstance(value, tuple):
        return tuple(redact_value(item) for item in value)
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    return value


class SensitiveDataFilter(logging.Filter):
    """Logging filter that scrubs sensitive values from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if record.args:
                if isinstance(record.args, Mapping):
                    record.args = {
                        k: (REDACTED if _is_sensitive_key(k) else redact_value(v))
                        for k, v in record.args.items()
                    }
                elif isinstance(record.args, tuple):
                    record.args = tuple(redact_value(arg) for arg in record.args)
                elif isinstance(record.args, list):
                    record.args = [redact_value(arg) for arg in record.args]
                elif isinstance(record.args, str):
                    record.args = redact_text(record.args)

                if isinstance(record.msg, str):
                    try:
                        # Format first with redacted args so key=value redaction never
                        # strips %s / %(name)s placeholders before interpolation.
                        record.msg = redact_text(record.getMessage())
                        record.args = ()
                    except Exception:
                        record.msg = redact_text(record.msg)
            elif isinstance(record.msg, str):
                record.msg = redact_text(record.msg)
            elif isinstance(record.msg, (Mapping, list, tuple)):
                record.msg = redact_value(record.msg)

            if record.exc_text:
                record.exc_text = redact_text(record.exc_text)
        except Exception:
            # Never break request handling because of log redaction.
            pass
        return True


class RedactingFormatter(logging.Formatter):
    """Formatter applying final-pass redaction to formatted messages and tracebacks."""

    def format(self, record: logging.LogRecord) -> str:
        formatted = super().format(record)
        return redact_text(formatted)


def build_logging_config(*, debug: bool = False) -> dict[str, Any]:
    """Return a Django LOGGING dict suitable for Gunicorn/systemd/journald."""
    app_level = "DEBUG" if debug else "INFO"
    request_level = "INFO" if debug else "WARNING"

    return {
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {
            "sensitive_data": {
                "()": "config.logging_config.SensitiveDataFilter",
            },
        },
        "formatters": {
            "production": {
                "()": "config.logging_config.RedactingFormatter",
                "format": "%(asctime)s %(levelname)s [%(name)s] %(message)s",
                "datefmt": "%Y-%m-%dT%H:%M:%S%z",
            },
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "stream": "ext://sys.stderr",
                "filters": ["sensitive_data"],
                "formatter": "production",
            },
        },
        "root": {
            "handlers": ["console"],
            "level": app_level,
        },
        "loggers": {
            "django": {
                "handlers": ["console"],
                "level": "INFO",
                "propagate": False,
            },
            "django.request": {
                "handlers": ["console"],
                "level": request_level,
                "propagate": False,
            },
            "django.security": {
                "handlers": ["console"],
                "level": "WARNING",
                "propagate": False,
            },
            "django.db.backends": {
                "handlers": ["console"],
                "level": "WARNING",
                "propagate": False,
            },
            "sportlink": {
                "handlers": ["console"],
                "level": app_level,
                "propagate": False,
            },
            "apps": {
                "handlers": ["console"],
                "level": app_level,
                "propagate": False,
            },
            "urllib3": {
                "handlers": ["console"],
                "level": "WARNING",
                "propagate": False,
            },
            "botocore": {
                "handlers": ["console"],
                "level": "WARNING",
                "propagate": False,
            },
        },
    }
