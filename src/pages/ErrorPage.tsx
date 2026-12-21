import { Link } from 'react-router-dom';

export function ErrorPage() {
  return (
    <div className="container error-page-box">
      <div className="error-code">خطا</div>
      <h1>در بارگذاری اطلاعات مشکلی پیش آمد.</h1>
      <p style={{ color: 'var(--text-muted)', maxWidth: '48ch' }}>
        لطفاً اتصال اینترنت خود را بررسی کنید و دوباره تلاش نمایید یا به صفحه اصلی بازگردید.
      </p>
      <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', justifyContent: 'center' }}>
        <Link to="/" className="btn btn-primary">
          بازگشت به صفحه اصلی
        </Link>
        <button type="button" className="btn btn-secondary" onClick={() => window.location.reload()}>
          تلاش مجدد
        </button>
      </div>
    </div>
  );
}
