/**
 * SPORTLINK — Authentication & Session Module
 * Supports both real Django backend sessions (via /api/auth/*) and
 * demo LocalStorage sessions (MVP fallback). Never stores passwords
 * or tokens in LocalStorage.
 */

import {
  getUsers,
  getSession,
  saveSession,
  saveUsers,
  getSettings,
  KEYS,
  readJSON,
} from './storage.js';
import { validateIdentifier } from './validation.js';
import { toJalaliDate } from './date.js';
import { ApiError, apiRequest } from './api/client.js';

/**
 * Demo role switching is a development aid only.
 * Vite statically replaces import.meta.env, so this constant is false in
 * production bundles: the dev-only panel stays hidden and demo login is
 * rejected (the branch can then be tree-shaken). Outside Vite (Node tests)
 * import.meta.env is undefined => false.
 */
export const DEMO_AUTH_ENABLED = Boolean(import.meta.env?.DEV);

const API_BASE = '/api';
const API_CLUBS_ENABLED = import.meta.env?.VITE_USE_API_CLUBS === 'true';
const DEMO_STORAGE_FALLBACK_ENABLED =
  !API_CLUBS_ENABLED && import.meta.env?.MODE !== 'production';
const SESSION_CHECK_ATTEMPTS = 2;
const SESSION_CHECK_RETRY_DELAY_MS = 150;

const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Normalize the backend snake_case user payload to the camelCase shape used by
 * the UI while preserving the original fields. Demo users already use camelCase
 * and pass through unchanged.
 */
export function normalizeApiUser(user) {
  if (!user || typeof user !== 'object') return user;
  if (user.first_name === undefined && user.last_name === undefined) return user;

  const city = user.city && typeof user.city === 'object' ? user.city.name : user.city;
  const firstName = user.first_name ?? user.firstName ?? '';
  const lastName = user.last_name ?? user.lastName ?? '';

  return {
    ...user,
    firstName,
    lastName,
    fullName: user.full_name || `${firstName} ${lastName}`.trim(),
    email: user.email ?? '',
    mobile: user.mobile ?? '',
    avatar: user.avatar_url ?? user.avatar ?? '',
    avatarUrl: user.avatar_url ?? user.avatarUrl ?? '',
    city: city ?? user.city ?? '',
    cityId: user.city?.id ?? user.cityId ?? null,
    bio: user.bio ?? '',
    notificationSoundEnabled: user.notification_sound_enabled ?? false,
    isActive: user.is_active ?? true,
    isStaff: user.is_staff ?? false,
    isSuperuser: user.is_superuser ?? false,
    adminPermissions: user.admin_permissions ?? user.adminPermissions ?? [],
    managedClubId: user.managed_club_id ?? user.managedClubId ?? null,
    createdAt: user.created_at ?? user.createdAt ?? null,
    createdAtJalali: user.created_at ? toJalaliDate(user.created_at) : (user.createdAtJalali ?? ''),
  };
}

async function authRequest(path, body, { method = 'POST' } = {}) {
  const headers = { 'X-Requested-With': 'XMLHttpRequest' };
  if (method !== 'GET') {
    const csrfToken = await ensureCsrfToken();
    if (!csrfToken) {
      throw new ApiError('امکان تأیید امنیتی درخواست وجود ندارد. لطفاً صفحه را بازنشانی کنید.', {
        status: 0,
        code: 'csrf_unavailable',
      });
    }
    headers['X-CSRFToken'] = csrfToken;
  }
  return apiRequest(path, { method, headers, body, credentials: 'include', retries: 0 });
}

function authErrorResult(error) {
  const retryAfterRaw = error?.detail?.retry_after_seconds;
  const retryAfterSeconds = Number.isFinite(Number(retryAfterRaw)) ? Number(retryAfterRaw) : null;
  return {
    ok: false,
    message: error?.message || 'درخواست ناموفق بود.',
    code: error?.code,
    status: error?.status,
    ...(retryAfterSeconds !== null ? { retryAfterSeconds } : {}),
  };
}

// Cache for the real backend session user. Populated by checkSession() or
// loginWithCredentials(). Kept in memory only — never written to LocalStorage.
let cachedUser = null;
let sessionChecked = false;
let sessionPromise = null;
let cachedUserIsBackend = false;

export function setCachedUser(apiUser) {
  if (!apiUser) {
    cachedUser = null;
    cachedUserIsBackend = false;
    return null;
  }
  cachedUser = normalizeApiUser(apiUser);
  cachedUserIsBackend = true;
  sessionChecked = true;
  return cachedUser;
}

export function isBackendSessionUser() {
  return Boolean(cachedUser && cachedUserIsBackend);
}

/**
 * Ensures CSRF cookie exists before a POST. If missing, fetches it from
 * /api/auth/csrf/. Returns the token string or null if unavailable.
 * Safe for non-browser environments (e.g. Node tests).
 */
async function ensureCsrfToken() {
  if (typeof document === 'undefined') return null;
  let token = getCsrfToken();
  if (token) return token;
  try {
    const res = await fetch(`${API_BASE}/auth/csrf/`, {
      credentials: 'include',
      headers: { 'X-Requested-With': 'XMLHttpRequest' },
    });
    if (res.ok) {
      token = getCsrfToken();
    }
  } catch {
    // ignore — caller will handle missing token
  }
  return token || null;
}

/**
 * Reads the `sportlink_csrftoken` cookie (CSRF_COOKIE_HTTPONLY=False allows JS access).
 * Safe for non-browser environments (e.g. Node tests).
 */
function getCsrfToken() {
  if (typeof document === 'undefined') return null;
  const match = document.cookie.match(/(?:^|; )sportlink_csrftoken=([^;]*)/);
  return match ? decodeURIComponent(match[1]) : null;
}

/**
 * Asynchronously check the real Django session via /api/auth/session/.
 * Retries transient failures once and does not cache a transient failure as a
 * definitive "unauthenticated" result. A definitive server response is cached
 * (including authenticated=false) so protected pages cannot fall back to a
 * stale LocalStorage demo session when the real API is active.
 */
export async function checkSession({ force = false } = {}) {
  if (sessionChecked && !force) return cachedUser;
  if (sessionPromise) return sessionPromise;

  sessionPromise = (async () => {
    let lastError = null;

    for (let attempt = 0; attempt < SESSION_CHECK_ATTEMPTS; attempt += 1) {
      try {
        const res = await fetch(`${API_BASE}/auth/session/`, {
          credentials: 'include',
          headers: { 'X-Requested-With': 'XMLHttpRequest' },
        });

        if (!res.ok) {
          lastError = new Error(`session_check_failed_${res.status}`);
          if (attempt < SESSION_CHECK_ATTEMPTS - 1) {
            await delay(SESSION_CHECK_RETRY_DELAY_MS);
            continue;
          }
          break;
        }

        const data = await res.json();
        cachedUser = data.authenticated && data.user ? normalizeApiUser(data.user) : null;
        cachedUserIsBackend = Boolean(cachedUser);
        sessionChecked = true;
        return cachedUser;
      } catch (error) {
        lastError = error;
        if (attempt < SESSION_CHECK_ATTEMPTS - 1) {
          await delay(SESSION_CHECK_RETRY_DELAY_MS);
          continue;
        }
      }
    }

    // Unknown state (network/server error): allow a later retry instead of
    // permanently caching the user as logged out.
    cachedUser = null;
    cachedUserIsBackend = false;
    sessionChecked = false;
    return null;
  })();

  try {
    return await sessionPromise;
  } finally {
    sessionPromise = null;
  }
}

function getTimeoutMs() {
  const mins = Number(getSettings().sessionTimeoutMinutes || 30);
  return Math.max(5, mins) * 60 * 1000;
}

export function getActiveSession() {
  const session = getSession();
  if (!session) return null;
  if (Date.now() > Number(session.expiresAt || 0)) {
    saveSession(null);
    return null;
  }
  return session;
}

export function refreshSessionActivity() {
  // Real backend session: Django handles sliding expiry via the session cookie.
  if (cachedUser) return null;
  const session = getActiveSession();
  if (!session) return null;
  const now = Date.now();
  const updated = {
    ...session,
    lastActivityAt: now,
    expiresAt: now + getTimeoutMs(),
  };
  saveSession(updated);
  return updated;
}

/**
 * Synchronous — returns cached real-backend user. Outside development builds,
 * or when the real API is active, it does not fall back to LocalStorage demo
 * users. In development with the catalog API disabled, the demo session remains
 * available so the LocalStorage MVP path still works.
 */
export function getCurrentUser() {
  if (cachedUser) return cachedUser;
  if (!DEMO_STORAGE_FALLBACK_ENABLED) return null;

  const session = getActiveSession();
  if (!session) return null;
  const users = getUsers();
  const found = users.find((u) => u.id === session.userId && u.active !== false);
  return found || null;
}

export function hasSessionExpired() {
  if (cachedUser) return false;
  const raw = getSession();
  if (!raw) return false;
  return Date.now() > Number(raw.expiresAt || 0);
}

/**
 * Asynchronous real login via POST /api/auth/login/.
 * Falls back to uniform error messages (no user enumeration).
 */
export async function loginWithCredentials(identifierRaw, passwordRaw) {
  const idCheck = validateIdentifier(identifierRaw);
  const pwd = String(passwordRaw || '');

  if (!idCheck.valid) {
    return { ok: false, field: 'identifier', message: idCheck.message };
  }
  if (!pwd) {
    return { ok: false, field: 'password', message: 'رمز عبور را وارد کنید.' };
  }

  const csrfToken = await ensureCsrfToken();
  if (!csrfToken) {
    return {
      ok: false,
      field: 'csrf',
      message: 'امکان تأیید امنیتی درخواست وجود ندارد. لطفاً صفحه را بازنشانی کنید.',
    };
  }

  try {
    const res = await fetch(`${API_BASE}/auth/login/`, {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrfToken,
        'X-Requested-With': 'XMLHttpRequest',
      },
      body: JSON.stringify({ identifier: idCheck.normalized, password: pwd }),
    });

    const data = await res.json();

    if (res.ok && data.user) {
      cachedUser = normalizeApiUser(data.user);
      cachedUserIsBackend = true;
      sessionChecked = true;
      // Clear any stale demo LocalStorage session so real user takes precedence
      saveSession(null);
      return { ok: true, user: cachedUser };
    }

    return {
      ok: false,
      field: 'unavailable',
      message: data.detail || 'ورود ناموفق بود.',
    };
  } catch {
    return {
      ok: false,
      field: 'unavailable',
      message: 'خطای شبکه در ارتباط با سرور.',
    };
  }
}

/**
 * Demo login — preserved for development builds only.
 */
export function loginAsDemoAccount(userId) {
  if (!DEMO_AUTH_ENABLED) {
    return { ok: false, message: 'ورود آزمایشی فقط در محیط توسعه در دسترس است.' };
  }
  const users = getUsers();
  const match = users.find((u) => u.id === userId && u.active !== false);
  if (!match) return { ok: false, message: 'حساب آزمایشی یافت نشد.' };
  const now = Date.now();
  saveSession({
    userId: match.id,
    role: match.role,
    loginAt: now,
    lastActivityAt: now,
    expiresAt: now + getTimeoutMs(),
  });
  cachedUser = match;
  cachedUserIsBackend = false;
  sessionChecked = true;
  return { ok: true, user: match };
}

/**
 * Asynchronous logout — calls POST /api/auth/logout/ and always clears local
 * auth state. Returns a result so callers never report success after a failed
 * server request; development-only LocalStorage sessions can still be cleared
 * locally when no real user was cached.
 */
export async function logoutUser() {
  const hadCachedUser = Boolean(cachedUser);
  let failure = null;

  try {
    const csrfToken = await ensureCsrfToken();
    if (!csrfToken) throw new Error('csrf_unavailable');
    const res = await fetch(`${API_BASE}/auth/logout/`, {
      method: 'POST',
      credentials: 'include',
      headers: {
        'X-Requested-With': 'XMLHttpRequest',
        'X-CSRFToken': csrfToken,
      },
    });
    if (!res.ok) {
      throw new Error(`خروج ناموفق بود (${res.status})`);
    }
  } catch (error) {
    failure = error;
  }

  cachedUser = null;
  cachedUserIsBackend = false;
  saveSession(null);

  if (!failure) {
    sessionChecked = true;
    return { ok: true };
  }

  const demoOnlyFailure = !API_CLUBS_ENABLED && DEMO_AUTH_ENABLED && !hadCachedUser;
  if (demoOnlyFailure) {
    sessionChecked = true;
    return { ok: true };
  }

  sessionChecked = false;
  return {
    ok: false,
    message: 'خروج از حساب کاربری ممکن نشد. لطفاً دوباره تلاش کنید.',
  };
}

/**
 * Development-only LocalStorage registration. Creates a user record without a
 * password and a demo session; never persists the password. Used only when the
 * catalog API mode is disabled in a development build.
 */
export function registerDemoUser({ firstName, lastName, email, mobile }) {
  if (!DEMO_AUTH_ENABLED) {
    return { ok: false, message: 'ثبت‌نام آزمایشی فقط در محیط توسعه در دسترس است.' };
  }

  const users = getUsers();
  if (users.some((user) => user.mobile === mobile && user.active !== false)) {
    return { ok: false, code: 'mobile_already_exists', message: 'این شماره موبایل قبلاً ثبت شده است.' };
  }
  if (
    email &&
    users.some(
      (user) => user.email && user.email.toLowerCase() === email.toLowerCase() && user.active !== false,
    )
  ) {
    return { ok: false, code: 'email_already_exists', message: 'این ایمیل قبلاً ثبت شده است.' };
  }

  const user = {
    id: `demo-user-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    firstName,
    lastName,
    email: email || null,
    mobile,
    role: 'user',
    city: 'مشهد',
    bio: '',
    avatar: '',
    managedClubId: null,
    createdAtJalali: new Date().toLocaleDateString('fa-IR'),
    active: true,
  };

  saveUsers([...users, user]);
  const now = Date.now();
  saveSession({
    userId: user.id,
    role: user.role,
    loginAt: now,
    lastActivityAt: now,
    expiresAt: now + getTimeoutMs(),
  });
  cachedUser = user;
  cachedUserIsBackend = false;
  sessionChecked = true;
  return { ok: true, user };
}

export async function requestRegistrationOtp(mobile) {
  try {
    const data = await authRequest(`${API_BASE}/auth/otp/request/`, { mobile, purpose: 'register' });
    return { ok: true, data };
  } catch (error) {
    return authErrorResult(error);
  }
}

export async function verifyRegistrationOtp(mobile, code) {
  try {
    const data = await authRequest(`${API_BASE}/auth/otp/verify/`, {
      mobile,
      purpose: 'register',
      code,
    });
    return { ok: true, data };
  } catch (error) {
    return authErrorResult(error);
  }
}

export async function registerWithOtp({
  firstName,
  lastName,
  email,
  mobile,
  password,
  verificationToken,
}) {
  try {
    const data = await authRequest(`${API_BASE}/auth/register/`, {
      first_name: firstName,
      last_name: lastName,
      email: email || '',
      mobile,
      password,
      accept_terms: true,
      verification_token: verificationToken,
    });

    if (!data?.user) {
      return { ok: false, message: 'پاسخ نامعتبر از سرور دریافت شد.', code: 'invalid_response' };
    }

    const user = normalizeApiUser(data.user);
    cachedUser = user;
    cachedUserIsBackend = true;
    sessionChecked = true;
    saveSession(null);
    return { ok: true, user };
  } catch (error) {
    return authErrorResult(error);
  }
}

export async function requestLoginOtp(mobile) {
  try {
    const data = await authRequest(`${API_BASE}/auth/otp/request/`, { mobile, purpose: 'login' });
    return { ok: true, data };
  } catch (error) {
    return authErrorResult(error);
  }
}

export async function loginWithOtp(mobile, code) {
  try {
    const data = await authRequest(`${API_BASE}/auth/otp/login/`, { mobile, code });
    if (!data?.user) {
      return { ok: false, message: 'پاسخ نامعتبر از سرور دریافت شد.', code: 'invalid_response' };
    }
    const user = normalizeApiUser(data.user);
    cachedUser = user;
    cachedUserIsBackend = true;
    sessionChecked = true;
    saveSession(null);
    return { ok: true, user };
  } catch (error) {
    return authErrorResult(error);
  }
}

export async function requestPasswordResetOtp(mobile) {
  try {
    const data = await authRequest(`${API_BASE}/auth/otp/request/`, {
      mobile,
      purpose: 'reset_password',
    });
    return { ok: true, data };
  } catch (error) {
    return authErrorResult(error);
  }
}

export async function verifyPasswordResetOtp(mobile, code) {
  try {
    const data = await authRequest(`${API_BASE}/auth/otp/verify/`, {
      mobile,
      purpose: 'reset_password',
      code,
    });
    return { ok: true, data };
  } catch (error) {
    return authErrorResult(error);
  }
}

export async function resetPasswordWithOtp({ mobile, verificationToken, newPassword }) {
  try {
    const data = await authRequest(`${API_BASE}/auth/password/reset/`, {
      mobile,
      verification_token: verificationToken,
      new_password: newPassword,
    });
    cachedUser = null;
    cachedUserIsBackend = false;
    sessionChecked = true;
    saveSession(null);
    return {
      ok: true,
      message: data?.detail || 'رمز عبور با موفقیت بازیابی شد.',
      revokedSessionsCount: Number(data?.revoked_sessions_count) || 0,
    };
  } catch (error) {
    return authErrorResult(error);
  }
}

export async function changePassword({ currentPassword, newPassword }) {
  try {
    const data = await authRequest(`${API_BASE}/auth/password/change/`, {
      current_password: currentPassword,
      new_password: newPassword,
    });
    return {
      ok: true,
      message: data?.detail || 'رمز عبور با موفقیت تغییر یافت.',
      revokedSessionsCount: Number(data?.revoked_sessions_count) || 0,
    };
  } catch (error) {
    return authErrorResult(error);
  }
}

export function exportCurrentUserData() {
  const current = getCurrentUser();
  if (!current) return null;
  const { demoVerifier: _ignored, ...safeProfile } = current;
  const favs = readJSON(`${KEYS.FAVORITES_USER_PREFIX}${current.id}`, { clubs: [], sports: [] });
  return {
    exportedAt: new Date().toISOString(),
    note: 'نسخه خروجی اطلاعات شخصی کاربر در SPORTLINK (نسخه آزمایشی)',
    profile: safeProfile,
    favorites: favs,
  };
}

export function isAdminRole(user) {
  return Boolean(user && (user.role === 'super_admin' || user.role === 'sub_admin'));
}

export function isManagerRole(user) {
  return Boolean(user && user.role === 'manager' && user.managedClubId);
}
