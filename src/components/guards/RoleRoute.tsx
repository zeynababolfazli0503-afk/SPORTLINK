import type { ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import type { UserRole } from '../../types/auth';
import { StateBox } from '../ui/StateBox';

interface RoleRouteProps {
  allowedRoles: UserRole[];
  requireManagedClub?: boolean;
  children: ReactNode;
}

export function RoleRoute({
  allowedRoles,
  requireManagedClub = false,
  children,
}: RoleRouteProps) {
  const { user, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="container section">
        <StateBox title="در حال بررسی دسترسی..." description="لطفاً لحظه‌ای صبر کنید." />
      </div>
    );
  }

  if (!user) {
    const redirect = `${location.pathname}${location.search}${location.hash}`;
    return <Navigate to={`/login?redirect=${encodeURIComponent(redirect)}`} replace />;
  }

  const hasRole = allowedRoles.includes(user.role);
  const hasClubScope = !requireManagedClub || Boolean(user.managedClubId);

  if (!hasRole || !hasClubScope) {
    return <Navigate to="/403" replace />;
  }

  return <>{children}</>;
}
