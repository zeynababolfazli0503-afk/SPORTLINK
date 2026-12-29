/**
 * SPORTLINK — Favorites Page Controller
 * Backend-authenticated users read/write favorite clubs & sports via /api/user/favorites/.
 * Guests use temporary browser-local LocalStorage favorites.
 */

import { getCurrentUser, isBackendSessionUser } from '../auth.js';
import { resolveClubIds } from '../api/resolver.js';
import {
  getFavorites,
  getFavoriteClubEntities,
  getFavoriteSportEntities,
  syncUserFavorites,
  toggleSportFavoriteAsync,
} from '../favorites.js';
import { getCategoryById } from '../data.js';
import { createClubCardHtml, bindClubCardActions } from '../components/club-card.js';
import { escapeHtml, showToast } from '../components/ui.js';

const EMPTY_FAVORITE_CLUBS_HTML = `
  <div class="state-box">
    <h3>هنوز باشگاهی به علاقه‌مندی‌ها اضافه نشده است</h3>
    <p>می‌توانید از دایرکتوری باشگاه‌های مشهد مجموعه‌های موردنظر خود را نشان کنید.</p>
    <a href="/pages/clubs.html" class="btn btn-primary">مشاهده باشگاه‌های مشهد</a>
  </div>
`;

const UNAVAILABLE_FAVORITE_CLUBS_HTML = `
  <div class="state-box">
    <h3>هیچ باشگاهی در علاقه‌مندی‌ها در دسترس نیست</h3>
    <p>باشگاه‌های ذخیره‌شده فعلاً در دسترس نیستند یا ممکن است حذف یا از حالت انتشار خارج شده باشند.</p>
    <a href="/pages/clubs.html" class="btn btn-primary">مشاهده دایرکتوری باشگاه‌ها</a>
  </div>
`;

export async function initFavoritesPage() {
  const user = getCurrentUser();
  const backendMode = isBackendSessionUser();
  const noticeEl = document.getElementById('favorites-storage-notice');
  const clubsContainer = document.getElementById('fav-clubs-container');
  const sportsContainer = document.getElementById('fav-sports-container');

  if (noticeEl) {
    noticeEl.textContent = backendMode
      ? `علاقه‌مندی‌های شما به حساب «${user.firstName} ${user.lastName}» متصل است و در پایگاه‌داده سامانه ذخیره می‌شود.`
      : user
        ? `علاقه‌مندی‌های شما به حساب آزمایشی «${user.firstName} ${user.lastName}» متصل است.`
        : 'شما به‌عنوان مهمان در حال مشاهده هستید؛ علاقه‌مندی‌ها به‌صورت موقت در مرورگر شما ذخیره می‌شوند.';
  }

  let serverLoadError = null;
  if (backendMode) {
    if (clubsContainer) {
      clubsContainer.innerHTML = '<div class="state-box"><p>در حال بارگذاری علاقه‌مندی‌ها...</p></div>';
    }
    try {
      await syncUserFavorites();
    } catch (error) {
      serverLoadError = error;
    }
  }

  const renderBackendError = (container) => {
    if (!container) return;
    container.className = '';
    container.innerHTML = `
      <div class="state-box" role="alert">
        <h3>دریافت علاقه‌مندی‌ها ممکن نشد</h3>
        <p>${escapeHtml(serverLoadError?.message || 'خطا در ارتباط با سرور.')}</p>
        <button type="button" class="btn btn-primary btn-sm js-fav-retry">تلاش دوباره</button>
      </div>
    `;
    container.querySelector('.js-fav-retry')?.addEventListener('click', () => window.location.reload());
  };

  const renderFavClubs = async () => {
    if (!clubsContainer) return;

    if (backendMode && serverLoadError) {
      renderBackendError(clubsContainer);
      return;
    }

    if (backendMode) {
      const clubs = getFavoriteClubEntities();
      if (clubs.length === 0) {
        clubsContainer.className = '';
        clubsContainer.innerHTML = EMPTY_FAVORITE_CLUBS_HTML;
        return;
      }
      clubsContainer.className = '';
      clubsContainer.innerHTML = `<div class="grid-3">${clubs.map(createClubCardHtml).join('')}</div>`;
      bindClubCardActions(clubsContainer, (type) => {
        if (type === 'favorite') void renderFavClubs();
      });
      return;
    }

    const { clubs, unresolved, error, apiAvailable } = await resolveClubIds(
      getFavorites().clubs
    );
    const parts = [];

    if (error && !apiAvailable) {
      clubsContainer.className = '';
      clubsContainer.innerHTML = `
        <div class="state-box" role="alert">
          <h3>دریافت اطلاعات باشگاه‌های علاقه‌مندی ممکن نشد</h3>
          <p>${escapeHtml(error?.message || 'خطا در ارتباط با سرور. لطفاً دوباره تلاش کنید.')}</p>
          <button type="button" class="btn btn-primary btn-sm js-fav-clubs-retry">تلاش دوباره</button>
        </div>
      `;
      clubsContainer.querySelector('.js-fav-clubs-retry')?.addEventListener('click', () => void renderFavClubs());
      return;
    }

    if (unresolved.length > 0) {
      parts.push(`
        <div class="form-alert is-warning" style="margin-bottom:1rem;">
          ${unresolved.length} باشگاه در علاقه‌مندی‌ها در دسترس نیست و نمایش داده نشد.
        </div>
      `);
    }

    if (clubs.length === 0) {
      clubsContainer.className = '';
      clubsContainer.innerHTML =
        parts.join('') +
        (unresolved.length > 0 ? UNAVAILABLE_FAVORITE_CLUBS_HTML : EMPTY_FAVORITE_CLUBS_HTML);
      return;
    }

    clubsContainer.className = '';
    parts.push(`<div class="grid-3">${clubs.map(createClubCardHtml).join('')}</div>`);
    clubsContainer.innerHTML = parts.join('');
    bindClubCardActions(clubsContainer, (type) => {
      if (type === 'favorite') void renderFavClubs();
    });
  };

  const renderFavSports = () => {
    if (!sportsContainer) return;

    if (backendMode && serverLoadError) {
      sportsContainer.className = '';
      sportsContainer.innerHTML = '';
      return;
    }

    const sports = getFavoriteSportEntities();
    if (sports.length === 0) {
      sportsContainer.className = '';
      sportsContainer.innerHTML = `
        <div class="state-box">
          <h3>هنوز رشته ورزشی موردعلاقه‌ای ثبت نشده است</h3>
          <p>در بخش رشته‌های ورزشی می‌توانید از میان ۳۵ رشته موارد دلخواهتان را انتخاب کنید.</p>
          <a href="/pages/sports.html" class="btn btn-secondary">مشاهده رشته‌های ورزشی</a>
        </div>
      `;
      return;
    }

    sportsContainer.className = 'grid-3';
    sportsContainer.innerHTML = sports
      .map((sp) => {
        const catName = sp.categoryName || getCategoryById(sp.categoryId)?.name || '';
        return `
          <article class="club-card">
            <div class="club-card-media">
              <img src="${escapeHtml(sp.image)}" alt="${escapeHtml(sp.name)}" loading="lazy" referrerpolicy="no-referrer" />
            </div>
            <div class="club-card-body">
              <div class="meta-inline">
                <span>${escapeHtml(catName)}</span>
              </div>
              <h3 class="club-card-title">
                <a href="/pages/sport-detail.html?id=${encodeURIComponent(sp.id)}">${escapeHtml(sp.name)}</a>
              </h3>
              <p class="club-card-address">${escapeHtml(sp.shortSummary)}</p>
              <div class="club-card-footer">
                <button type="button" class="btn btn-danger btn-sm js-remove-fav-sport" data-sport-id="${escapeHtml(sp.id)}">حذف</button>
                <a href="/pages/sport-detail.html?id=${encodeURIComponent(sp.id)}" class="btn btn-secondary btn-sm">مشاهده رشته</a>
              </div>
            </div>
          </article>
        `;
      })
      .join('');

    sportsContainer.querySelectorAll('.js-remove-fav-sport').forEach((btn) => {
      btn.addEventListener('click', async () => {
        if (btn.disabled) return;
        btn.disabled = true;
        try {
          await toggleSportFavoriteAsync(btn.dataset.sportId);
          showToast({ type: 'info', message: 'رشته ورزشی از علاقه‌مندی‌ها حذف شد.' });
          renderFavSports();
        } catch (error) {
          showToast({ type: 'error', message: error?.message || 'حذف رشته ممکن نشد.' });
        } finally {
          btn.disabled = false;
        }
      });
    });
  };

  await renderFavClubs();
  renderFavSports();
}
