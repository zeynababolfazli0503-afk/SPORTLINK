import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react';

export type ToastType = 'info' | 'success' | 'warning' | 'error';

export interface ToastOptions {
  type?: ToastType;
  message: string;
  duration?: number;
  persistent?: boolean;
  actionLabel?: string;
  onAction?: () => void;
}

interface ToastItem extends ToastOptions {
  id: number;
  type: ToastType;
}

interface ToastContextValue {
  showToast: (options: ToastOptions) => void;
  dismissToast: (id: number) => void;
}

const MAX_TOASTS = 3;
const DEFAULT_DURATIONS: Record<ToastType, number> = {
  info: 2600,
  success: 4000,
  warning: 4200,
  error: 5000,
};
const TYPE_PREFIX: Record<ToastType, string> = {
  success: 'موفق:',
  error: 'خطا:',
  warning: 'هشدار:',
  info: 'اطلاع:',
};

const ToastContext = createContext<ToastContextValue | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const nextIdRef = useRef(1);
  const timersRef = useRef<Map<number, number>>(new Map());

  const dismissToast = useCallback((id: number) => {
    const timerId = timersRef.current.get(id);
    if (timerId !== undefined) {
      window.clearTimeout(timerId);
      timersRef.current.delete(id);
    }
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const showToast = useCallback(
    (options: ToastOptions) => {
      const id = nextIdRef.current++;
      const type = options.type ?? 'info';
      const item: ToastItem = { ...options, id, type };

      setToasts((prev) => {
        const next = [...prev, item];
        if (next.length > MAX_TOASTS) {
          const removed = next.splice(0, next.length - MAX_TOASTS);
          removed.forEach((r) => {
            const t = timersRef.current.get(r.id);
            if (t !== undefined) {
              window.clearTimeout(t);
              timersRef.current.delete(r.id);
            }
          });
        }
        return next;
      });

      if (!options.persistent) {
        const duration = options.duration ?? DEFAULT_DURATIONS[type];
        const timerId = window.setTimeout(() => dismissToast(id), duration);
        timersRef.current.set(id, timerId);
      }
    },
    [dismissToast]
  );

  useEffect(() => {
    const timers = timersRef.current;
    return () => {
      timers.forEach((timerId) => window.clearTimeout(timerId));
      timers.clear();
    };
  }, []);

  return (
    <ToastContext.Provider value={{ showToast, dismissToast }}>
      {children}
      <div className="toast-region" role="status" aria-live="polite">
        {toasts.map((toast) => (
          <div key={toast.id} className={`toast is-${toast.type}`}>
            <div>
              <strong>{TYPE_PREFIX[toast.type]}</strong> <span>{toast.message}</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexShrink: 0 }}>
              {toast.actionLabel && toast.onAction ? (
                <button
                  type="button"
                  className="btn btn-sm btn-secondary toast-action-btn"
                  onClick={() => {
                    toast.onAction?.();
                    dismissToast(toast.id);
                  }}
                >
                  {toast.actionLabel}
                </button>
              ) : null}
              <button
                type="button"
                className="btn-icon toast-close-btn"
                aria-label="بستن اعلان"
                onClick={() => dismissToast(toast.id)}
              >
                ✕
              </button>
            </div>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    throw new Error('useToast must be used within a ToastProvider');
  }
  return ctx;
}
