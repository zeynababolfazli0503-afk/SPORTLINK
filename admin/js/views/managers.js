/**
 * SPORTLINK Super Admin — Club Managers View
 * Lists managers and their assigned club, supports direct assign & revoke.
 */

import { AdminApi } from '../api.js';
import {
  closeModal,
  confirmAction,
  debounce,
  escapeHtml,
  openModal,
  renderPaginationHtml,
  showToast,
  skeletonRowsHtml,
  toJalaliDate,
} from '../utils.js';

export async function renderManagersView(container, ctx = {}) {
  const state = { q: '', is_active: '', page: 1, page_size: 20 };

  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1>مدیریت مدیران باشگاه</h1>
        <p>مشاهده ارتباط مدیران با باشگاه‌ها، انتساب مستقیم مدیر جدید و لغو دسترسی مدیریت</p>
      </div>
      <div class="page-head-actions">
        <button type="button" class="btn" id="mgr-open-apps-btn">درخواست‌های مدیریت</button>
        <button type="button" class="btn btn-primary" id="mgr-assign-btn">انتساب مدیر به باشگاه</button>
      </div>
    </div>

    <div class="toolbar">
      <input type="search" id="mgr-f-q" class="input search-input" placeholder="جست‌وجو بر اساس نام مدیر، موبایل یا نام باشگاه..." />
      <select id="mgr-f-active" class="select">
        <option value="">همه وضعیت‌ها</option>
        <option value="true">فعال</option>
        <option value="false">غیرفعال</option>
      </select>
      <button type="button" class="btn btn-ghost btn-sm" id="mgr-refresh-btn">تازه‌سازی</button>
    </div>

    <div class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th>مدیر باشگاه</th>
            <th>اطلاعات تماس</th>
            <th>باشگاه تحت مدیریت</th>
            <th>وضعیت حساب</th>
            <th>تاریخ عضویت</th>
            <th>عملیات</th>
          </tr>
        </thead>
        <tbody id="mgr-tbody">${skeletonRowsHtml(6, 5)}</tbody>
      </table>
    </div>
    <div id="mgr-pagination"></div>
  `;

  document.getElementById('mgr-open-apps-btn')?.addEventListener('click', () => ctx.navigate?.('applications'));

  const openAssignModal = async () => {
    openModal({
      title: 'انتساب مدیر به باشگاه',
      size: 'md',
      bodyHtml: `<div class="skeleton skel-line"></div><div class="skeleton skel-line"></div>`,
    });
    try {
      const [usersRes, clubsRes] = await Promise.all([
        AdminApi.listUsers({ is_active: 'true', page: 1, page_size: 100 }),
        AdminApi.listClubs({ page: 1, page_size: 100 }),
      ]);
      const users = (usersRes?.results || []).filter((u) => u.role === 'user' || u.role === 'manager');
      const clubs = clubsRes?.results || [];

      openModal({
        title: 'انتساب مدیر به باشگاه',
        size: 'md',
        bodyHtml: `
          <div id="assign-err" class="alert err hidden"></div>
          <p class="cell-secondary" style="margin-top:0;margin-bottom:14px;">هر مدیر در هر لحظه می‌تواند مدیریت یک باشگاه را بر عهده داشته باشد.</p>
          <div class="form-field" style="margin-bottom:14px;">
            <label class="form-label" for="assign-user">انتخاب کاربر فعال *</label>
            <select id="assign-user" class="select">
              <option value="">انتخاب کنید...</option>
              ${users.map((u) => `<option value="${escapeHtml(u.id)}">${escapeHtml(`${u.full_name || 'کاربر'} (${u.mobile})`)}</option>`).join('')}
            </select>
          </div>
          <div class="form-field">
            <label class="form-label" for="assign-club">انتخاب باشگاه *</label>
            <select id="assign-club" class="select">
              <option value="">انتخاب کنید...</option>
              ${clubs.map((c) => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.name)}${c.manager_name ? ` — مدیر فعلی: ${escapeHtml(c.manager_name)}` : ' — بدون مدیر'}</option>`).join('')}
            </select>
          </div>
        `,
        footerHtml: `
          <button type="button" class="btn" id="assign-cancel">انصراف</button>
          <button type="button" class="btn btn-primary" id="assign-submit">تأیید انتساب</button>
        `,
        onMount: () => {
          document.getElementById('assign-cancel')?.addEventListener('click', closeModal);
          document.getElementById('assign-submit')?.addEventListener('click', async () => {
            const errEl = document.getElementById('assign-err');
            const uid = document.getElementById('assign-user')?.value;
            const cid = document.getElementById('assign-club')?.value;
            errEl.classList.add('hidden');
            if (!uid || !cid) {
              errEl.textContent = 'لطفاً کاربر و باشگاه موردنظر را انتخاب کنید.';
              errEl.classList.remove('hidden');
              return;
            }
            const btn = document.getElementById('assign-submit');
            btn.disabled = true;
            try {
              await AdminApi.assignManager(uid, cid);
              closeModal();
              showToast('مدیریت باشگاه با موفقیت واگذار شد.', 'ok');
              loadTable();
            } catch (error) {
              errEl.textContent = error?.message || 'انتساب مدیر ناموفق بود.';
              errEl.classList.remove('hidden');
            } finally {
              btn.disabled = false;
            }
          });
        },
      });
    } catch (error) {
      openModal({
        title: 'خطا',
        size: 'sm',
        bodyHtml: `<div class="alert err">${escapeHtml(error?.message || 'دریافت فهرست کاربران یا باشگاه‌ها ناموفق بود.')}</div>`,
        footerHtml: `<button type="button" class="btn" id="assign-err-close">بستن</button>`,
        onMount: () => document.getElementById('assign-err-close')?.addEventListener('click', closeModal),
      });
    }
  };

  const loadTable = async () => {
    const tbody = document.getElementById('mgr-tbody');
    const pagEl = document.getElementById('mgr-pagination');
    if (!tbody || !pagEl) return;
    tbody.innerHTML = skeletonRowsHtml(6, 5);

    try {
      const data = await AdminApi.listManagers(state);
      const rows = data?.results || [];
      if (rows.length === 0) {
        tbody.innerHTML = `<tr><td colspan="6"><div class="state-box" style="border:none;background:transparent;"><h3>مدیری ثبت نشده است</h3><p>با کلیک بر روی دکمه «انتساب مدیر به باشگاه» می‌توانید اولین مدیر را متصل کنید.</p></div></td></tr>`;
        pagEl.innerHTML = '';
        return;
      }

      tbody.innerHTML = rows
        .map(
          (m) => `
          <tr>
            <td><div class="cell-primary">${escapeHtml(m.full_name || '—')}</div><div class="cell-secondary">${escapeHtml(m.role_label)}</div></td>
            <td>
              <div class="ltr" style="font-size:12.5px;">${escapeHtml(m.mobile)}</div>
              ${m.email ? `<div class="cell-secondary ltr">${escapeHtml(m.email)}</div>` : ''}
            </td>
            <td>
              ${
                m.club
                  ? `<div class="cell-primary">${escapeHtml(m.club.name)}</div><div class="cell-secondary">${escapeHtml(m.club.neighborhood || '—')} <span class="meta-sep">·</span> ${escapeHtml(m.club.status_label)}</div>`
                  : `<span class="cell-secondary">بدون باشگاه متصل</span>`
              }
            </td>
            <td><span class="status-text ${m.is_active ? 'ok' : 'err'}">${m.is_active ? 'فعال' : 'غیرفعال'}</span></td>
            <td class="tabular-nums">${escapeHtml(toJalaliDate(m.created_at))}</td>
            <td>
              ${
                m.club
                  ? `<button type="button" class="btn btn-danger btn-sm js-mgr-revoke" data-uid="${escapeHtml(m.id)}" data-cid="${escapeHtml(m.club.id)}" data-name="${escapeHtml(m.full_name)}" data-club="${escapeHtml(m.club.name)}">لغو مدیریت</button>`
                  : `<span class="cell-secondary">—</span>`
              }
            </td>
          </tr>`
        )
        .join('');

      tbody.querySelectorAll('.js-mgr-revoke').forEach((btn) =>
        btn.addEventListener('click', async () => {
          const ok = await confirmAction({
            title: 'لغو دسترسی مدیریت باشگاه',
            message: `دسترسی مدیریت «${btn.dataset.name}» بر باشگاه «${btn.dataset.club}» لغو شود؟`,
            confirmText: 'لغو مدیریت',
            danger: true,
          });
          if (!ok) return;
          try {
            await AdminApi.revokeManager(btn.dataset.uid, btn.dataset.cid);
            showToast('دسترسی مدیریت باشگاه لغو شد.', 'ok');
            loadTable();
          } catch (error) {
            showToast(error?.message || 'لغو مدیریت ناموفق بود.', 'err');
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
      tbody.innerHTML = `<tr><td colspan="6"><div class="state-box" style="border:none;background:transparent;"><h3>خطا در دریافت فهرست مدیران</h3><p>${escapeHtml(error?.message || '')}</p><button type="button" class="btn btn-primary" id="mgr-retry-btn">تلاش مجدد</button></div></td></tr>`;
      document.getElementById('mgr-retry-btn')?.addEventListener('click', loadTable);
    }
  };

  document.getElementById('mgr-f-q')?.addEventListener('input', debounce((e) => { state.q = e.target.value.trim(); state.page = 1; loadTable(); }, 320));
  document.getElementById('mgr-f-active')?.addEventListener('change', (e) => { state.is_active = e.target.value; state.page = 1; loadTable(); });
  document.getElementById('mgr-refresh-btn')?.addEventListener('click', loadTable);
  document.getElementById('mgr-assign-btn')?.addEventListener('click', openAssignModal);

  await loadTable();
}
