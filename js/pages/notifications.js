/**
 * SPORTLINK — Notifications Page Controller
 * Connects signed-in backend users to /api/user/notifications/ and persists
 * sound preference via PATCH /api/user/profile/.
 */

import {
  NOTIFICATION_TYPES,
  getNotifications,
  markNotificationRead,
  markAllNotificationsRead,
  deleteNotification,
  clearAllNotifications,
  pushNotification,
  setServerUnreadCount,
} from '../notifications.js';
import { getCurrentUser, isBackendSessionUser, setCachedUser } from '../auth.js';
import {
  clearAllUserNotifications,
  deleteUserNotification,
  fetchUserNotifications,
  markAllUserNotificationsRead,
  markUserNotificationRead,
  updateUserProfile,
} from '../api/user.js';
import { getSettings, saveSettings } from '../storage.js';
import { requireAuthOrRedirect } from '../router.js';
import { escapeHtml, getSafeInternalHref, confirmDialog, showToast } from '../components/ui.js';

export function initNotificationsPage() {
  let user = getCurrentUser();
  if (!user) {
    requireAuthOrRedirect();
    return;
  }

  const backendMode = isBackendSessionUser();
  const filterSelect = document.getElementById('notif-type-filter');
  const soundToggle = document.getElementById('notif-sound-toggle');
  const simulateBtn = document.getElementById('notif-simulate-btn');
  const listEl = document.getElementById('notifications-list');

  let activeType = 'all';
  let serverItems = [];
  let loadSeq = 0;

  if (backendMode && simulateBtn) {
    simulateBtn.hidden = true;
  }

  if (filterSelect) {
    filterSelect.innerHTML = `
      <option value="all">همه اعلان‌ها</option>
      ${NOTIFICATION_TYPES.map((t) => `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`).join('')}
    `;
    filterSelect.addEventListener('change', () => {
      activeType = filterSelect.value;
      void renderList();
    });
  }

  if (soundToggle) {
    soundToggle.checked = backendMode
      ? Boolean(user.notificationSoundEnabled)
      : Boolean(getSettings().notificationSoundEnabled);
    soundToggle.addEventListener('change', async () => {
      const enabled = soundToggle.checked;
      if (!backendMode) {
        saveSettings({ ...getSettings(), notificationSoundEnabled: enabled });
        showToast({
          type: 'info',
          message: enabled ? 'صدای اعلان فعال شد.' : 'صدای اعلان غیرفعال شد.',
        });
        return;
      }

      soundToggle.disabled = true;
      try {
        const res = await updateUserProfile({ notificationSoundEnabled: enabled });
        if (res.user) user = setCachedUser(res.user);
        showToast({
          type: 'info',
          message: enabled ? 'صدای اعلان فعال شد.' : 'صدای اعلان غیرفعال شد.',
        });
      } catch (error) {
        soundToggle.checked = !enabled;
        showToast({
          type: 'error',
          message: error?.message || 'ذخیره تنظیم صدای اعلان ممکن نشد.',
        });
      } finally {
        soundToggle.disabled = false;
      }
    });
  }

  document.getElementById('notif-mark-all-btn')?.addEventListener('click', async () => {
    if (!backendMode) {
      markAllNotificationsRead();
      showToast({ type: 'success', message: 'همه اعلان‌ها به‌عنوان خوانده‌شده علامت‌گذاری شدند.' });
      void renderList();
      return;
    }

    try {
      const res = await markAllUserNotificationsRead();
      serverItems = res.items;
      setServerUnreadCount(res.unreadCount);
      showToast({ type: 'success', message: 'همه اعلان‌ها به‌عنوان خوانده‌شده علامت‌گذاری شدند.' });
      paintItems(applyLocalTypeFilter(serverItems));
    } catch (error) {
      showToast({ type: 'error', message: error?.message || 'به‌روزرسانی اعلان‌ها ممکن نشد.' });
    }
  });

  document.getElementById('notif-clear-all-btn')?.addEventListener('click', async () => {
    const current = backendMode ? serverItems : getNotifications();
    if (current.length === 0) return;
    const confirmed = await confirmDialog({
      title: 'پاک‌کردن همه اعلان‌ها',
      message: 'آیا مطمئن هستید که می‌خواهید تمامی اعلان‌ها را حذف کنید؟',
      confirmLabel: 'حذف همه',
      cancelLabel: 'انصراف',
      danger: true,
      closeOnEscape: false,
    });
    if (!confirmed) return;

    if (!backendMode) {
      clearAllNotifications();
      showToast({ type: 'info', message: 'تمامی اعلان‌ها پاک شدند.' });
      void renderList();
      return;
    }

    try {
      await clearAllUserNotifications();
      serverItems = [];
      setServerUnreadCount(0);
      showToast({ type: 'info', message: 'تمامی اعلان‌ها پاک شدند.' });
      paintItems([]);
    } catch (error) {
      showToast({ type: 'error', message: error?.message || 'حذف اعلان‌ها ممکن نشد.' });
    }
  });

  simulateBtn?.addEventListener('click', () => {
    if (backendMode) return;
    const created = pushNotification({
      type: 'اطلاعیه‌های رسمی SPORTLINK',
      title: 'اعلان آزمایشی جدید SPORTLINK',
      message: 'این یک اعلان آزمایشی برای بررسی به‌روزرسانی شمارنده زنگوله و نمایش Toast است.',
      link: '/pages/clubs.html',
      userId: user.id,
    });
    showToast({ type: 'info', message: created.title });
    void renderList();
  });

  function applyLocalTypeFilter(items) {
    return activeType === 'all' ? items : items.filter((n) => n.type === activeType);
  }

  function paintItems(filtered) {
    if (!listEl) return;
    if (filtered.length === 0) {
      listEl.innerHTML = `
        <div class="state-box">
          <h3>اعلانی برای نمایش وجود ندارد</h3>
          <p>اعلان‌های سیستمی، اطلاعیه‌های رسمی و تغییر وضعیت درخواست‌های شما در این بخش نمایش داده می‌شوند.</p>
        </div>
      `;
      return;
    }

    listEl.innerHTML = filtered
      .map(
        (n) => `
        <article class="notif-item ${n.read ? '' : 'is-unread'}">
          <div style="display:flex;flex-direction:column;gap:0.35rem;">
            <div class="meta-inline">
              <span>${escapeHtml(n.type)}</span>
              <span class="meta-sep" aria-hidden="true">·</span>
              <span class="tabular-nums">${escapeHtml(n.createdAtJalali)}</span>
              ${!n.read ? '<span class="meta-sep" aria-hidden="true">·</span><span class="status-label is-pending">خوانده‌نشده</span>' : ''}
            </div>
            <h2 style="font-size:1rem;margin:0;">${escapeHtml(n.title)}</h2>
            <p style="margin:0;font-size:0.9rem;color:var(--gray-light);">${escapeHtml(n.message)}</p>
            ${getSafeInternalHref(n.link) ? `<div><a href="${escapeHtml(getSafeInternalHref(n.link))}" style="font-size:0.8125rem;color:var(--accent-gold);">مشاهده بخش مرتبط</a></div>` : ''}
          </div>
          <div style="display:flex;gap:0.5rem;flex-shrink:0;">
            ${
              !n.read
                ? `<button type="button" class="btn btn-secondary btn-sm js-notif-read" data-id="${escapeHtml(n.id)}">خوانده شد</button>`
                : ''
            }
            <button type="button" class="btn btn-ghost btn-sm js-notif-del" data-id="${escapeHtml(n.id)}" aria-label="حذف اعلان">حذف</button>
          </div>
        </article>
      `
      )
      .join('');

    listEl.querySelectorAll('.js-notif-read').forEach((btn) => {
      btn.addEventListener('click', async () => {
        if (!backendMode) {
          markNotificationRead(btn.dataset.id);
          void renderList();
          return;
        }
        btn.disabled = true;
        try {
          const res = await markUserNotificationRead(btn.dataset.id);
          serverItems = res.items;
          setServerUnreadCount(res.unreadCount);
          paintItems(applyLocalTypeFilter(serverItems));
        } catch (error) {
          btn.disabled = false;
          showToast({ type: 'error', message: error?.message || 'ثبت وضعیت خوانده‌شدن ممکن نشد.' });
        }
      });
    });

    listEl.querySelectorAll('.js-notif-del').forEach((btn) => {
      btn.addEventListener('click', async () => {
        if (!backendMode) {
          deleteNotification(btn.dataset.id);
          showToast({ type: 'info', message: 'اعلان حذف شد.' });
          void renderList();
          return;
        }
        btn.disabled = true;
        try {
          const res = await deleteUserNotification(btn.dataset.id);
          serverItems = res.items;
          setServerUnreadCount(res.unreadCount);
          showToast({ type: 'info', message: 'اعلان حذف شد.' });
          paintItems(applyLocalTypeFilter(serverItems));
        } catch (error) {
          btn.disabled = false;
          showToast({ type: 'error', message: error?.message || 'حذف اعلان ممکن نشد.' });
        }
      });
    });
  }

  async function renderList() {
    if (!listEl) return;

    if (!backendMode) {
      paintItems(applyLocalTypeFilter(getNotifications()));
      return;
    }

    const seq = ++loadSeq;
    listEl.innerHTML = '<div class="state-box"><p>در حال بارگذاری اعلان‌ها...</p></div>';

    try {
      const res = await fetchUserNotifications({ type: activeType });
      if (seq !== loadSeq) return;
      serverItems = res.items;
      setServerUnreadCount(res.unreadCount);
      if (soundToggle && typeof res.soundEnabled === 'boolean') {
        soundToggle.checked = res.soundEnabled;
      }
      paintItems(serverItems);
    } catch (error) {
      if (seq !== loadSeq) return;
      listEl.innerHTML = `
        <div class="state-box" role="alert">
          <h3>دریافت اعلان‌ها ممکن نشد</h3>
          <p>${escapeHtml(error?.message || 'خطا در ارتباط با سرور.')}</p>
          <button type="button" class="btn btn-primary btn-sm" id="notif-retry-btn">تلاش دوباره</button>
        </div>
      `;
      document.getElementById('notif-retry-btn')?.addEventListener('click', () => void renderList());
    }
  }

  void renderList();
}
