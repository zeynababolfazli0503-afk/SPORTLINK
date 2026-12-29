/**
 * SPORTLINK Super Admin — Dedicated API Client
 * Reuses the existing Django backend, session cookies, and CSRF protection.
 * Never stores privileged tokens or state in localStorage.
 */

export class AdminApiError extends Error {
  constructor(message, { status = 0, code = 'api_error', detail = null } = {}) {
    super(message);
    this.name = 'AdminApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

let unauthorizedHandler = null;
export function onSessionExpired(fn) {
  unauthorizedHandler = fn;
}

function readCsrfCookie() {
  if (typeof document === 'undefined') return null;
  const match = document.cookie.match(/(?:^|; )sportlink_csrftoken=([^;]*)/);
  return match ? decodeURIComponent(match[1]) : null;
}

async function ensureCsrfToken() {
  let token = readCsrfCookie();
  if (token) return token;
  try {
    const res = await fetch('/api/auth/csrf/', {
      credentials: 'include',
      headers: { 'X-Requested-With': 'XMLHttpRequest' },
    });
    if (res.ok) token = readCsrfCookie();
  } catch {
    // caller handles error cleanly
  }
  return token || null;
}

function buildQuery(params) {
  const sp = new URLSearchParams();
  Object.entries(params || {}).forEach(([k, v]) => {
    if (v !== undefined && v !== null && String(v).trim() !== '') {
      sp.set(k, String(v));
    }
  });
  const text = sp.toString();
  return text ? `?${text}` : '';
}

export async function adminFetch(path, { method = 'GET', body, timeout = 12000, signal, skipAuthEvent = false } = {}) {
  const headers = { 'X-Requested-With': 'XMLHttpRequest' };
  if (method !== 'GET') {
    const csrf = await ensureCsrfToken();
    if (!csrf) {
      throw new AdminApiError('تأیید امنیتی (CSRF) در دسترس نیست. لطفاً صفحه را تازه‌سازی کنید.', {
        status: 0,
        code: 'csrf_unavailable',
      });
    }
    headers['X-CSRFToken'] = csrf;
  }
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  const onAbort = () => controller.abort(signal?.reason);
  if (signal) signal.addEventListener('abort', onAbort, { once: true });

  try {
    const response = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: 'include',
      signal: controller.signal,
    });

    const text = await response.text().catch(() => '');
    let payload = null;
    if (text) {
      try {
        payload = JSON.parse(text);
      } catch {
        payload = { detail: text };
      }
    }

    if (!response.ok) {
      const err = new AdminApiError(
        payload?.detail || payload?.message || `خطا در ارتباط با سرور (کد ${response.status})`,
        {
          status: response.status,
          code: payload?.code || `http_${response.status}`,
          detail: payload,
        }
      );
      if (response.status === 401 && !skipAuthEvent && typeof unauthorizedHandler === 'function') {
        unauthorizedHandler(err);
      }
      throw err;
    }

    return payload;
  } catch (err) {
    if (err instanceof AdminApiError) throw err;
    if (err?.name === 'AbortError') {
      throw new AdminApiError('زمان انتظار برای پاسخ سرور به پایان رسید.', { status: 0, code: 'timeout' });
    }
    throw new AdminApiError('اتصال به سرور برقرار نشد.', { status: 0, code: 'network_error' });
  } finally {
    clearTimeout(timer);
    if (signal) signal.removeEventListener('abort', onAbort);
  }
}

export const AdminApi = {
  // Auth
  session: () => adminFetch('/api/auth/session/', { skipAuthEvent: true }),
  login: (identifier, password) =>
    adminFetch('/api/auth/login/', { method: 'POST', body: { identifier, password }, skipAuthEvent: true }),
  logout: () => adminFetch('/api/auth/logout/', { method: 'POST', skipAuthEvent: true }),

  // Super Admin Overview & Analytics
  overview: () => adminFetch('/api/panel/super/overview/'),
  analytics: () => adminFetch('/api/panel/analytics/'),

  // Clubs
  listClubs: (params) => adminFetch(`/api/panel/super/clubs/${buildQuery(params)}`),
  getClub: (id) => adminFetch(`/api/panel/super/clubs/${encodeURIComponent(id)}/`),
  createClub: (payload) => adminFetch('/api/panel/clubs/', { method: 'POST', body: payload }),
  updateClub: (id, payload) =>
    adminFetch(`/api/panel/super/clubs/${encodeURIComponent(id)}/`, { method: 'PATCH', body: payload }),
  updateClubStatus: (id, status, rejectionReason = '') =>
    adminFetch(`/api/panel/clubs/${encodeURIComponent(id)}/status/`, {
      method: 'PATCH',
      body: { status, rejection_reason: rejectionReason },
    }),

  // Users
  listUsers: (params) => adminFetch(`/api/panel/users/${buildQuery(params)}`),
  getUser: (id) => adminFetch(`/api/panel/super/users/${encodeURIComponent(id)}/`),
  updateUserStatus: (id, isActive) =>
    adminFetch(`/api/panel/users/${encodeURIComponent(id)}/status/`, {
      method: 'PATCH',
      body: { is_active: Boolean(isActive) },
    }),

  // Managers
  listManagers: (params) => adminFetch(`/api/panel/super/managers/${buildQuery(params)}`),
  assignManager: (userId, clubId) =>
    adminFetch('/api/panel/super/managers/assign/', {
      method: 'POST',
      body: { user_id: userId, club_id: clubId },
    }),
  revokeManager: (userId, clubId) =>
    adminFetch('/api/panel/super/managers/revoke/', {
      method: 'POST',
      body: { user_id: userId, club_id: clubId },
    }),

  // Review center
  listManagementRequests: (params) => adminFetch(`/api/panel/management-requests/${buildQuery(params)}`),
  reviewManagementRequest: (id, status, reviewReason = '') =>
    adminFetch(`/api/panel/management-requests/${encodeURIComponent(id)}/`, {
      method: 'PATCH',
      body: { status, review_reason: reviewReason },
    }),
  listChangeRequests: (params) => adminFetch(`/api/panel/change-requests/${buildQuery(params)}`),
  reviewChangeRequest: (id, status, reviewReason = '') =>
    adminFetch(`/api/panel/change-requests/${encodeURIComponent(id)}/`, {
      method: 'PATCH',
      body: { status, review_reason: reviewReason },
    }),
  listReports: (params) => adminFetch(`/api/panel/reports/${buildQuery(params)}`),
  reviewReport: (id, status, adminReply = '') =>
    adminFetch(`/api/panel/reports/${encodeURIComponent(id)}/`, {
      method: 'PATCH',
      body: { status, admin_reply: adminReply },
    }),
  listContactMessages: (params) => adminFetch(`/api/panel/contact-messages/${buildQuery(params)}`),
  updateContactMessageStatus: (id, status) =>
    adminFetch(`/api/panel/contact-messages/${encodeURIComponent(id)}/`, {
      method: 'PATCH',
      body: { status },
    }),

  // Catalog
  listCategories: () => adminFetch('/api/panel/super/categories/'),
  createCategory: (payload) => adminFetch('/api/panel/super/categories/', { method: 'POST', body: payload }),
  updateCategory: (id, payload) =>
    adminFetch(`/api/panel/super/categories/${encodeURIComponent(id)}/`, { method: 'PATCH', body: payload }),

  listSports: (params) => adminFetch(`/api/panel/sports/${buildQuery(params)}`),
  createSport: (payload) => adminFetch('/api/panel/super/sports/', { method: 'POST', body: payload }),
  updateSport: (id, payload) =>
    adminFetch(`/api/panel/super/sports/${encodeURIComponent(id)}/`, { method: 'PATCH', body: payload }),
  updateSportStatus: (id, isActive) =>
    adminFetch(`/api/panel/sports/${encodeURIComponent(id)}/status/`, {
      method: 'PATCH',
      body: { is_active: Boolean(isActive) },
    }),

  listClubTypes: () => adminFetch('/api/panel/super/club-types/'),
  createClubType: (payload) => adminFetch('/api/panel/super/club-types/', { method: 'POST', body: payload }),
  updateClubType: (id, payload) =>
    adminFetch(`/api/panel/super/club-types/${encodeURIComponent(id)}/`, { method: 'PATCH', body: payload }),

  listNeighborhoods: () => adminFetch('/api/panel/super/neighborhoods/'),
  createNeighborhood: (payload) => adminFetch('/api/panel/super/neighborhoods/', { method: 'POST', body: payload }),
  updateNeighborhood: (id, payload) =>
    adminFetch(`/api/panel/super/neighborhoods/${encodeURIComponent(id)}/`, { method: 'PATCH', body: payload }),

  listFacilities: () => adminFetch('/api/panel/super/facilities/'),
  createFacility: (payload) => adminFetch('/api/panel/super/facilities/', { method: 'POST', body: payload }),
  updateFacility: (id, payload) =>
    adminFetch(`/api/panel/super/facilities/${encodeURIComponent(id)}/`, { method: 'PATCH', body: payload }),

  // Logs, Settings, Announcements, Sub-Admins
  listActivityLogs: (params) => adminFetch(`/api/panel/super/activity-logs/${buildQuery(params)}`),
  getSettings: () => adminFetch('/api/panel/settings/'),
  updateSettings: (payload) => adminFetch('/api/panel/settings/', { method: 'PATCH', body: payload }),
  listAnnouncements: () => adminFetch('/api/panel/announcements/'),
  createAnnouncement: (payload) => adminFetch('/api/panel/announcements/', { method: 'POST', body: payload }),
  listSubAdmins: () => adminFetch('/api/panel/sub-admins/'),
  updateSubAdminPermissions: (userId, permissions) =>
    adminFetch(`/api/panel/sub-admins/${encodeURIComponent(userId)}/permissions/`, {
      method: 'PUT',
      body: { permissions },
    }),

  // Authorized file access (public URL or short-lived signed URL)
  getFileAccess: (fileId) => adminFetch(`/api/files/${encodeURIComponent(fileId)}/access/`),
};
