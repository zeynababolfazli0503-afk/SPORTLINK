/**
 * SPORTLINK Super Admin — Users Management View
 * Safe read-only user detail projection (never displays password/hash/OTP) + activate/suspend.
 */

import { AdminApi } from '../api.js';
import {
  closeModal,
  confirmAction,
  debounce,
  escapeHtml,
  formatNumberFa,
  openModal,
  renderPaginationHtml,
  roleLabelFa,
  showToast,
  skeletonRowsHtml,
  toJalaliDate,
  toJalaliDateTime,
} from '../utils.js';

export async function renderUsersView(container) {
  const state = { q: '', role: '', is_active: '', page: 1, page_size: 20 };

  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1>مدیریت کاربران</h1>
        <p>مشاهده حساب‌های کاربری، بررسی سوابق امن و فعال‌سازی یا تعلیق حساب‌ها</p>
      </div>
      <div class="page-head-actions">
        <button type="button" class="btn" id="users-refresh-btn">تازه‌سازی</button>
      </div>
    </div>

    <div class="toolbar">
      <input type="search" id="usr-f-q" class="input search-input" placeholder="جست‌وجو بر اساس نام، شماره موبایل یا ایمیل..." />
      <select id="usr-f-role" class="select">
        <option value="">همه نقش‌ها</option>
        <option value="user">کاربر عادی</option>
        <option value="manager">مدیر باشگاه</option>
        <option value="sub_admin">مدیر فرعی</option>
        <option value="super_admin">مدیر کل</option>
      </select>
      <select id="usr-f-active" class="select">
        <option value="">همه وضعیت‌ها</option>
        <option value="true">فعال</option>
        <option value="false">غیرفعال / تعلیق‌شده</option>
      </select>
    </div>

    <div class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th>نام و نام خانوادگی</th>
            <th>موبایل / ایمیل</th>
            <th>نقش</th>
            <th>شهر</th>
            <th>وضعیت</th>
            <th>تاریخ عضویت</th>
            <th>عملیات</th>
          </tr>
        </thead>
        <tbody id="users-tbody">${skeletonRowsHtml(7, 6)}</tbody>
      </table>
    </div>
    <div id="users-pagination"></div>
  `;

  const openUserDetail = async (userId) => {
    openModal({
      title: 'در حال بارگذاری اطلاعات کاربر...',
      size: 'md',
      bodyHtml: `<div class="skeleton skel-line"></div><div class="skeleton skel-line"></div><div class="skeleton" style="height:120px;"></div>`,
    });
    try {
      const res = await AdminApi.getUser(userId);
      const u = res?.user || res;
      const act = u.activity || {};
      const mc = u.managed_club;
      openModal({
        title: `پرونده کاربر: ${u.full_name || u.mobile}`,
        size: 'md',
        bodyHtml: `
          <div class="kv-grid">
            <div><div class="kv-item-label">نام کامل</div><div class="kv-item-val">${escapeHtml(u.full_name || '—')}</div></div>
            <div><div class="kv-item-label">نقش</div><div class="kv-item-val">${escapeHtml(u.role_label || roleLabelFa(u.role))}</div></div>
            <div><div class="kv-item-label">شماره موبایل</div><div class="kv-item-val ltr">${escapeHtml(u.mobile)}</div></div>
            <div><div class="kv-item-label">ایمیل</div><div class="kv-item-val ltr">${escapeHtml(u.email || '—')}</div></div>
            <div><div class="kv-item-label">وضعیت حساب</div><div class="kv-item-val"><span class="status-text ${u.is_active ? 'ok' : 'err'}">${u.is_active ? 'فعال' : 'تعلیق‌شده'}</span></div></div>
            <div><div class="kv-item-label">شهر</div><div class="kv-item-val">${escapeHtml(u.city || '—')}</div></div>
            <div><div class="kv-item-label">تاریخ عضویت</div><div class="kv-item-val tabular-nums">${escapeHtml(toJalaliDateTime(u.created_at))}</div></div>
            <div><div class="kv-item-label">آخرین بروزرسانی</div><div class="kv-item-val tabular-nums">${escapeHtml(toJalaliDateTime(u.updated_at))}</div></div>
          </div>

          <div class="kpi-grid" style="grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-bottom:16px;">
            <div class="kpi-card" style="padding:12px;"><span class="kpi-label">نشست فعال</span><strong class="kpi-value" style="font-size:1.25rem;">${escapeHtml(formatNumberFa(act.active_sessions))}</strong></div>
            <div class="kpi-card" style="padding:12px;"><span class="kpi-label">باشگاه محبوب</span><strong class="kpi-value" style="font-size:1.25rem;">${escapeHtml(formatNumberFa(act.favorite_clubs_count))}</strong></div>
            <div class="kpi-card" style="padding:12px;"><span class="kpi-label">رشته محبوب</span><strong class="kpi-value" style="font-size:1.25rem;">${escapeHtml(formatNumberFa(act.favorite_sports_count))}</strong></div>
            <div class="kpi-card" style="padding:12px;"><span class="kpi-label">گزارش ثبت‌شده</span><strong class="kpi-value" style="font-size:1.25rem;">${escapeHtml(formatNumberFa(act.reports_count))}</strong></div>
          </div>

          ${
            mc
              ? `<div class="alert ok" style="margin-bottom:12px;">باشگاه تحت مدیریت: <strong>${escapeHtml(mc.name)}</strong> (${escapeHtml(mc.status_label)})</div>`
              : ''
          }
          ${u.bio ? `<div style="margin-bottom:12px;"><div class="kv-item-label">معرفی کاربر</div><div class="kv-item-val">${escapeHtml(u.bio)}</div></div>` : ''}
          ${
            Array.isArray(u.management_requests) && u.management_requests.length > 0
              ? `<div>
                  <div class="kv-item-label" style="margin-bottom:6px;">درخواست‌های مدیریت ثبت‌شده</div>
                  <div class="activity-list">
                    ${u.management_requests
                      .map(
                        (mr) => `<div class="activity-row"><div class="activity-main"><strong>${escapeHtml(mr.requested_club_name)}</strong><div class="activity-meta">${escapeHtml(mr.status_label)}</div></div><span class="activity-time">${escapeHtml(toJalaliDate(mr.submitted_at))}</span></div>`
                      )
                      .join('')}
                  </div>
                </div>`
              : ''
          }
        `,
        footerHtml: `<button type="button" class="btn" id="usr-d-close">بستن</button>`,
        onMount: () => document.getElementById('usr-d-close')?.addEventListener('click', closeModal),
      });
    } catch (error) {
      openModal({
        title: 'خطا',
        size: 'sm',
        bodyHtml: `<div class="alert err">${escapeHtml(error?.message || 'دریافت جزئیات کاربر ناموفق بود.')}</div>`,
        footerHtml: `<button type="button" class="btn" id="usr-d-err-close">بستن</button>`,
        onMount: () => document.getElementById('usr-d-err-close')?.addEventListener('click', closeModal),
      });
    }
  };

  const loadTable = async () => {
    const tbody = document.getElementById('users-tbody');
    const pagEl = document.getElementById('users-pagination');
    if (!tbody || !pagEl) return;
    tbody.innerHTML = skeletonRowsHtml(7, 6);

    try {
      const data = await AdminApi.listUsers(state);
      const rows = data?.results || [];
      if (rows.length === 0) {
        tbody.innerHTML = `<tr><td colspan="7"><div class="state-box" style="border:none;background:transparent;"><h3>کاربری یافت نشد</h3><p>با فیلترهای فعلی نتیجه‌ای پیدا نشد.</p></div></td></tr>`;
        pagEl.innerHTML = '';
        return;
      }

      tbody.innerHTML = rows
        .map((u) => {
          const isSuper = u.role === 'super_admin';
          return `
            <tr>
              <td><div class="cell-primary">${escapeHtml(u.full_name || '—')}</div></td>
              <td>
                <div class="ltr" style="font-size:12.5px;">${escapeHtml(u.mobile)}</div>
                ${u.email ? `<div class="cell-secondary ltr">${escapeHtml(u.email)}</div>` : ''}
              </td>
              <td>${escapeHtml(roleLabelFa(u.role))}</td>
              <td>${escapeHtml(u.city || '—')}</td>
              <td><span class="status-text ${u.is_active ? 'ok' : 'err'}">${u.is_active ? 'فعال' : 'تعلیق‌شده'}</span></td>
              <td class="tabular-nums">${escapeHtml(toJalaliDate(u.created_at))}</td>
              <td>
                <div class="row-actions">
                  <button type="button" class="btn btn-sm js-usr-view" data-id="${escapeHtml(u.id)}">جزئیات</button>
                  ${
                    isSuper
                      ? '<span class="cell-secondary">محافظت‌شده</span>'
                      : `<button type="button" class="btn ${u.is_active ? 'btn-danger' : 'btn-success'} btn-sm js-usr-toggle" data-id="${escapeHtml(u.id)}" data-active="${u.is_active ? '1' : '0'}">${u.is_active ? 'تعلیق' : 'فعال‌سازی'}</button>`
                  }
                </div>
              </td>
            </tr>
          `;
        })
        .join('');

      const byId = new Map(rows.map((u) => [String(u.id), u]));
      tbody.querySelectorAll('.js-usr-view').forEach((btn) => btn.addEventListener('click', () => openUserDetail(btn.dataset.id)));
      tbody.querySelectorAll('.js-usr-toggle').forEach((btn) =>
        btn.addEventListener('click', async () => {
          const u = byId.get(btn.dataset.id);
          const nextActive = btn.dataset.active !== '1';
          const ok = await confirmAction({
            title: nextActive ? 'فعال‌سازی حساب کاربر' : 'تعلیق حساب کاربر',
            message: nextActive
              ? `آیا حساب «${u.full_name || u.mobile}» مجدداً فعال شود؟`
              : `با تعلیق «${u.full_name || u.mobile}»، تمام نشست‌های فعال او ابطال می‌شوند. ادامه می‌دهید؟`,
            confirmText: nextActive ? 'فعال‌سازی' : 'تعلیق حساب',
            danger: !nextActive,
          });
          if (!ok) return;
          try {
            await AdminApi.updateUserStatus(u.id, nextActive);
            showToast(nextActive ? 'حساب کاربر فعال شد.' : 'حساب کاربر تعلیق شد.', 'ok');
            loadTable();
          } catch (error) {
            showToast(error?.message || 'تغییر وضعیت کاربر ناموفق بود.', 'err');
          }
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
      tbody.innerHTML = `<tr><td colspan="7"><div class="state-box" style="border:none;background:transparent;"><h3>خطا در دریافت کاربران</h3><p>${escapeHtml(error?.message || '')}</p><button type="button" class="btn btn-primary" id="users-retry-btn">تلاش مجدد</button></div></td></tr>`;
      document.getElementById('users-retry-btn')?.addEventListener('click', loadTable);
    }
  };

  document.getElementById('usr-f-q')?.addEventListener('input', debounce((e) => { state.q = e.target.value.trim(); state.page = 1; loadTable(); }, 320));
  document.getElementById('usr-f-role')?.addEventListener('change', (e) => { state.role = e.target.value; state.page = 1; loadTable(); });
  document.getElementById('usr-f-active')?.addEventListener('change', (e) => { state.is_active = e.target.value; state.page = 1; loadTable(); });
  document.getElementById('users-refresh-btn')?.addEventListener('click', loadTable);

  await loadTable();
}
