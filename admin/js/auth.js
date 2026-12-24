/**
 * SPORTLINK Super Admin — Authentication & Access Gate
 * Strictly verifies authenticated session + `role === 'super_admin'` from Django backend.
 */

import { AdminApi } from './api.js';
import { escapeHtml, roleLabelFa } from './utils.js';

let currentAdmin = null;

export function getAdminUser() {
  return currentAdmin;
}

export function clearAdminUser() {
  currentAdmin = null;
}

export async function verifyAdminSession() {
  try {
    const data = await AdminApi.session();
    if (!data?.authenticated || !data?.user) {
      currentAdmin = null;
      return { status: 'unauthenticated', user: null };
    }
    if (data.user.role !== 'super_admin') {
      currentAdmin = null;
      return { status: 'forbidden', user: data.user };
    }
    currentAdmin = data.user;
    return { status: 'authorized', user: data.user };
  } catch (error) {
    currentAdmin = null;
    return { status: 'error', user: null, error };
  }
}

export function renderLoginScreen(root, { notice = '', onSuccess }) {
  root.innerHTML = `
    <div class="auth-screen">
      <div class="auth-card">
        <div class="auth-header">
          <div class="brand-wordmark" dir="ltr">
            <span class="wm-sport">SPORT</span><span class="wm-link">LINK</span>
          </div>
          <h1>ورود به پنل مدیریت کل</h1>
          <p>این بخش صرفاً برای مدیر کل سامانه SPORTLINK در دسترس است.</p>
        </div>

        ${notice ? `<div class="alert warn" role="alert">${escapeHtml(notice)}</div>` : ''}
        <div id="admin-login-error" class="alert err hidden" role="alert"></div>

        <form id="admin-login-form" novalidate>
          <div class="form-field" style="margin-bottom:14px;">
            <label class="form-label" for="admin-login-id">شماره موبایل یا ایمیل</label>
            <input
              id="admin-login-id"
              name="identifier"
              type="text"
              class="input ltr"
              autocomplete="username"
              placeholder="0915... یا admin@sportlink.ir"
              required
            />
          </div>

          <div class="form-field" style="margin-bottom:20px;">
            <label class="form-label" for="admin-login-pass">رمز عبور</label>
            <input
              id="admin-login-pass"
              name="password"
              type="password"
              class="input ltr"
              autocomplete="current-password"
              placeholder="••••••••"
              required
            />
          </div>

          <button type="submit" class="btn btn-primary" id="admin-login-submit" style="width:100%;">
            ورود امن به پنل
          </button>
        </form>

        <div class="auth-footer">
          <a href="/">بازگشت به وب‌سایت اصلی SPORTLINK</a>
        </div>
      </div>
    </div>
  `;

  const form = document.getElementById('admin-login-form');
  const errEl = document.getElementById('admin-login-error');
  const btn = document.getElementById('admin-login-submit');

  form?.addEventListener('submit', async (e) => {
    e.preventDefault();
    errEl.classList.add('hidden');
    const identifier = (document.getElementById('admin-login-id')?.value || '').trim();
    const password = document.getElementById('admin-login-pass')?.value || '';
    if (!identifier || !password) {
      errEl.textContent = 'لطفاً نام کاربری و رمز عبور را وارد کنید.';
      errEl.classList.remove('hidden');
      return;
    }

    btn.disabled = true;
    btn.textContent = 'در حال بررسی...';
    try {
      const loginRes = await AdminApi.login(identifier, password);
      const user = loginRes?.user;
      if (!user || user.role !== 'super_admin') {
        await AdminApi.logout().catch(() => null);
        errEl.textContent = 'حساب واردشده دارای دسترسی مدیر کل سامانه نیست.';
        errEl.classList.remove('hidden');
        return;
      }
      currentAdmin = user;
      if (typeof onSuccess === 'function') onSuccess(user);
    } catch (error) {
      errEl.textContent = error?.message || 'ورود ناموفق بود. لطفاً مجدداً تلاش کنید.';
      errEl.classList.remove('hidden');
    } finally {
      btn.disabled = false;
      btn.textContent = 'ورود امن به پنل';
    }
  });
}

export function renderForbiddenScreen(root, user, { onLogout }) {
  root.innerHTML = `
    <div class="auth-screen">
      <div class="auth-card" style="text-align:center;">
        <div class="auth-header">
          <div class="brand-wordmark" dir="ltr">
            <span class="wm-sport">SPORT</span><span class="wm-link">LINK</span>
          </div>
          <h1>عدم دسترسی (۴۰۳)</h1>
          <p>حساب فعلی شما مجوز ورود به پنل مدیریت کل را ندارد.</p>
        </div>
        <div class="alert warn" style="text-align:right;">
          کاربر فعال: <strong>${escapeHtml(`${user?.first_name || ''} ${user?.last_name || ''}`.trim() || user?.mobile || '—')}</strong><br />
          نقش حساب: ${escapeHtml(roleLabelFa(user?.role))}
        </div>
        <div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap;margin-top:18px;">
          <button type="button" class="btn btn-danger" id="forbidden-logout-btn">خروج از این حساب</button>
          <a href="/" class="btn">بازگشت به سایت</a>
        </div>
      </div>
    </div>
  `;
  document.getElementById('forbidden-logout-btn')?.addEventListener('click', async () => {
    await AdminApi.logout().catch(() => null);
    currentAdmin = null;
    if (typeof onLogout === 'function') onLogout();
  });
}

export function renderBackendErrorScreen(root, error, { onRetry }) {
  root.innerHTML = `
    <div class="auth-screen">
      <div class="auth-card" style="text-align:center;">
        <div class="auth-header">
          <div class="brand-wordmark" dir="ltr">
            <span class="wm-sport">SPORT</span><span class="wm-link">LINK</span>
          </div>
          <h1>ارتباط با سرور برقرار نشد</h1>
          <p>${escapeHtml(error?.message || 'بک‌اند Django در حال حاضر پاسخگو نیست.')}</p>
        </div>
        <div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap;">
          <button type="button" class="btn btn-primary" id="boot-retry-btn">تلاش مجدد</button>
          <a href="/" class="btn">بازگشت به سایت</a>
        </div>
      </div>
    </div>
  `;
  document.getElementById('boot-retry-btn')?.addEventListener('click', () => {
    if (typeof onRetry === 'function') onRetry();
  });
}
