/**
 * SPORTLINK — Shared club resolver for favorites, comparison, and reports.
 *
 * The resolver is read-only: it never writes clubs or comparison/favorite
 * stores. When the API flag is enabled it merges the public API catalog with
 * LocalStorage clubs, giving API clubs precedence by canonical ID while
 * preserving local-only entries. When the flag is disabled it uses LocalStorage
 * only, preserving the existing behavior.
 *
 * Canonical ID rule: API clubs use legacy_key when present, otherwise the UUID
 * (mapApiClub already applies this). UUIDs are accepted as aliases for
 * legacy_key-backed clubs so older references still resolve.
 */

import { fetchCatalogAll } from './catalog.js';
import { getClubs, getPublishedClubs } from '../storage.js';

const API_MODE = import.meta.env?.VITE_USE_API_CLUBS === 'true';
const CATALOG_OPTIONS = { retries: 1, retryDelayMs: 150 };

let apiCatalogPromise = null;
let apiCatalogClubs = null;

export function isApiClubMode() {
  return API_MODE;
}

export function clearClubCatalogCache() {
  apiCatalogClubs = null;
  apiCatalogPromise = null;
}

async function getApiCatalog() {
  if (apiCatalogClubs) return apiCatalogClubs;
  if (!apiCatalogPromise) {
    apiCatalogPromise = fetchCatalogAll({}, CATALOG_OPTIONS)
      .then((result) => {
        apiCatalogClubs = result.clubs;
        return apiCatalogClubs;
      })
      .catch((error) => {
        apiCatalogPromise = null;
        throw error;
      });
  }
  return apiCatalogPromise;
}

function isPublishedClub(club) {
  return Boolean(club && typeof club.id === 'string' && club.status === 'published');
}

function normalizeLocalClubs(localClubs) {
  const source = Array.isArray(localClubs) ? localClubs : getClubs();
  return source.filter(isPublishedClub);
}

async function loadCombinedIndex({ apiMode = isApiClubMode(), localClubs } = {}) {
  const local = normalizeLocalClubs(localClubs);

  if (!apiMode) {
    const byId = new Map();
    for (const club of local) byId.set(club.id, club);
    return { byId, apiAvailable: false, error: null };
  }

  let apiClubs = [];
  let error = null;
  try {
    apiClubs = await getApiCatalog();
  } catch (caught) {
    error = caught;
  }

  if (error) {
    const byId = new Map();
    for (const club of local) byId.set(club.id, club);
    return { byId, apiAvailable: false, error };
  }

  const byId = new Map();
  for (const club of apiClubs) {
    byId.set(club.id, club);
    if (club.apiId && club.apiId !== club.id) {
      byId.set(club.apiId, club);
    }
  }

  return { byId, apiAvailable: true, error: null };
}

export async function resolveClubIds(ids, options = {}) {
  const unique = [
    ...new Set(
      (Array.isArray(ids) ? ids : [])
        .filter((id) => typeof id === 'string' && id.length > 0)
    ),
  ];

  const { byId, apiAvailable, error } = await loadCombinedIndex({
    apiMode: options.apiMode ?? isApiClubMode(),
    localClubs: options.localClubs,
  });

  const clubs = unique.map((id) => byId.get(id)).filter(Boolean);
  const unresolved = unique.filter((id) => !byId.has(id));

  return { clubs, unresolved, error, apiAvailable };
}

export async function resolveClubDirectory(options = {}) {
  const { byId, apiAvailable, error } = await loadCombinedIndex({
    apiMode: options.apiMode ?? isApiClubMode(),
    localClubs: options.localClubs ?? getPublishedClubs(),
  });

  const seen = new Set();
  const clubs = [];
  for (const club of byId.values()) {
    if (seen.has(club)) continue;
    seen.add(club);
    clubs.push(club);
  }

  return { clubs, unresolved: [], error, apiAvailable };
}

export function findClubInDirectory(clubs, id) {
  if (!id) return null;
  return clubs.find((club) => club.id === id || (club.apiId && club.apiId === id)) || null;
}