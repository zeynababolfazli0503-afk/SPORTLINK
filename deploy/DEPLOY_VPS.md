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
فایل `.env.example` را در مسیر `/opt/sportlink/.env` کپی کرده و مقادیر واقعی را تنظیم کنید. نام متغیرها دقیقاً منطبق بر `backend/config/env_validation.py` است:

- **هسته Django و امنیت:**
  - `DJANGO_DEBUG=false`
  - `DJANGO_SECRET_KEY=<کلید تصادفی حداقل ۳۲ کاراکتر؛ ترجیحاً ۴۸+ کاراکتر>`
  - `DJANGO_ALLOWED_HOSTS=sportlink.example.com`
  - `APP_TIMEZONE=Asia/Tehran`
  - `DJANGO_TRUST_PROXY_SSL=true` *(فقط وقتی Nginx هدر `X-Forwarded-Proto` را با `$scheme` بازنویسی می‌کند)*
- **کش اشتراکی (الزامی در Production برای Rate Limiting چند-ورکر):**
  - `REQUIRE_SHARED_CACHE=true`
  - `CACHE_BACKEND=redis` *(یا `memcached`)*
  - `CACHE_URL=redis://127.0.0.1:6379/1` *(برای Memcached: `127.0.0.1:11211`)*
  - `CACHE_KEY_PREFIX=sportlink`
- **دیتابیس PostgreSQL:**
  - `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`, `PGSSL`
- **ارسال پیامک OTP:**
  - `OTP_DELIVERY_MODE=sms`
  - `SMS_PROVIDER`, `SMS_API_URL`, `SMS_API_KEY`, `SMS_SENDER_LINE`
  - `SMS_AUTH_MODE` (`bearer` | `x_api_key` | `both` | `custom`), `SMS_AUTH_HEADER_NAME` (فقط برای `custom`)
  - `SMS_PAYLOAD_MODE` (`generic`), `SMS_SUCCESS_FIELD`, `SMS_TIMEOUT_SECONDS` (۱ تا ۳۰), `SMS_MAX_RETRIES` (۰ تا ۲)
- **ذخیره‌سازی فایل (S3-compatible، اختیاری):**
  - `OBJECT_STORAGE_ENDPOINT`, `OBJECT_STORAGE_BUCKET`, `OBJECT_STORAGE_ACCESS_KEY_ID`, `OBJECT_STORAGE_SECRET_ACCESS_KEY`
  - `OBJECT_STORAGE_REGION`, `OBJECT_STORAGE_PUBLIC_BASE_URL`, `OBJECT_STORAGE_USE_SSL`, `OBJECT_STORAGE_SEND_ACL`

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

*(در محیط توسعه، `vite.config.ts` از `loadEnv` استفاده می‌کند و مقدار `VITE_API_PROXY_TARGET` و `DISABLE_HMR` را از `.env` یا متغیرهای شِل می‌خواند.)*

## ۳) Migration و Seed مرجع PostgreSQL
```bash
cd /opt/sportlink
npm run db:status
npm run db:migrate
npm run db:seed
```
*(از `manage.py migrate` استفاده نکنید؛ Migrationهای Django عمداً غیرفعال‌اند تا ۳۰ جدول SQL دست‌نخورده بمانند.)*

## ۴) ساخت اولین حساب `super_admin` در Production (یک‌بارمصرف و امن)
بدون اجرای `db:seed:dev` و بدون تغییر ساختار دیتابیس، از دستور اختصاصی `bootstrap_super_admin` استفاده کنید. این دستور:
- هیچ فلگ `--password` ندارد (تا رمز در تاریخچه شِل یا لیست پردازش‌ها ثبت نشود) و رمز را به‌صورت تعاملی (`getpass`) یا از `stdin` (`--password-stdin`) می‌گیرد.
- با قفل تراکنشی PostgreSQL (`pg_advisory_xact_lock`) اجرا می‌شود و اگر از قبل یک `super_admin` فعال وجود داشته باشد، به‌صورت خودکار قفل می‌شود.
- یک رکورد ممیزی بدون اطلاعات حساس (بدون رمز، موبایل یا ایمیل) در `admin_activity_logs` ثبت می‌کند.

```bash
cd /opt/sportlink/backend
/opt/sportlink/backend/.venv/bin/python manage.py bootstrap_super_admin \
  --mobile 09XXXXXXXXX \
  --first-name "نام" \
  --last-name "نام خانوادگی" \
  --city-slug mashhad
```

*(در اجرای غیرتعاملی/اتوماتیک از `--password-stdin` استفاده کنید و هیچ‌گاه رمز را داخل دستور یا فایل‌های Git قرار ندهید.)*

## ۵) راه‌اندازی Gunicorn و Nginx
1. `deploy/sportlink-gunicorn.service.example` را به `/etc/systemd/system/sportlink-gunicorn.service` کپی کنید. این سرویس از `Type=simple` استفاده می‌کند تا با اجرای استاندارد Gunicorn بدون وابستگی به `sd_notify` پایدار بماند و لاگ‌های پاک‌سازی‌شده Django (`config.logging_config`) را در `journald` ثبت کند:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now sportlink-gunicorn
   ```
2. `deploy/nginx-sportlink.conf.example` را به `/etc/nginx/sites-available/sportlink` کپی کرده، دامنه و مسیر گواهی SSL را اصلاح کنید و فعال نمایید:
   ```bash
   sudo ln -s /etc/nginx/sites-available/sportlink /etc/nginx/sites-enabled/sportlink
   sudo nginx -t && sudo systemctl reload nginx
   ```
   *(الگوی Nginx مسیریابی صحیح صفحات MPA، صفحه خطای `/pages/404.html` و تکرار هدرهای امنیتی داخل `location /assets/` را لحاظ می‌کند.)*

## ۶) پشتیبان‌گیری و پاک‌سازی نشست‌های منقضی (الگوهای نمونه)
دو اسکریپت نمونه و مستند در `deploy/` قرار دارد که به‌صورت خودکار اجرا نمی‌شوند:
- **پشتیبان‌گیری PostgreSQL:** `deploy/backup-postgres.sh.example`
  - با `pg_dump --format=custom --no-owner --no-acl` نسخه پشتیبان و فایل `.sha256` می‌سازد و فایل‌های قدیمی‌تر از `RETENTION_DAYS` (پیش‌فرض ۱۴ روز) را حذف می‌کند.
  - تنها متغیرهای مجاز `PG*` را از `/opt/sportlink/.env` می‌خواند و هیچ رمزی چاپ نمی‌کند.
- **پاک‌سازی نشست‌های منقضی:** `deploy/cleanup-expired-sessions.sh.example`
  - از `SessionStore.clear_expired()` استفاده می‌کند تا نشست‌های منقضی یا لغوشده قدیمی‌تر از ۳۰ روز در جدول `user_sessions` پاک‌سازی شوند.

نمونه زمان‌بندی روزانه با `cron` (پس از کپی به `/usr/local/sbin/` و `chmod 750`):
```cron
30 2 * * * /usr/local/sbin/sportlink-backup-postgres.sh >> /var/log/sportlink-backup.log 2>&1
15 3 * * * /usr/local/sbin/sportlink-cleanup-sessions.sh >> /var/log/sportlink-cleanup.log 2>&1
```

> **مهم:** به‌صورت دوره‌ای فرآیند بازیابی (`pg_restore`) را روی یک دیتابیس جداگانه تست کنید تا از سلامت فایل‌های پشتیبان مطمئن شوید.

## ۷) لاگ‌گیری امن در Production
Django با `config.logging_config.build_logging_config(debug=DEBUG)` لاگ‌ها را روی `stderr` (برای جمع‌آوری توسط Gunicorn/journald) ارسال می‌کند. `SensitiveDataFilter` و `RedactingFormatter` مقادیر رمز عبور، OTP، توکن‌ها، کلیدهای API، کوکی‌ها، ایمیل‌ها و شماره‌های موبایل را پیش از ثبت پاک‌سازی می‌کنند.

## ۸) بررسی‌های سلامت پس از انتشار (Smoke Tests)
- `curl -fsS https://sportlink.example.com/api/health/`
- `curl -fsS https://sportlink.example.com/api/catalog/clubs/`
- بررسی باز شدن `/`، `/pages/clubs.html`، `/admin/` و مسیر ناموجود (نمایش `/pages/404.html` با وضعیت HTTP 404) روی HTTPS بدون خطای کنسول
- بررسی هدرهای امنیتی در پاسخ `/assets/...` و صفحات HTML
- مشاهده لاگ‌های سرویس با `sudo journalctl -u sportlink-gunicorn -n 50`
- اجرای تست‌های Backend و E2E روی Staging پیش از تغییر ترافیک عمومی:
  - `python -m pytest` یا تست‌های `backend/tests/`
  - `npm run test:db`
  - `npx playwright test`
