/**
 * SPORTLINK — Report Club Issue Page Controller
 * Connects signed-in users to GET/POST /api/user/reports/.
 */

import { getCurrentUser, isBackendSessionUser } from '../auth.js';
import { getReports, getPublishedClubs } from '../storage.js';
import { createUserReport, fetchUserReports, uploadPrivateAttachment } from '../api/user.js';
import { resolveClubDirectory, findClubInDirectory } from '../api/resolver.js';
import { validateRequiredText } from '../validation.js';
import { getQueryParam, requireAuthOrRedirect } from '../router.js';
import { escapeHtml, showToast, setButtonLoading } from '../components/ui.js';

const REPORT_CATEGORIES = [
  { key: 'invalid_info', label: 'اطلاعات نادرست' },
  { key: 'invalid_phone', label: 'شماره تماس نامعتبر' },
  { key: 'closed_club', label: 'تعطیلی یا فعالیت نداشتن باشگاه' },
  { key: 'violation', label: 'تخلف' },
  { key: 'other', label: 'سایر موارد' },
];

export async function initReportPage() {
  const user = getCurrentUser();
  if (!user) {
    requireAuthOrRedirect();
    return;
  }

  const backendMode = isBackendSessionUser();
  const initialClubId = getQueryParam('clubId', '');
  const { clubs, error, apiAvailable } = await resolveClubDirectory({
    localClubs: backendMode ? [] : getPublishedClubs(),
  });

  let preselectedId = '';
  if (initialClubId) {
    const found = findClubInDirectory(clubs, initialClubId);
    preselectedId = found ? (backendMode ? (found.apiId || found.id) : found.id) : initialClubId;
  }

  let selectableClubs = clubs;
  if (initialClubId && !findClubInDirectory(clubs, initialClubId)) {
    selectableClubs = [
      ...clubs,
      { id: initialClubId, name: 'باشگاه انتخاب‌شده', neighborhood: 'در دسترس نیست' },
    ];
  }

  const warning =
    error && !apiAvailable && !backendMode
      ? 'اتصال به API ممکن نشد؛ از باشگاه‌های محلی استفاده می‌شود.'
      : initialClubId && !findClubInDirectory(clubs, initialClubId)
        ? 'باشگاه انتخاب‌شده در فهرست باشگاه‌های منتشرشده یافت نشد.'
        : '';

  const clubSelect = document.getElementById('rep-club-select');
  const categorySelect = document.getElementById('rep-category');
  const descEl = document.getElementById('rep-description');
  const formEl = document.getElementById('report-form');
  const submitBtn = document.getElementById('rep-submit-btn');
  const listEl = document.getElementById('my-reports-list');
  const evidenceInput = document.getElementById('rep-evidence');
  const evidenceHint = document.getElementById('rep-evidence-hint');
  const statusEl = document.getElementById('report-demo-status');

  if (warning && clubSelect) {
    const alert = document.createElement('div');
    alert.className = 'form-alert is-warning';
    alert.setAttribute('role', 'alert');
    alert.textContent = warning;
    clubSelect.insertAdjacentElement('afterend', alert);
  }

  evidenceInput?.addEventListener('change', () => {
    if (!evidenceHint) return;
    const file = evidenceInput.files?.[0];
    if (!file) {
      evidenceHint.textContent = backendMode
        ? 'پیوست اختیاری (PDF/JPG/PNG، حداکثر ۱۰ مگابایت) هنگام ارسال گزارش به‌صورت امن بارگذاری می‌شود.'
        : 'در حالت آزمایشی فایل پیوست روی سرور بارگذاری نمی‌شود.';
      return;
    }
    if (file.size > 10 * 1024 * 1024) {
      evidenceHint.textContent = 'حجم فایل پیوست نباید بیشتر از ۱۰ مگابایت باشد.';
      evidenceInput.value = '';
      return;
    }
    evidenceHint.textContent = backendMode
      ? `فایل «${file.name}» آماده ارسال همراه گزارش است.`
      : `فایل «${file.name}» در حالت آزمایشی روی سرور بارگذاری نمی‌شود.`;
  });

  if (clubSelect) {
    clubSelect.innerHTML = `
      <option value="">انتخاب باشگاه...</option>
      ${selectableClubs
        .map((c) => {
          const val = backendMode ? (c.apiId || c.id) : c.id;
          return `<option value="${escapeHtml(val)}" ${val === preselectedId ? 'selected' : ''}>${escapeHtml(c.name)} (${escapeHtml(c.neighborhood)})</option>`;
        })
        .join('')}
    `;
  }

  if (categorySelect) {
    categorySelect.innerHTML = REPORT_CATEGORIES.map(
      (cat) => `<option value="${escapeHtml(cat.key)}">${escapeHtml(cat.label)}</option>`
    ).join('');
  }

  const paintReports = (mine) => {
    if (!listEl) return;
    if (mine.length === 0) {
      listEl.innerHTML = `
        <div class="state-box">
          <h3>هنوز گزارشی ثبت نکرده‌اید</h3>
          <p>در صورت مشاهده مغایرت در اطلاعات مجموعه‌های مشهد، می‌توانید از فرم کنار گزارش ارسال کنید.</p>
        </div>
      `;
      return;
    }

    listEl.innerHTML = mine
      .map(
        (r) => `
        <article class="card" style="padding:1rem;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:0.75rem;flex-wrap:wrap;margin-bottom:0.5rem;">
            <strong>${escapeHtml(r.clubName)}</strong>
            <span class="status-label ${r.status === 'رسیدگی‌شده' ? 'is-approved' : r.status === 'ردشده' ? 'is-rejected' : 'is-pending'}">${escapeHtml(r.status)}</span>
          </div>
          <div class="meta-inline" style="margin-bottom:0.45rem;">
            <span>${escapeHtml(r.category)}</span>
            <span class="meta-sep">·</span>
            <span class="tabular-nums">${escapeHtml(r.submittedAtJalali)}</span>
          </div>
          <p style="margin:0 0 0.5rem;font-size:0.875rem;">${escapeHtml(r.description)}</p>
          ${r.evidenceName ? `<div style="font-size:0.8125rem;color:var(--text-muted);">مدرک پیوست: ${escapeHtml(r.evidenceName)}</div>` : ''}
          ${
            r.adminReply
              ? `<div class="form-alert is-info" style="margin-top:0.65rem;padding:0.6rem 0.8rem;">
                   <strong>پاسخ پشتیبانی:</strong> ${escapeHtml(r.adminReply)}
                 </div>`
              : ''
          }
        </article>
      `
      )
      .join('');
  };

  const renderMyReports = async () => {
    if (!listEl) return;
    if (!backendMode) {
      const mine = getReports().filter((r) => r.userId === user.id || user.role === 'super_admin');
      paintReports(mine);
      return;
    }

    listEl.innerHTML = '<div class="state-box"><p>در حال بارگذاری گزارش‌های شما...</p></div>';
    try {
      const mine = await fetchUserReports();
      paintReports(mine);
    } catch (err) {
      listEl.innerHTML = `
        <div class="state-box" role="alert">
          <h3>دریافت گزارش‌ها ممکن نشد</h3>
          <p>${escapeHtml(err?.message || 'خطا در ارتباط با سرور.')}</p>
          <button type="button" class="btn btn-primary btn-sm" id="rep-retry-btn">تلاش دوباره</button>
        </div>
      `;
      document.getElementById('rep-retry-btn')?.addEventListener('click', () => void renderMyReports());
    }
  };

  let submitting = false;
  formEl?.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (submitting) return;
    if (statusEl) statusEl.hidden = true;

    const clubId = clubSelect?.value || '';
    const category = categorySelect?.value || 'other';
    const vDesc = validateRequiredText(descEl?.value, 'توضیحات گزارش', 10, 800);

    document.getElementById('rep-club-error').textContent = clubId ? '' : 'لطفاً باشگاه موردنظر را انتخاب کنید.';
    document.getElementById('rep-desc-error').textContent = vDesc.valid ? '' : vDesc.message;

    if (!clubId || !vDesc.valid) return;

    if (!backendMode) {
      if (statusEl) {
        statusEl.className = 'form-alert is-info';
        statusEl.textContent = 'در حالت آزمایشی گزارش روی سرور ثبت نمی‌شود.';
        statusEl.hidden = false;
      }
      return;
    }

    submitting = true;
    setButtonLoading(submitBtn, true, 'در حال ثبت گزارش...');
    try {
      let evidenceFileId = null;
      const evidenceFile = evidenceInput?.files?.[0] || null;
      if (evidenceFile) {
        const uploadRes = await uploadPrivateAttachment(evidenceFile, 'report_evidence');
        evidenceFileId = uploadRes?.file?.id || null;
      }
      const res = await createUserReport({
        clubId,
        category,
        description: vDesc.normalized,
        evidenceFileId,
      });
      formEl.reset();
      if (evidenceHint) evidenceHint.textContent = '';
      if (statusEl) {
        statusEl.className = 'form-alert is-success';
        statusEl.textContent = res.detail;
        statusEl.hidden = false;
      }
      showToast({ type: 'success', message: 'گزارش شما با موفقیت ثبت شد.' });
      void renderMyReports();
    } catch (err) {
      if (statusEl) {
        statusEl.className = `form-alert ${err?.status === 0 || err?.status === 501 ? 'is-info' : 'is-error'}`;
        statusEl.textContent = err?.message || 'ثبت گزارش ممکن نشد.';
        statusEl.hidden = false;
      }
    } finally {
      submitting = false;
      setButtonLoading(submitBtn, false);
    }
  });

  void renderMyReports();
}
