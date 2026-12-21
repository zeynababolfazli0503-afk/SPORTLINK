import { Outlet } from 'react-router-dom';
import { Footer } from './Footer';
import { Header } from './Header';
import { LoadingBar } from '../ui/LoadingBar';
import { NetworkBanner } from '../ui/NetworkBanner';

export function SiteLayout() {
  return (
    <>
      <a href="#main-content" className="skip-link">
        رفتن به محتوای اصلی
      </a>
      <LoadingBar />
      <NetworkBanner />
      <Header />
      <main id="main-content">
        <Outlet />
      </main>
      <Footer />
    </>
  );
}
