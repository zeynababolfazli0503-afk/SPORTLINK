/**
 * SPORTLINK — Sport Detail Page Controller
 * Shows sport overview + practical description (no articles/tutorials per MVP) + Mashhad clubs offering it with tailored filters.
 */

import { getCategoryById, MASHHAD_NEIGHBORHOODS, SPORTS, formatNumberFa } from '../data.js';
import { getPublishedClubs } from '../storage.js';
import {
  fetchCatalogNeighborhoods,
  fetchCatalogPage,
  fetchCatalogSport,
} from '../api/catalog.js';
import { filterClubs, PRICE_RANGES, DESKTOP_PAGE_SIZE } from '../filters.js';
import { isSportFavorite, toggleSportFavoriteAsync } from '../favorites.js';
import { createClubCardHtml, bindClubCardActions } from '../components/club-card.js';
import { getQueryParam } from '../router.js';
import { escapeHtml, showToast } from '../components/ui.js';

const USE_API_CLUBS = import.meta.env?.VITE_USE_API_CLUBS === 'true';

export async function initSportDetailPage() {
  const sportId = getQueryParam('id', '');
  const root = document.getElementById('sport-detail-root');
  if (!root) return;

  const loadAndRender = async () => {
    let sport = null;
    let categoryName = '';
    let neighborhoods = MASHHAD_NEIGHBORHOODS;
    const apiMode = USE_API_CLUBS;
    let localClubs = [];

    if (apiMode) {
      root.setAttribute('aria-busy', 'true');
      root.innerHTML = `
        <div class="container section">
          <div class="state-box">
            <h2>در حال بارگذاری اطلاعات رشته...</h2>
          </div>
        </div>
      `;
      try {
        const [apiSport, apiNeighborhoods] = await Promise.all([
          fetchCatalogSport(sportId, { retries: 1 }),
          fetchCatalogNeighborhoods({ retries: 1 }).catch(() => null),
        ]);
        sport = apiSport;
        categoryName = apiSport.categoryName || '';
        if (Array.isArray(apiNeighborhoods) && apiNeighborhoods.length > 0) {
          neighborhoods = apiNeighborhoods.map((n) => n.name);
        }
      } catch (error) {
        root.removeAttribute('aria-busy');
        if (error?.status === 404 || error?.code === 'not_found') {
          sport = null;
        } else {
          root.innerHTML = `
            <div class="container section">
              <div class="state-box" role="alert">
                <h1>دریافت اطلاعات رشته ممکن نشد</h1>
                <p>${escapeHtml(error?.message || 'خطا در برقراری ارتباط با سرور. لطفاً دوباره تلاش کنید.')}</p>
                <div style="display:flex;gap:0.75rem;justify-content:center;flex-wrap:wrap;">
                  <button type="button" class="btn btn-primary" id="sport-detail-retry-btn">تلاش مجدد</button>
                  <a href="/pages/sports.html" class="btn btn-secondary">بازگشت به رشته‌های ورزشی</a>
                </div>
              </div>
            </div>
          `;
          document.getElementById('sport-detail-retry-btn')?.addEventListener('click', () => {
            void loadAndRender();
          });
          return;
        }
      }
      root.removeAttribute('aria-busy');
    } else {
      sport = SPORTS.find((s) => s.id === sportId) || null;
      const cat = sport ? getCategoryById(sport.categoryId) : null;
      categoryName = cat ? cat.name : '';
      localClubs = getPublishedClubs();
    }

    if (!sport) {
      root.innerHTML = `
        <div class="container section">
          <div class="state-box">
            <h1>رشته ورزشی یافت نشد</h1>
            <p>شناسه رشته ورزشی معتبر نیست.</p>
            <a href="/pages/sports.html" class="btn btn-primary">بازگشت به رشته‌های ورزشی</a>
          </div>
        </div>
      `;
      return;
    }

    const isFav = isSportFavorite(sport.id);
    document.title = `${sport.name} | SPORTLINK`;

    let filterNeighborhood = '';
    let filterPrice = 'all';
    let currentPage = 1;
    let clubsSeq = 0;

    root.innerHTML = `
    <div class="page-intro">
      <div class="container">
        <nav class="breadcrumbs" aria-label="مسیر صفحه">
          <a href="/index.html">صفحه اصلی</a>
          <span aria-hidden="true">/</span>
          <a href="/pages/sports.html">رشته‌های ورزشی</a>
          <span aria-hidden="true">/</span>
          <span>${escapeHtml(sport.name)}</span>
        </nav>

        <div style="display:grid;grid-template-columns:1.2fr 0.8fr;gap:2rem;align-items:center;" class="sport-hero-split">
          <div>
            <div class="meta-inline" style="margin-bottom:0.5rem;">
              <span>${escapeHtml(categoryName)}</span>
              <span class="meta-sep" aria-hidden="true">·</span>
              <span>مشهد</span>
            </div>
            <h1>${escapeHtml(sport.name)}</h1>
            <p style="color:var(--gray-light);margin-bottom:0.75rem;">${escapeHtml(sport.shortSummary)}</p>
            <p style="margin-bottom:1.25rem;">${escapeHtml(sport.description)}</p>
            <button type="button" class="btn ${isFav ? 'btn-primary' : 'btn-secondary'}" id="sport-detail-fav-btn" aria-pressed="${isFav}">
              ${isFav ? 'در علاقه‌مندی‌ها' : 'افزودن رشته به علاقه‌مندی‌ها'}
            </button>
          </div>
          <div style="aspect-ratio:16/10;border-radius:var(--radius-lg);overflow:hidden;border:1px solid var(--border-subtle);">
            <img src="${escapeHtml(sport.image)}" alt="${escapeHtml(sport.name)}" style="width:100%;height:100%;object-fit:cover;" referrerpolicy="no-referrer" />
          </div>
        </div>
      </div>
    </div>

    <div class="container section">
      <div class="section-header">
        <div>
          <h2 class="section-title">باشگاه‌های ارائه‌دهنده ${escapeHtml(sport.name)} در مشهد</h2>
          <p class="section-subtitle" id="sport-clubs-count"></p>
        </div>

        <div style="display:flex;gap:0.75rem;flex-wrap:wrap;">
          <label class="sr-only" for="sport-filter-neighborhood">فیلتر محله</label>
          <select id="sport-filter-neighborhood" class="form-select" style="width:auto;min-width:160px;">
            <option value="">همه محله‌های مشهد</option>
            ${neighborhoods.map((h) => `<option value="${escapeHtml(h)}">${escapeHtml(h)}</option>`).join('')}
          </select>

          <label class="sr-only" for="sport-filter-price">فیلتر قیمت</label>
          <select id="sport-filter-price" class="form-select" style="width:auto;min-width:170px;">
            ${PRICE_RANGES.map((p) => `<option value="${p.id}">${escapeHtml(p.label)}</option>`).join('')}
          </select>
        </div>
      </div>

      <div id="sport-clubs-grid"></div>
      <div id="sport-clubs-pagination" class="pagination" style="margin-top:1.5rem;"></div>
    </div>
  `;

  const renderPagination = (page, totalPages) => {
    const paginationEl = document.getElementById('sport-clubs-pagination');
    if (!paginationEl) return;
    if (totalPages <= 1) {
      paginationEl.innerHTML = '';
      return;
    }
    const buttons = [
      `<button type="button" class="page-btn" data-page="${page - 1}" ${page <= 1 ? 'disabled' : ''}>قبلی</button>`,
    ];
    for (let i = 1; i <= totalPages; i += 1) {
      buttons.push(
        `<button type="button" class="page-btn ${i === page ? 'is-active' : ''}" data-page="${i}" aria-current="${i === page ? 'page' : 'false'}">${formatNumberFa(i)}</button>`
      );
    }
    buttons.push(
      `<button type="button" class="page-btn" data-page="${page + 1}" ${page >= totalPages ? 'disabled' : ''}>بعدی</button>`
    );
    paginationEl.innerHTML = buttons.join('');
    paginationEl.querySelectorAll('.page-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const next = parseInt(btn.dataset.page, 10);
        if (!Number.isNaN(next) && next >= 1 && next <= totalPages) {
          currentPage = next;
          renderMatchingClubs();
        }
      });
    });
  };

  const paintClubs = (items, totalCount, page, totalPages) => {
    const countEl = document.getElementById('sport-clubs-count');
    const gridEl = document.getElementById('sport-clubs-grid');
    if (countEl) countEl.textContent = `${formatNumberFa(totalCount)} مجموعه در مشهد یافت شد`;
    if (!gridEl) return;

    if (items.length === 0) {
      gridEl.className = '';
      gridEl.innerHTML = `
        <div class="state-box">
          <h3>نتیجه‌ای یافت نشد.</h3>
          <p>در حال حاضر باشگاهی با این فیلتر برای رشته ${escapeHtml(sport.name)} پیدا نشد.</p>
        </div>
      `;
      renderPagination(1, 0);
      return;
    }

    gridEl.className = 'grid-3';
    gridEl.innerHTML = items.map(createClubCardHtml).join('');
    bindClubCardActions(gridEl);
    renderPagination(page, totalPages);
  };

  const renderMatchingClubs = async () => {
    if (!apiMode) {
      const matched = filterClubs(
        localClubs,
        { sport: sport.id, neighborhood: filterNeighborhood, priceRange: filterPrice },
        SPORTS
      );
      paintClubs(matched, matched.length, 1, 1);
      return;
    }

    const seq = ++clubsSeq;
    const countEl = document.getElementById('sport-clubs-count');
    const gridEl = document.getElementById('sport-clubs-grid');
    if (countEl) countEl.textContent = 'در حال بارگذاری...';
    if (gridEl) {
      gridEl.className = '';
      gridEl.innerHTML = '<div class="state-box"><h3>در حال بارگذاری باشگاه‌ها...</h3></div>';
    }

    try {
      const result = await fetchCatalogPage(
        { sport: sport.id, neighborhood: filterNeighborhood, priceRange: filterPrice },
        { page: currentPage, pageSize: DESKTOP_PAGE_SIZE, retries: 1 }
      );
      if (seq !== clubsSeq) return;
      paintClubs(result.clubs, result.total, result.page, result.totalPages);
    } catch (error) {
      if (seq !== clubsSeq) return;
      if (countEl) countEl.textContent = 'دریافت فهرست باشگاه‌ها ناموفق بود';
      renderPagination(1, 0);
      if (gridEl) {
        gridEl.className = '';
        gridEl.innerHTML = `
          <div class="state-box" role="alert">
            <h3>دریافت فهرست باشگاه‌ها ممکن نشد</h3>
            <p>${escapeHtml(error?.message || 'خطا در برقراری ارتباط با سرور. لطفاً دوباره تلاش کنید.')}</p>
            <button type="button" class="btn btn-primary btn-sm" id="sport-clubs-retry-btn">تلاش مجدد</button>
          </div>
        `;
        document.getElementById('sport-clubs-retry-btn')?.addEventListener('click', () => {
          void renderMatchingClubs();
        });
      }
    }
  };

  document.getElementById('sport-filter-neighborhood')?.addEventListener('change', (e) => {
    filterNeighborhood = e.target.value;
    currentPage = 1;
    renderMatchingClubs();
  });

  document.getElementById('sport-filter-price')?.addEventListener('change', (e) => {
    filterPrice = e.target.value;
    currentPage = 1;
    renderMatchingClubs();
  });

  const favBtn = document.getElementById('sport-detail-fav-btn');
  favBtn?.addEventListener('click', async () => {
    if (favBtn.disabled) return;
    favBtn.disabled = true;
    try {
      const res = await toggleSportFavoriteAsync(sport.id);
      favBtn.classList.toggle('btn-primary', res.added);
      favBtn.classList.toggle('btn-secondary', !res.added);
      favBtn.setAttribute('aria-pressed', String(res.added));
      favBtn.textContent = res.added ? 'در علاقه‌مندی‌ها' : 'افزودن رشته به علاقه‌مندی‌ها';
      showToast({
        type: 'success',
        message: res.added ? 'به علاقه‌مندی‌ها اضافه شد.' : 'از علاقه‌مندی‌ها حذف شد.',
      });
    } catch (error) {
      showToast({ type: 'error', message: error?.message || 'به‌روزرسانی علاقه‌مندی ممکن نشد.' });
    } finally {
      favBtn.disabled = false;
    }
  });

  renderMatchingClubs();
  };

  await loadAndRender();
}
