import { Link } from 'react-router-dom';

export function ForbiddenPage() {
  return (
    <div className="container error-page-box">
      <div className="error-code tabular-nums">403</div>
      <h1>دسترسی غیرمجاز</h1>
      <p style={{ color: 'var(--text-muted)', maxWidth: '48ch' }}>
        حساب کاربری فعلی شما مجوز ورود به این پنل مدیریتی را ندارد.
      </p>
      <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', justifyContent: 'center' }}>
        <Link to="/" className="btn btn-primary">
          بازگشت به صفحه اصلی
        </Link>
        <a href="/pages/login.html" className="btn btn-secondary">
          ورود با حساب مجاز
        </a>
      </div>
    </div>
  );
}
