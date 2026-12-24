import test, { beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { KEYS, saveClubs } from '../js/storage.js';
import {
  clearClubCatalogCache,
  findClubInDirectory,
  resolveClubDirectory,
  resolveClubIds,
} from '../js/api/resolver.js';

const originalFetch = globalThis.fetch;
const originalWindow = globalThis.window;

function jsonResponse(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function apiRow(overrides = {}) {
  return {
    id: '11111111-1111-1111-1111-111111111111',
    legacy_key: null,
    name: 'API Club',
    ...overrides,
  };
}

function localClub(id, name) {
  return { id, name, status: 'published', city: 'مشهد' };
}

function catalog(rows) {
  return {
    count: rows.length,
    total_pages: 1,
    current_page: 1,
    page_size: 50,
    results: rows,
  };
}

beforeEach(() => {
  clearClubCatalogCache();
  const store = new Map();
  globalThis.window = {
    localStorage: {
      getItem: (key) => store.get(key) ?? null,
      setItem: (key, value) => store.set(key, String(value)),
      removeItem: (key) => store.delete(key),
    },
  };
  globalThis.__sportlinkStore = store;
  saveClubs([]);
});

afterEach(() => {
  globalThis.fetch = originalFetch;
  globalThis.window = originalWindow;
  clearClubCatalogCache();
});

test('resolver stays local and does not fetch when API mode is off', async () => {
  let calls = 0;
  globalThis.fetch = async () => {
    calls += 1;
    throw new Error('API mode is off; fetch should not happen');
  };

  const local = [localClub('legacy-1', 'Local One'), localClub('legacy-2', 'Local Two')];
  saveClubs(local);

  const directory = await resolveClubDirectory({ localClubs: local, apiMode: false });
  assert.equal(directory.apiAvailable, false);
  assert.equal(directory.error, null);
  assert.deepEqual(
    directory.clubs.map((club) => club.id),
    ['legacy-1', 'legacy-2']
  );

  const resolved = await resolveClubIds(
    ['legacy-2', 'missing'],
    { localClubs: local, apiMode: false }
  );
  assert.deepEqual(resolved.clubs, [local[1]]);
  assert.deepEqual(resolved.unresolved, ['missing']);
  assert.equal(resolved.error, null);
  assert.equal(resolved.apiAvailable, false);
  assert.equal(calls, 0);
});

test('API mode resolves API clubs and ignores local-only clubs', async () => {
  const local = [localClub('legacy-1', 'Local Old'), localClub('legacy-2', 'Local Two')];
  saveClubs(local);

  globalThis.fetch = async (url) => {
    assert.equal(String(url).includes('/api/catalog/clubs/'), true);
    return jsonResponse(
      catalog([
        apiRow({ id: 'uuid-1', legacy_key: 'legacy-1', name: 'API New' }),
        apiRow({ id: 'uuid-2', name: 'API Only' }),
      ])
    );
  };

  const directory = await resolveClubDirectory({ localClubs: local, apiMode: true });
  assert.equal(directory.apiAvailable, true);
  assert.equal(directory.error, null);
  assert.equal(directory.clubs.length, 2);

  const byId = new Map(directory.clubs.map((club) => [club.id, club]));
  assert.equal(byId.get('legacy-1').name, 'API New');
  assert.equal(byId.get('legacy-1').apiId, 'uuid-1');
  assert.equal(byId.get('uuid-2').name, 'API Only');
  assert.equal(byId.has('legacy-2'), false);
  assert.equal(findClubInDirectory(directory.clubs, 'uuid-1').id, 'legacy-1');
  assert.equal(findClubInDirectory(directory.clubs, 'legacy-2'), null);
});

test('API mode does not resolve local-only, unpublished, or deleted clubs', async () => {
  const local = [
    localClub('legacy-1', 'API New'),
    localClub('club-unpublished', 'Unpublished Local'),
    localClub('club-deleted', 'Deleted Local'),
  ];
  saveClubs(local);

  globalThis.fetch = async () =>
    jsonResponse(catalog([apiRow({ id: 'uuid-1', legacy_key: 'legacy-1', name: 'API New' })]));

  const directory = await resolveClubDirectory({ localClubs: local, apiMode: true });
  assert.deepEqual(directory.clubs.map((club) => club.id), ['legacy-1']);

  const resolved = await resolveClubIds(
    ['legacy-1', 'club-unpublished', 'club-deleted'],
    { localClubs: local, apiMode: true }
  );
  assert.deepEqual(resolved.clubs.map((club) => club.id), ['legacy-1']);
  assert.deepEqual(resolved.unresolved, ['club-unpublished', 'club-deleted']);
});

test('resolver accepts a UUID alias and returns the canonical legacy_key ID', async () => {
  globalThis.fetch = async () =>
    jsonResponse(catalog([apiRow({ id: 'uuid-1', legacy_key: 'legacy-1', name: 'API New' })]));

  const resolved = await resolveClubIds(['uuid-1'], { localClubs: [], apiMode: true });
  assert.equal(resolved.clubs.length, 1);
  assert.equal(resolved.clubs[0].id, 'legacy-1');
  assert.equal(resolved.clubs[0].apiId, 'uuid-1');
  assert.deepEqual(resolved.unresolved, []);
});

test('resolver surfaces API failure without falling back to local in API mode', async () => {
  const local = [localClub('legacy-1', 'Local One')];
  saveClubs(local);

  globalThis.fetch = async () => jsonResponse({ detail: 'server down' }, 500);

  const directory = await resolveClubDirectory({ localClubs: local, apiMode: true });
  assert.equal(directory.apiAvailable, false);
  assert.ok(directory.error);
  assert.equal(directory.error.code, 'http_500');
  assert.deepEqual(directory.clubs, []);

  const resolved = await resolveClubIds(
    ['legacy-1', 'missing'],
    { localClubs: local, apiMode: true }
  );
  assert.equal(resolved.apiAvailable, false);
  assert.ok(resolved.error);
  assert.equal(resolved.clubs.length, 0);
  assert.deepEqual(resolved.unresolved, ['legacy-1', 'missing']);
});

test('resolver is read-only and does not write LocalStorage', async () => {
  const local = [localClub('legacy-1', 'Local One')];
  saveClubs(local);
  const before = globalThis.__sportlinkStore.get(KEYS.CLUBS);

  globalThis.fetch = async () =>
    jsonResponse(catalog([apiRow({ id: 'uuid-1', name: 'API Only' })]));

  const directory = await resolveClubDirectory({ localClubs: local, apiMode: true });
  assert.equal(directory.clubs.length, 1);
  assert.equal(directory.clubs[0].id, 'uuid-1');
  assert.equal(directory.clubs.some((club) => club.id === 'legacy-1'), false);
  assert.equal(globalThis.__sportlinkStore.get(KEYS.CLUBS), before);
});

test('resolver caches the API catalog and clears it explicitly', async () => {
  let calls = 0;
  globalThis.fetch = async () => {
    calls += 1;
    return jsonResponse(catalog([apiRow({ id: 'uuid-1', name: 'API Only' })]));
  };

  const local = [localClub('legacy-1', 'Local One')];

  await resolveClubDirectory({ localClubs: local, apiMode: true });
  await resolveClubDirectory({ localClubs: local, apiMode: true });
  assert.equal(calls, 1);

  clearClubCatalogCache();
  await resolveClubDirectory({ localClubs: local, apiMode: true });
  assert.equal(calls, 2);
});