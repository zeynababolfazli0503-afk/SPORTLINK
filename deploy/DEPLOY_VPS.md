# راهنمای استقرار SPORTLINK روی سرور VPS (Production)

> **هشدار مهم:** هیچ‌گاه `npm run db:seed:dev` را روی دیتابیس Production اجرا نکنید. فقط از `npm run db:seed` (کاتالوگ مرجع مشهد) استفاده کنید.

## پیش‌نیازها
- Ubuntu 22.04+ با دسترسی `sudo` و دامنه متصل به IP سرور (SSL با Certbot / Let's Encrypt)
- PostgreSQL 15+
- Redis 7+ (یا Memcached) برای `REQUIRE_SHARED_CACHE=true`
- Python 3.11+ و Node.js 20+
- Nginx
- اطلاعات واقعی درگاه پیامک (OTP) و باکت S3-compatible (در صورت فعال‌سازی آپلود فایل)

## ۱) آماده‌سازی فایل محیطی `.env`
فایل `.env.example` را در مسیر `/opt/sportlink/.env` کپی کرده و مقادیر واقعی را تنظیم کنید:
- `DJANGO_DEBUG=false`
- `DJANGO_SECRET_KEY=<کلید تصادفی حداقل ۴۸ کاراکتر>`
- `DJANGO_ALLOWED_HOSTS=sportlink.example.com`
- `APP_TIMEZONE=Asia/Tehran`
- `TRUST_PROXY_SSL=true` *(فقط وقتی Nginx مقدار `X-Forwarded-Proto` را بازنویسی می‌کند)*
- `REQUIRE_SHARED_CACHE=true` + `REDIS_URL=redis://127.0.0.1:6379/1`
- `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`, `PGSSL`
- تنظیمات `SMS_*` و `OBJECT_STORAGE_*`

فایل `.env` را با دسترسی محدود (`chmod 600 /opt/sportlink/.env`) نگه دارید و هیچ‌گاه در Git قرار ندهید.

## ۲) نصب وابستگی‌ها و Build فرانت‌اند با API واقعی
```bash
# Backend virtualenv
python3 -m venv /opt/sportlink/backend/.venv
/opt/sportlink/backend/.venv/bin/pip install --upgrade pip
/opt/sportlink/backend/.venv/bin/pip install -r /opt/sportlink/backend/requirements.txt

# Frontend production build (حتماً VITE_USE_API_CLUBS=true!)
cd /opt/sportlink
npm ci
VITE_USE_API_CLUBS=true npm run build
```

## ۳) Migration و Seed مرجع PostgreSQL
```bash
cd /opt/sportlink
npm run db:status
npm run db:migrate
npm run db:seed
```
*(از `manage.py migrate` استفاده نکنید؛ Migrationهای Django عمداً غیرفعال‌اند تا ۳۰ جدول SQL دست‌نخورده بمانند.)*

## ۴) راه‌اندازی Gunicorn و Nginx
1. `deploy/sportlink-gunicorn.service.example` را به `/etc/systemd/system/sportlink-gunicorn.service` کپی کنید:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now sportlink-gunicorn
   ```
2. `deploy/nginx-sportlink.conf.example` را به `/etc/nginx/sites-available/sportlink` کپی کرده، دامنه و مسیر گواهی SSL را اصلاح کنید و فعال نمایید:
   ```bash
   sudo ln -s /etc/nginx/sites-available/sportlink /etc/nginx/sites-enabled/sportlink
   sudo nginx -t && sudo systemctl reload nginx
   ```

## ۵) بررسی‌های سلامت پس از انتشار (Smoke Tests)
- `curl -fsS https://sportlink.example.com/api/health/`
- `curl -fsS https://sportlink.example.com/api/catalog/clubs/`
- بررسی باز شدن `/`، `/pages/clubs.html` و `/admin/` روی HTTPS بدون خطای کنسول
- اجرای تست‌های Backend و E2E روی Staging پیش از تغییر ترافیک عمومی:
  - `python -m pytest` یا تست‌های `backend/tests/`
  - `npm run test:db`
  - `npx playwright test`
