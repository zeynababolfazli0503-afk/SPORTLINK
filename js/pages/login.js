/**
 * SPORTLINK — Login Page Controller
 * - Login via mobile or email + password
 * - Password visibility toggle
 * - Non-enumerating error message
 * - Loading state & double-submit protection
 * - Forgot password modal
 * - Redirect back to requested URL after login
 */

import {
  loginWithCredentials,
  loginWithOtp,
  requestLoginOtp,
  requestPasswordResetOtp,
  verifyPasswordResetOtp,
  resetPasswordWithOtp,
  loginAsDemoAccount,
  getCurrentUser,
  DEMO_AUTH_ENABLED,
} from '../auth.js';
import {
  validateIdentifier,
  validateIranianMobile,
  validateOtpCode,
  evaluatePasswordStrength,
} from '../validation.js';
import { getQueryParam } from '../router.js';
import { openModal, showToast, setButtonLoading, getSafeInternalHref } from '../components/ui.js';

function getSafeRedirectUrl() {
  const raw = getQueryParam('redirect', '');
  return getSafeInternalHref(raw) || '/pages/profile.html';
}

export function initLoginPage() {
  if (getCurrentUser()) {
    window.location.href = getSafeRedirectUrl();
    return;
  }

  const form = document.getElementById('login-form');
  const identifierInput = document.getElementById('login-identifier');
  const passwordInput = document.getElementById('login-password');
  const togglePwdBtn = document.getElementById('login-toggle-pwd');
  const submitBtn = document.getElementById('login-submit-btn');
  const formAlert = document.getElementById('login-form-alert');
  const idError = document.getElementById('login-identifier-error');
  const pwdError = document.getElementById('login-password-error');
  const expiredBanner = document.getElementById('session-expired-alert');

  if (getQueryParam('expired', '') === '1' && expiredBanner) {
    expiredBanner.hidden = false;
  }

  togglePwdBtn?.addEventListener('click', () => {
    if (!passwordInput) return;
    const isHidden = passwordInput.type === 'password';
    passwordInput.type = isHidden ? 'text' : 'password';
    togglePwdBtn.setAttribute('aria-label', isHidden ? 'مخفی کردن رمز عبور' : 'نمایش رمز عبور');
    togglePwdBtn.textContent = isHidden ? 'مخفی' : 'نمایش';
  });

  let submitting = false;

  form?.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (submitting) return;

    if (idError) idError.textContent = '';
    if (pwdError) pwdError.textContent = '';
    if (formAlert) formAlert.hidden = true;
    identifierInput?.classList.remove('is-invalid');
    passwordInput?.classList.remove('is-invalid');

    const idVal = identifierInput?.value || '';
    const pwdVal = passwordInput?.value || '';

    const idCheck = validateIdentifier(idVal);
    if (!idCheck.valid) {
      if (idError) idError.textContent = idCheck.message;
      identifierInput?.classList.add('is-invalid');
      identifierInput?.focus();
      return;
    }

    if (!pwdVal) {
      if (pwdError) pwdError.textContent = 'رمز عبور را وارد کنید.';
      passwordInput?.classList.add('is-invalid');
      passwordInput?.focus();
      return;
    }

    submitting = true;
    setButtonLoading(submitBtn, true, 'در حال بررسی...');

    try {
      const res = await loginWithCredentials(idVal, pwdVal);
      submitting = false;
      setButtonLoading(submitBtn, false);

      if (!res.ok) {
        if (formAlert) {
          formAlert.className = `form-alert ${res.field === 'unavailable' ? 'is-info' : 'is-error'}`;
          formAlert.textContent = res.message;
          formAlert.hidden = false;
        }
        return;
      }

      showToast({ type: 'success', message: `${res.user.firstName} عزیز، خوش آمدید.` });
      window.setTimeout(() => {
        window.location.href = getSafeRedirectUrl();
      }, 300);
    } catch {
      submitting = false;
      setButtonLoading(submitBtn, false);
      if (formAlert) {
        formAlert.className = 'form-alert is-error';
        formAlert.textContent = 'خطای شبکه در ارتباط با سرور.';
        formAlert.hidden = false;
      }
    }
  });

  // Tab switching: Password login <-> OTP login
  const tabPassword = document.getElementById('login-tab-password');
  const tabOtp = document.getElementById('login-tab-otp');
  const otpForm = document.getElementById('otp-login-form');
  const otpStep1 = document.getElementById('otp-login-step1');
  const otpStep2 = document.getElementById('otp-login-step2');
  const otpMobileInput = document.getElementById('otp-login-mobile');
  const otpMobileError = document.getElementById('otp-login-mobile-error');
  const otpTargetMobile = document.getElementById('otp-login-target-mobile');
  const otpCodeInput = document.getElementById('otp-login-code');
  const otpCodeError = document.getElementById('otp-login-code-error');
  const otpBackBtn = document.getElementById('otp-login-back-btn');
  const otpResendBtn = document.getElementById('otp-login-resend-btn');
  const otpSubmitBtn = document.getElementById('otp-login-submit-btn');

  let otpPhase = 1;
  let otpActiveMobile = '';
  let otpBusy = false;
  let otpResendSeconds = 0;
  let otpResendTimer = null;

  function showFormAlert(type, message) {
    if (!formAlert) return;
    formAlert.className = `form-alert ${type || 'is-error'}`.trim();
    formAlert.textContent = message;
    formAlert.hidden = false;
  }

  function clearOtpTimer() {
    if (otpResendTimer) {
      clearInterval(otpResendTimer);
      otpResendTimer = null;
    }
  }

  function updateOtpResendButton() {
    if (!otpResendBtn) return;
    if (otpResendSeconds > 0) {
      otpResendBtn.disabled = true;
      otpResendBtn.textContent = `ارسال مجدد (${otpResendSeconds} ثانیه)`;
    } else {
      otpResendBtn.disabled = false;
      otpResendBtn.textContent = 'ارسال مجدد کد';
    }
  }

  function startOtpCountdown(seconds) {
    clearOtpTimer();
    otpResendSeconds = Math.max(0, Number(seconds) || 60);
    updateOtpResendButton();
    if (otpResendSeconds <= 0) return;
    otpResendTimer = window.setInterval(() => {
      otpResendSeconds -= 1;
      if (otpResendSeconds <= 0) {
        otpResendSeconds = 0;
        clearOtpTimer();
      }
      updateOtpResendButton();
    }, 1000);
  }

  function switchLoginMode(mode) {
    const isOtp = mode === 'otp';
    if (formAlert) formAlert.hidden = true;
    if (form) form.hidden = isOtp;
    if (otpForm) otpForm.hidden = !isOtp;

    if (tabPassword) {
      tabPassword.className = isOtp ? 'btn btn-secondary btn-sm' : 'btn btn-primary btn-sm';
      tabPassword.setAttribute('aria-selected', String(!isOtp));
    }
    if (tabOtp) {
      tabOtp.className = isOtp ? 'btn btn-primary btn-sm' : 'btn btn-secondary btn-sm';
      tabOtp.setAttribute('aria-selected', String(isOtp));
    }
    if (isOtp) {
      (otpPhase === 1 ? otpMobileInput : otpCodeInput)?.focus();
    } else {
      identifierInput?.focus();
    }
  }

  tabPassword?.addEventListener('click', () => switchLoginMode('password'));
  tabOtp?.addEventListener('click', () => switchLoginMode('otp'));

  otpBackBtn?.addEventListener('click', () => {
    otpPhase = 1;
    clearOtpTimer();
    if (otpStep1) otpStep1.hidden = false;
    if (otpStep2) otpStep2.hidden = true;
    if (otpCodeInput) otpCodeInput.value = '';
    if (otpCodeError) otpCodeError.textContent = '';
    if (otpSubmitBtn) otpSubmitBtn.textContent = 'دریافت کد تأیید';
    if (formAlert) formAlert.hidden = true;
    otpMobileInput?.focus();
  });

  otpResendBtn?.addEventListener('click', async () => {
    if (otpBusy || !otpActiveMobile || otpResendSeconds > 0) return;
    otpBusy = true;
    setButtonLoading(otpResendBtn, true, 'در حال ارسال...');
    try {
      const res = await requestLoginOtp(otpActiveMobile);
      if (!res.ok) {
        showFormAlert('is-error', res.message);
        return;
      }
      startOtpCountdown(res.data?.resend_after_seconds || 60);
      showFormAlert('is-info', res.data?.detail || 'در صورت معتبر بودن اطلاعات، کد تأیید جدید ارسال خواهد شد.');
    } finally {
      otpBusy = false;
      setButtonLoading(otpResendBtn, false);
      updateOtpResendButton();
    }
  });

  otpForm?.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (otpBusy) return;
    if (formAlert) formAlert.hidden = true;
    if (otpMobileError) otpMobileError.textContent = '';
    if (otpCodeError) otpCodeError.textContent = '';
    otpMobileInput?.classList.remove('is-invalid');
    otpCodeInput?.classList.remove('is-invalid');

    if (otpPhase === 1) {
      const mobileCheck = validateIranianMobile(otpMobileInput?.value || '');
      if (!mobileCheck.valid) {
        if (otpMobileError) otpMobileError.textContent = mobileCheck.message;
        otpMobileInput?.classList.add('is-invalid');
        otpMobileInput?.focus();
        return;
      }

      otpBusy = true;
      setButtonLoading(otpSubmitBtn, true, 'در حال ارسال کد...');
      try {
        const res = await requestLoginOtp(mobileCheck.normalized);
        if (!res.ok) {
          showFormAlert(res.status === 0 ? 'is-info' : 'is-error', res.message);
          return;
        }
        otpActiveMobile = mobileCheck.normalized;
        otpPhase = 2;
        if (otpTargetMobile) otpTargetMobile.textContent = otpActiveMobile;
        if (otpStep1) otpStep1.hidden = true;
        if (otpStep2) otpStep2.hidden = false;
        if (otpCodeInput) otpCodeInput.value = '';
        if (otpSubmitBtn) otpSubmitBtn.textContent = 'تأیید و ورود';
        startOtpCountdown(res.data?.resend_after_seconds || 60);
        showFormAlert('is-info', res.data?.detail || 'در صورت معتبر بودن اطلاعات، کد تأیید ارسال خواهد شد.');
        otpCodeInput?.focus();
      } finally {
        otpBusy = false;
        setButtonLoading(otpSubmitBtn, false);
        if (otpSubmitBtn) {
          otpSubmitBtn.textContent = otpPhase === 2 ? 'تأیید و ورود' : 'دریافت کد تأیید';
        }
      }
      return;
    }

    const codeCheck = validateOtpCode(otpCodeInput?.value || '');
    if (!codeCheck.valid) {
      if (otpCodeError) otpCodeError.textContent = codeCheck.message;
      otpCodeInput?.classList.add('is-invalid');
      otpCodeInput?.focus();
      return;
    }

    otpBusy = true;
    setButtonLoading(otpSubmitBtn, true, 'در حال بررسی...');
    try {
      const res = await loginWithOtp(otpActiveMobile, codeCheck.normalized);
      if (!res.ok) {
        showFormAlert(res.status === 0 ? 'is-info' : 'is-error', res.message);
        return;
      }
      clearOtpTimer();
      showToast({ type: 'success', message: `${res.user.firstName} عزیز، خوش آمدید.` });
      window.setTimeout(() => {
        window.location.href = getSafeRedirectUrl();
      }, 300);
    } finally {
      otpBusy = false;
      setButtonLoading(otpSubmitBtn, false);
    }
  });

  // Forgot password modal (3-step OTP reset with non-enumerating responses)
  document.getElementById('forgot-password-btn')?.addEventListener('click', () => {
    let resetMobile = '';
    let verificationToken = '';
    let modalBusy = false;

    const { dialog, close } = openModal({
      title: 'بازیابی رمز عبور',
      bodyHtml: `
        <div class="form-stack">
          <div id="forgot-alert" class="form-alert" hidden></div>

          <form id="forgot-step1-form" class="form-stack" novalidate>
            <p style="margin:0;color:var(--text-muted);font-size:0.9rem;">
              شماره موبایل ثبت‌شده خود را وارد کنید. در صورت وجود حساب فعال، کد تأیید ۶ رقمی ارسال خواهد شد.
            </p>
            <div class="form-group">
              <label class="form-label" for="forgot-mobile">شماره موبایل</label>
              <input type="tel" id="forgot-mobile" class="form-control tabular-nums" inputmode="numeric" placeholder="09151234567" />
              <span class="field-error" id="forgot-mobile-error"></span>
            </div>
            <div class="modal-actions" style="margin-top:0;">
              <button type="button" class="btn btn-ghost" data-forgot-cancel>انصراف</button>
              <button type="submit" class="btn btn-primary" id="forgot-step1-submit">ارسال کد تأیید</button>
            </div>
          </form>

          <form id="forgot-step2-form" class="form-stack" novalidate hidden>
            <p style="margin:0;color:var(--text-muted);font-size:0.9rem;">
              کد ۶ رقمی ارسال‌شده به
              <strong class="tabular-nums" id="forgot-target-mobile"></strong>
              را وارد کنید.
            </p>
            <div class="form-group">
              <label class="form-label" for="forgot-otp-code">کد تأیید</label>
              <input
                type="text"
                id="forgot-otp-code"
                class="form-control tabular-nums"
                inputmode="numeric"
                autocomplete="one-time-code"
                maxlength="6"
                placeholder="------"
                style="text-align:center;letter-spacing:0.4rem;font-size:1.1rem;"
              />
              <span class="field-error" id="forgot-otp-error"></span>
            </div>
            <div class="modal-actions" style="margin-top:0;">
              <button type="button" class="btn btn-ghost" id="forgot-back-step1">تغییر شماره</button>
              <button type="submit" class="btn btn-primary" id="forgot-step2-submit">تأیید کد</button>
            </div>
          </form>

          <form id="forgot-step3-form" class="form-stack" novalidate hidden>
            <p style="margin:0;color:var(--text-muted);font-size:0.9rem;">
              رمز عبور جدید را وارد کنید. پس از تغییر رمز، تمام نشست‌های قبلی باطل می‌شوند.
            </p>
            <div class="form-group">
              <label class="form-label" for="forgot-new-password">رمز عبور جدید</label>
              <input type="password" id="forgot-new-password" class="form-control" autocomplete="new-password" placeholder="حداقل ۸ کاراکتر" />
              <span class="field-hint" id="forgot-strength-text">قدرت رمز عبور</span>
              <span class="field-error" id="forgot-new-password-error"></span>
            </div>
            <div class="form-group">
              <label class="form-label" for="forgot-confirm-password">تکرار رمز عبور جدید</label>
              <input type="password" id="forgot-confirm-password" class="form-control" autocomplete="new-password" placeholder="تکرار رمز عبور" />
              <span class="field-error" id="forgot-confirm-password-error"></span>
            </div>
            <div class="modal-actions" style="margin-top:0;">
              <button type="button" class="btn btn-ghost" data-forgot-cancel>انصراف</button>
              <button type="submit" class="btn btn-primary" id="forgot-step3-submit">ثبت رمز جدید</button>
            </div>
          </form>
        </div>
      `,
    });

    const alertEl = dialog.querySelector('#forgot-alert');
    const step1Form = dialog.querySelector('#forgot-step1-form');
    const step2Form = dialog.querySelector('#forgot-step2-form');
    const step3Form = dialog.querySelector('#forgot-step3-form');

    function setForgotAlert(type, message) {
      if (!alertEl) return;
      alertEl.className = `form-alert ${type || 'is-error'}`.trim();
      alertEl.textContent = message;
      alertEl.hidden = false;
    }

    function clearForgotAlert() {
      if (!alertEl) return;
      alertEl.hidden = true;
      alertEl.textContent = '';
    }

    dialog.querySelectorAll('[data-forgot-cancel]').forEach((btn) => {
      btn.addEventListener('click', close);
    });

    dialog.querySelector('#forgot-back-step1')?.addEventListener('click', () => {
      clearForgotAlert();
      if (step1Form) step1Form.hidden = false;
      if (step2Form) step2Form.hidden = true;
      verificationToken = '';
      dialog.querySelector('#forgot-mobile')?.focus();
    });

    const newPwdInput = dialog.querySelector('#forgot-new-password');
    const strengthText = dialog.querySelector('#forgot-strength-text');
    newPwdInput?.addEventListener('input', () => {
      const ev = evaluatePasswordStrength(newPwdInput.value);
      if (strengthText) {
        strengthText.textContent = ev.score === 0 ? 'قدرت رمز عبور' : `قدرت رمز: ${ev.label}`;
      }
    });

    step1Form?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      if (modalBusy) return;
      clearForgotAlert();
      const input = dialog.querySelector('#forgot-mobile');
      const errEl = dialog.querySelector('#forgot-mobile-error');
      const submit = dialog.querySelector('#forgot-step1-submit');
      if (errEl) errEl.textContent = '';
      input?.classList.remove('is-invalid');

      const check = validateIranianMobile(input?.value || '');
      if (!check.valid) {
        if (errEl) errEl.textContent = check.message;
        input?.classList.add('is-invalid');
        return;
      }

      modalBusy = true;
      setButtonLoading(submit, true, 'در حال ارسال...');
      try {
        const res = await requestPasswordResetOtp(check.normalized);
        if (!res.ok) {
          setForgotAlert(res.status === 0 ? 'is-info' : 'is-error', res.message);
          return;
        }
        resetMobile = check.normalized;
        const target = dialog.querySelector('#forgot-target-mobile');
        if (target) target.textContent = resetMobile;
        step1Form.hidden = true;
        if (step2Form) step2Form.hidden = false;
        setForgotAlert('is-info', res.data?.detail || 'در صورت معتبر بودن اطلاعات، کد تأیید ارسال خواهد شد.');
        dialog.querySelector('#forgot-otp-code')?.focus();
      } finally {
        modalBusy = false;
        setButtonLoading(submit, false);
      }
    });

    step2Form?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      if (modalBusy) return;
      clearForgotAlert();
      const input = dialog.querySelector('#forgot-otp-code');
      const errEl = dialog.querySelector('#forgot-otp-error');
      const submit = dialog.querySelector('#forgot-step2-submit');
      if (errEl) errEl.textContent = '';
      input?.classList.remove('is-invalid');

      const check = validateOtpCode(input?.value || '');
      if (!check.valid) {
        if (errEl) errEl.textContent = check.message;
        input?.classList.add('is-invalid');
        return;
      }

      modalBusy = true;
      setButtonLoading(submit, true, 'در حال بررسی...');
      try {
        const res = await verifyPasswordResetOtp(resetMobile, check.normalized);
        if (!res.ok) {
          setForgotAlert(res.status === 0 ? 'is-info' : 'is-error', res.message);
          return;
        }
        const token = res.data?.verification_token || '';
        if (!token) {
          setForgotAlert('is-error', 'پاسخ نامعتبر از سرور دریافت شد.');
          return;
        }
        verificationToken = token;
        step2Form.hidden = true;
        if (step3Form) step3Form.hidden = false;
        clearForgotAlert();
        dialog.querySelector('#forgot-new-password')?.focus();
      } finally {
        modalBusy = false;
        setButtonLoading(submit, false);
      }
    });

    step3Form?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      if (modalBusy) return;
      clearForgotAlert();
      const pwdEl = dialog.querySelector('#forgot-new-password');
      const confirmEl = dialog.querySelector('#forgot-confirm-password');
      const pwdErr = dialog.querySelector('#forgot-new-password-error');
      const confirmErr = dialog.querySelector('#forgot-confirm-password-error');
      const submit = dialog.querySelector('#forgot-step3-submit');
      if (pwdErr) pwdErr.textContent = '';
      if (confirmErr) confirmErr.textContent = '';
      pwdEl?.classList.remove('is-invalid');
      confirmEl?.classList.remove('is-invalid');

      const strength = evaluatePasswordStrength(pwdEl?.value || '');
      if (!strength.valid) {
        if (pwdErr) pwdErr.textContent = strength.message;
        pwdEl?.classList.add('is-invalid');
        return;
      }
      if ((pwdEl?.value || '') !== (confirmEl?.value || '')) {
        if (confirmErr) confirmErr.textContent = 'تکرار رمز عبور با رمز جدید مطابقت ندارد.';
        confirmEl?.classList.add('is-invalid');
        return;
      }

      modalBusy = true;
      setButtonLoading(submit, true, 'در حال ثبت...');
      try {
        const res = await resetPasswordWithOtp({
          mobile: resetMobile,
          verificationToken,
          newPassword: pwdEl.value,
        });
        if (!res.ok) {
          setForgotAlert(res.status === 0 ? 'is-info' : 'is-error', res.message);
          return;
        }
        verificationToken = '';
        close();
        showToast({ type: 'success', message: res.message });
        switchLoginMode('password');
        if (identifierInput && resetMobile) identifierInput.value = resetMobile;
        passwordInput?.focus();
      } finally {
        modalBusy = false;
        setButtonLoading(submit, false);
      }
    });
  });

  // Demo quick role switchers — development builds only.
  // The panel is created at runtime; DEMO_AUTH_ENABLED folds to false in
  // production, so no demo markup or handlers exist in the production output.
  if (DEMO_AUTH_ENABLED) {
    const authCard = document.querySelector('.auth-card');
    if (authCard) {
      const demoPanel = document.createElement('div');
      demoPanel.id = 'demo-login-panel';
      demoPanel.style.cssText = 'margin-top:2rem;padding-top:1.25rem;border-top:1px solid var(--border-subtle);';
      demoPanel.innerHTML = `
        <div style="font-size:0.8125rem;color:var(--text-muted);margin-bottom:0.75rem;">
          ورود سریع آزمایشی فقط در محیط توسعه (شبیهسازی فرانتاند بدون سرور):
        </div>
        <div style="display:flex;gap:0.5rem;flex-wrap:wrap;">
          <button type="button" class="btn btn-secondary btn-sm js-demo-login-btn" data-user-id="user-member-1">کاربر عادی</button>
          <button type="button" class="btn btn-secondary btn-sm js-demo-login-btn" data-user-id="user-manager-1">مدیر باشگاه</button>
          <button type="button" class="btn btn-secondary btn-sm js-demo-login-btn" data-user-id="user-subadmin-1">مدیر فرعی</button>
          <button type="button" class="btn btn-secondary btn-sm js-demo-login-btn" data-user-id="user-superadmin-1">Super Admin</button>
        </div>
      `;
      authCard.appendChild(demoPanel);
      demoPanel.querySelectorAll('.js-demo-login-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
          const res = loginAsDemoAccount(btn.dataset.userId);
          if (res.ok) {
            // showToast escapes the message itself; no manual escaping needed here.
            showToast({ type: 'success', message: `ورود آزمایشی با نقش ${res.user.firstName} ${res.user.lastName}` });
            window.setTimeout(() => {
              window.location.href = getSafeRedirectUrl();
            }, 300);
          } else if (res.message) {
            showToast({ type: 'error', message: res.message });
          }
        });
      });
    }
  }
}
