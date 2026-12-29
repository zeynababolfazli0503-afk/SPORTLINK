/**
 * SPORTLINK Super Admin — Sports & Categories Management View
 * Supports Categories (list, create, edit, active toggle) and Sports (list, filter, create, active toggle).
 */

import { AdminApi } from '../api.js';
import {
  closeModal,
  debounce,
  escapeHtml,
  formatNumberFa,
  openModal,
  showToast,
  skeletonRowsHtml,
} from '../utils.js';

export async function renderCatalogSportsView(container) {
  let activeTab = 'categories';
  let categories = [];
  let sportFilterCat = '';
  let sportSearch = '';

  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1>دسته‌بندی و رشته‌های ورزشی</h1>
        <p>مدیریت ساختار دسته‌بندی‌ها و فهرست رشته‌های ورزشی قابل نمایش در SPORTLINK</p>
      </div>
      <div class="page-head-actions">
        <button type="button" class="btn" id="cs-refresh-btn">تازه‌سازی</button>
        <button type="button" class="btn btn-primary" id="cs-create-btn">افزودن دسته‌بندی</button>
      </div>
    </div>

    <div class="tabs" role="tablist">
      <button type="button" class="tab-btn is-active" role="tab" data-tab="categories">دسته‌بندی ورزش‌ها</button>
      <button type="button" class="tab-btn" role="tab" data-tab="sports">رشته‌های ورزشی</button>
    </div>

    <div id="cs-toolbar"></div>
    <div id="cs-host"></div>
  `;

  const syncCreateButton = () => {
    const btn = document.getElementById('cs-create-btn');
    if (btn) btn.textContent = activeTab === 'categories' ? 'افزودن دسته‌بندی' : 'افزودن رشته ورزشی';
  };

  const openCategoryModal = (cat = null) => {
    const isEdit = Boolean(cat);
    openModal({
      title: isEdit ? `ویرایش دسته‌بندی: ${cat.name}` : 'ایجاد دسته‌بندی جدید',
      size: 'md',
      bodyHtml: `
        <div id="cat-err" class="alert err hidden"></div>
        <div class="form-grid">
          ${
            !isEdit
              ? `<div class="form-field">
                   <label class="form-label" for="cat-id">شناسه انگلیسی *</label>
                   <input id="cat-id" class="input ltr" placeholder="team-sports" />
                 </div>
                 <div class="form-field">
                   <label class="form-label" for="cat-slug">نامک (Slug) *</label>
                   <input id="cat-slug" class="input ltr" placeholder="team-sports" />
                 </div>`
              : ''
          }
          <div class="form-field">
            <label class="form-label" for="cat-name">نام فارسی *</label>
            <input id="cat-name" class="input" value="${escapeHtml(cat?.name || '')}" />
          </div>
          <div class="form-field">
            <label class="form-label" for="cat-order">ترتیب نمایش</label>
            <input id="cat-order" type="number" class="input ltr" value="${escapeHtml(cat?.display_order ?? 0)}" />
          </div>
          <div class="form-field full">
            <label class="form-label" for="cat-desc">توضیحات</label>
            <textarea id="cat-desc" class="textarea">${escapeHtml(cat?.description || '')}</textarea>
          </div>
        </div>
      `,
      footerHtml: `
        <button type="button" class="btn" id="cat-cancel">انصراف</button>
        <button type="button" class="btn btn-primary" id="cat-save">${isEdit ? 'ذخیره تغییرات' : 'ایجاد دسته‌بندی'}</button>
      `,
      onMount: () => {
        document.getElementById('cat-cancel')?.addEventListener('click', closeModal);
        document.getElementById('cat-save')?.addEventListener('click', async () => {
          const errEl = document.getElementById('cat-err');
          errEl.classList.add('hidden');
          const btn = document.getElementById('cat-save');
          btn.disabled = true;
          try {
            if (isEdit) {
              await AdminApi.updateCategory(cat.id, {
                name: document.getElementById('cat-name')?.value?.trim(),
                display_order: Number(document.getElementById('cat-order')?.value || 0),
                description: document.getElementById('cat-desc')?.value?.trim(),
              });
              showToast('دسته‌بندی به‌روزرسانی شد.', 'ok');
            } else {
              await AdminApi.createCategory({
                id: document.getElementById('cat-id')?.value?.trim(),
                slug: document.getElementById('cat-slug')?.value?.trim(),
                name: document.getElementById('cat-name')?.value?.trim(),
                display_order: Number(document.getElementById('cat-order')?.value || 0),
                description: document.getElementById('cat-desc')?.value?.trim(),
              });
              showToast('دسته‌بندی جدید ایجاد شد.', 'ok');
            }
            closeModal();
            loadTab();
          } catch (error) {
            errEl.textContent = error?.message || 'ذخیره دسته‌بندی ناموفق بود.';
            errEl.classList.remove('hidden');
          } finally {
            btn.disabled = false;
          }
        });
      },
    });
  };

  const openSportModal = async (sport = null) => {
    const isEdit = Boolean(sport);
    if (categories.length === 0) {
      try {
        const catRes = await AdminApi.listCategories();
        categories = catRes?.results || [];
      } catch (error) {
        showToast(error?.message || 'دریافت فهرست دسته‌بندی‌ها ناموفق بود.', 'err');
        return;
      }
    }
    openModal({
      title: isEdit ? `ویرایش رشته ورزشی: ${sport.name}` : 'افزودن رشته ورزشی جدید',
      size: 'md',
      bodyHtml: `
        <div id="sp-err" class="alert err hidden"></div>
        <div class="form-grid">
          ${
            !isEdit
              ? `<div class="form-field">
                   <label class="form-label" for="sp-id">شناسه انگلیسی *</label>
                   <input id="sp-id" class="input ltr" placeholder="padel" />
                 </div>`
              : `<div class="form-field">
                   <label class="form-label">شناسه</label>
                   <input class="input ltr" value="${escapeHtml(sport.id)}" disabled />
                 </div>`
          }
          <div class="form-field">
            <label class="form-label" for="sp-cat">دسته‌بندی *</label>
            <select id="sp-cat" class="select">
              ${categories
                .map(
                  (c) =>
                    `<option value="${escapeHtml(c.id)}" ${String(sport?.category_id || '') === String(c.id) ? 'selected' : ''}>${escapeHtml(c.name)}</option>`
                )
                .join('')}
            </select>
          </div>
          <div class="form-field full">
            <label class="form-label" for="sp-name">نام رشته *</label>
            <input id="sp-name" class="input" value="${escapeHtml(sport?.name || '')}" placeholder="مثال: پدل" />
          </div>
          <div class="form-field full">
            <label class="form-label" for="sp-summary">معرفی کوتاه *</label>
            <input id="sp-summary" class="input" value="${escapeHtml(sport?.short_summary || '')}" placeholder="توضیح یک‌خطی برای نمایش در کارت رشته" />
          </div>
          <div class="form-field full">
            <label class="form-label" for="sp-desc">توضیحات کامل (اختیاری)</label>
            <textarea id="sp-desc" class="textarea">${escapeHtml(sport?.description || '')}</textarea>
          </div>
          <div class="form-field full">
            <label class="form-label" for="sp-image">نشانی تصویر (اختیاری)</label>
            <input id="sp-image" class="input ltr" value="${escapeHtml(sport?.image_url || '')}" placeholder="https://..." />
          </div>
        </div>
      `,
      footerHtml: `
        <button type="button" class="btn" id="sp-cancel">انصراف</button>
        <button type="button" class="btn btn-primary" id="sp-save">${isEdit ? 'ذخیره تغییرات' : 'ایجاد رشته'}</button>
      `,
      onMount: () => {
        document.getElementById('sp-cancel')?.addEventListener('click', closeModal);
        document.getElementById('sp-save')?.addEventListener('click', async () => {
          const errEl = document.getElementById('sp-err');
          errEl.classList.add('hidden');
          const btn = document.getElementById('sp-save');
          btn.disabled = true;
          try {
            const payload = {
              category_id: document.getElementById('sp-cat')?.value,
              name: document.getElementById('sp-name')?.value?.trim(),
              short_summary: document.getElementById('sp-summary')?.value?.trim(),
              description: document.getElementById('sp-desc')?.value?.trim(),
              image_url: document.getElementById('sp-image')?.value?.trim(),
            };
            if (isEdit) {
              await AdminApi.updateSport(sport.id, payload);
              showToast('رشته ورزشی به‌روزرسانی شد.', 'ok');
            } else {
              await AdminApi.createSport({
                id: document.getElementById('sp-id')?.value?.trim(),
                ...payload,
              });
              showToast('رشته ورزشی جدید ایجاد شد.', 'ok');
            }
            closeModal();
            loadTab();
          } catch (error) {
            errEl.textContent = error?.message || (isEdit ? 'ویرایش رشته ناموفق بود.' : 'ایجاد رشته ناموفق بود.');
            errEl.classList.remove('hidden');
          } finally {
            btn.disabled = false;
          }
        });
      },
    });
  };

  const renderToolbar = () => {
    const bar = document.getElementById('cs-toolbar');
    if (!bar) return;
    if (activeTab === 'categories') {
      bar.innerHTML = '';
      return;
    }
    bar.innerHTML = `
      <div class="toolbar">
        <input type="search" id="sp-f-q" class="input search-input" value="${escapeHtml(sportSearch)}" placeholder="جست‌وجو در نام رشته‌ها..." />
        <select id="sp-f-cat" class="select">
          <option value="">همه دسته‌بندی‌ها</option>
          ${categories.map((c) => `<option value="${escapeHtml(c.id)}" ${sportFilterCat === String(c.id) ? 'selected' : ''}>${escapeHtml(c.name)}</option>`).join('')}
        </select>
      </div>
    `;
    document.getElementById('sp-f-q')?.addEventListener('input', debounce((e) => { sportSearch = e.target.value.trim(); loadTab(); }, 300));
    document.getElementById('sp-f-cat')?.addEventListener('change', (e) => { sportFilterCat = e.target.value; loadTab(); });
  };

  const loadTab = async () => {
    const host = document.getElementById('cs-host');
    if (!host) return;
    host.innerHTML = `<div class="table-wrap"><table class="data-table"><tbody>${skeletonRowsHtml(5, 5)}</tbody></table></div>`;
    try {
      if (activeTab === 'categories') {
        const res = await AdminApi.listCategories();
        categories = res?.results || [];
        if (categories.length === 0) {
          host.innerHTML = `<div class="state-box"><h3>دسته‌بندی‌ای ثبت نشده است</h3><p>اولین دسته‌بندی ورزشی را ایجاد کنید.</p></div>`;
          return;
        }
        host.innerHTML = `<div class="table-wrap"><table class="data-table">
          <thead><tr><th>نام دسته‌بندی</th><th>شناسه / نامک</th><th class="num">تعداد رشته‌ها</th><th class="num">ترتیب</th><th>وضعیت</th><th>عملیات</th></tr></thead>
          <tbody>
            ${categories.map((c) => `<tr>
              <td><div class="cell-primary">${escapeHtml(c.name)}</div>${c.description ? `<div class="cell-secondary">${escapeHtml(c.description)}</div>` : ''}</td>
              <td class="mono">${escapeHtml(c.slug || c.id)}</td>
              <td class="num">${escapeHtml(formatNumberFa(c.sports_count))}</td>
              <td class="num">${escapeHtml(formatNumberFa(c.display_order))}</td>
              <td><span class="status-text ${c.is_active ? 'ok' : 'muted'}">${c.is_active ? 'فعال' : 'غیرفعال'}</span></td>
              <td><div class="row-actions">
                <button type="button" class="btn btn-sm js-cat-edit" data-id="${escapeHtml(c.id)}">ویرایش</button>
                <button type="button" class="btn ${c.is_active ? 'btn-danger' : 'btn-success'} btn-sm js-cat-toggle" data-id="${escapeHtml(c.id)}" data-active="${c.is_active ? '1' : '0'}">${c.is_active ? 'غیرفعال' : 'فعال'}</button>
              </div></td>
            </tr>`).join('')}
          </tbody></table></div>`;
        const byId = new Map(categories.map((x) => [String(x.id), x]));
        host.querySelectorAll('.js-cat-edit').forEach((btn) => btn.addEventListener('click', () => openCategoryModal(byId.get(btn.dataset.id))));
        host.querySelectorAll('.js-cat-toggle').forEach((btn) =>
          btn.addEventListener('click', async () => {
            try {
              await AdminApi.updateCategory(btn.dataset.id, { is_active: btn.dataset.active !== '1' });
              showToast('وضعیت دسته‌بندی تغییر کرد.', 'ok');
              loadTab();
            } catch (e) { showToast(e?.message || 'تغییر وضعیت ناموفق بود.', 'err'); }
          })
        );
      } else {
        if (categories.length === 0) {
          const catRes = await AdminApi.listCategories();
          categories = catRes?.results || [];
          renderToolbar();
        }
        const res = await AdminApi.listSports({ q: sportSearch, category: sportFilterCat });
        const sports = res?.results || res || [];
        if (sports.length === 0) {
          host.innerHTML = `<div class="state-box"><h3>رشته‌ای یافت نشد</h3><p>رشته ورزشی مطابق با جست‌وجو ثبت نشده است.</p></div>`;
          return;
        }
        host.innerHTML = `<div class="table-wrap"><table class="data-table">
          <thead><tr><th>نام رشته</th><th>شناسه</th><th>دسته‌بندی</th><th class="num">تعداد باشگاه</th><th>وضعیت</th><th>عملیات</th></tr></thead>
          <tbody>
            ${sports.map((s) => `<tr>
              <td><div class="cell-primary">${escapeHtml(s.name)}</div>${s.short_summary ? `<div class="cell-secondary">${escapeHtml(s.short_summary)}</div>` : ''}</td>
              <td class="mono">${escapeHtml(s.id)}</td>
              <td>${escapeHtml(s.category_name || '—')}</td>
              <td class="num">${escapeHtml(formatNumberFa(s.clubs_count))}</td>
              <td><span class="status-text ${s.is_active ? 'ok' : 'muted'}">${s.is_active ? 'فعال' : 'غیرفعال'}</span></td>
              <td><div class="row-actions">
                <button type="button" class="btn btn-sm js-sp-edit" data-id="${escapeHtml(s.id)}">ویرایش</button>
                <button type="button" class="btn ${s.is_active ? 'btn-danger' : 'btn-success'} btn-sm js-sp-toggle" data-id="${escapeHtml(s.id)}" data-active="${s.is_active ? '1' : '0'}">${s.is_active ? 'غیرفعال‌سازی' : 'فعال‌سازی'}</button>
              </div></td>
            </tr>`).join('')}
          </tbody></table></div>`;
        const sportsById = new Map(sports.map((x) => [String(x.id), x]));
        host.querySelectorAll('.js-sp-edit').forEach((btn) =>
          btn.addEventListener('click', () => openSportModal(sportsById.get(btn.dataset.id)))
        );
        host.querySelectorAll('.js-sp-toggle').forEach((btn) =>
          btn.addEventListener('click', async () => {
            try {
              await AdminApi.updateSportStatus(btn.dataset.id, btn.dataset.active !== '1');
              showToast('وضعیت رشته ورزشی به‌روزرسانی شد.', 'ok');
              loadTab();
            } catch (e) { showToast(e?.message || 'تغییر وضعیت ناموفق بود.', 'err'); }
          })
        );
      }
    } catch (error) {
      host.innerHTML = `<div class="state-box"><h3>خطا در بارگذاری اطلاعات</h3><p>${escapeHtml(error?.message || '')}</p><button type="button" class="btn btn-primary" id="cs-retry">تلاش مجدد</button></div>`;
      document.getElementById('cs-retry')?.addEventListener('click', loadTab);
    }
  };

  container.querySelectorAll('.tab-btn').forEach((btn) =>
    btn.addEventListener('click', () => {
      activeTab = btn.dataset.tab;
      container.querySelectorAll('.tab-btn').forEach((b) => b.classList.toggle('is-active', b === btn));
      syncCreateButton();
      renderToolbar();
      loadTab();
    })
  );
  document.getElementById('cs-refresh-btn')?.addEventListener('click', loadTab);
  document.getElementById('cs-create-btn')?.addEventListener('click', () => {
    if (activeTab === 'categories') openCategoryModal(null);
    else openSportModal(null);
  });

  syncCreateButton();
  renderToolbar();
  await loadTab();
}
