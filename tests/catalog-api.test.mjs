import test from 'node:test';
import assert from 'node:assert/strict';
import { INITIAL_CLUBS } from '../js/data.js';
import {
  saveClubs,
} from '../js/storage.js';
import {
  toggleClubFavorite,
  isClubFavorite,
} from '../js/favorites.js';
import {
  getCompareIds,
  toggleCompareClub,
  isInCompare,
  getComparedClubs,
} from '../js/comparison.js';
import {
  apiRequest,
  ApiError,
} from '../js/api/client.js';
import {
  buildCatalogQuery,
  mapApiClub,
  fetchCatalogPage,
  fetchCatalogAll,
  buildClubDetailUrl,
  fetchApiClub,
  resolveCatalogSource,
} from '../js/api/catalog.js';
import { toJalaliDate } from '../js/date.js';

const originalFetch = globalThis.fetch;

function jsonResponse(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function makeClubRow(overrides = {}) {
  return {
    id: '11111111-1111-1111-1111-111111111111',
    legacy_key: 'club-sajjad-arena',
    slug: 'sajjad-grand-arena',
    name: 'مجموعه ورزشی سجاد آرنا',
    type: { id: 'type-1', name: 'مجموعه چندمنظوره', slug: 'multipurpose-complex' },
    city: { id: 1, name: 'مشهد', slug: 'mashhad' },
    neighborhood: { id: 2, name: 'سجاد', slug: 'sajjad' },
    short_address: 'بلوار سجاد',
    full_address: 'مشهد، سجاد',
    location_hint: '',
    short_description: 'توضیح کوتاه',
    description: 'توضیح',
    sports: [{ id: 'futsal', name: 'فوتسال', category_id: 'ball' }],
    facilities: [{ id: 'parking', name: 'پارکینگ' }],
    images: [{ url: '/src/assets/images/test.jpg', alt_text: '', is_primary: true, sort_order: 0 }],
    hours: [
      { day: 'sat', is_closed: false, open_time: '07:00', close_time: '23:00', note: '' },
      { day: 'fri', is_closed: true, open_time: null, close_time: null, note: 'تعطیل' },
    ],
    price: {
      has_price: true,
      min_toman: 1000000,
      max_toman: 2000000,
      label: '۱ تا ۲ میلیون تومان',
    },
    phone: '05100000000',
    website_url: '',
    instagram_handle: '',
    telegram_handle: '',
    is_featured: true,
    display_order: 1,
    views_count: 10,
    search_impressions: 20,
    phone_clicks: 3,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    published_at: '2026-01-01T00:00:00Z',
    ...overrides,
  };
}

test('catalog mapper preserves legacy_key and converts API shapes to UI shape', () => {
  const row = makeClubRow();
  const club = mapApiClub(row);

  assert.equal(club.id, 'club-sajjad-arena');
  assert.equal(club.apiId, row.id);
  assert.equal(club.legacyKey, row.legacy_key);
  assert.equal(club.type, 'مجموعه چندمنظوره');
  assert.equal(club.city, 'مشهد');
  assert.equal(club.neighborhood, 'سجاد');
  assert.deepEqual(club.sports, ['futsal']);
  assert.deepEqual(club.facilities, ['parking']);
  assert.deepEqual(club.images, ['/src/assets/images/test.jpg']);
  assert.deepEqual(club.imageAlts, ['']);
  assert.equal(club.hours.sat.open, '07:00');
  assert.equal(club.hours.fri.open, 'closed');
  assert.equal(club.priceInfo.hasPrice, true);
  assert.equal(club.priceInfo.minToman, 1000000);
  assert.equal(club.priceInfo.maxToman, 2000000);
  assert.equal(club.isFeatured, true);
  assert.equal(club.viewsCount, 10);
  assert.equal(club.searchImpressions, 20);
  assert.equal(club.phoneClicks, 3);
});

test('catalog query builder sends filters and sort without pagination defaults', () => {
  const params = buildCatalogQuery({
    query: 'سجاد',
    neighborhood: 'سجاد',
    sport: 'padel',
    type: 'باشگاه راکتی',
    priceRange: '1m_2m',
    facilities: ['parking', 'wifi'],
    sortBy: 'alpha_asc',
  });

  assert.equal(params.get('q'), 'سجاد');
  assert.equal(params.get('neighborhood'), 'سجاد');
  assert.equal(params.get('sport'), 'padel');
  assert.equal(params.get('type'), 'باشگاه راکتی');
  assert.equal(params.get('price'), '1m_2m');
  assert.equal(params.get('fac'), 'parking,wifi');
  assert.equal(params.get('sort'), 'alpha_asc');
  assert.equal(params.has('page'), false);
  assert.equal(params.has('page_size'), false);
});

test('catalog page request is a credentialed GET without CSRF and maps results', async () => {
  const calls = [];
  globalThis.fetch = async (url, options) => {
    calls.push({ url: String(url), options });
    return jsonResponse({
      count: 1,
      total_pages: 1,
      current_page: 2,
      page_size: 12,
      results: [makeClubRow()],
    });
  };

  try {
    const result = await fetchCatalogPage(
      {
        neighborhood: 'سجاد',
        sport: 'padel',
        type: 'باشگاه راکتی',
        priceRange: '1m_2m',
        facilities: ['parking'],
        sortBy: 'alpha_asc',
      },
      { page: 2, pageSize: 12, retries: 0 }
    );

    assert.equal(calls.length, 1);
    assert.equal(calls[0].options.method, 'GET');
    assert.equal(calls[0].options.credentials, 'include');
    assert.equal(calls[0].options.headers['X-CSRFToken'], undefined);
    assert.equal(calls[0].options.headers['X-CSRF-Token'], undefined);

    const url = new URL(calls[0].url, 'http://localhost');
    assert.equal(url.pathname, '/api/catalog/clubs/');
    assert.equal(url.searchParams.get('page'), '2');
    assert.equal(url.searchParams.get('page_size'), '12');
    assert.equal(url.searchParams.get('neighborhood'), 'سجاد');
    assert.equal(url.searchParams.get('sport'), 'padel');
    assert.equal(url.searchParams.get('type'), 'باشگاه راکتی');
    assert.equal(url.searchParams.get('price'), '1m_2m');
    assert.equal(url.searchParams.get('fac'), 'parking');
    assert.equal(url.searchParams.get('sort'), 'alpha_asc');

    assert.equal(result.clubs.length, 1);
    assert.equal(result.clubs[0].id, 'club-sajjad-arena');
    assert.equal(result.total, 1);
    assert.equal(result.page, 2);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('catalog API returns invalid_query_parameter error for 400 without retry', async () => {
  let attempts = 0;
  globalThis.fetch = async () => {
    attempts += 1;
    return jsonResponse({
      detail: 'price نامعتبر است.',
      code: 'invalid_query_parameter',
      parameter: 'price',
    }, 400);
  };

  try {
    await assert.rejects(
      fetchCatalogPage({ priceRange: 'bad' }, { retries: 1 }),
      (error) => {
        assert.ok(error instanceof ApiError);
        assert.equal(error.status, 400);
        assert.equal(error.code, 'invalid_query_parameter');
        return true;
      }
    );
    assert.equal(attempts, 1);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('catalog API returns http_500 without retry when retries are disabled', async () => {
  let attempts = 0;
  globalThis.fetch = async () => {
    attempts += 1;
    return jsonResponse({ detail: 'سرور در دسترس نیست.' }, 500);
  };

  try {
    await assert.rejects(
      fetchCatalogPage({}, { retries: 0 }),
      (error) => {
        assert.ok(error instanceof ApiError);
        assert.equal(error.status, 500);
        assert.equal(error.code, 'http_500');
        return true;
      }
    );
    assert.equal(attempts, 1);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('catalog API retries a transient 503 and succeeds', async () => {
  let attempts = 0;
  globalThis.fetch = async () => {
    attempts += 1;
    if (attempts === 1) {
      return jsonResponse({ detail: 'موقتاً در دسترس نیست.' }, 503);
    }
    return jsonResponse({
      count: 1,
      total_pages: 1,
      current_page: 1,
      page_size: 12,
      results: [makeClubRow()],
    });
  };

  try {
    const result = await fetchCatalogPage({}, { retries: 1, retryDelayMs: 0 });
    assert.equal(attempts, 2);
    assert.equal(result.clubs.length, 1);
    assert.equal(result.clubs[0].id, 'club-sajjad-arena');
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('catalog API maps network errors to network_error', async () => {
  globalThis.fetch = async () => {
    throw new TypeError('Failed to fetch');
  };

  try {
    await assert.rejects(
      fetchCatalogPage({}, { retries: 0 }),
      (error) => {
        assert.ok(error instanceof ApiError);
        assert.equal(error.code, 'network_error');
        return true;
      }
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('catalog API reports timeout when the request exceeds the timeout', async () => {
  globalThis.fetch = (url, options) => new Promise((resolve, reject) => {
    options.signal.addEventListener('abort', () => {
      reject(new DOMException('Aborted', 'AbortError'));
    });
  });

  try {
    await assert.rejects(
      fetchCatalogPage({}, { timeout: 20, retries: 0 }),
      (error) => {
        assert.ok(error instanceof ApiError);
        assert.equal(error.code, 'timeout');
        return true;
      }
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('catalog API propagates external abort as aborted', async () => {
  const controller = new AbortController();
  globalThis.fetch = (url, options) => new Promise((resolve, reject) => {
    options.signal.addEventListener('abort', () => {
      reject(new DOMException('Aborted', 'AbortError'));
    });
  });

  try {
    const request = fetchCatalogPage({}, { signal: controller.signal, retries: 0 });
    controller.abort();

    await assert.rejects(request, (error) => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.code, 'aborted');
      return true;
    });
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('catalog API paginates all pages and merges without duplicates', async () => {
  const calls = [];
  globalThis.fetch = async (url) => {
    const page = Number(new URL(String(url), 'http://localhost').searchParams.get('page'));
    calls.push(String(url));

    if (page === 1) {
      return jsonResponse({
        count: 3,
        total_pages: 2,
        current_page: 1,
        page_size: 2,
        results: [
          makeClubRow({ id: '22222222-2222-2222-2222-222222222222', legacy_key: 'club-a' }),
          makeClubRow({ id: '33333333-3333-3333-3333-333333333333', legacy_key: 'club-b' }),
        ],
      });
    }

    return jsonResponse({
      count: 3,
      total_pages: 2,
      current_page: 2,
      page_size: 2,
      results: [
        makeClubRow({ id: '44444444-4444-4444-4444-444444444444', legacy_key: 'club-c' }),
      ],
    });
  };

  try {
    const result = await fetchCatalogAll(
      { neighborhood: 'سجاد', sortBy: 'alpha_asc' },
      { pageSize: 2 }
    );

    assert.equal(calls.length, 2);
    assert.equal(result.clubs.length, 3);
    assert.equal(result.total, 3);
    assert.equal(result.totalPages, 2);

    const firstUrl = new URL(calls[0], 'http://localhost');
    assert.equal(firstUrl.searchParams.get('neighborhood'), 'سجاد');
    assert.equal(firstUrl.searchParams.get('sort'), 'alpha_asc');
    assert.equal(firstUrl.searchParams.get('page_size'), '2');
    assert.equal(firstUrl.searchParams.get('page'), '1');
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('catalog empty API result is not replaced by LocalStorage fallback', () => {
  const localClubs = INITIAL_CLUBS.filter((club) => club.status === 'published');
  const resolved = resolveCatalogSource({
    apiMode: true,
    apiLoaded: true,
    apiError: null,
    apiClubs: [],
    localClubs,
  });

  assert.equal(resolved.source, 'api');
  assert.equal(resolved.clubs.length, 0);
});

test('catalog source resolves loading, API, and local fallback states', () => {
  const localClubs = INITIAL_CLUBS.filter((club) => club.status === 'published');
  const apiClubs = [mapApiClub(makeClubRow())];

  assert.equal(resolveCatalogSource({
    apiMode: false,
    apiLoaded: true,
    apiError: null,
    apiClubs: [],
    localClubs,
  }).source, 'local');

  assert.equal(resolveCatalogSource({
    apiMode: true,
    apiLoaded: false,
    apiError: null,
    apiClubs: [],
    localClubs,
  }).source, 'loading');

  const errorResult = resolveCatalogSource({
    apiMode: true,
    apiLoaded: false,
    apiError: new Error('failed'),
    apiClubs: [],
    localClubs,
  });
  assert.equal(errorResult.source, 'error');
  assert.equal(errorResult.clubs.length, 0);

  const apiResult = resolveCatalogSource({
    apiMode: true,
    apiLoaded: true,
    apiError: null,
    apiClubs,
    localClubs,
  });
  assert.equal(apiResult.source, 'api');
  assert.equal(apiResult.clubs[0].id, 'club-sajjad-arena');
});

test('mapped legacy IDs work with favorites, compare, and the two-club cap', () => {
  const originalWindow = globalThis.window;
  const values = new Map();
  globalThis.window = {
    localStorage: {
      getItem: (key) => values.get(key) ?? null,
      setItem: (key, value) => values.set(key, String(value)),
      removeItem: (key) => values.delete(key),
    },
  };

  try {
    const first = mapApiClub(makeClubRow());
    const second = mapApiClub(makeClubRow({
      id: '22222222-2222-2222-2222-222222222222',
      legacy_key: 'club-vakilabad-aquatics',
    }));
    const third = mapApiClub(makeClubRow({
      id: '33333333-3333-3333-3333-333333333333',
      legacy_key: 'club-api-only',
    }));

    saveClubs([first, second, third]);
    toggleClubFavorite(first.id);
    toggleCompareClub(first.id);
    toggleCompareClub(second.id);

    assert.equal(isClubFavorite(first.id), true);
    assert.equal(isInCompare(first.id), true);
    assert.deepEqual(getComparedClubs().map((club) => club.id), [first.id, second.id]);

    const thirdResult = toggleCompareClub(third.id);
    assert.equal(thirdResult.status, 'limit_reached');
    assert.equal(getCompareIds().length, 2);
  } finally {
    globalThis.window = originalWindow;
  }
});

test('mapper preserves image URLs and alt text without misaligning entries', () => {
  const club = mapApiClub(
    makeClubRow({
      images: [
        { url: '/src/assets/images/1.jpg', alt_text: 'پارکینگ', is_primary: true, sort_order: 0 },
        { url: '', alt_text: 'بدون آدرس', is_primary: false, sort_order: 1 },
        { url: '/src/assets/images/3.jpg', alt_text: 'سالن اصلی', is_primary: false, sort_order: 2 },
      ],
    })
  );

  assert.deepEqual(club.images, ['/src/assets/images/1.jpg', '/src/assets/images/3.jpg']);
  assert.deepEqual(club.imageAlts, ['پارکینگ', 'سالن اصلی']);
});

test('detail fetch requests the encoded identifier and maps the API club', async () => {
  const row = makeClubRow();
  const calls = [];
  globalThis.fetch = async (url, options) => {
    calls.push({ url: String(url), options });
    return jsonResponse(row);
  };

  try {
    const club = await fetchApiClub('club-sajjad-arena', { retries: 0 });

    assert.equal(calls.length, 1);
    assert.equal(calls[0].options.method, 'GET');
    assert.equal(calls[0].options.credentials, 'include');
    assert.equal(calls[0].options.headers['X-CSRFToken'], undefined);
    assert.equal(calls[0].options.headers['X-CSRF-Token'], undefined);

    const url = new URL(calls[0].url, 'http://localhost');
    assert.equal(url.pathname, '/api/catalog/clubs/club-sajjad-arena/');
    assert.equal(url.searchParams.size, 0);

    assert.equal(club.id, 'club-sajjad-arena');
    assert.equal(club.apiId, row.id);
    assert.equal(club.updatedAtJalali, '۱۴۰۴/۱۰/۱۱');
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('detail URL builder encodes identifiers', () => {
  assert.equal(buildClubDetailUrl('club-sajjad-arena'), '/api/catalog/clubs/club-sajjad-arena/');
  assert.equal(buildClubDetailUrl('a/b'), '/api/catalog/clubs/a%2Fb/');
});

test('detail 404 is not retried and surfaces not_found', async () => {
  let attempts = 0;
  globalThis.fetch = async () => {
    attempts += 1;
    return jsonResponse({ detail: 'باشگاه یافت نشد.', code: 'not_found' }, 404);
  };

  try {
    await assert.rejects(
      fetchApiClub('missing-club', { retries: 1 }),
      (error) => {
        assert.ok(error instanceof ApiError);
        assert.equal(error.status, 404);
        assert.equal(error.code, 'not_found');
        return true;
      }
    );
    assert.equal(attempts, 1);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('detail transient 503 is retried', async () => {
  let attempts = 0;
  globalThis.fetch = async () => {
    attempts += 1;
    if (attempts === 1) {
      return jsonResponse({ detail: 'موقتاً در دسترس نیست.' }, 503);
    }
    return jsonResponse(makeClubRow());
  };

  try {
    const club = await fetchApiClub('club-sajjad-arena', {
      retries: 1,
      retryDelayMs: 0,
    });
    assert.equal(attempts, 2);
    assert.equal(club.id, 'club-sajjad-arena');
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('API-only clubs use the UUID as canonical ID and still work with favorites/compare', () => {
  const originalWindow = globalThis.window;
  const values = new Map();
  globalThis.window = {
    localStorage: {
      getItem: (key) => values.get(key) ?? null,
      setItem: (key, value) => values.set(key, String(value)),
      removeItem: (key) => values.delete(key),
    },
  };

  try {
    const row = makeClubRow({
      id: '44444444-4444-4444-4444-444444444444',
      legacy_key: null,
    });
    const club = mapApiClub(row);

    assert.equal(club.id, row.id);
    assert.equal(club.apiId, row.id);
    assert.equal(club.legacyKey, null);

    saveClubs([club]);
    toggleClubFavorite(club.id);
    toggleCompareClub(club.id);

    assert.equal(isClubFavorite(club.id), true);
    assert.equal(isInCompare(club.id), true);
    assert.deepEqual(getComparedClubs().map((item) => item.id), [club.id]);
  } finally {
    globalThis.window = originalWindow;
  }
});

test('Jalali formatter uses the Tehran timezone and Persian calendar', () => {
  assert.equal(toJalaliDate('2026-01-01T00:00:00Z'), '۱۴۰۴/۱۰/۱۱');
  assert.equal(toJalaliDate('2026-03-21T00:00:00Z'), '۱۴۰۵/۰۱/۰۱');
  assert.equal(toJalaliDate(''), '');
  assert.equal(toJalaliDate('not-a-date'), '');
});

test('mapper derives the Jalali updated date from published_at when needed', () => {
  const club = mapApiClub(
    makeClubRow({
      updated_at: null,
      published_at: '2026-03-21T00:00:00Z',
    })
  );
  assert.equal(club.updatedAtJalali, '۱۴۰۵/۰۱/۰۱');
});