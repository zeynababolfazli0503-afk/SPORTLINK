/**
 * SPORTLINK — Main Admin Dashboard Controller
 * Accessible ONLY to super_admin or sub_admin, else 403.
 * - In backend mode (`isBackendSessionUser()`), ALL 12 sections connect to real
 *   `/api/panel/*` RBAC endpoints. Section visibility uses server-returned
 *   `user.adminPermissions` strictly (never hardcoded defaults), and the server
 *   independently enforces RBAC and writes `admin_activity_logs` on every action.
 * - LocalStorage demo path remains strictly for non-backend local development.
 */

import { getCurrentUser, isAdminRole, isBackendSessionUser } from '../auth.js';
import {
  getUsers,
  saveUsers,
  getClubs,
  saveClubs,
  getSportsList,
  getManagementRequests,
  saveManagementRequests,
  getChangeRequests,
  saveChangeRequests,
  getReports,
  saveReports,
  getActivityLogs,
  appendActivityLog,
  getSettings,
  saveSettings,
  getCurrentJalaliDate,
} from '../storage.js';
import { MASHHAD_NEIGHBORHOODS, CLUB_TYPES, CATEGORIES, IMAGES, formatNumberFa } from '../data.js';
import { pushNotification } from '../notifications.js';
import { toJalaliDate } from '../date.js';
import { requireAuthOrRedirect, redirectTo403 } from '../router.js';
import { canAccessAdminSection, getAdminNavItems } from '../admin-rbac.js';
import { fetchCatalogReferenceData } from '../api/catalog.js';
import {
  createAdminAnnouncement,
  createAdminClub,
  fetchAdminActivityLogs,
  fetchAdminAnalytics,
  fetchAdminAnnouncements,
  fetchAdminChangeRequests,
  fetchAdminClubs,
  fetchAdminContactMessages,
  fetchAdminManagementRequests,
  fetchAdminReports,
  fetchAdminSettings,
  fetchAdminSports,
  fetchAdminSubAdmins,
  fetchAdminSummary,
  fetchAdminUsers,
  reviewAdminChangeRequest,
  reviewAdminManagementRequest,
  reviewAdminReport,
  updateAdminClubStatus,
  updateAdminContactMessageStatus,
  updateAdminSettings,
  updateAdminSportStatus,
  updateAdminSubAdminPermissions,
  updateAdminUserStatus,
} from '../api/admin.js';
import { escapeHtml, escapeCsvCell, showToast, openModal } from '../components/ui.js';

const SUB_ADMIN_PERM_OPTIONS = [
  ['users', 'مدیریت کاربران'],
  ['clubs', 'مدیریت باشگاه‌ها'],
  ['sports', 'مدیریت رشته‌ها'],
  ['changes', 'بررسی تغییرات'],
  ['reports', 'بررسی گزارش‌ها'],
  ['announcements', 'اطلاعیه‌های رسمی'],
  ['analytics', 'گزارش‌ها و آمار'],
  ['settings', 'تنظیمات عمومی'],
  ['activity_log', 'گزارش فعالیت'],
];

function exportExcelCsv(filename, headers, rows) {
  const csvLines = [
    headers.map(escapeCsvCell).join(','),
    ...rows.map((r) => r.map(escapeCsvCell).join(',')),
  ];
  const blob = new Blob(['\uFEFF' + csvLines.join('\n')], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
  showToast({ type: 'success', message: 'فایل گزارش Excel (CSV) دانلود شد.' });
}

function promptReasonModal({ title, label, placeholder, confirmText = 'ثبت' }) {
  return new Promise((resolve) => {
    let settled = false;
    const { dialog, close } = openModal({
      title,
      bodyHtml: `
        <form id="adm-reason-form" class="form-stack">
          <div class="form-group">
            <label class="form-label" for="adm-reason-input">${escapeHtml(label)}</label>
            <textarea id="adm-reason-input" class="form-textarea" required minlength="5" maxlength="1000" placeholder="${escapeHtml(placeholder)}"></textarea>
          </div>
          <div class="modal-actions" style="margin-top:0;">
            <button type="button" class="btn btn-ghost" id="adm-reason-cancel">انصراف</button>
            <button type="submit" class="btn btn-primary">${escapeHtml(confirmText)}</button>
          </div>
        </form>
      `,
    });
    const finish = (val) => {
      if (settled) return;
      settled = true;
      close();
      resolve(val);
    };
    dialog.querySelector('#adm-reason-cancel')?.addEventListener('click', () => finish(null));
    dialog.addEventListener('close', () => finish(null));
    dialog.querySelector('#adm-reason-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      const val = dialog.querySelector('#adm-reason-input')?.value?.trim() || '';
      if (val.length < 5) return;
      finish(val);
    });
  });
}

export function initAdminDashboardPage() {
  const user = getCurrentUser();
  if (!user) {
    requireAuthOrRedirect();
    return;
  }
  if (!isAdminRole(user)) {
    redirectTo403();
    return;
  }

  const root = document.getElementById('admin-dashboard-root');
  if (!root) return;

  if (isBackendSessionUser()) {
    const banner = document.getElementById('admin-mode-banner');
    if (banner) {
      banner.textContent = 'متصل به سرور SPORTLINK: کنترل دسترسی (RBAC) و ثبت گزارش فعالیت مدیران در سمت سرور فعال است.';
      banner.className = 'form-alert is-success';
    }
    initBackendAdminDashboard(root, user);
    return;
  }

  initDemoAdminDashboard(root, user);
}

// ---------------------------------------------------------------------------
// REAL BACKEND-CONNECTED ADMIN DASHBOARD
// ---------------------------------------------------------------------------

function initBackendAdminDashboard(root, user) {
  const isSuper = user.role === 'super_admin';
  // Strictly trust server-issued permissions — never fall back to demo defaults.
  const permissions = isSuper
    ? ['all']
    : Array.isArray(user.adminPermissions)
      ? user.adminPermissions
      : [];
  const canAccess = (perm) => canAccessAdminSection(user.role, permissions, perm);
  const navItems = getAdminNavItems(user.role, permissions);
  const allowedTabIds = new Set(navItems.map((n) => n.id));

  let activeTab = 'dashboard';
  if (!allowedTabIds.has(activeTab)) activeTab = 'dashboard';

  const loadTabContent = async (bodyEl) => {
    bodyEl.innerHTML = `<div class="card"><p style="color:var(--text-muted);margin:0;">در حال بارگذاری اطلاعات از سرور...</p></div>`;
    try {
      if (activeTab === 'dashboard') {
        await renderDashboardTab(bodyEl);
      } else if (activeTab === 'users' && canAccess('users')) {
        await renderUsersTab(bodyEl);
      } else if (activeTab === 'clubs' && canAccess('clubs')) {
        await renderClubsTab(bodyEl);
      } else if (activeTab === 'sports' && canAccess('sports')) {
        await renderSportsTab(bodyEl);
      } else if (activeTab === 'club_requests' && canAccess('clubs')) {
        await renderClubRequestsTab(bodyEl);
      } else if (activeTab === 'mgmt_requests' && canAccess(['users', 'clubs'])) {
        await renderMgmtRequestsTab(bodyEl);
      } else if (activeTab === 'changes' && canAccess('changes')) {
        await renderChangesTab(bodyEl);
      } else if (activeTab === 'reports' && canAccess('reports')) {
        await renderReportsTab(bodyEl);
      } else if (activeTab === 'announcements' && canAccess('announcements')) {
        await renderAnnouncementsTab(bodyEl);
      } else if (activeTab === 'analytics' && canAccess('analytics')) {
        await renderAnalyticsTab(bodyEl);
      } else if (activeTab === 'settings' && canAccess('settings')) {
        await renderSettingsTab(bodyEl);
      } else if (activeTab === 'activity_log' && canAccess('activity_log')) {
        await renderActivityLogTab(bodyEl);
      } else {
        bodyEl.innerHTML = `<div class="card"><p style="color:var(--text-muted);margin:0;">شما مجوز دسترسی به این بخش را ندارید.</p></div>`;
      }
    } catch (err) {
      bodyEl.innerHTML = `
        <div class="card">
          <div class="form-alert is-error">${escapeHtml(err?.message || 'خطا در ارتباط با سرور.')}</div>
          <button type="button" class="btn btn-primary btn-sm" id="adm-tab-retry" style="margin-top:0.75rem;">تلاش مجدد</button>
        </div>
      `;
      document.getElementById('adm-tab-retry')?.addEventListener('click', () => loadTabContent(bodyEl));
    }
  };

  const renderShell = () => {
    root.innerHTML = `
      <div class="container">
        <div class="workspace-shell">
          <aside class="workspace-sidebar" aria-label="منوی پنل مدیریت SPORTLINK">
            <div style="padding:0.5rem 0.75rem 1rem;border-bottom:1px solid var(--border-subtle);margin-bottom:0.75rem;">
              <div style="font-weight:700;">${escapeHtml(user.firstName)} ${escapeHtml(user.lastName)}</div>
              <div style="font-size:0.8125rem;color:var(--accent-gold);">${isSuper ? 'Super Admin (دسترسی کامل)' : 'Sub Admin (دسترسی محدود)'}</div>
            </div>
            <nav class="workspace-nav">
              ${navItems
                .map(
                  (item) => `
                  <button type="button" class="workspace-nav-btn js-adm-tab ${activeTab === item.id ? 'is-active' : ''}" data-tab="${item.id}">
                    <span>${escapeHtml(item.label)}</span>
                  </button>
                `,
                )
                .join('')}
            </nav>
          </aside>
          <section class="workspace-content" id="adm-tab-body"></section>
        </div>
      </div>
    `;

    root.querySelectorAll('.js-adm-tab').forEach((btn) => {
      btn.addEventListener('click', () => {
        const nextTab = btn.dataset.tab;
        activeTab = allowedTabIds.has(nextTab) ? nextTab : 'dashboard';
        renderShell();
      });
    });

    const bodyEl = document.getElementById('adm-tab-body');
    if (bodyEl) loadTabContent(bodyEl);
  };

  const renderDashboardTab = async (bodyEl) => {
    const data = await fetchAdminSummary();
    const c = data?.counts || {};
    const recentReports = Array.isArray(data?.recent_reports) ? data.recent_reports : [];
    const canExport = canAccess('analytics');

    bodyEl.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:1rem;margin-bottom:1.25rem;">
        <h2 style="margin:0;font-size:1.25rem;">نمای کلی پلتفرم SPORTLINK (آمار واقعی)</h2>
        ${canExport ? '<button type="button" class="btn btn-primary btn-sm" id="adm-export-dashboard">خروجی Excel آمار کل</button>' : ''}
      </div>

      <div class="kpi-grid">
        <div class="kpi-card"><div class="kpi-label">تعداد کاربران</div><div class="kpi-value">${formatNumberFa(c.users_total || 0)}</div></div>
        <div class="kpi-card"><div class="kpi-label">باشگاه‌های منتشرشده</div><div class="kpi-value">${formatNumberFa(c.clubs_published || 0)}</div></div>
        <div class="kpi-card"><div class="kpi-label">باشگاه‌های در انتظار تأیید</div><div class="kpi-value">${formatNumberFa(c.clubs_pending || 0)}</div></div>
        <div class="kpi-card"><div class="kpi-label">مجموع بازدیدها</div><div class="kpi-value">${formatNumberFa(c.total_views || 0)}</div></div>
        <div class="kpi-card"><div class="kpi-label">نمایش در جست‌وجو</div><div class="kpi-value">${formatNumberFa(c.total_search_impressions || 0)}</div></div>
        <div class="kpi-card"><div class="kpi-label">درخواست‌های مدیریت باز</div><div class="kpi-value">${formatNumberFa(c.management_requests_pending || 0)}</div></div>
        <div class="kpi-card"><div class="kpi-label">گزارش‌های کاربران</div><div class="kpi-value">${formatNumberFa(c.reports_total || 0)}</div></div>
        <div class="kpi-card"><div class="kpi-label">تغییرات در انتظار تأیید</div><div class="kpi-value">${formatNumberFa(c.change_requests_pending || 0)}</div></div>
      </div>

      ${
        canAccess('reports')
          ? `
            <div class="card">
              <h3 style="font-size:1.05rem;">آخرین گزارش‌های کاربران</h3>
              ${
                recentReports.length === 0
                  ? '<p style="color:var(--text-muted);margin:0;">گزارشی ثبت نشده است.</p>'
                  : `<div class="table-wrap"><table class="data-table table-responsive-cards">
                      <thead><tr><th>باشگاه</th><th>دسته‌بندی</th><th>وضعیت</th><th>تاریخ</th></tr></thead>
                      <tbody>
                        ${recentReports
                          .map(
                            (r) => `
                            <tr>
                              <td data-label="باشگاه">${escapeHtml(r.club_name)}</td>
                              <td data-label="دسته‌بندی">${escapeHtml(r.category_label)}</td>
                              <td data-label="وضعیت">${escapeHtml(r.status_label)}</td>
                              <td data-label="تاریخ" class="tabular-nums">${r.submitted_at ? escapeHtml(toJalaliDate(r.submitted_at)) : '—'}</td>
                            </tr>
                          `,
                          )
                          .join('')}
                      </tbody>
                    </table></div>`
              }
            </div>`
          : ''
      }
    `;

    if (canExport) {
      document.getElementById('adm-export-dashboard')?.addEventListener('click', async () => {
        try {
          const analytics = await fetchAdminAnalytics();
          exportExcelCsv(
            'sportlink-summary.csv',
            ['نام باشگاه', 'محله', 'نوع', 'وضعیت', 'بازدید', 'نمایش جستجو', 'کلیک تماس'],
            (analytics.results || []).map((row) => [
              row.name,
              row.neighborhood,
              row.type,
              row.status,
              row.views_count,
              row.search_impressions,
              row.phone_clicks,
            ]),
          );
        } catch (err) {
          showToast({ type: 'error', message: err?.message || 'تهیه خروجی ناموفق بود.' });
        }
      });
    }
  };

  const renderUsersTab = async (bodyEl, search = '') => {
    const data = await fetchAdminUsers({ q: search, page_size: 50 });
    const users = data?.results || [];
    bodyEl.innerHTML = `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.75rem;margin-bottom:1rem;">
          <h2 style="margin:0;font-size:1.2rem;">مدیریت کاربران (${formatNumberFa(data?.count || 0)})</h2>
          <form id="adm-user-search-form" style="display:flex;gap:0.5rem;">
            <input type="text" id="adm-user-search" class="form-control" style="min-height:36px;" placeholder="جست‌وجو نام/موبایل/ایمیل..." value="${escapeHtml(search)}" />
            <button type="submit" class="btn btn-secondary btn-sm">جست‌وجو</button>
          </form>
        </div>
        <div class="table-wrap">
          <table class="data-table table-responsive-cards">
            <thead><tr><th>نام و نام خانوادگی</th><th>موبایل</th><th>ایمیل</th><th>نقش</th><th>وضعیت</th><th>عملیات</th></tr></thead>
            <tbody>
              ${users
                .map((u) => {
                  const locked = u.role === 'super_admin' || u.id === user.id || (u.role === 'sub_admin' && !isSuper);
                  return `
                    <tr>
                      <td data-label="نام">${escapeHtml(u.full_name)}</td>
                      <td data-label="موبایل" class="tabular-nums">${escapeHtml(u.mobile)}</td>
                      <td data-label="ایمیل" class="en-wordmark">${escapeHtml(u.email || '—')}</td>
                      <td data-label="نقش">${escapeHtml(u.role)}</td>
                      <td data-label="وضعیت">${u.is_active ? 'فعال' : 'غیرفعال'}</td>
                      <td data-label="عملیات">
                        ${
                          locked
                            ? '—'
                            : `<button type="button" class="btn btn-secondary btn-sm js-adm-toggle-user" data-id="${escapeHtml(u.id)}" data-next="${u.is_active ? 'false' : 'true'}">${u.is_active ? 'تعلیق' : 'فعال‌سازی'}</button>`
                        }
                      </td>
                    </tr>
                  `;
                })
                .join('')}
            </tbody>
          </table>
        </div>
      </div>
    `;

    document.getElementById('adm-user-search-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      renderUsersTab(bodyEl, document.getElementById('adm-user-search').value.trim());
    });

    bodyEl.querySelectorAll('.js-adm-toggle-user').forEach((btn) => {
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        try {
          const nextActive = btn.dataset.next === 'true';
          const res = await updateAdminUserStatus(btn.dataset.id, nextActive);
          showToast({ type: 'success', message: res.detail });
          renderUsersTab(bodyEl, search);
        } catch (err) {
          showToast({ type: 'error', message: err?.message || 'تغییر وضعیت کاربر ناموفق بود.' });
          btn.disabled = false;
        }
      });
    });
  };

  const renderClubsTab = async (bodyEl, search = '') => {
    const [data, refData] = await Promise.all([
      fetchAdminClubs({ q: search, page_size: 50 }),
      fetchCatalogReferenceData(),
    ]);
    const clubs = data?.results || [];
    const neighborhoods = refData?.neighborhoods || [];
    const clubTypes = refData?.clubTypes || [];

    bodyEl.innerHTML = `
      <div class="card">
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0.75rem;margin-bottom:1rem;">
          <h2 style="margin:0;font-size:1.2rem;">مدیریت باشگاه‌ها (${formatNumberFa(data?.count || 0)})</h2>
          <div style="display:flex;gap:0.5rem;flex-wrap:wrap;">
            <form id="adm-club-search-form" style="display:flex;gap:0.5rem;">
              <input type="text" id="adm-club-search" class="form-control" style="min-height:36px;" placeholder="نام یا محله..." value="${escapeHtml(search)}" />
              <button type="submit" class="btn btn-secondary btn-sm">جست‌وجو</button>
            </form>
            <button type="button" class="btn btn-primary btn-sm" id="adm-direct-add-club">ثبت مستقیم باشگاه</button>
          </div>
        </div>
        <div class="table-wrap">
          <table class="data-table table-responsive-cards">
            <thead><tr><th>نام باشگاه</th><th>محله</th><th>نوع</th><th>مدیر</th><th>وضعیت</th><th>عملیات</th></tr></thead>
            <tbody>
              ${clubs
                .map(
                  (c) => `
                  <tr>
                    <td data-label="نام">${escapeHtml(c.name)}</td>
                    <td data-label="محله">${escapeHtml(c.neighborhood_name)}</td>
                    <td data-label="نوع">${escapeHtml(c.type_name)}</td>
                    <td data-label="مدیر">${escapeHtml(c.manager_name || '—')}</td>
                    <td data-label="وضعیت"><span class="status-label ${c.status === 'published' ? 'is-approved' : c.status === 'rejected' ? 'is-rejected' : 'is-pending'}">${escapeHtml(c.status_label)}</span></td>
                    <td data-label="عملیات">
                      <button type="button" class="btn btn-secondary btn-sm js-adm-toggle-club" data-id="${escapeHtml(c.id)}" data-status="${c.status === 'published' ? 'archived' : 'published'}">
                        ${c.status === 'published' ? 'توقف انتشار' : 'انتشار'}
                      </button>
                    </td>
                  </tr>
                `,
                )
                .join('')}
            </tbody>
          </table>
        </div>
      </div>
    `;

    document.getElementById('adm-club-search-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      renderClubsTab(bodyEl, document.getElementById('adm-club-search').value.trim());
    });

    bodyEl.querySelectorAll('.js-adm-toggle-club').forEach((btn) => {
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        try {
          const res = await updateAdminClubStatus(btn.dataset.id, btn.dataset.status);
          showToast({ type: 'success', message: res.detail });
          renderClubsTab(bodyEl, search);
        } catch (err) {
          showToast({ type: 'error', message: err?.message || 'تغییر وضعیت باشگاه ناموفق بود.' });
          btn.disabled = false;
        }
      });
    });

    document.getElementById('adm-direct-add-club')?.addEventListener('click', () => {
      const { dialog, close } = openModal({
        title: 'ثبت مستقیم باشگاه در پایگاه داده',
        bodyHtml: `
          <form id="adm-new-club-form" class="form-stack">
            <div class="form-group">
              <label class="form-label" for="an-name">نام باشگاه</label>
              <input type="text" id="an-name" class="form-control" required maxlength="120" />
            </div>
            <div class="form-row-2">
              <div class="form-group">
                <label class="form-label" for="an-hood">محله</label>
                <select id="an-hood" class="form-select">${neighborhoods.map((h) => `<option value="${escapeHtml(String(h.id))}">${escapeHtml(h.name)}</option>`).join('')}</select>
              </div>
              <div class="form-group">
                <label class="form-label" for="an-type">نوع مجموعه</label>
                <select id="an-type" class="form-select">${clubTypes.map((t) => `<option value="${escapeHtml(String(t.id))}">${escapeHtml(t.name)}</option>`).join('')}</select>
              </div>
            </div>
            <div class="form-group">
              <label class="form-label" for="an-addr">آدرس کامل</label>
              <input type="text" id="an-addr" class="form-control" required maxlength="300" />
            </div>
            <div class="form-group">
              <label class="form-label" for="an-phone">شماره تماس</label>
              <input type="text" id="an-phone" class="form-control tabular-nums" required maxlength="40" />
            </div>
            <div class="modal-actions" style="margin-top:0;">
              <button type="button" class="btn btn-ghost" id="an-cancel">انصراف</button>
              <button type="submit" class="btn btn-primary" id="an-submit">ثبت و انتشار</button>
            </div>
          </form>
        `,
      });
      dialog.querySelector('#an-cancel')?.addEventListener('click', close);
      dialog.querySelector('#adm-new-club-form')?.addEventListener('submit', async (e) => {
        e.preventDefault();
        const submitBtn = dialog.querySelector('#an-submit');
        if (submitBtn) submitBtn.disabled = true;
        try {
          const res = await createAdminClub({
            name: dialog.querySelector('#an-name').value.trim(),
            neighborhood_id: Number(dialog.querySelector('#an-hood').value),
            club_type_id: Number(dialog.querySelector('#an-type').value),
            full_address: dialog.querySelector('#an-addr').value.trim(),
            phone: dialog.querySelector('#an-phone').value.trim(),
            status: 'published',
          });
          close();
          showToast({ type: 'success', message: res.detail });
          renderClubsTab(bodyEl, search);
        } catch (err) {
          showToast({ type: 'error', message: err?.message || 'ثبت باشگاه ناموفق بود.' });
          if (submitBtn) submitBtn.disabled = false;
        }
      });
    });
  };

  const renderSportsTab = async (bodyEl) => {
    const sports = await fetchAdminSports();
    bodyEl.innerHTML = `
      <div class="card">
        <h2 style="font-size:1.2rem;">مدیریت رشته‌های ورزشی (${formatNumberFa(sports.length)} رشته)</h2>
        <div class="table-wrap">
          <table class="data-table table-responsive-cards">
            <thead><tr><th>نام رشته</th><th>دسته‌بندی</th><th>باشگاه‌ها</th><th>وضعیت</th><th>عملیات</th></tr></thead>
            <tbody>
              ${sports
                .map(
                  (sp) => `
                  <tr>
                    <td data-label="رشته">${escapeHtml(sp.name)}</td>
                    <td data-label="دسته">${escapeHtml(sp.category_name)}</td>
                    <td data-label="باشگاه‌ها" class="tabular-nums">${formatNumberFa(sp.clubs_count)}</td>
                    <td data-label="وضعیت">${sp.is_active ? 'فعال' : 'غیرفعال'}</td>
                    <td data-label="عملیات">
                      <button type="button" class="btn btn-secondary btn-sm js-adm-sport-toggle" data-id="${escapeHtml(sp.id)}" data-next="${sp.is_active ? 'false' : 'true'}">${sp.is_active ? 'غیرفعال‌سازی' : 'فعال‌سازی'}</button>
                    </td>
                  </tr>
                `,
                )
                .join('')}
            </tbody>
          </table>
        </div>
      </div>
    `;
    bodyEl.querySelectorAll('.js-adm-sport-toggle').forEach((btn) => {
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        try {
          const res = await updateAdminSportStatus(btn.dataset.id, btn.dataset.next === 'true');
          showToast({ type: 'success', message: res.detail });
          renderSportsTab(bodyEl);
        } catch (err) {
          showToast({ type: 'error', message: err?.message || 'تغییر وضعیت رشته ناموفق بود.' });
          btn.disabled = false;
        }
      });
    });
  };

  const renderClubRequestsTab = async (bodyEl) => {
    const data = await fetchAdminClubs({ status: 'pending', page_size: 50 });
    const pendingClubs = data?.results || [];
    bodyEl.innerHTML = `
      <div class="card">
        <h2 style="font-size:1.2rem;">درخواست‌های ثبت باشگاه (${formatNumberFa(pendingClubs.length)})</h2>
        ${
          pendingClubs.length === 0
            ? '<p style="color:var(--text-muted);margin:0;">درخواست ثبت باشگاه جدیدی در انتظار بررسی نیست.</p>'
            : `<div class="form-stack">
                ${pendingClubs
                  .map(
                    (c) => `
                    <div class="notif-item">
                      <div>
                        <strong>${escapeHtml(c.name)}</strong>
                        <div class="meta-inline"><span>${escapeHtml(c.type_name)}</span><span>·</span><span>محله ${escapeHtml(c.neighborhood_name)}</span></div>
                        <p style="margin:0.4rem 0 0;font-size:0.875rem;color:var(--text-muted);">${escapeHtml(c.full_address)}</p>
                      </div>
                      <div style="display:flex;gap:0.5rem;flex-wrap:wrap;">
                        <button type="button" class="btn btn-primary btn-sm js-adm-approve-club" data-id="${escapeHtml(c.id)}">تأیید و انتشار</button>
                        <button type="button" class="btn btn-danger btn-sm js-adm-reject-club" data-id="${escapeHtml(c.id)}">رد درخواست</button>
                      </div>
                    </div>
                  `,
                  )
                  .join('')}
              </div>`
        }
      </div>
    `;
    bodyEl.querySelectorAll('.js-adm-approve-club').forEach((btn) => {
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        try {
          const res = await updateAdminClubStatus(btn.dataset.id, 'published');
          showToast({ type: 'success', message: res.detail });
          renderClubRequestsTab(bodyEl);
        } catch (err) {
          showToast({ type: 'error', message: err?.message || 'تأیید باشگاه ناموفق بود.' });
          btn.disabled = false;
        }
      });
    });
    bodyEl.querySelectorAll('.js-adm-reject-club').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const reason = await promptReasonModal({
          title: 'رد درخواست ثبت باشگاه',
          label: 'دلیل رد درخواست',
          placeholder: 'دلیل رد را برای اطلاع متقاضی بنویسید...',
          confirmText: 'ثبت رد',
        });
        if (!reason) return;
        btn.disabled = true;
        try {
          const res = await updateAdminClubStatus(btn.dataset.id, 'rejected', reason);
          showToast({ type: 'info', message: res.detail });
          renderClubRequestsTab(bodyEl);
        } catch (err) {
          showToast({ type: 'error', message: err?.message || 'رد درخواست ناموفق بود.' });
          btn.disabled = false;
        }
      });
    });
  };

  const renderMgmtRequestsTab = async (bodyEl) => {
    const data = await fetchAdminManagementRequests({ page_size: 50 });
    const reqs = data?.results || [];
    bodyEl.innerHTML = `
      <div class="card">
        <h2 style="font-size:1.2rem;">درخواست‌های مدیریت باشگاه (${formatNumberFa(data?.count || 0)})</h2>
        ${
          reqs.length === 0
            ? '<p style="color:var(--text-muted);margin:0;">درخواست مدیریتی ثبت نشده است.</p>'
            : `<div class="form-stack">
                ${reqs
                  .map(
                    (r) => `
                    <article class="notif-item">
                      <div>
                        <div class="meta-inline">
                          <strong>${escapeHtml(r.requested_club_name)}</strong>
                          <span class="meta-sep">·</span>
                          <span>${escapeHtml(r.applicant_first_name)} ${escapeHtml(r.applicant_last_name)} (${escapeHtml(r.applicant_mobile)})</span>
                          <span class="meta-sep">·</span>
                          <span class="status-label ${r.status === 'approved' ? 'is-approved' : r.status === 'rejected' ? 'is-rejected' : 'is-pending'}">${escapeHtml(r.status_label)}</span>
                        </div>
                        <div style="font-size:0.8125rem;color:var(--text-muted);margin-top:0.35rem;">مدرک: ${escapeHtml(r.document_name || 'ثبت‌نشده')} · ${r.submitted_at ? escapeHtml(toJalaliDate(r.submitted_at)) : '—'}</div>
                        ${r.review_reason ? `<div style="font-size:0.8125rem;color:#fca5a5;margin-top:0.35rem;">دلیل بررسی: ${escapeHtml(r.review_reason)}</div>` : ''}
                      </div>
                      ${
                        r.status === 'pending' || r.status === 'needs_revision'
                          ? `<div style="display:flex;gap:0.5rem;flex-wrap:wrap;">
                              <button type="button" class="btn btn-primary btn-sm js-adm-mr" data-id="${escapeHtml(r.id)}" data-status="approved">تأیید</button>
                              <button type="button" class="btn btn-secondary btn-sm js-adm-mr" data-id="${escapeHtml(r.id)}" data-status="needs_revision">نیازمند اصلاح</button>
                              <button type="button" class="btn btn-danger btn-sm js-adm-mr" data-id="${escapeHtml(r.id)}" data-status="rejected">رد</button>
                            </div>`
                          : ''
                      }
                    </article>
                  `,
                  )
                  .join('')}
              </div>`
        }
      </div>
    `;
    bodyEl.querySelectorAll('.js-adm-mr').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const nextStatus = btn.dataset.status;
        let reason = '';
        if (nextStatus === 'needs_revision' || nextStatus === 'rejected') {
          reason = await promptReasonModal({
            title: nextStatus === 'rejected' ? 'رد درخواست مدیریت' : 'درخواست اصلاح مدارک',
            label: 'توضیح برای متقاضی',
            placeholder: 'لطفاً دلیل یا اصلاحیه موردنیاز را وارد کنید...',
            confirmText: 'ثبت نتیجه',
          });
          if (!reason) return;
        }
        btn.disabled = true;
        try {
          const res = await reviewAdminManagementRequest(btn.dataset.id, nextStatus, reason);
          showToast({ type: 'success', message: res.detail });
          renderMgmtRequestsTab(bodyEl);
        } catch (err) {
          showToast({ type: 'error', message: err?.message || 'بررسی درخواست مدیریت ناموفق بود.' });
          btn.disabled = false;
        }
      });
    });
  };

  const renderChangesTab = async (bodyEl) => {
    const data = await fetchAdminChangeRequests({ page_size: 50 });
    const reqs = data?.results || [];
    bodyEl.innerHTML = `
      <div class="card">
        <h2 style="font-size:1.2rem;">بررسی تغییرات اطلاعات باشگاه‌ها (${formatNumberFa(data?.count || 0)})</h2>
        ${
          reqs.length === 0
            ? '<p style="color:var(--text-muted);margin:0;">درخواست تغییری ثبت نشده است.</p>'
            : `<div class="form-stack">
                ${reqs
                  .map(
                    (r) => `
                    <div class="notif-item">
                      <div>
                        <div class="meta-inline">
                          <strong>${escapeHtml(r.club_name)}</strong>
                          <span class="meta-sep">·</span>
                          <span>${escapeHtml(r.field_label)}</span>
                          <span class="meta-sep">·</span>
                          <span class="status-label ${r.status === 'approved' ? 'is-approved' : r.status === 'rejected' ? 'is-rejected' : 'is-pending'}">${escapeHtml(r.status_label)}</span>
                        </div>
                        <div style="font-size:0.875rem;margin-top:0.35rem;">قبلی: ${escapeHtml(r.old_value_text || '—')} ← جدید: <strong>${escapeHtml(r.new_value_text)}</strong></div>
                        ${r.review_reason ? `<div style="font-size:0.8125rem;color:#fca5a5;margin-top:0.25rem;">دلیل رد: ${escapeHtml(r.review_reason)}</div>` : ''}
                      </div>
                      ${
                        r.status === 'pending'
                          ? `<div style="display:flex;gap:0.5rem;">
                              <button type="button" class="btn btn-primary btn-sm js-adm-cr" data-id="${escapeHtml(r.id)}" data-status="approved">تأیید و اعمال</button>
                              <button type="button" class="btn btn-danger btn-sm js-adm-cr" data-id="${escapeHtml(r.id)}" data-status="rejected">رد</button>
                            </div>`
                          : ''
                      }
                    </div>
                  `,
                  )
                  .join('')}
              </div>`
        }
      </div>
    `;
    bodyEl.querySelectorAll('.js-adm-cr').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const nextStatus = btn.dataset.status;
        let reason = '';
        if (nextStatus === 'rejected') {
          reason = await promptReasonModal({
            title: 'رد درخواست تغییر اطلاعات',
            label: 'دلیل رد',
            placeholder: 'دلیل رد را برای مدیر باشگاه بنویسید...',
            confirmText: 'ثبت رد',
          });
          if (!reason) return;
        }
        btn.disabled = true;
        try {
          const res = await reviewAdminChangeRequest(btn.dataset.id, nextStatus, reason);
          showToast({ type: 'success', message: res.detail });
          renderChangesTab(bodyEl);
        } catch (err) {
          showToast({ type: 'error', message: err?.message || 'بررسی درخواست تغییر ناموفق بود.' });
          btn.disabled = false;
        }
      });
    });
  };

  const renderReportsTab = async (bodyEl) => {
    const [reportsData, contactData] = await Promise.all([
      fetchAdminReports({ page_size: 50 }),
      fetchAdminContactMessages({ page_size: 30 }),
    ]);
    const reports = reportsData?.results || [];
    const messages = contactData?.results || [];

    bodyEl.innerHTML = `
      <div class="form-stack">
        <div class="card">
          <h2 style="font-size:1.2rem;">گزارش‌های تخلف کاربران (${formatNumberFa(reportsData?.count || 0)})</h2>
          ${
            reports.length === 0
              ? '<p style="color:var(--text-muted);margin:0;">گزارشی ثبت نشده است.</p>'
              : `<div class="form-stack">
                  ${reports
                    .map(
                      (r) => `
                      <article class="notif-item">
                        <div style="flex:1;">
                          <div class="meta-inline">
                            <strong>${escapeHtml(r.club_name)}</strong>
                            <span class="meta-sep">·</span>
                            <span>${escapeHtml(r.category_label)}</span>
                            <span class="meta-sep">·</span>
                            <span class="status-label ${r.status === 'resolved' ? 'is-approved' : r.status === 'rejected' ? 'is-rejected' : 'is-pending'}">${escapeHtml(r.status_label)}</span>
                          </div>
                          <p style="margin:0.4rem 0;font-size:0.875rem;">${escapeHtml(r.description)}</p>
                          <div style="display:flex;gap:0.5rem;flex-wrap:wrap;margin-top:0.5rem;">
                            <select class="form-select js-adm-rep-status" style="width:auto;min-height:36px;">
                              ${[
                                ['submitted', 'ثبت‌شده'],
                                ['in_review', 'در حال بررسی'],
                                ['needs_more_info', 'نیازمند اطلاعات بیشتر'],
                                ['resolved', 'رسیدگی‌شده'],
                                ['rejected', 'ردشده'],
                              ].map(([k, lbl]) => `<option value="${k}" ${r.status === k ? 'selected' : ''}>${lbl}</option>`).join('')}
                            </select>
                            <input type="text" class="form-control js-adm-rep-reply" value="${escapeHtml(r.admin_reply || '')}" placeholder="پاسخ کارشناس..." style="max-width:300px;min-height:36px;" />
                            <button type="button" class="btn btn-primary btn-sm js-adm-rep-save" data-id="${escapeHtml(r.id)}">ثبت پاسخ</button>
                          </div>
                        </div>
                      </article>
                    `,
                    )
                    .join('')}
                </div>`
          }
        </div>

        <div class="card">
          <h2 style="font-size:1.15rem;">پیام‌های تماس با ما (${formatNumberFa(contactData?.count || 0)})</h2>
          ${
            messages.length === 0
              ? '<p style="color:var(--text-muted);margin:0;">پیامی ثبت نشده است.</p>'
              : `<div class="form-stack">
                  ${messages
                    .map(
                      (m) => `
                      <div class="notif-item">
                        <div style="flex:1;">
                          <div class="meta-inline">
                            <strong>${escapeHtml(m.subject)}</strong>
                            <span class="meta-sep">·</span>
                            <span>${escapeHtml(m.sender_name)} (${escapeHtml(m.sender_email)})</span>
                          </div>
                          <p style="margin:0.35rem 0;font-size:0.875rem;color:var(--text-muted);">${escapeHtml(m.message)}</p>
                        </div>
                        <div style="display:flex;gap:0.4rem;align-items:center;">
                          <select class="form-select js-adm-msg-status" data-id="${escapeHtml(m.id)}" style="width:auto;min-height:34px;">
                            ${[['new', 'جدید'], ['in_progress', 'در حال پیگیری'], ['resolved', 'رسیدگی‌شده'], ['closed', 'بسته']].map(([k, lbl]) => `<option value="${k}" ${m.status === k ? 'selected' : ''}>${lbl}</option>`).join('')}
                          </select>
                        </div>
                      </div>
                    `,
                    )
                    .join('')}
                </div>`
          }
        </div>
      </div>
    `;

    bodyEl.querySelectorAll('.js-adm-rep-save').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const card = btn.closest('.notif-item');
        const st = card?.querySelector('.js-adm-rep-status')?.value;
        const reply = card?.querySelector('.js-adm-rep-reply')?.value?.trim() || '';
        btn.disabled = true;
        try {
          const res = await reviewAdminReport(btn.dataset.id, st, reply);
          showToast({ type: 'success', message: res.detail });
          renderReportsTab(bodyEl);
        } catch (err) {
          showToast({ type: 'error', message: err?.message || 'ثبت پاسخ ناموفق بود.' });
          btn.disabled = false;
        }
      });
    });

    bodyEl.querySelectorAll('.js-adm-msg-status').forEach((sel) => {
      sel.addEventListener('change', async () => {
        sel.disabled = true;
        try {
          const res = await updateAdminContactMessageStatus(sel.dataset.id, sel.value);
          showToast({ type: 'success', message: res.detail });
        } catch (err) {
          showToast({ type: 'error', message: err?.message || 'تغییر وضعیت پیام ناموفق بود.' });
        } finally {
          sel.disabled = false;
        }
      });
    });
  };

  const renderAnnouncementsTab = async (bodyEl) => {
    const items = await fetchAdminAnnouncements();
    bodyEl.innerHTML = `
      <div class="form-stack">
        <div class="card">
          <h2 style="font-size:1.2rem;">ارسال اطلاعیه رسمی همگانی</h2>
          <form id="adm-broadcast-form" class="form-stack" style="max-width:560px;">
            <div class="form-group">
              <label class="form-label" for="bc-title">عنوان اطلاعیه</label>
              <input type="text" id="bc-title" class="form-control" required minlength="3" maxlength="200" />
            </div>
            <div class="form-group">
              <label class="form-label" for="bc-msg">متن اطلاعیه</label>
              <textarea id="bc-msg" class="form-textarea" required minlength="5" maxlength="2000"></textarea>
            </div>
            <div><button type="submit" class="btn btn-primary" id="bc-submit">ارسال همگانی اطلاعیه</button></div>
          </form>
        </div>

        <div class="card">
          <h3 style="font-size:1.05rem;">اطلاعیه‌های ارسال‌شده اخیر</h3>
          ${
            items.length === 0
              ? '<p style="color:var(--text-muted);margin:0;">هنوز اطلاعیه‌ای ارسال نشده است.</p>'
              : `<ul class="info-list">
                  ${items
                    .map(
                      (item) => `
                      <li class="info-list-row">
                        <div><strong>${escapeHtml(item.title)}</strong><div style="font-size:0.8125rem;color:var(--text-muted);">${escapeHtml(item.message)}</div></div>
                        <span class="tabular-nums" style="font-size:0.8rem;color:var(--text-muted);">${item.created_at ? escapeHtml(toJalaliDate(item.created_at)) : '—'}</span>
                      </li>
                    `,
                    )
                    .join('')}
                </ul>`
          }
        </div>
      </div>
    `;
    document.getElementById('adm-broadcast-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = document.getElementById('bc-submit');
      if (btn) btn.disabled = true;
      try {
        const res = await createAdminAnnouncement({
          title: document.getElementById('bc-title').value.trim(),
          message: document.getElementById('bc-msg').value.trim(),
        });
        showToast({ type: 'success', message: res.detail });
        renderAnnouncementsTab(bodyEl);
      } catch (err) {
        showToast({ type: 'error', message: err?.message || 'ارسال اطلاعیه ناموفق بود.' });
        if (btn) btn.disabled = false;
      }
    });
  };

  const renderAnalyticsTab = async (bodyEl) => {
    const data = await fetchAdminAnalytics();
    const clubs = data?.results || [];
    const t = data?.totals || {};
    bodyEl.innerHTML = `
      <div class="card">
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:1rem;margin-bottom:1rem;">
          <h2 style="margin:0;font-size:1.2rem;">گزارش‌ها و آمار واقعی پلتفرم</h2>
          <button type="button" class="btn btn-primary btn-sm" id="adm-export-stats">خروجی Excel آمار باشگاه‌ها</button>
        </div>
        <div class="kpi-grid" style="margin-bottom:1rem;">
          <div class="kpi-card"><div class="kpi-label">کل بازدیدها</div><div class="kpi-value">${formatNumberFa(t.views_count || 0)}</div></div>
          <div class="kpi-card"><div class="kpi-label">کل نمایش در جست‌وجو</div><div class="kpi-value">${formatNumberFa(t.search_impressions || 0)}</div></div>
          <div class="kpi-card"><div class="kpi-label">کل کلیک تماس</div><div class="kpi-value">${formatNumberFa(t.phone_clicks || 0)}</div></div>
        </div>
        <div class="table-wrap">
          <table class="data-table table-responsive-cards">
            <thead><tr><th>باشگاه</th><th>محله</th><th>بازدید صفحه</th><th>نمایش جست‌وجو</th><th>کلیک تماس</th></tr></thead>
            <tbody>
              ${clubs
                .map(
                  (c) => `
                  <tr>
                    <td data-label="باشگاه">${escapeHtml(c.name)}</td>
                    <td data-label="محله">${escapeHtml(c.neighborhood)}</td>
                    <td data-label="بازدید" class="tabular-nums">${formatNumberFa(c.views_count)}</td>
                    <td data-label="جست‌وجو" class="tabular-nums">${formatNumberFa(c.search_impressions)}</td>
                    <td data-label="تماس" class="tabular-nums">${formatNumberFa(c.phone_clicks)}</td>
                  </tr>
                `,
                )
                .join('')}
            </tbody>
          </table>
        </div>
      </div>
    `;
    document.getElementById('adm-export-stats')?.addEventListener('click', () => {
      exportExcelCsv(
        'sportlink-clubs-analytics.csv',
        ['باشگاه', 'محله', 'بازدید صفحه', 'نمایش در جستجو', 'کلیک شماره تماس'],
        clubs.map((c) => [c.name, c.neighborhood, c.views_count, c.search_impressions, c.phone_clicks]),
      );
    });
  };

  const renderSettingsTab = async (bodyEl) => {
    const [settings, subAdmins] = await Promise.all([
      fetchAdminSettings(),
      isSuper ? fetchAdminSubAdmins() : Promise.resolve([]),
    ]);
    const st = settings || {
      site_notice: '',
      allow_club_registration: true,
      session_timeout_minutes: 30,
      notification_sound_enabled: false,
    };

    bodyEl.innerHTML = `
      <div class="form-stack">
        <div class="card">
          <h2 style="font-size:1.2rem;">تنظیمات عمومی پلتفرم</h2>
          <form id="adm-settings-form" class="form-stack" style="max-width:540px;">
            <div class="form-group">
              <label class="form-label" for="set-notice">پیام اطلاع‌رسانی پلتفرم</label>
              <input type="text" id="set-notice" class="form-control" maxlength="500" value="${escapeHtml(st.site_notice || '')}" />
            </div>
            <div class="form-group">
              <label class="form-label" for="set-timeout">مدت انقضای نشست عدم فعالیت (دقیقه)</label>
              <input type="number" id="set-timeout" class="form-control tabular-nums" min="5" max="1440" value="${Number(st.session_timeout_minutes || 30)}" />
            </div>
            <label class="check-item">
              <input type="checkbox" id="set-allow-reg" ${st.allow_club_registration ? 'checked' : ''} />
              <span>امکان ثبت درخواست باشگاه جدید فعال باشد</span>
            </label>
            <label class="check-item">
              <input type="checkbox" id="set-sound" ${st.notification_sound_enabled ? 'checked' : ''} />
              <span>پخش صدای پیش‌فرض اعلان فعال باشد</span>
            </label>
            <div><button type="submit" class="btn btn-primary" id="set-submit">ذخیره تنظیمات</button></div>
          </form>
        </div>

        ${
          isSuper
            ? `
              <div class="card">
                <h2 style="font-size:1.2rem;">مدیریت دسترسی مدیران فرعی (فقط Super Admin)</h2>
                ${
                  subAdmins.length === 0
                    ? '<p style="color:var(--text-muted);margin:0;">مدیر فرعی فعالی در پایگاه داده ثبت نشده است.</p>'
                    : subAdmins
                        .map(
                          (sa) => `
                          <div class="notif-item" style="margin-top:0.75rem;flex-direction:column;align-items:stretch;">
                            <div>
                              <strong>${escapeHtml(sa.full_name)}</strong>
                              <div class="meta-inline"><span>${escapeHtml(sa.email || sa.mobile)}</span></div>
                              <div style="display:flex;gap:0.9rem;flex-wrap:wrap;margin-top:0.65rem;">
                                ${SUB_ADMIN_PERM_OPTIONS.map(
                                  ([pKey, pLabel]) => `
                                  <label class="check-item">
                                    <input type="checkbox" class="js-adm-sa-perm" data-uid="${escapeHtml(sa.id)}" value="${pKey}" ${(sa.permissions || []).includes(pKey) || (sa.permissions || []).includes('all') ? 'checked' : ''} />
                                    <span>${pLabel}</span>
                                  </label>
                                `,
                                ).join('')}
                              </div>
                            </div>
                            <div style="margin-top:0.75rem;">
                              <button type="button" class="btn btn-secondary btn-sm js-adm-sa-save" data-uid="${escapeHtml(sa.id)}">ذخیره دسترسی‌ها</button>
                            </div>
                          </div>
                        `,
                        )
                        .join('')
                }
              </div>
            `
            : ''
        }
      </div>
    `;

    document.getElementById('adm-settings-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = document.getElementById('set-submit');
      if (btn) btn.disabled = true;
      try {
        const res = await updateAdminSettings({
          site_notice: document.getElementById('set-notice').value.trim(),
          session_timeout_minutes: parseInt(document.getElementById('set-timeout').value, 10) || 30,
          allow_club_registration: document.getElementById('set-allow-reg').checked,
          notification_sound_enabled: document.getElementById('set-sound').checked,
        });
        showToast({ type: 'success', message: res.detail });
      } catch (err) {
        showToast({ type: 'error', message: err?.message || 'ذخیره تنظیمات ناموفق بود.' });
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    bodyEl.querySelectorAll('.js-adm-sa-save').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const uid = btn.dataset.uid;
        const nextPerms = Array.from(bodyEl.querySelectorAll(`.js-adm-sa-perm[data-uid="${uid}"]:checked`)).map(
          (el) => el.value,
        );
        btn.disabled = true;
        try {
          const res = await updateAdminSubAdminPermissions(uid, nextPerms);
          showToast({ type: 'success', message: res.detail });
        } catch (err) {
          showToast({ type: 'error', message: err?.message || 'به‌روزرسانی دسترسی ناموفق بود.' });
        } finally {
          btn.disabled = false;
        }
      });
    });
  };

  const renderActivityLogTab = async (bodyEl, search = '') => {
    const data = await fetchAdminActivityLogs({ q: search, page_size: 40 });
    const logs = data?.results || [];
    bodyEl.innerHTML = `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.75rem;margin-bottom:1rem;">
          <h2 style="margin:0;font-size:1.2rem;">گزارش فعالیت مدیران (${formatNumberFa(data?.count || 0)})</h2>
          <form id="adm-log-search-form" style="display:flex;gap:0.5rem;">
            <input type="text" id="adm-log-search" class="form-control" style="min-height:36px;" placeholder="جست‌وجو مدیر یا عملیات..." value="${escapeHtml(search)}" />
            <button type="submit" class="btn btn-secondary btn-sm">جست‌وجو</button>
          </form>
        </div>
        ${
          logs.length === 0
            ? '<p style="color:var(--text-muted);margin:0;">سابقه‌ای ثبت نشده است.</p>'
            : `<div class="table-wrap">
                <table class="data-table table-responsive-cards">
                  <thead><tr><th>مدیر</th><th>عملیات</th><th>نوع هدف</th><th>زمان</th></tr></thead>
                  <tbody>
                    ${logs
                      .map(
                        (l) => `
                        <tr>
                          <td data-label="مدیر">${escapeHtml(l.actor_name)}</td>
                          <td data-label="عملیات">${escapeHtml(l.action)}</td>
                          <td data-label="نوع هدف">${escapeHtml(l.target_type || '—')}</td>
                          <td data-label="زمان" class="tabular-nums">${l.created_at ? escapeHtml(toJalaliDate(l.created_at)) : '—'}</td>
                        </tr>
                      `,
                      )
                      .join('')}
                  </tbody>
                </table>
              </div>`
        }
      </div>
    `;
    document.getElementById('adm-log-search-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      renderActivityLogTab(bodyEl, document.getElementById('adm-log-search').value.trim());
    });
  };

  renderShell();
}

// ---------------------------------------------------------------------------
// LEGACY LOCALSTORAGE DEMO ADMIN DASHBOARD (DEV-ONLY NON-BACKEND FALLBACK)
// ---------------------------------------------------------------------------

function initDemoAdminDashboard(root, user) {
  const isSuper = user.role === 'super_admin';
  const permissions = isSuper ? ['all'] : user.permissions || ['clubs', 'reports', 'changes'];
  const canAccess = (perm) => canAccessAdminSection(user.role, permissions, perm);

  let activeTab = 'dashboard';
  const navItems = getAdminNavItems(user.role, permissions);
  const allowedTabIds = new Set(navItems.map((n) => n.id));
  if (!allowedTabIds.has(activeTab)) activeTab = 'dashboard';

  const render = () => {
    const users = getUsers();
    const clubs = getClubs();
    const publishedClubs = clubs.filter((c) => c.status === 'published');
    const pendingClubs = clubs.filter((c) => c.status === 'pending');
    const mgmtReqs = getManagementRequests();
    const changeReqs = getChangeRequests();
    const reports = getReports();
    const totalViews = clubs.reduce((acc, c) => acc + (c.viewsCount || 0), 0);

    root.innerHTML = `
      <div class="container">
        <div class="workspace-shell">
          <aside class="workspace-sidebar" aria-label="منوی پنل مدیریت SPORTLINK">
            <div style="padding:0.5rem 0.75rem 1rem;border-bottom:1px solid var(--border-subtle);margin-bottom:0.75rem;">
              <div style="font-weight:700;">${escapeHtml(user.firstName)} ${escapeHtml(user.lastName)}</div>
              <div style="font-size:0.8125rem;color:var(--accent-gold);">${isSuper ? 'Super Admin (نمایشی)' : 'Sub Admin (نمایشی)'}</div>
            </div>
            <nav class="workspace-nav">
              ${navItems
                .map(
                  (item) => `
                  <button type="button" class="workspace-nav-btn js-adm-tab ${activeTab === item.id ? 'is-active' : ''}" data-tab="${item.id}">
                    <span>${escapeHtml(item.label)}</span>
                  </button>
                `,
                )
                .join('')}
            </nav>
          </aside>
          <section class="workspace-content" id="adm-tab-body"></section>
        </div>
      </div>
    `;

    root.querySelectorAll('.js-adm-tab').forEach((btn) => {
      btn.addEventListener('click', () => {
        const nextTab = btn.dataset.tab;
        activeTab = allowedTabIds.has(nextTab) ? nextTab : 'dashboard';
        render();
      });
    });

    const bodyEl = document.getElementById('adm-tab-body');
    if (!bodyEl) return;

    if (activeTab === 'dashboard') {
      const canViewReports = canAccess('reports');
      bodyEl.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:1rem;margin-bottom:1.25rem;">
          <h2 style="margin:0;font-size:1.25rem;">نمای کلی پلتفرم SPORTLINK (حالت نمایشی)</h2>
          ${canViewReports ? '<button type="button" class="btn btn-primary btn-sm" id="adm-export-dashboard">خروجی Excel گزارش کل</button>' : ''}
        </div>
        <div class="kpi-grid">
          <div class="kpi-card"><div class="kpi-label">تعداد کاربران</div><div class="kpi-value">${formatNumberFa(users.length)}</div></div>
          <div class="kpi-card"><div class="kpi-label">باشگاه‌های منتشرشده</div><div class="kpi-value">${formatNumberFa(publishedClubs.length)}</div></div>
          <div class="kpi-card"><div class="kpi-label">باشگاه‌های در انتظار تأیید</div><div class="kpi-value">${formatNumberFa(pendingClubs.length)}</div></div>
          <div class="kpi-card"><div class="kpi-label">مجموع بازدیدها</div><div class="kpi-value">${formatNumberFa(totalViews)}</div></div>
          <div class="kpi-card"><div class="kpi-label">درخواست‌های مدیریت</div><div class="kpi-value">${formatNumberFa(mgmtReqs.length)}</div></div>
          <div class="kpi-card"><div class="kpi-label">گزارش‌های کاربران</div><div class="kpi-value">${formatNumberFa(reports.length)}</div></div>
        </div>
      `;
      if (canViewReports) {
        document.getElementById('adm-export-dashboard')?.addEventListener('click', () => {
          exportExcelCsv('sportlink-mashhad-summary.csv', ['نام باشگاه', 'محله', 'نوع', 'وضعیت', 'بازدید', 'نمایش جستجو', 'کلیک تماس'], clubs.map((c) => [c.name, c.neighborhood, c.type, c.status, c.viewsCount, c.searchImpressions, c.phoneClicks]));
        });
      }
    } else if (activeTab === 'users') {
      bodyEl.innerHTML = `<div class="card"><h2 style="font-size:1.2rem;">مدیریت کاربران (نمایشی)</h2><div class="table-wrap"><table class="data-table table-responsive-cards"><thead><tr><th>نام</th><th>موبایل</th><th>نقش</th><th>وضعیت</th><th>عملیات</th></tr></thead><tbody>${users.map((u) => `<tr><td>${escapeHtml(u.firstName)} ${escapeHtml(u.lastName)}</td><td class="tabular-nums">${escapeHtml(u.mobile)}</td><td>${escapeHtml(u.role)}</td><td>${u.active !== false ? 'فعال' : 'غیرفعال'}</td><td>${u.role === 'super_admin' ? '—' : `<button type="button" class="btn btn-secondary btn-sm js-toggle-user" data-id="${escapeHtml(u.id)}">${u.active !== false ? 'تعلیق' : 'فعال‌سازی'}</button>`}</td></tr>`).join('')}</tbody></table></div></div>`;
      bodyEl.querySelectorAll('.js-toggle-user').forEach((btn) => btn.addEventListener('click', () => { saveUsers(users.map((u) => (u.id === btn.dataset.id ? { ...u, active: u.active === false } : u))); appendActivityLog(`${user.firstName} ${user.lastName}`, 'تغییر وضعیت حساب کاربر', btn.dataset.id); render(); }));
    } else if (activeTab === 'clubs') {
      bodyEl.innerHTML = `<div class="card"><div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:1rem;margin-bottom:1rem;"><h2 style="margin:0;font-size:1.2rem;">مدیریت باشگاه‌ها (نمایشی)</h2><button type="button" class="btn btn-primary btn-sm" id="adm-direct-add-club">ثبت مستقیم</button></div><div class="table-wrap"><table class="data-table"><thead><tr><th>نام</th><th>محله</th><th>وضعیت</th><th>عملیات</th></tr></thead><tbody>${clubs.map((c) => `<tr><td>${escapeHtml(c.name)}</td><td>${escapeHtml(c.neighborhood)}</td><td>${c.status === 'published' ? 'منتشرشده' : 'در انتظار'}</td><td><button type="button" class="btn btn-secondary btn-sm js-toggle-club-pub" data-id="${escapeHtml(c.id)}">${c.status === 'published' ? 'توقف' : 'انتشار'}</button></td></tr>`).join('')}</tbody></table></div></div>`;
      bodyEl.querySelectorAll('.js-toggle-club-pub').forEach((btn) => btn.addEventListener('click', () => { const target = clubs.find((c) => c.id === btn.dataset.id); saveClubs(clubs.map((c) => (c.id === btn.dataset.id ? { ...c, status: target?.status === 'published' ? 'pending' : 'published' } : c))); render(); }));
      document.getElementById('adm-direct-add-club')?.addEventListener('click', () => {
        const { dialog, close } = openModal({ title: 'ثبت مستقیم باشگاه (نمایشی)', bodyHtml: `<form id="adm-new-club-form" class="form-stack"><input id="an-name" class="form-control" required placeholder="نام باشگاه" /><select id="an-hood" class="form-select">${MASHHAD_NEIGHBORHOODS.map((h) => `<option value="${h}">${h}</option>`).join('')}</select><select id="an-type" class="form-select">${CLUB_TYPES.map((t) => `<option value="${t}">${t}</option>`).join('')}</select><input id="an-addr" class="form-control" required placeholder="آدرس" /><input id="an-phone" class="form-control" required placeholder="تلفن" /><button type="submit" class="btn btn-primary">ثبت</button></form>` });
        dialog.querySelector('#adm-new-club-form')?.addEventListener('submit', (e) => { e.preventDefault(); saveClubs([{ id: `club-adm-${Date.now()}`, slug: `club-${Date.now()}`, name: dialog.querySelector('#an-name').value.trim(), type: dialog.querySelector('#an-type').value, city: 'مشهد', neighborhood: dialog.querySelector('#an-hood').value, shortAddress: dialog.querySelector('#an-addr').value.trim(), fullAddress: dialog.querySelector('#an-addr').value.trim(), sports: ['bodybuilding'], facilities: ['locker'], images: [IMAGES.hero], hours: {}, priceInfo: { hasPrice: false, label: 'استعلام قیمت' }, phone: dialog.querySelector('#an-phone').value.trim(), status: 'published', updatedAtJalali: getCurrentJalaliDate(), viewsCount: 0, searchImpressions: 0, phoneClicks: 0 }, ...clubs]); close(); render(); });
      });
    } else if (activeTab === 'sports') {
      const sportsList = getSportsList();
      bodyEl.innerHTML = `<div class="card"><h2 style="font-size:1.2rem;">رشته‌های ورزشی (نمایشی)</h2><div class="table-wrap"><table class="data-table"><thead><tr><th>رشته</th><th>دسته</th></tr></thead><tbody>${sportsList.map((sp) => { const cat = CATEGORIES.find((c) => c.id === sp.categoryId); return `<tr><td>${escapeHtml(sp.name)}</td><td>${escapeHtml(cat ? cat.name : sp.categoryId)}</td></tr>`; }).join('')}</tbody></table></div></div>`;
    } else if (activeTab === 'club_requests') {
      bodyEl.innerHTML = `<div class="card"><h2 style="font-size:1.2rem;">درخواست‌های ثبت باشگاه (نمایشی)</h2>${pendingClubs.map((c) => `<div class="notif-item"><div><strong>${escapeHtml(c.name)}</strong></div><div><button type="button" class="btn btn-primary btn-sm js-approve-club" data-id="${escapeHtml(c.id)}">تأیید</button></div></div>`).join('') || '<p>درخواستی نیست.</p>'}</div>`;
      bodyEl.querySelectorAll('.js-approve-club').forEach((btn) => btn.addEventListener('click', () => { saveClubs(clubs.map((c) => (c.id === btn.dataset.id ? { ...c, status: 'published' } : c))); render(); }));
    } else if (activeTab === 'mgmt_requests') {
      bodyEl.innerHTML = `<div class="card"><h2 style="font-size:1.2rem;">درخواست‌های مدیریت (نمایشی)</h2>${mgmtReqs.map((r) => `<div class="notif-item"><div>${escapeHtml(r.clubName)} · ${escapeHtml(r.status)}</div><button type="button" class="btn btn-primary btn-sm js-mr-act" data-id="${escapeHtml(r.id)}" data-status="تأیید شده">تأیید</button></div>`).join('')}</div>`;
      bodyEl.querySelectorAll('.js-mr-act').forEach((btn) => btn.addEventListener('click', () => { saveManagementRequests(mgmtReqs.map((r) => (r.id === btn.dataset.id ? { ...r, status: btn.dataset.status } : r))); render(); }));
    } else if (activeTab === 'changes') {
      bodyEl.innerHTML = `<div class="card"><h2 style="font-size:1.2rem;">درخواست‌های تغییر (نمایشی)</h2>${changeReqs.map((r) => `<div class="notif-item"><div>${escapeHtml(r.clubName)} · ${escapeHtml(r.newValue)}</div><button type="button" class="btn btn-primary btn-sm js-cr-act" data-id="${escapeHtml(r.id)}">تأیید</button></div>`).join('')}</div>`;
      bodyEl.querySelectorAll('.js-cr-act').forEach((btn) => btn.addEventListener('click', () => { saveChangeRequests(changeReqs.map((r) => (r.id === btn.dataset.id ? { ...r, status: 'تأیید شده' } : r))); render(); }));
    } else if (activeTab === 'reports') {
      bodyEl.innerHTML = `<div class="card"><h2 style="font-size:1.2rem;">گزارش‌های کاربران (نمایشی)</h2>${reports.map((r) => `<div class="notif-item"><div>${escapeHtml(r.clubName)} · ${escapeHtml(r.description)}</div><button type="button" class="btn btn-primary btn-sm js-rep-save" data-id="${escapeHtml(r.id)}">رسیدگی‌شده</button></div>`).join('')}</div>`;
      bodyEl.querySelectorAll('.js-rep-save').forEach((btn) => btn.addEventListener('click', () => { saveReports(reports.map((r) => (r.id === btn.dataset.id ? { ...r, status: 'رسیدگی‌شده' } : r))); render(); }));
    } else if (activeTab === 'announcements') {
      bodyEl.innerHTML = `<div class="card"><h2 style="font-size:1.2rem;">اطلاعیه همگانی (نمایشی)</h2><form id="adm-broadcast-form" class="form-stack"><input id="bc-title" class="form-control" required /><textarea id="bc-msg" class="form-textarea" required></textarea><button type="submit" class="btn btn-primary">ارسال</button></form></div>`;
      document.getElementById('adm-broadcast-form')?.addEventListener('submit', (e) => { e.preventDefault(); pushNotification({ type: 'اطلاعیه‌های رسمی SPORTLINK', title: document.getElementById('bc-title').value.trim(), message: document.getElementById('bc-msg').value.trim(), link: '/pages/notifications.html' }); e.target.reset(); });
    } else if (activeTab === 'analytics' && canAccess('analytics')) {
      bodyEl.innerHTML = `<div class="card"><h2 style="font-size:1.2rem;">آمار (نمایشی)</h2><p>بازدید کل: ${formatNumberFa(totalViews)}</p></div>`;
    } else if (activeTab === 'settings') {
      const settings = getSettings();
      bodyEl.innerHTML = `<div class="card"><h2 style="font-size:1.2rem;">تنظیمات (نمایشی)</h2><form id="adm-settings-form" class="form-stack"><input id="set-notice" class="form-control" value="${escapeHtml(settings.siteNotice)}" /><button type="submit" class="btn btn-primary">ذخیره</button></form></div>`;
      document.getElementById('adm-settings-form')?.addEventListener('submit', (e) => { e.preventDefault(); saveSettings({ ...settings, siteNotice: document.getElementById('set-notice').value.trim() }); });
    } else if (activeTab === 'activity_log' && canAccess('activity_log')) {
      const logs = getActivityLogs();
      bodyEl.innerHTML = `<div class="card"><h2 style="font-size:1.2rem;">گزارش فعالیت (نمایشی)</h2><ul class="info-list">${logs.map((l) => `<li class="info-list-row"><span>${escapeHtml(l.actorName)} — ${escapeHtml(l.action)}</span><span class="tabular-nums">${escapeHtml(l.timestampJalali)}</span></li>`).join('')}</ul></div>`;
    }
  };

  render();
}
