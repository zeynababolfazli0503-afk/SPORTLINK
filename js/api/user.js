/**
 * SPORTLINK — User Features API Client
 * Connects profile, avatar clearing, favorites, comparison (max 2),
 * notifications, reports, management requests, and contact messages
 * to the Django/PostgreSQL backend. Never stores sensitive data in LocalStorage.
 */

import { ApiError, apiRequest } from './client.js';
import { mapApiClub, mapApiSport } from './catalog.js';
import { toJalaliDate } from '../date.js';

export const USER_API_ENDPOINTS = {
  PROFILE: '/api/user/profile/',
  AVATAR: '/api/user/profile/avatar/',
  EXPORT: '/api/user/profile/export/',
  FAVORITES: '/api/user/favorites/',
  FAVORITE_CLUBS: '/api/user/favorites/clubs/',
  FAVORITE_SPORTS: '/api/user/favorites/sports/',
  COMPARE: '/api/user/compare/',
  NOTIFICATIONS: '/api/user/notifications/',
  NOTIFICATIONS_READ_ALL: '/api/user/notifications/read-all/',
  REPORTS: '/api/user/reports/',
  MANAGEMENT_REQUESTS: '/api/user/management-requests/',
  CLUB_REGISTRATIONS: '/api/user/club-registrations/',
  CONTACT: '/api/support/contact/',
  FILES_UPLOAD: '/api/files/upload/',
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

async function userApiRequest(path, { method = 'GET', body, signal } = {}) {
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

function mapFavoritesResponse(data) {
  const clubs = Array.isArray(data?.clubs) ? data.clubs.map(mapApiClub).filter(Boolean) : [];
  const sports = Array.isArray(data?.sports) ? data.sports.map(mapApiSport).filter(Boolean) : [];
  return {
    clubIds: Array.isArray(data?.club_ids) ? data.club_ids.map(String) : clubs.map((c) => c.apiId || c.id),
    sportIds: Array.isArray(data?.sport_ids) ? data.sport_ids.map(String) : sports.map((s) => s.id),
    clubs,
    sports,
  };
}

function mapCompareResponse(data) {
  const clubs = Array.isArray(data?.clubs) ? data.clubs.map(mapApiClub).filter(Boolean) : [];
  return {
    maxCompare: Number(data?.max_compare) || 2,
    clubIds: Array.isArray(data?.club_ids) ? data.club_ids.map(String) : clubs.map((c) => c.apiId || c.id),
    clubs,
    status: data?.status || null,
  };
}

function mapNotificationItem(row) {
  if (!row || typeof row !== 'object') return null;
  return {
    id: String(row.id),
    type: row.type_label || row.type || 'اعلان‌های سیستمی',
    typeKey: row.type || 'system',
    title: row.title || '',
    message: row.message || '',
    link: row.target_link || '/pages/notifications.html',
    isBroadcast: Boolean(row.is_broadcast),
    read: Boolean(row.is_read),
    readAt: row.read_at || null,
    createdAt: row.created_at || null,
    createdAtJalali: row.created_at ? toJalaliDate(row.created_at) : '',
  };
}

function mapNotificationsResponse(data) {
  const items = Array.isArray(data?.results) ? data.results.map(mapNotificationItem).filter(Boolean) : [];
  return {
    count: Number(data?.count) || items.length,
    unreadCount: Number(data?.unread_count) || 0,
    soundEnabled: typeof data?.sound_enabled === 'boolean' ? data.sound_enabled : null,
    items,
  };
}

function mapReportItem(row) {
  if (!row || typeof row !== 'object') return null;
  return {
    id: String(row.id),
    clubId: String(row.club_id || ''),
    clubName: row.club_name || '',
    clubIdentifier: row.club_identifier || row.club_id || '',
    categoryKey: row.category || 'other',
    category: row.category_label || row.category || '',
    description: row.description || '',
    evidenceFileId: row.evidence_file_id ? String(row.evidence_file_id) : null,
    evidenceName: row.evidence_name || '',
    statusKey: row.status || 'submitted',
    status: row.status_label || row.status || '',
    adminReply: row.admin_reply || '',
    submittedAt: row.submitted_at || null,
    submittedAtJalali: row.submitted_at ? toJalaliDate(row.submitted_at) : '',
    reviewedAt: row.reviewed_at || null,
  };
}

function mapManagementRequestItem(row) {
  if (!row || typeof row !== 'object') return null;
  return {
    id: String(row.id),
    clubId: row.club_id ? String(row.club_id) : null,
    clubName: row.requested_club_name || '',
    firstName: row.applicant_first_name || '',
    lastName: row.applicant_last_name || '',
    mobile: row.applicant_mobile || '',
    documentFileId: row.document_file_id ? String(row.document_file_id) : null,
    documentName: row.document_name || '',
    statusKey: row.status || 'pending',
    status: row.status_label || row.status || '',
    reason: row.review_reason || '',
    submittedAt: row.submitted_at || null,
    submittedAtJalali: row.submitted_at ? toJalaliDate(row.submitted_at) : '',
    reviewedAt: row.reviewed_at || null,
  };
}

// --- Profile & Avatar ---
export async function fetchUserProfile() {
  const data = await userApiRequest(USER_API_ENDPOINTS.PROFILE);
  return data?.user || null;
}

export async function updateUserProfile(payload) {
  const body = {};
  if (payload.firstName !== undefined) body.first_name = payload.firstName;
  if (payload.lastName !== undefined) body.last_name = payload.lastName;
  if (payload.email !== undefined) body.email = payload.email;
  if (payload.bio !== undefined) body.bio = payload.bio;
  if (payload.notificationSoundEnabled !== undefined) {
    body.notification_sound_enabled = Boolean(payload.notificationSoundEnabled);
  }
  const data = await userApiRequest(USER_API_ENDPOINTS.PROFILE, {
    method: 'PATCH',
    body,
  });
  return {
    detail: data?.detail || 'اطلاعات پروفایل ذخیره شد.',
    user: data?.user || null,
  };
}

export async function uploadUserAvatar(file) {
  const formData = new FormData();
  formData.append('file', file);
  const data = await userApiRequest(USER_API_ENDPOINTS.AVATAR, {
    method: 'POST',
    body: formData,
  });
  return {
    detail: data?.detail || 'تصویر پروفایل با موفقیت به‌روزرسانی شد.',
    user: data?.user || null,
  };
}

export async function deleteUserAvatar() {
  const data = await userApiRequest(USER_API_ENDPOINTS.AVATAR, { method: 'DELETE' });
  return {
    detail: data?.detail || 'تصویر پروفایل حذف شد.',
    user: data?.user || null,
  };
}

export async function uploadPrivateAttachment(file, purpose) {
  const formData = new FormData();
  formData.append('purpose', String(purpose || ''));
  formData.append('file', file);
  const data = await userApiRequest(USER_API_ENDPOINTS.FILES_UPLOAD, {
    method: 'POST',
    body: formData,
  });
  return {
    detail: data?.detail || 'فایل با موفقیت بارگذاری شد.',
    file: data?.file || null,
  };
}

export async function exportUserProfileData() {
  return userApiRequest(USER_API_ENDPOINTS.EXPORT);
}

// --- Favorites ---
export async function fetchUserFavorites() {
  const data = await userApiRequest(USER_API_ENDPOINTS.FAVORITES);
  return mapFavoritesResponse(data);
}

export async function addUserFavoriteClub(clubId) {
  const data = await userApiRequest(USER_API_ENDPOINTS.FAVORITE_CLUBS, {
    method: 'POST',
    body: { club_id: clubId },
  });
  return mapFavoritesResponse(data);
}

export async function removeUserFavoriteClub(clubId) {
  const data = await userApiRequest(
    `${USER_API_ENDPOINTS.FAVORITE_CLUBS}${encodeURIComponent(String(clubId))}/`,
    { method: 'DELETE' },
  );
  return mapFavoritesResponse(data);
}

export async function addUserFavoriteSport(sportId) {
  const data = await userApiRequest(USER_API_ENDPOINTS.FAVORITE_SPORTS, {
    method: 'POST',
    body: { sport_id: sportId },
  });
  return mapFavoritesResponse(data);
}

export async function removeUserFavoriteSport(sportId) {
  const data = await userApiRequest(
    `${USER_API_ENDPOINTS.FAVORITE_SPORTS}${encodeURIComponent(String(sportId))}/`,
    { method: 'DELETE' },
  );
  return mapFavoritesResponse(data);
}

// --- Compare (Max 2 Clubs) ---
export async function fetchUserCompare() {
  const data = await userApiRequest(USER_API_ENDPOINTS.COMPARE);
  return mapCompareResponse(data);
}

export async function addUserCompareClub(clubId) {
  const data = await userApiRequest(USER_API_ENDPOINTS.COMPARE, {
    method: 'POST',
    body: { club_id: clubId },
  });
  return mapCompareResponse(data);
}

export async function replaceUserCompareClubs(clubIds) {
  const data = await userApiRequest(USER_API_ENDPOINTS.COMPARE, {
    method: 'PUT',
    body: { club_ids: Array.isArray(clubIds) ? clubIds : [] },
  });
  return mapCompareResponse(data);
}

export async function removeUserCompareClub(clubId) {
  const data = await userApiRequest(
    `${USER_API_ENDPOINTS.COMPARE}${encodeURIComponent(String(clubId))}/`,
    { method: 'DELETE' },
  );
  return mapCompareResponse(data);
}

export async function clearUserCompareClubs() {
  const data = await userApiRequest(USER_API_ENDPOINTS.COMPARE, { method: 'DELETE' });
  return mapCompareResponse(data);
}

// --- Notifications ---
export async function fetchUserNotifications({ type = 'all' } = {}) {
  const qs = type && type !== 'all' ? `?type=${encodeURIComponent(type)}` : '';
  const data = await userApiRequest(`${USER_API_ENDPOINTS.NOTIFICATIONS}${qs}`);
  return mapNotificationsResponse(data);
}

export async function markUserNotificationRead(notificationId) {
  const data = await userApiRequest(
    `${USER_API_ENDPOINTS.NOTIFICATIONS}${encodeURIComponent(String(notificationId))}/read/`,
    { method: 'POST', body: {} },
  );
  return mapNotificationsResponse(data);
}

export async function markAllUserNotificationsRead() {
  const data = await userApiRequest(USER_API_ENDPOINTS.NOTIFICATIONS_READ_ALL, {
    method: 'POST',
    body: {},
  });
  return mapNotificationsResponse(data);
}

export async function deleteUserNotification(notificationId) {
  const data = await userApiRequest(
    `${USER_API_ENDPOINTS.NOTIFICATIONS}${encodeURIComponent(String(notificationId))}/`,
    { method: 'DELETE' },
  );
  return mapNotificationsResponse(data);
}

export async function clearAllUserNotifications() {
  const data = await userApiRequest(USER_API_ENDPOINTS.NOTIFICATIONS, { method: 'DELETE' });
  return mapNotificationsResponse(data);
}

// --- Reports & Management Requests ---
export async function fetchUserReports() {
  const data = await userApiRequest(USER_API_ENDPOINTS.REPORTS);
  return Array.isArray(data?.results) ? data.results.map(mapReportItem).filter(Boolean) : [];
}

export async function createUserReport({ clubId, category, description, evidenceFileId = null }) {
  const body = {
    club_id: clubId,
    category,
    description,
  };
  if (evidenceFileId) body.evidence_file_id = evidenceFileId;
  const data = await userApiRequest(USER_API_ENDPOINTS.REPORTS, {
    method: 'POST',
    body,
  });
  return {
    detail: data?.detail || 'گزارش شما با موفقیت ثبت شد.',
    report: mapReportItem(data?.report),
  };
}

export async function fetchUserManagementRequests() {
  const data = await userApiRequest(USER_API_ENDPOINTS.MANAGEMENT_REQUESTS);
  return Array.isArray(data?.results)
    ? data.results.map(mapManagementRequestItem).filter(Boolean)
    : [];
}

export async function createUserManagementRequest({
  clubId = null,
  firstName,
  lastName,
  mobile,
  clubName,
  documentFileId = null,
}) {
  const body = {
    club_id: clubId || null,
    applicant_first_name: firstName,
    applicant_last_name: lastName,
    applicant_mobile: mobile,
    requested_club_name: clubName,
  };
  if (documentFileId) body.document_file_id = documentFileId;
  const data = await userApiRequest(USER_API_ENDPOINTS.MANAGEMENT_REQUESTS, {
    method: 'POST',
    body,
  });
  return {
    detail: data?.detail || 'درخواست مدیریت باشگاه ثبت شد.',
    request: mapManagementRequestItem(data?.request),
  };
}

function mapClubRegistrationItem(row) {
  if (!row || typeof row !== 'object') return null;
  return {
    id: String(row.id),
    name: row.name || '',
    clubTypeName: row.club_type_name || '',
    neighborhoodName: row.neighborhood_name || '',
    fullAddress: row.full_address || '',
    phone: row.phone || '',
    description: row.description || '',
    statusKey: row.status || 'pending',
    status: row.status_label || row.status || '',
    rejectionReason: row.rejection_reason || '',
    createdAt: row.created_at || null,
    createdAtJalali: row.created_at ? toJalaliDate(row.created_at) : '',
  };
}

export async function fetchUserClubRegistrations() {
  const data = await userApiRequest(USER_API_ENDPOINTS.CLUB_REGISTRATIONS);
  return Array.isArray(data?.results)
    ? data.results.map(mapClubRegistrationItem).filter(Boolean)
    : [];
}

export async function createUserClubRegistration({
  name,
  clubType,
  neighborhood,
  fullAddress,
  phone,
  description,
}) {
  const data = await userApiRequest(USER_API_ENDPOINTS.CLUB_REGISTRATIONS, {
    method: 'POST',
    body: {
      name,
      club_type: clubType,
      neighborhood,
      full_address: fullAddress,
      phone,
      description,
    },
  });
  return {
    detail: data?.detail || 'درخواست ثبت مجموعه جدید با موفقیت ارسال شد.',
    clubRegistration: mapClubRegistrationItem(data?.club_registration),
  };
}

// --- Contact Form (Guest & Authenticated) ---
export async function submitContactMessage({ senderName, senderEmail, subject, message }) {
  const data = await userApiRequest(USER_API_ENDPOINTS.CONTACT, {
    method: 'POST',
    body: {
      sender_name: senderName,
      sender_email: senderEmail,
      subject,
      message,
    },
  });
  return {
    id: data?.id || null,
    status: data?.status || 'new',
    detail: data?.detail || 'پیام شما با موفقیت ثبت شد.',
  };
}
