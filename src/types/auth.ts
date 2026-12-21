export type UserRole = 'user' | 'manager' | 'sub_admin' | 'super_admin';

export interface CityRef {
  id: number | string;
  name: string;
  slug?: string;
}

export interface ApiUserPayload {
  id: string;
  first_name?: string;
  last_name?: string;
  full_name?: string;
  email?: string | null;
  mobile?: string | null;
  role: UserRole;
  city?: CityRef | string | null;
  bio?: string;
  avatar_url?: string | null;
  notification_sound_enabled?: boolean;
  is_active?: boolean;
  is_staff?: boolean;
  is_superuser?: boolean;
  admin_permissions?: string[];
  managed_club_id?: string | null;
  created_at?: string | null;
}

export interface AuthUser {
  id: string;
  firstName: string;
  lastName: string;
  fullName: string;
  email: string;
  mobile: string;
  role: UserRole;
  city: string;
  cityId: number | string | null;
  bio: string;
  avatar: string;
  avatarUrl: string;
  notificationSoundEnabled: boolean;
  isActive: boolean;
  isStaff: boolean;
  isSuperuser: boolean;
  adminPermissions: string[];
  managedClubId: string | null;
  createdAt: string | null;
  createdAtJalali: string;
}

export interface SessionStatusResponse {
  authenticated: boolean;
  user: ApiUserPayload | null;
}

export interface AuthActionResult<T = AuthUser> {
  ok: boolean;
  user?: T;
  data?: T;
  message?: string;
  code?: string;
  status?: number;
  isDevStub?: boolean;
}
