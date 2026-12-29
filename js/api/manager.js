/**
 * SPORTLINK — Club Manager API Client (`/api/manager/*`)
 * Connects all manager dashboard tabs to the Django/PostgreSQL backend.
 * Never stores club, change-request, or analytics data in LocalStorage.
 */

import { ApiError, apiRequest } from './client.js';

export const MANAGER_API_ENDPOINTS = {
  CLUB: '/api/manager/club/',
  SPORTS_FACILITIES: '/api/manager/club/sports-facilities/',
  HOURS: '/api/manager/club/hours/',
  IMAGES: '/api/manager/club/images/',
  IMAGES_REORDER: '/api/manager/club/images/reorder/',
  CHANGE_REQUESTS: '/api/manager/club/change-requests/',
  HISTORY: '/api/manager/club/history/',
  ANALYTICS: '/api/manager/club/analytics/',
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

async function managerApiRequest(path, { method = 'GET', body, signal } = {}) {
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

export async function fetchManagedClub() {
  const data = await managerApiRequest(MANAGER_API_ENDPOINTS.CLUB);
  return {
    club: data?.club || null,
    storageUploadAvailable: Boolean(data?.storage_upload_available),
  };
}

export async function updateManagedClubInfo(payload) {
  const data = await managerApiRequest(MANAGER_API_ENDPOINTS.CLUB, {
    method: 'PATCH',
    body: payload,
  });
  return {
    detail: data?.detail || 'اطلاعات باشگاه به‌روزرسانی شد.',
    club: data?.club || null,
  };
}

export async function updateManagedClubSportsFacilities({ sportIds, facilityIds }) {
  const data = await managerApiRequest(MANAGER_API_ENDPOINTS.SPORTS_FACILITIES, {
    method: 'PUT',
    body: {
      sport_ids: Array.isArray(sportIds) ? sportIds : [],
      facility_ids: Array.isArray(facilityIds) ? facilityIds : [],
    },
  });
  return {
    detail: data?.detail || 'رشته‌ها و امکانات ذخیره شدند.',
    club: data?.club || null,
  };
}

export async function updateManagedClubHours(hoursList) {
  const data = await managerApiRequest(MANAGER_API_ENDPOINTS.HOURS, {
    method: 'PUT',
    body: { hours: Array.isArray(hoursList) ? hoursList : [] },
  });
  return {
    detail: data?.detail || 'ساعات فعالیت ذخیره شد.',
    club: data?.club || null,
  };
}

export async function fetchManagedClubImages() {
  const data = await managerApiRequest(MANAGER_API_ENDPOINTS.IMAGES);
  return {
    images: Array.isArray(data?.results) ? data.results : [],
    storageUploadAvailable: Boolean(data?.storage_upload_available),
  };
}

export async function uploadManagedClubImage(file, { altText = '', isPrimary = false } = {}) {
  const formData = new FormData();
  formData.append('file', file);
  if (altText) formData.append('alt_text', String(altText).trim().slice(0, 200));
  if (isPrimary) formData.append('is_primary', 'true');
  const data = await managerApiRequest(MANAGER_API_ENDPOINTS.IMAGES, {
    method: 'POST',
    body: formData,
  });
  return {
    detail: data?.detail || 'تصویر با موفقیت به گالری باشگاه اضافه شد.',
    image: data?.image || null,
  };
}

export async function setPrimaryManagedClubImage(imageId) {
  const data = await managerApiRequest(
    `${MANAGER_API_ENDPOINTS.IMAGES}${encodeURIComponent(String(imageId))}/primary/`,
    { method: 'POST', body: {} },
  );
  return {
    detail: data?.detail || 'تصویر اصلی مجموعه تغییر کرد.',
    images: Array.isArray(data?.results) ? data.results : [],
  };
}

export async function reorderManagedClubImages(imageIds) {
  const data = await managerApiRequest(MANAGER_API_ENDPOINTS.IMAGES_REORDER, {
    method: 'PUT',
    body: { image_ids: Array.isArray(imageIds) ? imageIds : [] },
  });
  return {
    detail: data?.detail || 'ترتیب تصاویر ذخیره شد.',
    images: Array.isArray(data?.results) ? data.results : [],
  };
}

export async function deleteManagedClubImage(imageId) {
  const data = await managerApiRequest(
    `${MANAGER_API_ENDPOINTS.IMAGES}${encodeURIComponent(String(imageId))}/`,
    { method: 'DELETE' },
  );
  return {
    detail: data?.detail || 'تصویر حذف شد.',
    images: Array.isArray(data?.results) ? data.results : [],
  };
}

export async function fetchManagedClubChangeRequests() {
  const data = await managerApiRequest(MANAGER_API_ENDPOINTS.CHANGE_REQUESTS);
  return Array.isArray(data?.results) ? data.results : [];
}

export async function submitManagedClubChangeRequest({ fieldKey, newValueText, proposedPayload = null }) {
  const body = {
    field_key: fieldKey,
    new_value_text: newValueText,
  };
  if (proposedPayload && typeof proposedPayload === 'object') {
    body.proposed_payload = proposedPayload;
  }
  const data = await managerApiRequest(MANAGER_API_ENDPOINTS.CHANGE_REQUESTS, {
    method: 'POST',
    body,
  });
  return {
    detail: data?.detail || 'درخواست تغییر ثبت شد.',
    request: data?.request || null,
  };
}

export async function cancelManagedClubChangeRequest(requestId) {
  const data = await managerApiRequest(
    `${MANAGER_API_ENDPOINTS.CHANGE_REQUESTS}${encodeURIComponent(String(requestId))}/`,
    { method: 'DELETE' },
  );
  return { detail: data?.detail || 'درخواست لغو شد.' };
}

export async function fetchManagedClubHistory(limit = 50) {
  const data = await managerApiRequest(`${MANAGER_API_ENDPOINTS.HISTORY}?limit=${encodeURIComponent(String(limit))}`);
  return Array.isArray(data?.results) ? data.results : [];
}

export async function fetchManagedClubAnalytics(period = 'daily') {
  const data = await managerApiRequest(
    `${MANAGER_API_ENDPOINTS.ANALYTICS}?period=${encodeURIComponent(String(period))}`,
  );
  return {
    clubId: data?.club_id || null,
    period: data?.period || period,
    totals: data?.totals || { views_count: 0, search_impressions: 0, phone_clicks: 0 },
    hasTimeSeries: Boolean(data?.has_time_series),
    series: Array.isArray(data?.series) ? data.series : [],
  };
}
