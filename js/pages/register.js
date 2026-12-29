/**
 * SPORTLINK — Registration Page Controller
 * - Real flow: request OTP -> verify OTP -> register -> authenticated session
 * - Development-only LocalStorage fallback when the catalog API mode is disabled
 * - Never logs or persists passwords or OTP codes
 */

import {
  validateRequiredText,
  validateEmail,
  validateIranianMobile,
  evaluatePasswordStrength,
  validateOtpCode,
} from '../validation.js';
import {
  getCurrentUser,
  registerDemoUser,
  registerWithOtp,
  requestRegistrationOtp,
  verifyRegistrationOtp,
} from '../auth.js';
import { showToast, setButtonLoading } from '../components/ui.js';

const DEMO_OTP = '482910';
const API_CLUBS_ENABLED = import.meta.env?.VITE_USE_API_CLUBS === 'true';
const DEMO_REGISTRATION_ENABLED = Boolean(import.meta.env?.DEV) && !API_CLUBS_ENABLED;

function setAlert(el, type, message) {
  if (!el) return;
  el.className = `form-alert ${type || 'is-error'}`.trim();
  el.textContent = message;
  el.hidden = false;
}

function clearAlert(el) {
  if (!el) return;
  el.hidden = true;
  el.textContent = '';
  el.className = 'form-alert';
}

export function initRegisterPage() {
  if (getCurrentUser()) {
    window.location.href = '/pages/profile.html';
    return;
  }

  const step1Form = document.getElementById('register-form');
  const step2Form = document.getElementById('otp-verify-form');
  const formAlert = document.getElementById('register-form-alert');
  const registerDemoNote = document.getElementById('register-demo-note');
  const otpDemoNote = document.getElementById('otp-demo-note');
  const otpAlert = document.getElementById('otp-alert');

  const firstNameEl = document.getElementById('reg-first-name');
  const lastNameEl = document.getElementById('reg-last-name');
  const emailEl = document.getElementById('reg-email');
  const mobileEl = document.getElementById('reg-mobile');
  const passwordEl = document.getElementById('reg-password');
  const termsEl = document.getElementById('reg-terms');
  const togglePwdBtn = document.getElementById('reg-toggle-pwd');
  const submitBtn = document.getElementById('reg-submit-btn');

  const otpInput = document.getElementById('otp-code-input');
  const otpError = document.getElementById('otp-code-error');
  const otpSubmitBtn = document.getElementById('otp-submit-btn');
  const otpBackBtn = document.getElementById('otp-back-btn');
  const otpResendBtn = document.getElementById('otp-resend-btn');
  const otpTargetMobile = document.getElementById('otp-target-mobile');

  const strengthText = document.getElementById('pwd-strength-label');
  const strengthSegs = document.querySelectorAll('#pwd-strength-bars .strength-seg');

  let pendingUserData = null;
  let verificationToken = null;
  let submitting = false;
  let resendSeconds = 0;
  let resendTimer = null;

  if (DEMO_REGISTRATION_ENABLED && registerDemoNote) {
    registerDemoNote.hidden = false;
  }

  togglePwdBtn?.addEventListener('click', () => {
    if (!passwordEl) return;
    const isHidden = passwordEl.type === 'password';
    passwordEl.type = isHidden ? 'text' : 'password';
    togglePwdBtn.setAttribute('aria-label', isHidden ? 'مخفی کردن رمز عبور' : 'نمایش رمز عبور');
    togglePwdBtn.textContent = isHidden ? 'مخفی' : 'نمایش';
  });

  passwordEl?.addEventListener('input', () => {
    const evalRes = evaluatePasswordStrength(passwordEl.value);
    if (strengthText) {
      strengthText.textContent = evalRes.score === 0 ? 'قدرت رمز عبور' : `قدرت رمز: ${evalRes.label}`;
    }
    strengthSegs.forEach((seg, idx) => {
      seg.className = 'strength-seg';
      if (idx < evalRes.score) {
        seg.classList.add(`is-${evalRes.level}`);
      }
    });
  });

  function clearFieldError(inputEl, errorId) {
    inputEl?.classList.remove('is-invalid');
    const err = document.getElementById(errorId);
    if (err) err.textContent = '';
  }

  function setFieldError(inputEl, errorId, msg) {
    inputEl?.classList.add('is-invalid');
    const err = document.getElementById(errorId);
    if (err) err.textContent = msg;
  }

  function stopResendTimer() {
    if (resendTimer) {
      clearInterval(resendTimer);
      resendTimer = null;
    }
  }

  function updateResendButton() {
    if (!otpResendBtn) return;
    if (resendSeconds > 0) {
      otpResendBtn.disabled = true;
      otpResendBtn.textContent = `در حال انتظار (${resendSeconds} ثانیه)`;
    } else {
      otpResendBtn.disabled = false;
      otpResendBtn.textContent = 'ارسال مجدد کد';
    }
  }

  function startResendCountdown(seconds) {
    stopResendTimer();
    resendSeconds = Math.max(0, Number(seconds) || 0);
    updateResendButton();
    if (resendSeconds <= 0) return;

    resendTimer = setInterval(() => {
      resendSeconds = Math.max(0, resendSeconds - 1);
      updateResendButton();
      if (resendSeconds === 0) stopResendTimer();
    }, 1000);
  }

  function showStep1() {
    if (step2Form) step2Form.hidden = true;
    if (step1Form) step1Form.hidden = false;
    if (otpError) otpError.textContent = '';
    clearAlert(otpAlert);
  }

  function showStep2() {
    if (step1Form) step1Form.hidden = true;
    if (!step2Form) return;
    step2Form.hidden = false;
    if (otpDemoNote) otpDemoNote.hidden = !DEMO_REGISTRATION_ENABLED;
    if (registerDemoNote) registerDemoNote.hidden = !DEMO_REGISTRATION_ENABLED;
    if (otpTargetMobile) otpTargetMobile.textContent = pendingUserData?.mobile || '';
    if (otpInput) otpInput.value = '';
    if (otpError) otpError.textContent = '';
    clearAlert(otpAlert);
    otpInput?.focus();
  }

  function populateStep1() {
    if (!pendingUserData) return;
    if (firstNameEl) firstNameEl.value = pendingUserData.firstName;
    if (lastNameEl) lastNameEl.value = pendingUserData.lastName;
    if (emailEl) emailEl.value = pendingUserData.email;
    if (mobileEl) mobileEl.value = pendingUserData.mobile;
  }

  async function requestOtp() {
    if (!pendingUserData || submitting) return;
    submitting = true;
    setButtonLoading(submitBtn, true, 'در حال ارسال کد...');

    try {
      const res = await requestRegistrationOtp(pendingUserData.mobile);
      if (!res.ok) {
        setAlert(formAlert, res.status === 0 || res.status === 501 ? 'is-info' : 'is-error', res.message);
        return;
      }

      clearAlert(formAlert);
      verificationToken = null;
      startResendCountdown(res.data?.resend_after_seconds ?? 60);
      showStep2();
      const notice = res.data?.detail || 'در صورت معتبر بودن اطلاعات، کد تأیید ارسال خواهد شد.';
      setAlert(otpAlert, 'is-info', notice);
      showToast({ type: 'info', message: notice });
    } catch {
      setAlert(formAlert, 'is-error', 'خطای شبکه در ارتباط با سرور.');
    } finally {
      submitting = false;
      setButtonLoading(submitBtn, false);
    }
  }

  async function submitOtp() {
    if (!pendingUserData || submitting) return;

    const check = validateOtpCode(otpInput?.value || '');
    if (!check.valid) {
      if (otpError) otpError.textContent = check.message;
      otpInput?.classList.add('is-invalid');
      return;
    }

    if (otpError) otpError.textContent = '';
    otpInput?.classList.remove('is-invalid');
    clearAlert(otpAlert);

    if (DEMO_REGISTRATION_ENABLED) {
      if (otpInput.value.trim() !== DEMO_OTP) {
        if (otpError) otpError.textContent = 'کد آزمایشی نادرست است.';
        otpInput?.classList.add('is-invalid');
        return;
      }

      const result = registerDemoUser({
        firstName: pendingUserData.firstName,
        lastName: pendingUserData.lastName,
        email: pendingUserData.email,
        mobile: pendingUserData.mobile,
      });
      if (!result.ok) {
        setAlert(otpAlert, 'is-error', result.message);
        return;
      }

      window.location.href = '/pages/profile.html';
      return;
    }

    submitting = true;
    setButtonLoading(otpSubmitBtn, true, 'در حال تأیید...');

    try {
      let token = verificationToken;
      if (!token) {
        const verified = await verifyRegistrationOtp(pendingUserData.mobile, check.normalized);
        if (!verified.ok) {
          setAlert(otpAlert, verified.status === 0 || verified.status === 501 ? 'is-info' : 'is-error', verified.message);
          return;
        }
        token = verified.data?.verification_token || '';
        if (!token) {
          setAlert(otpAlert, 'is-error', 'پاسخ نامعتبر از سرور دریافت شد.');
          return;
        }
        verificationToken = token;
      }

      const registered = await registerWithOtp({
        firstName: pendingUserData.firstName,
        lastName: pendingUserData.lastName,
        email: pendingUserData.email,
        mobile: pendingUserData.mobile,
        password: pendingUserData.password,
        verificationToken: token,
      });

      if (!registered.ok) {
        setAlert(otpAlert, registered.status === 0 || registered.status === 501 ? 'is-info' : 'is-error', registered.message);
        if (
          registered.code === 'mobile_already_exists' ||
          registered.code === 'email_already_exists' ||
          registered.code === 'otp_invalid' ||
          registered.code === 'otp_expired' ||
          registered.code === 'invalid_verification_token' ||
          registered.code === 'verification_token_expired'
        ) {
          verificationToken = null;
          startResendCountdown(60);
        }
        return;
      }

      stopResendTimer();
      pendingUserData = null;
      verificationToken = null;
      window.location.href = '/pages/profile.html';
    } catch {
      setAlert(otpAlert, 'is-error', 'خطای شبکه در ارتباط با سرور.');
    } finally {
      submitting = false;
      setButtonLoading(otpSubmitBtn, false);
    }
  }

  step1Form?.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (submitting) return;
    clearAlert(formAlert);

    clearFieldError(firstNameEl, 'reg-first-name-error');
    clearFieldError(lastNameEl, 'reg-last-name-error');
    clearFieldError(emailEl, 'reg-email-error');
    clearFieldError(mobileEl, 'reg-mobile-error');
    clearFieldError(passwordEl, 'reg-password-error');
    const termsErr = document.getElementById('reg-terms-error');
    if (termsErr) termsErr.textContent = '';

    const fn = validateRequiredText(firstNameEl?.value, 'نام', 2, 50);
    const ln = validateRequiredText(lastNameEl?.value, 'نام خانوادگی', 2, 50);
    const em = validateEmail(emailEl?.value, false);
    const mob = validateIranianMobile(mobileEl?.value);
    const pw = evaluatePasswordStrength(passwordEl?.value);

    let hasError = false;
    if (!fn.valid) { setFieldError(firstNameEl, 'reg-first-name-error', fn.message); hasError = true; }
    if (!ln.valid) { setFieldError(lastNameEl, 'reg-last-name-error', ln.message); hasError = true; }
    if (!em.valid) { setFieldError(emailEl, 'reg-email-error', em.message); hasError = true; }
    if (!mob.valid) { setFieldError(mobileEl, 'reg-mobile-error', mob.message); hasError = true; }
    if (!pw.valid) { setFieldError(passwordEl, 'reg-password-error', pw.message); hasError = true; }
    if (!termsEl?.checked) {
      if (termsErr) termsErr.textContent = 'پذیرش قوانین و سیاست حفظ حریم خصوصی الزامی است.';
      hasError = true;
    }

    if (hasError) return;

    pendingUserData = {
      firstName: fn.value,
      lastName: ln.value,
      email: em.normalized,
      mobile: mob.normalized,
      password: passwordEl.value,
    };

    if (DEMO_REGISTRATION_ENABLED) {
      startResendCountdown(0);
      showStep2();
      return;
    }

    await requestOtp();
  });

  otpBackBtn?.addEventListener('click', () => {
    verificationToken = null;
    populateStep1();
    showStep1();
  });

  otpResendBtn?.addEventListener('click', async () => {
    if (!pendingUserData || submitting || resendSeconds > 0) return;
    submitting = true;
    setButtonLoading(otpResendBtn, true, 'در حال ارسال...');

    try {
      const res = await requestRegistrationOtp(pendingUserData.mobile);
      if (!res.ok) {
        setAlert(otpAlert, res.status === 0 || res.status === 501 ? 'is-info' : 'is-error', res.message);
        return;
      }

      verificationToken = null;
      if (otpInput) otpInput.value = '';
      if (otpError) otpError.textContent = '';
      otpInput?.classList.remove('is-invalid');
      clearAlert(otpAlert);
      startResendCountdown(res.data?.resend_after_seconds ?? 60);
      setAlert(otpAlert, 'is-info', res.data?.detail || 'در صورت معتبر بودن اطلاعات، کد جدید ارسال خواهد شد.');
    } catch {
      setAlert(otpAlert, 'is-error', 'خطای شبکه در ارتباط با سرور.');
    } finally {
      submitting = false;
      setButtonLoading(otpResendBtn, false);
    }
  });

  step2Form?.addEventListener('submit', (e) => {
    e.preventDefault();
    void submitOtp();
  });
}