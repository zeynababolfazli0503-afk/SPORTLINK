import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');

function createFakeElement(id = '') {
  const listeners = new Map();
  const attrs = new Map();
  let _innerHTML = '';
  return {
    id,
    hidden: false,
    disabled: false,
    value: '',
    dataset: {},
    style: {},
    get innerHTML() {
      return _innerHTML;
    },
    set innerHTML(val) {
      _innerHTML = String(val);
    },
    setAttribute(k, v) {
      attrs.set(k, String(v));
    },
    getAttribute(k) {
      return attrs.get(k) ?? null;
    },
    removeAttribute(k) {
      attrs.delete(k);
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    click() {
      for (const fn of listeners.get('click') || []) {
        fn({ target: this });
      }
    },
    querySelectorAll() {
      return [];
    },
  };
}

function installFakeDom(ids = []) {
  const elements = new Map();
  for (const id of ids) {
    elements.set(id, createFakeElement(id));
  }
  const origDocument = globalThis.document;
  const origWindow = globalThis.window;
  const origLocalStorage = globalThis.localStorage;
  const origFetch = globalThis.fetch;

  const store = new Map();
  const fakeLocalStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
    clear: () => store.clear(),
  };

  globalThis.localStorage = fakeLocalStorage;
  globalThis.document = {
    cookie: '',
    getElementById(id) {
      if (elements.has(id)) return elements.get(id);
      for (const el of elements.values()) {
        if (el.innerHTML.includes(`id="${id}"`)) {
          if (!el.__children) el.__children = new Map();
          if (!el.__children.has(id)) el.__children.set(id, createFakeElement(id));
          return el.__children.get(id);
        }
      }
      return null;
    },
    createElement: (tag) => createFakeElement(tag),
    querySelectorAll: () => [],
  };
  globalThis.window = {
    location: { href: 'http://localhost/pages/compare.html', search: '' },
    localStorage: fakeLocalStorage,
  };

  const restore = () => {
    globalThis.document = origDocument;
    globalThis.window = origWindow;
    globalThis.localStorage = origLocalStorage;
    globalThis.fetch = origFetch;
  };

  const getDynamicEl = (parentId, childId) => {
    const parent = elements.get(parentId);
    if (!parent?.__children) return null;
    return parent.__children.get(childId) || null;
  };

  return { elements, restore, getDynamicEl };
}

test('home.js API mode shows explicit error and retry buttons without silent local fallback', () => {
  const src = fs.readFileSync(path.join(ROOT, 'js/pages/home.js'), 'utf8');
  assert.match(src, /home-clubs-retry-btn/);
  assert.match(src, /home-ref-retry-btn/);
  assert.match(src, /role="alert"/);
  assert.match(src, /aria-busy/);
  assert.doesNotMatch(src, /clubsOk \? clubsOutcome\.value\.clubs : fallback\.clubs/);
  assert.doesNotMatch(src, /refOk \? refOutcome\.value\.categories : fallback\.categories/);
  const apiSection = src.slice(src.indexOf('const loadClubsFromApi'));
  assert.doesNotMatch(apiSection, /getLocalPayload\(/);
  assert.doesNotMatch(apiSection, /getPublishedClubs\(/);
});

test('sport-detail.js API mode shows error states and Retry buttons without silent local fallback', () => {
  const src = fs.readFileSync(path.join(ROOT, 'js/pages/sport-detail.js'), 'utf8');
  assert.match(src, /sport-detail-retry-btn/);
  assert.match(src, /sport-clubs-retry-btn/);
  assert.match(src, /role="alert"/);
  const catchClubsIdx = src.indexOf('دریافت فهرست باشگاه‌ها ممکن نشد');
  assert.ok(catchClubsIdx > -1);
  const clubsErrBlock = src.slice(Math.max(0, catchClubsIdx - 200), catchClubsIdx + 500);
  assert.doesNotMatch(clubsErrBlock, /getPublishedClubs\(/);
  const detailErrIdx = src.indexOf('دریافت اطلاعات رشته ممکن نشد');
  assert.ok(detailErrIdx > -1);
  const detailErrBlock = src.slice(Math.max(0, detailErrIdx - 200), detailErrIdx + 500);
  assert.doesNotMatch(detailErrBlock, /SPORTS\.find\(/);
});

test('compare.js renders loading, empty, error, and retry states accurately', async () => {
  const { elements, restore, getDynamicEl } = installFakeDom([
    'compare-guest-notice',
    'compare-selectors',
    'compare-content',
  ]);
  const { initComparePage } = await import('../js/pages/compare.js');
  const { setCachedUser } = await import('../js/auth.js');
  const { clearCompareCache } = await import('../js/comparison.js');
  const { clearCatalogCache } = await import('../js/api/resolver.js').catch(() => ({ clearCatalogCache: null }));

  try {
    setCachedUser({
      id: 'u-compare-1',
      first_name: 'تست',
      last_name: 'مقایسه',
      mobile: '09150000009',
      role: 'user',
    });
    clearCompareCache();
    if (clearCatalogCache) clearCatalogCache();

    // 1. Loading & Empty states
    let resolveCompare;
    let resolveCatalog;
    globalThis.fetch = (url) => {
      const target = String(url);
      if (target.includes('/api/user/compare/')) {
        return new Promise((res) => {
          resolveCompare = () =>
            res(
              new Response(
                JSON.stringify({ max_compare: 2, club_ids: [], clubs: [] }),
                { status: 200, headers: { 'content-type': 'application/json' } }
              )
            );
        });
      }
      return new Promise((res) => {
        resolveCatalog = () =>
          res(
            new Response(
              JSON.stringify({ count: 0, total_pages: 1, current_page: 1, page_size: 50, results: [] }),
              { status: 200, headers: { 'content-type': 'application/json' } }
            )
          );
      });
    };

    initComparePage();
    assert.equal(elements.get('compare-content').getAttribute('aria-busy'), 'true');
    assert.match(elements.get('compare-content').innerHTML, /در حال بارگذاری/);
    assert.equal(elements.get('compare-selectors').getAttribute('aria-busy'), 'true');

    resolveCompare();
    if (resolveCatalog) resolveCatalog();
    await new Promise((r) => setTimeout(r, 30));

    assert.equal(elements.get('compare-content').getAttribute('aria-busy'), null);
    assert.match(elements.get('compare-selectors').innerHTML, /باشگاهی برای انتخاب ثبت نشده/);
    assert.match(elements.get('compare-content').innerHTML, /هنوز باشگاهی برای مقایسه انتخاب نشده/);

    // 2. Error + Retry state
    let compareAttempts = 0;
    globalThis.fetch = (url) => {
      const target = String(url);
      if (target.includes('/api/user/compare/')) {
        compareAttempts += 1;
        if (compareAttempts === 1) {
          return Promise.resolve(
            new Response(JSON.stringify({ detail: 'خطای سرور آزمایشی' }), {
              status: 500,
              headers: { 'content-type': 'application/json' },
            })
          );
        }
        return Promise.resolve(
          new Response(JSON.stringify({ max_compare: 2, club_ids: [], clubs: [] }), {
            status: 200,
            headers: { 'content-type': 'application/json' },
          })
        );
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({ count: 0, total_pages: 1, current_page: 1, page_size: 50, results: [] }),
          { status: 200, headers: { 'content-type': 'application/json' } }
        )
      );
    };

    initComparePage();
    await new Promise((r) => setTimeout(r, 30));
    assert.match(elements.get('compare-content').innerHTML, /role="alert"/);
    assert.match(elements.get('compare-content').innerHTML, /compare-retry-btn/);
    assert.equal(compareAttempts, 1);

    const retryBtn = getDynamicEl('compare-content', 'compare-retry-btn') || globalThis.document.getElementById('compare-retry-btn');
    assert.ok(retryBtn, 'retry button should be present');
    retryBtn.click();
    await new Promise((r) => setTimeout(r, 30));
    assert.equal(compareAttempts, 2);
    assert.match(elements.get('compare-content').innerHTML, /هنوز باشگاهی برای مقایسه انتخاب نشده/);
  } finally {
    setCachedUser(null);
    clearCompareCache();
    restore();
  }
});
