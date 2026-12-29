/**
 * SPORTLINK Super Admin — Clubs Management View
 * Full filtering, sorting, pagination, create modal, detail/edit modal,
 * completeness checklist, approve/publish/unpublish/reject workflows.
 */

import { AdminApi } from '../api.js';
import {
  closeModal,
  clubStatusMeta,
  confirmAction,
  debounce,
  escapeHtml,
  formatNumberFa,
  formatToman,
  openModal,
  renderPaginationHtml,
  showToast,
  skeletonRowsHtml,
  toJalaliDate,
} from '../utils.js';

function completenessSummaryHtml(comp) {
  if (!comp?.checks) return '—';
  const ok = Boolean(comp.required_complete);
  return `<span class="status-text ${ok ? 'ok' : 'warn'}">${escapeHtml(formatNumberFa(comp.filled_count))}/${escapeHtml(formatNumberFa(comp.total_count))} ${ok ? 'آماده انتشار' : 'ناقص'}</span>`;
}

function completenessChecklistHtml(comp) {
  const labels = {
    name: 'نام باشگاه',
    full_address: 'آدرس کامل',
    phone: 'شماره تماس معتبر',
    neighborhood: 'محله',
    club_type: 'نوع مجموعه',
    has_sports: 'حداقل یک رشته',
    has_images: 'تصویر گالری',
  };
  const checks = comp?.checks || {};
  return `<div class="checklist">
    ${Object.entries(labels)
      .map(([k, lbl]) => {
        const pass = Boolean(checks[k]);
        return `<span class="status-text ${pass ? 'ok' : 'muted'}">${pass ? '✓' : '○'} ${escapeHtml(lbl)}</span>`;
      })
      .join('')}
  </div>`;
}

export async function renderClubsView(container, ctx = {}) {
  const state = {
    q: '',
    status: '',
    sport: '',
    neighborhood_id: '',
    club_type_id: '',
    has_price: '',
    price_min: '',
    price_max: '',
    sort: 'newest',
    page: 1,
    page_size: 20,
    catalog: { sports: [], neighborhoods: [], clubTypes: [] },
  };

  container.innerHTML = `
    <div class="page-head">
      <div>
        <h1>مدیریت باشگاه‌ها</h1>
        <p>جست‌وجو، فیلتر، ویرایش اطلاعات، بررسی تکمیل‌بودن پرونده و کنترل انتشار باشگاه‌ها</p>
      </div>
      <div class="page-head-actions">
        <button type="button" class="btn" id="clubs-refresh-btn">تازه‌سازی</button>
        <button type="button" class="btn btn-primary" id="clubs-create-btn">افزودن باشگاه جدید</button>
      </div>
    </div>

    <div class="panel" style="margin-bottom:16px;padding:14px 16px;">
      <div class="toolbar" style="margin-bottom:10px;">
        <input type="search" id="club-f-q" class="input search-input" placeholder="جست‌وجو بر اساس نام، آدرس، محله یا تلفن..." />
        <select id="club-f-status" class="select">
          <option value="">همه وضعیت‌ها</option>
          <option value="published">تأیید و منتشرشده</option>
          <option value="pending">در انتظار بررسی</option>
          <option value="rejected">ردشده</option>
          <option value="archived">بایگانی / منتشرنشده</option>
        </select>
        <select id="club-f-sport" class="select">
          <option value="">همه رشته‌ها</option>
        </select>
        <select id="club-f-hood" class="select">
          <option value="">همه محله‌ها</option>
        </select>
        <select id="club-f-type" class="select">
          <option value="">همه انواع مجموعه</option>
        </select>
      </div>
      <div class="toolbar" style="margin-bottom:0;">
        <select id="club-f-hasprice" class="select">
          <option value="">همه تعرفه‌ها</option>
          <option value="true">دارای قیمت مشخص</option>
          <option value="false">استعلام قیمت</option>
        </select>
        <input type="number" min="0" id="club-f-pmin" class="input ltr" placeholder="حداقل قیمت (تومان)" />
        <input type="number" min="0" id="club-f-pmax" class="input ltr" placeholder="حداکثر قیمت (تومان)" />
        <select id="club-f-sort" class="select">
          <option value="newest">جدیدترین</option>
          <option value="oldest">قدیمی‌ترین</option>
          <option value="name">نام (الفبا)</option>
          <option value="views">پربازدیدترین</option>
          <option value="price_asc">ارزان‌ترین</option>
          <option value="price_desc">گران‌ترین</option>
        </select>
        <button type="button" class="btn btn-ghost btn-sm" id="club-f-reset">پاک‌کردن فیلترها</button>
      </div>
    </div>

    <div class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th>نام باشگاه</th>
            <th>نوع و محله</th>
            <th>مدیر</th>
            <th>تعرفه</th>
            <th>تکمیل اطلاعات</th>
            <th>وضعیت</th>
            <th class="num">بازدید</th>
            <th>عملیات</th>
          </tr>
        </thead>
        <tbody id="clubs-tbody">${skeletonRowsHtml(8, 6)}</tbody>
      </table>
    </div>
    <div id="clubs-pagination"></div>
  `;

  const loadCatalogs = async () => {
    const [sportsRes, hoodsRes, typesRes] = await Promise.allSettled([
      AdminApi.listSports(),
      AdminApi.listNeighborhoods(),
      AdminApi.listClubTypes(),
    ]);
    state.catalog.sports = sportsRes.status === 'fulfilled' ? (sportsRes.value?.results || sportsRes.value || []) : [];
    state.catalog.neighborhoods = hoodsRes.status === 'fulfilled' ? (hoodsRes.value?.results || []) : [];
    state.catalog.clubTypes = typesRes.status === 'fulfilled' ? (typesRes.value?.results || []) : [];

    const sportSel = document.getElementById('club-f-sport');
    const hoodSel = document.getElementById('club-f-hood');
    const typeSel = document.getElementById('club-f-type');
    if (sportSel) {
      sportSel.innerHTML = `<option value="">همه رشته‌ها</option>${state.catalog.sports
        .map((s) => `<option value="${escapeHtml(s.id)}">${escapeHtml(s.name)}</option>`)
        .join('')}`;
    }
    if (hoodSel) {
      hoodSel.innerHTML = `<option value="">همه محله‌ها</option>${state.catalog.neighborhoods
        .map((n) => `<option value="${escapeHtml(n.id)}">${escapeHtml(n.name)}</option>`)
        .join('')}`;
    }
    if (typeSel) {
      typeSel.innerHTML = `<option value="">همه انواع مجموعه</option>${state.catalog.clubTypes
        .map((t) => `<option value="${escapeHtml(t.id)}">${escapeHtml(t.name)}</option>`)
        .join('')}`;
    }
  };

  const handleStatusChange = async (club, targetStatus) => {
    const needsReason = targetStatus === 'rejected';
    const metaMap = {
      published: { title: 'تأیید و انتشار باشگاه', msg: `آیا باشگاه «${club.name}» منتشر شود؟`, btn: 'تأیید و انتشار', danger: false },
      archived: { title: 'توقف انتشار / بایگانی', msg: `آیا باشگاه «${club.name}» از نمایش عمومی خارج و بایگانی شود؟`, btn: 'توقف انتشار', danger: true },
      rejected: { title: 'رد درخواست باشگاه', msg: `لطفاً دلیل رد باشگاه «${club.name}» را ثبت کنید.`, btn: 'رد باشگاه', danger: true },
    };
    const info = metaMap[targetStatus];
    if (!info) return;

    const decision = await confirmAction({
      title: info.title,
      message: info.msg,
      confirmText: info.btn,
      danger: info.danger,
      requireReason: needsReason,
      reasonLabel: 'دلیل رد باشگاه',
      reasonMinLen: 5,
    });
    if (!decision) return;

    try {
      await AdminApi.updateClubStatus(club.id, targetStatus, decision.reason);
      showToast(`وضعیت باشگاه «${club.name}» به‌روزرسانی شد.`, 'ok');
      await loadTable();
      ctx.refreshPendingBadge?.();
    } catch (error) {
      showToast(error?.message || 'تغییر وضعیت باشگاه ناموفق بود.', 'err');
    }
  };

  const openCreateModal = () => {
    const hoodOpts = state.catalog.neighborhoods
      .filter((n) => n.is_active)
      .map((n) => `<option value="${escapeHtml(n.id)}">${escapeHtml(n.name)}</option>`)
      .join('');
    const typeOpts = state.catalog.clubTypes
      .filter((t) => t.is_active)
      .map((t) => `<option value="${escapeHtml(t.id)}">${escapeHtml(t.name)}</option>`)
      .join('');

    openModal({
      title: 'ثبت مستقیم باشگاه جدید',
      size: 'lg',
      bodyHtml: `
        <div id="create-club-err" class="alert err hidden"></div>
        <form id="create-club-form" class="form-grid" novalidate>
          <div class="form-field">
            <label class="form-label" for="cc-name">نام باشگاه *</label>
            <input id="cc-name" class="input" required />
          </div>
          <div class="form-field">
            <label class="form-label" for="cc-phone">شماره تماس *</label>
            <input id="cc-phone" class="input ltr" placeholder="0513..." required />
          </div>
          <div class="form-field">
            <label class="form-label" for="cc-type">نوع مجموعه *</label>
            <select id="cc-type" class="select" required>${typeOpts || '<option value="">موردی یافت نشد</option>'}</select>
          </div>
          <div class="form-field">
            <label class="form-label" for="cc-hood">محله *</label>
            <select id="cc-hood" class="select" required>${hoodOpts || '<option value="">موردی یافت نشد</option>'}</select>
          </div>
          <div class="form-field full">
            <label class="form-label" for="cc-full-addr">آدرس کامل *</label>
            <input id="cc-full-addr" class="input" required />
          </div>
          <div class="form-field">
            <label class="form-label" for="cc-short-addr">آدرس کوتاه</label>
            <input id="cc-short-addr" class="input" />
          </div>
          <div class="form-field">
            <label class="form-label" for="cc-status">وضعیت اولیه</label>
            <select id="cc-status" class="select">
              <option value="published">منتشرشده</option>
              <option value="pending">در انتظار بررسی</option>
              <option value="archived">بایگانی</option>
            </select>
          </div>
          <div class="form-field full">
            <label class="form-label" for="cc-website">وب‌سایت (اختیاری)</label>
            <input id="cc-website" class="input ltr" placeholder="https://..." />
          </div>
          <div class="form-field full">
            <label class="form-label" for="cc-short-desc">معرفی کوتاه</label>
            <input id="cc-short-desc" class="input" />
          </div>
          <div class="form-field full">
            <label class="form-label" for="cc-desc">توضیحات تکمیلی</label>
            <textarea id="cc-desc" class="textarea"></textarea>
          </div>
        </form>
      `,
      footerHtml: `
        <button type="button" class="btn" id="cc-cancel">انصراف</button>
        <button type="button" class="btn btn-primary" id="cc-submit">ثبت باشگاه</button>
      `,
      onMount: () => {
        document.getElementById('cc-cancel')?.addEventListener('click', closeModal);
        document.getElementById('cc-submit')?.addEventListener('click', async () => {
          const errEl = document.getElementById('create-club-err');
          const btn = document.getElementById('cc-submit');
          errEl.classList.add('hidden');
          const payload = {
            name: document.getElementById('cc-name')?.value?.trim(),
            phone: document.getElementById('cc-phone')?.value?.trim(),
            club_type_id: Number(document.getElementById('cc-type')?.value),
            neighborhood_id: Number(document.getElementById('cc-hood')?.value),
            full_address: document.getElementById('cc-full-addr')?.value?.trim(),
            short_address: document.getElementById('cc-short-addr')?.value?.trim(),
            status: document.getElementById('cc-status')?.value,
            website_url: document.getElementById('cc-website')?.value?.trim(),
            short_description: document.getElementById('cc-short-desc')?.value?.trim(),
            description: document.getElementById('cc-desc')?.value?.trim(),
          };
          btn.disabled = true;
          btn.textContent = 'در حال ثبت...';
          try {
            await AdminApi.createClub(payload);
            closeModal();
            showToast('باشگاه جدید با موفقیت ثبت شد.', 'ok');
            await loadTable();
            ctx.refreshPendingBadge?.();
          } catch (error) {
            errEl.textContent = error?.message || 'ثبت باشگاه ناموفق بود.';
            errEl.classList.remove('hidden');
          } finally {
            btn.disabled = false;
            btn.textContent = 'ثبت باشگاه';
          }
        });
      },
    });
  };

  const openDetailEditModal = async (clubId) => {
    openModal({
      title: 'در حال دریافت اطلاعات باشگاه...',
      size: 'lg',
      bodyHtml: `<div class="skeleton skel-line"></div><div class="skeleton skel-line"></div><div class="skeleton" style="height:180px;"></div>`,
    });

    try {
      const res = await AdminApi.getClub(clubId);
      const club = res?.club || res;
      if (!club) throw new Error('اطلاعات باشگاه دریافت نشد.');
      const selectedSports = new Set((club.sports || []).map((s) => String(s.id)));

      const hoodOpts = state.catalog.neighborhoods
        .filter((n) => n.is_active || Number(n.id) === Number(club.neighborhood_id))
        .map((n) => {
          const label = n.is_active ? n.name : `${n.name} (غیرفعال)`;
          return `<option value="${escapeHtml(n.id)}" ${Number(n.id) === Number(club.neighborhood_id) ? 'selected' : ''}>${escapeHtml(label)}</option>`;
        })
        .join('');
      const typeOpts = state.catalog.clubTypes
        .filter((t) => t.is_active || Number(t.id) === Number(club.club_type_id))
        .map((t) => {
          const label = t.is_active ? t.name : `${t.name} (غیرفعال)`;
          return `<option value="${escapeHtml(t.id)}" ${Number(t.id) === Number(club.club_type_id) ? 'selected' : ''}>${escapeHtml(label)}</option>`;
        })
        .join('');
      const sportBoxes = state.catalog.sports
        .map(
          (s) => `<label class="checkbox-row">
            <input type="checkbox" name="ec-sport" value="${escapeHtml(s.id)}" ${selectedSports.has(String(s.id)) ? 'checked' : ''} />
            <span>${escapeHtml(s.name)}</span>
          </label>`
        )
        .join('');

      const st = clubStatusMeta(club.status);

      openModal({
        title: `جزئیات و ویرایش: ${club.name}`,
        size: 'lg',
        bodyHtml: `
          <div id="ec-err" class="alert err hidden"></div>
          <div class="kv-grid">
            <div><div class="kv-item-label">وضعیت فعلی</div><div class="kv-item-val"><span class="status-text ${st.cls}">${escapeHtml(club.status_label || st.label)}</span></div></div>
            <div><div class="kv-item-label">مدیر باشگاه</div><div class="kv-item-val">${escapeHtml(club.manager_name || 'تخصیص نیافته')} ${club.manager_mobile ? `<span class="ltr">(${escapeHtml(club.manager_mobile)})</span>` : ''}</div></div>
            <div><div class="kv-item-label">بازدید / نمایش / تماس</div><div class="kv-item-val tabular-nums">${escapeHtml(formatNumberFa(club.views_count))} / ${escapeHtml(formatNumberFa(club.search_impressions))} / ${escapeHtml(formatNumberFa(club.phone_clicks))}</div></div>
            <div><div class="kv-item-label">تاریخ ثبت / بروزرسانی</div><div class="kv-item-val tabular-nums">${escapeHtml(toJalaliDate(club.created_at))} · ${escapeHtml(toJalaliDate(club.updated_at))}</div></div>
          </div>

          ${club.rejection_reason ? `<div class="alert warn">دلیل رد قبلی: ${escapeHtml(club.rejection_reason)}</div>` : ''}
          <div style="margin-bottom:6px;font-size:12.5px;color:var(--text-muted);">وضعیت تکمیل اطلاعات (برای انتشار عمومی، ۵ مورد اول الزامی است):</div>
          ${completenessChecklistHtml(club.completeness)}

          <form id="ec-form" class="form-grid" novalidate>
            <div class="form-field">
              <label class="form-label" for="ec-name">نام باشگاه *</label>
              <input id="ec-name" class="input" value="${escapeHtml(club.name)}" required />
            </div>
            <div class="form-field">
              <label class="form-label" for="ec-phone">شماره تماس *</label>
              <input id="ec-phone" class="input ltr" value="${escapeHtml(club.phone)}" required />
            </div>
            <div class="form-field">
              <label class="form-label" for="ec-type">نوع مجموعه</label>
              <select id="ec-type" class="select">${typeOpts}</select>
            </div>
            <div class="form-field">
              <label class="form-label" for="ec-hood">محله</label>
              <select id="ec-hood" class="select">${hoodOpts}</select>
            </div>
            <div class="form-field full">
              <label class="form-label" for="ec-full-addr">آدرس کامل *</label>
              <input id="ec-full-addr" class="input" value="${escapeHtml(club.full_address)}" required />
            </div>
            <div class="form-field">
              <label class="form-label" for="ec-short-addr">آدرس کوتاه</label>
              <input id="ec-short-addr" class="input" value="${escapeHtml(club.short_address)}" />
            </div>
            <div class="form-field">
              <label class="form-label" for="ec-order">ترتیب نمایش</label>
              <input id="ec-order" type="number" class="input ltr" value="${escapeHtml(club.display_order ?? 0)}" />
            </div>
            <div class="form-field full">
              <label class="checkbox-row">
                <input type="checkbox" id="ec-has-price" ${club.has_price ? 'checked' : ''} />
                <span>دارای تعرفه مشخص (در غیر این‌صورت «استعلام قیمت»)</span>
              </label>
            </div>
            <div class="form-field">
              <label class="form-label" for="ec-pmin">حداقل تعرفه (تومان)</label>
              <input id="ec-pmin" type="number" min="0" class="input ltr" value="${escapeHtml(club.price_min_toman ?? '')}" />
            </div>
            <div class="form-field">
              <label class="form-label" for="ec-pmax">حداکثر تعرفه (تومان)</label>
              <input id="ec-pmax" type="number" min="0" class="input ltr" value="${escapeHtml(club.price_max_toman ?? '')}" />
            </div>
            <div class="form-field full">
              <label class="form-label" for="ec-plabel">برچسب تعرفه</label>
              <input id="ec-plabel" class="input" value="${escapeHtml(club.price_label || '')}" />
            </div>
            <div class="form-field">
              <label class="form-label" for="ec-web">وب‌سایت</label>
              <input id="ec-web" class="input ltr" value="${escapeHtml(club.website_url || '')}" />
            </div>
            <div class="form-field" style="justify-content:flex-end;">
              <label class="checkbox-row">
                <input type="checkbox" id="ec-featured" ${club.is_featured ? 'checked' : ''} />
                <span>نمایش به‌عنوان باشگاه ویژه</span>
              </label>
            </div>
            <div class="form-field">
              <label class="form-label" for="ec-insta">اینستاگرام</label>
              <input id="ec-insta" class="input ltr" value="${escapeHtml(club.instagram_handle || '')}" />
            </div>
            <div class="form-field">
              <label class="form-label" for="ec-tg">تلگرام</label>
              <input id="ec-tg" class="input ltr" value="${escapeHtml(club.telegram_handle || '')}" />
            </div>
            <div class="form-field full">
              <label class="form-label" for="ec-short-desc">معرفی کوتاه</label>
              <input id="ec-short-desc" class="input" value="${escapeHtml(club.short_description || '')}" />
            </div>
            <div class="form-field full">
              <label class="form-label" for="ec-desc">توضیحات کامل</label>
              <textarea id="ec-desc" class="textarea">${escapeHtml(club.description || '')}</textarea>
            </div>
            <div class="form-field full">
              <label class="form-label">رشته‌های ورزشی فعال</label>
              <div class="checkbox-grid">${sportBoxes || '<span class="cell-secondary">رشته‌ای ثبت نشده است.</span>'}</div>
            </div>
          </form>
        `,
        footerHtml: `
          <button type="button" class="btn" id="ec-cancel">بستن</button>
          <button type="button" class="btn btn-primary" id="ec-save">ذخیره تغییرات</button>
        `,
        onMount: () => {
          document.getElementById('ec-cancel')?.addEventListener('click', closeModal);
          document.getElementById('ec-save')?.addEventListener('click', async () => {
            const errEl = document.getElementById('ec-err');
            const saveBtn = document.getElementById('ec-save');
            errEl.classList.add('hidden');
            const hasPrice = Boolean(document.getElementById('ec-has-price')?.checked);
            const pminRaw = document.getElementById('ec-pmin')?.value?.trim();
            const pmaxRaw = document.getElementById('ec-pmax')?.value?.trim();
            const sportIds = Array.from(document.querySelectorAll('input[name="ec-sport"]:checked')).map((el) => el.value);
            const payload = {
              name: document.getElementById('ec-name')?.value?.trim(),
              phone: document.getElementById('ec-phone')?.value?.trim(),
              club_type_id: Number(document.getElementById('ec-type')?.value),
              neighborhood_id: Number(document.getElementById('ec-hood')?.value),
              full_address: document.getElementById('ec-full-addr')?.value?.trim(),
              short_address: document.getElementById('ec-short-addr')?.value?.trim(),
              display_order: Number(document.getElementById('ec-order')?.value || 0),
              has_price: hasPrice,
              price_min_toman: hasPrice && pminRaw !== '' ? Number(pminRaw) : null,
              price_max_toman: hasPrice && pmaxRaw !== '' ? Number(pmaxRaw) : null,
              price_label: document.getElementById('ec-plabel')?.value?.trim(),
              website_url: document.getElementById('ec-web')?.value?.trim(),
              instagram_handle: document.getElementById('ec-insta')?.value?.trim(),
              telegram_handle: document.getElementById('ec-tg')?.value?.trim(),
              is_featured: Boolean(document.getElementById('ec-featured')?.checked),
              short_description: document.getElementById('ec-short-desc')?.value?.trim(),
              description: document.getElementById('ec-desc')?.value?.trim(),
              sport_ids: sportIds,
            };

            saveBtn.disabled = true;
            saveBtn.textContent = 'در حال ذخیره...';
            try {
              await AdminApi.updateClub(clubId, payload);
              closeModal();
              showToast('تغییرات باشگاه ذخیره شد.', 'ok');
              await loadTable();
            } catch (error) {
              errEl.textContent = error?.message || 'ذخیره تغییرات ناموفق بود.';
              errEl.classList.remove('hidden');
            } finally {
              saveBtn.disabled = false;
              saveBtn.textContent = 'ذخیره تغییرات';
            }
          });
        },
      });
    } catch (error) {
      openModal({
        title: 'خطا در دریافت اطلاعات',
        size: 'sm',
        bodyHtml: `<div class="alert err">${escapeHtml(error?.message || 'دریافت جزئیات باشگاه ناموفق بود.')}</div>`,
        footerHtml: `<button type="button" class="btn" id="ec-close-err">بستن</button>`,
        onMount: () => document.getElementById('ec-close-err')?.addEventListener('click', closeModal),
      });
    }
  };

  const loadTable = async () => {
    const tbody = document.getElementById('clubs-tbody');
    const pagEl = document.getElementById('clubs-pagination');
    if (!tbody || !pagEl) return;
    tbody.innerHTML = skeletonRowsHtml(8, 6);

    try {
      const data = await AdminApi.listClubs({
        q: state.q,
        status: state.status,
        sport: state.sport,
        neighborhood_id: state.neighborhood_id,
        club_type_id: state.club_type_id,
        has_price: state.has_price,
        price_min: state.price_min,
        price_max: state.price_max,
        sort: state.sort,
        page: state.page,
        page_size: state.page_size,
      });

      const items = data?.results || [];
      if (items.length === 0) {
        tbody.innerHTML = `<tr><td colspan="8"><div class="state-box" style="border:none;background:transparent;"><h3>باشگاهی یافت نشد</h3><p>با فیلترهای انتخاب‌شده هیچ باشگاهی مطابقت ندارد.</p></div></td></tr>`;
        pagEl.innerHTML = '';
        return;
      }

      tbody.innerHTML = items
        .map((club) => {
          const st = clubStatusMeta(club.status);
          const priceText = club.has_price ? (club.price_label || formatToman(club.price_min_toman)) : 'استعلام قیمت';
          return `
            <tr>
              <td>
                <div class="cell-primary">${escapeHtml(club.name)}${club.is_featured ? ' <span style="color:var(--gold);font-size:11px;">(ویژه)</span>' : ''}</div>
                <div class="cell-secondary ltr">${escapeHtml(club.phone || '—')}</div>
              </td>
              <td>
                <div>${escapeHtml(club.type_name)}</div>
                <div class="cell-secondary">${escapeHtml(club.neighborhood_name)}</div>
              </td>
              <td>${escapeHtml(club.manager_name || '—')}</td>
              <td class="tabular-nums">${escapeHtml(priceText)}</td>
              <td>${completenessSummaryHtml(club.completeness)}</td>
              <td><span class="status-text ${st.cls}">${escapeHtml(club.status_label || st.label)}</span></td>
              <td class="num">${escapeHtml(formatNumberFa(club.views_count))}</td>
              <td>
                <div class="row-actions">
                  <button type="button" class="btn btn-sm js-edit-club" data-id="${escapeHtml(club.id)}">ویرایش</button>
                  ${
                    club.status !== 'published'
                      ? `<button type="button" class="btn btn-success btn-sm js-status-club" data-id="${escapeHtml(club.id)}" data-status="published">انتشار</button>`
                      : `<button type="button" class="btn btn-sm js-status-club" data-id="${escapeHtml(club.id)}" data-status="archived">بایگانی</button>`
                  }
                  ${
                    club.status === 'pending'
                      ? `<button type="button" class="btn btn-danger btn-sm js-status-club" data-id="${escapeHtml(club.id)}" data-status="rejected">رد</button>`
                      : ''
                  }
                </div>
              </td>
            </tr>
          `;
        })
        .join('');

      pagEl.innerHTML = renderPaginationHtml({ count: data.count, page: data.page, pageSize: data.page_size });
      const byId = new Map(items.map((c) => [String(c.id), c]));

      tbody.querySelectorAll('.js-edit-club').forEach((btn) => {
        btn.addEventListener('click', () => openDetailEditModal(btn.dataset.id));
      });
      tbody.querySelectorAll('.js-status-club').forEach((btn) => {
        btn.addEventListener('click', () => {
          const club = byId.get(String(btn.dataset.id));
          if (club) handleStatusChange(club, btn.dataset.status);
        });
      });
      pagEl.querySelectorAll('.js-page-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
          const next = Number(btn.dataset.page);
          if (next >= 1) {
            state.page = next;
            loadTable();
          }
        });
      });
    } catch (error) {
      tbody.innerHTML = `<tr><td colspan="8"><div class="state-box" style="border:none;background:transparent;"><h3>خطا در دریافت فهرست باشگاه‌ها</h3><p>${escapeHtml(error?.message || '')}</p><button type="button" class="btn btn-primary" id="clubs-retry-btn">تلاش مجدد</button></div></td></tr>`;
      pagEl.innerHTML = '';
      document.getElementById('clubs-retry-btn')?.addEventListener('click', loadTable);
    }
  };

  const applyAndReload = () => {
    state.page = 1;
    loadTable();
  };

  document.getElementById('club-f-q')?.addEventListener(
    'input',
    debounce((e) => {
      state.q = e.target.value.trim();
      applyAndReload();
    }, 320)
  );
  document.getElementById('club-f-status')?.addEventListener('change', (e) => { state.status = e.target.value; applyAndReload(); });
  document.getElementById('club-f-sport')?.addEventListener('change', (e) => { state.sport = e.target.value; applyAndReload(); });
  document.getElementById('club-f-hood')?.addEventListener('change', (e) => { state.neighborhood_id = e.target.value; applyAndReload(); });
  document.getElementById('club-f-type')?.addEventListener('change', (e) => { state.club_type_id = e.target.value; applyAndReload(); });
  document.getElementById('club-f-hasprice')?.addEventListener('change', (e) => { state.has_price = e.target.value; applyAndReload(); });
  document.getElementById('club-f-pmin')?.addEventListener('input', debounce((e) => { state.price_min = e.target.value.trim(); applyAndReload(); }, 400));
  document.getElementById('club-f-pmax')?.addEventListener('input', debounce((e) => { state.price_max = e.target.value.trim(); applyAndReload(); }, 400));
  document.getElementById('club-f-sort')?.addEventListener('change', (e) => { state.sort = e.target.value; applyAndReload(); });

  document.getElementById('club-f-reset')?.addEventListener('click', () => {
    state.q = ''; state.status = ''; state.sport = ''; state.neighborhood_id = '';
    state.club_type_id = ''; state.has_price = ''; state.price_min = ''; state.price_max = ''; state.sort = 'newest';
    ['club-f-q', 'club-f-status', 'club-f-sport', 'club-f-hood', 'club-f-type', 'club-f-hasprice', 'club-f-pmin', 'club-f-pmax'].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.value = '';
    });
    const sortEl = document.getElementById('club-f-sort');
    if (sortEl) sortEl.value = 'newest';
    applyAndReload();
  });

  document.getElementById('clubs-refresh-btn')?.addEventListener('click', loadTable);
  document.getElementById('clubs-create-btn')?.addEventListener('click', openCreateModal);

  await loadCatalogs();
  await loadTable();
}
