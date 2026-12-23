import test from 'node:test';
import assert from 'node:assert/strict';
import {
  clearCatalogReferenceCache,
  fetchCatalogCategories,
  fetchCatalogClubTypes,
  fetchCatalogFacilities,
  fetchCatalogNeighborhoods,
  fetchCatalogPage,
  fetchCatalogReferenceData,
  fetchCatalogSport,
  fetchCatalogSports,
  mapApiCategory,
  mapApiClubType,
  mapApiFacility,
  mapApiNeighborhood,
  mapApiSport,
} from '../js/api/catalog.js';

function jsonResponse(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

test('catalog reference mappers normalize snake_case payloads safely', () => {
  assert.deepEqual(
    mapApiCategory({
      id: 'aquatics',
      name: 'آبی',
      slug: 'aquatics',
      description: 'شرح',
      image_url: '/cat.jpg',
      display_order: 2,
      sports_count: 5,
    }),
    {
      id: 'aquatics',
      name: 'آبی',
      slug: 'aquatics',
      description: 'شرح',
      image: '/cat.jpg',
      displayOrder: 2,
      sportsCount: 5,
    },
  );

  assert.deepEqual(
    mapApiSport({
      id: 'swimming',
      category_id: 'aquatics',
      category_name: 'آبی',
      category_slug: 'aquatics',
      category_description: 'شرح دسته',
      name: 'شنا',
      short_summary: 'خلاصه',
      description: 'توضیح',
      image_url: '/sport.jpg',
      clubs_count: 3,
    }),
    {
      id: 'swimming',
      categoryId: 'aquatics',
      categoryName: 'آبی',
      categorySlug: 'aquatics',
      categoryDescription: 'شرح دسته',
      name: 'شنا',
      shortSummary: 'خلاصه',
      description: 'توضیح',
      image: '/sport.jpg',
      clubsCount: 3,
    },
  );

  assert.equal(mapApiFacility({ id: 'parking', name: 'پارکینگ', is_standard: true, display_order: 1 }).isStandard, true);
  assert.equal(mapApiNeighborhood({ id: 1, city_id: 1, city_slug: 'mashhad', city_name: 'مشهد', name: 'سجاد', slug: 'sajjad', display_order: 1, clubs_count: 4 }).clubsCount, 4);
  assert.equal(mapApiClubType({ id: 2, name: 'باشگاه بدنسازی', slug: 'bodybuilding-gym', display_order: 2, clubs_count: 7 }).clubsCount, 7);
  assert.equal(mapApiCategory(null), null);
  assert.equal(mapApiSport({}), null);
});

test('catalog reference fetchers build URLs, cache bundle, and support sport detail', async () => {
  clearCatalogReferenceCache();
  const seen = [];
  globalThis.fetch = async (url) => {
    const target = String(url);
    seen.push(target);
    if (target.includes('/api/catalog/categories/')) {
      return jsonResponse({ count: 1, results: [{ id: 'aquatics', name: 'آبی', sports_count: 1 }] });
    }
    if (target.includes('/api/catalog/sports/swimming/')) {
      return jsonResponse({ id: 'swimming', category_id: 'aquatics', category_name: 'آبی', name: 'شنا', clubs_count: 2 });
    }
    if (target.includes('/api/catalog/sports/missing/')) {
      return jsonResponse({ detail: 'یافت نشد', code: 'not_found' }, 404);
    }
    if (target.includes('/api/catalog/sports/')) {
      return jsonResponse({ count: 1, results: [{ id: 'swimming', category_id: 'aquatics', name: 'شنا', clubs_count: 2 }] });
    }
    if (target.includes('/api/catalog/facilities/')) {
      return jsonResponse({ count: 1, results: [{ id: 'parking', name: 'پارکینگ' }] });
    }
    if (target.includes('/api/catalog/neighborhoods/')) {
      return jsonResponse({ count: 1, results: [{ id: 1, name: 'سجاد', slug: 'sajjad', clubs_count: 4 }] });
    }
    if (target.includes('/api/catalog/club-types/')) {
      return jsonResponse({ count: 1, results: [{ id: 1, name: 'مجموعه آبی', slug: 'aquatics-complex', clubs_count: 2 }] });
    }
    return jsonResponse({ detail: 'unexpected' }, 500);
  };

  assert.equal((await fetchCatalogCategories()).length, 1);
  assert.equal((await fetchCatalogSports({ category: 'aquatics', query: 'شنا' })).length, 1);
  assert.equal(seen[1], '/api/catalog/sports/?category=aquatics&q=%D8%B4%D9%86%D8%A7');

  assert.equal((await fetchCatalogSport('swimming')).clubsCount, 2);
  await assert.rejects(() => fetchCatalogSport('   '), { code: 'missing_identifier' });
  await assert.rejects(() => fetchCatalogSport('missing'), { status: 404, code: 'not_found' });

  assert.equal((await fetchCatalogFacilities()).length, 1);
  assert.equal((await fetchCatalogNeighborhoods({ city: 'mashhad' })).length, 1);
  assert.equal((await fetchCatalogClubTypes({ city: 'mashhad' })).length, 1);

  const beforeCache = seen.length;
  const firstRef = await fetchCatalogReferenceData();
  const secondRef = await fetchCatalogReferenceData();
  assert.equal(firstRef, secondRef);
  assert.equal(seen.length, beforeCache + 5, 'second call should reuse in-memory cache');

  clearCatalogReferenceCache();
});

test('fetchCatalogPage requests exact server-side page and page_size', async () => {
  let requestedUrl = '';
  globalThis.fetch = async (url) => {
    requestedUrl = String(url);
    return jsonResponse({
      count: 25,
      total_pages: 3,
      current_page: 2,
      page_size: 12,
      results: [{ id: 'uuid-1', legacy_key: 'club-1', name: 'باشگاه نمونه' }],
    });
  };

  const result = await fetchCatalogPage(
    { neighborhood: 'سجاد', sortBy: 'newest' },
    { page: 2, pageSize: 12 },
  );
  assert.match(requestedUrl, /\/api\/catalog\/clubs\/\?/);
  assert.match(requestedUrl, /page=2/);
  assert.match(requestedUrl, /page_size=12/);
  assert.match(requestedUrl, /sort=newest/);
  assert.equal(result.total, 25);
  assert.equal(result.totalPages, 3);
  assert.equal(result.page, 2);
  assert.equal(result.pageSize, 12);
  assert.equal(result.clubs.length, 1);
});
