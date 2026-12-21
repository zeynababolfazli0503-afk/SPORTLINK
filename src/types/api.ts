export interface ApiErrorOptions {
  status?: number;
  code?: string;
  detail?: unknown;
  isDevStub?: boolean;
  cause?: unknown;
}

export class ApiError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly detail: unknown;
  public readonly isDevStub: boolean;

  constructor(message: string, options: ApiErrorOptions = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = options.status ?? 0;
    this.code = options.code ?? 'api_error';
    this.detail = options.detail ?? null;
    this.isDevStub = Boolean(options.isDevStub);
    if (options.cause !== undefined) {
      (this as Error & { cause?: unknown }).cause = options.cause;
    }
  }
}

export interface ApiRequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  headers?: Record<string, string>;
  body?: unknown;
  credentials?: RequestCredentials;
  timeout?: number;
  retries?: number;
  retryDelayMs?: number;
  signal?: AbortSignal;
  includeCsrf?: boolean;
}

export interface ApiMetaResult<T> {
  data: T;
  isDevStub: boolean;
  status: number;
}
