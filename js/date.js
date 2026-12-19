/**
 * SPORTLINK — Date helpers (Asia/Tehran, Persian calendar).
 */

const PERSIAN_DATE_FORMATTER = (() => {
  try {
    return new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      timeZone: 'Asia/Tehran',
    });
  } catch {
    return null;
  }
})();

export function toJalaliDate(value) {
  if (!value) return '';
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return '';

  if (!PERSIAN_DATE_FORMATTER) {
    return date.toISOString().slice(0, 10);
  }

  try {
    return PERSIAN_DATE_FORMATTER.format(date);
  } catch {
    return date.toISOString().slice(0, 10);
  }
}