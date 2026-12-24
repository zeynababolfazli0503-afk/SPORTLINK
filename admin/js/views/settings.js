/**
 * SPORTLINK Super Admin — Settings, Official Announcements & Sub-Admin RBAC View
 */

import { AdminApi } from '../api.js';
import {
  closeModal,
  escapeHtml,
  openModal,
  safeUrl,
  showToast,
  toJalaliDateTime,
} from '../utils.js';

const PERMISSION_LABELS = [
  ['users', 'مدیریت کاربران'],
  ['clubs', 'مدیریت باشگاه‌ها'],
  ['sports', 'کاتالوگ ورزش‌ها'],
  ['changes', 'درخواست‌های تغییر اطلاعات'],
  ['reports', 'رسیدگی به گزارش‌ها و تماس'],
  ['announcements', 'اطلاعیه‌های همگانی'],
  ['analytics', 'آمار و گزارش‌ها'],
  ['settings', 'تنظیمات سامانه'],
  ['activity_log', 'تاریخچه فعالیت‌ها'],
];

export async function renderSettingsView(container) {
  let activeTab = 'platform';

  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1>تنظیمات سامانه</h1>
        <p>پیکربندی تنظیمات عمومی پلتفرم، ارسال اطلاعیه‌های رسمی و مدیریت دسترسی مدیران فرعی</p>
      </div>
    </div>

    <div class="tabs" role="tablist">
      <button type="button" class="tab-btn is-active" role="tab" data-tab="platform">تنظیمات عمومی</button>
      <button type="button" class="tab-btn" role="tab" data-tab="announcements">اطلاعیه‌های همگانی</button>
      <button type="button" class="tab-btn" role="tab" data-tab="subadmins">دسترسی مدیران فرعی</button>
    </div>

    <div id="set-host"></div>
  `;

  const loadPlatformTab = async (host) => {
    host.innerHTML = `<div class="panel"><div class="skeleton skel-line"></div><div class="skeleton" style="height:120px;"></div></div>`;
    try {
      const res = await AdminApi.getSettings();
      const s = res?.settings || res || {};
      host.innerHTML = `
        <section class="panel" style="max-width:740px;">
          <div class="panel-header">
            <div>
              <h2 class="panel-title">تنظیمات عمومی پلتفرم</h2>
              <p class="panel-subtitle">${s.updated_at ? `آخرین ویرایش: ${escapeHtml(toJalaliDateTime(s.updated_at))}` : 'در انتظار ذخیره اولین پیکربندی'}</p>
            </div>
          </div>
          <div id="set-err" class="alert err hidden"></div>
          <form id="set-form" novalidate>
            <div class="form-field" style="margin-bottom:16px;">
              <label class="form-label" for="set-notice">پیام اطلاع‌رسانی بالای سایت (حداکثر ۵۰۰ کاراکتر)</label>
              <textarea id="set-notice" class="textarea" maxlength="500" placeholder="پیام اختیاری برای نمایش به کاربران...">${escapeHtml(s.site_notice || '')}</textarea>
            </div>
            <div class="form-field" style="margin-bottom:16px;max-width:260px;">
              <label class="form-label" for="set-timeout">مدت انقضای نشست (دقیقه: ۵ تا ۱۴۴۰)</label>
              <input id="set-timeout" type="number" min="5" max="1440" class="input ltr" value="${escapeHtml(s.session_timeout_minutes ?? 30)}" />
            </div>
            <div style="display:flex;flex-direction:column;gap:12px;margin-bottom:20px;">
              <label class="checkbox-row">
                <input type="checkbox" id="set-allow-reg" ${s.allow_club_registration !== false ? 'checked' : ''} />
                <span>اجازه ثبت درخواست باشگاه جدید توسط کاربران</span>
              </label>
              <label class="checkbox-row">
                <input type="checkbox" id="set-sound" ${s.notification_sound_enabled ? 'checked' : ''} />
                <span>فعال‌سازی صدای اعلان‌های سامانه</span>
              </label>
            </div>
            <button type="submit" class="btn btn-primary" id="set-save-btn">ذخیره تنظیمات</button>
          </form>
        </section>
      `;

      document.getElementById('set-form')?.addEventListener('submit', async (e) => {
        e.preventDefault();
        const errEl = document.getElementById('set-err');
        const btn = document.getElementById('set-save-btn');
        errEl.classList.add('hidden');
        btn.disabled = true;
        try {
          await AdminApi.updateSettings({
            site_notice: document.getElementById('set-notice')?.value?.trim() || '',
            session_timeout_minutes: Number(document.getElementById('set-timeout')?.value || 30),
            allow_club_registration: Boolean(document.getElementById('set-allow-reg')?.checked),
            notification_sound_enabled: Boolean(document.getElementById('set-sound')?.checked),
          });
          showToast('تنظیمات سامانه ذخیره شد.', 'ok');
          loadPlatformTab(host);
        } catch (error) {
          errEl.textContent = error?.message || 'ذخیره تنظیمات ناموفق بود.';
          errEl.classList.remove('hidden');
        } finally {
          btn.disabled = false;
        }
      });
    } catch (error) {
      host.innerHTML = `<div class="state-box"><h3>خطا در دریافت تنظیمات</h3><p>${escapeHtml(error?.message || '')}</p><button type="button" class="btn btn-primary" id="set-retry">تلاش مجدد</button></div>`;
      document.getElementById('set-retry')?.addEventListener('click', () => loadPlatformTab(host));
    }
  };

  const loadAnnouncementsTab = async (host) => {
    host.innerHTML = `<div class="panel"><div class="skeleton skel-line"></div><div class="skeleton" style="height:120px;"></div></div>`;
    try {
      const res = await AdminApi.listAnnouncements();
      const items = res?.results || [];
      host.innerHTML = `
        <div class="grid-2">
          <section class="panel">
            <div class="panel-header"><h2 class="panel-title">ارسال اطلاعیه همگانی جدید</h2></div>
            <div id="ann-err" class="alert err hidden"></div>
            <form id="ann-form" novalidate>
              <div class="form-field" style="margin-bottom:14px;">
                <label class="form-label" for="ann-title">عنوان اطلاعیه *</label>
                <input id="ann-title" class="input" required maxlength="200" />
              </div>
              <div class="form-field" style="margin-bottom:14px;">
                <label class="form-label" for="ann-msg">متن پیام *</label>
                <textarea id="ann-msg" class="textarea" required maxlength="2000"></textarea>
              </div>
              <div class="form-field" style="margin-bottom:18px;">
                <label class="form-label" for="ann-link">لینک مقصد (داخلی یا https)</label>
                <input id="ann-link" class="input ltr" placeholder="/pages/notifications.html" />
              </div>
              <button type="submit" class="btn btn-primary" id="ann-submit">ارسال اطلاعیه</button>
            </form>
          </section>

          <section class="panel">
            <div class="panel-header"><h2 class="panel-title">اطلاعیه‌های ارسال‌شده</h2></div>
            ${
              items.length === 0
                ? `<div class="state-box" style="border-style:dashed;background:transparent;"><p style="margin:0;">هنوز اطلاعیه همگانی ثبت نشده است.</p></div>`
                : `<div class="activity-list">
                    ${items
                      .map((a) => {
                        const href = safeUrl(a.target_link, '');
                        return `<div class="activity-row">
                          <div class="activity-main">
                            <strong>${escapeHtml(a.title)}</strong>
                            <div class="activity-meta">${escapeHtml(a.message)}</div>
                            <div class="activity-meta" style="margin-top:4px;">ارسال توسط ${escapeHtml(a.created_by_name || 'سامانه')}${href ? ` · <a href="${escapeHtml(href)}" style="color:var(--gold);">مشاهده لینک</a>` : ''}</div>
                          </div>
                          <span class="activity-time">${escapeHtml(toJalaliDateTime(a.created_at))}</span>
                        </div>`;
                      })
                      .join('')}
                  </div>`
            }
          </section>
        </div>
      `;

      document.getElementById('ann-form')?.addEventListener('submit', async (e) => {
        e.preventDefault();
        const errEl = document.getElementById('ann-err');
        const btn = document.getElementById('ann-submit');
        errEl.classList.add('hidden');
        btn.disabled = true;
        try {
          await AdminApi.createAnnouncement({
            title: document.getElementById('ann-title')?.value?.trim(),
            message: document.getElementById('ann-msg')?.value?.trim(),
            target_link: document.getElementById('ann-link')?.value?.trim() || '/pages/notifications.html',
          });
          showToast('اطلاعیه همگانی با موفقیت ارسال شد.', 'ok');
          loadAnnouncementsTab(host);
        } catch (error) {
          errEl.textContent = error?.message || 'ارسال اطلاعیه ناموفق بود.';
          errEl.classList.remove('hidden');
        } finally {
          btn.disabled = false;
        }
      });
    } catch (error) {
      host.innerHTML = `<div class="state-box"><h3>خطا در دریافت اطلاعیه‌ها</h3><p>${escapeHtml(error?.message || '')}</p><button type="button" class="btn btn-primary" id="ann-retry">تلاش مجدد</button></div>`;
      document.getElementById('ann-retry')?.addEventListener('click', () => loadAnnouncementsTab(host));
    }
  };

  const loadSubAdminsTab = async (host) => {
    host.innerHTML = `<div class="panel"><div class="skeleton skel-line"></div><div class="skeleton" style="height:120px;"></div></div>`;
    try {
      const res = await AdminApi.listSubAdmins();
      const admins = res?.results || [];
      if (admins.length === 0) {
        host.innerHTML = `<div class="state-box"><h3>مدیر فرعی ثبت نشده است</h3><p>در حال حاضر حساب کاربری با نقش «مدیر فرعی» وجود ندارد.</p></div>`;
        return;
      }
      host.innerHTML = `<div class="table-wrap"><table class="data-table">
        <thead><tr><th>مدیر فرعی</th><th>موبایل / ایمیل</th><th>وضعیت</th><th>تعداد مجوزها</th><th>عملیات</th></tr></thead>
        <tbody>
          ${admins
            .map(
              (a) => `<tr>
                <td><div class="cell-primary">${escapeHtml(a.full_name || '—')}</div></td>
                <td><div class="ltr">${escapeHtml(a.mobile)}</div>${a.email ? `<div class="cell-secondary ltr">${escapeHtml(a.email)}</div>` : ''}</td>
                <td><span class="status-text ${a.is_active ? 'ok' : 'err'}">${a.is_active ? 'فعال' : 'غیرفعال'}</span></td>
                <td>${escapeHtml((a.permissions || []).length)} مجوز</td>
                <td><button type="button" class="btn btn-sm js-sa-perms" data-id="${escapeHtml(a.id)}">مدیریت مجوزها</button></td>
              </tr>`
            )
            .join('')}
        </tbody></table></div>`;

      const byId = new Map(admins.map((a) => [String(a.id), a]));
      host.querySelectorAll('.js-sa-perms').forEach((btn) =>
        btn.addEventListener('click', () => {
          const sa = byId.get(btn.dataset.id);
          const current = new Set(sa.permissions || []);
          openModal({
            title: `مدیریت دسترسی‌ها: ${sa.full_name || sa.mobile}`,
            size: 'md',
            bodyHtml: `
              <div id="sa-err" class="alert err hidden"></div>
              <div class="checkbox-grid" style="max-height:none;">
                ${PERMISSION_LABELS.map(
                  ([key, label]) => `<label class="checkbox-row">
                    <input type="checkbox" name="sa-perm" value="${escapeHtml(key)}" ${current.has(key) ? 'checked' : ''} />
                    <span>${escapeHtml(label)}</span>
                  </label>`
                ).join('')}
              </div>
            `,
            footerHtml: `
              <button type="button" class="btn" id="sa-cancel">انصراف</button>
              <button type="button" class="btn btn-primary" id="sa-save">ذخیره مجوزها</button>
            `,
            onMount: () => {
              document.getElementById('sa-cancel')?.addEventListener('click', closeModal);
              document.getElementById('sa-save')?.addEventListener('click', async () => {
                const errEl = document.getElementById('sa-err');
                errEl.classList.add('hidden');
                const perms = Array.from(document.querySelectorAll('input[name="sa-perm"]:checked')).map((el) => el.value);
                const saveBtn = document.getElementById('sa-save');
                saveBtn.disabled = true;
                try {
                  await AdminApi.updateSubAdminPermissions(sa.id, perms);
                  closeModal();
                  showToast('دسترسی‌های مدیر فرعی ذخیره شد.', 'ok');
                  loadSubAdminsTab(host);
                } catch (error) {
                  errEl.textContent = error?.message || 'ذخیره مجوزها ناموفق بود.';
                  errEl.classList.remove('hidden');
                } finally {
                  saveBtn.disabled = false;
                }
              });
            },
          });
        })
      );
    } catch (error) {
      host.innerHTML = `<div class="state-box"><h3>خطا در دریافت مدیران فرعی</h3><p>${escapeHtml(error?.message || '')}</p><button type="button" class="btn btn-primary" id="sa-retry">تلاش مجدد</button></div>`;
      document.getElementById('sa-retry')?.addEventListener('click', () => loadSubAdminsTab(host));
    }
  };

  const renderTab = () => {
    const host = document.getElementById('set-host');
    if (!host) return;
    if (activeTab === 'platform') loadPlatformTab(host);
    else if (activeTab === 'announcements') loadAnnouncementsTab(host);
    else loadSubAdminsTab(host);
  };

  container.querySelectorAll('.tab-btn').forEach((btn) =>
    btn.addEventListener('click', () => {
      activeTab = btn.dataset.tab;
      container.querySelectorAll('.tab-btn').forEach((b) => b.classList.toggle('is-active', b === btn));
      renderTab();
    })
  );

  renderTab();
}
