/**
 * SPORTLINK Super Admin — Formatting, Sanitization, Modal & Toast Utilities
 */

const PERSIAN_DATE_FMT = (() => {
  try {
    return new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      timeZone: 'Asia/Tehran',
    });
  } catch {
    return null;
  }
})();

const PERSIAN_DATETIME_FMT = (() => {
  try {
    return new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      timeZone: 'Asia/Tehran',
    });
  } catch {
    return null;
  }
})();

export function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function safeUrl(value, fallback = '') {
  const text = String(value ?? '').trim();
  if (!text) return fallback;
  if (text.startsWith('/') && !text.startsWith('//')) return text;
  try {
    const parsed = new URL(text);
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') return parsed.href;
  } catch {
    // invalid URL
  }
  return fallback;
}

export function formatNumberFa(num) {
  const val = Number(num ?? 0);
  if (!Number.isFinite(val)) return '۰';
  return val.toLocaleString('fa-IR');
}

export function formatToman(num) {
  if (num === null || num === undefined || num === '') return 'استعلام قیمت';
  const val = Number(num);
  if (!Number.isFinite(val)) return 'استعلام قیمت';
  return `${val.toLocaleString('fa-IR')} تومان`;
}

export function toJalaliDate(value) {
  if (!value) return '—';
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return PERSIAN_DATE_FMT ? PERSIAN_DATE_FMT.format(date) : date.toISOString().slice(0, 10);
}

export function toJalaliDateTime(value) {
  if (!value) return '—';
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return PERSIAN_DATETIME_FMT ? PERSIAN_DATETIME_FMT.format(date) : date.toISOString().slice(0, 16).replace('T', ' ');
}

export function debounce(fn, delayMs = 300) {
  let timer = null;
  return (...args) => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => fn(...args), delayMs);
  };
}

export function clubStatusMeta(status) {
  switch (status) {
    case 'published':
      return { label: 'تأیید و منتشرشده', cls: 'ok' };
    case 'pending':
      return { label: 'در انتظار بررسی', cls: 'warn' };
    case 'rejected':
      return { label: 'ردشده', cls: 'err' };
    case 'archived':
      return { label: 'بایگانی / منتشرنشده', cls: 'muted' };
    default:
      return { label: String(status || 'نامشخص'), cls: 'muted' };
  }
}

export function roleLabelFa(role) {
  const map = {
    user: 'کاربر عادی',
    manager: 'مدیر باشگاه',
    sub_admin: 'مدیر فرعی',
    super_admin: 'مدیر کل',
  };
  return map[role] || String(role || 'نامشخص');
}

export function requestStatusMeta(status) {
  switch (status) {
    case 'approved':
    case 'resolved':
      return { label: status === 'approved' ? 'تأییدشده' : 'حل‌شده', cls: 'ok' };
    case 'pending':
    case 'new':
      return { label: status === 'pending' ? 'در انتظار بررسی' : 'جدید', cls: 'warn' };
    case 'needs_revision':
    case 'needs_more_info':
    case 'in_review':
    case 'in_progress':
      return {
        label: {
          needs_revision: 'نیازمند اصلاح',
          needs_more_info: 'نیاز به اطلاعات بیشتر',
          in_review: 'در حال بررسی',
          in_progress: 'در دست پیگیری',
        }[status],
        cls: 'info',
      };
    case 'rejected':
      return { label: 'ردشده', cls: 'err' };
    case 'closed':
      return { label: 'بسته‌شده', cls: 'muted' };
    default:
      return { label: String(status || '—'), cls: 'muted' };
  }
}

export function showToast(message, type = 'ok', durationMs = 3800) {
  const root = document.getElementById('admin-toast-container');
  if (!root) return;
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.setAttribute('role', type === 'err' ? 'alert' : 'status');
  el.innerHTML = `<span>${escapeHtml(message)}</span>`;
  const close = document.createElement('button');
  close.type = 'button';
  close.className = 'btn-ghost btn-sm';
  close.textContent = '×';
  close.setAttribute('aria-label', 'بستن اعلان');
  close.addEventListener('click', () => el.remove());
  el.appendChild(close);
  root.appendChild(el);
  if (durationMs > 0) {
    setTimeout(() => el.remove(), durationMs);
  }
}

export function closeModal() {
  const root = document.getElementById('admin-modal-root');
  if (root) root.innerHTML = '';
}

export function openModal({ title, bodyHtml, footerHtml = '', size = 'md', onMount }) {
  const root = document.getElementById('admin-modal-root');
  if (!root) return null;
  const sizeCls = size === 'sm' ? 'is-sm' : size === 'lg' ? 'is-lg' : '';
  root.innerHTML = `
    <div class="modal-backdrop" id="admin-modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="admin-modal-title">
      <div class="modal-card ${sizeCls}">
        <div class="modal-head">
          <h2 id="admin-modal-title">${escapeHtml(title)}</h2>
          <button type="button" class="btn-icon" id="admin-modal-close" aria-label="بستن پنجره">×</button>
        </div>
        <div class="modal-body" id="admin-modal-body">${bodyHtml}</div>
        ${footerHtml ? `<div class="modal-foot" id="admin-modal-foot">${footerHtml}</div>` : ''}
      </div>
    </div>
  `;
  const backdrop = document.getElementById('admin-modal-backdrop');
  document.getElementById('admin-modal-close')?.addEventListener('click', closeModal);
  backdrop?.addEventListener('click', (e) => {
    if (e.target === backdrop) closeModal();
  });
  if (typeof onMount === 'function') {
    onMount(root);
  }
  return root;
}

export function confirmAction({
  title,
  message,
  confirmText = 'تأیید',
  danger = false,
  requireReason = false,
  reasonLabel = 'دلیل',
  reasonMinLen = 5,
}) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (val) => {
      if (settled) return;
      settled = true;
      closeModal();
      resolve(val);
    };
    const bodyHtml = `
      <p style="margin:0 0 ${requireReason ? '14px' : '0'};color:var(--text-slate);">${escapeHtml(message)}</p>
      ${
        requireReason
          ? `<div class="form-field">
               <label class="form-label" for="confirm-reason-input">${escapeHtml(reasonLabel)} *</label>
               <textarea id="confirm-reason-input" class="textarea" placeholder="توضیح خود را وارد کنید..."></textarea>
               <div id="confirm-reason-err" class="cell-secondary" style="color:var(--status-err);"></div>
             </div>`
          : ''
      }
    `;
    const footerHtml = `
      <button type="button" class="btn" id="confirm-cancel-btn">انصراف</button>
      <button type="button" class="btn ${danger ? 'btn-danger' : 'btn-primary'}" id="confirm-ok-btn">${escapeHtml(confirmText)}</button>
    `;
    openModal({
      title,
      bodyHtml,
      footerHtml,
      size: 'sm',
      onMount: () => {
        document.getElementById('confirm-cancel-btn')?.addEventListener('click', () => finish(null));
        document.getElementById('confirm-ok-btn')?.addEventListener('click', () => {
          if (requireReason) {
            const val = (document.getElementById('confirm-reason-input')?.value || '').trim();
            if (val.length < reasonMinLen) {
              const errEl = document.getElementById('confirm-reason-err');
              if (errEl) errEl.textContent = `لطفاً حداقل ${formatNumberFa(reasonMinLen)} کاراکتر وارد کنید.`;
              return;
            }
            finish({ confirmed: true, reason: val });
          } else {
            finish({ confirmed: true, reason: '' });
          }
        });
        document.getElementById('admin-modal-close')?.addEventListener('click', () => finish(null));
      },
    });
  });
}

export function renderPaginationHtml({ count, page, pageSize }) {
  const totalPages = Math.max(1, Math.ceil((count || 0) / (pageSize || 20)));
  const current = Math.max(1, Math.min(page || 1, totalPages));
  return `
    <div class="pagination">
      <span class="tabular-nums">مجموع: ${formatNumberFa(count)} مورد · صفحه ${formatNumberFa(current)} از ${formatNumberFa(totalPages)}</span>
      <div class="pagination-controls">
        <button type="button" class="btn btn-sm js-page-btn" data-page="${current - 1}" ${current <= 1 ? 'disabled' : ''}>قبلی</button>
        <button type="button" class="btn btn-sm js-page-btn" data-page="${current + 1}" ${current >= totalPages ? 'disabled' : ''}>بعدی</button>
      </div>
    </div>
  `;
}

export function skeletonRowsHtml(cols = 6, rows = 6) {
  return Array.from({ length: rows })
    .map(
      () => `<tr>${Array.from({ length: cols })
        .map(() => `<td><div class="skeleton skel-line" style="margin:0;"></div></td>`)
        .join('')}</tr>`
    )
    .join('');
}

export function safeCsvCell(value) {
  let text = String(value ?? '').replace(/\r?\n/g, ' ');
  if (/^[=+\-@\t\r]/.test(text)) text = `'${text}`;
  return `"${text.replace(/"/g, '""')}"`;
}

export function downloadCsv(filename, headers, rows) {
  const lines = [headers.map(safeCsvCell).join(',')];
  for (const row of rows) {
    lines.push(row.map(safeCsvCell).join(','));
  }
  const blob = new Blob([`\uFEFF${lines.join('\n')}`], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
