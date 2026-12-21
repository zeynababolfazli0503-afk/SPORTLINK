import { HashRouter, Route, Routes } from 'react-router-dom';
import { ErrorBoundary } from './components/guards/ErrorBoundary';
import { SiteLayout } from './components/layout/SiteLayout';
import { AuthProvider } from './context/AuthContext';
import { ModalProvider } from './context/ModalContext';
import { ToastProvider } from './context/ToastContext';
import { ErrorPage } from './pages/ErrorPage';
import { ForbiddenPage } from './pages/ForbiddenPage';
import { NotFoundPage } from './pages/NotFoundPage';
import { PhaseOneIndexPage } from './pages/PhaseOneIndexPage';
import { TermsPage } from './pages/TermsPage';

export function App() {
  return (
    <HashRouter>
      <ErrorBoundary>
        <ToastProvider>
          <ModalProvider>
            <AuthProvider>
              <Routes>
                <Route element={<SiteLayout />}>
                  <Route index element={<PhaseOneIndexPage />} />
                  <Route path="/terms" element={<TermsPage />} />
                  <Route path="/403" element={<ForbiddenPage />} />
                  <Route path="/404" element={<NotFoundPage />} />
                  <Route path="/error" element={<ErrorPage />} />
                  <Route path="*" element={<NotFoundPage />} />
                </Route>
              </Routes>
            </AuthProvider>
          </ModalProvider>
        </ToastProvider>
      </ErrorBoundary>
    </HashRouter>
  );
}
