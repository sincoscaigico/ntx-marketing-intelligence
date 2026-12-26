import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { registerUnauthorizedHandler } from "../services/apiClient";
import {
  advanceSessionEpoch,
  authService,
  canAccessInternalModule,
  clearInMemorySessionTokens,
  getInMemoryAccessToken,
  getSessionEpoch,
  getSessionUserId,
  hasAllPermissions,
  hasAnyPermission,
  hasPermission,
  registerSessionLifecycleListeners,
  setInMemorySessionTokens,
  setSessionDegraded,
} from "../services/authService";
import { ApiClientError } from "../types/api";
import type {
  AuthStatus,
  AuthUser,
  InternalModuleKey,
  LoginCredentials,
  LogoutOutcome,
  PermissionCode,
} from "../types/auth";

export type AuthSessionState =
  | "unauthenticated"
  | "authenticating"
  | "authenticated"
  | "refreshing"
  | "degraded"
  | "expired"
  | "forbidden";

export interface AuthContextValue {
  readonly user: AuthUser | null;
  readonly status: AuthStatus;
  /** Explicit Unit 1 session state distinguishing degraded, expired, and forbidden cleanly. */
  readonly sessionState: AuthSessionState;
  readonly sessionEpoch: number;
  readonly isAuthenticated: boolean;
  readonly isDegraded: boolean;
  readonly isLoading: boolean;
  readonly isRefreshing: boolean;
  readonly error: string | null;
  readonly lastLogoutOutcome: LogoutOutcome | null;
  login: (credentials: LoginCredentials) => Promise<AuthUser>;
  logout: (options?: { revokeAllSessions?: boolean }) => Promise<LogoutOutcome>;
  refreshCurrentUser: () => Promise<AuthUser | null>;
  clearError: () => void;
  clearLogoutNotice: () => void;
  canAccessModule: (moduleKey: InternalModuleKey) => boolean;
  hasPermission: (permissionCode: string) => boolean;
  hasAnyPermission: (permissionCodes: readonly PermissionCode[]) => boolean;
  hasAllPermissions: (permissionCodes: readonly PermissionCode[]) => boolean;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

/**
 * + Unit 1 Authentication & Permission-Driven Session Provider.
 * - Keeps access/refresh tokens strictly in JS memory (zero localStorage/sessionStorage/cookies).
 * - Binds a monotonic `sessionEpoch` to login, logout, refresh, and `/auth/me` so stale
 *   success/error/finally callbacks from superseded epochs are ignored.
 * - Explicitly distinguishes `degraded` (transient/ambiguous failure preserving UI state while
 *   blocking protected operations), `expired` (confirmed 401/unauthenticated), and `forbidden` (403).
 * - Evaluates permissions strictly from backend-supplied `user.permissions` (no ADMIN bypass).
 */
export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [status, setStatus] = useState<AuthStatus>("unauthenticated");
  const [sessionState, setSessionState] = useState<AuthSessionState>("unauthenticated");
  const [sessionEpochState, setSessionEpochState] = useState<number>(() => getSessionEpoch());
  const [error, setError] = useState<string | null>(null);
  const [lastLogoutOutcome, setLastLogoutOutcome] = useState<LogoutOutcome | null>(null);

  const activeEpochRef = useRef<number>(getSessionEpoch());
  const logoutEpochRef = useRef<number | null>(null);

  const syncActiveEpoch = useCallback((nextEpoch: number) => {
    activeEpochRef.current = nextEpoch;
    setSessionEpochState(nextEpoch);
  }, []);

  useEffect(() => {
    registerUnauthorizedHandler((_err, failedEpoch) => {
      if (failedEpoch !== undefined && failedEpoch !== activeEpochRef.current) {
        return;
      }
      const nextEpoch = clearInMemorySessionTokens({ advanceEpoch: true });
      syncActiveEpoch(nextEpoch);
      setUser(null);
      setStatus("session_expired");
      setSessionState("expired");
      setError("Phiên làm việc đã hết hạn hoặc bị thu hồi. Vui lòng đăng nhập lại.");
    });

    const unregisterLifecycle = registerSessionLifecycleListeners({
      onRefreshStart: (epoch) => {
        if (epoch !== activeEpochRef.current) return;
        setStatus((prev) => (prev === "authenticated" ? "refreshing" : prev));
        setSessionState((prev) => (prev === "authenticated" ? "refreshing" : prev));
      },
      onSessionRefreshed: (refreshedUser, epoch) => {
        if (epoch !== activeEpochRef.current) return;
        setUser((prevUser) => {
          if (prevUser && prevUser.id !== refreshedUser.id) {
            return prevUser;
          }
          return refreshedUser;
        });
        setStatus("authenticated");
        setSessionState("authenticated");
        setError(null);
      },
      onTransientRefreshError: (apiError, epoch) => {
        if (epoch !== activeEpochRef.current) return;
        // Preserve current user & mounted UI state during transient/ambiguous failure
        // while marking session degraded to block protected operations until revalidation.
        setStatus("error");
        setSessionState("degraded");
        setError(apiError.message);
      },
    });

    return () => {
      registerUnauthorizedHandler(null);
      unregisterLifecycle();
    };
  }, [syncActiveEpoch]);

  const login = useCallback(
    async (credentials: LoginCredentials): Promise<AuthUser> => {
      const loginEpoch = advanceSessionEpoch(null);
      syncActiveEpoch(loginEpoch);
      setError(null);
      setLastLogoutOutcome(null);
      setStatus("authenticating");
      setSessionState("authenticating");

      try {
        const response = await authService.login(credentials);
        if (activeEpochRef.current !== loginEpoch || getSessionEpoch() !== loginEpoch) {
          throw new ApiClientError({
            message: "Yêu cầu đăng nhập đã bị thay thế bởi phiên mới hơn.",
            status: 0,
            code: "ABORTED",
            isAborted: true,
            isTransient: false,
          });
        }

        const stored = setInMemorySessionTokens({
          accessToken: response.access_token,
          refreshToken: response.refresh_token,
          accessExpiresAt: response.expires_at,
          refreshExpiresAt: response.refresh_expires_at,
          userId: response.user.id,
          expectedEpoch: loginEpoch,
        });
        if (!stored) {
          throw new ApiClientError({
            message: "Phiên đăng nhập đã bị thay thế trong lúc hoàn tất.",
            status: 0,
            code: "ABORTED",
            isAborted: true,
            isTransient: false,
          });
        }

        setUser(response.user);
        setStatus("authenticated");
        setSessionState("authenticated");
        return response.user;
      } catch (err: unknown) {
        if (activeEpochRef.current !== loginEpoch) {
          throw err;
        }
        const nextEpoch = clearInMemorySessionTokens({
          advanceEpoch: true,
          expectedEpoch: loginEpoch,
        });
        syncActiveEpoch(nextEpoch);
        setUser(null);
        const isTransient = err instanceof ApiClientError && err.isTransient;
        setStatus(isTransient ? "error" : "unauthenticated");
        setSessionState(isTransient ? "degraded" : "unauthenticated");
        const message =
          err instanceof ApiClientError
            ? err.message
            : "Không thể hoàn tất đăng nhập. Vui lòng thử lại.";
        setError(message);
        throw err;
      }
    },
    [syncActiveEpoch]
  );

  const logout = useCallback(
    async (options?: { revokeAllSessions?: boolean }): Promise<LogoutOutcome> => {
      if (logoutEpochRef.current !== null && logoutEpochRef.current === activeEpochRef.current) {
        return {
          localCleared: true,
          serverRevoked: false,
          sessionsRevoked: 0,
          message: "Yêu cầu đăng xuất đang được xử lý.",
        };
      }

      // `authService.logout()` synchronously captures tokens, clears local session, and
      // advances `sessionEpoch` before performing async backend revocation.
      const logoutPromise = authService.logout(options);
      const postClearEpoch = getSessionEpoch();
      logoutEpochRef.current = postClearEpoch;
      syncActiveEpoch(postClearEpoch);
      setUser(null);
      setStatus("unauthenticated");
      setSessionState("unauthenticated");
      setError(null);

      try {
        const outcome = await logoutPromise;
        if (activeEpochRef.current === postClearEpoch) {
          setLastLogoutOutcome(outcome);
        }
        return outcome;
      } finally {
        if (logoutEpochRef.current === postClearEpoch) {
          logoutEpochRef.current = null;
        }
      }
    },
    [syncActiveEpoch]
  );

  const refreshCurrentUser = useCallback(async (): Promise<AuthUser | null> => {
    const checkEpoch = activeEpochRef.current;
    const expectedUserId = getSessionUserId();

    if (!getInMemoryAccessToken()) {
      if (activeEpochRef.current === checkEpoch) {
        const nextEpoch = clearInMemorySessionTokens({
          advanceEpoch: true,
          expectedEpoch: checkEpoch,
        });
        syncActiveEpoch(nextEpoch);
        setUser(null);
        setStatus("session_expired");
        setSessionState("expired");
        setError("Phiên làm việc đã hết hạn. Vui lòng đăng nhập lại.");
      }
      return null;
    }

    setStatus("checking");
    try {
      const freshUser = await authService.me();
      if (activeEpochRef.current !== checkEpoch || getSessionEpoch() !== checkEpoch) {
        return null;
      }
      if (expectedUserId !== null && freshUser.id !== expectedUserId) {
        const nextEpoch = clearInMemorySessionTokens({
          advanceEpoch: true,
          expectedEpoch: checkEpoch,
        });
        syncActiveEpoch(nextEpoch);
        setUser(null);
        setStatus("session_expired");
        setSessionState("expired");
        setError("Danh tính tài khoản không khớp phiên hiện tại. Vui lòng đăng nhập lại.");
        return null;
      }

      setSessionDegraded(false);
      setUser(freshUser);
      setStatus("authenticated");
      setSessionState("authenticated");
      setError(null);
      return freshUser;
    } catch (err: unknown) {
      if (activeEpochRef.current !== checkEpoch || getSessionEpoch() !== checkEpoch) {
        return null;
      }
      if (err instanceof ApiClientError && err.isAborted) {
        return null;
      }
      if (err instanceof ApiClientError && err.isTransient) {
        setSessionDegraded(true);
        setStatus("error");
        setSessionState("degraded");
        setError(err.message);
        return null;
      }
      if (
        err instanceof ApiClientError &&
        err.status === 403 &&
        err.code !== "INVALID_AUTH_PROFILE"
      ) {
        setStatus("error");
        setSessionState("forbidden");
        setError(err.message);
        return null;
      }
      // Confirmed unauthenticated / invalid profile -> fail closed as expired.
      const nextEpoch = clearInMemorySessionTokens({
        advanceEpoch: true,
        expectedEpoch: checkEpoch,
      });
      syncActiveEpoch(nextEpoch);
      setUser(null);
      setStatus("session_expired");
      setSessionState("expired");
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Không thể xác minh phiên đăng nhập hiện tại. Vui lòng đăng nhập lại."
      );
      return null;
    }
  }, [syncActiveEpoch]);

  const clearError = useCallback(() => {
    setError(null);
  }, []);

  const clearLogoutNotice = useCallback(() => {
    setLastLogoutOutcome(null);
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      status,
      sessionState,
      sessionEpoch: sessionEpochState,
      isAuthenticated:
        (sessionState === "authenticated" || sessionState === "refreshing") && user !== null,
      isDegraded: sessionState === "degraded" && user !== null,
      isLoading: status === "authenticating" || status === "checking",
      isRefreshing: sessionState === "refreshing",
      error,
      lastLogoutOutcome,
      login,
      logout,
      refreshCurrentUser,
      clearError,
      clearLogoutNotice,
      canAccessModule: (moduleKey) => canAccessInternalModule(user, moduleKey),
      hasPermission: (permissionCode) => hasPermission(user, permissionCode),
      hasAnyPermission: (permissionCodes) => hasAnyPermission(user, permissionCodes),
      hasAllPermissions: (permissionCodes) => hasAllPermissions(user, permissionCodes),
    }),
    [
      user,
      status,
      sessionState,
      sessionEpochState,
      error,
      lastLogoutOutcome,
      login,
      logout,
      refreshCurrentUser,
      clearError,
      clearLogoutNotice,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return context;
}
