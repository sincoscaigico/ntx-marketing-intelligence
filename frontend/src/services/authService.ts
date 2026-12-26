import { ApiClientError } from "../types/api";
import type {
  AuthMeResponse,
  AuthUser,
  ChangePasswordRequest,
  ChangePasswordResponse,
  LoginCredentials,
  LoginResponse,
  LogoutOutcome,
  LogoutRequest,
  LogoutResponse,
  RawLoginResponse,
  RawRefreshResponse,
  RefreshResponse,
} from "../types/auth";
import {
  apiRequest,
  registerRefreshHandler,
  registerSessionContextProvider,
  registerTokenProvider,
  type RefreshHandlerResult,
} from "./apiClient";
import { normalizeAuthUser } from "./permissions";

export {
  canAccessInternalModule,
  CAPABILITY_PERMISSIONS,
  evaluateModuleAccessRule,
  getModuleRequiredPermissions,
  hasAllPermissions,
  hasAnyPermission,
  hasPermission,
  isCanonicalRole,
  isKnownPermissionCode,
  MODULE_ACCESS_RULES,
  normalizeAuthUser,
} from "./permissions";

/**
 * Strictly in-memory session token store.
 * - Access token, refresh token, monotonic `sessionEpoch`, bound `userId`, and `degraded` flag
 *   live ONLY in JS module memory.
 * - NEVER written to localStorage, sessionStorage, IndexedDB, or JS cookies.
 * - Browser reload (F5) intentionally starts unauthenticated.
 */
interface InMemorySessionStore {
  epoch: number;
  userId: number | null;
  degraded: boolean;
  refreshTokenAmbiguous: boolean;
  accessToken: string | null;
  refreshToken: string | null;
  accessExpiresAt: string | null;
  refreshExpiresAt: string | null;
}

const sessionStore: InMemorySessionStore = {
  epoch: 0,
  userId: null,
  degraded: false,
  refreshTokenAmbiguous: false,
  accessToken: null,
  refreshToken: null,
  accessExpiresAt: null,
  refreshExpiresAt: null,
};

/**
 * Tracks refresh tokens whose rotation outcome was ambiguous (timeout, network error,
 * abort, 5xx, malformed response, or raced with logout/epoch change). Marked tokens must
 * NEVER be resubmitted through any path (`/auth/me` 401 recovery, concurrent 401 recovery,
 * or logout fallback).
 */
const unusableRefreshTokens = new Set<string>();

/**
 * Tracks refresh tokens currently in flight by token value, independent of `sessionEpoch`
 * resets or local session clearing. Prevents logout 401 fallback or any concurrent caller
 * from issuing a duplicate `/auth/refresh` for a token whose rotation is already pending.
 */
const inFlightRefreshTokens = new Set<string>();

interface InFlightRefreshRecord {
  readonly epoch: number;
  readonly userId: number | null;
  readonly promise: Promise<RefreshHandlerResult>;
}

let inFlightRefresh: InFlightRefreshRecord | null = null;

export interface SessionLifecycleListeners {
  onRefreshStart?: (epoch: number) => void;
  onSessionRefreshed?: (user: AuthUser, epoch: number) => void;
  onTransientRefreshError?: (error: ApiClientError, epoch: number) => void;
}

let lifecycleListeners: SessionLifecycleListeners = {};

export function registerSessionLifecycleListeners(
  listeners: SessionLifecycleListeners
): () => void {
  lifecycleListeners = listeners;
  return () => {
    lifecycleListeners = {};
  };
}

export function getSessionEpoch(): number {
  return sessionStore.epoch;
}

export function getSessionUserId(): number | null {
  return sessionStore.userId;
}

export function isSessionDegraded(): boolean {
  return sessionStore.degraded;
}

export function isRefreshTokenUnusable(token?: string | null): boolean {
  if (typeof token === "string" && token.length > 0) {
    return unusableRefreshTokens.has(token);
  }
  return (
    sessionStore.refreshTokenAmbiguous ||
    Boolean(sessionStore.refreshToken && unusableRefreshTokens.has(sessionStore.refreshToken))
  );
}

export function setSessionDegraded(degraded: boolean): void {
  sessionStore.degraded = degraded;
}

export function advanceSessionEpoch(nextUserId: number | null = null): number {
  sessionStore.epoch += 1;
  sessionStore.userId = nextUserId;
  sessionStore.degraded = false;
  sessionStore.refreshTokenAmbiguous = false;
  inFlightRefresh = null;
  return sessionStore.epoch;
}

export function getInMemoryAccessToken(): string | null {
  return sessionStore.accessToken;
}

export function getInMemoryRefreshToken(): string | null {
  return sessionStore.refreshToken;
}

export function getInMemorySessionMetadata(): Readonly<{
  epoch: number;
  userId: number | null;
  degraded: boolean;
  refreshTokenAmbiguous: boolean;
  hasAccessToken: boolean;
  hasRefreshToken: boolean;
  accessExpiresAt: string | null;
  refreshExpiresAt: string | null;
}> {
  return {
    epoch: sessionStore.epoch,
    userId: sessionStore.userId,
    degraded: sessionStore.degraded,
    refreshTokenAmbiguous: sessionStore.refreshTokenAmbiguous,
    hasAccessToken: Boolean(sessionStore.accessToken),
    hasRefreshToken: Boolean(sessionStore.refreshToken),
    accessExpiresAt: sessionStore.accessExpiresAt,
    refreshExpiresAt: sessionStore.refreshExpiresAt,
  };
}

export function setInMemoryAccessToken(token: string | null): void {
  sessionStore.accessToken = token;
}

export function setInMemorySessionTokens(tokens: {
  accessToken: string;
  refreshToken?: string | null;
  accessExpiresAt?: string | null;
  refreshExpiresAt?: string | null;
  userId?: number | null;
  expectedEpoch?: number;
}): boolean {
  if (tokens.expectedEpoch !== undefined && tokens.expectedEpoch !== sessionStore.epoch) {
    return false;
  }
  const nextRefresh = tokens.refreshToken ?? null;
  sessionStore.accessToken = tokens.accessToken;
  sessionStore.refreshToken = nextRefresh;
  sessionStore.accessExpiresAt = tokens.accessExpiresAt ?? null;
  sessionStore.refreshExpiresAt = tokens.refreshExpiresAt ?? null;
  if (tokens.userId !== undefined) {
    sessionStore.userId = tokens.userId;
  }
  sessionStore.degraded = false;
  sessionStore.refreshTokenAmbiguous = Boolean(nextRefresh && unusableRefreshTokens.has(nextRefresh));
  return true;
}

export function clearInMemoryAccessToken(): void {
  clearInMemorySessionTokens();
}

export function clearInMemorySessionTokens(options?: {
  readonly advanceEpoch?: boolean;
  readonly expectedEpoch?: number;
}): number {
  if (options?.expectedEpoch !== undefined && options.expectedEpoch !== sessionStore.epoch) {
    return sessionStore.epoch;
  }
  sessionStore.accessToken = null;
  sessionStore.refreshToken = null;
  sessionStore.accessExpiresAt = null;
  sessionStore.refreshExpiresAt = null;
  sessionStore.userId = null;
  sessionStore.degraded = false;
  sessionStore.refreshTokenAmbiguous = false;
  inFlightRefresh = null;
  if (options?.advanceEpoch !== false) {
    sessionStore.epoch += 1;
  }
  return sessionStore.epoch;
}

function validateAndNormalizeTokenPairResponse(
  raw: RawLoginResponse | RawRefreshResponse
): LoginResponse | RefreshResponse {
  if (
    !raw ||
    typeof raw !== "object" ||
    typeof raw.access_token !== "string" ||
    raw.access_token.trim().length === 0 ||
    typeof raw.refresh_token !== "string" ||
    raw.refresh_token.trim().length === 0
  ) {
    throw new ApiClientError({
      message: "Phản hồi xác thực từ máy chủ không đầy đủ thông tin phiên làm việc.",
      status: 500,
      code: "INVALID_RESPONSE",
      isTransient: false,
    });
  }

  const normalizedUser = normalizeAuthUser(raw.user);
  if (!normalizedUser) {
    throw new ApiClientError({
      message: "Hồ sơ người dùng hoặc vai trò trả về từ máy chủ không hợp lệ.",
      status: 403,
      code: "INVALID_AUTH_PROFILE",
      isTransient: false,
    });
  }

  return {
    success: raw.success !== false,
    access_token: raw.access_token,
    token_type: "bearer",
    expires_at: typeof raw.expires_at === "string" ? raw.expires_at : "",
    refresh_token: raw.refresh_token,
    refresh_expires_at: typeof raw.refresh_expires_at === "string" ? raw.refresh_expires_at : "",
    user: normalizedUser,
  };
}

function createAmbiguousRefreshUnusableError(): ApiClientError {
  return new ApiClientError({
    message:
      "Refresh token không thể tái sử dụng sau lỗi làm mới không xác định (timeout/mạng/máy chủ). Vui lòng đăng nhập lại hoặc xác minh phiên độc lập.",
    status: 503,
    code: "AMBIGUOUS_REFRESH_UNUSABLE",
    isTransient: true,
  });
}

function isConfirmedRefreshExpiryError(err: ApiClientError): boolean {
  return err.status === 401 || err.status === 403 || err.code === "INVALID_AUTH_PROFILE";
}

function validateLogoutResponse(raw: unknown): LogoutResponse | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return null;
  }
  const proto = Object.getPrototypeOf(raw);
  if (proto !== Object.prototype && proto !== null) {
    return null;
  }
  const record = raw as Record<string, unknown>;
  if (record.success !== true) {
    return null;
  }
  if (typeof record.message !== "string") {
    return null;
  }
  if (
    typeof record.sessions_revoked !== "number" ||
    !Number.isInteger(record.sessions_revoked) ||
    record.sessions_revoked < 0
  ) {
    return null;
  }
  return {
    success: true,
    sessions_revoked: record.sessions_revoked,
    message: record.message,
  };
}

/**
 * Epoch-bound single-flight refresh coordinator registered with `apiClient.ts`.
 * Guarantees:
 * - At most one `/auth/refresh` call in flight concurrently within the SAME `sessionEpoch`.
 * - Marks the affected refresh token unusable after any ambiguous outcome (timeout, network,
 *   abort, 5xx, or malformed response) so it is NEVER resubmitted through any path.
 * - Ignores stale completions/errors if `sessionEpoch` or `userId` changed mid-flight.
 * - Rejects cross-account refresh identity mismatches fail-closed.
 */
export async function coordinateSessionRefresh(
  failedAccessToken: string,
  requestEpoch: number = sessionStore.epoch,
  requestUserId: number | null = sessionStore.userId,
  options?: { readonly silent?: boolean }
): Promise<RefreshHandlerResult> {
  const silent = Boolean(options?.silent);

  if (requestEpoch !== sessionStore.epoch || requestUserId !== sessionStore.userId) {
    return { outcome: "stale" };
  }

  // Another request in the SAME epoch & account already rotated the token -> reuse directly.
  if (sessionStore.accessToken && sessionStore.accessToken !== failedAccessToken) {
    return {
      outcome: "refreshed",
      accessToken: sessionStore.accessToken,
      epoch: requestEpoch,
    };
  }

  // Preserve single-flight refresh strictly within the same epoch & account.
  if (
    inFlightRefresh &&
    inFlightRefresh.epoch === requestEpoch &&
    inFlightRefresh.userId === requestUserId
  ) {
    return inFlightRefresh.promise;
  }

  const currentRefreshToken = sessionStore.refreshToken;
  if (!currentRefreshToken) {
    clearInMemorySessionTokens({ expectedEpoch: requestEpoch });
    return {
      outcome: "expired",
      error: new ApiClientError({
        message: "Phiên làm việc đã hết hạn. Vui lòng đăng nhập lại.",
        status: 401,
        code: "SESSION_EXPIRED",
        isTransient: false,
      }),
    };
  }

  // Never resubmit a refresh token already marked unusable or currently rotating in flight.
  if (
    sessionStore.refreshTokenAmbiguous ||
    unusableRefreshTokens.has(currentRefreshToken) ||
    inFlightRefreshTokens.has(currentRefreshToken)
  ) {
    unusableRefreshTokens.add(currentRefreshToken);
    sessionStore.refreshTokenAmbiguous = true;
    sessionStore.degraded = true;
    const ambiguousErr = createAmbiguousRefreshUnusableError();
    if (!silent) {
      lifecycleListeners.onTransientRefreshError?.(ambiguousErr, requestEpoch);
    }
    return {
      outcome: "transient_error",
      error: ambiguousErr,
    };
  }

  if (!silent) {
    lifecycleListeners.onRefreshStart?.(requestEpoch);
  }

  const refreshPromise = (async (): Promise<RefreshHandlerResult> => {
    try {
      const rotated = await authService.refresh(currentRefreshToken);

      // Ignore stale completion if sessionEpoch or account changed during refresh.
      if (sessionStore.epoch !== requestEpoch || sessionStore.userId !== requestUserId) {
        unusableRefreshTokens.add(currentRefreshToken);
        return { outcome: "stale" };
      }

      // Prevent cross-account token substitution within an existing session epoch.
      if (requestUserId !== null && rotated.user.id !== requestUserId) {
        clearInMemorySessionTokens({ expectedEpoch: requestEpoch });
        return {
          outcome: "expired",
          error: new ApiClientError({
            message: "Danh tính phiên làm mới không khớp với tài khoản hiện tại. Vui lòng đăng nhập lại.",
            status: 401,
            code: "SESSION_IDENTITY_MISMATCH",
            isTransient: false,
          }),
        };
      }

      setInMemorySessionTokens({
        accessToken: rotated.access_token,
        refreshToken: rotated.refresh_token,
        accessExpiresAt: rotated.expires_at,
        refreshExpiresAt: rotated.refresh_expires_at,
        userId: rotated.user.id,
        expectedEpoch: requestEpoch,
      });

      if (!silent) {
        lifecycleListeners.onSessionRefreshed?.(rotated.user, requestEpoch);
      }

      return {
        outcome: "refreshed",
        accessToken: rotated.access_token,
        epoch: requestEpoch,
      };
    } catch (err: unknown) {
      const apiError =
        err instanceof ApiClientError
          ? err
          : new ApiClientError({
              message: "Không thể làm mới phiên làm việc do lỗi kết nối.",
              status: 0,
              code: "NETWORK_ERROR",
              isNetworkError: true,
              isTransient: true,
            });

      const isConfirmedExpired = isConfirmedRefreshExpiryError(apiError);

      // Mark affected refresh token permanently unusable on any ambiguous outcome,
      // even if the session epoch changed while the request was in flight.
      if (!isConfirmedExpired) {
        unusableRefreshTokens.add(currentRefreshToken);
      }

      // Ignore stale errors from superseded epochs for UI state transitions.
      if (sessionStore.epoch !== requestEpoch || sessionStore.userId !== requestUserId) {
        return { outcome: "stale" };
      }

      // Treat transient network/5xx/aborted/ambiguous refresh failures as degraded (never auto-replay).
      if (!isConfirmedExpired) {
        sessionStore.refreshTokenAmbiguous = true;
        sessionStore.degraded = true;
        if (!silent) {
          lifecycleListeners.onTransientRefreshError?.(apiError, requestEpoch);
        }
        return {
          outcome: "transient_error",
          error: apiError,
        };
      }

      clearInMemorySessionTokens({ expectedEpoch: requestEpoch });
      return {
        outcome: "expired",
        error: apiError,
      };
    } finally {
      if (inFlightRefresh?.epoch === requestEpoch) {
        inFlightRefresh = null;
      }
    }
  })();

  inFlightRefresh = {
    epoch: requestEpoch,
    userId: requestUserId,
    promise: refreshPromise,
  };

  return refreshPromise;
}

// Register token provider, session context provider & epoch-bound refresh handler on apiClient.
registerTokenProvider(() => sessionStore.accessToken);
registerSessionContextProvider(() => ({
  epoch: sessionStore.epoch,
  userId: sessionStore.userId,
  degraded: sessionStore.degraded,
}));
registerRefreshHandler((failedToken, reqEpoch, reqUserId) =>
  coordinateSessionRefresh(failedToken, reqEpoch, reqUserId)
);

export interface AuthServiceContract {
  login: (credentials: LoginCredentials, signal?: AbortSignal) => Promise<LoginResponse>;
  refresh: (refreshToken: string, signal?: AbortSignal) => Promise<RefreshResponse>;
  logout: (options?: { revokeAllSessions?: boolean; signal?: AbortSignal }) => Promise<LogoutOutcome>;
  me: (signal?: AbortSignal) => Promise<AuthUser>;
  changePassword: (
    payload: ChangePasswordRequest,
    signal?: AbortSignal
  ) => Promise<ChangePasswordResponse>;
}

export const authService: AuthServiceContract = {
  async login(credentials, signal) {
    const raw = await apiRequest<RawLoginResponse>("/auth/login", {
      method: "POST",
      body: {
        email: credentials.email,
        password: credentials.password,
      },
      signal,
      skipAuth: true,
      disableRefreshRetry: true,
    });
    return validateAndNormalizeTokenPairResponse(raw);
  },

  async refresh(refreshToken, signal) {
    if (unusableRefreshTokens.has(refreshToken) || inFlightRefreshTokens.has(refreshToken)) {
      unusableRefreshTokens.add(refreshToken);
      throw createAmbiguousRefreshUnusableError();
    }
    inFlightRefreshTokens.add(refreshToken);
    try {
      const raw = await apiRequest<RawRefreshResponse>("/auth/refresh", {
        method: "POST",
        body: { refresh_token: refreshToken },
        signal,
        skipAuth: true,
        disableRefreshRetry: true,
      });
      return validateAndNormalizeTokenPairResponse(raw);
    } catch (err: unknown) {
      const apiErr = err instanceof ApiClientError ? err : null;
      if (!apiErr || !isConfirmedRefreshExpiryError(apiErr)) {
        unusableRefreshTokens.add(refreshToken);
      }
      throw err;
    } finally {
      inFlightRefreshTokens.delete(refreshToken);
    }
  },

  async logout(options) {
    // Capture logout credentials and refresh-token usability BEFORE clearing local session state
    // and advancing sessionEpoch.
    const capturedAccess = sessionStore.accessToken;
    const capturedRefresh = sessionStore.refreshToken;
    const isCapturedRefreshInFlight = Boolean(
      capturedRefresh && inFlightRefreshTokens.has(capturedRefresh)
    );
    const capturedRefreshUnusableAtStart = Boolean(
      capturedRefresh &&
        (sessionStore.refreshTokenAmbiguous ||
          unusableRefreshTokens.has(capturedRefresh) ||
          isCapturedRefreshInFlight)
    );
    if (capturedRefresh && isCapturedRefreshInFlight) {
      // Rotation is already pending for this token; mark it permanently unusable so logout
      // or any subsequent path can never issue a duplicate `/auth/refresh`.
      unusableRefreshTokens.add(capturedRefresh);
    }
    const isCapturedRefreshBlocked = (): boolean =>
      Boolean(
        capturedRefreshUnusableAtStart ||
          (capturedRefresh &&
            (unusableRefreshTokens.has(capturedRefresh) ||
              inFlightRefreshTokens.has(capturedRefresh)))
      );
    clearInMemorySessionTokens({ advanceEpoch: true });

    if (!capturedAccess && !capturedRefresh) {
      return {
        localCleared: true,
        serverRevoked: false,
        sessionsRevoked: 0,
        message: "Phiên cục bộ đã được xóa. Không có phiên máy chủ đang hoạt động để thu hồi.",
      };
    }

    const executeCapturedServerLogout = async (
      accessToken: string,
      refreshToken: string | null
    ): Promise<LogoutResponse | null> => {
      const body: LogoutRequest = {};
      if (refreshToken) {
        body.refresh_token = refreshToken;
      }
      if (options?.revokeAllSessions) {
        body.revoke_all_sessions = true;
      }
      const raw = await apiRequest<LogoutResponse>("/auth/logout", {
        method: "POST",
        body,
        signal: options?.signal,
        skipAuth: true,
        authTokenOverride: accessToken,
        disableRefreshRetry: true,
        allowWhileDegraded: true,
      });
      return validateLogoutResponse(raw);
    };

    const formatValidatedOutcome = (response: LogoutResponse | null): LogoutOutcome => {
      if (!response) {
        return {
          localCleared: true,
          serverRevoked: false,
          sessionsRevoked: 0,
          message:
            "Đã xóa phiên đăng nhập cục bộ ngay lập tức, nhưng phản hồi thu hồi phiên từ máy chủ không hợp lệ hoặc thiếu xác nhận.",
        };
      }
      return {
        localCleared: true,
        serverRevoked: true,
        sessionsRevoked: response.sessions_revoked,
        message: response.message,
      };
    };

    try {
      if (capturedAccess) {
        try {
          const validated = await executeCapturedServerLogout(
            capturedAccess,
            isCapturedRefreshBlocked() ? null : capturedRefresh
          );
          return formatValidatedOutcome(validated);
        } catch (firstErr: unknown) {
          const isExpiredAccess =
            firstErr instanceof ApiClientError && firstErr.status === 401;
          if (capturedRefresh && inFlightRefreshTokens.has(capturedRefresh)) {
            unusableRefreshTokens.add(capturedRefresh);
          }
          if (!isExpiredAccess || !capturedRefresh || isCapturedRefreshBlocked()) {
            throw firstErr;
          }
        }
      }

      // Expired/missing captured access token with a still-usable captured refresh token:
      // Never reuse a refresh token that is in flight or marked unusable after an ambiguous/raced rotation.
      if (capturedRefresh && !isCapturedRefreshBlocked()) {
        const rotated = await authService.refresh(capturedRefresh, options?.signal);
        const validatedRotated = await executeCapturedServerLogout(
          rotated.access_token,
          rotated.refresh_token
        );
        return formatValidatedOutcome(validatedRotated);
      }

      return {
        localCleared: true,
        serverRevoked: false,
        sessionsRevoked: 0,
        message:
          "Đã xóa phiên đăng nhập cục bộ ngay lập tức, nhưng không thể xác nhận thu hồi phiên phía máy chủ (refresh token không thể tái sử dụng hoặc đã hết hạn).",
      };
    } catch {
      // Local logout already succeeded synchronously; explicitly report unconfirmed server revocation.
      return {
        localCleared: true,
        serverRevoked: false,
        sessionsRevoked: 0,
        message:
          "Đã xóa phiên đăng nhập cục bộ ngay lập tức, nhưng không thể xác nhận thu hồi phiên phía máy chủ (máy chủ không phản hồi hoặc phiên đã hết hạn).",
      };
    }
  },

  async me(signal) {
    const response = await apiRequest<AuthMeResponse>("/auth/me", {
      method: "GET",
      signal,
      allowWhileDegraded: true,
    });
    if (!response || typeof response !== "object" || response.success !== true) {
      throw new ApiClientError({
        message: "Phản hồi xác minh phiên (/auth/me) từ máy chủ không hợp lệ.",
        status: 502,
        code: "INVALID_RESPONSE",
        isTransient: true,
      });
    }
    const normalized = normalizeAuthUser(response.data);
    if (!normalized) {
      throw new ApiClientError({
        message: "Không thể xác thực hồ sơ người dùng và danh sách quyền từ máy chủ.",
        status: 403,
        code: "INVALID_AUTH_PROFILE",
        isTransient: false,
      });
    }
    return normalized;
  },

  async changePassword(payload, signal) {
    return apiRequest<ChangePasswordResponse>("/auth/change-password", {
      method: "POST",
      body: payload,
      signal,
      disableRefreshRetry: true,
    });
  },
};
