/**
 * SPORTLINK Super Admin — Audit Activity Logs View
 * Filterable by keyword, target_type, and date range, with JSON metadata inspector.
 */

import { AdminApi } from '../api.js';
import {
  closeModal,
  debounce,
  escapeHtml,
  openModal,
  renderPaginationHtml,
  skeletonRowsHtml,
  toJalaliDateTime,
} from '../utils.js';

const TARGET_TYPES = [
  ['', 'همه موجودیت‌ها'],
  ['club', 'باشگاه'],
  ['club_manager', 'مدیر باشگاه'],
  ['user', 'کاربر'],
  ['management_request', 'درخواست مدیریت'],
  ['change_request', 'درخواست تغییر'],
  ['report', 'گزارش تخلف'],
  ['contact_message', 'پیام تماس'],
  ['sports_category', 'دسته‌بندی ورزش'],
  ['sport', 'رشته ورزشی'],
  ['club_type', 'نوع مجموعه'],
  ['neighborhood', 'محله'],
  ['facility', 'امکانات'],
  ['announcement', 'اطلاعیه همگانی'],
  ['platform_settings', 'تنظیمات سامانه'],
  ['sub_admin_permissions', 'دسترسی مدیر فرعی'],
];

export async function renderLogsView(container) {
  const state = { q: '', target_type: '', date_from: '', date_to: '', page: 1, page_size: 30 };

  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1>تاریخچه فعالیت‌ها و گزارش ممیزی</h1>
        <p>ثبت تغییرناپذیر تمام اقدامات مدیریتی همراه با عامل، زمان و جزئیات فنی</p>
      </div>
      <div class="page-head-actions">
        <button type="button" class="btn" id="logs-refresh-btn">تازه‌سازی</button>
      </div>
    </div>

    <div class="toolbar">
      <input type="search" id="log-f-q" class="input search-input" placeholder="جست‌وجو در نام مدیر، عنوان عملیات یا شناسه..." />
      <select id="log-f-type" class="select">
        ${TARGET_TYPES.map(([v, l]) => `<option value="${v}">${escapeHtml(l)}</option>`).join('')}
      </select>
      <input type="date" id="log-f-from" class="input ltr" aria-label="از تاریخ" />
      <input type="date" id="log-f-to" class="input ltr" aria-label="تا تاریخ" />
      <button type="button" class="btn btn-ghost btn-sm" id="log-f-reset">پاک‌کردن فیلترها</button>
    </div>

    <div class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th>زمان</th>
            <th>عامل</th>
            <th>شرح عملیات</th>
            <th>نوع موجودیت</th>
            <th>شناسه هدف</th>
            <th>جزئیات</th>
          </tr>
        </thead>
        <tbody id="logs-tbody">${skeletonRowsHtml(6, 7)}</tbody>
      </table>
    </div>
    <div id="logs-pagination"></div>
  `;

  const loadTable = async () => {
    const tbody = document.getElementById('logs-tbody');
    const pagEl = document.getElementById('logs-pagination');
    if (!tbody || !pagEl) return;
    tbody.innerHTML = skeletonRowsHtml(6, 7);

    try {
      const data = await AdminApi.listActivityLogs(state);
      const rows = data?.results || [];
      if (rows.length === 0) {
        tbody.innerHTML = `<tr><td colspan="6"><div class="state-box" style="border:none;background:transparent;"><h3>رویدادی یافت نشد</h3><p>با فیلترهای فعلی هیچ لاگی پیدا نشد.</p></div></td></tr>`;
        pagEl.innerHTML = '';
        return;
      }

      tbody.innerHTML = rows
        .map(
          (log) => `<tr>
            <td class="tabular-nums" style="white-space:nowrap;">${escapeHtml(toJalaliDateTime(log.created_at))}</td>
            <td><div class="cell-primary">${escapeHtml(log.actor_name || 'سامانه')}</div></td>
            <td>${escapeHtml(log.action)}</td>
            <td class="mono">${escapeHtml(log.target_type || '—')}</td>
            <td class="mono">${escapeHtml(log.target_id ? String(log.target_id).slice(0, 18) : '—')}</td>
            <td><button type="button" class="btn btn-sm js-log-view" data-id="${escapeHtml(log.id)}">مشاهده</button></td>
          </tr>`
        )
        .join('');

      const byId = new Map(rows.map((r) => [String(r.id), r]));
      tbody.querySelectorAll('.js-log-view').forEach((btn) =>
        btn.addEventListener('click', () => {
          const log = byId.get(btn.dataset.id);
          if (!log) return;
          openModal({
            title: 'جزئیات فنی رویداد',
            size: 'md',
            bodyHtml: `
              <div class="kv-grid">
                <div><div class="kv-item-label">عامل</div><div class="kv-item-val">${escapeHtml(log.actor_name)}</div></div>
                <div><div class="kv-item-label">زمان</div><div class="kv-item-val tabular-nums">${escapeHtml(toJalaliDateTime(log.created_at))}</div></div>
                <div><div class="kv-item-label">نوع هدف</div><div class="kv-item-val mono">${escapeHtml(log.target_type || '—')}</div></div>
                <div><div class="kv-item-label">شناسه هدف</div><div class="kv-item-val mono">${escapeHtml(log.target_id || '—')}</div></div>
              </div>
              <div style="margin-bottom:12px;">
                <div class="kv-item-label">شرح عملیات</div>
                <div class="kv-item-val">${escapeHtml(log.action)}</div>
              </div>
              <div class="kv-item-label" style="margin-bottom:6px;">فراداده / تغییرات (JSON)</div>
              <pre class="json-pre">${escapeHtml(JSON.stringify(log.metadata || {}, null, 2))}</pre>
            `,
            footerHtml: `<button type="button" class="btn" id="log-m-close">بستن</button>`,
            onMount: () => document.getElementById('log-m-close')?.addEventListener('click', closeModal),
          });
        })
      );

      pagEl.innerHTML = renderPaginationHtml({ count: data.count, page: data.page, pageSize: data.page_size });
      pagEl.querySelectorAll('.js-page-btn').forEach((btn) =>
        btn.addEventListener('click', () => {
          const next = Number(btn.dataset.page);
          if (next >= 1) {
            state.page = next;
            loadTable();
          }
        })
      );
    } catch (error) {
      tbody.innerHTML = `<tr><td colspan="6"><div class="state-box" style="border:none;background:transparent;"><h3>خطا در دریافت تاریخچه</h3><p>${escapeHtml(error?.message || '')}</p><button type="button" class="btn btn-primary" id="logs-retry">تلاش مجدد</button></div></td></tr>`;
      document.getElementById('logs-retry')?.addEventListener('click', loadTable);
    }
  };

  document.getElementById('log-f-q')?.addEventListener('input', debounce((e) => { state.q = e.target.value.trim(); state.page = 1; loadTable(); }, 320));
  document.getElementById('log-f-type')?.addEventListener('change', (e) => { state.target_type = e.target.value; state.page = 1; loadTable(); });
  document.getElementById('log-f-from')?.addEventListener('change', (e) => { state.date_from = e.target.value; state.page = 1; loadTable(); });
  document.getElementById('log-f-to')?.addEventListener('change', (e) => { state.date_to = e.target.value; state.page = 1; loadTable(); });
  document.getElementById('log-f-reset')?.addEventListener('click', () => {
    state.q = ''; state.target_type = ''; state.date_from = ''; state.date_to = ''; state.page = 1;
    ['log-f-q', 'log-f-type', 'log-f-from', 'log-f-to'].forEach((id) => { const el = document.getElementById(id); if (el) el.value = ''; });
    loadTable();
  });
  document.getElementById('logs-refresh-btn')?.addEventListener('click', loadTable);

  await loadTable();
}
