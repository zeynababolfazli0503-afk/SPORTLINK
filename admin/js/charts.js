/**
 * SPORTLINK Super Admin — Lightweight Inline SVG Charts
 * Pure vanilla SVG with zero external dependencies and honest empty states.
 */

import { escapeHtml, formatNumberFa } from './utils.js';

export function emptyChartHtml(message = 'داده‌ای برای نمایش در این بازه زمانی ثبت نشده است.') {
  return `<div class="state-box" style="width:100%;padding:28px 16px;border-style:dashed;background:transparent;">
    <p style="margin:0;font-size:12.5px;">${escapeHtml(message)}</p>
  </div>`;
}

export function renderLineChart(points, { valueKey = 'count', labelKey = 'date', color = '#C6A66B' } = {}) {
  const clean = Array.isArray(points) ? points : [];
  if (clean.length === 0) return emptyChartHtml();

  const width = 520;
  const height = 200;
  const padL = 42;
  const padR = 16;
  const padT = 18;
  const padB = 34;
  const innerW = width - padL - padR;
  const innerH = height - padT - padB;

  const vals = clean.map((p) => Number(p[valueKey] || 0));
  const maxVal = Math.max(1, ...vals);
  const stepX = clean.length > 1 ? innerW / (clean.length - 1) : innerW / 2;

  const coords = clean.map((p, i) => {
    const x = padL + (clean.length > 1 ? i * stepX : innerW / 2);
    const y = padT + innerH - (Number(p[valueKey] || 0) / maxVal) * innerH;
    return { x, y, val: Number(p[valueKey] || 0), label: String(p[labelKey] || '') };
  });

  const linePath = coords.map((c, i) => `${i === 0 ? 'M' : 'L'}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(' ');
  const areaPath =
    coords.length > 1
      ? `${linePath} L${coords[coords.length - 1].x.toFixed(1)},${(padT + innerH).toFixed(1)} L${coords[0].x.toFixed(1)},${(padT + innerH).toFixed(1)} Z`
      : '';

  const gridLines = [0, 0.5, 1]
    .map((ratio) => {
      const y = padT + innerH - ratio * innerH;
      const label = Math.round(maxVal * ratio);
      return `
        <line x1="${padL}" y1="${y.toFixed(1)}" x2="${width - padR}" y2="${y.toFixed(1)}" stroke="rgba(226,232,240,0.08)" stroke-width="1" />
        <text x="${padL - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="#64748B" font-size="10.5">${escapeHtml(formatNumberFa(label))}</text>
      `;
    })
    .join('');

  const xLabels = coords
    .filter((_, idx) => clean.length <= 6 || idx === 0 || idx === coords.length - 1 || idx === Math.floor(coords.length / 2))
    .map(
      (c) => `<text x="${c.x.toFixed(1)}" y="${height - 10}" text-anchor="middle" fill="#64748B" font-size="10">${escapeHtml(c.label.slice(5) || c.label)}</text>`
    )
    .join('');

  const dots = coords
    .map(
      (c) => `<circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="3.5" fill="${color}" stroke="#111C32" stroke-width="1.5"><title>${escapeHtml(c.label)}: ${escapeHtml(formatNumberFa(c.val))}</title></circle>`
    )
    .join('');

  return `
    <svg viewBox="0 0 ${width} ${height}" class="chart-svg" role="img" aria-label="نمودار روند">
      ${gridLines}
      ${areaPath ? `<path d="${areaPath}" fill="${color}" fill-opacity="0.12" />` : ''}
      ${coords.length > 1 ? `<path d="${linePath}" fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />` : ''}
      ${dots}
      ${xLabels}
    </svg>
  `;
}

export function renderBarChart(items, { valueKey = 'count', labelKey = 'label', color = '#C6A66B' } = {}) {
  const clean = Array.isArray(items) ? items : [];
  if (clean.length === 0) return emptyChartHtml();
  const maxVal = Math.max(1, ...clean.map((i) => Number(i[valueKey] || 0)));

  return `<div class="bar-chart">
    ${clean
      .map((item) => {
        const val = Number(item[valueKey] || 0);
        const pct = Math.max(val > 0 ? 4 : 0, Math.round((val / maxVal) * 100));
        return `
          <div class="bar-row">
            <span class="bar-label" title="${escapeHtml(item[labelKey])}">${escapeHtml(item[labelKey])}</span>
            <div class="bar-track"><div class="bar-fill" style="width:${pct}%;background:${color};"></div></div>
            <span class="bar-val">${escapeHtml(formatNumberFa(val))}</span>
          </div>
        `;
      })
      .join('')}
  </div>`;
}

export function renderDonutChart(segments) {
  const clean = (Array.isArray(segments) ? segments : []).filter((s) => Number(s.count || 0) >= 0);
  const total = clean.reduce((acc, s) => acc + Number(s.count || 0), 0);
  if (total === 0) return emptyChartHtml('هنوز باشگاهی برای نمایش توزیع وضعیت ثبت نشده است.');

  const colorMap = {
    published: '#4ADE80',
    pending: '#FBBF24',
    rejected: '#F87171',
    archived: '#64748B',
  };

  const size = 156;
  const r = 56;
  const cx = size / 2;
  const cy = size / 2;
  const circ = 2 * Math.PI * r;
  let offset = 0;

  const arcs = clean
    .map((seg) => {
      const val = Number(seg.count || 0);
      if (val === 0) return '';
      const len = (val / total) * circ;
      const strokeColor = seg.color || colorMap[seg.key] || '#C6A66B';
      const el = `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${strokeColor}" stroke-width="18" stroke-dasharray="${len.toFixed(2)} ${circ.toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 ${cx} ${cy})"><title>${escapeHtml(seg.label)}: ${escapeHtml(formatNumberFa(val))}</title></circle>`;
      offset += len;
      return el;
    })
    .join('');

  const legend = clean
    .map((seg) => {
      const strokeColor = seg.color || colorMap[seg.key] || '#C6A66B';
      return `
        <div class="donut-legend-row">
          <span class="donut-legend-label">
            <span class="donut-swatch" style="background:${strokeColor};"></span>
            <span>${escapeHtml(seg.label)}</span>
          </span>
          <strong class="tabular-nums">${escapeHtml(formatNumberFa(seg.count))}</strong>
        </div>
      `;
    })
    .join('');

  return `
    <div class="donut-layout">
      <svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" role="img" aria-label="توزیع وضعیت باشگاه‌ها">
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="rgba(226,232,240,0.08)" stroke-width="18" />
        ${arcs}
        <text x="${cx}" y="${cy - 4}" text-anchor="middle" fill="#FFFFFF" font-size="22" font-weight="700">${escapeHtml(formatNumberFa(total))}</text>
        <text x="${cx}" y="${cy + 16}" text-anchor="middle" fill="#94A3B8" font-size="11">کل باشگاه‌ها</text>
      </svg>
      <div class="donut-legend">${legend}</div>
    </div>
  `;
}
