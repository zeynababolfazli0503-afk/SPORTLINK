import test from 'node:test';
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { KEYS } from '../js/storage.js';

const loadAuth = () => import(`../js/auth.js?phase2a=${randomUUID()}`);

const API_USER = {
  id: 'user-real-1',
  first_name: 'سارا',
  last_name: 'احمدی',
  full_name: 'سارا احمدی',
  email: 'sara@sportlink.ir',
  mobile: '09151234567',
  role: 'user',
  city: { id: 1, name: 'مشهد', slug: 'mashhad' },
  bio: '',
  avatar_url: '/assets/avatar.png',
  notification_sound_enabled: true,
  is_active: true,
  is_staff: false,
  is_superuser: false,
  admin_permissions: [],
  managed_club_id: null,
  created_at: '2026-01-02T03:04:05Z',
};

const DEMO_USER = {
  id: 'demo-user-1',
  firstName: 'آزمایشی',
  lastName: 'کاربر',
  email: 'demo@example.ir',
  mobile: '09150000001',
  role: 'user',
  city: 'مشهد',
  avatar: '',
  managedClubId: null,
  createdAtJalali: '۱۴۰۴/۰۱/۰۱',
  active: true,
};

function jsonResponse(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function installStorage(initial = {}) {
  const values = new Map(Object.entries(initial));
  globalThis.window = {
    localStorage: {
      getItem: (key) => values.get(key) ?? null,
      setItem: (key, value) => values.set(key, String(value)),
      removeItem: (key) => values.delete(key),
    },
  };
  return values;
}

function installCsrfCookie(token = 'test-csrf-token') {
  globalThis.document = { cookie: `sportlink_csrftoken=${token}` };
}

test('normalizeApiUser maps snake_case API fields and preserves demo users', async () => {
  const auth = await loadAuth();

  const normalized = auth.normalizeApiUser(API_USER);
  assert.equal(normalized.firstName, 'سارا');
  assert.equal(normalized.lastName, 'احمدی');
  assert.equal(normalized.avatar, '/assets/avatar.png');
  assert.equal(normalized.avatarUrl, '/assets/avatar.png');
  assert.equal(normalized.city, 'مشهد');
  assert.equal(normalized.cityId, 1);
  assert.equal(normalized.managedClubId, null);
  assert.deepEqual(normalized.adminPermissions, []);
  assert.ok(normalized.createdAtJalali.length > 0);
  assert.equal(normalized.first_name, 'سارا');

  const demo = auth.normalizeApiUser(DEMO_USER);
  assert.equal(demo.firstName, 'آزمایشی');
  assert.equal(demo.managedClubId, null);
});

test('checkSession retries transient failures and caches a successful user', async () => {
  const auth = await loadAuth();
  installStorage();
  installCsrfCookie();

  let attempts = 0;
  globalThis.fetch = async () => {
    attempts += 1;
    if (attempts === 1) throw new TypeError('network down');
    return jsonResponse({ authenticated: true, user: API_USER });
  };

  const user = await auth.checkSession();
  assert.equal(attempts, 2);
  assert.equal(user.firstName, 'سارا');
  assert.equal(auth.getCurrentUser().id, 'user-real-1');

  globalThis.fetch = async () => {
    attempts += 1;
    throw new TypeError('offline');
  };
  assert.equal(await auth.checkSession(), user);
  assert.equal(attempts, 2, 'successful session check must be cached');
});

test('checkSession does not cache transient failures and retries later', async () => {
  const auth = await loadAuth();
  installStorage();
  installCsrfCookie();

  let mode = 'fail';
  let attempts = 0;
  globalThis.fetch = async () => {
    attempts += 1;
    if (mode === 'fail') throw new TypeError('offline');
    return jsonResponse({ authenticated: true, user: API_USER });
  };

  assert.equal(await auth.checkSession(), null);
  assert.equal(attempts, 2);

  mode = 'ok';
  const user = await auth.checkSession();
  assert.equal(user.firstName, 'سارا');
  assert.equal(attempts, 3);
});

test('definitive unauthenticated response allows the development demo fallback', async () => {
  const auth = await loadAuth();
  const values = installStorage({
    [KEYS.USERS]: JSON.stringify([DEMO_USER]),
    [KEYS.SESSION]: JSON.stringify({
      userId: DEMO_USER.id,
      role: 'user',
      expiresAt: Date.now() + 60_000,
    }),
  });
  installCsrfCookie();

  globalThis.fetch = async () => jsonResponse({ authenticated: false, user: null });

  assert.equal(await auth.checkSession({ force: true }), null);
  assert.equal(auth.getCurrentUser()?.id, 'demo-user-1');
  assert.ok(values.has(KEYS.SESSION));
});

test('logout clears local state on success and reports success', async () => {
  const auth = await loadAuth();
  const values = installStorage();
  installCsrfCookie();

  let logoutHeaders = null;
  globalThis.fetch = async (url, options) => {
    const target = String(url);
    if (target.includes('/auth/session/')) {
      return jsonResponse({ authenticated: true, user: API_USER });
    }
    if (target.includes('/auth/logout/')) {
      logoutHeaders = options.headers;
      return jsonResponse({ detail: 'خروج با موفقیت انجام شد.' });
    }
    return jsonResponse({ detail: 'not found' }, 404);
  };

  const user = await auth.checkSession();
  assert.equal(user.id, 'user-real-1');

  const result = await auth.logoutUser();
  assert.equal(result.ok, true);
  assert.equal(auth.getCurrentUser(), null);
  assert.equal(values.has(KEYS.SESSION), false);
  assert.equal(logoutHeaders['X-CSRFToken'], 'test-csrf-token');
});

test('logout clears local state and returns a clear error when the server fails', async () => {
  const auth = await loadAuth();
  const values = installStorage();
  installCsrfCookie();

  globalThis.fetch = async (url) => {
    const target = String(url);
    if (target.includes('/auth/session/')) {
      return jsonResponse({ authenticated: true, user: API_USER });
    }
    if (target.includes('/auth/logout/')) {
      return jsonResponse({ detail: 'server error' }, 500);
    }
    return jsonResponse({ detail: 'not found' }, 404);
  };

  assert.equal((await auth.checkSession()).id, 'user-real-1');
  const result = await auth.logoutUser();

  assert.equal(result.ok, false);
  assert.match(result.message, /ممکن نشد/);
  assert.equal(auth.getCurrentUser(), null);
  assert.equal(values.has(KEYS.SESSION), false);
});

test('registration helpers send the backend contract and normalize the session user', async () => {
  const auth = await loadAuth();
  installStorage();
  installCsrfCookie();

  const calls = [];
  globalThis.fetch = async (url, options) => {
    const target = String(url);
    const body = options.body ? JSON.parse(options.body) : null;
    calls.push({ target, body, headers: options.headers });

    if (target.includes('/auth/otp/request/')) {
      return jsonResponse({ detail: 'کد ارسال شد', resend_after_seconds: 60 });
    }
    if (target.includes('/auth/otp/verify/')) {
      return jsonResponse({ verified: true, verification_token: 'proof.token' });
    }
    if (target.includes('/auth/register/')) {
      return jsonResponse({ detail: 'ثبت‌نام کامل شد', user: API_USER }, 201);
    }
    return jsonResponse({ detail: 'not found' }, 404);
  };

  const requested = await auth.requestRegistrationOtp('09151234567');
  assert.equal(requested.ok, true);
  assert.equal(requested.data.resend_after_seconds, 60);

  const verified = await auth.verifyRegistrationOtp('09151234567', '123456');
  assert.equal(verified.ok, true);
  assert.equal(verified.data.verification_token, 'proof.token');

  const registered = await auth.registerWithOtp({
    firstName: 'سارا',
    lastName: 'احمدی',
    email: 'sara@sportlink.ir',
    mobile: '09151234567',
    password: 'StrongPass1405!',
    verificationToken: 'proof.token',
  });
  assert.equal(registered.ok, true);
  assert.equal(registered.user.firstName, 'سارا');

  const registerCall = calls.find((call) => call.target.includes('/auth/register/'));
  assert.deepEqual(registerCall.body, {
    first_name: 'سارا',
    last_name: 'احمدی',
    email: 'sara@sportlink.ir',
    mobile: '09151234567',
    password: 'StrongPass1405!',
    accept_terms: true,
    verification_token: 'proof.token',
  });
  assert.equal(registerCall.headers['X-CSRFToken'], 'test-csrf-token');
  assert.equal(auth.getCurrentUser().id, 'user-real-1');
});

test('requireAuthOrRedirect redirects only when there is no authenticated user', async () => {
  const auth = await import('../js/auth.js');
  const { requireAuthOrRedirect } = await import('../js/router.js');

  globalThis.window = {
    location: {
      pathname: '/pages/profile.html',
      search: '?next=/x',
      href: '',
    },
  };

  globalThis.fetch = async () => jsonResponse({ authenticated: true, user: API_USER });
  assert.equal((await auth.checkSession({ force: true })).id, 'user-real-1');
  requireAuthOrRedirect();
  assert.equal(window.location.href, '');

  globalThis.fetch = async () => jsonResponse({ authenticated: false, user: null });
  assert.equal(await auth.checkSession({ force: true }), null);
  requireAuthOrRedirect();
  assert.equal(
    window.location.href,
    '/pages/login.html?redirect=%2Fpages%2Fprofile.html%3Fnext%3D%2Fx',
  );
});

test('OTP login helpers send CSRF token, expected payloads, and cache the authenticated user', async () => {
  const auth = await loadAuth();
  installStorage();
  installCsrfCookie();

  const calls = [];
  globalThis.fetch = async (url, options) => {
    const target = String(url);
    const body = options.body ? JSON.parse(options.body) : null;
    calls.push({ target, body, headers: options.headers });

    if (target.includes('/auth/otp/request/')) {
      return jsonResponse({ detail: 'کد تأیید ارسال شد', resend_after_seconds: 60 });
    }
    if (target.includes('/auth/otp/login/')) {
      return jsonResponse({ detail: 'ورود موفق', user: API_USER });
    }
    return jsonResponse({ detail: 'not found' }, 404);
  };

  const req = await auth.requestLoginOtp('09151234567');
  assert.equal(req.ok, true);
  assert.deepEqual(calls[0].body, { mobile: '09151234567', purpose: 'login' });
  assert.equal(calls[0].headers['X-CSRFToken'], 'test-csrf-token');

  const loginRes = await auth.loginWithOtp('09151234567', '654321');
  assert.equal(loginRes.ok, true);
  assert.equal(loginRes.user.id, 'user-real-1');
  assert.deepEqual(calls[1].body, { mobile: '09151234567', code: '654321' });
  assert.equal(calls[1].headers['X-CSRFToken'], 'test-csrf-token');
  assert.equal(auth.getCurrentUser().id, 'user-real-1');
});

test('password reset and password change helpers follow the backend contract and propagate 429', async () => {
  const auth = await loadAuth();
  const values = installStorage({
    [KEYS.SESSION]: JSON.stringify({
      userId: DEMO_USER.id,
      role: 'user',
      expiresAt: Date.now() + 60_000,
    }),
  });
  installCsrfCookie();

  const calls = [];
  globalThis.fetch = async (url, options) => {
    const target = String(url);
    const body = options.body ? JSON.parse(options.body) : null;
    calls.push({ target, body, headers: options.headers });

    if (target.includes('/auth/otp/request/')) {
      return jsonResponse({ detail: 'در صورت معتبر بودن ارسال می‌شود', resend_after_seconds: 60 });
    }
    if (target.includes('/auth/otp/verify/')) {
      return jsonResponse({ verified: true, verification_token: 'reset.proof.token' });
    }
    if (target.includes('/auth/password/reset/')) {
      return jsonResponse({ detail: 'رمز بازیابی شد', revoked_sessions_count: 2 });
    }
    if (target.includes('/auth/password/change/')) {
      return jsonResponse(
        {
          detail: 'تعداد درخواست‌ها بیش از حد مجاز است.',
          code: 'rate_limited',
          retry_after_seconds: 120,
        },
        429,
      );
    }
    return jsonResponse({ detail: 'not found' }, 404);
  };

  assert.equal((await auth.requestPasswordResetOtp('09151234567')).ok, true);
  assert.deepEqual(calls[0].body, { mobile: '09151234567', purpose: 'reset_password' });

  const verified = await auth.verifyPasswordResetOtp('09151234567', '123456');
  assert.equal(verified.ok, true);
  assert.equal(verified.data.verification_token, 'reset.proof.token');

  const resetRes = await auth.resetPasswordWithOtp({
    mobile: '09151234567',
    verificationToken: 'reset.proof.token',
    newPassword: 'NewStrongPassword1405!',
  });
  assert.equal(resetRes.ok, true);
  assert.equal(resetRes.revokedSessionsCount, 2);
  assert.equal(values.has(KEYS.SESSION), false);
  assert.deepEqual(calls[2].body, {
    mobile: '09151234567',
    verification_token: 'reset.proof.token',
    new_password: 'NewStrongPassword1405!',
  });

  const changeRes = await auth.changePassword({
    currentPassword: 'OldPassword1405!',
    newPassword: 'NewStrongPassword1405!',
  });
  assert.equal(changeRes.ok, false);
  assert.equal(changeRes.status, 429);
  assert.equal(changeRes.code, 'rate_limited');
  assert.equal(changeRes.retryAfterSeconds, 120);
  assert.equal(calls[3].headers['X-CSRFToken'], 'test-csrf-token');
});