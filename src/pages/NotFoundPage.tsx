import { Link } from 'react-router-dom';

export function NotFoundPage() {
  return (
    <div className="container error-page-box">
      <div className="error-code tabular-nums">404</div>
      <h1>صفحه موردنظر یافت نشد.</h1>
      <p style={{ color: 'var(--text-muted)', maxWidth: '48ch' }}>
        نشانی واردشده وجود ندارد یا ممکن است صفحه به مسیر دیگری منتقل شده باشد.
      </p>
      <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', justifyContent: 'center' }}>
        <Link to="/" className="btn btn-primary">
          بازگشت به صفحه اصلی
        </Link>
        <a href="/pages/clubs.html" className="btn btn-secondary">
          مشاهده باشگاه‌های مشهد
        </a>
      </div>
    </div>
  );
}
