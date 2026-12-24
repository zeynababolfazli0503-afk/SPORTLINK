/**
 * SPORTLINK Super Admin — Neighborhoods, Club Types & Facilities Management View
 */

import { AdminApi } from '../api.js';
import {
  closeModal,
  escapeHtml,
  formatNumberFa,
  openModal,
  showToast,
  skeletonRowsHtml,
} from '../utils.js';

const TABS = [
  { id: 'neighborhoods', label: 'محله‌ها', createLabel: 'افزودن محله' },
  { id: 'club-types', label: 'انواع مجموعه', createLabel: 'افزودن نوع مجموعه' },
  { id: 'facilities', label: 'امکانات رفاهی', createLabel: 'افزودن امکانات' },
];

export async function renderCatalogGeoView(container) {
  let activeTab = 'neighborhoods';

  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1>محله‌ها، انواع مجموعه و امکانات</h1>
        <p>مدیریت فهرست محله‌های شهری، دسته‌بندی انواع باشگاه و امکانات استاندارد</p>
      </div>
      <div class="page-head-actions">
        <button type="button" class="btn" id="geo-refresh-btn">تازه‌سازی</button>
        <button type="button" class="btn btn-primary" id="geo-create-btn">افزودن محله</button>
      </div>
    </div>

    <div class="tabs" role="tablist">
      ${TABS.map(
        (t) => `<button type="button" class="tab-btn ${t.id === activeTab ? 'is-active' : ''}" role="tab" data-tab="${t.id}">${escapeHtml(t.label)}</button>`
      ).join('')}
    </div>

    <div id="geo-host"></div>
  `;

  const syncBtn = () => {
    const meta = TABS.find((t) => t.id === activeTab);
    const btn = document.getElementById('geo-create-btn');
    if (btn && meta) btn.textContent = meta.createLabel;
  };

  const openEntityModal = (item = null) => {
    const isEdit = Boolean(item);
    const isFacility = activeTab === 'facilities';
    const titleBase =
      activeTab === 'neighborhoods' ? 'محله' : activeTab === 'club-types' ? 'نوع مجموعه' : 'امکانات';

    openModal({
      title: isEdit ? `ویرایش ${titleBase}: ${item.name}` : `ایجاد ${titleBase} جدید`,
      size: 'sm',
      bodyHtml: `
        <div id="geo-err" class="alert err hidden"></div>
        <div class="form-field" style="margin-bottom:12px;">
          <label class="form-label" for="geo-name">نام فارسی *</label>
          <input id="geo-name" class="input" value="${escapeHtml(item?.name || '')}" />
        </div>
        ${
          !isEdit
            ? `<div class="form-field" style="margin-bottom:12px;">
                 <label class="form-label" for="geo-slug">${isFacility ? 'شناسه انگلیسی *' : 'نامک انگلیسی (Slug) *'}</label>
                 <input id="geo-slug" class="input ltr" placeholder="${isFacility ? 'parking' : 'vakilabad'}" />
               </div>`
            : ''
        }
        <div class="form-field" style="margin-bottom:12px;">
          <label class="form-label" for="geo-order">ترتیب نمایش</label>
          <input id="geo-order" type="number" class="input ltr" value="${escapeHtml(item?.display_order ?? 0)}" />
        </div>
        ${
          isFacility
            ? `<label class="checkbox-row">
                 <input type="checkbox" id="geo-std" ${item ? (item.is_standard ? 'checked' : '') : 'checked'} />
                 <span>امکانات استاندارد سامانه</span>
               </label>`
            : ''
        }
      `,
      footerHtml: `
        <button type="button" class="btn" id="geo-cancel">انصراف</button>
        <button type="button" class="btn btn-primary" id="geo-save">${isEdit ? 'ذخیره' : 'ایجاد'}</button>
      `,
      onMount: () => {
        document.getElementById('geo-cancel')?.addEventListener('click', closeModal);
        document.getElementById('geo-save')?.addEventListener('click', async () => {
          const errEl = document.getElementById('geo-err');
          errEl.classList.add('hidden');
          const btn = document.getElementById('geo-save');
          btn.disabled = true;
          const payload = {
            name: document.getElementById('geo-name')?.value?.trim(),
            display_order: Number(document.getElementById('geo-order')?.value || 0),
          };
          if (isFacility) {
            payload.is_standard = Boolean(document.getElementById('geo-std')?.checked);
            if (!isEdit) payload.id = document.getElementById('geo-slug')?.value?.trim();
          } else if (!isEdit) {
            payload.slug = document.getElementById('geo-slug')?.value?.trim();
          }
          try {
            if (activeTab === 'neighborhoods') {
              if (isEdit) await AdminApi.updateNeighborhood(item.id, payload);
              else await AdminApi.createNeighborhood(payload);
            } else if (activeTab === 'club-types') {
              if (isEdit) await AdminApi.updateClubType(item.id, payload);
              else await AdminApi.createClubType(payload);
            } else {
              if (isEdit) await AdminApi.updateFacility(item.id, payload);
              else await AdminApi.createFacility(payload);
            }
            closeModal();
            showToast(`${titleBase} با موفقیت ذخیره شد.`, 'ok');
            loadTab();
          } catch (error) {
            errEl.textContent = error?.message || 'ذخیره ناموفق بود.';
            errEl.classList.remove('hidden');
          } finally {
            btn.disabled = false;
          }
        });
      },
    });
  };

  const toggleActive = async (item) => {
    const nextActive = !item.is_active;
    try {
      if (activeTab === 'neighborhoods') await AdminApi.updateNeighborhood(item.id, { is_active: nextActive });
      else if (activeTab === 'club-types') await AdminApi.updateClubType(item.id, { is_active: nextActive });
      else await AdminApi.updateFacility(item.id, { is_active: nextActive });
      showToast('وضعیت مورد انتخاب‌شده تغییر کرد.', 'ok');
      loadTab();
    } catch (error) {
      showToast(error?.message || 'تغییر وضعیت ناموفق بود.', 'err');
    }
  };

  const loadTab = async () => {
    const host = document.getElementById('geo-host');
    if (!host) return;
    host.innerHTML = `<div class="table-wrap"><table class="data-table"><tbody>${skeletonRowsHtml(5, 5)}</tbody></table></div>`;

    try {
      const res =
        activeTab === 'neighborhoods'
          ? await AdminApi.listNeighborhoods()
          : activeTab === 'club-types'
            ? await AdminApi.listClubTypes()
            : await AdminApi.listFacilities();
      const rows = res?.results || [];
      if (rows.length === 0) {
        host.innerHTML = `<div class="state-box"><h3>موردی ثبت نشده است</h3><p>با کلیک بر روی دکمه افزودن می‌توانید اولین مورد را ثبت کنید.</p></div>`;
        return;
      }

      const keyColLabel = activeTab === 'facilities' ? 'شناسه' : 'نامک / شهر';
      host.innerHTML = `<div class="table-wrap"><table class="data-table">
        <thead><tr><th>نام</th><th>${escapeHtml(keyColLabel)}</th><th class="num">تعداد باشگاه</th><th class="num">ترتیب</th><th>وضعیت</th><th>عملیات</th></tr></thead>
        <tbody>
          ${rows
            .map(
              (item) => `<tr>
                <td><div class="cell-primary">${escapeHtml(item.name)}</div>${activeTab === 'facilities' ? `<div class="cell-secondary">${item.is_standard ? 'استاندارد' : 'سفارشی'}</div>` : ''}</td>
                <td class="mono">${escapeHtml(activeTab === 'facilities' ? item.id : item.slug)}${item.city_name ? ` <span class="cell-secondary" style="font-family:var(--font-fa);">(${escapeHtml(item.city_name)})</span>` : ''}</td>
                <td class="num">${escapeHtml(formatNumberFa(item.clubs_count))}</td>
                <td class="num">${escapeHtml(formatNumberFa(item.display_order))}</td>
                <td><span class="status-text ${item.is_active ? 'ok' : 'muted'}">${item.is_active ? 'فعال' : 'غیرفعال'}</span></td>
                <td><div class="row-actions">
                  <button type="button" class="btn btn-sm js-geo-edit" data-id="${escapeHtml(item.id)}">ویرایش</button>
                  <button type="button" class="btn ${item.is_active ? 'btn-danger' : 'btn-success'} btn-sm js-geo-toggle" data-id="${escapeHtml(item.id)}">${item.is_active ? 'غیرفعال' : 'فعال'}</button>
                </div></td>
              </tr>`
            )
            .join('')}
        </tbody></table></div>`;

      const byId = new Map(rows.map((x) => [String(x.id), x]));
      host.querySelectorAll('.js-geo-edit').forEach((btn) => btn.addEventListener('click', () => openEntityModal(byId.get(btn.dataset.id))));
      host.querySelectorAll('.js-geo-toggle').forEach((btn) => btn.addEventListener('click', () => toggleActive(byId.get(btn.dataset.id))));
    } catch (error) {
      host.innerHTML = `<div class="state-box"><h3>خطا در دریافت اطلاعات</h3><p>${escapeHtml(error?.message || '')}</p><button type="button" class="btn btn-primary" id="geo-retry">تلاش مجدد</button></div>`;
      document.getElementById('geo-retry')?.addEventListener('click', loadTab);
    }
  };

  container.querySelectorAll('.tab-btn').forEach((btn) =>
    btn.addEventListener('click', () => {
      activeTab = btn.dataset.tab;
      container.querySelectorAll('.tab-btn').forEach((b) => b.classList.toggle('is-active', b === btn));
      syncBtn();
      loadTab();
    })
  );
  document.getElementById('geo-refresh-btn')?.addEventListener('click', loadTab);
  document.getElementById('geo-create-btn')?.addEventListener('click', () => openEntityModal(null));

  syncBtn();
  await loadTab();
}
