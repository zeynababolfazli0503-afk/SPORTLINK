import { Component, type ErrorInfo, type ReactNode } from 'react';
import { Link } from 'react-router-dom';

interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  hasError: boolean;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  public state: ErrorBoundaryState = { hasError: false };

  public static getDerivedStateFromError(): ErrorBoundaryState {
    return { hasError: true };
  }

  public componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('React ErrorBoundary caught an error:', error, info);
  }

  public render(): ReactNode {
    if (!this.state.hasError) {
      return this.props.children;
    }

    return (
      <main id="main-content">
        <div className="container error-page-box">
          <div className="error-code">خطا</div>
          <h1>در بارگذاری اطلاعات مشکلی پیش آمد.</h1>
          <p style={{ color: 'var(--text-muted)', maxWidth: '48ch' }}>
            لطفاً دوباره تلاش کنید یا به صفحه اصلی بازگردید.
          </p>
          <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', justifyContent: 'center' }}>
            <Link
              to="/"
              className="btn btn-primary"
              onClick={() => this.setState({ hasError: false })}
            >
              بازگشت به صفحه اصلی
            </Link>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => window.location.reload()}
            >
              تلاش مجدد
            </button>
          </div>
        </div>
      </main>
    );
  }
}
