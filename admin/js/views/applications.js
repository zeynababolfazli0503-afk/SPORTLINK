/**
 * SPORTLINK Super Admin — Applications & Review Center
 * Tabs: Pending Clubs, Management Requests, Change Requests, Club Reports, Contact Messages.
 */

import { AdminApi } from '../api.js';
import {
  closeModal,
  confirmAction,
  escapeHtml,
  openModal,
  renderPaginationHtml,
  requestStatusMeta,
  safeUrl,
  showToast,
  skeletonRowsHtml,
  toJalaliDateTime,
} from '../utils.js';

const TABS = [
  { id: 'pending-clubs', label: 'باشگاه‌های در انتظار' },
  { id: 'mgmt', label: 'درخواست‌های مدیریت' },
  { id: 'changes', label: 'درخواست‌های تغییر اطلاعات' },
  { id: 'reports', label: 'گزارش‌های تخلف' },
  { id: 'contacts', label: 'پیام‌های تماس با ما' },
];

export async function renderApplicationsView(container, ctx = {}) {
  let activeTab = 'pending-clubs';
  let page = 1;
  let statusFilter = '';

  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1>مرکز بررسی درخواست‌ها</h1>
        <p>رسیدگی متمرکز به ثبت باشگاه‌ها، درخواست‌های مدیریت، تغییرات پیشنهادی، گزارش‌ها و پیام‌های کاربران</p>
      </div>
      <div class="page-head-actions">
        <button type="button" class="btn" id="apps-refresh-btn">تازه‌سازی</button>
      </div>
    </div>

    <div class="tabs" role="tablist">
      ${TABS.map(
        (t) => `<button type="button" class="tab-btn ${t.id === activeTab ? 'is-active' : ''}" role="tab" data-tab="${t.id}">${escapeHtml(t.label)}</button>`
      ).join('')}
    </div>

    <div class="toolbar" id="apps-toolbar"></div>
    <div id="apps-table-host"></div>
    <div id="apps-pagination"></div>
  `;

  const renderToolbar = () => {
    const bar = document.getElementById('apps-toolbar');
    if (!bar) return;
    if (activeTab === 'pending-clubs') {
      bar.innerHTML = `<span class="cell-secondary">نمایش باشگاه‌هایی با وضعیت «در انتظار بررسی»</span>`;
      return;
    }
    const optsMap = {
      mgmt: [
        ['', 'همه وضعیت‌ها'],
        ['pending', 'در انتظار بررسی'],
        ['needs_revision', 'نیازمند اصلاح'],
        ['approved', 'تأییدشده'],
        ['rejected', 'ردشده'],
      ],
      changes: [
        ['', 'همه وضعیت‌ها'],
        ['pending', 'در انتظار بررسی'],
        ['approved', 'تأییدشده'],
        ['rejected', 'ردشده'],
      ],
      reports: [
        ['', 'همه وضعیت‌ها'],
        ['submitted', 'ثبت‌شده'],
        ['in_review', 'در حال بررسی'],
        ['needs_more_info', 'نیاز به اطلاعات بیشتر'],
        ['resolved', 'حل‌شده'],
        ['rejected', 'ردشده'],
      ],
      contacts: [
        ['', 'همه وضعیت‌ها'],
        ['new', 'جدید'],
        ['in_progress', 'در دست پیگیری'],
        ['resolved', 'حل‌شده'],
        ['closed', 'بسته‌شده'],
      ],
    };
    const opts = optsMap[activeTab] || [];
    bar.innerHTML = `
      <select id="apps-status-filter" class="select">
        ${opts.map(([v, lbl]) => `<option value="${v}" ${statusFilter === v ? 'selected' : ''}>${escapeHtml(lbl)}</option>`).join('')}
      </select>
    `;
    document.getElementById('apps-status-filter')?.addEventListener('change', (e) => {
      statusFilter = e.target.value;
      page = 1;
      loadTab();
    });
  };

  const openAttachmentModal = async (fileId, fileName) => {
    try {
      const data = await AdminApi.getFileAccess(fileId);
      const url = safeUrl(data?.url || '');
      if (!url) {
        showToast('نشانی دانلود امن برای این فایل در دسترس نیست.', 'err');
        return;
      }
      openModal({
        title: `مشاهده پیوست: ${fileName || 'فایل'}`,
        size: 'sm',
        bodyHtml: `
          <div class="alert info" style="margin-bottom:14px;">
            ${data?.is_private ? 'این لینک امن و موقت است و تنها برای بررسی مدیریتی صادر شده است.' : 'لینک معتبر فایل با موفقیت دریافت شد.'}
          </div>
          <div class="kv-grid" style="margin-bottom:14px;">
            <div><div class="kv-item-label">نام فایل</div><div class="kv-item-val">${escapeHtml(data?.original_filename || fileName || '—')}</div></div>
            <div><div class="kv-item-label">نوع فایل</div><div class="kv-item-val ltr">${escapeHtml(data?.mime_type || '—')}</div></div>
          </div>
        `,
        footerHtml: `
          <button type="button" class="btn" id="att-close">بستن</button>
          <a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer" class="btn btn-primary">باز کردن / دانلود فایل</a>
        `,
        onMount: () => {
          document.getElementById('att-close')?.addEventListener('click', closeModal);
        },
      });
    } catch (error) {
      showToast(error?.message || 'دریافت لینک امن فایل ناموفق بود.', 'err');
    }
  };

  const openReportReviewModal = (report) => {
    openModal({
      title: `رسیدگی به گزارش: ${report.club_name}`,
      size: 'md',
      bodyHtml: `
        <div class="kv-grid">
          <div><div class="kv-item-label">دسته‌بندی</div><div class="kv-item-val">${escapeHtml(report.category_label || report.category)}</div></div>
          <div><div class="kv-item-label">گزارش‌دهنده</div><div class="kv-item-val">${escapeHtml(report.reporter_name || '—')}</div></div>
        </div>
        <div style="margin-bottom:14px;">
          <div class="kv-item-label">توضیحات گزارش</div>
          <div class="kv-item-val">${escapeHtml(report.description || '—')}</div>
        </div>
        ${
          report.evidence_file_id
            ? `<div style="margin-bottom:14px;">
                 <div class="kv-item-label">مدرک پیوست</div>
                 <div style="margin-top:6px;">
                   <button type="button" class="btn btn-sm" id="rep-open-evidence">دریافت لینک امن: ${escapeHtml(report.evidence_name || 'فایل')}</button>
                 </div>
               </div>`
            : report.evidence_name
              ? `<div style="margin-bottom:14px;"><div class="kv-item-label">مدرک پیوست</div><div class="kv-item-val">${escapeHtml(report.evidence_name)} (فایل روی سرور ذخیره نشده)</div></div>`
              : ''
        }
        <div class="form-field" style="margin-bottom:14px;">
          <label class="form-label" for="rep-status">وضعیت جدید</label>
          <select id="rep-status" class="select">
            <option value="in_review" ${report.status === 'in_review' ? 'selected' : ''}>در حال بررسی</option>
            <option value="needs_more_info" ${report.status === 'needs_more_info' ? 'selected' : ''}>نیاز به اطلاعات بیشتر</option>
            <option value="resolved" ${report.status === 'resolved' ? 'selected' : ''}>حل‌شده</option>
            <option value="rejected" ${report.status === 'rejected' ? 'selected' : ''}>ردشده</option>
          </select>
        </div>
        <div class="form-field">
          <label class="form-label" for="rep-reply">پاسخ مدیریت (ارسال در اعلان کاربر)</label>
          <textarea id="rep-reply" class="textarea" placeholder="توضیحات بررسی...">${escapeHtml(report.admin_reply || '')}</textarea>
        </div>
      `,
      footerHtml: `
        <button type="button" class="btn" id="rep-cancel">انصراف</button>
        <button type="button" class="btn btn-primary" id="rep-save">ثبت نتیجه</button>
      `,
      onMount: () => {
        document.getElementById('rep-cancel')?.addEventListener('click', closeModal);
        document.getElementById('rep-open-evidence')?.addEventListener('click', () => {
          openAttachmentModal(report.evidence_file_id, report.evidence_name);
        });
        document.getElementById('rep-save')?.addEventListener('click', async () => {
          const btn = document.getElementById('rep-save');
          btn.disabled = true;
          try {
            await AdminApi.reviewReport(
              report.id,
              document.getElementById('rep-status')?.value,
              document.getElementById('rep-reply')?.value?.trim() || ''
            );
            closeModal();
            showToast('نتیجه بررسی گزارش ثبت شد.', 'ok');
            loadTab();
            ctx.refreshPendingBadge?.();
          } catch (error) {
            showToast(error?.message || 'ثبت نتیجه گزارش ناموفق بود.', 'err');
          } finally {
            btn.disabled = false;
          }
        });
      },
    });
  };

  const openContactModal = (msg) => {
    openModal({
      title: `پیام تماس: ${msg.subject}`,
      size: 'md',
      bodyHtml: `
        <div class="kv-grid">
          <div><div class="kv-item-label">فرستنده</div><div class="kv-item-val">${escapeHtml(msg.sender_name)}</div></div>
          <div><div class="kv-item-label">ایمیل</div><div class="kv-item-val ltr">${escapeHtml(msg.sender_email)}</div></div>
        </div>
        <div style="margin-bottom:16px;">
          <div class="kv-item-label">متن پیام</div>
          <div class="panel" style="padding:12px;background:var(--bg-input);margin-top:6px;white-space:pre-wrap;">${escapeHtml(msg.message)}</div>
        </div>
        <div class="form-field">
          <label class="form-label" for="cnt-status">وضعیت پیگیری</label>
          <select id="cnt-status" class="select">
            <option value="new" ${msg.status === 'new' ? 'selected' : ''}>جدید</option>
            <option value="in_progress" ${msg.status === 'in_progress' ? 'selected' : ''}>در دست پیگیری</option>
            <option value="resolved" ${msg.status === 'resolved' ? 'selected' : ''}>حل‌شده</option>
            <option value="closed" ${msg.status === 'closed' ? 'selected' : ''}>بسته‌شده</option>
          </select>
        </div>
      `,
      footerHtml: `
        <button type="button" class="btn" id="cnt-cancel">بستن</button>
        <button type="button" class="btn btn-primary" id="cnt-save">ذخیره وضعیت</button>
      `,
      onMount: () => {
        document.getElementById('cnt-cancel')?.addEventListener('click', closeModal);
        document.getElementById('cnt-save')?.addEventListener('click', async () => {
          try {
            await AdminApi.updateContactMessageStatus(msg.id, document.getElementById('cnt-status')?.value);
            closeModal();
            showToast('وضعیت پیام تماس به‌روزرسانی شد.', 'ok');
            loadTab();
            ctx.refreshPendingBadge?.();
          } catch (error) {
            showToast(error?.message || 'به‌روزرسانی وضعیت ناموفق بود.', 'err');
          }
        });
      },
    });
  };

  const loadTab = async () => {
    const host = document.getElementById('apps-table-host');
    const pagEl = document.getElementById('apps-pagination');
    if (!host || !pagEl) return;

    host.innerHTML = `<div class="table-wrap"><table class="data-table"><tbody>${skeletonRowsHtml(6, 5)}</tbody></table></div>`;
    pagEl.innerHTML = '';

    try {
      if (activeTab === 'pending-clubs') {
        const data = await AdminApi.listClubs({ status: 'pending', page, page_size: 20 });
        const rows = data?.results || [];
        if (rows.length === 0) {
          host.innerHTML = `<div class="state-box"><h3>صف بررسی باشگاه‌ها خالی است</h3><p>در حال حاضر هیچ باشگاه جدیدی منتظر تأیید نیست.</p></div>`;
          return;
        }
        host.innerHTML = `<div class="table-wrap"><table class="data-table">
          <thead><tr><th>نام باشگاه</th><th>نوع و محله</th><th>تماس</th><th>تکمیل اطلاعات</th><th>تاریخ ثبت</th><th>عملیات</th></tr></thead>
          <tbody>
            ${rows.map((c) => `<tr>
              <td><div class="cell-primary">${escapeHtml(c.name)}</div><div class="cell-secondary">${escapeHtml(c.full_address || '—')}</div></td>
              <td>${escapeHtml(c.type_name)}<div class="cell-secondary">${escapeHtml(c.neighborhood_name)}</div></td>
              <td class="ltr">${escapeHtml(c.phone || '—')}</td>
              <td><span class="status-text ${c.completeness?.required_complete ? 'ok' : 'warn'}">${c.completeness?.required_complete ? 'کامل' : 'ناقص'}</span></td>
              <td class="tabular-nums">${escapeHtml(toJalaliDateTime(c.created_at))}</td>
              <td><div class="row-actions">
                <button type="button" class="btn btn-success btn-sm js-pc-approve" data-id="${escapeHtml(c.id)}">تأیید و انتشار</button>
                <button type="button" class="btn btn-danger btn-sm js-pc-reject" data-id="${escapeHtml(c.id)}">رد</button>
              </div></td>
            </tr>`).join('')}
          </tbody></table></div>`;
        const byId = new Map(rows.map((c) => [String(c.id), c]));
        host.querySelectorAll('.js-pc-approve').forEach((btn) =>
          btn.addEventListener('click', async () => {
            const c = byId.get(btn.dataset.id);
            const ok = await confirmAction({ title: 'تأیید و انتشار باشگاه', message: `باشگاه «${c.name}» در سایت منتشر شود؟`, confirmText: 'تأیید و انتشار' });
            if (!ok) return;
            try {
              await AdminApi.updateClubStatus(c.id, 'published');
              showToast(`باشگاه «${c.name}» منتشر شد.`, 'ok');
              loadTab();
              ctx.refreshPendingBadge?.();
            } catch (e) { showToast(e?.message || 'انتشار ناموفق بود.', 'err'); }
          })
        );
        host.querySelectorAll('.js-pc-reject').forEach((btn) =>
          btn.addEventListener('click', async () => {
            const c = byId.get(btn.dataset.id);
            const ok = await confirmAction({ title: 'رد باشگاه', message: `دلیل رد باشگاه «${c.name}» را وارد کنید.`, confirmText: 'رد باشگاه', danger: true, requireReason: true, reasonLabel: 'دلیل رد', reasonMinLen: 5 });
            if (!ok) return;
            try {
              await AdminApi.updateClubStatus(c.id, 'rejected', ok.reason);
              showToast(`باشگاه «${c.name}» رد شد.`, 'ok');
              loadTab();
              ctx.refreshPendingBadge?.();
            } catch (e) { showToast(e?.message || 'ثبت رد ناموفق بود.', 'err'); }
          })
        );
        pagEl.innerHTML = renderPaginationHtml({ count: data.count, page: data.page, pageSize: data.page_size });
      } else if (activeTab === 'mgmt') {
        const data = await AdminApi.listManagementRequests({ status: statusFilter, page, page_size: 20 });
        const rows = data?.results || [];
        if (rows.length === 0) {
          host.innerHTML = `<div class="state-box"><h3>درخواست مدیریتی یافت نشد</h3><p>موردی برای نمایش با فیلتر فعلی وجود ندارد.</p></div>`;
          return;
        }
        host.innerHTML = `<div class="table-wrap"><table class="data-table">
          <thead><tr><th>متقاضی</th><th>باشگاه درخواستی</th><th>مدرک</th><th>وضعیت</th><th>تاریخ ثبت</th><th>عملیات</th></tr></thead>
          <tbody>
            ${rows.map((m) => {
              const st = requestStatusMeta(m.status);
              const finalized = m.status === 'approved' || m.status === 'rejected';
              return `<tr>
                <td><div class="cell-primary">${escapeHtml(`${m.applicant_first_name} ${m.applicant_last_name}`.trim())}</div><div class="cell-secondary ltr">${escapeHtml(m.applicant_mobile)}</div></td>
                <td>${escapeHtml(m.requested_club_name)}</td>
                <td>${
                  m.document_file_id
                    ? `<button type="button" class="btn btn-sm js-mr-doc" data-file-id="${escapeHtml(m.document_file_id)}" data-file-name="${escapeHtml(m.document_name || 'مدرک')}">${escapeHtml(m.document_name || 'مشاهده مدرک')}</button>`
                    : escapeHtml(m.document_name || '—')
                }</td>
                <td><span class="status-text ${st.cls}">${escapeHtml(m.status_label || st.label)}</span></td>
                <td class="tabular-nums">${escapeHtml(toJalaliDateTime(m.submitted_at))}</td>
                <td>${finalized ? '<span class="cell-secondary">تعیین تکلیف شده</span>' : `<div class="row-actions">
                  <button type="button" class="btn btn-success btn-sm js-mr-act" data-id="${escapeHtml(m.id)}" data-st="approved">تأیید</button>
                  <button type="button" class="btn btn-sm js-mr-act" data-id="${escapeHtml(m.id)}" data-st="needs_revision">نیاز به اصلاح</button>
                  <button type="button" class="btn btn-danger btn-sm js-mr-act" data-id="${escapeHtml(m.id)}" data-st="rejected">رد</button>
                </div>`}</td>
              </tr>`;
            }).join('')}
          </tbody></table></div>`;
        host.querySelectorAll('.js-mr-doc').forEach((btn) =>
          btn.addEventListener('click', () => {
            openAttachmentModal(btn.dataset.fileId, btn.dataset.fileName);
          })
        );
        const byId = new Map(rows.map((x) => [String(x.id), x]));
        host.querySelectorAll('.js-mr-act').forEach((btn) =>
          btn.addEventListener('click', async () => {
            const m = byId.get(btn.dataset.id);
            const st = btn.dataset.st;
            const needReason = st !== 'approved';
            const ok = await confirmAction({
              title: st === 'approved' ? 'تأیید درخواست مدیریت' : st === 'needs_revision' ? 'ارسال برای اصلاح' : 'رد درخواست مدیریت',
              message: `وضعیت درخواست مدیریت باشگاه «${m.requested_club_name}» تغییر یابد؟`,
              confirmText: st === 'approved' ? 'تأیید نهایی' : 'ثبت وضعیت',
              danger: st === 'rejected',
              requireReason: needReason,
              reasonLabel: 'دلیل یا توضیح برای متقاضی',
              reasonMinLen: 5,
            });
            if (!ok) return;
            try {
              await AdminApi.reviewManagementRequest(m.id, st, ok.reason);
              showToast('درخواست مدیریت بررسی شد.', 'ok');
              loadTab();
              ctx.refreshPendingBadge?.();
            } catch (e) { showToast(e?.message || 'بررسی درخواست ناموفق بود.', 'err'); }
          })
        );
        pagEl.innerHTML = renderPaginationHtml({ count: data.count, page: data.page, pageSize: data.page_size });
      } else if (activeTab === 'changes') {
        const data = await AdminApi.listChangeRequests({ status: statusFilter, page, page_size: 20 });
        const rows = data?.results || [];
        if (rows.length === 0) {
          host.innerHTML = `<div class="state-box"><h3>درخواست تغییری یافت نشد</h3><p>موردی برای نمایش با فیلتر فعلی وجود ندارد.</p></div>`;
          return;
        }
        host.innerHTML = `<div class="table-wrap"><table class="data-table">
          <thead><tr><th>باشگاه</th><th>فیلد</th><th>مقدار قبلی</th><th>مقدار پیشنهادی</th><th>وضعیت</th><th>عملیات</th></tr></thead>
          <tbody>
            ${rows.map((cr) => {
              const st = requestStatusMeta(cr.status);
              return `<tr>
                <td><div class="cell-primary">${escapeHtml(cr.club_name)}</div><div class="cell-secondary">${escapeHtml(cr.requester_name || '—')}</div></td>
                <td>${escapeHtml(cr.field_label || cr.field_key)}</td>
                <td><span class="cell-secondary">${escapeHtml(cr.old_value_text || '—')}</span></td>
                <td><span style="color:var(--gold);font-weight:500;">${escapeHtml(cr.new_value_text || '—')}</span></td>
                <td><span class="status-text ${st.cls}">${escapeHtml(cr.status_label || st.label)}</span></td>
                <td>${cr.status !== 'pending' ? '<span class="cell-secondary">بررسی‌شده</span>' : `<div class="row-actions">
                  <button type="button" class="btn btn-success btn-sm js-cr-act" data-id="${escapeHtml(cr.id)}" data-st="approved">تأیید و اعمال</button>
                  <button type="button" class="btn btn-danger btn-sm js-cr-act" data-id="${escapeHtml(cr.id)}" data-st="rejected">رد</button>
                </div>`}</td>
              </tr>`;
            }).join('')}
          </tbody></table></div>`;
        const byId = new Map(rows.map((x) => [String(x.id), x]));
        host.querySelectorAll('.js-cr-act').forEach((btn) =>
          btn.addEventListener('click', async () => {
            const cr = byId.get(btn.dataset.id);
            const st = btn.dataset.st;
            const ok = await confirmAction({
              title: st === 'approved' ? 'تأیید و اعمال تغییر' : 'رد درخواست تغییر',
              message: `تغییر «${cr.field_label}» برای باشگاه «${cr.club_name}» بررسی شود؟`,
              confirmText: st === 'approved' ? 'تأیید و اعمال' : 'رد تغییر',
              danger: st === 'rejected',
              requireReason: st === 'rejected',
              reasonLabel: 'دلیل رد',
              reasonMinLen: 3,
            });
            if (!ok) return;
            try {
              await AdminApi.reviewChangeRequest(cr.id, st, ok.reason);
              showToast('درخواست تغییر تعیین تکلیف شد.', 'ok');
              loadTab();
              ctx.refreshPendingBadge?.();
            } catch (e) { showToast(e?.message || 'بررسی ناموفق بود.', 'err'); }
          })
        );
        pagEl.innerHTML = renderPaginationHtml({ count: data.count, page: data.page, pageSize: data.page_size });
      } else if (activeTab === 'reports') {
        const data = await AdminApi.listReports({ status: statusFilter, page, page_size: 20 });
        const rows = data?.results || [];
        if (rows.length === 0) {
          host.innerHTML = `<div class="state-box"><h3>گزارشی یافت نشد</h3><p>موردی برای نمایش با فیلتر فعلی وجود ندارد.</p></div>`;
          return;
        }
        host.innerHTML = `<div class="table-wrap"><table class="data-table">
          <thead><tr><th>باشگاه</th><th>دسته گزارش</th><th>توضیحات</th><th>وضعیت</th><th>تاریخ</th><th>عملیات</th></tr></thead>
          <tbody>
            ${rows.map((rp) => {
              const st = requestStatusMeta(rp.status === 'submitted' ? 'pending' : rp.status);
              return `<tr>
                <td><div class="cell-primary">${escapeHtml(rp.club_name)}</div><div class="cell-secondary">${escapeHtml(rp.reporter_name || '—')}</div></td>
                <td>${escapeHtml(rp.category_label || rp.category)}</td>
                <td><div class="cell-secondary" style="max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(rp.description || '—')}</div></td>
                <td><span class="status-text ${st.cls}">${escapeHtml(rp.status_label || st.label)}</span></td>
                <td class="tabular-nums">${escapeHtml(toJalaliDateTime(rp.submitted_at))}</td>
                <td><button type="button" class="btn btn-sm js-rp-open" data-id="${escapeHtml(rp.id)}">رسیدگی</button></td>
              </tr>`;
            }).join('')}
          </tbody></table></div>`;
        const byId = new Map(rows.map((x) => [String(x.id), x]));
        host.querySelectorAll('.js-rp-open').forEach((btn) =>
          btn.addEventListener('click', () => openReportReviewModal(byId.get(btn.dataset.id)))
        );
        pagEl.innerHTML = renderPaginationHtml({ count: data.count, page: data.page, pageSize: data.page_size });
      } else if (activeTab === 'contacts') {
        const data = await AdminApi.listContactMessages({ status: statusFilter, page, page_size: 20 });
        const rows = data?.results || [];
        if (rows.length === 0) {
          host.innerHTML = `<div class="state-box"><h3>پیامی یافت نشد</h3><p>پیام تماسی با فیلتر فعلی ثبت نشده است.</p></div>`;
          return;
        }
        host.innerHTML = `<div class="table-wrap"><table class="data-table">
          <thead><tr><th>فرستنده</th><th>موضوع</th><th>وضعیت</th><th>تاریخ</th><th>عملیات</th></tr></thead>
          <tbody>
            ${rows.map((msg) => {
              const st = requestStatusMeta(msg.status);
              return `<tr>
                <td><div class="cell-primary">${escapeHtml(msg.sender_name)}</div><div class="cell-secondary ltr">${escapeHtml(msg.sender_email)}</div></td>
                <td>${escapeHtml(msg.subject)}</td>
                <td><span class="status-text ${st.cls}">${escapeHtml(st.label)}</span></td>
                <td class="tabular-nums">${escapeHtml(toJalaliDateTime(msg.created_at))}</td>
                <td><button type="button" class="btn btn-sm js-cnt-open" data-id="${escapeHtml(msg.id)}">مشاهده و پیگیری</button></td>
              </tr>`;
            }).join('')}
          </tbody></table></div>`;
        const byId = new Map(rows.map((x) => [String(x.id), x]));
        host.querySelectorAll('.js-cnt-open').forEach((btn) =>
          btn.addEventListener('click', () => openContactModal(byId.get(btn.dataset.id)))
        );
        pagEl.innerHTML = renderPaginationHtml({ count: data.count, page: data.page, pageSize: data.page_size });
      }

      pagEl.querySelectorAll('.js-page-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
          const next = Number(btn.dataset.page);
          if (next >= 1) {
            page = next;
            loadTab();
          }
        });
      });
    } catch (error) {
      host.innerHTML = `<div class="state-box"><h3>خطا در دریافت اطلاعات</h3><p>${escapeHtml(error?.message || '')}</p><button type="button" class="btn btn-primary" id="apps-retry-btn">تلاش مجدد</button></div>`;
      document.getElementById('apps-retry-btn')?.addEventListener('click', loadTab);
    }
  };

  container.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      activeTab = btn.dataset.tab;
      page = 1;
      statusFilter = '';
      container.querySelectorAll('.tab-btn').forEach((b) => b.classList.toggle('is-active', b === btn));
      renderToolbar();
      loadTab();
    });
  });

  document.getElementById('apps-refresh-btn')?.addEventListener('click', loadTab);
  renderToolbar();
  await loadTab();
}
