import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react';

export interface ModalOptions {
  title: string;
  content: ReactNode;
  footer?: ReactNode;
  size?: 'md' | 'lg';
  closeOnEscape?: boolean;
  onClose?: () => void;
}

export interface ConfirmOptions {
  title: string;
  message: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
  closeOnEscape?: boolean;
}

interface ModalContextValue {
  openModal: (options: ModalOptions) => void;
  closeModal: () => void;
  confirmDialog: (options: ConfirmOptions) => Promise<boolean>;
}

const ModalContext = createContext<ModalContextValue | null>(null);

export function ModalProvider({ children }: { children: ReactNode }) {
  const [modal, setModal] = useState<ModalOptions | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const confirmResolverRef = useRef<((value: boolean) => void) | null>(null);

  const closeModal = useCallback(() => {
    setModal((current) => {
      if (current?.onClose) current.onClose();
      return null;
    });
    if (confirmResolverRef.current) {
      const resolve = confirmResolverRef.current;
      confirmResolverRef.current = null;
      resolve(false);
    }
    window.requestAnimationFrame(() => {
      previousFocusRef.current?.focus();
    });
  }, []);

  const openModal = useCallback((options: ModalOptions) => {
    previousFocusRef.current = document.activeElement as HTMLElement | null;
    setModal(options);
  }, []);

  const confirmDialog = useCallback(
    (options: ConfirmOptions) => {
      return new Promise<boolean>((resolve) => {
        if (confirmResolverRef.current) {
          confirmResolverRef.current(false);
        }
        confirmResolverRef.current = resolve;

        const finish = (value: boolean) => {
          if (confirmResolverRef.current === resolve) {
            confirmResolverRef.current = null;
            resolve(value);
          }
          setModal(null);
          window.requestAnimationFrame(() => {
            previousFocusRef.current?.focus();
          });
        };

        previousFocusRef.current = document.activeElement as HTMLElement | null;
        setModal({
          title: options.title,
          content: <p style={{ margin: 0, color: 'var(--gray-light)' }}>{options.message}</p>,
          footer: (
            <>
              <button type="button" className="btn btn-ghost" onClick={() => finish(false)}>
                {options.cancelLabel ?? 'انصراف'}
              </button>
              <button
                type="button"
                className={`btn ${options.danger ? 'btn-danger' : 'btn-primary'}`}
                onClick={() => finish(true)}
              >
                {options.confirmLabel ?? 'تأیید'}
              </button>
            </>
          ),
          closeOnEscape: options.closeOnEscape ?? false,
        });
      });
    },
    []
  );

  useEffect(() => {
    if (!modal) return;
    const dialog = dialogRef.current;
    const firstFocusable = dialog?.querySelector<HTMLElement>(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
    );
    firstFocusable?.focus();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && (modal.closeOnEscape ?? true)) {
        event.preventDefault();
        closeModal();
        return;
      }
      if (event.key !== 'Tab' || !dialog) return;
      const focusables = dialog.querySelectorAll<HTMLElement>(
        'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
      );
      if (focusables.length === 0) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [modal, closeModal]);

  return (
    <ModalContext.Provider value={{ openModal, closeModal, confirmDialog }}>
      {children}
      {modal ? (
        <div
          className="modal-backdrop"
          onClick={(event) => {
            if (event.target === event.currentTarget && (modal.closeOnEscape ?? true)) {
              closeModal();
            }
          }}
        >
          <div
            ref={dialogRef}
            className={`modal-dialog ${modal.size === 'lg' ? 'modal-lg' : ''}`}
            role="dialog"
            aria-modal="true"
            aria-labelledby="modal-title-heading"
          >
            <div className="modal-header">
              <h2 id="modal-title-heading">{modal.title}</h2>
              <button
                type="button"
                className="btn-icon modal-close-x"
                aria-label="بستن پنجره"
                onClick={closeModal}
              >
                ✕
              </button>
            </div>
            <div className="modal-body">{modal.content}</div>
            {modal.footer ? <div className="modal-actions">{modal.footer}</div> : null}
          </div>
        </div>
      ) : null}
    </ModalContext.Provider>
  );
}

export function useModal(): ModalContextValue {
  const ctx = useContext(ModalContext);
  if (!ctx) {
    throw new Error('useModal must be used within a ModalProvider');
  }
  return ctx;
}
