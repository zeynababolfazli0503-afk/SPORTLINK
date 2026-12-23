import { apiRequest, apiGet, ApiError } from './client.js';
import { toJalaliDate } from '../date.js';

export const CATALOG_ENDPOINT = '/api/catalog/clubs/';

const DAY_KEYS = new Set(['sat', 'sun', 'mon', 'tue', 'wed', 'thu', 'fri']);
const DEFAULT_PAGE_SIZE = 12;
const MAX_PAGE_SIZE = 50;
const MAX_PAGES = 200;

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

function asObject(value) {
  return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
}

function toFiniteNumber(value) {
  if (value === null || value === undefined || value === '') return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

export function buildCatalogQuery(filters = {}) {
  const params = new URLSearchParams();
  const {
    query = '',
    neighborhood = '',
    sport = '',
    type = '',
    priceRange = 'all',
    facilities = [],
    sortBy = '',
  } = filters;

  if (query) params.set('q', query);
  if (neighborhood) params.set('neighborhood', neighborhood);
  if (sport) params.set('sport', sport);
  if (type) params.set('type', type);
  if (priceRange && priceRange !== 'all') params.set('price', priceRange);

  if (Array.isArray(facilities)) {
    const values = facilities.filter((value) => Boolean(value));
    if (values.length > 0) params.set('fac', values.join(','));
  }

  if (sortBy) params.set('sort', sortBy);

  return params;
}

export function mapApiClub(row) {
  if (!row || typeof row !== 'object') return null;

  const id = row.legacy_key || row.id;
  if (!id) return null;

  const type = asObject(row.type);
  const city = asObject(row.city);
  const neighborhood = asObject(row.neighborhood);
  const price = asObject(row.price);

  const sports = asArray(row.sports)
    .map((item) => (typeof item === 'string' ? item : item?.id))
    .filter(Boolean);
  const facilities = asArray(row.facilities)
    .map((item) => (typeof item === 'string' ? item : item?.id))
    .filter(Boolean);
  const imagePairs = asArray(row.images)
    .map((item) => {
      const url = typeof item === 'string' ? item : item?.url;
      const alt = typeof item === 'string' ? '' : item?.alt_text || '';
      return { url, alt };
    })
    .filter((item) => Boolean(item.url));
  const images = imagePairs.map((item) => item.url);
  const imageAlts = imagePairs.map((item) => item.alt);

  const social = {};
  if (row.instagram_handle) social.instagram = row.instagram_handle;
  if (row.telegram_handle) social.telegram = row.telegram_handle;

  const hours = {};
  for (const slot of asArray(row.hours)) {
    const day = slot?.day;
    if (!DAY_KEYS.has(day)) continue;

    if (slot.is_closed) {
      hours[day] = { open: 'closed', close: 'closed', note: slot.note || '' };
    } else {
      hours[day] = {
        open: slot.open_time || 'closed',
        close: slot.close_time || 'closed',
        note: slot.note || '',
      };
    }
  }

  return {
    id,
    apiId: row.id,
    legacyKey: row.legacy_key || null,
    slug: row.slug || '',
    name: row.name || '',
    type: type.name || '',
    city: city.name || 'مشهد',
    neighborhood: neighborhood.name || '',
    shortAddress: row.short_address || '',
    fullAddress: row.full_address || '',
    locationHint: row.location_hint || '',
    shortDescription: row.short_description || '',
    description: row.description || '',
    sports,
    facilities,
    images,
    imageAlts,
    hours,
    priceInfo: {
      hasPrice: Boolean(price.has_price),
      minToman: toFiniteNumber(price.min_toman),
      maxToman: toFiniteNumber(price.max_toman),
      label: price.label || 'استعلام قیمت',
    },
    phone: row.phone || '',
    website: row.website_url || '',
    social,
    managerName: '',
    status: 'published',
    isFeatured: Boolean(row.is_featured),
    updatedAtJalali: toJalaliDate(row.updated_at) || toJalaliDate(row.published_at) || '',
    createdAtOrder: toFiniteNumber(row.display_order) ?? 0,
    publishedAt: row.published_at || null,
    viewsCount: toFiniteNumber(row.views_count) ?? 0,
    searchImpressions: toFiniteNumber(row.search_impressions) ?? 0,
    phoneClicks: toFiniteNumber(row.phone_clicks) ?? 0,
  };
}

export async function fetchCatalogPage(filters = {}, options = {}) {
  const { page = 1, pageSize = DEFAULT_PAGE_SIZE, ...requestOptions } = options;
  const params = buildCatalogQuery(filters);
  const safePage = Math.max(1, Math.trunc(Number(page)) || 1);
  const safePageSize = Math.min(
    MAX_PAGE_SIZE,
    Math.max(1, Math.trunc(Number(pageSize)) || DEFAULT_PAGE_SIZE)
  );

  params.set('page', String(safePage));
  params.set('page_size', String(safePageSize));

  const data = await apiRequest(`${CATALOG_ENDPOINT}?${params.toString()}`, requestOptions);

  if (!data || !Array.isArray(data.results)) {
    throw new ApiError('پاسخ سرور در قالب درست نبود.', { status: 0, code: 'invalid_response' });
  }

  return {
    clubs: data.results.map(mapApiClub).filter(Boolean),
    total: Number(data.count) || 0,
    page: Number(data.current_page) || safePage,
    pageSize: Number(data.page_size) || safePageSize,
    totalPages: Number(data.total_pages) || 0,
  };
}

export async function fetchCatalogAll(filters = {}, options = {}) {
  const { pageSize: requestedPageSize, ...requestOptions } = options;
  const pageSize = Math.min(
    MAX_PAGE_SIZE,
    Math.max(1, Math.trunc(Number(requestedPageSize)) || 50)
  );
  const clubsById = new Map();
  let page = 1;
  let lastResult = null;

  while (page <= MAX_PAGES) {
    const result = await fetchCatalogPage(filters, { page, pageSize, ...requestOptions });
    lastResult = result;

    for (const club of result.clubs) {
      const key = club.apiId || club.id;
      if (!clubsById.has(key)) clubsById.set(key, club);
    }

    if (result.clubs.length === 0) break;
    if (page >= result.totalPages) break;
    if (result.clubs.length < pageSize) break;

    page += 1;
  }

  return {
    clubs: Array.from(clubsById.values()),
    total: lastResult?.total || 0,
    page: 1,
    pageSize,
    totalPages: lastResult?.totalPages || 0,
  };
}

export function buildClubDetailUrl(identifier) {
  return `${CATALOG_ENDPOINT}${encodeURIComponent(String(identifier))}/`;
}

export async function fetchApiClub(identifier, options = {}) {
  const clean = String(identifier || '').trim();
  if (!clean) {
    throw new ApiError('شناسه باشگاه الزامی است.', {
      status: 400,
      code: 'missing_identifier',
    });
  }

  const data = await apiGet(buildClubDetailUrl(clean), options);
  if (!data || typeof data !== 'object' || !data.id) {
    throw new ApiError('پاسخ سرور در قالب درست نبود.', {
      status: 0,
      code: 'invalid_response',
    });
  }

  return mapApiClub(data);
}

export function resolveCatalogSource({
  apiMode,
  apiLoaded,
  apiError,
  apiClubs,
  localClubs,
}) {
  if (!apiMode) return { source: 'local', clubs: localClubs, error: null };
  if (apiError) return { source: 'local', clubs: localClubs, error: apiError };
  if (apiLoaded) return { source: 'api', clubs: apiClubs, error: null };
  return { source: 'loading', clubs: [], error: null };
}

export const CATALOG_CATEGORIES_ENDPOINT = '/api/catalog/categories/';
export const CATALOG_SPORTS_ENDPOINT = '/api/catalog/sports/';
export const CATALOG_FACILITIES_ENDPOINT = '/api/catalog/facilities/';
export const CATALOG_NEIGHBORHOODS_ENDPOINT = '/api/catalog/neighborhoods/';
export const CATALOG_CLUB_TYPES_ENDPOINT = '/api/catalog/club-types/';

let referenceCache = null;

export function clearCatalogReferenceCache() {
  referenceCache = null;
}

export function mapApiCategory(row) {
  if (!row || typeof row !== 'object' || !row.id) return null;
  return {
    id: String(row.id),
    name: row.name || '',
    slug: row.slug || String(row.id),
    description: row.description || '',
    image: row.image_url || row.image || '',
    displayOrder: toFiniteNumber(row.display_order) ?? 0,
    sportsCount: toFiniteNumber(row.sports_count) ?? 0,
  };
}

export function mapApiSport(row) {
  if (!row || typeof row !== 'object' || !row.id) return null;
  return {
    id: String(row.id),
    categoryId: row.category_id || row.categoryId || '',
    categoryName: row.category_name || '',
    categorySlug: row.category_slug || '',
    categoryDescription: row.category_description || '',
    name: row.name || '',
    shortSummary: row.short_summary || row.shortSummary || '',
    description: row.description || '',
    image: row.image_url || row.image || '',
    clubsCount: toFiniteNumber(row.clubs_count) ?? 0,
  };
}

export function mapApiFacility(row) {
  if (!row || typeof row !== 'object' || !row.id) return null;
  return {
    id: String(row.id),
    name: row.name || '',
    isStandard: row.is_standard !== false,
    displayOrder: toFiniteNumber(row.display_order) ?? 0,
  };
}

export function mapApiNeighborhood(row) {
  if (!row || typeof row !== 'object' || !row.name) return null;
  return {
    id: toFiniteNumber(row.id),
    cityId: toFiniteNumber(row.city_id),
    citySlug: row.city_slug || '',
    cityName: row.city_name || '',
    name: row.name,
    slug: row.slug || '',
    displayOrder: toFiniteNumber(row.display_order) ?? 0,
    clubsCount: toFiniteNumber(row.clubs_count) ?? 0,
  };
}

export function mapApiClubType(row) {
  if (!row || typeof row !== 'object' || !row.name) return null;
  return {
    id: toFiniteNumber(row.id),
    name: row.name,
    slug: row.slug || '',
    displayOrder: toFiniteNumber(row.display_order) ?? 0,
    clubsCount: toFiniteNumber(row.clubs_count) ?? 0,
  };
}

function assertListPayload(data) {
  if (!data || !Array.isArray(data.results)) {
    throw new ApiError('پاسخ سرور در قالب درست نبود.', { status: 0, code: 'invalid_response' });
  }
  return data.results;
}

export async function fetchCatalogCategories(options = {}) {
  const data = await apiGet(CATALOG_CATEGORIES_ENDPOINT, options);
  return assertListPayload(data).map(mapApiCategory).filter(Boolean);
}

export async function fetchCatalogSports(filters = {}, options = {}) {
  const params = new URLSearchParams();
  if (filters.category && filters.category !== 'all') params.set('category', filters.category);
  if (filters.query) params.set('q', filters.query);
  if (filters.city) params.set('city', filters.city);
  const qs = params.toString();
  const url = qs ? `${CATALOG_SPORTS_ENDPOINT}?${qs}` : CATALOG_SPORTS_ENDPOINT;
  const data = await apiGet(url, options);
  return assertListPayload(data).map(mapApiSport).filter(Boolean);
}

export function buildSportDetailUrl(identifier, city = '') {
  const base = `${CATALOG_SPORTS_ENDPOINT}${encodeURIComponent(String(identifier))}/`;
  if (!city) return base;
  const params = new URLSearchParams({ city });
  return `${base}?${params.toString()}`;
}

export async function fetchCatalogSport(identifier, options = {}) {
  const { city = '', ...requestOptions } = options;
  const clean = String(identifier || '').trim();
  if (!clean) {
    throw new ApiError('شناسه رشته ورزشی الزامی است.', {
      status: 400,
      code: 'missing_identifier',
    });
  }
  const data = await apiGet(buildSportDetailUrl(clean, city), requestOptions);
  if (!data || typeof data !== 'object' || !data.id) {
    throw new ApiError('پاسخ سرور در قالب درست نبود.', {
      status: 0,
      code: 'invalid_response',
    });
  }
  return mapApiSport(data);
}

export async function fetchCatalogFacilities(options = {}) {
  const data = await apiGet(CATALOG_FACILITIES_ENDPOINT, options);
  return assertListPayload(data).map(mapApiFacility).filter(Boolean);
}

export async function fetchCatalogNeighborhoods(options = {}) {
  const { city = '', ...requestOptions } = options;
  const qs = city ? `?${new URLSearchParams({ city }).toString()}` : '';
  const data = await apiGet(`${CATALOG_NEIGHBORHOODS_ENDPOINT}${qs}`, requestOptions);
  return assertListPayload(data).map(mapApiNeighborhood).filter(Boolean);
}

export async function fetchCatalogClubTypes(options = {}) {
  const { city = '', ...requestOptions } = options;
  const qs = city ? `?${new URLSearchParams({ city }).toString()}` : '';
  const data = await apiGet(`${CATALOG_CLUB_TYPES_ENDPOINT}${qs}`, requestOptions);
  return assertListPayload(data).map(mapApiClubType).filter(Boolean);
}

export async function fetchCatalogReferenceData(options = {}) {
  const { force = false, ...requestOptions } = options;
  if (referenceCache && !force) return referenceCache;

  const [categories, sports, facilities, neighborhoods, clubTypes] = await Promise.all([
    fetchCatalogCategories(requestOptions),
    fetchCatalogSports({}, requestOptions),
    fetchCatalogFacilities(requestOptions),
    fetchCatalogNeighborhoods(requestOptions),
    fetchCatalogClubTypes(requestOptions),
  ]);

  referenceCache = {
    categories,
    sports,
    facilities,
    neighborhoods,
    clubTypes,
  };
  return referenceCache;
}