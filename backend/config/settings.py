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

from config.env_validation import validate_env_config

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
    origins.extend(
        f"https://{host}"
        for host in allowed_hosts
        if host not in {"localhost", "127.0.0.1", "*"}
    )
    return origins


CSRF_TRUSTED_ORIGINS = build_csrf_trusted_origins(DEBUG, ALLOWED_HOSTS)

# Enable proxy HTTPS detection ONLY in production when explicitly behind a trusted
# reverse proxy (Nginx/Caddy) configured to overwrite/strip client X-Forwarded-Proto.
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
