const ALLOWED_REACT_PREFIXES = ['/'];

export function getSafeInternalPath(value: string | null | undefined, fallback = '/'): string {
  if (typeof value !== 'string' || !value.trim()) return fallback;
  const trimmed = value.trim();
  if (trimmed.startsWith('//') || trimmed.includes('\\')) return fallback;

  const origin = globalThis.location?.origin || 'https://sportlink.invalid';
  try {
    const parsed = new URL(trimmed, origin);
    if (
      parsed.origin !== origin ||
      (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') ||
      !ALLOWED_REACT_PREFIXES.some((prefix) => parsed.pathname.startsWith(prefix))
    ) {
      return fallback;
    }
    return `${parsed.pathname}${parsed.search}${parsed.hash}`;
  } catch {
    return fallback;
  }
}
