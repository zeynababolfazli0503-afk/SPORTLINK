"""Django settings for SPORTLINK backend.

Strict database preservation contract:
- Connects to the existing PostgreSQL schema managed by `db/migrations/*.sql`.
- All ORM models for existing tables use `managed = False`.
- `MIGRATION_MODULES` disables Django schema migrations (`migrate` / `makemigrations`)
  so no built-in Django tables (`django_session`, `auth_group`, `auth_permission`,
  `django_content_type`, etc.) are ever created.
"""

from __future__ import annotations

import os
from pathlib import Path

from config.env_validation import build_cache_config, validate_env_config
from config.logging_config import build_logging_config

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BASE_DIR.parent

try:
    from dotenv import load_dotenv

    dotenv_path = PROJECT_ROOT / ".env"
    if dotenv_path.is_file():
        load_dotenv(dotenv_path=dotenv_path, override=False)
except ImportError:
    pass

ENV_CONFIG = validate_env_config(os.environ)

SECRET_KEY = ENV_CONFIG.secret_key
DEBUG = ENV_CONFIG.debug
ALLOWED_HOSTS = list(ENV_CONFIG.allowed_hosts)
OTP_DELIVERY_MODE = ENV_CONFIG.otp_delivery_mode
SMS_PROVIDER = ENV_CONFIG.sms_provider
SMS_API_URL = ENV_CONFIG.sms_api_url
SMS_API_KEY = ENV_CONFIG.sms_api_key
SMS_SENDER_LINE = ENV_CONFIG.sms_sender_line
SMS_TIMEOUT_SECONDS = ENV_CONFIG.sms_timeout_seconds
SMS_AUTH_MODE = ENV_CONFIG.sms_auth_mode
SMS_AUTH_HEADER_NAME = ENV_CONFIG.sms_auth_header_name
SMS_PAYLOAD_MODE = ENV_CONFIG.sms_payload_mode
SMS_SUCCESS_FIELD = ENV_CONFIG.sms_success_field
SMS_MAX_RETRIES = ENV_CONFIG.sms_max_retries

OBJECT_STORAGE_ENDPOINT = ENV_CONFIG.object_storage_endpoint
OBJECT_STORAGE_BUCKET = ENV_CONFIG.object_storage_bucket
OBJECT_STORAGE_ACCESS_KEY_ID = ENV_CONFIG.object_storage_access_key_id
OBJECT_STORAGE_SECRET_ACCESS_KEY = ENV_CONFIG.object_storage_secret_access_key
OBJECT_STORAGE_REGION = ENV_CONFIG.object_storage_region
OBJECT_STORAGE_PUBLIC_BASE_URL = ENV_CONFIG.object_storage_public_base_url
OBJECT_STORAGE_USE_SSL = ENV_CONFIG.object_storage_use_ssl
OBJECT_STORAGE_SEND_ACL = ENV_CONFIG.object_storage_send_acl
AVATAR_STORAGE_CONFIGURED = ENV_CONFIG.object_storage_configured
CLUB_IMAGE_STORAGE_CONFIGURED = ENV_CONFIG.object_storage_configured

CACHES = build_cache_config(ENV_CONFIG)

# Installed apps exclude `django.contrib.admin` and custom migrations.
# `django.contrib.contenttypes` is included only to satisfy `django.contrib.auth`'s
# internal model registry import; migrations are completely disabled below and
# `User` does not use `PermissionsMixin` or query `auth_permission`/`django_content_type`.
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "rest_framework",
    "apps.core",
    "apps.accounts.apps.AccountsConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": False,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": ENV_CONFIG.pg_database,
        "USER": ENV_CONFIG.pg_user,
        "PASSWORD": ENV_CONFIG.pg_password,
        "HOST": ENV_CONFIG.pg_host,
        "PORT": str(ENV_CONFIG.pg_port),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            "options": f"-c TimeZone={ENV_CONFIG.timezone}",
            "client_encoding": "UTF8",
            "sslmode": "require" if ENV_CONFIG.pg_ssl else "prefer",
        },
    }
}

# Disable Django's built-in migration system for all apps to protect the 30 SQL tables.
MIGRATION_MODULES = {
    "admin": None,
    "auth": None,
    "contenttypes": None,
    "sessions": None,
    "core": None,
    "accounts": None,
}

# Custom User model & authentication backend
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = [
    "apps.accounts.backends.SportlinkAuthBackend",
]

# Silence `auth.E003` / `auth.W004` because `users.mobile` intentionally uses a partial unique index
# (`WHERE deleted_at IS NULL`) instead of a table-wide `UNIQUE` constraint so soft-deleted
# users can re-register cleanly.
SILENCED_SYSTEM_CHECKS = [
    "auth.E003",
    "auth.W004",
]

# Compatible with existing Node.js `crypto.scryptSync` password hashes in `db/ids.ts`
PASSWORD_HASHERS = [
    "apps.accounts.hashers.ScryptNodePasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

# Custom session engine backed directly by existing `user_sessions` table
SESSION_ENGINE = "apps.accounts.session_store"
SESSION_COOKIE_NAME = "sportlink_sessionid"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = not DEBUG
SESSION_SAVE_EVERY_REQUEST = False

# Cookie-based CSRF (MUST NOT use `CSRF_USE_SESSIONS=True` because `user_sessions.user_id` is NOT NULL)
CSRF_USE_SESSIONS = False
CSRF_COOKIE_NAME = "sportlink_csrftoken"
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = not DEBUG
def build_csrf_trusted_origins(debug: bool, allowed_hosts: list[str] | tuple[str, ...]) -> list[str]:
    """Build CSRF trusted origins for the actual development/production hosts."""
    origins: list[str] = []
    if debug:
        origins.extend(
            [
                "http://localhost:3000",
                "http://127.0.0.1:3000",
                "http://localhost:3001",
                "http://127.0.0.1:3001",
                "http://localhost:8000",
                "http://127.0.0.1:8000",
            ]
        )
    for host in allowed_hosts:
        cleaned = host.strip()
        if not cleaned or cleaned in {"localhost", "127.0.0.1", "*"}:
            continue
        if cleaned.startswith("."):
            origins.append(f"https://*{cleaned}")
        else:
            origins.append(f"https://{cleaned}")
    return origins


CSRF_TRUSTED_ORIGINS = build_csrf_trusted_origins(DEBUG, ALLOWED_HOSTS)

# Baseline HTTP security headers
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
X_FRAME_OPTIONS = "DENY"

# Enable proxy HTTPS detection and HSTS ONLY in production when explicitly behind a
# trusted reverse proxy (Nginx/Caddy) configured to overwrite/strip client X-Forwarded-Proto.
if not DEBUG:
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

if not DEBUG and ENV_CONFIG.trust_proxy_ssl:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Internationalization & Timezone
LANGUAGE_CODE = "fa-ir"
TIME_ZONE = ENV_CONFIG.timezone
USE_I18N = True
USE_TZ = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.AllowAny",
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "EXCEPTION_HANDLER": "config.exceptions.sportlink_exception_handler",
}

LOGGING = build_logging_config(debug=DEBUG)
