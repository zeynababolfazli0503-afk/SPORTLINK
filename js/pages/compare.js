/**
 * SPORTLINK — Compare Clubs Page Controller (Max 2 Clubs)
 * Backend-authenticated users persist comparison via /api/user/compare/.
 * Guests compare temporarily in browser LocalStorage.
 */

import { getPublishedClubs } from '../storage.js';
import { resolveClubDirectory, resolveClubIds } from '../api/resolver.js';
import { getCurrentUser, isBackendSessionUser } from '../auth.js';
import {
  getCompareIds,
  getComparedClubs,
  syncUserCompare,
  replaceCompareClubsAsync,
  removeCompareClubAsync,
  clearCompareAsync,
  buildComparisonRows,
} from '../comparison.js';
import { escapeHtml, showToast } from '../components/ui.js';

export function initComparePage() {
  const user = getCurrentUser();
  const backendMode = isBackendSessionUser();
  const guestNotice = document.getElementById('compare-guest-notice');
  const selectorsWrap = document.getElementById('compare-selectors');
  const contentWrap = document.getElementById('compare-content');

  if (guestNotice) {
    guestNotice.hidden = Boolean(user);
  }

  let renderToken = 0;

  const matchesSelected = (selectedId, club) =>
    Boolean(selectedId) &&
    (selectedId === club.id ||
      (club.apiId && selectedId === club.apiId) ||
      (club.legacyKey && selectedId === club.legacyKey));

  const renderLoading = () => {
    if (selectorsWrap) {
      selectorsWrap.setAttribute('aria-busy', 'true');
      selectorsWrap.innerHTML = `
        <div class="card">
          <div class="state-box" style="margin:0;">
            <p style="margin:0;">در حال بارگذاری فهرست باشگاه‌ها...</p>
          </div>
        </div>
      `;
    }
    if (contentWrap) {
      contentWrap.setAttribute('aria-busy', 'true');
      contentWrap.innerHTML = `
        <div class="state-box">
          <h3>در حال بارگذاری اطلاعات مقایسه...</h3>
        </div>
      `;
    }
  };

  const clearBusy = () => {
    selectorsWrap?.removeAttribute('aria-busy');
    contentWrap?.removeAttribute('aria-busy');
  };

  const render = async () => {
    const token = ++renderToken;
    const localClubs = backendMode ? [] : getPublishedClubs();
    renderLoading();

    let selected = [];
    let unresolved = [];
    let serverError = null;
    let directoryResult;

    try {
      if (backendMode) {
        const [cmpRes, dirRes] = await Promise.all([
          syncUserCompare().catch((err) => {
            serverError = err;
            return null;
          }),
          resolveClubDirectory({ localClubs: [] }),
        ]);
        if (token !== renderToken) return;
        selected = cmpRes ? getComparedClubs() : [];
        directoryResult = dirRes;
      } else {
        const [selRes, dirRes] = await Promise.all([
          resolveClubIds(getCompareIds(), { localClubs }),
          resolveClubDirectory({ localClubs }),
        ]);
        if (token !== renderToken) return;
        selected = selRes.clubs;
        unresolved = selRes.unresolved;
        directoryResult = dirRes;
      }
    } catch (error) {
      if (token !== renderToken) return;
      clearBusy();
      if (selectorsWrap) selectorsWrap.innerHTML = '';
      if (contentWrap) {
        contentWrap.innerHTML = `
          <div class="state-box" role="alert">
            <h3>دریافت اطلاعات مقایسه ممکن نشد</h3>
            <p>${escapeHtml(error?.message || 'خطا در ارتباط با سرور. لطفاً دوباره تلاش کنید.')}</p>
            <button type="button" class="btn btn-primary btn-sm" id="compare-retry-btn">تلاش مجدد</button>
          </div>
        `;
        document.getElementById('compare-retry-btn')?.addEventListener('click', () => void render());
      }
      return;
    }

    clearBusy();

    if (backendMode && serverError) {
      if (selectorsWrap) selectorsWrap.innerHTML = '';
      if (contentWrap) {
        contentWrap.innerHTML = `
          <div class="state-box" role="alert">
            <h3>دریافت فهرست مقایسه ممکن نشد</h3>
            <p>${escapeHtml(serverError?.message || 'خطا در ارتباط با سرور.')}</p>
            <button type="button" class="btn btn-primary btn-sm" id="compare-retry-btn">تلاش دوباره</button>
          </div>
        `;
        document.getElementById('compare-retry-btn')?.addEventListener('click', () => void render());
      }
      return;
    }

    const ids = backendMode
      ? selected.map((c) => c.apiId || c.id)
      : getCompareIds();
    const directoryClubs = directoryResult.clubs;
    const directoryUnavailable = !directoryResult.apiAvailable && Boolean(directoryResult.error);
    const selectedWarning =
      unresolved.length > 0
        ? `<div class="form-alert is-warning" style="margin-bottom:1rem;">${unresolved.length} باشگاه انتخاب‌شده در دسترس نیست و نمایش داده نشد.</div>`
        : '';
    const directoryWarning = directoryUnavailable
      ? `<div class="form-alert is-warning" role="alert" style="margin-bottom:1rem;display:flex;align-items:center;justify-content:space-between;gap:0.75rem;flex-wrap:wrap;">
           <span>${backendMode ? 'دریافت فهرست باشگاه‌ها برای انتخاب ممکن نشد.' : 'اتصال به API ممکن نشد؛ از باشگاه‌های محلی استفاده می‌شود.'}</span>
           <button type="button" class="btn btn-secondary btn-sm" id="compare-dir-retry-btn">تلاش مجدد</button>
         </div>`
      : '';

    const clubA = selected[0] || null;
    const clubB = selected[1] || null;

    if (selectorsWrap) {
      if (directoryClubs.length === 0 && !directoryUnavailable) {
        selectorsWrap.innerHTML = `
          <div class="card">
            <div class="state-box" style="margin:0;">
              <h3>در حال حاضر باشگاهی برای انتخاب ثبت نشده است</h3>
              <p style="margin-bottom:0;">با انتشار باشگاه‌ها در سامانه، امکان انتخاب و مقایسه آن‌ها در این بخش فعال می‌شود.</p>
            </div>
          </div>
        `;
      } else {
        selectorsWrap.innerHTML = `
          <div class="card">
            ${directoryWarning}
            <div class="form-row-2" style="align-items:end;">
              <div class="form-group">
                <label class="form-label" for="compare-select-a">باشگاه اول</label>
                <select id="compare-select-a" class="form-select" ${directoryClubs.length === 0 ? 'disabled' : ''}>
                  <option value="">انتخاب باشگاه...</option>
                  ${directoryClubs
                    .map((c) => {
                      const optionVal = backendMode ? (c.apiId || c.id) : c.id;
                      const selectedA = matchesSelected(ids[0], c);
                      const selectedB = matchesSelected(ids[1], c);
                      return `<option value="${escapeHtml(optionVal)}" ${selectedA ? 'selected' : ''} ${selectedB ? 'disabled' : ''}>${escapeHtml(c.name)} (${escapeHtml(c.neighborhood)})</option>`;
                    })
                    .join('')}
                </select>
              </div>
              <div class="form-group">
                <label class="form-label" for="compare-select-b">باشگاه دوم</label>
                <select id="compare-select-b" class="form-select" ${directoryClubs.length === 0 ? 'disabled' : ''}>
                  <option value="">انتخاب باشگاه...</option>
                  ${directoryClubs
                    .map((c) => {
                      const optionVal = backendMode ? (c.apiId || c.id) : c.id;
                      const selectedA = matchesSelected(ids[0], c);
                      const selectedB = matchesSelected(ids[1], c);
                      return `<option value="${escapeHtml(optionVal)}" ${selectedB ? 'selected' : ''} ${selectedA ? 'disabled' : ''}>${escapeHtml(c.name)} (${escapeHtml(c.neighborhood)})</option>`;
                    })
                    .join('')}
                </select>
              </div>
            </div>
            ${
              ids.length > 0
                ? `<div style="margin-top:1rem;display:flex;justify-content:flex-end;">
                     <button type="button" class="btn btn-ghost btn-sm" id="compare-clear-all-btn">پاک‌کردن هر دو</button>
                   </div>`
                : ''
            }
          </div>
        `;

        document.getElementById('compare-dir-retry-btn')?.addEventListener('click', () => void render());

        const selA = document.getElementById('compare-select-a');
        const selB = document.getElementById('compare-select-b');

        const updatePair = async () => {
          const next = [selA?.value, selB?.value].filter(Boolean);
          const unique = [...new Set(next)].slice(0, 2);
          try {
            await replaceCompareClubsAsync(unique);
            void render();
          } catch (error) {
            showToast({ type: 'error', message: error?.message || 'ذخیره فهرست مقایسه ممکن نشد.' });
            void render();
          }
        };

        selA?.addEventListener('change', () => void updatePair());
        selB?.addEventListener('change', () => void updatePair());

        document.getElementById('compare-clear-all-btn')?.addEventListener('click', async () => {
          try {
            await clearCompareAsync();
            showToast({ type: 'info', message: 'فهرست مقایسه پاک شد.' });
            void render();
          } catch (error) {
            showToast({ type: 'error', message: error?.message || 'پاک‌کردن فهرست مقایسه ممکن نشد.' });
          }
        });
      }
    }

    if (!contentWrap) return;

    if (!clubA && !clubB) {
      contentWrap.innerHTML = `
        ${selectedWarning}
        ${
          unresolved.length > 0
            ? `<div class="state-box">
                <h3>باشگاه‌های انتخاب‌شده در دسترس نیستند</h3>
                <p>برای به‌روزرسانی اتصال یا حذف باشگاه‌های ناموجود از فهرست مقایسه تلاش کنید.</p>
                <button type="button" class="btn btn-secondary btn-sm" id="compare-empty-retry-btn">تلاش مجدد</button>
              </div>`
            : `<div class="state-box">
                <h3>هنوز باشگاهی برای مقایسه انتخاب نشده است</h3>
                <p>حداکثر دو باشگاه از شهر مشهد را از فهرست بالا یا از دایرکتوری باشگاه‌ها انتخاب کنید تا مشخصات آن‌ها را کنار هم ببینید.</p>
                <a href="/pages/clubs.html" class="btn btn-primary">انتخاب از دایرکتوری باشگاه‌ها</a>
              </div>`
        }
      `;
      document.getElementById('compare-empty-retry-btn')?.addEventListener('click', () => void render());
      return;
    }

    const rows = buildComparisonRows(clubA, clubB);

    const desktopTableHtml = `
      <div class="table-wrap compare-table-desktop">
        <table class="data-table">
          <thead>
            <tr>
              <th style="width:180px;">شاخص مقایسه</th>
              <th>
                ${
                  clubA
                    ? `<div style="display:flex;align-items:center;justify-content:space-between;gap:0.5rem;">
                         <a href="/pages/club-detail.html?id=${encodeURIComponent(clubA.id)}" style="color:var(--accent-gold);">${escapeHtml(clubA.name)}</a>
                         <button type="button" class="btn btn-ghost btn-sm js-remove-cmp" data-id="${escapeHtml(backendMode ? (clubA.apiId || clubA.id) : clubA.id)}" style="min-height:28px;padding:0.15rem 0.5rem;">حذف</button>
                       </div>`
                    : 'انتخاب نشده'
                }
              </th>
              <th>
                ${
                  clubB
                    ? `<div style="display:flex;align-items:center;justify-content:space-between;gap:0.5rem;">
                         <a href="/pages/club-detail.html?id=${encodeURIComponent(clubB.id)}" style="color:var(--accent-gold);">${escapeHtml(clubB.name)}</a>
                         <button type="button" class="btn btn-ghost btn-sm js-remove-cmp" data-id="${escapeHtml(backendMode ? (clubB.apiId || clubB.id) : clubB.id)}" style="min-height:28px;padding:0.15rem 0.5rem;">حذف</button>
                       </div>`
                    : 'انتخاب نشده'
                }
              </th>
            </tr>
          </thead>
          <tbody>
            ${rows
              .map(
                (r) => `
                <tr>
                  <th scope="row" style="background:transparent;color:var(--text-muted);">${escapeHtml(r.label)}</th>
                  <td>${escapeHtml(r.valA)}</td>
                  <td>${escapeHtml(r.valB)}</td>
                </tr>
              `
              )
              .join('')}
          </tbody>
        </table>
      </div>
    `;

    const mobileCardsHtml = `
      <div class="compare-mobile-cards">
        ${rows
          .map(
            (r) => `
            <div class="card" style="padding:1rem;">
              <div style="font-size:0.8125rem;color:var(--accent-gold);font-weight:700;margin-bottom:0.6rem;">${escapeHtml(r.label)}</div>
              <div style="display:flex;flex-direction:column;gap:0.5rem;font-size:0.875rem;">
                <div>
                  <strong style="color:var(--text-muted);display:block;font-size:0.75rem;">${escapeHtml(clubA ? clubA.name : 'باشگاه اول')}</strong>
                  <span>${escapeHtml(r.valA)}</span>
                </div>
                <div style="border-top:1px solid var(--border-subtle);padding-top:0.5rem;">
                  <strong style="color:var(--text-muted);display:block;font-size:0.75rem;">${escapeHtml(clubB ? clubB.name : 'باشگاه دوم')}</strong>
                  <span>${escapeHtml(r.valB)}</span>
                </div>
              </div>
            </div>
          `
          )
          .join('')}
      </div>
    `;

    contentWrap.innerHTML = `${selectedWarning}${desktopTableHtml}${mobileCardsHtml}`;

    contentWrap.querySelectorAll('.js-remove-cmp').forEach((btn) => {
      btn.addEventListener('click', async () => {
        if (btn.disabled) return;
        btn.disabled = true;
        try {
          await removeCompareClubAsync(btn.dataset.id);
          void render();
        } catch (error) {
          showToast({ type: 'error', message: error?.message || 'حذف باشگاه از مقایسه ممکن نشد.' });
          btn.disabled = false;
        }
      });
    });
  };

  void render();
}
