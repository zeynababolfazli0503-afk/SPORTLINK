/**
 * SPORTLINK Super Admin — Reports & Analytics View
 * Real backend totals, charts, sortable club performance table, and safe UTF-8 CSV export.
 */

import { AdminApi } from '../api.js';
import { renderBarChart, renderLineChart } from '../charts.js';
import {
  clubStatusMeta,
  downloadCsv,
  escapeHtml,
  formatNumberFa,
  showToast,
} from '../utils.js';

export async function renderAnalyticsView(container) {
  let rows = [];
  let sortKey = 'views_count';
  let sortDir = 'desc';

  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1>گزارش‌ها و آمار عملکرد</h1>
        <p>تحلیل واقعی بازدید، نمایش در جست‌وجو و تماس‌های ثبت‌شده برای تمام باشگاه‌ها</p>
      </div>
      <div class="page-head-actions">
        <button type="button" class="btn" id="an-refresh-btn">تازه‌سازی</button>
        <button type="button" class="btn btn-primary" id="an-export-btn" disabled>خروجی CSV</button>
      </div>
    </div>
    <div id="an-host">
      <div class="kpi-grid">${Array.from({ length: 4 }).map(() => `<div class="skeleton skel-kpi"></div>`).join('')}</div>
      <div class="panel"><div class="skeleton" style="height:220px;"></div></div>
    </div>
  `;

  const sortedRows = () => {
    const copy = [...rows];
    copy.sort((a, b) => {
      if (sortKey === 'name') {
        const cmp = String(a.name).localeCompare(String(b.name), 'fa');
        return sortDir === 'asc' ? cmp : -cmp;
      }
      const diff = Number(a[sortKey] || 0) - Number(b[sortKey] || 0);
      return sortDir === 'asc' ? diff : -diff;
    });
    return copy;
  };

  const renderTable = () => {
    const tbody = document.getElementById('an-tbody');
    if (!tbody) return;
    const ordered = sortedRows();
    if (ordered.length === 0) {
      tbody.innerHTML = `<tr><td colspan="7"><div class="state-box" style="border:none;background:transparent;"><h3>آماری برای نمایش ثبت نشده است</h3></div></td></tr>`;
      return;
    }
    tbody.innerHTML = ordered
      .map((c) => {
        const st = clubStatusMeta(c.status);
        const ctr = c.search_impressions > 0 ? ((c.phone_clicks / c.search_impressions) * 100).toFixed(1) : '0.0';
        return `<tr>
          <td><div class="cell-primary">${escapeHtml(c.name)}</div></td>
          <td>${escapeHtml(c.type || '—')} <span class="meta-sep">·</span> ${escapeHtml(c.neighborhood || '—')}</td>
          <td><span class="status-text ${st.cls}">${escapeHtml(st.label)}</span></td>
          <td class="num">${escapeHtml(formatNumberFa(c.views_count))}</td>
          <td class="num">${escapeHtml(formatNumberFa(c.search_impressions))}</td>
          <td class="num">${escapeHtml(formatNumberFa(c.phone_clicks))}</td>
          <td class="num ltr">${escapeHtml(ctr)}%</td>
        </tr>`;
      })
      .join('');
  };

  const load = async () => {
    const host = document.getElementById('an-host');
    const expBtn = document.getElementById('an-export-btn');
    if (!host) return;
    if (expBtn) expBtn.disabled = true;

    try {
      const [analyticsRes, overviewRes] = await Promise.all([
        AdminApi.analytics(),
        AdminApi.overview().catch(() => null),
      ]);
      const totals = analyticsRes?.totals || {};
      rows = analyticsRes?.results || [];
      const activity = overviewRes?.charts?.platform_activity_trend || [];
      const topByViews = [...rows].sort((a, b) => Number(b.views_count || 0) - Number(a.views_count || 0)).slice(0, 8).map((c) => ({
        label: c.name,
        count: Number(c.views_count || 0),
      }));

      host.innerHTML = `
        <div class="kpi-grid" style="grid-template-columns:repeat(4,minmax(0,1fr));">
          <div class="kpi-card"><span class="kpi-label">تعداد کل باشگاه‌ها</span><strong class="kpi-value">${escapeHtml(formatNumberFa(totals.clubs_count))}</strong></div>
          <div class="kpi-card"><span class="kpi-label">مجموع بازدید صفحات</span><strong class="kpi-value is-gold">${escapeHtml(formatNumberFa(totals.views_count))}</strong></div>
          <div class="kpi-card"><span class="kpi-label">نمایش در نتایج جست‌وجو</span><strong class="kpi-value">${escapeHtml(formatNumberFa(totals.search_impressions))}</strong></div>
          <div class="kpi-card"><span class="kpi-label">کلیک روی شماره تماس</span><strong class="kpi-value">${escapeHtml(formatNumberFa(totals.phone_clicks))}</strong></div>
        </div>

        <div class="grid-2">
          <section class="panel">
            <div class="panel-header"><h2 class="panel-title">روند نمایش و کلیک روزانه (۳۰ روز)</h2></div>
            <div class="chart-box">
              ${renderLineChart(activity.map((x) => ({ date: x.date, count: x.impressions })), { valueKey: 'count', labelKey: 'date', color: '#60A5FA' })}
            </div>
          </section>
          <section class="panel">
            <div class="panel-header"><h2 class="panel-title">پربازدیدترین باشگاه‌ها</h2></div>
            <div class="chart-box" style="align-items:flex-start;">
              ${renderBarChart(topByViews, { valueKey: 'count', labelKey: 'label', color: '#C6A66B' })}
            </div>
          </section>
        </div>

        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th><button type="button" class="btn btn-ghost btn-sm js-sort" data-k="name">نام باشگاه</button></th>
                <th>نوع و محله</th>
                <th>وضعیت</th>
                <th class="num"><button type="button" class="btn btn-ghost btn-sm js-sort" data-k="views_count">بازدید</button></th>
                <th class="num"><button type="button" class="btn btn-ghost btn-sm js-sort" data-k="search_impressions">نمایش جست‌وجو</button></th>
                <th class="num"><button type="button" class="btn btn-ghost btn-sm js-sort" data-k="phone_clicks">کلیک تماس</button></th>
                <th class="num">نرخ تماس/نمایش</th>
              </tr>
            </thead>
            <tbody id="an-tbody"></tbody>
          </table>
        </div>
      `;

      renderTable();
      if (expBtn) expBtn.disabled = rows.length === 0;

      host.querySelectorAll('.js-sort').forEach((btn) =>
        btn.addEventListener('click', () => {
          const k = btn.dataset.k;
          if (sortKey === k) sortDir = sortDir === 'desc' ? 'asc' : 'desc';
          else {
            sortKey = k;
            sortDir = k === 'name' ? 'asc' : 'desc';
          }
          renderTable();
        })
      );
    } catch (error) {
      host.innerHTML = `<div class="state-box"><h3>خطا در بارگذاری آمار</h3><p>${escapeHtml(error?.message || '')}</p><button type="button" class="btn btn-primary" id="an-retry">تلاش مجدد</button></div>`;
      document.getElementById('an-retry')?.addEventListener('click', load);
    }
  };

  document.getElementById('an-export-btn')?.addEventListener('click', () => {
    if (rows.length === 0) return;
    downloadCsv(
      `sportlink-analytics-${new Date().toISOString().slice(0, 10)}.csv`,
      ['نام باشگاه', 'نوع', 'محله', 'وضعیت', 'بازدید', 'نمایش در جست‌وجو', 'کلیک تماس'],
      sortedRows().map((c) => [c.name, c.type, c.neighborhood, c.status, c.views_count, c.search_impressions, c.phone_clicks])
    );
    showToast('فایل CSV آماده دانلود شد.', 'ok');
  });

  document.getElementById('an-refresh-btn')?.addEventListener('click', load);
  await load();
}
