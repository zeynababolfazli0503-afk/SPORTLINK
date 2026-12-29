/**
 * SPORTLINK — Club Management Request Page Controller
 * Connects club management requests to GET/POST /api/user/management-requests/.
 */

import { getCurrentUser, isBackendSessionUser } from '../auth.js';
import { getManagementRequests, getPublishedClubs } from '../storage.js';
import { resolveClubDirectory } from '../api/resolver.js';
import { fetchCatalogReferenceData } from '../api/catalog.js';
import {
  createUserClubRegistration,
  createUserManagementRequest,
  fetchUserClubRegistrations,
  fetchUserManagementRequests,
  uploadPrivateAttachment,
} from '../api/user.js';
import { MASHHAD_NEIGHBORHOODS, CLUB_TYPES } from '../data.js';
import { validateRequiredText, validateIranianMobile } from '../validation.js';
import { requireAuthOrRedirect } from '../router.js';
import { escapeHtml, showToast, setButtonLoading } from '../components/ui.js';

export async function initManagementRequestPage() {
  const user = getCurrentUser();
  if (!user) {
    requireAuthOrRedirect();
    return;
  }

  const backendMode = isBackendSessionUser();

  const firstEl = document.getElementById('mr-first-name');
  const lastEl = document.getElementById('mr-last-name');
  const mobileEl = document.getElementById('mr-mobile');
  const clubSelectEl = document.getElementById('mr-club-select');
  const clubNameEl = document.getElementById('mr-club-name');
  const formEl = document.getElementById('management-request-form');
  const submitBtn = document.getElementById('mr-submit-btn');
  const listEl = document.getElementById('mr-requests-list');
  const statusEl = document.getElementById('management-demo-status');
  const documentInput = document.getElementById('mr-document');

  const newClubForm = document.getElementById('new-club-register-form');
  const ncNeighborhood = document.getElementById('nc-neighborhood');
  const ncType = document.getElementById('nc-type');

  if (firstEl) firstEl.value = user.firstName || '';
  if (lastEl) lastEl.value = user.lastName || '';
  if (mobileEl) mobileEl.value = user.mobile || '';

  const [{ clubs }, refData] = await Promise.all([
    resolveClubDirectory({ localClubs: backendMode ? [] : getPublishedClubs() }),
    backendMode ? fetchCatalogReferenceData().catch(() => null) : Promise.resolve(null),
  ]);

  if (clubSelectEl) {
    clubSelectEl.innerHTML = `
      <option value="">انتخاب از باشگاه‌های موجود مشهد (یا نام را پایین بنویسید)</option>
      ${clubs
        .map((c) => {
          const val = backendMode ? (c.apiId || c.id) : c.id;
          return `<option value="${escapeHtml(val)}">${escapeHtml(c.name)} — ${escapeHtml(c.neighborhood)}</option>`;
        })
        .join('')}
    `;
    clubSelectEl.addEventListener('change', () => {
      const selected = clubs.find((c) => (backendMode ? (c.apiId || c.id) : c.id) === clubSelectEl.value);
      if (selected && clubNameEl) {
        clubNameEl.value = selected.name;
      }
    });
  }

  const neighborhoodNames = refData?.neighborhoods?.length
    ? refData.neighborhoods.map((n) => n.name)
    : MASHHAD_NEIGHBORHOODS;
  const clubTypeNames = refData?.clubTypes?.length
    ? refData.clubTypes.map((t) => t.name)
    : CLUB_TYPES;

  if (ncNeighborhood) {
    ncNeighborhood.innerHTML = neighborhoodNames.map((h) => `<option value="${escapeHtml(h)}">${escapeHtml(h)}</option>`).join('');
  }
  if (ncType) {
    ncType.innerHTML = clubTypeNames.map((t) => `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`).join('');
  }

  const paintRequests = (relevant, clubRegs = []) => {
    if (!listEl) return;
    if (relevant.length === 0 && clubRegs.length === 0) {
      listEl.innerHTML = `
        <div class="state-box">
          <h3>درخواستی ثبت نشده است</h3>
          <p>پس از ثبت درخواست مدیریت یا ثبت مجموعه جدید، وضعیت بررسی و نتیجه آن در این بخش قابل پیگیری است.</p>
        </div>
      `;
      return;
    }

    const statusClass = (st, key) => {
      if (key === 'published' || key === 'approved' || st === 'تأیید شده' || st === 'منتشرشده') return 'is-approved';
      if (key === 'rejected' || st === 'رد شده' || st === 'ردشده') return 'is-rejected';
      return 'is-pending';
    };

    const mgmtHtml = relevant
      .map(
        (r) => `
        <article class="card" style="padding:1rem;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:0.75rem;flex-wrap:wrap;margin-bottom:0.5rem;">
            <strong>${escapeHtml(r.clubName)}</strong>
            <span class="status-label ${statusClass(r.status, r.statusKey)}">${escapeHtml(r.status)}</span>
          </div>
          <div class="meta-inline" style="margin-bottom:0.5rem;">
            <span>درخواست مدیریت</span>
            <span class="meta-sep" aria-hidden="true">·</span>
            <span>متقاضی: ${escapeHtml(r.firstName)} ${escapeHtml(r.lastName)}</span>
            <span class="meta-sep" aria-hidden="true">·</span>
            <span class="tabular-nums">${escapeHtml(r.mobile)}</span>
            <span class="meta-sep" aria-hidden="true">·</span>
            <span class="tabular-nums">${escapeHtml(r.submittedAtJalali)}</span>
          </div>
          ${r.documentName ? `<div style="font-size:0.8125rem;color:var(--text-muted);">مدرک پیوست: ${escapeHtml(r.documentName)}</div>` : ''}
          ${
            r.reason
              ? `<div class="form-alert is-error" style="margin-top:0.65rem;padding:0.6rem 0.8rem;">
                   <strong>توضیح بررسی:</strong> ${escapeHtml(r.reason)}
                 </div>`
              : ''
          }
        </article>
      `
      )
      .join('');

    const regHtml = clubRegs
      .map(
        (c) => `
        <article class="card" style="padding:1rem;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:0.75rem;flex-wrap:wrap;margin-bottom:0.5rem;">
            <strong>${escapeHtml(c.name)}</strong>
            <span class="status-label ${statusClass(c.status, c.statusKey)}">${escapeHtml(c.status)}</span>
          </div>
          <div class="meta-inline" style="margin-bottom:0.5rem;">
            <span>ثبت مجموعه جدید</span>
            <span class="meta-sep" aria-hidden="true">·</span>
            <span>${escapeHtml(c.clubTypeName)}</span>
            <span class="meta-sep" aria-hidden="true">·</span>
            <span>${escapeHtml(c.neighborhoodName)}</span>
            ${c.createdAtJalali ? `<span class="meta-sep" aria-hidden="true">·</span><span class="tabular-nums">${escapeHtml(c.createdAtJalali)}</span>` : ''}
          </div>
          <div style="font-size:0.8125rem;color:var(--text-muted);">${escapeHtml(c.fullAddress)}</div>
          ${
            c.rejectionReason
              ? `<div class="form-alert is-error" style="margin-top:0.65rem;padding:0.6rem 0.8rem;">
                   <strong>توضیح بررسی:</strong> ${escapeHtml(c.rejectionReason)}
                 </div>`
              : ''
          }
        </article>
      `
      )
      .join('');

    listEl.innerHTML = mgmtHtml + regHtml;
  };

  const renderRequests = async () => {
    if (!listEl) return;
    if (!backendMode) {
      const relevant = getManagementRequests().filter((r) => r.userId === user.id);
      paintRequests(relevant, []);
      return;
    }

    listEl.innerHTML = '<div class="state-box"><p>در حال بارگذاری درخواست‌های شما...</p></div>';
    try {
      const [relevant, clubRegs] = await Promise.all([
        fetchUserManagementRequests(),
        fetchUserClubRegistrations(),
      ]);
      paintRequests(relevant, clubRegs);
    } catch (err) {
      listEl.innerHTML = `
        <div class="state-box" role="alert">
          <h3>دریافت درخواست‌ها ممکن نشد</h3>
          <p>${escapeHtml(err?.message || 'خطا در ارتباط با سرور.')}</p>
          <button type="button" class="btn btn-primary btn-sm" id="mr-retry-btn">تلاش دوباره</button>
        </div>
      `;
      document.getElementById('mr-retry-btn')?.addEventListener('click', () => void renderRequests());
    }
  };

  let submitting = false;
  formEl?.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (submitting) return;
    if (statusEl) statusEl.hidden = true;

    const fn = validateRequiredText(firstEl?.value, 'نام', 2, 50);
    const ln = validateRequiredText(lastEl?.value, 'نام خانوادگی', 2, 50);
    const mob = validateIranianMobile(mobileEl?.value);
    const cn = validateRequiredText(clubNameEl?.value, 'نام باشگاه', 2, 120);

    document.getElementById('mr-first-error').textContent = fn.valid ? '' : fn.message;
    document.getElementById('mr-last-error').textContent = ln.valid ? '' : ln.message;
    document.getElementById('mr-mobile-error').textContent = mob.valid ? '' : mob.message;
    document.getElementById('mr-club-error').textContent = cn.valid ? '' : cn.message;

    if (!fn.valid || !ln.valid || !mob.valid || !cn.valid) return;

    if (!backendMode) {
      if (statusEl) {
        statusEl.className = 'form-alert is-info';
        statusEl.textContent = 'در حالت آزمایشی درخواست مدیریت روی سرور ثبت نمی‌شود.';
        statusEl.hidden = false;
      }
      return;
    }

    const documentFile = documentInput?.files?.[0] || null;
    if (documentFile && documentFile.size > 10 * 1024 * 1024) {
      if (statusEl) {
        statusEl.className = 'form-alert is-error';
        statusEl.textContent = 'حجم فایل مدرک نباید بیشتر از ۱۰ مگابایت باشد.';
        statusEl.hidden = false;
      }
      return;
    }

    submitting = true;
    setButtonLoading(submitBtn, true, 'در حال ثبت درخواست...');
    try {
      let documentFileId = null;
      if (documentFile) {
        const uploadRes = await uploadPrivateAttachment(documentFile, 'management_document');
        documentFileId = uploadRes?.file?.id || null;
      }
      const res = await createUserManagementRequest({
        clubId: clubSelectEl?.value || null,
        firstName: fn.normalized,
        lastName: ln.normalized,
        mobile: mob.normalized,
        clubName: cn.normalized,
        documentFileId,
      });
      formEl.reset();
      if (firstEl) firstEl.value = user.firstName || '';
      if (lastEl) lastEl.value = user.lastName || '';
      if (mobileEl) mobileEl.value = user.mobile || '';
      if (statusEl) {
        statusEl.className = 'form-alert is-success';
        statusEl.textContent = res.detail;
        statusEl.hidden = false;
      }
      showToast({ type: 'success', message: 'درخواست مدیریت باشگاه با موفقیت ثبت شد.' });
      void renderRequests();
    } catch (err) {
      if (statusEl) {
        statusEl.className = `form-alert ${err?.status === 0 || err?.status === 501 ? 'is-info' : 'is-error'}`;
        statusEl.textContent = err?.message || 'ثبت درخواست مدیریت ممکن نشد.';
        statusEl.hidden = false;
      }
    } finally {
      submitting = false;
      setButtonLoading(submitBtn, false);
    }
  });

  // New Club Registration Request submits as pending club for Super Admin review (no auto-publish)
  let newClubSubmitting = false;
  const newClubSubmitBtn = newClubForm?.querySelector('button[type="submit"]');
  newClubForm?.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (newClubSubmitting) return;
    const ncName = document.getElementById('nc-name');
    const ncAddr = document.getElementById('nc-address');
    const ncPhone = document.getElementById('nc-phone');
    const ncDesc = document.getElementById('nc-desc');
    const newClubStatusEl = document.getElementById('new-club-demo-status');
    if (newClubStatusEl) newClubStatusEl.hidden = true;

    const vName = validateRequiredText(ncName?.value, 'نام مجموعه', 2, 100);
    const vAddr = validateRequiredText(ncAddr?.value, 'آدرس در مشهد', 5, 160);
    const vPhone = validateRequiredText(ncPhone?.value, 'شماره تماس', 6, 30);
    const phoneDigits = vPhone.valid ? vPhone.normalized.replace(/\D/g, '') : '';
    const phoneDigitsValid = vPhone.valid && phoneDigits.length >= 6 && phoneDigits.length <= 15;
    const vDesc = validateRequiredText(ncDesc?.value, 'توضیحات', 10, 500);

    document.getElementById('nc-name-error').textContent = vName.valid ? '' : vName.message;
    document.getElementById('nc-address-error').textContent = vAddr.valid ? '' : vAddr.message;
    document.getElementById('nc-phone-error').textContent = !vPhone.valid
      ? vPhone.message
      : phoneDigitsValid
        ? ''
        : 'شماره تماس باید شامل ۶ تا ۱۵ رقم معتبر باشد.';
    document.getElementById('nc-desc-error').textContent = vDesc.valid ? '' : vDesc.message;

    if (!vName.valid || !vAddr.valid || !phoneDigitsValid || !vDesc.valid) return;

    if (!backendMode) {
      if (newClubStatusEl) {
        newClubStatusEl.className = 'form-alert is-info';
        newClubStatusEl.textContent = 'در حالت آزمایشی درخواست ثبت مجموعه جدید روی سرور ارسال نمی‌شود. لطفاً با حساب کاربری متصل به سرور وارد شوید.';
        newClubStatusEl.hidden = false;
      }
      return;
    }

    newClubSubmitting = true;
    setButtonLoading(newClubSubmitBtn, true, 'در حال ارسال درخواست...');
    try {
      const res = await createUserClubRegistration({
        name: vName.normalized,
        neighborhood: ncNeighborhood?.value || '',
        clubType: ncType?.value || '',
        fullAddress: vAddr.normalized,
        phone: vPhone.normalized,
        description: vDesc.normalized,
      });
      newClubForm.reset();
      if (newClubStatusEl) {
        newClubStatusEl.className = 'form-alert is-success';
        newClubStatusEl.textContent = res.detail;
        newClubStatusEl.hidden = false;
      }
      showToast({
        type: 'success',
        message: 'درخواست ثبت مجموعه جدید در صف بررسی مدیر سامانه قرار گرفت.',
      });
      void renderRequests();
    } catch (err) {
      if (newClubStatusEl) {
        newClubStatusEl.className = `form-alert ${err?.status === 0 ? 'is-info' : 'is-error'}`;
        newClubStatusEl.textContent = err?.message || 'ثبت درخواست مجموعه جدید ممکن نشد.';
        newClubStatusEl.hidden = false;
      }
      showToast({ type: 'error', message: err?.message || 'ثبت درخواست مجموعه جدید ممکن نشد.' });
    } finally {
      newClubSubmitting = false;
      setButtonLoading(newClubSubmitBtn, false);
    }
  });

  void renderRequests();
}
