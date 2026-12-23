/**
 * SPORTLINK — Club Comparison Module (Max 2 Clubs)
 * Guests can compare clubs temporarily in LocalStorage.
 * Backend-authenticated users persist comparison strictly via /api/user/compare/
 * with an in-memory cache (never written to LocalStorage).
 */

import { KEYS, readJSON, writeJSON, getClubs, getSportsList } from './storage.js';
import { FACILITIES } from './data.js';
import { isBackendSessionUser } from './auth.js';
import {
  addUserCompareClub,
  clearUserCompareClubs,
  fetchUserCompare,
  removeUserCompareClub,
  replaceUserCompareClubs,
} from './api/user.js';

export const MAX_COMPARE = 2;

let serverCompareState = {
  loaded: false,
  clubIds: [],
  clubs: [],
};

export function clearCompareCache() {
  serverCompareState = { loaded: false, clubIds: [], clubs: [] };
}

function applyServerCompare(data) {
  serverCompareState = {
    loaded: true,
    clubIds: Array.isArray(data?.clubIds) ? data.clubIds.slice(0, MAX_COMPARE) : [],
    clubs: Array.isArray(data?.clubs) ? data.clubs.slice(0, MAX_COMPARE) : [],
  };
  return serverCompareState;
}

export async function syncUserCompare() {
  if (!isBackendSessionUser()) {
    clearCompareCache();
    return null;
  }
  const data = await fetchUserCompare();
  return applyServerCompare(data);
}

function matchesCompareClub(clubId) {
  if (!clubId) return false;
  const target = String(clubId);
  if (serverCompareState.clubIds.includes(target)) return true;
  if (serverCompareState.loaded) {
    return serverCompareState.clubs.some(
      (c) => String(c.id) === target || String(c.apiId || '') === target || String(c.legacyKey || '') === target
    );
  }
  return false;
}

export function getCompareIds() {
  if (isBackendSessionUser()) {
    return serverCompareState.clubIds.slice(0, MAX_COMPARE);
  }
  const list = readJSON(KEYS.COMPARE, []);
  return Array.isArray(list) ? list.slice(0, MAX_COMPARE) : [];
}

export function isInCompare(clubId) {
  if (isBackendSessionUser()) {
    return matchesCompareClub(clubId);
  }
  return getCompareIds().includes(clubId);
}

export function toggleCompareClub(clubId) {
  const current = getCompareIds();
  if (current.includes(clubId)) {
    const next = current.filter((id) => id !== clubId);
    if (!isBackendSessionUser()) writeJSON(KEYS.COMPARE, next);
    return { status: 'removed', ids: next, message: 'باشگاه از فهرست مقایسه حذف شد.' };
  }
  if (current.length >= MAX_COMPARE) {
    return {
      status: 'limit_reached',
      ids: current,
      message: 'حداکثر ۲ باشگاه را می‌توانید هم‌زمان مقایسه کنید. ابتدا یکی را حذف کنید.',
    };
  }
  const next = [...current, clubId];
  if (!isBackendSessionUser()) writeJSON(KEYS.COMPARE, next);
  return { status: 'added', ids: next, message: 'باشگاه به فهرست مقایسه اضافه شد.' };
}

export async function toggleCompareClubAsync(clubId) {
  if (!isBackendSessionUser()) {
    return toggleCompareClub(clubId);
  }
  if (matchesCompareClub(clubId)) {
    const data = await removeUserCompareClub(clubId);
    applyServerCompare(data);
    return {
      status: 'removed',
      ids: [...serverCompareState.clubIds],
      clubs: [...serverCompareState.clubs],
      message: 'باشگاه از فهرست مقایسه حذف شد.',
    };
  }
  try {
    const data = await addUserCompareClub(clubId);
    applyServerCompare(data);
    return {
      status: 'added',
      ids: [...serverCompareState.clubIds],
      clubs: [...serverCompareState.clubs],
      message: 'باشگاه به فهرست مقایسه اضافه شد.',
    };
  } catch (error) {
    if (error?.status === 409 && error?.code === 'compare_limit_reached') {
      return {
        status: 'limit_reached',
        ids: [...serverCompareState.clubIds],
        clubs: [...serverCompareState.clubs],
        message: error.message || 'حداکثر ۲ باشگاه را می‌توانید هم‌زمان مقایسه کنید. ابتدا یکی را حذف کنید.',
      };
    }
    throw error;
  }
}

export function removeCompareClub(clubId) {
  const next = getCompareIds().filter((id) => id !== clubId);
  if (!isBackendSessionUser()) writeJSON(KEYS.COMPARE, next);
  return next;
}

export async function removeCompareClubAsync(clubId) {
  if (!isBackendSessionUser()) {
    return removeCompareClub(clubId);
  }
  const data = await removeUserCompareClub(clubId);
  applyServerCompare(data);
  return [...serverCompareState.clubIds];
}

export async function replaceCompareClubsAsync(clubIds) {
  const unique = [...new Set((Array.isArray(clubIds) ? clubIds : []).filter(Boolean))].slice(0, MAX_COMPARE);
  if (!isBackendSessionUser()) {
    writeJSON(KEYS.COMPARE, unique);
    return unique;
  }
  const data = await replaceUserCompareClubs(unique);
  applyServerCompare(data);
  return [...serverCompareState.clubIds];
}

export function clearCompare() {
  if (!isBackendSessionUser()) writeJSON(KEYS.COMPARE, []);
  return [];
}

export async function clearCompareAsync() {
  if (!isBackendSessionUser()) {
    return clearCompare();
  }
  const data = await clearUserCompareClubs();
  applyServerCompare(data);
  return [];
}

export function getComparedClubs() {
  if (isBackendSessionUser() && serverCompareState.loaded) {
    return [...serverCompareState.clubs];
  }
  const ids = getCompareIds();
  const clubs = getClubs().filter((c) => c.status === 'published');
  return ids.map((id) => clubs.find((c) => c.id === id)).filter(Boolean);
}

export function buildComparisonRows(clubA, clubB) {
  const sportsList = getSportsList();
  const sportName = (id) => sportsList.find((s) => s.id === id)?.name || id;
  const facName = (id) => FACILITIES.find((f) => f.id === id)?.name || id;

  const formatHours = (club) => {
    if (!club?.hours) return 'ثبت نشده';
    const sat = club.hours.sat;
    const fri = club.hours.fri;
    const satTxt = sat ? `${sat.open} تا ${sat.close}` : 'نامشخص';
    const friTxt = !fri || fri.open === 'closed' ? 'جمعه تعطیل' : `جمعه ${fri.open} تا ${fri.close}`;
    return `شنبه تا چهارشنبه: ${satTxt} · ${friTxt}`;
  };

  return [
    { label: 'نام باشگاه', valA: clubA?.name || '—', valB: clubB?.name || '—' },
    { label: 'نوع مجموعه', valA: clubA?.type || '—', valB: clubB?.type || '—' },
    { label: 'محله', valA: clubA?.neighborhood || '—', valB: clubB?.neighborhood || '—' },
    { label: 'آدرس', valA: clubA?.fullAddress || clubA?.shortAddress || '—', valB: clubB?.fullAddress || clubB?.shortAddress || '—' },
    {
      label: 'رشته‌های ورزشی',
      valA: clubA ? (clubA.sports || []).map(sportName).join('، ') : '—',
      valB: clubB ? (clubB.sports || []).map(sportName).join('، ') : '—',
    },
    {
      label: 'امکانات',
      valA: clubA ? (clubA.facilities || []).map(facName).join('، ') : '—',
      valB: clubB ? (clubB.facilities || []).map(facName).join('، ') : '—',
    },
    { label: 'ساعات فعالیت', valA: formatHours(clubA), valB: formatHours(clubB) },
    {
      label: 'قیمت',
      valA: clubA ? (clubA.priceInfo?.hasPrice ? clubA.priceInfo.label : 'استعلام قیمت') : '—',
      valB: clubB ? (clubB.priceInfo?.hasPrice ? clubB.priceInfo.label : 'استعلام قیمت') : '—',
    },
    { label: 'اطلاعات تماس', valA: clubA?.phone || '—', valB: clubB?.phone || '—' },
  ];
}
