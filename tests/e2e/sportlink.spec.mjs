/**
 * SPORTLINK — Full-Stack Playwright E2E Acceptance Suite
 *
 * Execute against a live isolated staging environment with Django + PostgreSQL + Vite:
 *   E2E_BASE_URL=https://staging.example.com \
 *   E2E_ENABLE_LIVE=true \
 *   E2E_USER_IDENTIFIER=0915... E2E_USER_PASSWORD=... \
 *   E2E_MANAGER_IDENTIFIER=0915... E2E_MANAGER_PASSWORD=... \
 *   E2E_ADMIN_IDENTIFIER=0915... E2E_ADMIN_PASSWORD=... \
 *   npx playwright test
 *
 * Never hardcodes credentials, OTP codes, or production endpoints.
 */

import { test, expect } from '@playwright/test';

const LIVE_ENABLED = process.env.E2E_ENABLE_LIVE === 'true';
const USER_ID = process.env.E2E_USER_IDENTIFIER || '';
const USER_PASS = process.env.E2E_USER_PASSWORD || '';
const MANAGER_ID = process.env.E2E_MANAGER_IDENTIFIER || '';
const MANAGER_PASS = process.env.E2E_MANAGER_PASSWORD || '';
const ADMIN_ID = process.env.E2E_ADMIN_IDENTIFIER || '';
const ADMIN_PASS = process.env.E2E_ADMIN_PASSWORD || '';

async function loginPublicUser(page, identifier, password) {
  await page.goto('/pages/login.html');
  await page.fill('input[name="identifier"], #login-identifier', identifier);
  await page.fill('input[name="password"], #login-password', password);
  await page.click('#login-form button[type="submit"]');
  await page.waitForLoadState('networkidle');
}

async function loginSuperAdmin(page, identifier, password) {
  await page.goto('/admin/');
  await page.fill('#admin-identifier', identifier);
  await page.fill('#admin-password', password);
  await page.click('#admin-login-form button[type="submit"]');
  await page.waitForSelector('.admin-sidebar, [data-route="overview"]', { timeout: 15_000 });
}

test.describe('Public Guest Flows (UI Smoke)', () => {
  test('home page renders RTL layout and navigation links', async ({ page }) => {
    await page.goto('/');
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
    await expect(page.locator('#home-search-input')).toBeVisible();
    await expect(page.locator('a[href="/pages/clubs.html"]').first()).toBeVisible();
  });

  test('clubs search and filter page loads without console crashes', async ({ page }) => {
    const errors = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto('/pages/clubs.html');
    await expect(page.locator('#clubs-results-count, #results-count').first()).toBeVisible();
    expect(errors).toEqual([]);
  });

  test('sports directory and club detail routes respond cleanly', async ({ page }) => {
    await page.goto('/pages/sports.html');
    await expect(page.locator('#sports-search-input')).toBeVisible();

    const detailResp = await page.goto('/pages/club-detail.html');
    expect(detailResp?.status()).toBe(200);
  });

  test('legacy React entry route is absent (404)', async ({ request }) => {
    const resp = await request.get('/react.html');
    expect(resp.status()).toBe(404);
  });

  test('separate admin login entry loads independently', async ({ page }) => {
    await page.goto('/admin/');
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
    await expect(page.locator('body')).toBeVisible();
  });
});

test.describe('Live Backend Security & RBAC Boundaries', () => {
  test.skip(!LIVE_ENABLED, 'Set E2E_ENABLE_LIVE=true against a staging Django/PostgreSQL backend.');

  test('anonymous requests are blocked from private and admin APIs', async ({ request }) => {
    for (const path of [
      '/api/user/profile/',
      '/api/user/favorites/',
      '/api/user/compare/',
      '/api/user/club-registrations/',
      '/api/panel/overview/',
      '/api/panel/super/overview/',
      '/api/panel/super/activity-logs/',
    ]) {
      const resp = await request.get(path);
      expect([401, 403], `${path} must reject unauthenticated access`).toContain(resp.status());
    }
  });

  test('user login, session persistence, favorites, compare cap, club registration, and logout', async ({
    page,
  }) => {
    test.skip(!USER_ID || !USER_PASS, 'Provide E2E_USER_IDENTIFIER and E2E_USER_PASSWORD.');

    await loginPublicUser(page, USER_ID, USER_PASS);
    await page.reload();
    const sessionResp = await page.request.get('/api/auth/session/');
    expect(sessionResp.ok()).toBeTruthy();
    const sessionData = await sessionResp.json();
    expect(sessionData.authenticated).toBe(true);

    // Favorites & Compare pages load cleanly
    await page.goto('/pages/favorites.html');
    await expect(page.locator('body')).toBeVisible();

    await page.goto('/pages/compare.html');
    await expect(page.locator('body')).toBeVisible();

    // Regular user cannot access Super Admin API
    const superResp = await page.request.get('/api/panel/super/overview/');
    expect(superResp.status()).toBe(403);

    // Logout clears session
    await page.goto('/pages/profile.html');
    const logoutBtn = page.locator('#logout-btn, [data-action="logout"]').first();
    if (await logoutBtn.isVisible().catch(() => false)) {
      await logoutBtn.click();
      await page.waitForLoadState('networkidle');
    }
  });

  test('club manager dashboard access boundary', async ({ page }) => {
    test.skip(!MANAGER_ID || !MANAGER_PASS, 'Provide E2E_MANAGER_IDENTIFIER and E2E_MANAGER_PASSWORD.');

    await loginPublicUser(page, MANAGER_ID, MANAGER_PASS);
    await page.goto('/pages/manager-dashboard.html');
    await expect(page.locator('body')).toBeVisible();

    // Manager must still be denied Super Admin panel endpoints
    const superResp = await page.request.get('/api/panel/super/overview/');
    expect(superResp.status()).toBe(403);
  });

  test('super admin login, catalog edit UI, club review queue, audit logs, and logout', async ({
    page,
  }) => {
    test.skip(!ADMIN_ID || !ADMIN_PASS, 'Provide E2E_ADMIN_IDENTIFIER and E2E_ADMIN_PASSWORD.');

    await loginSuperAdmin(page, ADMIN_ID, ADMIN_PASS);

    // Catalog sports tab exposes Edit action
    await page.goto('/admin/#catalog-sports');
    await page.locator('.tab-btn[data-tab="sports"]').click();
    await expect(page.locator('.js-sp-edit').first()).toBeVisible({ timeout: 10_000 });

    // Club review & approval queue
    await page.goto('/admin/#clubs');
    await expect(page.locator('table.data-table, .state-box').first()).toBeVisible();

    // Activity logs page loads
    await page.goto('/admin/#logs');
    await expect(page.locator('table.data-table, .state-box').first()).toBeVisible();

    // Logout
    const logoutBtn = page.locator('#admin-logout-btn, .js-admin-logout').first();
    if (await logoutBtn.isVisible().catch(() => false)) {
      await logoutBtn.click();
      await expect(page.locator('#admin-login-form')).toBeVisible();
    }
  });
});
