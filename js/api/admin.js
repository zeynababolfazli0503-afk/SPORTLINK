/**
 * SPORTLINK — Admin Panel API Client (`/api/panel/*`)
 * Connects admin dashboard sections to real Django/PostgreSQL RBAC APIs.
 * Never relies on LocalStorage for privileged state.
 */

import { ApiError, apiRequest } from './client.js';

export const ADMIN_API_ENDPOINTS = {
  SUMMARY: '/api/panel/summary/',
  USERS: '/api/panel/users/',
  SUB_ADMINS: '/api/panel/sub-admins/',
  CLUBS: '/api/panel/clubs/',
  SPORTS: '/api/panel/sports/',
  MANAGEMENT_REQUESTS: '/api/panel/management-requests/',
  CHANGE_REQUESTS: '/api/panel/change-requests/',
  REPORTS: '/api/panel/reports/',
  CONTACT_MESSAGES: '/api/panel/contact-messages/',
  ANNOUNCEMENTS: '/api/panel/announcements/',
  ANALYTICS: '/api/panel/analytics/',
  SETTINGS: '/api/panel/settings/',
  ACTIVITY_LOGS: '/api/panel/activity-logs/',
};

function readCsrfCookie() {
  if (typeof document === 'undefined') return null;
  const match = document.cookie.match(/(?:^|; )sportlink_csrftoken=([^;]*)/);
  return match ? decodeURIComponent(match[1]) : null;
}

async function ensureCsrfToken() {
  if (typeof document === 'undefined') return null;
  let token = readCsrfCookie();
  if (token) return token;
  try {
    const res = await fetch('/api/auth/csrf/', {
      credentials: 'include',
      headers: { 'X-Requested-With': 'XMLHttpRequest' },
    });
    if (res.ok) token = readCsrfCookie();
  } catch {
    // caller handles missing token
  }
  return token || null;
}

async function adminApiRequest(path, { method = 'GET', body, signal } = {}) {
  const headers = { 'X-Requested-With': 'XMLHttpRequest' };
  if (method !== 'GET') {
    const csrfToken = await ensureCsrfToken();
    if (!csrfToken) {
      throw new ApiError(
        'امکان تأیید امنیتی درخواست وجود ندارد. لطفاً صفحه را بازنشانی کنید.',
        { status: 0, code: 'csrf_unavailable' },
      );
    }
    headers['X-CSRFToken'] = csrfToken;
  }
  return apiRequest(path, {
    method,
    headers,
    body,
    credentials: 'include',
    retries: 0,
    signal,
  });
}

function qs(params) {
  const sp = new URLSearchParams();
  Object.entries(params || {}).forEach(([k, v]) => {
    if (v !== undefined && v !== null && String(v).trim() !== '') {
      sp.set(k, String(v));
    }
  });
  const text = sp.toString();
  return text ? `?${text}` : '';
}

export async function fetchAdminSummary() {
  return adminApiRequest(ADMIN_API_ENDPOINTS.SUMMARY);
}

export async function fetchAdminUsers(params = {}) {
  return adminApiRequest(`${ADMIN_API_ENDPOINTS.USERS}${qs(params)}`);
}

export async function updateAdminUserStatus(userId, isActive) {
  return adminApiRequest(
    `${ADMIN_API_ENDPOINTS.USERS}${encodeURIComponent(String(userId))}/status/`,
    { method: 'PATCH', body: { is_active: Boolean(isActive) } },
  );
}

export async function fetchAdminSubAdmins() {
  const data = await adminApiRequest(ADMIN_API_ENDPOINTS.SUB_ADMINS);
  return Array.isArray(data?.results) ? data.results : [];
}

export async function updateAdminSubAdminPermissions(userId, permissions) {
  return adminApiRequest(
    `${ADMIN_API_ENDPOINTS.SUB_ADMINS}${encodeURIComponent(String(userId))}/permissions/`,
    { method: 'PUT', body: { permissions: Array.isArray(permissions) ? permissions : [] } },
  );
}

export async function fetchAdminClubs(params = {}) {
  return adminApiRequest(`${ADMIN_API_ENDPOINTS.CLUBS}${qs(params)}`);
}

export async function createAdminClub(payload) {
  return adminApiRequest(ADMIN_API_ENDPOINTS.CLUBS, {
    method: 'POST',
    body: payload,
  });
}

export async function updateAdminClubStatus(clubId, status, rejectionReason = '') {
  return adminApiRequest(
    `${ADMIN_API_ENDPOINTS.CLUBS}${encodeURIComponent(String(clubId))}/status/`,
    {
      method: 'PATCH',
      body: { status, rejection_reason: rejectionReason },
    },
  );
}

export async function fetchAdminSports(params = {}) {
  const data = await adminApiRequest(`${ADMIN_API_ENDPOINTS.SPORTS}${qs(params)}`);
  return Array.isArray(data?.results) ? data.results : [];
}

export async function updateAdminSportStatus(sportId, isActive) {
  return adminApiRequest(
    `${ADMIN_API_ENDPOINTS.SPORTS}${encodeURIComponent(String(sportId))}/status/`,
    { method: 'PATCH', body: { is_active: Boolean(isActive) } },
  );
}

export async function fetchAdminManagementRequests(params = {}) {
  return adminApiRequest(`${ADMIN_API_ENDPOINTS.MANAGEMENT_REQUESTS}${qs(params)}`);
}

export async function reviewAdminManagementRequest(requestId, status, reviewReason = '') {
  return adminApiRequest(
    `${ADMIN_API_ENDPOINTS.MANAGEMENT_REQUESTS}${encodeURIComponent(String(requestId))}/`,
    {
      method: 'PATCH',
      body: { status, review_reason: reviewReason },
    },
  );
}

export async function fetchAdminChangeRequests(params = {}) {
  return adminApiRequest(`${ADMIN_API_ENDPOINTS.CHANGE_REQUESTS}${qs(params)}`);
}

export async function reviewAdminChangeRequest(requestId, status, reviewReason = '') {
  return adminApiRequest(
    `${ADMIN_API_ENDPOINTS.CHANGE_REQUESTS}${encodeURIComponent(String(requestId))}/`,
    {
      method: 'PATCH',
      body: { status, review_reason: reviewReason },
    },
  );
}

export async function fetchAdminReports(params = {}) {
  return adminApiRequest(`${ADMIN_API_ENDPOINTS.REPORTS}${qs(params)}`);
}

export async function reviewAdminReport(reportId, status, adminReply = '') {
  return adminApiRequest(
    `${ADMIN_API_ENDPOINTS.REPORTS}${encodeURIComponent(String(reportId))}/`,
    {
      method: 'PATCH',
      body: { status, admin_reply: adminReply },
    },
  );
}

export async function fetchAdminContactMessages(params = {}) {
  return adminApiRequest(`${ADMIN_API_ENDPOINTS.CONTACT_MESSAGES}${qs(params)}`);
}

export async function updateAdminContactMessageStatus(messageId, status) {
  return adminApiRequest(
    `${ADMIN_API_ENDPOINTS.CONTACT_MESSAGES}${encodeURIComponent(String(messageId))}/`,
    { method: 'PATCH', body: { status } },
  );
}

export async function fetchAdminAnnouncements() {
  const data = await adminApiRequest(ADMIN_API_ENDPOINTS.ANNOUNCEMENTS);
  return Array.isArray(data?.results) ? data.results : [];
}

export async function createAdminAnnouncement({ title, message, targetLink = '/pages/notifications.html' }) {
  return adminApiRequest(ADMIN_API_ENDPOINTS.ANNOUNCEMENTS, {
    method: 'POST',
    body: { title, message, target_link: targetLink },
  });
}

export async function fetchAdminAnalytics() {
  return adminApiRequest(ADMIN_API_ENDPOINTS.ANALYTICS);
}

export async function fetchAdminSettings() {
  const data = await adminApiRequest(ADMIN_API_ENDPOINTS.SETTINGS);
  return data?.settings || null;
}

export async function updateAdminSettings(payload) {
  return adminApiRequest(ADMIN_API_ENDPOINTS.SETTINGS, {
    method: 'PATCH',
    body: payload,
  });
}

export async function fetchAdminActivityLogs(params = {}) {
  return adminApiRequest(`${ADMIN_API_ENDPOINTS.ACTIVITY_LOGS}${qs(params)}`);
}
