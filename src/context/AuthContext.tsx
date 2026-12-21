import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import {
  fetchSessionStatus,
  isAdminRole,
  isManagerRole,
  logoutFromBackend,
} from '../api/authApi';
import type { AuthActionResult, AuthUser } from '../types/auth';

export interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  checked: boolean;
  isDevStub: boolean;
  sessionError: string | null;
  isAdmin: boolean;
  isManager: boolean;
  refreshSession: () => Promise<AuthUser | null>;
  logout: () => Promise<AuthActionResult<null>>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [checked, setChecked] = useState(false);
  const [isDevStub, setIsDevStub] = useState(false);
  const [sessionError, setSessionError] = useState<string | null>(null);

  const refreshSession = useCallback(async () => {
    setLoading(true);
    const outcome = await fetchSessionStatus();
    setUser(outcome.user);
    setChecked(outcome.checked);
    setIsDevStub(outcome.isDevStub);
    setSessionError(outcome.error?.message ?? null);
    setLoading(false);
    return outcome.user;
  }, []);

  useEffect(() => {
    void refreshSession();
  }, [refreshSession]);

  const logout = useCallback(async (): Promise<AuthActionResult<null>> => {
    const result = await logoutFromBackend();
    if (result.isDevStub) {
      setIsDevStub(true);
    }
    setUser(null);
    if (!result.ok) {
      setChecked(false);
    } else {
      setChecked(true);
    }
    return result;
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      loading,
      checked,
      isDevStub,
      sessionError,
      isAdmin: isAdminRole(user),
      isManager: isManagerRole(user),
      refreshSession,
      logout,
    }),
    [user, loading, checked, isDevStub, sessionError, refreshSession, logout]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return ctx;
}
