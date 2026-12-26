import {
  ApiClientError,
  type ApiErrorEnvelope,
  type NormalizedErrorCode,
  type QueryParams,
  type ValidationFieldError,
} from "../types/api";

const RAW_API_BASE = (import.meta.env.VITE_API_BASE_URL || "/api/v1").trim();
export const API_BASE_URL = RAW_API_BASE.endsWith("/")
  ? RAW_API_BASE.slice(0, -1)
  : RAW_API_BASE;

type TokenProvider = () => string | null;

export interface ApiSessionContext {
  readonly epoch: number;
  readonly userId: number | null;
  readonly degraded: boolean;
}

type SessionContextProvider = () => ApiSessionContext;
type UnauthorizedHandler = (error?: ApiClientError, failedEpoch?: number) => void;

export type RefreshHandlerResult =
  | { readonly outcome: "refreshed"; readonly accessToken: string; readonly epoch: number }
  | { readonly outcome: "expired"; readonly error?: ApiClientError }
  | { readonly outcome: "transient_error"; readonly error: ApiClientError }
  | { readonly outcome: "stale" };

type RefreshHandler = (
  failedAccessToken: string,
  requestEpoch: number,
  requestUserId: number | null
) => Promise<RefreshHandlerResult>;

let tokenProvider: TokenProvider = () => null;
let sessionContextProvider: SessionContextProvider = () => ({
  epoch: 0,
  userId: null,
  degraded: false,
});
let unauthorizedHandler: UnauthorizedHandler | null = null;
let refreshHandler: RefreshHandler | null = null;

/** Auth endpoints that must never trigger a 401 refresh-and-retry loop. */
const AUTH_REFRESH_EXCLUDED_PATHS: readonly string[] = [
  "/auth/login",
  "/auth/refresh",
  "/auth/logout",
  "/auth/change-password",
];

const SAFE_REPLAY_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

const FASTAPI_LOCATION_PREFIXES = new Set(["body", "query", "path", "header", "cookie"]);

export function registerTokenProvider(provider: TokenProvider): void {
  tokenProvider = provider;
}

export function registerSessionContextProvider(provider: SessionContextProvider): void {
  sessionContextProvider = provider;
}

export function registerUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  unauthorizedHandler = handler;
}

export function registerRefreshHandler(handler: RefreshHandler | null): void {
  refreshHandler = handler;
}

export interface ApiRequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  /** Verified scalar query parameters or pre-built URLSearchParams. */
  params?: QueryParams;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  /** Set true on public endpoints to skip attaching Bearer header and 401 session hooks. */
  skipAuth?: boolean;
  /** Explicitly disable 401 refresh-and-retry for this call (e.g., auth lifecycle endpoints). */
  disableRefreshRetry?: boolean;
  /** Permit this call while session is in degraded state (e.g., `/auth/me` revalidation). */
  allowWhileDegraded?: boolean;
  /** Explicit captured Bearer token override (used by capture-before-clear logout revocation). */
  authTokenOverride?: string | null;
}

/**
 * Serialize verified scalar query parameters (or clone existing URLSearchParams).
 * Omits `undefined`, `null`, and empty string values so FastAPI receives clean optional params.
 */
export function buildQueryString(params?: QueryParams): string {
  if (!params) return "";

  if (params instanceof URLSearchParams) {
    return params.toString();
  }

  const searchParams = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null) continue;
    if (typeof value === "string") {
      const trimmed = value.trim();
      if (trimmed.length === 0) continue;
      searchParams.append(key, trimmed);
      continue;
    }
    if (typeof value === "number") {
      if (!Number.isFinite(value)) continue;
      searchParams.append(key, String(value));
      continue;
    }
    if (typeof value === "boolean") {
      searchParams.append(key, value ? "true" : "false");
    }
  }
  return searchParams.toString();
}

export function appendQueryParams(path: string, params?: QueryParams): string {
  const queryString = buildQueryString(params);
  if (!queryString) return path;
  const separator = path.includes("?") ? "&" : "?";
  return `${path}${separator}${queryString}`;
}

function isRefreshExcludedPath(normalizedPath: string): boolean {
  const pathWithoutQuery = normalizedPath.split("?", 1)[0];
  return AUTH_REFRESH_EXCLUDED_PATHS.some(
    (excluded) => pathWithoutQuery === excluded || pathWithoutQuery.startsWith(`${excluded}/`)
  );
}

function mapStatusToCode(status: number): NormalizedErrorCode {
  if (status === 400) return "BAD_REQUEST";
  if (status === 401) return "UNAUTHORIZED";
  if (status === 403) return "FORBIDDEN";
  if (status === 404) return "NOT_FOUND";
  if (status === 409) return "CONFLICT";
  if (status === 413) return "PAYLOAD_TOO_LARGE";
  if (status === 422) return "VALIDATION_ERROR";
  if (status === 423) return "ACCOUNT_LOCKED";
  if (status === 429) return "RATE_LIMITED";
  if (status === 503) return "SERVICE_UNAVAILABLE";
  if (status >= 500) return "SERVER_ERROR";
  return "HTTP_ERROR";
}

function parseValidationFieldErrors(envelope: ApiErrorEnvelope | null): ValidationFieldError[] {
  if (!envelope) return [];
  const rawList = Array.isArray(envelope.details)
    ? envelope.details
    : Array.isArray(envelope.detail)
      ? envelope.detail
      : null;

  if (!rawList) return [];

  const parsed: ValidationFieldError[] = [];
  for (const item of rawList) {
    if (!item || typeof item !== "object" || Array.isArray(item)) continue;
    const record = item as Record<string, unknown>;
    const rawMsg = typeof record.msg === "string" ? record.msg.trim() : "";
    if (!rawMsg) continue;

    const rawLoc = Array.isArray(record.loc)
      ? record.loc.filter(
          (segment): segment is string | number =>
            typeof segment === "string" || typeof segment === "number"
        )
      : [];

    const cleanedLoc =
      rawLoc.length > 1 &&
      typeof rawLoc[0] === "string" &&
      FASTAPI_LOCATION_PREFIXES.has(rawLoc[0].toLowerCase())
        ? rawLoc.slice(1)
        : rawLoc;

    const field = cleanedLoc.length > 0 ? cleanedLoc.map(String).join(".") : "_form";
    const type = typeof record.type === "string" ? record.type : undefined;

    parsed.push({
      field,
      loc: rawLoc,
      message: rawMsg,
      type,
    });
  }
  return parsed;
}

function extractSafeErrorMessage(
  envelope: ApiErrorEnvelope | null,
  status: number,
  fieldErrors: ReadonlyArray<ValidationFieldError>
): string {
  // Never expose raw 5xx server/proxy detail strings, SQL, or stack traces into UI.
  if (status === 503) {
    return "Dịch vụ tạm thời chưa sẵn sàng. Vui lòng thử lại sau ít phút.";
  }
  if (status >= 500) {
    return "Hệ thống tạm thời gặp sự cố. Vui lòng thử lại sau.";
  }
  // Safe guidance for HTTP 423 without leaking internal failed-attempt counters.
  if (status === 423) {
    return "Tài khoản hiện đang tạm khóa hoặc chưa đủ điều kiện truy cập. Vui lòng thử lại sau hoặc liên hệ quản trị viên.";
  }
  if (envelope) {
    if (typeof envelope.message === "string" && envelope.message.trim().length > 0) {
      return envelope.message.trim();
    }
    if (typeof envelope.detail === "string" && envelope.detail.trim().length > 0) {
      return envelope.detail.trim();
    }
  }
  if (status === 422 && fieldErrors.length > 0) {
    return fieldErrors[0].message;
  }
  if (status === 400) return "Yêu cầu không hợp lệ. Vui lòng kiểm tra lại dữ liệu gửi lên.";
  if (status === 401) return "Yêu cầu đăng nhập để thực hiện thao tác này.";
  if (status === 403) return "Bạn không có quyền truy cập tài nguyên này.";
  if (status === 404) return "Không tìm thấy tài nguyên được yêu cầu.";
  if (status === 409) return "Yêu cầu xung đột với trạng thái dữ liệu hiện tại.";
  if (status === 413) return "Tệp hoặc dữ liệu tải lên vượt quá dung lượng cho phép.";
  if (status === 422) return "Dữ liệu đầu vào không hợp lệ.";
  if (status === 429) return "Bạn thao tác quá nhanh. Vui lòng thử lại sau ít phút.";
  return `Yêu cầu thất bại (HTTP ${status}).`;
}

function isJsonContentType(contentType: string | null): boolean {
  if (!contentType) return false;
  const normalized = contentType.toLowerCase();
  return normalized.includes("application/json") || normalized.includes("+json");
}

function hasHeaderCaseInsensitive(headers: Record<string, string>, name: string): boolean {
  const lower = name.toLowerCase();
  return Object.keys(headers).some((key) => key.toLowerCase() === lower);
}

function deleteHeaderCaseInsensitive(headers: Record<string, string>, name: string): void {
  const lower = name.toLowerCase();
  for (const key of Object.keys(headers)) {
    if (key.toLowerCase() === lower) {
      delete headers[key];
    }
  }
}

function prepareRequestInit(
  options: ApiRequestOptions,
  bearerToken: string | null
): RequestInit {
  const headers: Record<string, string> = {
    Accept: "application/json",
    ...(options.headers ?? {}),
  };

  let bodyPayload: BodyInit | undefined;
  const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;

  if (isFormData) {
    // Allow browser/runtime to compute exact multipart/form-data boundary automatically.
    deleteHeaderCaseInsensitive(headers, "Content-Type");
    bodyPayload = options.body as FormData;
  } else if (options.body !== undefined) {
    if (!hasHeaderCaseInsensitive(headers, "Content-Type")) {
      headers["Content-Type"] = "application/json";
    }
    bodyPayload =
      typeof options.body === "string" ? options.body : JSON.stringify(options.body);
  }

  if (bearerToken) {
    headers["Authorization"] = `Bearer ${bearerToken}`;
  } else {
    deleteHeaderCaseInsensitive(headers, "Authorization");
  }

  return {
    method: options.method ?? "GET",
    headers,
    body: bodyPayload,
    signal: options.signal,
  };
}

function buildApiErrorFromResponse(
  status: number,
  rawText: string,
  contentType: string | null,
  headerRequestId: string | null
): ApiClientError {
  let envelope: ApiErrorEnvelope | null = null;
  if (rawText && isJsonContentType(contentType)) {
    try {
      const parsed: unknown = JSON.parse(rawText);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        envelope = parsed as ApiErrorEnvelope;
      }
    } catch {
      envelope = null;
    }
  }

  const fieldErrors = status === 422 ? parseValidationFieldErrors(envelope) : [];
  const code =
    status === 423
      ? "ACCOUNT_LOCKED"
      : status >= 500
        ? mapStatusToCode(status)
        : envelope && typeof envelope.code === "string" && envelope.code.trim().length > 0
          ? envelope.code.trim()
          : mapStatusToCode(status);

  const requestId =
    headerRequestId ??
    (envelope && typeof envelope.request_id === "string" ? envelope.request_id : null);

  return new ApiClientError({
    message: extractSafeErrorMessage(envelope, status, fieldErrors),
    status,
    code,
    requestId,
    fieldErrors,
    isTransient: status >= 500,
  });
}

async function executeFetch(url: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(url, init);
  } catch (err: unknown) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiClientError({
        message: "Yêu cầu đã bị hủy.",
        status: 0,
        code: "ABORTED",
        isAborted: true,
        isTransient: false,
      });
    }
    if (err instanceof DOMException && err.name === "TimeoutError") {
      throw new ApiClientError({
        message: "Yêu cầu quá thời gian chờ phản hồi từ máy chủ.",
        status: 0,
        code: "TIMEOUT",
        isNetworkError: true,
        isTransient: true,
      });
    }
    throw new ApiClientError({
      message: "Không thể kết nối tới máy chủ API. Kiểm tra trạng thái dịch vụ hoặc kết nối mạng.",
      status: 0,
      code: "NETWORK_ERROR",
      isNetworkError: true,
      isTransient: true,
    });
  }
}

/**
 * Centralized typed HTTP client using native Fetch and relative `/api/v1/...` paths.
 *
 * Security & Reliability Guarantees:
 * - Never logs tokens, passwords, or private configuration.
 * - Supports JSON and multipart `FormData` (without forcing manual boundary headers).
 * - Coordinates single-flight 401 token refresh with at-most-once request retry.
 * - Never refreshes or retries on HTTP 403 or excluded authentication endpoints.
 * - Sanitizes 5xx errors and extracts normalized 422 validation field errors.
 */
export async function apiRequest<T>(
  path: string,
  options: ApiRequestOptions = {}
): Promise<T> {
  return executeApiRequest<T>(path, options, false);
}

function hasSessionContextChanged(expected: ApiSessionContext | null): boolean {
  if (!expected) return false;
  const current = sessionContextProvider();
  return current.epoch !== expected.epoch || current.userId !== expected.userId;
}

function createSupersededEpochError(): ApiClientError {
  return new ApiClientError({
    message: "Phiên làm việc đã thay đổi trong lúc yêu cầu đang xử lý.",
    status: 0,
    code: "ABORTED",
    isAborted: true,
    isTransient: false,
  });
}

async function executeApiRequest<T>(
  path: string,
  options: ApiRequestOptions,
  hasRetriedAfterRefresh: boolean,
  boundSession?: ApiSessionContext | null
): Promise<T> {
  const normalizedBasePath = path.startsWith("/") ? path : `/${path}`;
  const pathWithQuery = appendQueryParams(normalizedBasePath, options.params);
  const url = `${API_BASE_URL}${pathWithQuery}`;

  const method = (options.method ?? "GET").toUpperCase();
  const isSafeReplayMethod = SAFE_REPLAY_METHODS.has(method);
  const isAuthenticatedRequest = !options.skipAuth;

  const requestSession: ApiSessionContext | null = isAuthenticatedRequest
    ? (boundSession ?? sessionContextProvider())
    : null;

  if (isAuthenticatedRequest && requestSession) {
    if (hasSessionContextChanged(requestSession)) {
      throw createSupersededEpochError();
    }
    if (requestSession.degraded && !options.allowWhileDegraded) {
      throw new ApiClientError({
        message:
          "Phiên đăng nhập đang ở trạng thái tạm gián đoạn (degraded). Vui lòng xác minh lại phiên trước khi tiếp tục thao tác được bảo vệ.",
        status: 503,
        code: "SERVICE_UNAVAILABLE",
        isTransient: true,
      });
    }
  }

  const tokenUsed =
    options.authTokenOverride !== undefined
      ? options.authTokenOverride
      : options.skipAuth
        ? null
        : tokenProvider();
  const init = prepareRequestInit(options, tokenUsed);
  let response: Response;
  try {
    response = await executeFetch(url, init);
  } catch (fetchErr: unknown) {
    if (isAuthenticatedRequest && hasSessionContextChanged(requestSession)) {
      throw createSupersededEpochError();
    }
    throw fetchErr;
  }

  if (isAuthenticatedRequest && hasSessionContextChanged(requestSession)) {
    throw createSupersededEpochError();
  }

  const headerRequestId = response.headers.get("x-request-id");
  const contentType = response.headers.get("content-type");
  const rawText = await response.text();

  if (isAuthenticatedRequest && hasSessionContextChanged(requestSession)) {
    throw createSupersededEpochError();
  }

  if (!response.ok) {
    const apiError = buildApiErrorFromResponse(
      response.status,
      rawText,
      contentType,
      headerRequestId
    );

    const canAttemptRefresh =
      response.status === 401 &&
      !hasRetriedAfterRefresh &&
      isAuthenticatedRequest &&
      !options.disableRefreshRetry &&
      Boolean(tokenUsed) &&
      !isRefreshExcludedPath(normalizedBasePath) &&
      requestSession !== null;

    if (canAttemptRefresh && tokenUsed && requestSession) {
      // Never auto-replay mutation requests (POST/PUT/PATCH/DELETE).
      // Still coordinate same-epoch refresh so expired vs degraded session state stays accurate,
      // then surface the non-replayed error without duplicating mutations.
      if (!isSafeReplayMethod) {
        if (refreshHandler) {
          const refreshResult = await refreshHandler(
            tokenUsed,
            requestSession.epoch,
            requestSession.userId
          );
          if (refreshResult.outcome === "stale" || hasSessionContextChanged(requestSession)) {
            throw createSupersededEpochError();
          }
          if (refreshResult.outcome === "transient_error") {
            throw refreshResult.error;
          }
          if (refreshResult.outcome === "expired") {
            if (unauthorizedHandler && !hasSessionContextChanged(requestSession)) {
              unauthorizedHandler(refreshResult.error ?? apiError, requestSession.epoch);
            }
            throw refreshResult.error ?? apiError;
          }
          // Refresh succeeded within the same epoch, but mutations are never replayed automatically.
          throw new ApiClientError({
            message:
              "Phiên đăng nhập vừa được làm mới; thao tác ghi không tự động gửi lại để tránh trùng lặp. Vui lòng thực hiện lại nếu cần.",
            status: 401,
            code: "UNAUTHORIZED",
            requestId: apiError.requestId,
            isTransient: false,
          });
        }
        if (unauthorizedHandler && !hasSessionContextChanged(requestSession)) {
          unauthorizedHandler(apiError, requestSession.epoch);
        }
        throw apiError;
      }

      // Safe idempotent request (GET/HEAD/OPTIONS):
      // If another request in the SAME epoch & account already rotated the access token, replay once.
      const latestToken = tokenProvider();
      if (latestToken && latestToken !== tokenUsed && !hasSessionContextChanged(requestSession)) {
        return executeApiRequest<T>(path, options, true, requestSession);
      }

      if (refreshHandler) {
        const refreshResult = await refreshHandler(
          tokenUsed,
          requestSession.epoch,
          requestSession.userId
        );
        if (refreshResult.outcome === "stale" || hasSessionContextChanged(requestSession)) {
          throw createSupersededEpochError();
        }
        if (refreshResult.outcome === "refreshed") {
          if (
            refreshResult.epoch !== requestSession.epoch ||
            hasSessionContextChanged(requestSession)
          ) {
            throw createSupersededEpochError();
          }
          return executeApiRequest<T>(path, options, true, requestSession);
        }
        if (refreshResult.outcome === "transient_error") {
          throw refreshResult.error;
        }
        if (unauthorizedHandler && !hasSessionContextChanged(requestSession)) {
          unauthorizedHandler(refreshResult.error ?? apiError, requestSession.epoch);
        }
        throw refreshResult.error ?? apiError;
      }

      if (unauthorizedHandler && !hasSessionContextChanged(requestSession)) {
        unauthorizedHandler(apiError, requestSession.epoch);
      }
    } else if (
      response.status === 401 &&
      hasRetriedAfterRefresh &&
      isAuthenticatedRequest &&
      !options.disableRefreshRetry &&
      !isRefreshExcludedPath(normalizedBasePath) &&
      unauthorizedHandler &&
      !hasSessionContextChanged(requestSession)
    ) {
      unauthorizedHandler(apiError, requestSession?.epoch);
    }

    // HTTP 403 (Forbidden) intentionally never refreshes, degrades, or clears session.
    throw apiError;
  }

  if (response.status === 204 || rawText.trim().length === 0) {
    return undefined as T;
  }

  if (!isJsonContentType(contentType)) {
    throw new ApiClientError({
      message: "Phản hồi từ máy chủ không đúng định dạng JSON hợp lệ.",
      status: response.status,
      code: "INVALID_RESPONSE",
      requestId: headerRequestId,
      isTransient: false,
    });
  }

  try {
    return JSON.parse(rawText) as T;
  } catch {
    throw new ApiClientError({
      message: "Không thể giải mã dữ liệu JSON từ máy chủ.",
      status: response.status,
      code: "INVALID_RESPONSE",
      requestId: headerRequestId,
      isTransient: false,
    });
  }
}
