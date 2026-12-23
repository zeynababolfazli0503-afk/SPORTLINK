import test from 'node:test';
import assert from 'node:assert/strict';

import {
  USER_API_ENDPOINTS,
  submitContactMessage,
  updateUserProfile,
  addUserFavoriteClub,
  replaceUserCompareClubs,
} from '../js/api/user.js';
import { setCachedUser, isBackendSessionUser } from '../js/auth.js';
import { getFavorites, isClubFavorite, clearFavoritesCache } from '../js/favorites.js';
import { getCompareIds, clearCompareCache } from '../js/comparison.js';

function withMockedBrowserAndFetch(handler, fn) {
  const originalFetch = globalThis.fetch;
  const originalDocument = globalThis.document;
  globalThis.document = { cookie: 'sportlink_csrftoken=test-csrf-token' };
  globalThis.fetch = handler;
  return Promise.resolve()
    .then(fn)
    .finally(() => {
      globalThis.fetch = originalFetch;
      if (originalDocument === undefined) {
        delete globalThis.document;
      } else {
        globalThis.document = originalDocument;
      }
      setCachedUser(null);
      clearFavoritesCache();
      clearCompareCache();
    });
}

test('user API client sends CSRF header and credentials on mutations', async () => {
  const calls = [];
  await withMockedBrowserAndFetch(
    async (url, init) => {
      calls.push({ url, init });
      if (url === USER_API_ENDPOINTS.CONTACT) {
        return new Response(
          JSON.stringify({ id: 'msg-1', status: 'new', detail: 'پیام ثبت شد.' }),
          { status: 201, headers: { 'content-type': 'application/json' } },
        );
      }
      if (url === USER_API_ENDPOINTS.PROFILE) {
        return new Response(
          JSON.stringify({
            detail: 'ذخیره شد.',
            user: {
              id: 'u-1',
              first_name: 'زهرا',
              last_name: 'رضایی',
              mobile: '09151234567',
              email: 'zahra@example.com',
              role: 'user',
              city: { id: 1, name: 'مشهد', slug: 'mashhad' },
              bio: 'ورزشکار',
              notification_sound_enabled: true,
            },
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      return new Response(JSON.stringify({}), { status: 404, headers: { 'content-type': 'application/json' } });
    },
    async () => {
      const contact = await submitContactMessage({
        senderName: 'سارا محمدی',
        senderEmail: 'sara@example.com',
        subject: 'پشتیبانی',
        message: 'سلام، درباره باشگاه‌ها سؤال دارم.',
      });
      assert.equal(contact.status, 'new');
      assert.equal(calls[0].init.method, 'POST');
      assert.equal(calls[0].init.credentials, 'include');
      assert.equal(calls[0].init.headers['X-CSRFToken'], 'test-csrf-token');

      const prof = await updateUserProfile({ firstName: 'زهرا', notificationSoundEnabled: true });
      assert.equal(prof.user.first_name, 'زهرا');
      assert.equal(calls[1].init.method, 'PATCH');
      const sentBody = JSON.parse(calls[1].init.body);
      assert.equal(sentBody.first_name, 'زهرا');
      assert.equal(sentBody.notification_sound_enabled, true);
    },
  );
});

test('favorites and compare modules isolate backend users from LocalStorage', async () => {
  await withMockedBrowserAndFetch(
    async (url, init) => {
      if (url === USER_API_ENDPOINTS.FAVORITE_CLUBS) {
        assert.equal(init.method, 'POST');
        return new Response(
          JSON.stringify({
            club_ids: ['club-uuid-1'],
            sport_ids: ['fitness'],
            clubs: [{ id: 'club-uuid-1', name: 'آریا', type: {}, city: {}, neighborhood: {}, price: {} }],
            sports: [{ id: 'fitness', name: 'بدنسازی', category_id: 'strength' }],
          }),
          { status: 201, headers: { 'content-type': 'application/json' } },
        );
      }
      if (url === USER_API_ENDPOINTS.COMPARE) {
        assert.equal(init.method, 'PUT');
        const body = JSON.parse(init.body);
        assert.equal(body.club_ids.length, 2);
        return new Response(
          JSON.stringify({
            max_compare: 2,
            club_ids: body.club_ids,
            clubs: [],
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      return new Response(JSON.stringify({}), { status: 404, headers: { 'content-type': 'application/json' } });
    },
    async () => {
      setCachedUser({
        id: 'u-1',
        first_name: 'علی',
        last_name: 'رضایی',
        mobile: '09150000000',
        role: 'user',
      });
      assert.equal(isBackendSessionUser(), true);
      assert.deepEqual(getFavorites(), { clubs: [], sports: [] });
      assert.equal(isClubFavorite('club-uuid-1'), false);
      assert.deepEqual(getCompareIds(), []);

      const favRes = await addUserFavoriteClub('club-uuid-1');
      assert.deepEqual(favRes.clubIds, ['club-uuid-1']);
      const cmpRes = await replaceUserCompareClubs(['club-1', 'club-2']);
      assert.deepEqual(cmpRes.clubIds, ['club-1', 'club-2']);
    },
  );
});
