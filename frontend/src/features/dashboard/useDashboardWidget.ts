import { useCallback, useEffect, useRef, useState } from "react";
import { ApiClientError } from "../../types/api";

export type WidgetFetchStatus =
  | "disabled"
  | "loading"
  | "ready"
  | "forbidden"
  | "unavailable"
  | "error";

export interface DashboardWidgetState<T> {
  readonly status: WidgetFetchStatus;
  readonly data: T | null;
  readonly errorMessage: string | null;
  readonly errorCode: string | null;
  readonly requestId: string | null;
  readonly retry: () => void;
}

/**
 * Independent async data loader for Dashboard widgets.
 * - Strictly respects `enabled` (permission gate): never fires unauthorized API requests.
 * - Cancels in-flight requests cleanly via `AbortController` on unmount or dependency change.
 * - Isolates `403` (forbidden), `503` (unavailable), and general errors per widget so one failure
 *   never breaks or blanks sibling widgets.
 */
export function useDashboardWidget<T>(
  enabled: boolean,
  fetcher: (signal: AbortSignal) => Promise<T>,
  deps: readonly unknown[] = []
): DashboardWidgetState<T> {
  const [status, setStatus] = useState<WidgetFetchStatus>(enabled ? "loading" : "disabled");
  const [data, setData] = useState<T | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [requestId, setRequestId] = useState<string | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;

  const retry = useCallback(() => {
    if (!enabled) return;
    setReloadNonce((prev) => prev + 1);
  }, [enabled]);

  useEffect(() => {
    if (!enabled) {
      setStatus("disabled");
      setData(null);
      setErrorMessage(null);
      setErrorCode(null);
      setRequestId(null);
      return;
    }

    const controller = new AbortController();
    let active = true;

    setStatus("loading");
    setErrorMessage(null);
    setErrorCode(null);
    setRequestId(null);

    fetcherRef
      .current(controller.signal)
      .then((result) => {
        if (!active || controller.signal.aborted) return;
        setData(result);
        setStatus("ready");
      })
      .catch((err: unknown) => {
        if (!active || controller.signal.aborted) return;
        if (err instanceof ApiClientError && err.isAborted) return;

        setData(null);

        if (err instanceof ApiClientError) {
          setErrorMessage(err.message);
          setErrorCode(err.code);
          setRequestId(err.requestId);
          if (err.status === 403) {
            setStatus("forbidden");
          } else if (err.status === 503) {
            setStatus("unavailable");
          } else {
            setStatus("error");
          }
          return;
        }

        setErrorMessage("Không thể tải dữ liệu cho widget này. Vui lòng thử lại.");
        setErrorCode("UNKNOWN_ERROR");
        setRequestId(null);
        setStatus("error");
      });

    return () => {
      active = false;
      controller.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, reloadNonce, ...deps]);

  return {
    status,
    data,
    errorMessage,
    errorCode,
    requestId,
    retry,
  };
}

