# SPORTLINK — Staging Integration & Acceptance Checklist

This checklist prepares an isolated staging environment for live Django/PostgreSQL, Redis/Memcached, SMS OTP, Object Storage, and Playwright E2E verification. **Never point these commands at a production database.**

## 1. Required Services
- PostgreSQL 15+ (isolated staging database initialized with `db/migrations/001..004.up.sql` **only** — Django migrations are disabled via `MIGRATION_MODULES`).
- Python 3.11+ with dependencies from `backend/requirements.txt` (plus `redis` if using Redis cache, or `pymemcache` for Memcached, and `boto3` when enabling S3-compatible object storage).
- Redis 7+ (recommended for multi-worker Gunicorn rate limiting) or Memcached.
- Node.js 20+ with Playwright browser binaries (`npx playwright install chromium`).
- HTTPS reverse proxy (Nginx/Caddy) overwriting `X-Forwarded-Proto` before enabling `DJANGO_TRUST_PROXY_SSL=true`.
- Real SMS gateway endpoint + API key (HTTPS required in production).
- S3-compatible Object Storage bucket (MinIO / Arvan / AWS S3) with private ACL for `report_evidence/` and `management_document/` prefixes.

## 2. Environment Variables (`.env` on Staging / Production)
Set real values strictly in the target secret manager or staging `.env` (never commit `.env`):

### Core Django & PostgreSQL
- `DJANGO_DEBUG=false`
- `DJANGO_SECRET_KEY=<random 48+ char secret, not django-insecure*>`
- `DJANGO_ALLOWED_HOSTS=staging.example.com`
- `DJANGO_TRUST_PROXY_SSL=true` (only behind trusted proxy stripping `X-Forwarded-Proto`)
- `APP_TIMEZONE=Asia/Tehran`
- `PGHOST=`, `PGPORT=5432`, `PGDATABASE=`, `PGUSER=`, `PGPASSWORD=`, `PGSSL=true`

### Shared Cache (Multi-Worker Rate Limiting)
- `CACHE_BACKEND=redis` (or `memcached`)
- `CACHE_URL=redis://:password@127.0.0.1:6379/1` (for Memcached: `127.0.0.1:11211`)
- `CACHE_KEY_PREFIX=sportlink`
- `REQUIRE_SHARED_CACHE=true`

### SMS OTP Provider
- `OTP_DELIVERY_MODE=sms` (`console` only in isolated local dev; never logs OTP code)
- `SMS_PROVIDER=http`
- `SMS_API_URL=https://sms-gateway.example.com/v1/send`
- `SMS_API_KEY=<secret>`
- `SMS_SENDER_LINE=<optional sender line>`
- `SMS_TIMEOUT_SECONDS=8`

### Object Storage (optional; disabled with honest HTTP 501 until set)
- `OBJECT_STORAGE_ENDPOINT=https://s3.example.com`
- `OBJECT_STORAGE_BUCKET=sportlink-staging`
- `OBJECT_STORAGE_ACCESS_KEY_ID=<secret>`
- `OBJECT_STORAGE_SECRET_ACCESS_KEY=<secret>`
- `OBJECT_STORAGE_REGION=us-east-1`
- `OBJECT_STORAGE_PUBLIC_BASE_URL=https://cdn.example.com`
- `OBJECT_STORAGE_USE_SSL=true`

### Frontend Build
- `VITE_USE_API_CLUBS=true`
- `VITE_API_PROXY_TARGET=http://127.0.0.1:8000` (dev proxy only)

## 3. Read-Only Pre-Flight Verification
```bash
# Confirm PostgreSQL schema matches expected 30 tables without altering data
node --import tsx --test tests/db-schema.test.mjs

# Django configuration check (does not run migrations)
cd backend && python manage.py check --deploy

# Full Django integration tests against isolated staging DB
pytest backend/tests/
```

## 4. Playwright E2E Execution
```bash
E2E_ENABLE_LIVE=true \
E2E_BASE_URL=https://staging.example.com \
E2E_USER_IDENTIFIER=<staging-user> E2E_USER_PASSWORD=<password> \
E2E_MANAGER_IDENTIFIER=<staging-manager> E2E_MANAGER_PASSWORD=<password> \
E2E_ADMIN_IDENTIFIER=<staging-super-admin> E2E_ADMIN_PASSWORD=<password> \
npx playwright test
```

## 5. Multi-Worker Gunicorn Startup Example
```bash
gunicorn config.wsgi:application \
  --workers 4 \
  --bind 127.0.0.1:8000 \
  --timeout 30 \
  --access-logfile - \
  --error-logfile -
```
