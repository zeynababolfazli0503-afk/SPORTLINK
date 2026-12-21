import { ApiError, type ApiMetaResult, type ApiRequestOptions } from '../types/api';

export const DEV_STUB_HEADER = 'X-Sportlink-Dev-Stub';
const RETRYABLE_STATUS = new Set([408, 425, 429, 500, 502, 503, 504]);
const CSRF_COOKIE_NAME = 'sportlink_csrftoken';
const CSRF_ENDPOINT = '/api/auth/csrf/';

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function isDevStubResponse(response: Response): boolean {
  return response.headers.get(DEV_STUB_HEADER) === '1';
}

async function readBody(response: Response): Promise<unknown> {
  const text = await response.text().catch(() => '');
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

export function getCsrfCookie(): string | null {
  if (typeof document === 'undefined') return null;
  const match = document.cookie.match(new RegExp(`(?:^|; )${CSRF_COOKIE_NAME}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

export async function ensureCsrfToken(): Promise<{ token: string | null; isDevStub: boolean }> {
  const existing = getCsrfCookie();
  if (existing) {
    return { token: existing, isDevStub: false };
  }
  try {
    const res = await fetch(CSRF_ENDPOINT, {
      credentials: 'include',
      headers: { 'X-Requested-With': 'XMLHttpRequest' },
    });
    const isDevStub = isDevStubResponse(res);
    if (!res.ok) {
      return { token: null, isDevStub };
    }
    return { token: getCsrfCookie(), isDevStub };
  } catch {
    return { token: null, isDevStub: false };
  }
}

export async function apiRequestWithMeta<T>(
  path: string,
  options: ApiRequestOptions = {}
): Promise<ApiMetaResult<T>> {
  const {
    method = 'GET',
    headers = {},
    body,
    credentials = 'include',
    timeout = 10000,
    retries = 0,
    retryDelayMs = 250,
    signal,
    includeCsrf = method !== 'GET',
  } = options;

  const finalHeaders: Record<string, string> = {
    'X-Requested-With': 'XMLHttpRequest',
    ...headers,
  };

  if (includeCsrf && !finalHeaders['X-CSRFToken'] && !finalHeaders['x-csrftoken']) {
    const csrf = await ensureCsrfToken();
    if (!csrf.token) {
      throw new ApiError('امکان تأیید امنیتی درخواست وجود ندارد. لطفاً صفحه را بازنشانی کنید.', {
        status: 0,
        code: 'csrf_unavailable',
        isDevStub: csrf.isDevStub,
      });
    }
    finalHeaders['X-CSRFToken'] = csrf.token;
  }

  if (body !== undefined && !finalHeaders['Content-Type'] && !finalHeaders['content-type']) {
    finalHeaders['Content-Type'] = 'application/json';
  }

  const serializedBody = body === undefined ? undefined : JSON.stringify(body);
  let attempt = 0;

  while (true) {
    if (signal?.aborted) {
      throw new ApiError('درخواست لغو شد.', { status: 0, code: 'aborted', cause: signal.reason });
    }

    const controller = new AbortController();
    let timedOut = false;
    const timeoutId = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeout);
    const handleAbort = () => controller.abort(signal?.reason);
    if (signal) signal.addEventListener('abort', handleAbort, { once: true });

    try {
      const response = await fetch(path, {
        method,
        headers: finalHeaders,
        body: serializedBody,
        credentials,
        signal: controller.signal,
      });
      const isDevStub = isDevStubResponse(response);

      if (!response.ok) {
        const payload = (await readBody(response)) as { detail?: string; message?: string; code?: string } | null;
        const error = new ApiError(
          payload?.detail || payload?.message || `درخواست ناموفق بود (کد ${response.status}).`,
          {
            status: response.status,
            code: payload?.code || `http_${response.status}`,
            detail: payload,
            isDevStub,
          }
        );

        if (!isDevStub && RETRYABLE_STATUS.has(response.status) && attempt < retries) {
          attempt += 1;
          await sleep(retryDelayMs * attempt);
          continue;
        }
        throw error;
      }

      const contentType = response.headers.get('content-type') || '';
      if (!contentType.includes('application/json')) {
        const payload = await readBody(response);
        throw new ApiError('پاسخ سرور در قالب JSON نبود.', {
          status: response.status,
          code: 'invalid_response',
          detail: payload,
          isDevStub,
        });
      }

      const data = (await response.json()) as T;
      return { data, isDevStub, status: response.status };
    } catch (error) {
      if (error instanceof ApiError) throw error;
      if (signal?.aborted) {
        throw new ApiError('درخواست لغو شد.', { status: 0, code: 'aborted', cause: error });
      }
      if (timedOut) {
        throw new ApiError('درخواست از زمان انتظار خارج شد.', { status: 0, code: 'timeout', cause: error });
      }
      if (attempt < retries) {
        attempt += 1;
        await sleep(retryDelayMs * attempt);
        continue;
      }
      throw new ApiError('اتصال با سرور برقرار نشد.', { status: 0, code: 'network_error', cause: error });
    } finally {
      clearTimeout(timeoutId);
      if (signal) signal.removeEventListener('abort', handleAbort);
    }
  }
}

export async function apiRequest<T>(path: string, options: ApiRequestOptions = {}): Promise<T> {
  const result = await apiRequestWithMeta<T>(path, options);
  return result.data;
}
