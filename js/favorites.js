/**
 * SPORTLINK — Favorites Module (Clubs & Sports)
 * Guest users: persisted temporarily in LocalStorage under guest key.
 * Backend-authenticated users: fetched and mutated strictly via /api/user/favorites/
 * with an in-memory cache (never written to LocalStorage).
 */

import { KEYS, readJSON, writeJSON, getClubs, getSportsList } from './storage.js';
import { getCurrentUser, isBackendSessionUser } from './auth.js';
import {
  addUserFavoriteClub,
  addUserFavoriteSport,
  fetchUserFavorites,
  removeUserFavoriteClub,
  removeUserFavoriteSport,
} from './api/user.js';

let serverFavState = {
  loaded: false,
  clubIds: [],
  sportIds: [],
  clubs: [],
  sports: [],
};

function resetServerFavoritesIfNeeded() {
  if (!isBackendSessionUser()) {
    serverFavState = { loaded: false, clubIds: [], sportIds: [], clubs: [], sports: [] };
  }
}

export function clearFavoritesCache() {
  serverFavState = { loaded: false, clubIds: [], sportIds: [], clubs: [], sports: [] };
}

function applyServerFavorites(data) {
  serverFavState = {
    loaded: true,
    clubIds: Array.isArray(data?.clubIds) ? [...data.clubIds] : [],
    sportIds: Array.isArray(data?.sportIds) ? [...data.sportIds] : [],
    clubs: Array.isArray(data?.clubs) ? [...data.clubs] : [],
    sports: Array.isArray(data?.sports) ? [...data.sports] : [],
  };
  return serverFavState;
}

export async function syncUserFavorites() {
  if (!isBackendSessionUser()) {
    clearFavoritesCache();
    return null;
  }
  const data = await fetchUserFavorites();
  return applyServerFavorites(data);
}

function matchesClubId(storedIds, clubId) {
  if (!clubId) return false;
  const target = String(clubId);
  if (storedIds.includes(target)) return true;
  if (serverFavState.loaded) {
    return serverFavState.clubs.some(
      (c) => String(c.id) === target || String(c.apiId || '') === target || String(c.legacyKey || '') === target
    );
  }
  return false;
}

function getFavoritesKey() {
  const user = getCurrentUser();
  return user ? `${KEYS.FAVORITES_USER_PREFIX}${user.id}` : KEYS.FAVORITES_GUEST;
}

export function getFavorites() {
  if (isBackendSessionUser()) {
    return {
      clubs: [...serverFavState.clubIds],
      sports: [...serverFavState.sportIds],
    };
  }
  resetServerFavoritesIfNeeded();
  const data = readJSON(getFavoritesKey(), { clubs: [], sports: [] });
  return {
    clubs: Array.isArray(data?.clubs) ? data.clubs : [],
    sports: Array.isArray(data?.sports) ? data.sports : [],
  };
}

export function isClubFavorite(clubId) {
  if (isBackendSessionUser()) {
    return matchesClubId(serverFavState.clubIds, clubId);
  }
  return getFavorites().clubs.includes(clubId);
}

export function isSportFavorite(sportId) {
  if (isBackendSessionUser()) {
    return serverFavState.sportIds.includes(String(sportId));
  }
  return getFavorites().sports.includes(sportId);
}

export function toggleClubFavorite(clubId) {
  const fav = getFavorites();
  const exists = fav.clubs.includes(clubId);
  fav.clubs = exists ? fav.clubs.filter((id) => id !== clubId) : [clubId, ...fav.clubs];
  if (!isBackendSessionUser()) {
    writeJSON(getFavoritesKey(), fav);
  }
  return { added: !exists, favorites: fav };
}

export async function toggleClubFavoriteAsync(clubId) {
  if (!isBackendSessionUser()) {
    return toggleClubFavorite(clubId);
  }
  const exists = matchesClubId(serverFavState.clubIds, clubId);
  const data = exists
    ? await removeUserFavoriteClub(clubId)
    : await addUserFavoriteClub(clubId);
  applyServerFavorites(data);
  return {
    added: !exists,
    favorites: { clubs: [...serverFavState.clubIds], sports: [...serverFavState.sportIds] },
    clubs: [...serverFavState.clubs],
  };
}

export function toggleSportFavorite(sportId) {
  const fav = getFavorites();
  const exists = fav.sports.includes(sportId);
  fav.sports = exists ? fav.sports.filter((id) => id !== sportId) : [sportId, ...fav.sports];
  if (!isBackendSessionUser()) {
    writeJSON(getFavoritesKey(), fav);
  }
  return { added: !exists, favorites: fav };
}

export async function toggleSportFavoriteAsync(sportId) {
  if (!isBackendSessionUser()) {
    return toggleSportFavorite(sportId);
  }
  const exists = serverFavState.sportIds.includes(String(sportId));
  const data = exists
    ? await removeUserFavoriteSport(sportId)
    : await addUserFavoriteSport(sportId);
  applyServerFavorites(data);
  return {
    added: !exists,
    favorites: { clubs: [...serverFavState.clubIds], sports: [...serverFavState.sportIds] },
    sports: [...serverFavState.sports],
  };
}

export function getFavoriteClubEntities() {
  if (isBackendSessionUser() && serverFavState.loaded) {
    return [...serverFavState.clubs];
  }
  const ids = getFavorites().clubs;
  const published = getClubs().filter((c) => c.status === 'published');
  return ids.map((id) => published.find((c) => c.id === id)).filter(Boolean);
}

export function getFavoriteSportEntities() {
  if (isBackendSessionUser() && serverFavState.loaded) {
    return [...serverFavState.sports];
  }
  const ids = getFavorites().sports;
  const sports = getSportsList();
  return ids.map((id) => sports.find((s) => s.id === id)).filter(Boolean);
}
