import { useEffect, useRef, useState } from 'react';
import { Link, NavLink, useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { useModal } from '../../context/ModalContext';
import { useToast } from '../../context/ToastContext';

const LEGACY_NAV_LINKS = [
  { href: '/index.html', label: 'صفحه اصلی (فعلی)' },
  { href: '/pages/clubs.html', label: 'باشگاه‌ها' },
  { href: '/pages/sports.html', label: 'رشته‌های ورزشی' },
  { href: '/pages/contact.html', label: 'تماس با ما' },
];

export function Header() {
  const { user, isAdmin, isManager, logout } = useAuth();
  const { confirmDialog } = useModal();
  const { showToast } = useToast();
  const navigate = useNavigate();

  const [menuOpen, setMenuOpen] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const menuWrapRef = useRef<HTMLDivElement | null>(null);
  const drawerCloseRef = useRef<HTMLButtonElement | null>(null);
  const drawerOpenRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!menuOpen) return;
    const handleClickOutside = (event: MouseEvent) => {
      if (menuWrapRef.current && !menuWrapRef.current.contains(event.target as Node)) {
        setMenuOpen(false);
      }
    };
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMenuOpen(false);
    };
    document.addEventListener('click', handleClickOutside);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('click', handleClickOutside);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [menuOpen]);

  useEffect(() => {
    if (!drawerOpen) return;
    drawerCloseRef.current?.focus();
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setDrawerOpen(false);
        drawerOpenRef.current?.focus();
      }
    };
    document.addEventListener('keydown', handleEscape);
    return () => document.removeEventListener('keydown', handleEscape);
  }, [drawerOpen]);

  const roleLabel =
    user?.role === 'super_admin'
      ? 'مدیر ارشد پلتفرم'
      : user?.role === 'sub_admin'
        ? 'مدیر فرعی پلتفرم'
        : user?.role === 'manager'
          ? 'مدیر باشگاه'
          : 'کاربر عضو';

  const handleLogoutClick = async () => {
    setMenuOpen(false);
    setDrawerOpen(false);
    const confirmed = await confirmDialog({
      title: 'خروج از حساب کاربری',
      message: 'آیا مطمئن هستید که می‌خواهید از حساب کاربری خود خارج شوید؟',
      confirmLabel: 'خروج',
      cancelLabel: 'انصراف',
      danger: true,
      closeOnEscape: true,
    });
    if (!confirmed) return;

    const result = await logout();
    if (!result.ok) {
      showToast({
        type: 'error',
        message: result.message || 'خروج ممکن نشد. لطفاً دوباره تلاش کنید.',
      });
      return;
    }
    showToast({ type: 'info', message: 'با موفقیت از حساب کاربری خارج شدید.' });
    navigate('/');
  };

  return (
    <>
      <header className="site-header">
        <div className="container header-inner">
          <Link to="/" className="brand-wordmark brand-logo-link" aria-label="SPORTLINK صفحه اصلی React">
            <span className="brand-wordmark" dir="ltr">
              <span>SPORT</span>
              <span style={{ color: 'var(--accent-gold)' }}>LINK</span>
            </span>
            <span className="brand-logo-frame">
              <img
                src="/assets/sportlink-logo.png"
                alt="SPORTLINK"
                className="brand-logo"
                width={40}
                height={40}
              />
            </span>
          </Link>

          <nav className="header-nav" aria-label="ناوبری اصلی">
            <NavLink to="/" end className={({ isActive }) => `nav-link ${isActive ? 'is-active' : ''}`}>
              زیرساخت React
            </NavLink>
            <NavLink to="/terms" className={({ isActive }) => `nav-link ${isActive ? 'is-active' : ''}`}>
              قوانین
            </NavLink>
            {LEGACY_NAV_LINKS.map((link) => (
              <a key={link.href} href={link.href} className="nav-link">
                {link.label}
              </a>
            ))}
          </nav>

          <div className="header-actions">
            <a href="/pages/notifications.html" className="bell-link" aria-label="اعلان‌ها">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" />
                <path d="M13.73 21a2 2 0 0 1-3.46 0" />
              </svg>
            </a>

            {!user ? (
              <a href="/pages/login.html" className="btn btn-primary btn-sm desktop-only">
                ورود / ثبت‌نام
              </a>
            ) : (
              <div className="user-menu-wrap desktop-only" ref={menuWrapRef}>
                <button
                  type="button"
                  className="user-menu-trigger"
                  aria-expanded={menuOpen}
                  aria-haspopup="true"
                  onClick={() => setMenuOpen((prev) => !prev)}
                >
                  <span className="user-avatar-chip">
                    {user.avatarUrl ? (
                      <img src={user.avatarUrl} alt={user.firstName} />
                    ) : (
                      user.firstName?.[0] || 'ک'
                    )}
                  </span>
                  <span>
                    {user.firstName} {user.lastName}
                  </span>
                </button>
                <div className="dropdown-menu" hidden={!menuOpen}>
                  <div className="dropdown-header">
                    <span className="dropdown-header-name">
                      {user.firstName} {user.lastName}
                    </span>
                    <span className="dropdown-header-role">{roleLabel}</span>
                  </div>
                  <a href="/pages/profile.html" className="dropdown-item">
                    پروفایل من
                  </a>
                  <a href="/pages/favorites.html" className="dropdown-item">
                    علاقه‌مندی‌ها
                  </a>
                  <a href="/pages/compare.html" className="dropdown-item">
                    مقایسه مجموعه‌ها
                  </a>
                  <a href="/pages/management-request.html" className="dropdown-item">
                    درخواست مدیریت مجموعه
                  </a>
                  {isManager ? (
                    <a href="/pages/manager-dashboard.html" className="dropdown-item">
                      پنل مدیر باشگاه
                    </a>
                  ) : null}
                  {isAdmin ? (
                    <a href="/pages/admin-dashboard.html" className="dropdown-item">
                      پنل مدیریت اصلی
                    </a>
                  ) : null}
                  <button type="button" className="dropdown-item is-danger" onClick={() => void handleLogoutClick()}>
                    خروج
                  </button>
                </div>
              </div>
            )}

            <button
              ref={drawerOpenRef}
              type="button"
              className="mobile-menu-toggle"
              aria-label="باز کردن منو"
              aria-expanded={drawerOpen}
              onClick={() => setDrawerOpen(true)}
            >
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                <line x1="3" y1="6" x2="21" y2="6" />
                <line x1="3" y1="12" x2="21" y2="12" />
                <line x1="3" y1="18" x2="21" y2="18" />
              </svg>
            </button>
          </div>
        </div>
      </header>

      <div
        className="drawer-backdrop"
        hidden={!drawerOpen}
        onClick={() => setDrawerOpen(false)}
      />
      <aside className="mobile-drawer" aria-label="منوی موبایل" hidden={!drawerOpen}>
        <div className="drawer-top">
          <Link to="/" className="brand-wordmark brand-logo-link" onClick={() => setDrawerOpen(false)}>
            <span className="brand-wordmark" dir="ltr">
              <span>SPORT</span>
              <span style={{ color: 'var(--accent-gold)' }}>LINK</span>
            </span>
            <span className="brand-logo-frame">
              <img
                src="/assets/sportlink-logo.png"
                alt="SPORTLINK"
                className="brand-logo"
                width={40}
                height={40}
              />
            </span>
          </Link>
          <button
            ref={drawerCloseRef}
            type="button"
            className="btn-icon"
            aria-label="بستن منو"
            onClick={() => {
              setDrawerOpen(false);
              drawerOpenRef.current?.focus();
            }}
          >
            ✕
          </button>
        </div>
        <nav className="drawer-links" aria-label="لینک‌های موبایل">
          <NavLink to="/" end className="drawer-link" onClick={() => setDrawerOpen(false)}>
            زیرساخت React
          </NavLink>
          <NavLink to="/terms" className="drawer-link" onClick={() => setDrawerOpen(false)}>
            قوانین
          </NavLink>
          <NavLink to="/403" className="drawer-link" onClick={() => setDrawerOpen(false)}>
            صفحه 403
          </NavLink>
          <NavLink to="/404" className="drawer-link" onClick={() => setDrawerOpen(false)}>
            صفحه 404
          </NavLink>
          <NavLink to="/error" className="drawer-link" onClick={() => setDrawerOpen(false)}>
            صفحه خطا
          </NavLink>
          {LEGACY_NAV_LINKS.map((link) => (
            <a key={link.href} href={link.href} className="drawer-link">
              {link.label}
            </a>
          ))}
          {user ? (
            <button
              type="button"
              className="btn btn-danger"
              style={{ marginTop: '8px' }}
              onClick={() => void handleLogoutClick()}
            >
              خروج از حساب
            </button>
          ) : (
            <a href="/pages/login.html" className="btn btn-primary" style={{ marginTop: '8px' }}>
              ورود / ثبت‌نام
            </a>
          )}
        </nav>
      </aside>
    </>
  );
}
