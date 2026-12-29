import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

export type ToastVariant = "info" | "success" | "warning" | "error";

export interface ToastInput {
  readonly variant?: ToastVariant;
  readonly title?: string;
  readonly message: string;
  readonly durationMs?: number;
}

interface ToastRecord extends ToastInput {
  readonly id: string;
  readonly variant: ToastVariant;
}

export interface ToastContextValue {
  pushToast: (toast: ToastInput) => string;
  dismissToast: (id: string) => void;
  clearToasts: () => void;
}

const ToastContext = createContext<ToastContextValue | undefined>(undefined);

const DEFAULT_DURATION_MS = 5000;

export const ToastProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [toasts, setToasts] = useState<ToastRecord[]>([]);
  const timersRef = useRef<Map<string, number>>(new Map());
  const counterRef = useRef(0);

  const dismissToast = useCallback((id: string) => {
    const timer = timersRef.current.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      timersRef.current.delete(id);
    }
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const clearToasts = useCallback(() => {
    for (const timer of timersRef.current.values()) {
      window.clearTimeout(timer);
    }
    timersRef.current.clear();
    setToasts([]);
  }, []);

  const pushToast = useCallback(
    (input: ToastInput): string => {
      counterRef.current += 1;
      const id = `mip-toast-${counterRef.current}`;
      const record: ToastRecord = {
        id,
        variant: input.variant ?? "info",
        title: input.title,
        message: input.message,
        durationMs: input.durationMs,
      };
      setToasts((prev) => [...prev.slice(-3), record]);

      const duration = input.durationMs ?? DEFAULT_DURATION_MS;
      if (duration > 0 && typeof window !== "undefined") {
        const timerId = window.setTimeout(() => {
          dismissToast(id);
        }, duration);
        timersRef.current.set(id, timerId);
      }

      return id;
    },
    [dismissToast]
  );

  useEffect(() => clearToasts, [clearToasts]);

  const value = useMemo<ToastContextValue>(
    () => ({ pushToast, dismissToast, clearToasts }),
    [pushToast, dismissToast, clearToasts]
  );

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div
        className="mip-ui-toast-region mip-ui-portal-root"
        aria-label="Thông báo hệ thống"
        aria-live="polite"
        aria-atomic="false"
      >
        {toasts.map((toast) => {
          const isAlert = toast.variant === "error" || toast.variant === "warning";
          return (
            <div
              key={toast.id}
              className={`mip-ui-toast mip-ui-toast-${toast.variant}`}
              role={isAlert ? "alert" : "status"}
            >
              <div>
                {toast.title && <div className="mip-ui-toast-title">{toast.title}</div>}
                <div>{toast.message}</div>
              </div>
              <button
                type="button"
                className="mip-ui-dialog-close"
                aria-label="Đóng thông báo"
                onClick={() => dismissToast(toast.id)}
              >
                <svg width="15" height="15" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                  <path d="M5 5l10 10M15 5L5 15" strokeLinecap="round" />
                </svg>
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
};

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    throw new Error("useToast must be used within ToastProvider");
  }
  return ctx;
}

