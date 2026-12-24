/**
 * SPORTLINK Super Admin — Application Shell, Sidebar, Hash Router & Session Lifecycle
 */

import { AdminApi, onSessionExpired } from './api.js';
import {
  clearAdminUser,
  getAdminUser,
  renderBackendErrorScreen,
  renderForbiddenScreen,
  renderLoginScreen,
  verifyAdminSession,
} from './auth.js';
import { closeModal, escapeHtml, formatNumberFa, roleLabelFa, showToast } from './utils.js';
import { renderAnalyticsView } from './views/analytics.js';
import { renderApplicationsView } from './views/applications.js';
import { renderCatalogGeoView } from './views/catalog-geo.js';
import { renderCatalogSportsView } from './views/catalog-sports.js';
import { renderClubsView } from './views/clubs.js';
import { renderDashboardView } from './views/dashboard.js';
import { renderLogsView } from './views/logs.js';
import { renderManagersView } from './views/managers.js';
import { renderSettingsView } from './views/settings.js';
import { renderUsersView } from './views/users.js';

const ICONS = {
  dashboard: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/></svg>',
  clubs: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 21h18"/><path d="M5 21V7l7-4 7 4v14"/><path d="M9 9h1m4 0h1m-6 4h1m4 0h1"/></svg>',
  applications: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2"/><rect x="9" y="3" width="6" height="4" rx="1"/><path d="m9 14 2 2 4-4"/></svg>',
  users: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
  managers: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>',
  sports: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M3.6 9h16.8M3.6 15h16.8M12 3a15 15 0 0 1 0 18M12 3a15 15 0 0 0 0 18"/></svg>',
  geography: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/></svg>',
  analytics: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18"/><path d="m19 9-5 5-4-4-3 3"/></svg>',
  logs: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 8v4l3 3"/><circle cx="12" cy="12" r="9"/></svg>',
  settings: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.604.852.997 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>',
  logout: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>',
  menu: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>',
  collapse: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><line x1="15" y1="3" x2="15" y2="21"/></svg>',
};

const NAV_ROUTES = [
  { key: 'dashboard', label: 'داشبورد', render: renderDashboardView },
  { key: 'clubs', label: 'مدیریت باشگاه‌ها', render: renderClubsView },
  { key: 'applications', label: 'درخواست‌های باشگاه‌ها', render: renderApplicationsView, hasBadge: true },
  { key: 'users', label: 'مدیریت کاربران', render: renderUsersView },
  { key: 'managers', label: 'مدیران باشگاه', render: renderManagersView },
  { key: 'sports', label: 'دسته‌بندی ورزش‌ها', render: renderCatalogSportsView },
  { key: 'geography', label: 'محله‌ها و امکانات', render: renderCatalogGeoView },
  { key: 'analytics', label: 'گزارش‌ها و آمار', render: renderAnalyticsView },
  { key: 'logs', label: 'تاریخچه فعالیت‌ها', render: renderLogsView },
  { key: 'settings', label: 'تنظیمات سامانه', render: renderSettingsView },
];

const routeMap = new Map(NAV_ROUTES.map((r) => [r.key, r]));
let activeRouteKey = 'dashboard';
let shellMounted = false;
let pendingBadgeCount = 0;

const root = document.getElementById('admin-root');

function readHashRoute() {
  const raw = window.location.hash.replace(/^#\/?/, '').trim();
  return routeMap.has(raw) ? raw : 'dashboard';
}

function setPendingCount(count) {
  pendingBadgeCount = Math.max(0, Number(count || 0));
  const el = document.getElementById('nav-apps-badge');
  if (!el) return;
  if (pendingBadgeCount > 0) {
    el.textContent = formatNumberFa(pendingBadgeCount);
    el.classList.remove('hidden');
  } else {
    el.textContent = '';
    el.classList.add('hidden');
  }
}

async function refreshPendingBadge() {
  try {
    const data = await AdminApi.overview();
    const c = data?.counts || {};
    const total =
      Number(c.clubs_pending || 0) +
      Number(c.management_requests_pending || 0) +
      Number(c.change_requests_pending || 0) +
      Number(c.reports_open || 0) +
      Number(c.contact_messages_open || 0);
    setPendingCount(total);
  } catch {
    // non-fatal badge refresh
  }
}

function setMobileDrawer(open) {
  const shell = document.getElementById('admin-shell');
  const backdrop = document.getElementById('sidebar-backdrop');
  shell?.classList.toggle('is-mobile-open', open);
  backdrop?.classList.toggle('hidden', !open);
}

async function navigate(routeKey, { pushHash = true } = {}) {
  const target = routeMap.has(routeKey) ? routeKey : 'dashboard';
  activeRouteKey = target;
  if (pushHash && window.location.hash !== `#/${target}`) {
    window.location.hash = `#/${target}`;
  }
  setMobileDrawer(false);

  const route = routeMap.get(target);
  const bc = document.getElementById('admin-breadcrumb-current');
  if (bc) bc.textContent = route.label;

  document.querySelectorAll('.sidebar-nav .nav-item[data-route]').forEach((btn) => {
    const isAct = btn.dataset.route === target;
    btn.classList.toggle('is-active', isAct);
    btn.setAttribute('aria-current', isAct ? 'page' : 'false');
  });

  const viewHost = document.getElementById('admin-view-host');
  if (!viewHost) return;
  closeModal();
  await route.render(viewHost, {
    navigate: (k) => navigate(k),
    setPendingCount,
    refreshPendingBadge,
  });
}

function mountShell(user) {
  shellMounted = true;
  const displayName = `${user?.first_name || ''} ${user?.last_name || ''}`.trim() || user?.mobile || 'مدیر کل';
  const initial = displayName.slice(0, 1);

  root.innerHTML = `
    <div class="admin-shell" id="admin-shell">
      <div class="sidebar-backdrop hidden" id="sidebar-backdrop"></div>

      <aside class="sidebar" aria-label="منوی مدیریت کل">
        <div class="sidebar-top">
          <div class="sidebar-brand">
            <div class="brand-wordmark" dir="ltr">
              <span class="wm-sport">SPORT</span><span class="wm-link">LINK</span>
            </div>
          </div>
          <button type="button" class="btn-icon desktop-collapse-btn" id="sidebar-collapse-btn" aria-label="جمع‌کردن یا بازکردن منو" title="جمع‌کردن منو">
            ${ICONS.collapse}
          </button>
        </div>

        <nav class="sidebar-nav">
          ${NAV_ROUTES.map(
            (r) => `
              <button type="button" class="nav-item" data-route="${r.key}" title="${escapeHtml(r.label)}">
                ${ICONS[r.key] || ''}
                <span class="nav-item-label">${escapeHtml(r.label)}</span>
                ${r.hasBadge ? `<span class="nav-count hidden" id="nav-apps-badge"></span>` : ''}
              </button>`
          ).join('')}
          <div class="nav-sep"></div>
          <button type="button" class="nav-item is-danger" id="admin-logout-btn" title="خروج از حساب">
            ${ICONS.logout}
            <span class="nav-item-label">خروج از حساب</span>
          </button>
        </nav>

        <div class="sidebar-profile">
          <div class="profile-avatar" aria-hidden="true">${escapeHtml(initial)}</div>
          <div class="profile-meta">
            <div class="profile-name">${escapeHtml(displayName)}</div>
            <div class="profile-role">${escapeHtml(roleLabelFa(user?.role))}</div>
          </div>
        </div>
      </aside>

      <div class="main-area">
        <header class="topbar">
          <div class="topbar-start">
            <button type="button" class="btn-icon mobile-menu-btn" id="mobile-menu-btn" aria-label="بازکردن منو">
              ${ICONS.menu}
            </button>
            <div class="breadcrumb">
              <span>پنل مدیریت کل</span>
              <span>/</span>
              <strong id="admin-breadcrumb-current">داشبورد</strong>
            </div>
          </div>
          <div class="topbar-actions">
            <a href="/" class="btn btn-ghost btn-sm">مشاهده وب‌سایت</a>
            <button type="button" class="btn btn-sm" id="topbar-refresh-btn">تازه‌سازی</button>
          </div>
        </header>

        <main class="view-container" id="admin-view-host"></main>
      </div>
    </div>
  `;

  document.querySelectorAll('.sidebar-nav .nav-item[data-route]').forEach((btn) => {
    btn.addEventListener('click', () => navigate(btn.dataset.route));
  });

  document.getElementById('sidebar-collapse-btn')?.addEventListener('click', () => {
    document.getElementById('admin-shell')?.classList.toggle('is-collapsed');
  });

  document.getElementById('mobile-menu-btn')?.addEventListener('click', () => setMobileDrawer(true));
  document.getElementById('sidebar-backdrop')?.addEventListener('click', () => setMobileDrawer(false));

  document.getElementById('topbar-refresh-btn')?.addEventListener('click', () => {
    navigate(activeRouteKey, { pushHash: false });
    refreshPendingBadge();
  });

  document.getElementById('admin-logout-btn')?.addEventListener('click', async () => {
    await AdminApi.logout().catch(() => null);
    clearAdminUser();
    shellMounted = false;
    showLogin('با موفقیت از حساب مدیریت خارج شدید.');
  });

  if (pendingBadgeCount > 0) setPendingCount(pendingBadgeCount);
  navigate(readHashRoute(), { pushHash: false });
  if (readHashRoute() !== 'dashboard') refreshPendingBadge();
}

function showLogin(notice = '') {
  shellMounted = false;
  closeModal();
  renderLoginScreen(root, {
    notice,
    onSuccess: (user) => {
      showToast('ورود به پنل مدیریت کل انجام شد.', 'ok');
      mountShell(user);
    },
  });
}

async function bootstrap() {
  const result = await verifyAdminSession();
  if (result.status === 'authorized') {
    mountShell(result.user);
    return;
  }
  if (result.status === 'forbidden') {
    renderForbiddenScreen(root, result.user, {
      onLogout: () => showLogin('از حساب قبلی خارج شدید. با حساب مدیر کل وارد شوید.'),
    });
    return;
  }
  if (result.status === 'error') {
    renderBackendErrorScreen(root, result.error, { onRetry: bootstrap });
    return;
  }
  showLogin();
}

onSessionExpired(() => {
  if (!shellMounted && !getAdminUser()) return;
  clearAdminUser();
  shellMounted = false;
  showLogin('نشست کاربری شما منقضی شده است. لطفاً مجدداً وارد شوید.');
});

window.addEventListener('hashchange', () => {
  if (shellMounted) navigate(readHashRoute(), { pushHash: false });
});

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    closeModal();
    setMobileDrawer(false);
  }
});

bootstrap();
