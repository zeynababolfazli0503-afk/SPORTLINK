/**
 * SPORTLINK — Club Manager Dashboard Controller
 * Accessible ONLY to verified club managers (role === 'manager' && managedClubId).
 * - In backend mode (`isBackendSessionUser()`), ALL 7 tabs use real `/api/manager/*`
 *   endpoints backed by PostgreSQL with server-side ownership enforcement.
 * - Never fabricates analytics series or edit history; never fakes image upload
 *   when Object Storage is not configured.
 * - LocalStorage demo path remains strictly for non-backend local development.
 */

import { getCurrentUser, isBackendSessionUser, isManagerRole } from '../auth.js';
import {
  getClubs,
  saveClubs,
  getSportsList,
  getChangeRequests,
  saveChangeRequests,
  getCurrentJalaliDate,
} from '../storage.js';
import { FACILITIES, ANALYTICS_SERIES, IMAGES, formatNumberFa } from '../data.js';
import { requireAuthOrRedirect, redirectTo403 } from '../router.js';
import { pushNotification } from '../notifications.js';
import { toJalaliDate } from '../date.js';
import { fetchCatalogReferenceData } from '../api/catalog.js';
import {
  cancelManagedClubChangeRequest,
  deleteManagedClubImage,
  fetchManagedClub,
  fetchManagedClubAnalytics,
  fetchManagedClubChangeRequests,
  fetchManagedClubHistory,
  reorderManagedClubImages,
  setPrimaryManagedClubImage,
  submitManagedClubChangeRequest,
  updateManagedClubHours,
  updateManagedClubInfo,
  updateManagedClubSportsFacilities,
  uploadManagedClubImage,
} from '../api/manager.js';
import { escapeHtml, showToast } from '../components/ui.js';

const WEEK_DAYS = [
  ['sat', 'شنبه'],
  ['sun', 'یک‌شنبه'],
  ['mon', 'دوشنبه'],
  ['tue', 'سه‌شنبه'],
  ['wed', 'چهارشنبه'],
  ['thu', 'پنج‌شنبه'],
  ['fri', 'جمعه'],
];

function safeImageSrc(url) {
  const s = String(url || '').trim();
  if (!s) return '';
  if (s.startsWith('/') && !s.startsWith('//')) return s;
  if (/^https?:\/\//i.test(s)) return s;
  return '';
}

function changeStatusClass(statusKey) {
  if (statusKey === 'approved' || statusKey === 'تأیید شده') return 'is-approved';
  if (statusKey === 'rejected' || statusKey === 'رد شده') return 'is-rejected';
  return 'is-pending';
}

export function initManagerDashboardPage() {
  const user = getCurrentUser();
  if (!user) {
    requireAuthOrRedirect();
    return;
  }
  if (!isManagerRole(user)) {
    redirectTo403();
    return;
  }

  const root = document.getElementById('manager-dashboard-root');
  if (!root) return;

  if (isBackendSessionUser()) {
    const banner = document.getElementById('manager-mode-banner');
    if (banner) {
      banner.textContent = 'متصل به سرور SPORTLINK: تمام تغییرات و درخواست‌ها با بررسی مالکیت در پایگاه داده ثبت می‌شوند.';
      banner.className = 'form-alert is-success';
    }
    initBackendManagerDashboard(root, user);
    return;
  }

  initDemoManagerDashboard(root, user);
}

// ---------------------------------------------------------------------------
// REAL BACKEND-CONNECTED CLUB MANAGER DASHBOARD
// ---------------------------------------------------------------------------

function initBackendManagerDashboard(root) {
  let activeTab = 'overview';
  let analyticsPeriod = 'daily';
  let loading = true;
  let loadError = '';
  let club = null;
  let storageUploadAvailable = false;
  let changeRequests = [];
  let editHistory = [];
  let refSports = [];
  let refFacilities = [];
  let analyticsData = null;
  let analyticsLoading = false;
  let analyticsError = '';

  const loadAll = async () => {
    loading = true;
    loadError = '';
    render();
    try {
      const [clubRes, reqsRes, histRes, refRes] = await Promise.all([
        fetchManagedClub(),
        fetchManagedClubChangeRequests(),
        fetchManagedClubHistory(50),
        fetchCatalogReferenceData(),
      ]);
      club = clubRes.club;
      storageUploadAvailable = clubRes.storageUploadAvailable;
      changeRequests = reqsRes;
      editHistory = histRes;
      refSports = refRes?.sports || [];
      refFacilities = refRes?.facilities || [];
    } catch (err) {
      loadError = err?.message || 'خطا در دریافت اطلاعات باشگاه از سرور.';
    } finally {
      loading = false;
      render();
    }
  };

  const loadAnalytics = async (period) => {
    analyticsLoading = true;
    analyticsError = '';
    analyticsPeriod = period;
    render();
    try {
      analyticsData = await fetchManagedClubAnalytics(period);
    } catch (err) {
      analyticsError = err?.message || 'دریافت آمار تجمیعی ناموفق بود.';
    } finally {
      analyticsLoading = false;
      render();
    }
  };

  const refreshChangesAndHistory = async () => {
    const [reqsRes, histRes, clubRes] = await Promise.all([
      fetchManagedClubChangeRequests(),
      fetchManagedClubHistory(50),
      fetchManagedClub(),
    ]);
    changeRequests = reqsRes;
    editHistory = histRes;
    club = clubRes.club;
  };

  const render = () => {
    if (loading) {
      root.innerHTML = `<div class="container section"><div class="state-box"><p>در حال بارگذاری اطلاعات باشگاه از سرور...</p></div></div>`;
      return;
    }
    if (loadError) {
      root.innerHTML = `
        <div class="container section">
          <div class="state-box">
            <h2>خطا در بارگذاری پنل مدیر باشگاه</h2>
            <p>${escapeHtml(loadError)}</p>
            <button type="button" class="btn btn-primary" id="mgr-retry-btn">تلاش مجدد</button>
          </div>
        </div>
      `;
      document.getElementById('mgr-retry-btn')?.addEventListener('click', loadAll);
      return;
    }
    if (!club) {
      root.innerHTML = `<div class="container section"><div class="state-box"><h2>هیچ باشگاه فعالی به حساب شما متصل نیست.</h2></div></div>`;
      return;
    }

    const pendingCount = changeRequests.filter((r) => r.status === 'pending').length;
    const tabs = [
      { id: 'overview', label: 'داشبورد و اطلاعات مجموعه' },
      { id: 'edit_info', label: 'ویرایش اطلاعات و هویت' },
      { id: 'media', label: 'مدیریت تصاویر' },
      { id: 'sports_fac', label: 'رشته‌ها و امکانات' },
      { id: 'hours', label: 'ساعات فعالیت' },
      { id: 'changes', label: `درخواست‌ها و تاریخچه (${formatNumberFa(pendingCount)})` },
      { id: 'analytics', label: 'آمار تجمیعی مجموعه' },
    ];

    root.innerHTML = `
      <div class="container">
        <div class="workspace-shell">
          <aside class="workspace-sidebar" aria-label="منوی پنل مدیر باشگاه">
            <div style="padding:0.5rem 0.75rem 1rem;border-bottom:1px solid var(--border-subtle);margin-bottom:0.75rem;">
              <div style="font-weight:700;">${escapeHtml(club.name)}</div>
              <div style="font-size:0.8125rem;color:var(--text-muted);">محله ${escapeHtml(club.neighborhood?.name || '')} · ${escapeHtml(club.city?.name || 'مشهد')}</div>
              <div style="margin-top:0.35rem;">
                <span class="status-label ${club.status === 'published' ? 'is-approved' : club.status === 'rejected' ? 'is-rejected' : 'is-pending'}">${escapeHtml(club.status_label || club.status)}</span>
              </div>
            </div>
            <nav class="workspace-nav">
              ${tabs
                .map(
                  (t) => `
                  <button type="button" class="workspace-nav-btn js-mgr-tab ${activeTab === t.id ? 'is-active' : ''}" data-tab="${t.id}">
                    <span>${escapeHtml(t.label)}</span>
                  </button>
                `,
                )
                .join('')}
            </nav>
          </aside>

          <section class="workspace-content" id="mgr-tab-body"></section>
        </div>
      </div>
    `;

    root.querySelectorAll('.js-mgr-tab').forEach((btn) => {
      btn.addEventListener('click', () => {
        activeTab = btn.dataset.tab;
        if (activeTab === 'analytics' && !analyticsData && !analyticsLoading) {
          loadAnalytics(analyticsPeriod);
          return;
        }
        render();
      });
    });

    const bodyEl = document.getElementById('mgr-tab-body');
    if (!bodyEl) return;

    if (activeTab === 'overview') {
      renderOverview(bodyEl, pendingCount);
    } else if (activeTab === 'edit_info') {
      renderEditInfo(bodyEl);
    } else if (activeTab === 'media') {
      renderMedia(bodyEl);
    } else if (activeTab === 'sports_fac') {
      renderSportsFacilities(bodyEl);
    } else if (activeTab === 'hours') {
      renderHours(bodyEl);
    } else if (activeTab === 'changes') {
      renderChangesAndHistory(bodyEl);
    } else if (activeTab === 'analytics') {
      renderAnalytics(bodyEl);
    }
  };

  const renderOverview = (bodyEl, pendingCount) => {
    const metrics = club.metrics || {};
    bodyEl.innerHTML = `
      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">بازدید صفحه مجموعه</div>
          <div class="kpi-value">${formatNumberFa(metrics.views_count || 0)}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">نمایش در نتایج جست‌وجو</div>
          <div class="kpi-value">${formatNumberFa(metrics.search_impressions || 0)}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">کلیک روی شماره تماس</div>
          <div class="kpi-value">${formatNumberFa(metrics.phone_clicks || 0)}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">تغییرات در انتظار تأیید</div>
          <div class="kpi-value">${formatNumberFa(pendingCount)}</div>
        </div>
      </div>

      <div class="card">
        <h2 style="font-size:1.15rem;">خلاصه وضعیت مجموعه</h2>
        <div class="info-list">
          <div class="info-list-row">
            <span class="info-list-label">نام باشگاه</span>
            <span>${escapeHtml(club.name)}</span>
          </div>
          <div class="info-list-row">
            <span class="info-list-label">نوع مجموعه</span>
            <span>${escapeHtml(club.type?.name || '—')}</span>
          </div>
          <div class="info-list-row">
            <span class="info-list-label">آدرس</span>
            <span>${escapeHtml(club.full_address || '—')}</span>
          </div>
          <div class="info-list-row">
            <span class="info-list-label">شماره تماس</span>
            <span class="tabular-nums">${escapeHtml(club.phone || '—')}</span>
          </div>
          <div class="info-list-row">
            <span class="info-list-label">قیمت / تعرفه</span>
            <span>${escapeHtml(club.price?.label || 'استعلام قیمت')}</span>
          </div>
          <div class="info-list-row">
            <span class="info-list-label">آخرین به‌روزرسانی</span>
            <span class="tabular-nums">${club.updated_at ? escapeHtml(toJalaliDate(club.updated_at)) : '—'}</span>
          </div>
        </div>
      </div>
    `;
  };

  const renderEditInfo = (bodyEl) => {
    bodyEl.innerHTML = `
      <div class="form-stack">
        <section class="card">
          <h2 style="font-size:1.15rem;">تغییرات ساده (انتشار فوری)</h2>
          <form id="mgr-minor-form" class="form-stack">
            <div class="form-group">
              <label class="form-label" for="mgr-short-desc">معرفی کوتاه</label>
              <input type="text" id="mgr-short-desc" class="form-control" maxlength="300" value="${escapeHtml(club.short_description || '')}" />
            </div>
            <div class="form-group">
              <label class="form-label" for="mgr-desc">توضیحات کامل مجموعه</label>
              <textarea id="mgr-desc" class="form-textarea" maxlength="5000">${escapeHtml(club.description || '')}</textarea>
            </div>
            <div class="form-group">
              <label class="form-label" for="mgr-loc-hint">راهنمای دسترسی</label>
              <input type="text" id="mgr-loc-hint" class="form-control" maxlength="250" value="${escapeHtml(club.location_hint || '')}" />
            </div>
            <div class="form-row-2">
              <div class="form-group">
                <label class="form-label" for="mgr-ig">اینستاگرام</label>
                <input type="text" id="mgr-ig" class="form-control en-wordmark" maxlength="100" value="${escapeHtml(club.instagram_handle || '')}" />
              </div>
              <div class="form-group">
                <label class="form-label" for="mgr-tg">تلگرام</label>
                <input type="text" id="mgr-tg" class="form-control en-wordmark" maxlength="100" value="${escapeHtml(club.telegram_handle || '')}" />
              </div>
            </div>
            <div class="form-group">
              <label class="form-label" for="mgr-web">وب‌سایت</label>
              <input type="text" id="mgr-web" class="form-control en-wordmark" placeholder="https://example.ir" value="${escapeHtml(club.website_url || '')}" />
            </div>
            <div>
              <button type="submit" class="btn btn-primary" id="mgr-minor-submit">ذخیره و انتشار فوری</button>
            </div>
          </form>
        </section>

        <section class="card">
          <h2 style="font-size:1.15rem;">تغییرات مهم (نیازمند تأیید ادمین SPORTLINK)</h2>
          <p style="font-size:0.875rem;color:var(--text-muted);">
            تغییر نام باشگاه، آدرس، شماره تماس و تعرفه پس از بررسی و تأیید ادمین روی صفحه عمومی منتشر می‌شود.
          </p>
          <form id="mgr-critical-form" class="form-stack">
            <div class="form-row-2">
              <div class="form-group">
                <label class="form-label" for="mgr-c-field">فیلد موردنظر</label>
                <select id="mgr-c-field" class="form-select">
                  <option value="name">نام باشگاه</option>
                  <option value="fullAddress">آدرس مجموعه</option>
                  <option value="phone">شماره تماس</option>
                  <option value="priceInfo">قیمت / تعرفه</option>
                </select>
              </div>
              <div class="form-group">
                <label class="form-label" for="mgr-c-value">مقدار پیشنهادی جدید</label>
                <input type="text" id="mgr-c-value" class="form-control" required placeholder="مقدار جدید را وارد کنید" />
              </div>
            </div>
            <div id="mgr-price-fields" class="form-row-2" style="display:none;">
              <div class="form-group">
                <label class="form-label" for="mgr-c-pmin">حداقل تعرفه (تومان، اختیاری)</label>
                <input type="number" min="0" id="mgr-c-pmin" class="form-control tabular-nums" />
              </div>
              <div class="form-group">
                <label class="form-label" for="mgr-c-pmax">حداکثر تعرفه (تومان، اختیاری)</label>
                <input type="number" min="0" id="mgr-c-pmax" class="form-control tabular-nums" />
              </div>
            </div>
            <div>
              <button type="submit" class="btn btn-secondary" id="mgr-critical-submit">ارسال برای تأیید SPORTLINK</button>
            </div>
          </form>
        </section>
      </div>
    `;

    const fieldSel = document.getElementById('mgr-c-field');
    const priceWrap = document.getElementById('mgr-price-fields');
    fieldSel?.addEventListener('change', () => {
      if (priceWrap) priceWrap.style.display = fieldSel.value === 'priceInfo' ? 'grid' : 'none';
    });

    document.getElementById('mgr-minor-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = document.getElementById('mgr-minor-submit');
      if (btn) btn.disabled = true;
      try {
        const res = await updateManagedClubInfo({
          short_description: document.getElementById('mgr-short-desc').value.trim(),
          description: document.getElementById('mgr-desc').value.trim(),
          location_hint: document.getElementById('mgr-loc-hint').value.trim(),
          instagram_handle: document.getElementById('mgr-ig').value.trim(),
          telegram_handle: document.getElementById('mgr-tg').value.trim(),
          website_url: document.getElementById('mgr-web').value.trim(),
        });
        club = res.club || club;
        editHistory = await fetchManagedClubHistory(50);
        showToast({ type: 'success', message: res.detail });
      } catch (err) {
        showToast({ type: 'error', message: err?.message || 'ذخیره تغییرات ناموفق بود.' });
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    document.getElementById('mgr-critical-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = document.getElementById('mgr-critical-submit');
      const fieldKey = fieldSel?.value || 'name';
      const newValueText = document.getElementById('mgr-c-value').value.trim();
      if (!newValueText) {
        showToast({ type: 'error', message: 'لطفاً مقدار جدید را وارد کنید.' });
        return;
      }

      let proposedPayload = null;
      if (fieldKey === 'priceInfo') {
        const minRaw = document.getElementById('mgr-c-pmin')?.value?.trim();
        const maxRaw = document.getElementById('mgr-c-pmax')?.value?.trim();
        if (minRaw) {
          proposedPayload = {
            has_price: true,
            price_min_toman: Number(minRaw),
            price_max_toman: maxRaw ? Number(maxRaw) : null,
            price_label: newValueText,
          };
        }
      }

      if (btn) btn.disabled = true;
      try {
        const res = await submitManagedClubChangeRequest({
          fieldKey,
          newValueText,
          proposedPayload,
        });
        await refreshChangesAndHistory();
        showToast({ type: 'success', message: res.detail });
        render();
      } catch (err) {
        showToast({ type: 'error', message: err?.message || 'ثبت درخواست تغییر ناموفق بود.' });
      } finally {
        if (btn) btn.disabled = false;
      }
    });
  };

  const renderMedia = (bodyEl) => {
    const images = Array.isArray(club.images) ? club.images : [];
    bodyEl.innerHTML = `
      <div class="card">
        <h2 style="font-size:1.15rem;">مدیریت تصاویر مجموعه</h2>
        <div class="form-alert ${storageUploadAvailable ? 'is-success' : 'is-info'}" style="margin-bottom:1.25rem;">
          ${
            storageUploadAvailable
              ? 'بارگذاری تصویر جدید فعال است. می‌توانید تصاویر با فرمت JPG، PNG یا WebP را به گالری اضافه کنید.'
              : 'زیرساخت ذخیره‌سازی امن فایل (Object Storage) هنوز پیکربندی نشده است؛ بارگذاری تصویر جدید موقتاً غیرفعال است، اما می‌توانید تصاویر موجود را مدیریت، مرتب و تصویر اصلی را تعیین کنید.'
          }
        </div>
        ${
          storageUploadAvailable
            ? `<form id="mgr-img-upload-form" class="form-stack" style="margin-bottom:1.5rem;padding:1rem;border:1px solid var(--border-subtle);border-radius:var(--radius-md);">
                 <div class="form-row-2">
                   <div class="form-group">
                     <label class="form-label" for="mgr-img-file">انتخاب تصویر جدید</label>
                     <input type="file" id="mgr-img-file" class="form-control" accept="image/jpeg,image/png,image/webp" required />
                   </div>
                   <div class="form-group">
                     <label class="form-label" for="mgr-img-alt">توضیح کوتاه تصویر (اختیاری)</label>
                     <input type="text" id="mgr-img-alt" class="form-control" maxlength="200" placeholder="مثلاً: سالن بدنسازی اصلی" />
                   </div>
                 </div>
                 <div style="display:flex;align-items:center;justify-content:space-between;gap:1rem;flex-wrap:wrap;">
                   <label class="check-item">
                     <input type="checkbox" id="mgr-img-primary" />
                     <span>به‌عنوان تصویر اصلی مجموعه تنظیم شود</span>
                   </label>
                   <button type="submit" class="btn btn-primary btn-sm" id="mgr-img-upload-btn">بارگذاری تصویر</button>
                 </div>
               </form>`
            : ''
        }
        ${
          images.length === 0
            ? '<p style="color:var(--text-muted);margin:0;">تصویری برای این مجموعه ثبت نشده است.</p>'
            : `<div class="grid-3">
                ${images
                  .map((img, idx) => {
                    const src = safeImageSrc(img.url);
                    return `
                      <div style="border:1px solid var(--border-subtle);border-radius:var(--radius-md);overflow:hidden;">
                        ${src ? `<img src="${escapeHtml(src)}" alt="${escapeHtml(img.alt_text || `تصویر ${idx + 1}`)}" style="aspect-ratio:4/3;width:100%;object-fit:cover;" />` : '<div style="aspect-ratio:4/3;display:flex;align-items:center;justify-content:center;color:var(--text-muted);">پیش‌نمایش ناموجود</div>'}
                        <div style="padding:0.65rem;display:flex;flex-direction:column;gap:0.5rem;">
                          <div style="display:flex;justify-content:space-between;align-items:center;font-size:0.8125rem;">
                            <span>${img.is_primary ? 'تصویر اصلی' : `تصویر ${formatNumberFa(idx + 1)}`}</span>
                            <span class="tabular-nums" style="color:var(--text-muted);">ترتیب ${formatNumberFa(idx + 1)}</span>
                          </div>
                          <div style="display:flex;gap:0.4rem;flex-wrap:wrap;">
                            ${!img.is_primary ? `<button type="button" class="btn btn-secondary btn-sm js-img-primary" data-id="${escapeHtml(img.id)}">انتخاب اصلی</button>` : ''}
                            ${idx > 0 ? `<button type="button" class="btn btn-ghost btn-sm js-img-move" data-idx="${idx}" data-dir="-1">جلو</button>` : ''}
                            ${idx < images.length - 1 ? `<button type="button" class="btn btn-ghost btn-sm js-img-move" data-idx="${idx}" data-dir="1">عقب</button>` : ''}
                            <button type="button" class="btn btn-danger btn-sm js-img-del" data-id="${escapeHtml(img.id)}" ${images.length <= 1 ? 'disabled' : ''}>حذف</button>
                          </div>
                        </div>
                      </div>
                    `;
                  })
                  .join('')}
              </div>`
        }
      </div>
    `;

    bodyEl.querySelector('#mgr-img-upload-form')?.addEventListener('submit', async (event) => {
      event.preventDefault();
      const fileInput = bodyEl.querySelector('#mgr-img-file');
      const altInput = bodyEl.querySelector('#mgr-img-alt');
      const primaryInput = bodyEl.querySelector('#mgr-img-primary');
      const uploadBtn = bodyEl.querySelector('#mgr-img-upload-btn');
      const file = fileInput?.files?.[0];
      if (!file) {
        showToast({ type: 'error', message: 'لطفاً یک فایل تصویری انتخاب کنید.' });
        return;
      }
      if (uploadBtn) {
        uploadBtn.disabled = true;
        uploadBtn.textContent = 'در حال بارگذاری...';
      }
      try {
        const res = await uploadManagedClubImage(file, {
          altText: altInput?.value || '',
          isPrimary: Boolean(primaryInput?.checked),
        });
        const refreshed = await fetchManagedClub();
        if (refreshed.club) club = refreshed.club;
        editHistory = await fetchManagedClubHistory(50);
        showToast({ type: 'success', message: res.detail });
        render();
      } catch (err) {
        showToast({
          type: err?.status === 501 ? 'info' : 'error',
          message: err?.message || 'بارگذاری تصویر ناموفق بود.',
        });
        if (uploadBtn) {
          uploadBtn.disabled = false;
          uploadBtn.textContent = 'بارگذاری تصویر';
        }
      }
    });

    bodyEl.querySelectorAll('.js-img-primary').forEach((btn) => {
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        try {
          const res = await setPrimaryManagedClubImage(btn.dataset.id);
          club.images = res.images;
          editHistory = await fetchManagedClubHistory(50);
          showToast({ type: 'success', message: res.detail });
          render();
        } catch (err) {
          showToast({ type: 'error', message: err?.message || 'خطا در تعیین تصویر اصلی.' });
          btn.disabled = false;
        }
      });
    });

    bodyEl.querySelectorAll('.js-img-move').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const idx = parseInt(btn.dataset.idx, 10);
        const dir = parseInt(btn.dataset.dir, 10);
        const target = idx + dir;
        if (target < 0 || target >= images.length) return;
        const reordered = images.slice();
        [reordered[idx], reordered[target]] = [reordered[target], reordered[idx]];
        btn.disabled = true;
        try {
          const res = await reorderManagedClubImages(reordered.map((item) => item.id));
          club.images = res.images;
          editHistory = await fetchManagedClubHistory(50);
          showToast({ type: 'success', message: res.detail });
          render();
        } catch (err) {
          showToast({ type: 'error', message: err?.message || 'خطا در مرتب‌سازی تصاویر.' });
          btn.disabled = false;
        }
      });
    });

    bodyEl.querySelectorAll('.js-img-del').forEach((btn) => {
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        try {
          const res = await deleteManagedClubImage(btn.dataset.id);
          club.images = res.images;
          editHistory = await fetchManagedClubHistory(50);
          showToast({ type: 'info', message: res.detail });
          render();
        } catch (err) {
          showToast({ type: 'error', message: err?.message || 'خطا در حذف تصویر.' });
          btn.disabled = false;
        }
      });
    });
  };

  const renderSportsFacilities = (bodyEl) => {
    const ownedSportIds = new Set((club.sports || []).map((s) => s.id));
    const ownedFacilityIds = new Set((club.facilities || []).map((f) => f.id));

    bodyEl.innerHTML = `
      <div class="form-stack">
        <section class="card">
          <h2 style="font-size:1.15rem;">مدیریت رشته‌ها و امکانات استاندارد</h2>
          <form id="mgr-sf-form" class="form-stack">
            <div>
              <h3 style="font-size:0.95rem;margin-bottom:0.75rem;">امکانات مجموعه</h3>
              <div class="check-grid">
                ${refFacilities
                  .map(
                    (f) => `
                      <label class="check-item">
                        <input type="checkbox" class="js-mgr-fac" value="${escapeHtml(f.id)}" ${ownedFacilityIds.has(f.id) ? 'checked' : ''} />
                        <span>${escapeHtml(f.name)}</span>
                      </label>
                    `,
                  )
                  .join('')}
              </div>
            </div>
            <div>
              <h3 style="font-size:0.95rem;margin-bottom:0.75rem;">رشته‌های ورزشی</h3>
              <div class="check-grid">
                ${refSports
                  .map(
                    (sp) => `
                      <label class="check-item">
                        <input type="checkbox" class="js-mgr-sport" value="${escapeHtml(sp.id)}" ${ownedSportIds.has(sp.id) ? 'checked' : ''} />
                        <span>${escapeHtml(sp.name)}</span>
                      </label>
                    `,
                  )
                  .join('')}
              </div>
            </div>
            <div>
              <button type="submit" class="btn btn-primary" id="mgr-sf-submit">ذخیره فوری رشته‌ها و امکانات</button>
            </div>
          </form>
        </section>

        <section class="card">
          <h2 style="font-size:1.15rem;">درخواست افزودن امکانات سفارشی جدید</h2>
          <p style="font-size:0.875rem;color:var(--text-muted);">امکانات سفارشی جدید پیش از نمایش عمومی توسط ادمین بررسی و تأیید می‌شوند.</p>
          <form id="mgr-custom-fac-form" style="display:flex;gap:0.75rem;flex-wrap:wrap;">
            <input type="text" id="mgr-custom-fac-input" class="form-control" maxlength="100" style="max-width:340px;" placeholder="مثلاً اتاق یخ‌درمانی" required />
            <button type="submit" class="btn btn-secondary" id="mgr-custom-fac-submit">ارسال برای تأیید</button>
          </form>
        </section>
      </div>
    `;

    document.getElementById('mgr-sf-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = document.getElementById('mgr-sf-submit');
      const facilityIds = Array.from(bodyEl.querySelectorAll('.js-mgr-fac:checked')).map((el) => el.value);
      const sportIds = Array.from(bodyEl.querySelectorAll('.js-mgr-sport:checked')).map((el) => el.value);
      if (btn) btn.disabled = true;
      try {
        const res = await updateManagedClubSportsFacilities({ sportIds, facilityIds });
        club = res.club || club;
        editHistory = await fetchManagedClubHistory(50);
        showToast({ type: 'success', message: res.detail });
      } catch (err) {
        showToast({ type: 'error', message: err?.message || 'ذخیره رشته‌ها و امکانات ناموفق بود.' });
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    document.getElementById('mgr-custom-fac-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = document.getElementById('mgr-custom-fac-submit');
      const val = document.getElementById('mgr-custom-fac-input').value.trim();
      if (!val) return;
      if (btn) btn.disabled = true;
      try {
        const res = await submitManagedClubChangeRequest({
          fieldKey: 'customFacility',
          newValueText: val,
        });
        await refreshChangesAndHistory();
        showToast({ type: 'success', message: res.detail });
        render();
      } catch (err) {
        showToast({ type: 'error', message: err?.message || 'ارسال درخواست ناموفق بود.' });
      } finally {
        if (btn) btn.disabled = false;
      }
    });
  };

  const renderHours = (bodyEl) => {
    const hoursByDay = new Map((club.hours || []).map((h) => [h.day, h]));
    bodyEl.innerHTML = `
      <div class="card">
        <h2 style="font-size:1.15rem;">مدیریت ساعات فعالیت</h2>
        <form id="mgr-hours-form" class="form-stack">
          ${WEEK_DAYS.map(([day, label]) => {
            const slot = hoursByDay.get(day) || { is_closed: false, open_time: '08:00', close_time: '22:00', note: '' };
            const isClosed = Boolean(slot.is_closed);
            return `
              <div style="border-bottom:1px solid var(--border-subtle);padding-bottom:0.85rem;display:grid;gap:0.6rem;">
                <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.5rem;">
                  <strong>${label}</strong>
                  <label class="check-item" style="margin:0;">
                    <input type="checkbox" class="js-h-closed" data-day="${day}" ${isClosed ? 'checked' : ''} />
                    <span>تعطیل</span>
                  </label>
                </div>
                <div class="form-row-2">
                  <div class="form-group">
                    <label class="form-label" style="font-size:0.8rem;">شروع</label>
                    <input type="time" class="form-control tabular-nums js-h-open" data-day="${day}" value="${escapeHtml(slot.open_time || '08:00')}" ${isClosed ? 'disabled' : ''} />
                  </div>
                  <div class="form-group">
                    <label class="form-label" style="font-size:0.8rem;">پایان</label>
                    <input type="time" class="form-control tabular-nums js-h-close" data-day="${day}" value="${escapeHtml(slot.close_time || '22:00')}" ${isClosed ? 'disabled' : ''} />
                  </div>
                </div>
                <input type="text" class="form-control js-h-note" data-day="${day}" maxlength="250" placeholder="توضیح اختیاری (مثلاً ویژه بانوان یا سانس عصر)" value="${escapeHtml(slot.note || '')}" />
              </div>
            `;
          }).join('')}
          <div>
            <button type="submit" class="btn btn-primary" id="mgr-hours-submit">ذخیره ساعات فعالیت</button>
          </div>
        </form>
      </div>
    `;

    bodyEl.querySelectorAll('.js-h-closed').forEach((chk) => {
      chk.addEventListener('change', () => {
        const day = chk.dataset.day;
        const openEl = bodyEl.querySelector(`.js-h-open[data-day="${day}"]`);
        const closeEl = bodyEl.querySelector(`.js-h-close[data-day="${day}"]`);
        if (openEl) openEl.disabled = chk.checked;
        if (closeEl) closeEl.disabled = chk.checked;
      });
    });

    document.getElementById('mgr-hours-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = document.getElementById('mgr-hours-submit');
      const payload = WEEK_DAYS.map(([day]) => {
        const isClosed = Boolean(bodyEl.querySelector(`.js-h-closed[data-day="${day}"]`)?.checked);
        return {
          day,
          is_closed: isClosed,
          open_time: isClosed ? null : bodyEl.querySelector(`.js-h-open[data-day="${day}"]`)?.value || null,
          close_time: isClosed ? null : bodyEl.querySelector(`.js-h-close[data-day="${day}"]`)?.value || null,
          note: bodyEl.querySelector(`.js-h-note[data-day="${day}"]`)?.value?.trim() || '',
        };
      });
      if (btn) btn.disabled = true;
      try {
        const res = await updateManagedClubHours(payload);
        club = res.club || club;
        editHistory = await fetchManagedClubHistory(50);
        showToast({ type: 'success', message: res.detail });
      } catch (err) {
        showToast({ type: 'error', message: err?.message || 'ذخیره ساعات فعالیت ناموفق بود.' });
      } finally {
        if (btn) btn.disabled = false;
      }
    });
  };

  const renderChangesAndHistory = (bodyEl) => {
    bodyEl.innerHTML = `
      <div class="form-stack">
        <div class="card">
          <h2 style="font-size:1.15rem;">وضعیت درخواست‌های تغییر</h2>
          ${
            changeRequests.length === 0
              ? '<p style="color:var(--text-muted);margin:0;">هنوز درخواستی ثبت نشده است.</p>'
              : `<div class="table-wrap"><table class="data-table table-responsive-cards">
                  <thead><tr><th>فیلد</th><th>مقدار قبلی</th><th>مقدار جدید</th><th>تاریخ</th><th>وضعیت</th><th>عملیات</th></tr></thead>
                  <tbody>
                    ${changeRequests
                      .map(
                        (r) => `
                        <tr>
                          <td data-label="فیلد">${escapeHtml(r.field_label)}</td>
                          <td data-label="مقدار قبلی">${escapeHtml(r.old_value_text || '—')}</td>
                          <td data-label="مقدار جدید">${escapeHtml(r.new_value_text)}</td>
                          <td data-label="تاریخ" class="tabular-nums">${r.submitted_at ? escapeHtml(toJalaliDate(r.submitted_at)) : '—'}</td>
                          <td data-label="وضعیت">
                            <span class="status-label ${changeStatusClass(r.status)}">${escapeHtml(r.status_label)}</span>
                            ${r.review_reason ? `<div style="font-size:0.75rem;color:#fca5a5;margin-top:0.2rem;">${escapeHtml(r.review_reason)}</div>` : ''}
                          </td>
                          <td data-label="عملیات">
                            ${r.status === 'pending' ? `<button type="button" class="btn btn-danger btn-sm js-creq-cancel" data-id="${escapeHtml(r.id)}">لغو</button>` : '—'}
                          </td>
                        </tr>
                      `,
                      )
                      .join('')}
                  </tbody>
                </table></div>`
          }
        </div>

        <div class="card">
          <h2 style="font-size:1.15rem;">تاریخچه واقعی ویرایش‌ها</h2>
          ${
            editHistory.length === 0
              ? '<p style="color:var(--text-muted);margin:0;">هنوز سابقه ویرایشی ثبت نشده است.</p>'
              : `<ul class="info-list">
                  ${editHistory
                    .map(
                      (h) => `
                      <li class="info-list-row">
                        <span>${escapeHtml(h.detail)}</span>
                        <span class="tabular-nums" style="color:var(--text-muted);font-size:0.8125rem;">
                          ${escapeHtml(h.edit_type_label)} · ${escapeHtml(h.actor_name)} · ${h.created_at ? escapeHtml(toJalaliDate(h.created_at)) : '—'}
                        </span>
                      </li>
                    `,
                    )
                    .join('')}
                </ul>`
          }
        </div>
      </div>
    `;

    bodyEl.querySelectorAll('.js-creq-cancel').forEach((btn) => {
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        try {
          const res = await cancelManagedClubChangeRequest(btn.dataset.id);
          await refreshChangesAndHistory();
          showToast({ type: 'info', message: res.detail });
          render();
        } catch (err) {
          showToast({ type: 'error', message: err?.message || 'لغو درخواست ناموفق بود.' });
          btn.disabled = false;
        }
      });
    });
  };

  const renderAnalytics = (bodyEl) => {
    const totals = analyticsData?.totals || club.metrics || {};
    const series = analyticsData?.series || [];
    const maxViews = Math.max(...series.map((s) => s.views), 1);

    bodyEl.innerHTML = `
      <div class="card">
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:1rem;margin-bottom:1.25rem;">
          <div>
            <h2 style="font-size:1.15rem;margin-bottom:0.25rem;">آمار تجمیعی واقعی مجموعه</h2>
            <p style="font-size:0.8125rem;color:var(--text-muted);margin:0;">فقط آمار واقعی پایگاه داده نمایش داده می‌شود و هویت بازدیدکنندگان محرمانه می‌ماند.</p>
          </div>
          <div class="segmented-control">
            <button type="button" class="segmented-btn js-period-btn ${analyticsPeriod === 'daily' ? 'is-active' : ''}" data-period="daily">روزانه</button>
            <button type="button" class="segmented-btn js-period-btn ${analyticsPeriod === 'weekly' ? 'is-active' : ''}" data-period="weekly">هفتگی</button>
            <button type="button" class="segmented-btn js-period-btn ${analyticsPeriod === 'monthly' ? 'is-active' : ''}" data-period="monthly">ماهانه</button>
          </div>
        </div>

        <div class="kpi-grid" style="margin-bottom:1.25rem;">
          <div class="kpi-card"><div class="kpi-label">کل بازدید صفحه</div><div class="kpi-value">${formatNumberFa(totals.views_count || 0)}</div></div>
          <div class="kpi-card"><div class="kpi-label">کل نمایش در جست‌وجو</div><div class="kpi-value">${formatNumberFa(totals.search_impressions || 0)}</div></div>
          <div class="kpi-card"><div class="kpi-label">کل کلیک تماس</div><div class="kpi-value">${formatNumberFa(totals.phone_clicks || 0)}</div></div>
        </div>

        ${
          analyticsLoading
            ? '<p style="color:var(--text-muted);">در حال دریافت سری زمانی آمار...</p>'
            : analyticsError
              ? `<div class="form-alert is-error">${escapeHtml(analyticsError)}</div>`
              : !series.length
                ? '<div class="state-box"><p>هنوز داده‌ای در سری زمانی <code>club_daily_metrics</code> برای این بازه ثبت نشده است. مقادیر بالا مجموع واقعی ذخیره‌شده در پایگاه داده هستند.</p></div>'
                : `
                  <div class="meta-inline" style="margin-bottom:0.75rem;">
                    <span style="color:var(--accent-gold);">■ بازدید صفحه</span>
                    <span class="meta-sep">·</span>
                    <span style="color:var(--info);">■ کلیک روی شماره تماس</span>
                  </div>
                  <div class="chart-bars" role="img" aria-label="نمودار آمار تجمیعی بازدید و کلیک تماس">
                    ${series
                      .map((pt) => {
                        const vh = Math.round((pt.views / maxViews) * 165);
                        const ch = Math.max(pt.phone_clicks > 0 ? 8 : 0, Math.round((pt.phone_clicks / maxViews) * 165));
                        const lbl = pt.date ? toJalaliDate(pt.date) : '';
                        return `
                          <div class="chart-col">
                            <div class="chart-bar-pair">
                              <div class="chart-bar-views" style="height:${vh}px;" title="بازدید: ${pt.views}"></div>
                              <div class="chart-bar-clicks" style="height:${ch}px;" title="کلیک تماس: ${pt.phone_clicks}"></div>
                            </div>
                            <span class="chart-label">${escapeHtml(lbl)}</span>
                          </div>
                        `;
                      })
                      .join('')}
                  </div>
                  <div class="table-wrap" style="margin-top:1.25rem;">
                    <table class="data-table">
                      <thead><tr><th>تاریخ</th><th>بازدید صفحه</th><th>نمایش جست‌وجو</th><th>کلیک شماره تماس</th></tr></thead>
                      <tbody>
                        ${series
                          .map(
                            (pt) => `
                            <tr>
                              <td class="tabular-nums">${pt.date ? escapeHtml(toJalaliDate(pt.date)) : '—'}</td>
                              <td class="tabular-nums">${formatNumberFa(pt.views)}</td>
                              <td class="tabular-nums">${formatNumberFa(pt.search_impressions)}</td>
                              <td class="tabular-nums">${formatNumberFa(pt.phone_clicks)}</td>
                            </tr>
                          `,
                          )
                          .join('')}
                      </tbody>
                    </table>
                  </div>
                `
        }
      </div>
    `;

    bodyEl.querySelectorAll('.js-period-btn').forEach((btn) => {
      btn.addEventListener('click', () => loadAnalytics(btn.dataset.period));
    });
  };

  loadAll();
}

// ---------------------------------------------------------------------------
// LEGACY LOCALSTORAGE DEMO DASHBOARD (DEV-ONLY NON-BACKEND FALLBACK)
// ---------------------------------------------------------------------------

function initDemoManagerDashboard(root, user) {
  let activeTab = 'overview';
  let analyticsPeriod = 'daily';
  let editHistory = [
    { id: 'eh-1', detail: 'به‌روزرسانی ساعات فعالیت روزهای پنج‌شنبه', date: '۱۴۰۵/۰۸/۲۴', type: 'فوری' },
    { id: 'eh-2', detail: 'ارسال درخواست تغییر تعرفه ماهانه به SPORTLINK', date: '۱۴۰۵/۰۸/۱۸', type: 'نیازمند تأیید' },
  ];

  const getManagedClub = () => getClubs().find((c) => c.id === user.managedClubId);

  const render = () => {
    const club = getManagedClub();
    if (!club) {
      root.innerHTML = `<div class="container section"><div class="state-box"><h2>مجموعه متصل به حساب شما یافت نشد.</h2></div></div>`;
      return;
    }

    const sportsList = getSportsList();
    const changeReqs = getChangeRequests().filter((r) => r.clubId === club.id);
    const pendingCount = changeReqs.filter((r) => r.status === 'در انتظار بررسی').length;

    const tabs = [
      { id: 'overview', label: 'داشبورد و اطلاعات مجموعه' },
      { id: 'edit_info', label: 'ویرایش اطلاعات و هویت' },
      { id: 'media', label: 'مدیریت تصاویر' },
      { id: 'sports_fac', label: 'رشته‌ها و امکانات' },
      { id: 'hours', label: 'ساعات فعالیت' },
      { id: 'changes', label: `درخواست‌های تغییر (${formatNumberFa(pendingCount)})` },
      { id: 'analytics', label: 'آمار تجمیعی مجموعه' },
    ];

    root.innerHTML = `
      <div class="container">
        <div class="workspace-shell">
          <aside class="workspace-sidebar" aria-label="منوی پنل مدیر باشگاه">
            <div style="padding:0.5rem 0.75rem 1rem;border-bottom:1px solid var(--border-subtle);margin-bottom:0.75rem;">
              <div style="font-weight:700;">${escapeHtml(club.name)}</div>
              <div style="font-size:0.8125rem;color:var(--text-muted);">محله ${escapeHtml(club.neighborhood)} · مشهد</div>
            </div>
            <nav class="workspace-nav">
              ${tabs
                .map(
                  (t) => `
                  <button type="button" class="workspace-nav-btn js-mgr-tab ${activeTab === t.id ? 'is-active' : ''}" data-tab="${t.id}">
                    <span>${escapeHtml(t.label)}</span>
                  </button>
                `,
                )
                .join('')}
            </nav>
          </aside>

          <section class="workspace-content" id="mgr-tab-body"></section>
        </div>
      </div>
    `;

    root.querySelectorAll('.js-mgr-tab').forEach((btn) => {
      btn.addEventListener('click', () => {
        activeTab = btn.dataset.tab;
        render();
      });
    });

    const bodyEl = document.getElementById('mgr-tab-body');
    if (!bodyEl) return;

    if (activeTab === 'overview') {
      bodyEl.innerHTML = `
        <div class="kpi-grid">
          <div class="kpi-card"><div class="kpi-label">بازدید صفحه مجموعه</div><div class="kpi-value">${formatNumberFa(club.viewsCount)}</div></div>
          <div class="kpi-card"><div class="kpi-label">نمایش در نتایج جست‌وجو</div><div class="kpi-value">${formatNumberFa(club.searchImpressions)}</div></div>
          <div class="kpi-card"><div class="kpi-label">کلیک روی شماره تماس</div><div class="kpi-value">${formatNumberFa(club.phoneClicks)}</div></div>
          <div class="kpi-card"><div class="kpi-label">تغییرات در انتظار تأیید</div><div class="kpi-value">${formatNumberFa(pendingCount)}</div></div>
        </div>
        <div class="card">
          <h2 style="font-size:1.15rem;">خلاصه وضعیت مجموعه</h2>
          <div class="info-list">
            <div class="info-list-row"><span class="info-list-label">نام باشگاه</span><span>${escapeHtml(club.name)}</span></div>
            <div class="info-list-row"><span class="info-list-label">آدرس</span><span>${escapeHtml(club.fullAddress)}</span></div>
            <div class="info-list-row"><span class="info-list-label">شماره تماس</span><span class="tabular-nums">${escapeHtml(club.phone)}</span></div>
            <div class="info-list-row"><span class="info-list-label">قیمت</span><span>${escapeHtml(club.priceInfo?.label || 'استعلام قیمت')}</span></div>
          </div>
        </div>
      `;
    } else if (activeTab === 'edit_info') {
      bodyEl.innerHTML = `
        <div class="form-stack">
          <section class="card">
            <h2 style="font-size:1.15rem;">تغییرات ساده (انتشار فوری)</h2>
            <form id="mgr-minor-form" class="form-stack">
              <div class="form-group"><label class="form-label" for="mgr-short-desc">معرفی کوتاه</label><input type="text" id="mgr-short-desc" class="form-control" value="${escapeHtml(club.shortDescription)}" /></div>
              <div class="form-group"><label class="form-label" for="mgr-desc">توضیحات کامل مجموعه</label><textarea id="mgr-desc" class="form-textarea">${escapeHtml(club.description)}</textarea></div>
              <div class="form-row-2">
                <div class="form-group"><label class="form-label" for="mgr-ig">اینستاگرام</label><input type="text" id="mgr-ig" class="form-control en-wordmark" value="${escapeHtml(club.social?.instagram || '')}" /></div>
                <div class="form-group"><label class="form-label" for="mgr-web">وب‌سایت</label><input type="text" id="mgr-web" class="form-control en-wordmark" value="${escapeHtml(club.website || '')}" /></div>
              </div>
              <div><button type="submit" class="btn btn-primary">انتشار فوری تغییرات ساده</button></div>
            </form>
          </section>
          <section class="card">
            <h2 style="font-size:1.15rem;">تغییرات مهم (نیازمند تأیید SPORTLINK)</h2>
            <form id="mgr-critical-form" class="form-stack">
              <div class="form-row-2">
                <div class="form-group">
                  <label class="form-label" for="mgr-c-field">فیلد موردنظر</label>
                  <select id="mgr-c-field" class="form-select">
                    <option value="name">نام باشگاه</option>
                    <option value="fullAddress">آدرس مجموعه</option>
                    <option value="phone">شماره تماس</option>
                    <option value="priceInfo">قیمت / تعرفه</option>
                  </select>
                </div>
                <div class="form-group"><label class="form-label" for="mgr-c-value">مقدار پیشنهادی جدید</label><input type="text" id="mgr-c-value" class="form-control" /></div>
              </div>
              <div><button type="submit" class="btn btn-secondary">ارسال برای تأیید SPORTLINK</button></div>
            </form>
          </section>
        </div>
      `;
      document.getElementById('mgr-minor-form')?.addEventListener('submit', (e) => {
        e.preventDefault();
        saveClubs(getClubs().map((c) => (c.id === club.id ? { ...c, shortDescription: document.getElementById('mgr-short-desc').value.trim() || c.shortDescription, description: document.getElementById('mgr-desc').value.trim() || c.description, website: document.getElementById('mgr-web').value.trim(), social: { ...c.social, instagram: document.getElementById('mgr-ig').value.trim() }, updatedAtJalali: getCurrentJalaliDate() } : c)));
        editHistory.unshift({ id: `eh-${Date.now()}`, detail: 'ویرایش توضیحات و اطلاعات ارتباطی', date: getCurrentJalaliDate(), type: 'فوری' });
        showToast({ type: 'success', message: 'تغییرات ساده بلافاصله منتشر شد.' });
      });
      document.getElementById('mgr-critical-form')?.addEventListener('submit', (e) => {
        e.preventDefault();
        const field = document.getElementById('mgr-c-field').value;
        const val = document.getElementById('mgr-c-value').value.trim();
        if (!val) return;
        const fieldLabels = { name: 'نام باشگاه', fullAddress: 'آدرس مجموعه', phone: 'شماره تماس', priceInfo: 'قیمت / تعرفه' };
        saveChangeRequests([{ id: `creq-${Date.now()}`, clubId: club.id, clubName: club.name, requestedBy: `${user.firstName} ${user.lastName}`, field, fieldLabel: fieldLabels[field] || field, oldValue: (field === 'priceInfo' ? club.priceInfo?.label : club[field]) || '—', newValue: val, status: 'در انتظار بررسی', submittedAtJalali: getCurrentJalaliDate() }, ...getChangeRequests()]);
        editHistory.unshift({ id: `eh-${Date.now()}`, detail: `درخواست تغییر ${fieldLabels[field]}`, date: getCurrentJalaliDate(), type: 'در انتظار تأیید' });
        pushNotification({ type: 'اعلان‌های سیستمی', title: `درخواست تغییر ${fieldLabels[field]} ثبت شد`, message: 'درخواست تغییر مهم شما در صف بررسی قرار گرفت.', link: '/pages/manager-dashboard.html', userId: user.id });
        showToast({ type: 'info', message: 'درخواست تغییر با وضعیت «در انتظار بررسی» ثبت شد.' });
        render();
      });
    } else if (activeTab === 'media') {
      const sampleGalleryOptions = Object.entries(IMAGES);
      bodyEl.innerHTML = `
        <div class="card">
          <h2 style="font-size:1.15rem;">مدیریت تصاویر مجموعه</h2>
          <div class="grid-3" style="margin-bottom:1.5rem;">
            ${(club.images || []).map((img, idx) => `<div style="border:1px solid var(--border-subtle);border-radius:var(--radius-md);overflow:hidden;"><img src="${escapeHtml(img)}" alt="تصویر ${formatNumberFa(idx + 1)}" style="aspect-ratio:4/3;width:100%;object-fit:cover;" /><div style="padding:0.6rem;display:flex;justify-content:space-between;align-items:center;"><span style="font-size:0.8125rem;">تصویر ${formatNumberFa(idx + 1)}</span><button type="button" class="btn btn-danger btn-sm js-mgr-del-img" data-idx="${idx}" ${(club.images || []).length <= 1 ? 'disabled' : ''}>حذف</button></div></div>`).join('')}
          </div>
          <div style="display:flex;gap:0.75rem;align-items:end;flex-wrap:wrap;">
            <div class="form-group" style="min-width:240px;"><label class="form-label" for="mgr-add-img-select">افزودن تصویر از آرشیو نمونه</label><select id="mgr-add-img-select" class="form-select">${sampleGalleryOptions.map(([k, url]) => `<option value="${url}">${escapeHtml(k)}</option>`).join('')}</select></div>
            <button type="button" class="btn btn-primary" id="mgr-add-img-btn">افزودن تصویر</button>
          </div>
        </div>
      `;
      document.getElementById('mgr-add-img-btn')?.addEventListener('click', () => {
        saveClubs(getClubs().map((c) => (c.id === club.id ? { ...c, images: [...(c.images || []), document.getElementById('mgr-add-img-select').value] } : c)));
        render();
      });
      bodyEl.querySelectorAll('.js-mgr-del-img').forEach((btn) => {
        btn.addEventListener('click', () => {
          const idx = parseInt(btn.dataset.idx, 10);
          if ((club.images || []).length <= 1) return;
          saveClubs(getClubs().map((c) => (c.id === club.id ? { ...c, images: c.images.filter((_, i) => i !== idx) } : c)));
          render();
        });
      });
    } else if (activeTab === 'sports_fac') {
      bodyEl.innerHTML = `
        <div class="form-stack">
          <section class="card">
            <h2 style="font-size:1.15rem;">مدیریت رشته‌ها و امکانات استاندارد</h2>
            <form id="mgr-sf-form" class="form-stack">
              <div><h3 style="font-size:0.95rem;margin-bottom:0.75rem;">امکانات مجموعه</h3><div class="check-grid">${FACILITIES.map((f) => `<label class="check-item"><input type="checkbox" class="js-mgr-fac" value="${escapeHtml(f.id)}" ${(club.facilities || []).includes(f.id) ? 'checked' : ''} /><span>${escapeHtml(f.name)}</span></label>`).join('')}</div></div>
              <div><h3 style="font-size:0.95rem;margin-bottom:0.75rem;">رشته‌های ورزشی</h3><div class="check-grid">${sportsList.slice(0, 14).map((sp) => `<label class="check-item"><input type="checkbox" class="js-mgr-sport" value="${escapeHtml(sp.id)}" ${(club.sports || []).includes(sp.id) ? 'checked' : ''} /><span>${escapeHtml(sp.name)}</span></label>`).join('')}</div></div>
              <div><button type="submit" class="btn btn-primary">ذخیره فوری رشته‌ها و امکانات</button></div>
            </form>
          </section>
          <section class="card">
            <h2 style="font-size:1.15rem;">درخواست افزودن امکانات سفارشی جدید</h2>
            <form id="mgr-custom-fac-form" style="display:flex;gap:0.75rem;flex-wrap:wrap;"><input type="text" id="mgr-custom-fac-input" class="form-control" style="max-width:340px;" placeholder="مثلاً اتاق یخ‌درمانی" /><button type="submit" class="btn btn-secondary">ارسال برای تأیید</button></form>
          </section>
        </div>
      `;
      document.getElementById('mgr-sf-form')?.addEventListener('submit', (e) => {
        e.preventDefault();
        saveClubs(getClubs().map((c) => (c.id === club.id ? { ...c, facilities: Array.from(bodyEl.querySelectorAll('.js-mgr-fac:checked')).map((i) => i.value), sports: Array.from(bodyEl.querySelectorAll('.js-mgr-sport:checked')).map((i) => i.value), updatedAtJalali: getCurrentJalaliDate() } : c)));
        showToast({ type: 'success', message: 'رشته‌ها و امکانات به‌روزرسانی شدند.' });
      });
      document.getElementById('mgr-custom-fac-form')?.addEventListener('submit', (e) => {
        e.preventDefault();
        const val = document.getElementById('mgr-custom-fac-input').value.trim();
        if (!val) return;
        saveChangeRequests([{ id: `creq-${Date.now()}`, clubId: club.id, clubName: club.name, requestedBy: `${user.firstName} ${user.lastName}`, field: 'customFacility', fieldLabel: 'امکانات سفارشی جدید', oldValue: '—', newValue: val, status: 'در انتظار بررسی', submittedAtJalali: getCurrentJalaliDate() }, ...getChangeRequests()]);
        render();
      });
    } else if (activeTab === 'hours') {
      bodyEl.innerHTML = `<div class="card"><h2 style="font-size:1.15rem;">مدیریت ساعات فعالیت</h2><form id="mgr-hours-form" class="form-stack">${WEEK_DAYS.map(([k, label]) => { const slot = club.hours?.[k] || { open: '08:00', close: '22:00' }; return `<div class="form-row-2" style="align-items:center;border-bottom:1px solid var(--border-subtle);padding-bottom:0.75rem;"><strong>${label}</strong><div style="display:flex;gap:0.5rem;"><input type="text" class="form-control js-h-open" data-day="${k}" value="${escapeHtml(slot.open)}" /><input type="text" class="form-control js-h-close" data-day="${k}" value="${escapeHtml(slot.close)}" /></div></div>`; }).join('')}<div><button type="submit" class="btn btn-primary">ذخیره ساعات فعالیت</button></div></form></div>`;
      document.getElementById('mgr-hours-form')?.addEventListener('submit', (e) => {
        e.preventDefault();
        const nextHours = { ...(club.hours || {}) };
        bodyEl.querySelectorAll('.js-h-open').forEach((inp) => { const d = inp.dataset.day; nextHours[d] = { ...(nextHours[d] || {}), open: inp.value.trim() || '08:00', close: bodyEl.querySelector(`.js-h-close[data-day="${d}"]`)?.value.trim() || '22:00' }; });
        saveClubs(getClubs().map((c) => (c.id === club.id ? { ...c, hours: nextHours, updatedAtJalali: getCurrentJalaliDate() } : c)));
        showToast({ type: 'success', message: 'ساعات فعالیت به‌روزرسانی شد.' });
      });
    } else if (activeTab === 'changes') {
      bodyEl.innerHTML = `<div class="form-stack"><div class="card"><h2 style="font-size:1.15rem;">وضعیت درخواست‌های تغییر</h2>${changeReqs.length === 0 ? '<p style="color:var(--text-muted);margin:0;">درخواستی ثبت نشده است.</p>' : `<div class="table-wrap"><table class="data-table table-responsive-cards"><thead><tr><th>فیلد</th><th>مقدار جدید</th><th>تاریخ</th><th>وضعیت</th></tr></thead><tbody>${changeReqs.map((r) => `<tr><td data-label="فیلد">${escapeHtml(r.fieldLabel)}</td><td data-label="مقدار جدید">${escapeHtml(r.newValue)}</td><td data-label="تاریخ" class="tabular-nums">${escapeHtml(r.submittedAtJalali)}</td><td data-label="وضعیت"><span class="status-label ${changeStatusClass(r.status)}">${escapeHtml(r.status)}</span></td></tr>`).join('')}</tbody></table></div>`}</div><div class="card"><h2 style="font-size:1.15rem;">تاریخچه ویرایش‌ها</h2><ul class="info-list">${editHistory.map((h) => `<li class="info-list-row"><span>${escapeHtml(h.detail)}</span><span class="tabular-nums" style="color:var(--text-muted);font-size:0.8125rem;">${escapeHtml(h.type)} · ${escapeHtml(h.date)}</span></li>`).join('')}</ul></div></div>`;
    } else if (activeTab === 'analytics') {
      const series = ANALYTICS_SERIES[analyticsPeriod] || ANALYTICS_SERIES.daily;
      const maxViews = Math.max(...series.map((s) => s.views), 1);
      bodyEl.innerHTML = `<div class="card"><div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:1rem;margin-bottom:1.25rem;"><h2 style="font-size:1.15rem;margin:0;">آمار نمایشی (حالت توسعه)</h2><div class="segmented-control"><button type="button" class="segmented-btn js-period-btn ${analyticsPeriod === 'daily' ? 'is-active' : ''}" data-period="daily">روزانه</button><button type="button" class="segmented-btn js-period-btn ${analyticsPeriod === 'weekly' ? 'is-active' : ''}" data-period="weekly">هفتگی</button><button type="button" class="segmented-btn js-period-btn ${analyticsPeriod === 'monthly' ? 'is-active' : ''}" data-period="monthly">ماهانه</button></div></div><div class="chart-bars">${series.map((pt) => `<div class="chart-col"><div class="chart-bar-pair"><div class="chart-bar-views" style="height:${Math.round((pt.views / maxViews) * 165)}px;"></div><div class="chart-bar-clicks" style="height:${Math.max(8, Math.round((pt.phoneClicks / maxViews) * 165))}px;"></div></div><span class="chart-label">${escapeHtml(pt.label)}</span></div>`).join('')}</div></div>`;
      bodyEl.querySelectorAll('.js-period-btn').forEach((btn) => btn.addEventListener('click', () => { analyticsPeriod = btn.dataset.period; render(); }));
    }
  };

  render();
}
