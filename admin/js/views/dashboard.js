/**
 * SPORTLINK Super Admin — Executive Overview Dashboard
 * Displays real backend KPIs, 6 inline SVG charts, and 5 recent activity feeds.
 */

import { AdminApi } from '../api.js';
import { renderBarChart, renderDonutChart, renderLineChart } from '../charts.js';
import {
  escapeHtml,
  formatNumberFa,
  roleLabelFa,
  toJalaliDateTime,
} from '../utils.js';

function renderKpiSkeleton() {
  return `<div class="kpi-grid">${Array.from({ length: 10 })
    .map(() => `<div class="skeleton skel-kpi"></div>`)
    .join('')}</div>
    <div class="grid-2">${Array.from({ length: 4 })
      .map(() => `<div class="panel"><div class="skeleton skel-line" style="width:40%;"></div><div class="skeleton" style="height:190px;"></div></div>`)
      .join('')}</div>`;
}

function renderRecentList(items, renderItem, emptyText) {
  if (!Array.isArray(items) || items.length === 0) {
    return `<div class="state-box" style="padding:20px 14px;border-style:dashed;background:transparent;"><p style="margin:0;font-size:12.5px;">${escapeHtml(emptyText)}</p></div>`;
  }
  return `<div class="activity-list">${items.map(renderItem).join('')}</div>`;
}

export async function renderDashboardView(container, ctx = {}) {
  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1>داشبورد مدیریت کل</h1>
        <p>نمای لحظه‌ای وضعیت کاربران، باشگاه‌ها، درخواست‌ها و شاخص‌های کلیدی سامانه SPORTLINK</p>
      </div>
      <div class="page-head-actions">
        <button type="button" class="btn" id="dash-refresh-btn">تازه‌سازی داده‌ها</button>
        <button type="button" class="btn btn-primary" id="dash-open-apps-btn">بررسی درخواست‌ها</button>
      </div>
    </div>
    <div id="dash-content">${renderKpiSkeleton()}</div>
  `;

  document.getElementById('dash-open-apps-btn')?.addEventListener('click', () => {
    ctx.navigate?.('applications');
  });

  const load = async () => {
    const contentEl = document.getElementById('dash-content');
    if (!contentEl) return;
    contentEl.innerHTML = renderKpiSkeleton();

    try {
      const data = await AdminApi.overview();
      const c = data?.counts || {};
      const ch = data?.charts || {};
      const r = data?.recent || {};

      const pendingTotal =
        Number(c.clubs_pending || 0) +
        Number(c.management_requests_pending || 0) +
        Number(c.change_requests_pending || 0) +
        Number(c.reports_open || 0) +
        Number(c.contact_messages_open || 0);
      ctx.setPendingCount?.(pendingTotal);

      const kpis = [
        { label: 'کل کاربران', value: c.users_total, meta: `${formatNumberFa(c.users_active)} حساب فعال`, gold: false },
        { label: 'مدیران فعال باشگاه', value: c.managers_active, meta: 'دارای باشگاه تأییدشده', gold: false },
        { label: 'کل باشگاه‌ها', value: c.clubs_total, meta: `${formatNumberFa(c.clubs_archived)} بایگانی‌شده`, gold: false },
        { label: 'باشگاه‌های منتشرشده', value: c.clubs_published, meta: 'قابل مشاهده برای عموم', gold: true },
        { label: 'در انتظار بررسی', value: c.clubs_pending, meta: `${formatNumberFa(c.clubs_rejected)} ردشده`, gold: Number(c.clubs_pending || 0) > 0 },
        { label: 'درخواست مدیریت', value: c.management_requests_pending, meta: 'در انتظار تعیین تکلیف', gold: false },
        { label: 'درخواست تغییر اطلاعات', value: c.change_requests_pending, meta: 'ارسال‌شده از سوی مدیران', gold: false },
        { label: 'گزارش‌های باز', value: c.reports_open, meta: `${formatNumberFa(c.contact_messages_open)} پیام تماس باز`, gold: false },
        { label: 'مجموع بازدید باشگاه‌ها', value: c.total_views, meta: `${formatNumberFa(c.total_search_impressions)} نمایش در جست‌وجو`, gold: false },
        { label: 'کلیک روی شماره تماس', value: c.total_phone_clicks, meta: `${formatNumberFa(c.sports_count)} رشته · ${formatNumberFa(c.neighborhoods_count)} محله`, gold: false },
      ];

      const activityViewsSeries = (ch.platform_activity_trend || []).map((row) => ({
        date: row.date,
        count: Number(row.views || 0),
      }));

      contentEl.innerHTML = `
        <div class="kpi-grid">
          ${kpis
            .map(
              (k) => `
              <div class="kpi-card">
                <span class="kpi-label">${escapeHtml(k.label)}</span>
                <strong class="kpi-value ${k.gold ? 'is-gold' : ''}">${escapeHtml(formatNumberFa(k.value))}</strong>
                <span class="kpi-meta">${escapeHtml(k.meta)}</span>
              </div>`
            )
            .join('')}
        </div>

        <div class="grid-2">
          <section class="panel">
            <div class="panel-header">
              <div>
                <h2 class="panel-title">روند ثبت‌نام کاربران (۳۰ روز اخیر)</h2>
                <p class="panel-subtitle">بر اساس تاریخ ثبت‌نام واقعی در پایگاه داده</p>
              </div>
            </div>
            <div class="chart-box">
              ${renderLineChart(ch.user_registration_trend, { valueKey: 'count', labelKey: 'date', color: '#C6A66B' })}
            </div>
          </section>

          <section class="panel">
            <div class="panel-header">
              <div>
                <h2 class="panel-title">روند ثبت باشگاه‌ها (۶ ماه اخیر)</h2>
                <p class="panel-subtitle">تعداد باشگاه‌های ثبت‌شده به تفکیک ماه</p>
              </div>
            </div>
            <div class="chart-box">
              ${renderLineChart(ch.club_registration_trend, { valueKey: 'count', labelKey: 'date', color: '#60A5FA' })}
            </div>
          </section>
        </div>

        <div class="grid-2">
          <section class="panel">
            <div class="panel-header">
              <div>
                <h2 class="panel-title">توزیع وضعیت باشگاه‌ها</h2>
                <p class="panel-subtitle">تفکیک باشگاه‌های منتشرشده، در انتظار، ردشده و بایگانی</p>
              </div>
            </div>
            <div class="chart-box">
              ${renderDonutChart(ch.club_status_distribution)}
            </div>
          </section>

          <section class="panel">
            <div class="panel-header">
              <div>
                <h2 class="panel-title">روند بازدید روزانه پلتفرم (۳۰ روز اخیر)</h2>
                <p class="panel-subtitle">مجموع بازدید ثبت‌شده در جدول آمار روزانه باشگاه‌ها</p>
              </div>
            </div>
            <div class="chart-box">
              ${renderLineChart(activityViewsSeries, { valueKey: 'count', labelKey: 'date', color: '#4ADE80' })}
            </div>
          </section>
        </div>

        <div class="grid-2">
          <section class="panel">
            <div class="panel-header">
              <div>
                <h2 class="panel-title">پرتعدادترین رشته‌های ورزشی</h2>
                <p class="panel-subtitle">۱۰ رشته برتر بر اساس تعداد باشگاه فعال</p>
              </div>
            </div>
            <div class="chart-box" style="align-items:flex-start;">
              ${renderBarChart(ch.clubs_by_sport, { valueKey: 'count', labelKey: 'label', color: '#C6A66B' })}
            </div>
          </section>

          <section class="panel">
            <div class="panel-header">
              <div>
                <h2 class="panel-title">پراکندگی باشگاه‌ها در محله‌ها</h2>
                <p class="panel-subtitle">۱۰ محله برتر از نظر تعداد مجموعه ورزشی</p>
              </div>
            </div>
            <div class="chart-box" style="align-items:flex-start;">
              ${renderBarChart(ch.clubs_by_neighborhood, { valueKey: 'count', labelKey: 'label', color: '#60A5FA' })}
            </div>
          </section>
        </div>

        <div class="grid-3">
          <section class="panel">
            <div class="panel-header">
              <h2 class="panel-title">باشگاه‌های در انتظار تأیید</h2>
              <button type="button" class="btn btn-ghost btn-sm" id="dash-go-pending">مشاهده همه</button>
            </div>
            ${renderRecentList(
              r.pending_clubs,
              (item) => `
                <div class="activity-row">
                  <div class="activity-main">
                    <strong>${escapeHtml(item.name)}</strong>
                    <div class="activity-meta">${escapeHtml(item.type_name || '—')} <span class="meta-sep">·</span> ${escapeHtml(item.neighborhood || '—')}</div>
                  </div>
                  <span class="activity-time">${escapeHtml(toJalaliDateTime(item.created_at))}</span>
                </div>`,
              'هیچ باشگاه جدیدی در انتظار بررسی نیست.'
            )}
          </section>

          <section class="panel">
            <div class="panel-header">
              <h2 class="panel-title">آخرین باشگاه‌های تأییدشده</h2>
              <button type="button" class="btn btn-ghost btn-sm" id="dash-go-clubs">مدیریت</button>
            </div>
            ${renderRecentList(
              r.approved_clubs,
              (item) => `
                <div class="activity-row">
                  <div class="activity-main">
                    <strong>${escapeHtml(item.name)}</strong>
                    <div class="activity-meta">${escapeHtml(item.neighborhood || '—')}</div>
                  </div>
                  <span class="activity-time">${escapeHtml(toJalaliDateTime(item.published_at))}</span>
                </div>`,
              'هنوز باشگاهی منتشر نشده است.'
            )}
          </section>

          <section class="panel">
            <div class="panel-header">
              <h2 class="panel-title">آخرین باشگاه‌های ردشده</h2>
            </div>
            ${renderRecentList(
              r.rejected_clubs,
              (item) => `
                <div class="activity-row">
                  <div class="activity-main">
                    <strong>${escapeHtml(item.name)}</strong>
                    <div class="activity-meta">${escapeHtml(item.rejection_reason || 'دلیل ثبت نشده')}</div>
                  </div>
                  <span class="activity-time">${escapeHtml(toJalaliDateTime(item.updated_at))}</span>
                </div>`,
              'باشگاه ردشده‌ای ثبت نشده است.'
            )}
          </section>
        </div>

        <div class="grid-2">
          <section class="panel">
            <div class="panel-header">
              <h2 class="panel-title">کاربران تازه‌وارد</h2>
              <button type="button" class="btn btn-ghost btn-sm" id="dash-go-users">مدیریت کاربران</button>
            </div>
            ${renderRecentList(
              r.users,
              (u) => `
                <div class="activity-row">
                  <div class="activity-main">
                    <strong>${escapeHtml(u.full_name || 'کاربر')}</strong>
                    <div class="activity-meta"><span class="ltr">${escapeHtml(u.mobile)}</span> <span class="meta-sep">·</span> ${escapeHtml(u.role_label || roleLabelFa(u.role))}</div>
                  </div>
                  <span class="activity-time">${escapeHtml(toJalaliDateTime(u.created_at))}</span>
                </div>`,
              'کاربری ثبت نشده است.'
            )}
          </section>

          <section class="panel">
            <div class="panel-header">
              <h2 class="panel-title">آخرین اقدامات مدیریتی</h2>
              <button type="button" class="btn btn-ghost btn-sm" id="dash-go-logs">تاریخچه کامل</button>
            </div>
            ${renderRecentList(
              r.admin_actions,
              (act) => `
                <div class="activity-row">
                  <div class="activity-main">
                    <strong>${escapeHtml(act.actor_name || 'مدیر')}</strong>
                    <div class="activity-meta">${escapeHtml(act.action)}</div>
                  </div>
                  <span class="activity-time">${escapeHtml(toJalaliDateTime(act.created_at))}</span>
                </div>`,
              'هنوز رویداد مدیریتی ثبت نشده است.'
            )}
          </section>
        </div>
      `;

      document.getElementById('dash-go-pending')?.addEventListener('click', () => ctx.navigate?.('applications'));
      document.getElementById('dash-go-clubs')?.addEventListener('click', () => ctx.navigate?.('clubs'));
      document.getElementById('dash-go-users')?.addEventListener('click', () => ctx.navigate?.('users'));
      document.getElementById('dash-go-logs')?.addEventListener('click', () => ctx.navigate?.('logs'));
    } catch (error) {
      contentEl.innerHTML = `
        <div class="state-box">
          <h3>خطا در بارگذاری اطلاعات داشبورد</h3>
          <p>${escapeHtml(error?.message || 'پاسخ معتبری از سرور دریافت نشد.')}</p>
          <button type="button" class="btn btn-primary" id="dash-retry-btn">تلاش مجدد</button>
        </div>
      `;
      document.getElementById('dash-retry-btn')?.addEventListener('click', load);
    }
  };

  document.getElementById('dash-refresh-btn')?.addEventListener('click', load);
  await load();
}
