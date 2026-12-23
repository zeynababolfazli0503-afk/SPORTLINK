/**
 * SPORTLINK — Home Page Controller
 */

import { CATEGORIES, MASHHAD_NEIGHBORHOODS, SPORTS, formatNumberFa } from '../data.js';
import { getPublishedClubs } from '../storage.js';
import { fetchCatalogPage, fetchCatalogReferenceData } from '../api/catalog.js';
import { createClubCardHtml, bindClubCardActions } from '../components/club-card.js';
import { bindSearchBox } from '../components/search-box.js';
import { escapeHtml } from '../components/ui.js';

const USE_API_CLUBS = import.meta.env?.VITE_USE_API_CLUBS === 'true';

export function initHomePage() {
  // Search mode segmented toggle (باشگاه‌ها | رشته‌های ورزشی)
  let currentMode = 'clubs';
  const modeBtns = document.querySelectorAll('.js-hero-mode-btn');
  const searchInput = document.getElementById('home-search-input');
  const searchForm = document.getElementById('home-search-form');
  const searchDropdown = document.getElementById('home-search-dropdown');

  modeBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      currentMode = btn.dataset.mode === 'sports' ? 'sports' : 'clubs';
      modeBtns.forEach((b) => {
        const active = b === btn;
        b.classList.toggle('is-active', active);
        b.setAttribute('aria-pressed', String(active));
      });
      if (searchInput) {
        searchInput.placeholder =
          currentMode === 'sports'
            ? 'نام رشته ورزشی (مثلاً شنا، پیلاتس، کراس‌فیت)...'
            : 'نام باشگاه، محله سجاد، وکیل‌آباد یا رشته...';
      }
    });
  });

  bindSearchBox({
    inputEl: searchInput,
    dropdownEl: searchDropdown,
    formEl: searchForm,
    getMode: () => currentMode,
    onSubmitSearch: (term, mode) => {
      if (mode === 'sports') {
        window.location.href = term
          ? `/pages/sports.html?q=${encodeURIComponent(term)}`
          : '/pages/sports.html';
      } else {
        window.location.href = term
          ? `/pages/clubs.html?q=${encodeURIComponent(term)}`
          : '/pages/clubs.html';
      }
    },
  });

  const featuredContainer = document.getElementById('home-featured-clubs');
  const catContainer = document.getElementById('home-categories-grid');
  const hoodContainer = document.getElementById('home-neighborhoods-strip');
  const clubsCountEl = document.getElementById('stat-clubs-count');
  const sportsCountEl = document.getElementById('stat-sports-count');

  const renderClubs = ({ clubs, totalClubs }) => {
    if (featuredContainer) {
      const featured = clubs.filter((c) => c.isFeatured).slice(0, 6);
      const showcase = featured.length > 0 ? featured : clubs.slice(0, 6);
      if (showcase.length === 0) {
        featuredContainer.innerHTML = `
          <div class="state-box" style="grid-column:1 / -1;">
            <h3>در حال حاضر باشگاهی ثبت نشده است</h3>
            <p>با انتشار مجموعه‌ها در سامانه، فهرست باشگاه‌های منتخب این بخش به‌صورت خودکار نمایش داده می‌شود.</p>
          </div>
        `;
      } else {
        featuredContainer.innerHTML = showcase.map(createClubCardHtml).join('');
        bindClubCardActions(featuredContainer);
      }
    }

    if (clubsCountEl) clubsCountEl.textContent = formatNumberFa(totalClubs);
  };

  const renderReference = ({ categories, sports, neighborhoods }) => {
    if (catContainer) {
      if (categories.length === 0) {
        catContainer.innerHTML = `
          <div class="state-box" style="grid-column:1 / -1;">
            <h3>در حال حاضر دسته‌بندی ورزشی ثبت نشده است</h3>
            <p>با ثبت دسته‌بندی‌ها در سامانه، این بخش به‌صورت خودکار نمایش داده می‌شود.</p>
          </div>
        `;
      } else {
        catContainer.innerHTML = categories
          .map((cat) => {
            const count =
              typeof cat.sportsCount === 'number'
                ? cat.sportsCount
                : sports.filter((s) => s.categoryId === cat.id).length;
            return `
              <a href="/pages/sports.html?category=${encodeURIComponent(cat.id)}" class="category-card">
                <div class="category-card-media">
                  <img src="${escapeHtml(cat.image)}" alt="${escapeHtml(cat.name)}" loading="lazy" referrerpolicy="no-referrer" />
                </div>
                <div class="category-card-body">
                  <div class="meta-inline">
                    <span class="tabular-nums">${formatNumberFa(count)} رشته</span>
                  </div>
                  <h3>${escapeHtml(cat.name)}</h3>
                  <p>${escapeHtml(cat.description)}</p>
                </div>
              </a>
            `;
          })
          .join('');
      }
    }

    if (hoodContainer) {
      hoodContainer.innerHTML = neighborhoods
        .slice(0, 5)
        .map((hood) => {
          const name = typeof hood === 'string' ? hood : hood.name;
          return `<a href="/pages/clubs.html?neighborhood=${encodeURIComponent(name)}" class="btn btn-ghost btn-sm">محله ${escapeHtml(name)}</a>`;
        })
        .join('');
    }

    if (sportsCountEl) sportsCountEl.textContent = formatNumberFa(sports.length);
  };

  const getLocalPayload = () => {
    const localClubs = getPublishedClubs();
    return {
      clubs: localClubs,
      totalClubs: localClubs.length,
      categories: CATEGORIES,
      sports: SPORTS,
      neighborhoods: MASHHAD_NEIGHBORHOODS,
    };
  };

  if (!USE_API_CLUBS) {
    const local = getLocalPayload();
    renderClubs({ clubs: local.clubs, totalClubs: local.totalClubs });
    renderReference({
      categories: local.categories,
      sports: local.sports,
      neighborhoods: local.neighborhoods,
    });
    return;
  }

  let clubsSeq = 0;
  let refSeq = 0;

  const loadClubsFromApi = async () => {
    const seq = ++clubsSeq;
    if (featuredContainer) {
      featuredContainer.setAttribute('aria-busy', 'true');
      featuredContainer.innerHTML = `
        <div class="state-box" style="grid-column:1 / -1;">
          <h3>در حال بارگذاری اطلاعات...</h3>
        </div>
      `;
    }
    try {
      const result = await fetchCatalogPage({ sortBy: 'relevant' }, { page: 1, pageSize: 6, retries: 1 });
      if (seq !== clubsSeq) return;
      featuredContainer?.removeAttribute('aria-busy');
      renderClubs({ clubs: result.clubs, totalClubs: result.total });
    } catch (error) {
      if (seq !== clubsSeq) return;
      featuredContainer?.removeAttribute('aria-busy');
      if (clubsCountEl) clubsCountEl.textContent = '—';
      if (featuredContainer) {
        featuredContainer.innerHTML = `
          <div class="state-box" role="alert" style="grid-column:1 / -1;">
            <h3>دریافت فهرست باشگاه‌های منتخب ممکن نشد</h3>
            <p>${escapeHtml(error?.message || 'خطا در برقراری ارتباط با سرور. لطفاً دوباره تلاش کنید.')}</p>
            <button type="button" class="btn btn-primary btn-sm" id="home-clubs-retry-btn">تلاش مجدد</button>
          </div>
        `;
        document.getElementById('home-clubs-retry-btn')?.addEventListener('click', () => {
          void loadClubsFromApi();
        });
      }
    }
  };

  const loadReferenceFromApi = async () => {
    const seq = ++refSeq;
    if (catContainer) {
      catContainer.setAttribute('aria-busy', 'true');
      catContainer.innerHTML = `
        <div class="state-box" style="grid-column:1 / -1;">
          <h3>در حال بارگذاری دسته‌بندی‌ها...</h3>
        </div>
      `;
    }
    try {
      const refData = await fetchCatalogReferenceData({ retries: 1 });
      if (seq !== refSeq) return;
      catContainer?.removeAttribute('aria-busy');
      renderReference({
        categories: refData.categories,
        sports: refData.sports,
        neighborhoods: refData.neighborhoods,
      });
    } catch (error) {
      if (seq !== refSeq) return;
      catContainer?.removeAttribute('aria-busy');
      if (hoodContainer) hoodContainer.innerHTML = '';
      if (sportsCountEl) sportsCountEl.textContent = '—';
      if (catContainer) {
        catContainer.innerHTML = `
          <div class="state-box" role="alert" style="grid-column:1 / -1;">
            <h3>دریافت دسته‌بندی‌ها و اطلاعات پایه ممکن نشد</h3>
            <p>${escapeHtml(error?.message || 'خطا در برقراری ارتباط با سرور. لطفاً دوباره تلاش کنید.')}</p>
            <button type="button" class="btn btn-primary btn-sm" id="home-ref-retry-btn">تلاش مجدد</button>
          </div>
        `;
        document.getElementById('home-ref-retry-btn')?.addEventListener('click', () => {
          void loadReferenceFromApi();
        });
      }
    }
  };

  void loadClubsFromApi();
  void loadReferenceFromApi();
}
