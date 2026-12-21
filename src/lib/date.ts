const TEHRAN_TIMEZONE = 'Asia/Tehran';

export function toJalaliDate(value: string | Date | null | undefined): string {
  if (!value) return '';
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  try {
    return new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      timeZone: TEHRAN_TIMEZONE,
    }).format(date);
  } catch {
    return '';
  }
}

export function formatNumberFa(value: number | string): string {
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value ?? '');
  return num.toLocaleString('fa-IR');
}
