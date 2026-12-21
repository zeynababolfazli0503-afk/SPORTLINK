import { apiRequestWithMeta } from './client';
import { toJalaliDate } from '../lib/date';
import { ApiError } from '../types/api';
import type {
  ApiUserPayload,
  AuthActionResult,
  AuthUser,
  SessionStatusResponse,
} from '../types/auth';

const AUTH_BASE = '/api/auth';

export function normalizeApiUser(user: ApiUserPayload): AuthUser {
  const cityName =
    user.city && typeof user.city === 'object' ? user.city.name : (user.city ?? '');
  const cityId =
    user.city && typeof user.city === 'object' ? user.city.id : null;
  const firstName = user.first_name ?? '';
  const lastName = user.last_name ?? '';

  return {
    id: user.id,
    firstName,
    lastName,
    fullName: user.full_name || `${firstName} ${lastName}`.trim(),
    email: user.email ?? '',
    mobile: user.mobile ?? '',
    role: user.role,
    city: cityName,
    cityId,
    bio: user.bio ?? '',
    avatar: user.avatar_url ?? '',
    avatarUrl: user.avatar_url ?? '',
    notificationSoundEnabled: Boolean(user.notification_sound_enabled),
    isActive: user.is_active ?? true,
    isStaff: Boolean(user.is_staff),
    isSuperuser: Boolean(user.is_superuser),
    adminPermissions: Array.isArray(user.admin_permissions) ? user.admin_permissions : [],
    managedClubId: user.managed_club_id ?? null,
    createdAt: user.created_at ?? null,
    createdAtJalali: toJalaliDate(user.created_at),
  };
}

export interface SessionCheckOutcome {
  user: AuthUser | null;
  isDevStub: boolean;
  checked: boolean;
  error: ApiError | null;
}

export async function fetchSessionStatus(): Promise<SessionCheckOutcome> {
  try {
    const result = await apiRequestWithMeta<SessionStatusResponse>(`${AUTH_BASE}/session/`, {
      method: 'GET',
      includeCsrf: false,
      retries: 1,
      retryDelayMs: 150,
    });
    const user =
      result.data.authenticated && result.data.user
        ? normalizeApiUser(result.data.user)
        : null;
    return {
      user,
      isDevStub: result.isDevStub,
      checked: true,
      error: null,
    };
  } catch (error) {
    const apiError =
      error instanceof ApiError
        ? error
        : new ApiError('بررسی نشست کاربری ممکن نشد.', { code: 'session_check_failed', cause: error });
    return {
      user: null,
      isDevStub: apiError.isDevStub,
      checked: false,
      error: apiError,
    };
  }
}

export async function logoutFromBackend(): Promise<AuthActionResult<null>> {
  try {
    const result = await apiRequestWithMeta<{ detail?: string }>(`${AUTH_BASE}/logout/`, {
      method: 'POST',
      includeCsrf: true,
      retries: 0,
    });
    return {
      ok: true,
      data: null,
      message: result.data?.detail || 'خروج با موفقیت انجام شد.',
      isDevStub: result.isDevStub,
    };
  } catch (error) {
    const apiError =
      error instanceof ApiError
        ? error
        : new ApiError('خروج از حساب کاربری ممکن نشد.', { code: 'logout_failed', cause: error });
    return {
      ok: false,
      message: apiError.message,
      code: apiError.code,
      status: apiError.status,
      isDevStub: apiError.isDevStub,
    };
  }
}

export function isAdminRole(user: AuthUser | null): boolean {
  return Boolean(user && (user.role === 'super_admin' || user.role === 'sub_admin'));
}

export function isManagerRole(user: AuthUser | null): boolean {
  return Boolean(user && user.role === 'manager' && user.managedClubId);
}
