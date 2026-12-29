export class ApiError extends Error {
  constructor(message, { status = 0, code = 'api_error', detail = null, cause } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
    if (cause !== undefined) this.cause = cause;
  }
}

const RETRYABLE_STATUS = new Set([408, 425, 429, 500, 502, 503, 504]);

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function readBody(response) {
  const text = await response.text().catch(() => '');
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

export async function apiRequest(path, {
  method = 'GET',
  headers = {},
  body,
  credentials = 'include',
  timeout = 10000,
  retries = 0,
  retryDelayMs = 250,
  signal,
} = {}) {
  const finalHeaders = { ...headers };

  const isFormData = typeof FormData !== 'undefined' && body instanceof FormData;

  if (body !== undefined && !isFormData && !finalHeaders['Content-Type'] && !finalHeaders['content-type']) {
    finalHeaders['Content-Type'] = 'application/json';
  }

  const serializedBody =
    body === undefined ? undefined : isFormData ? body : JSON.stringify(body);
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
    const handleAbort = () => controller.abort(signal.reason);

    if (signal) signal.addEventListener('abort', handleAbort, { once: true });

    try {
      const response = await fetch(path, {
        method,
        headers: finalHeaders,
        body: serializedBody,
        credentials,
        signal: controller.signal,
      });

      if (!response.ok) {
        const payload = await readBody(response);
        const error = new ApiError(
          payload?.detail || payload?.message || `درخواست ناموفق بود (کد ${response.status}).`,
          {
            status: response.status,
            code: payload?.code || `http_${response.status}`,
            detail: payload,
          }
        );

        if (RETRYABLE_STATUS.has(response.status) && attempt < retries) {
          attempt += 1;
          await sleep(retryDelayMs * attempt);
          continue;
        }

        throw error;
      }

      const contentType = response.headers.get('content-type') || '';
      if (!contentType.includes('application/json')) {
        const payload = await readBody(response);
        throw new ApiError('پاسخ سرور غیر JSON بود.', {
          status: response.status,
          code: 'invalid_response',
          detail: payload,
        });
      }

      try {
        return await response.json();
      } catch (error) {
        throw new ApiError('پاسخ سرور قابل تفسیر نبود.', {
          status: response.status,
          code: 'invalid_response',
          cause: error,
        });
      }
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

export function apiGet(path, options = {}) {
  return apiRequest(path, { ...options, method: 'GET' });
}