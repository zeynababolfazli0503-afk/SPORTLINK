/**
 * SPORTLINK — User Profile Page Controller
 * Connects profile view/edit, avatar clearing, personal data export,
 * and password change to the Django/PostgreSQL backend when signed in.
 */

import {
  getCurrentUser,
  isBackendSessionUser,
  setCachedUser,
  exportCurrentUserData,
  changePassword,
} from '../auth.js';
import {
  deleteUserAvatar,
  exportUserProfileData,
  fetchUserProfile,
  updateUserProfile,
  uploadUserAvatar,
} from '../api/user.js';
import { validateRequiredText, validateEmail, evaluatePasswordStrength } from '../validation.js';
import { requireAuthOrRedirect, setupUnsavedChangesGuard } from '../router.js';
import { escapeHtml, confirmDialog, showToast, setButtonLoading } from '../components/ui.js';

export async function initProfilePage() {
  let user = getCurrentUser();
  if (!user) {
    requireAuthOrRedirect();
    return;
  }

  const root = document.getElementById('profile-root');
  if (!root) return;

  const backendMode = isBackendSessionUser();

  if (backendMode) {
    try {
      const fresh = await fetchUserProfile();
      if (fresh) {
        user = setCachedUser(fresh);
      }
    } catch (error) {
      if (error?.status === 401 || error?.status === 403) {
        requireAuthOrRedirect();
        return;
      }
    }
  }

  let isDirty = false;

  const roleLabels = {
    user: 'کاربر عضو',
    manager: 'مدیر باشگاه',
    sub_admin: 'مدیر فرعی SPORTLINK',
    super_admin: 'مدیر ارشد (Super Admin)',
  };

  const renderAvatarInner = (currentUser) =>
    currentUser.avatar
      ? `<img src="${escapeHtml(currentUser.avatar)}" alt="${escapeHtml(currentUser.firstName)}" />`
      : escapeHtml((currentUser.firstName || 'ک')[0]);

  root.innerHTML = `
    <div class="grid-2" style="align-items:start;">
      <div class="form-stack">
      <section class="card">
        <h2 style="font-size:1.2rem;">ویرایش اطلاعات شخصی</h2>
        <p style="font-size:0.875rem;color:var(--text-muted);">
          ${
            backendMode
              ? 'اطلاعات حساب شما پس از ذخیره، مستقیماً در پایگاه‌داده سامانه به‌روزرسانی می‌شود.'
              : 'حالت آزمایشی توسعه فعال است؛ برای ذخیره واقعی روی سرور باید با حساب واقعی وارد شوید.'
          }
        </p>

        <div id="profile-alert" class="form-alert" hidden style="margin-bottom:1rem;"></div>

        <form id="profile-form" class="form-stack" novalidate>
          <div style="display:flex;align-items:center;gap:1rem;flex-wrap:wrap;">
            <div class="user-avatar-chip" id="profile-avatar-preview" style="width:64px;height:64px;font-size:1.4rem;">
              ${renderAvatarInner(user)}
            </div>
            <div style="display:flex;flex-direction:column;gap:0.4rem;">
              <div style="display:flex;gap:0.5rem;flex-wrap:wrap;align-items:center;">
                <label class="btn btn-secondary btn-sm" for="profile-avatar-input">انتخاب تصویر پروفایل (اختیاری)</label>
                <input type="file" id="profile-avatar-input" accept="image/jpeg,image/png,image/webp" class="sr-only" />
                ${user.avatar ? '<button type="button" class="btn btn-ghost btn-sm" id="profile-avatar-clear">حذف تصویر</button>' : ''}
              </div>
              <span class="field-hint" id="profile-avatar-hint">
                ${
                  backendMode
                    ? 'فرمت‌های مجاز: JPG، PNG یا WebP. در صورت پیکربندی ذخیره‌سازی امن فایل روی سرور، تصویر مستقیماً ذخیره می‌شود.'
                    : 'آپلود تصویر در حالت آزمایشی غیرفعال است.'
                }
              </span>
            </div>
          </div>

          <div class="form-row-2">
            <div class="form-group">
              <label class="form-label" for="prof-first-name">نام</label>
              <input type="text" id="prof-first-name" class="form-control" value="${escapeHtml(user.firstName)}" />
              <span class="field-error" id="prof-first-error"></span>
            </div>
            <div class="form-group">
              <label class="form-label" for="prof-last-name">نام خانوادگی</label>
              <input type="text" id="prof-last-name" class="form-control" value="${escapeHtml(user.lastName)}" />
              <span class="field-error" id="prof-last-error"></span>
            </div>
          </div>

          <div class="form-row-2">
            <div class="form-group">
              <label class="form-label" for="prof-mobile">شماره موبایل</label>
              <input type="text" id="prof-mobile" class="form-control tabular-nums" value="${escapeHtml(user.mobile)}" disabled />
              <span class="field-hint">شماره موبایل تاییدشده (تغییر از طریق پشتیبانی)</span>
            </div>
            <div class="form-group">
              <label class="form-label" for="prof-email">ایمیل (اختیاری)</label>
              <input type="email" id="prof-email" class="form-control" value="${escapeHtml(user.email || '')}" />
              <span class="field-error" id="prof-email-error"></span>
            </div>
          </div>

          <div class="form-group">
            <label class="form-label" for="prof-bio">اطلاعات تکمیلی (اختیاری)</label>
            <textarea id="prof-bio" class="form-textarea" maxlength="500" placeholder="علاقه‌مندی‌های ورزشی یا توضیحات کوتاه">${escapeHtml(user.bio || '')}</textarea>
            <span class="field-error" id="prof-bio-error"></span>
          </div>

          <div>
            <button type="submit" class="btn btn-primary" id="prof-save-btn">
              ${backendMode ? 'ذخیره تغییرات پروفایل' : 'بررسی نمایشی تغییرات'}
            </button>
          </div>
        </form>
      </section>

      <section class="card">
        <h2 style="font-size:1.2rem;">تغییر رمز عبور</h2>
        <p style="font-size:0.875rem;color:var(--text-muted);">
          با تغییر رمز عبور، تمام نشست‌های فعال قبلی باطل شده و نشست فعلی شما به‌روزرسانی می‌شود.
        </p>

        <div id="pwd-change-alert" class="form-alert" hidden style="margin-bottom:1rem;"></div>

        <form id="pwd-change-form" class="form-stack" novalidate>
          <div class="form-group">
            <label class="form-label" for="pwd-current">رمز عبور فعلی</label>
            <input type="password" id="pwd-current" class="form-control" autocomplete="current-password" />
            <span class="field-error" id="pwd-current-error"></span>
          </div>

          <div class="form-row-2">
            <div class="form-group">
              <label class="form-label" for="pwd-new">رمز عبور جدید</label>
              <input type="password" id="pwd-new" class="form-control" autocomplete="new-password" placeholder="حداقل ۸ کاراکتر" />
              <span class="field-hint" id="pwd-new-strength">قدرت رمز عبور</span>
              <span class="field-error" id="pwd-new-error"></span>
            </div>
            <div class="form-group">
              <label class="form-label" for="pwd-confirm">تکرار رمز عبور جدید</label>
              <input type="password" id="pwd-confirm" class="form-control" autocomplete="new-password" />
              <span class="field-error" id="pwd-confirm-error"></span>
            </div>
          </div>

          <div>
            <button type="submit" class="btn btn-primary" id="pwd-change-submit-btn">ثبت رمز عبور جدید</button>
          </div>
        </form>
      </section>
      </div>

      <aside class="form-stack">
        <div class="card">
          <h2 style="font-size:1.125rem;">وضعیت حساب</h2>
          <div class="info-list">
            <div class="info-list-row">
              <span class="info-list-label">نقش حساب</span>
              <span>${escapeHtml(roleLabels[user.role] || 'کاربر')}</span>
            </div>
            <div class="info-list-row">
              <span class="info-list-label">شهر پیش‌فرض</span>
              <span>${escapeHtml(user.city || 'مشهد')}</span>
            </div>
            <div class="info-list-row">
              <span class="info-list-label">تاریخ عضویت</span>
              <span class="tabular-nums">${escapeHtml(user.createdAtJalali || '—')}</span>
            </div>
          </div>
        </div>

        <div class="card">
          <h2 style="font-size:1.125rem;">حریم خصوصی و داده‌های شخصی</h2>
          <p style="font-size:0.875rem;color:var(--text-muted);">
            می‌توانید یک نسخه JSON از اطلاعات شخصی ذخیره‌شده خود دریافت کنید. حذف دائمی حساب در مرحله بعدی تکمیل می‌شود.
          </p>
          <div class="form-stack" style="gap:0.75rem;">
            <button type="button" class="btn btn-secondary" id="export-data-btn">دریافت نسخه اطلاعات شخصی (JSON)</button>
            <button type="button" class="btn btn-danger" id="delete-account-btn">درخواست حذف حساب</button>
          </div>
        </div>
      </aside>
    </div>
  `;

  const form = document.getElementById('profile-form');
  const firstEl = document.getElementById('prof-first-name');
  const lastEl = document.getElementById('prof-last-name');
  const emailEl = document.getElementById('prof-email');
  const bioEl = document.getElementById('prof-bio');
  const saveBtn = document.getElementById('prof-save-btn');
  const alertEl = document.getElementById('profile-alert');
  const avatarInput = document.getElementById('profile-avatar-input');
  const avatarPreview = document.getElementById('profile-avatar-preview');
  const avatarHint = document.getElementById('profile-avatar-hint');

  form?.addEventListener('input', () => {
    isDirty = true;
  });

  const bindAvatarClearButton = (btn) => {
    btn?.addEventListener('click', async () => {
      if (!backendMode) {
        if (avatarPreview) avatarPreview.textContent = (user.firstName || 'ک')[0];
        showToast({ type: 'info', message: 'در نسخه آزمایشی تغییری روی سرور ثبت نشد.' });
        return;
      }

      const ok = await confirmDialog({
        title: 'حذف تصویر پروفایل',
        message: 'آیا می‌خواهید تصویر فعلی پروفایل خود را حذف کنید؟',
        confirmLabel: 'حذف تصویر',
        cancelLabel: 'انصراف',
        danger: true,
      });
      if (!ok) return;

      setButtonLoading(btn, true, 'در حال حذف...');
      try {
        const res = await deleteUserAvatar();
        if (res.user) user = setCachedUser(res.user);
        if (avatarPreview) avatarPreview.innerHTML = renderAvatarInner(user);
        btn.remove();
        showToast({ type: 'success', message: res.detail });
      } catch (error) {
        showToast({ type: 'error', message: error?.message || 'حذف تصویر پروفایل ممکن نشد.' });
      } finally {
        setButtonLoading(btn, false);
      }
    });
  };

  avatarInput?.addEventListener('change', async () => {
    const file = avatarInput.files?.[0];
    if (!file) return;
    avatarInput.value = '';

    if (!backendMode) {
      if (avatarHint) {
        avatarHint.textContent = `فایل «${file.name}» در نسخه آزمایشی روی سرور بارگذاری نمی‌شود.`;
      }
      showToast({
        type: 'info',
        message: 'در نسخه آزمایشی امکان بارگذاری تصویر روی سرور وجود ندارد.',
      });
      return;
    }

    if (file.size > 5 * 1024 * 1024) {
      const msg = 'حجم تصویر پروفایل نباید بیشتر از ۵ مگابایت باشد.';
      if (avatarHint) avatarHint.textContent = msg;
      showToast({ type: 'error', message: msg });
      return;
    }

    if (avatarHint) avatarHint.textContent = 'در حال بارگذاری تصویر پروفایل...';
    avatarInput.disabled = true;
    try {
      const res = await uploadUserAvatar(file);
      if (res.user) user = setCachedUser(res.user);
      if (avatarPreview) avatarPreview.innerHTML = renderAvatarInner(user);
      if (avatarHint) avatarHint.textContent = res.detail || 'تصویر پروفایل با موفقیت به‌روزرسانی شد.';
      showToast({ type: 'success', message: res.detail || 'تصویر پروفایل به‌روزرسانی شد.' });
      if (user.avatar && !document.getElementById('profile-avatar-clear')) {
        const clearBtn = document.createElement('button');
        clearBtn.type = 'button';
        clearBtn.id = 'profile-avatar-clear';
        clearBtn.className = 'btn btn-ghost btn-sm';
        clearBtn.textContent = 'حذف تصویر';
        avatarInput.parentElement?.appendChild(clearBtn);
        bindAvatarClearButton(clearBtn);
      }
    } catch (error) {
      const message = error?.message || 'بارگذاری تصویر پروفایل ناموفق بود.';
      if (avatarHint) avatarHint.textContent = message;
      showToast({ type: error?.status === 501 ? 'info' : 'error', message });
    } finally {
      avatarInput.disabled = false;
    }
  });

  bindAvatarClearButton(document.getElementById('profile-avatar-clear'));

  setupUnsavedChangesGuard({
    isDirty: () => isDirty,
    confirmLeave: () =>
      confirmDialog({
        title: 'تغییرات ذخیره‌نشده',
        message: 'تغییرات شما ذخیره نشده‌اند. آیا می‌خواهید بدون ذخیره از صفحه خارج شوید؟',
        confirmLabel: 'خروج بدون ذخیره',
        cancelLabel: 'ماندن در صفحه',
        danger: true,
        closeOnEscape: false,
      }),
  });

  let savingProfile = false;
  form?.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (savingProfile) return;

    const fn = validateRequiredText(firstEl?.value, 'نام', 2, 50);
    const ln = validateRequiredText(lastEl?.value, 'نام خانوادگی', 2, 50);
    const emailRaw = String(emailEl?.value || '').trim();
    const em = validateEmail(emailRaw, false);
    const bioRaw = String(bioEl?.value || '').trim();

    document.getElementById('prof-first-error').textContent = fn.valid ? '' : fn.message;
    document.getElementById('prof-last-error').textContent = ln.valid ? '' : ln.message;
    document.getElementById('prof-email-error').textContent = em.valid ? '' : em.message;
    const bioErr = document.getElementById('prof-bio-error');
    const bioValid = bioRaw.length <= 500;
    if (bioErr) bioErr.textContent = bioValid ? '' : 'اطلاعات تکمیلی نباید بیشتر از ۵۰۰ کاراکتر باشد.';

    if (!fn.valid || !ln.valid || !em.valid || !bioValid) return;

    if (!backendMode) {
      if (alertEl) {
        alertEl.className = 'form-alert is-info';
        alertEl.textContent = 'اطلاعات معتبر است، اما چون با حساب واقعی وارد نشده‌اید روی سرور ذخیره نشد.';
        alertEl.hidden = false;
      }
      isDirty = false;
      return;
    }

    savingProfile = true;
    setButtonLoading(saveBtn, true, 'در حال ذخیره...');
    if (alertEl) alertEl.hidden = true;

    try {
      const res = await updateUserProfile({
        firstName: fn.normalized,
        lastName: ln.normalized,
        email: em.normalized,
        bio: bioRaw,
      });
      if (res.user) {
        user = setCachedUser(res.user);
        if (firstEl) firstEl.value = user.firstName;
        if (lastEl) lastEl.value = user.lastName;
        if (emailEl) emailEl.value = user.email || '';
        if (bioEl) bioEl.value = user.bio || '';
        if (avatarPreview) avatarPreview.innerHTML = renderAvatarInner(user);
      }
      isDirty = false;
      if (alertEl) {
        alertEl.className = 'form-alert is-success';
        alertEl.textContent = res.detail;
        alertEl.hidden = false;
      }
      showToast({ type: 'success', message: 'اطلاعات پروفایل با موفقیت ذخیره شد.' });
    } catch (error) {
      if (alertEl) {
        alertEl.className = `form-alert ${error?.status === 0 ? 'is-info' : 'is-error'}`;
        alertEl.textContent = error?.message || 'ذخیره تغییرات پروفایل ممکن نشد.';
        alertEl.hidden = false;
      }
      if (error?.detail?.field === 'email') {
        const emailErr = document.getElementById('prof-email-error');
        if (emailErr) emailErr.textContent = error.message;
      }
    } finally {
      savingProfile = false;
      setButtonLoading(saveBtn, false);
    }
  });

  document.getElementById('export-data-btn')?.addEventListener('click', async (event) => {
    const btn = event.currentTarget;
    setButtonLoading(btn, true, 'در حال آماده‌سازی...');
    try {
      const data = backendMode ? await exportUserProfileData() : exportCurrentUserData();
      if (!data) return;
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `sportlink-personal-data-${user.id}.json`;
      a.click();
      URL.revokeObjectURL(url);
      showToast({ type: 'success', message: 'فایل اطلاعات شخصی دانلود شد.' });
    } catch (error) {
      showToast({ type: 'error', message: error?.message || 'دریافت خروجی اطلاعات ممکن نشد.' });
    } finally {
      setButtonLoading(btn, false);
    }
  });

  document.getElementById('delete-account-btn')?.addEventListener('click', async () => {
    await confirmDialog({
      title: 'درخواست حذف حساب کاربری',
      message: 'در این مرحله سرویس حذف دائمی حساب فعال نیست؛ برای غیرفعال‌سازی حساب با پشتیبانی SPORTLINK تماس بگیرید.',
      confirmLabel: 'متوجه شدم',
      cancelLabel: 'بستن',
      danger: true,
      closeOnEscape: true,
    });
  });

  // Password Change form wired to POST /api/auth/password/change/
  const pwdForm = document.getElementById('pwd-change-form');
  const pwdCurrentEl = document.getElementById('pwd-current');
  const pwdNewEl = document.getElementById('pwd-new');
  const pwdConfirmEl = document.getElementById('pwd-confirm');
  const pwdStrengthEl = document.getElementById('pwd-new-strength');
  const pwdAlertEl = document.getElementById('pwd-change-alert');
  const pwdSubmitBtn = document.getElementById('pwd-change-submit-btn');
  let pwdBusy = false;

  pwdNewEl?.addEventListener('input', () => {
    const ev = evaluatePasswordStrength(pwdNewEl.value);
    if (pwdStrengthEl) {
      pwdStrengthEl.textContent = ev.score === 0 ? 'قدرت رمز عبور' : `قدرت رمز: ${ev.label}`;
    }
  });

  pwdForm?.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (pwdBusy) return;

    const currentErr = document.getElementById('pwd-current-error');
    const newErr = document.getElementById('pwd-new-error');
    const confirmErr = document.getElementById('pwd-confirm-error');
    if (currentErr) currentErr.textContent = '';
    if (newErr) newErr.textContent = '';
    if (confirmErr) confirmErr.textContent = '';
    if (pwdAlertEl) pwdAlertEl.hidden = true;
    pwdCurrentEl?.classList.remove('is-invalid');
    pwdNewEl?.classList.remove('is-invalid');
    pwdConfirmEl?.classList.remove('is-invalid');

    const currentPwd = pwdCurrentEl?.value || '';
    const newPwd = pwdNewEl?.value || '';
    const confirmPwd = pwdConfirmEl?.value || '';

    let hasError = false;
    if (!currentPwd) {
      if (currentErr) currentErr.textContent = 'رمز عبور فعلی را وارد کنید.';
      pwdCurrentEl?.classList.add('is-invalid');
      hasError = true;
    }

    const strength = evaluatePasswordStrength(newPwd);
    if (!strength.valid) {
      if (newErr) newErr.textContent = strength.message;
      pwdNewEl?.classList.add('is-invalid');
      hasError = true;
    } else if (newPwd === currentPwd) {
      if (newErr) newErr.textContent = 'رمز عبور جدید باید با رمز عبور فعلی متفاوت باشد.';
      pwdNewEl?.classList.add('is-invalid');
      hasError = true;
    }

    if (newPwd !== confirmPwd) {
      if (confirmErr) confirmErr.textContent = 'تکرار رمز عبور با رمز جدید مطابقت ندارد.';
      pwdConfirmEl?.classList.add('is-invalid');
      hasError = true;
    }

    if (hasError) return;

    pwdBusy = true;
    setButtonLoading(pwdSubmitBtn, true, 'در حال ذخیره...');
    try {
      const res = await changePassword({ currentPassword: currentPwd, newPassword: newPwd });
      if (!res.ok) {
        if (pwdAlertEl) {
          pwdAlertEl.className = `form-alert ${res.status === 0 ? 'is-info' : 'is-error'}`;
          pwdAlertEl.textContent = res.message;
          pwdAlertEl.hidden = false;
        }
        return;
      }

      pwdForm.reset();
      if (pwdStrengthEl) pwdStrengthEl.textContent = 'قدرت رمز عبور';
      if (pwdAlertEl) {
        pwdAlertEl.className = 'form-alert is-success';
        pwdAlertEl.textContent = res.message;
        pwdAlertEl.hidden = false;
      }
      showToast({ type: 'success', message: 'رمز عبور با موفقیت تغییر یافت.' });
    } finally {
      pwdBusy = false;
      setButtonLoading(pwdSubmitBtn, false);
    }
  });
}
