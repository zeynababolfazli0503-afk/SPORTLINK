import { Link } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';

export function PhaseOneIndexPage() {
  const { user, loading, isDevStub, checked, sessionError } = useAuth();

  const authSummary = loading
    ? 'در حال بررسی نشست از /api/auth/session/...'
    : user
      ? `واردشده با حساب ${user.fullName || user.mobile || user.email}`
      : isDevStub
        ? 'پاسخ محلی Dev Stub دریافت شد (X-Sportlink-Dev-Stub: 1) — Backend واقعی Django متصل نیست.'
        : checked
          ? 'نشست فعال نیست (پاسخ واقعی از Backend).'
          : sessionError || 'بررسی نشست انجام نشد.';

  return (
    <>
      <section className="page-intro">
        <div className="container">
          <span className="hero-slogan en-wordmark">SPORTLINK · REACT 19 FOUNDATION</span>
          <h1>زیرساخت فاز ۱ مهاجرت به React 19</h1>
          <p>
            این مسیر (<code>react.html</code>) صرفاً برای اجرای مستقل اسکلت React با <code>HashRouter</code> در کنار ۲۰ صفحه فعلی ایجاد شده است و هیچ‌یک از صفحات اصلی قدیمی حذف یا جایگزین نشده‌اند.
          </p>
        </div>
      </section>

      <div className="container section">
        <div className="grid-2" style={{ gap: '1.25rem' }}>
          <section className="card form-stack">
            <h2 style={{ fontSize: '1.15rem', margin: 0 }}>وضعیت اتصال نشست احراز هویت</h2>
            <p style={{ margin: 0, color: 'var(--gray-light)', fontSize: '0.9375rem' }}>
              {authSummary}
            </p>
            <p style={{ margin: 0, color: 'var(--text-muted)', fontSize: '0.85rem' }}>
              مسیریابی داخلی با <strong>HashRouter</strong> انجام می‌شود تا با فایل‌های قدیمی <code>index.html</code> و <code>/pages/*.html</code> تداخل نداشته باشد.
            </p>
          </section>

          <section className="card form-stack">
            <h2 style={{ fontSize: '1.15rem', margin: 0 }}>صفحات آماده در فاز ۱</h2>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.6rem' }}>
              <Link to="/terms" className="btn btn-secondary btn-sm">
                قوانین و حریم خصوصی
              </Link>
              <Link to="/403" className="btn btn-secondary btn-sm">
                صفحه 403
              </Link>
              <Link to="/404" className="btn btn-secondary btn-sm">
                صفحه 404
              </Link>
              <Link to="/error" className="btn btn-secondary btn-sm">
                صفحه خطا
              </Link>
            </div>
            <div style={{ paddingTop: '0.75rem', borderTop: '1px solid var(--border-subtle)' }}>
              <a href="/index.html" className="btn btn-primary btn-sm">
                بازگشت به نسخه فعلی (index.html)
              </a>
            </div>
          </section>
        </div>
      </div>
    </>
  );
}
