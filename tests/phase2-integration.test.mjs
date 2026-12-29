import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = process.cwd();

test('register.js reuses verified OTP token across retries and avoids hardcoded SMS claim', () => {
  const src = fs.readFileSync(path.join(ROOT, 'js/pages/register.js'), 'utf8');
  assert.match(src, /let token = verificationToken;/);
  assert.match(src, /verificationToken = token;/);
  assert.match(src, /invalid_verification_token/);
  assert.match(src, /verification_token_expired/);
  assert.match(src, /res\.data\?\.detail \|\| 'در صورت معتبر بودن اطلاعات، کد تأیید ارسال خواهد شد\.'/);
  assert.match(src, /res\.status === 0 \|\| res\.status === 501 \? 'is-info' : 'is-error'/);
});

test('club-detail.js avoids demo labels in API mode', () => {
  const src = fs.readFileSync(path.join(ROOT, 'js/pages/club-detail.js'), 'utf8');
  assert.match(src, /analytics === 'local' \? `شماره تماس آزمایشی: \$\{club\.phone\}` : `شماره تماس: \$\{club\.phone\}`/);
  assert.doesNotMatch(src, /نسخه آزمایشی آفلاین غیرفعال است/);
});

test('favorites.js and compare.js show honest API failure states instead of false local fallbacks', () => {
  const fav = fs.readFileSync(path.join(ROOT, 'js/pages/favorites.js'), 'utf8');
  assert.match(fav, /js-fav-clubs-retry/);
  assert.doesNotMatch(fav, /از باشگاه‌های ذخیره‌شده محلی استفاده می‌شود/);
  assert.doesNotMatch(fav, /در API یا LocalStorage قابل پیدا کردن نیستند/);

  const cmp = fs.readFileSync(path.join(ROOT, 'js/pages/compare.js'), 'utf8');
  assert.doesNotMatch(cmp, /از باشگاه‌های محلی استفاده می‌شود/);
  assert.match(cmp, /دریافت فهرست باشگاه‌ها برای انتخاب ممکن نشد\./);
});

test('admin catalog-sports.js surfaces real listCategories errors instead of swallowing them', () => {
  const src = fs.readFileSync(path.join(ROOT, 'admin/js/views/catalog-sports.js'), 'utf8');
  assert.doesNotMatch(src, /listCategories\(\)\.catch\(/);
  assert.match(src, /دریافت فهرست دسته‌بندی‌ها ناموفق بود\./);
});
