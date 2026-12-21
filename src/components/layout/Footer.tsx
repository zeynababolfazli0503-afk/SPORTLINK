import { Link } from 'react-router-dom';

export function Footer() {
  return (
    <footer className="site-footer">
      <div className="container">
        <div className="footer-grid">
          <div>
            <div className="brand-wordmark" style={{ marginBottom: '0.5rem' }} dir="ltr">
              <span>SPORT</span>
              <span style={{ color: 'var(--accent-gold)' }}>LINK</span>
            </div>
            <p
              className="en-wordmark"
              style={{
                fontSize: '0.8125rem',
                letterSpacing: '0.12em',
                color: 'var(--accent-gold)',
                marginBottom: '0.75rem',
              }}
            >
              CONNECT. MOVE. GROW.
            </p>
            <p style={{ fontSize: '0.875rem', color: 'var(--text-muted)', maxWidth: '34ch' }}>
              مرجع معرفی، جست‌وجو و مقایسه باشگاه‌ها و مجموعه‌های ورزشی شهر مشهد.
            </p>
          </div>

          <div>
            <h3 className="footer-heading">کشف مجموعه‌ها</h3>
            <ul className="footer-links">
              <li>
                <a href="/pages/clubs.html">دایرکتوری باشگاه‌های مشهد</a>
              </li>
              <li>
                <a href="/pages/sports.html">رشته‌های ورزشی (۳۵ رشته)</a>
              </li>
              <li>
                <a href="/pages/compare.html">مقایسه باشگاه‌ها</a>
              </li>
              <li>
                <a href="/pages/favorites.html">علاقه‌مندی‌های من</a>
              </li>
            </ul>
          </div>

          <div>
            <h3 className="footer-heading">صاحبان باشگاه و پشتیبانی</h3>
            <ul className="footer-links">
              <li>
                <a href="/pages/management-request.html">درخواست مدیریت مجموعه</a>
              </li>
              <li>
                <a href="/pages/report.html">گزارش مشکل اطلاعات</a>
              </li>
              <li>
                <a href="/pages/contact.html">تماس با SPORTLINK</a>
              </li>
              <li>
                <Link to="/terms">قوانین و حفظ حریم خصوصی</Link>
              </li>
            </ul>
          </div>

          <div>
            <h3 className="footer-heading">ارتباط رسمی</h3>
            <ul className="footer-links">
              <li>منطقه فعالیت فعلی: مشهد، ایران</li>
              <li>
                ایمیل: <span className="en-wordmark">info-placeholder@sportlink.ir</span>
              </li>
              <li>تلفن: ۰۵۱-۰۰۰۰۰۰۰۰ (پلیسهولدر)</li>
              <li>
                شبکه‌های اجتماعی: <span className="en-wordmark">@sportlink.ir</span>
              </li>
            </ul>
          </div>
        </div>

        <div className="footer-bottom">
          <span>© ۱۴۰۵ SPORTLINK — تمامی حقوق محفوظ است.</span>
          <span>منطقه زمانی Asia/Tehran · زیرساخت React 19 (فاز ۱)</span>
        </div>
      </div>
    </footer>
  );
}
