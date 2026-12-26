/**
 * Authoritative Authentication & RBAC Types — Verified against:
 * - `backend/app/schemas/iam.py` (CurrentUserResponse, AuthLoginResponse, AuthRefreshResponse,
 *   LogoutRequest/Response, ChangePasswordRequest/Response, AuthMeResponse)
 * - `backend/scripts/seed_canonical_catalogs.py` (4 official roles, 27 canonical permission codes)
 */

export const CANONICAL_ROLES = [
  "ADMIN",
  "SALES_MANAGER",
  "SALES_STAFF",
  "MARKETING_ANALYST",
] as const;

export type UserRole = (typeof CANONICAL_ROLES)[number];

/**
 * All 27 canonical permission codes seeded in PostgreSQL (`permissions` table).
 * Frontend strictly consumes permissions granted by the backend response and fails closed
 * on missing or unrecognized permission codes.
 */
export const CANONICAL_PERMISSIONS = [
  "iam:user:manage",
  "iam:employee:manage",
  "iam:employee:read",
  "iam:role:read",
  "audit:log:read_all",
  "audit:log:read_crm",
  "privacy:contact:anonymize",
  "crm:account:read_all",
  "crm:account:read_owned",
  "crm:account:read_shared_masked",
  "crm:account:write",
  "crm:account:assign",
  "crm:lead:read_all",
  "crm:lead:read_owned",
  "crm:lead:write_owned",
  "crm:lead:write_all",
  "crm:lead:assign",
  "crm:pipeline:transition_standard",
  "crm:pipeline:transition_fast_track",
  "crm:pipeline:reopen_terminal",
  "crm:activity:manage_owned",
  "crm:activity:manage_all",
  "crm:admin:emergency_override",
  "analytics:campaign:read",
  "analytics:dataset:import",
  "analytics:funnel:read_anonymous",
  "ml:model:execute",
] as const;

export type PermissionCode = (typeof CANONICAL_PERMISSIONS)[number];

export type InternalModuleKey =
  | "dashboard"
  | "crm"
  | "analytics"
  | "ml"
  | "decision-support"
  | "admin";

/**
 * Unvalidated backend `CurrentUserResponse` JSON shape before normalization.
 */
export interface RawAuthUser {
  id: unknown;
  email: unknown;
  full_name: unknown;
  phone?: unknown;
  role_code: unknown;
  role_name?: unknown;
  is_active: unknown;
  employee_id?: unknown;
  employee_code?: unknown;
  permissions?: unknown;
  last_login_at?: unknown;
}

/**
 * Normalized, immutable frontend representation of backend `CurrentUserResponse`.
 */
export interface AuthUser {
  readonly id: number;
  readonly email: string;
  readonly full_name: string;
  readonly phone: string | null;
  readonly role_code: UserRole;
  readonly role_name: string;
  readonly is_active: boolean;
  readonly employee_id: number | null;
  readonly employee_code: string | null;
  readonly permissions: readonly PermissionCode[];
  readonly last_login_at: string | null;
}

export type AuthStatus =
  | "checking"
  | "unauthenticated"
  | "authenticating"
  | "authenticated"
  | "refreshing"
  | "session_expired"
  | "error";

export interface LoginCredentials {
  email: string;
  password: string;
}

/** Verified against `AuthLoginResponse` (`backend/app/schemas/iam.py:68-75`). */
export interface RawLoginResponse {
  success?: boolean;
  access_token: string;
  token_type: string;
  expires_at: string;
  refresh_token: string;
  refresh_expires_at: string;
  user: RawAuthUser;
}

export interface LoginResponse {
  success: boolean;
  access_token: string;
  token_type: "bearer";
  expires_at: string;
  refresh_token: string;
  refresh_expires_at: string;
  user: AuthUser;
}

/** Verified against `RefreshTokenRequest` (`backend/app/schemas/iam.py:41-46`). */
export interface RefreshRequest {
  refresh_token: string;
}

/** Verified against `AuthRefreshResponse` (`backend/app/schemas/iam.py:78-85`). */
export interface RawRefreshResponse {
  success?: boolean;
  access_token: string;
  token_type: string;
  expires_at: string;
  refresh_token: string;
  refresh_expires_at: string;
  user: RawAuthUser;
}

export interface RefreshResponse {
  success: boolean;
  access_token: string;
  token_type: "bearer";
  expires_at: string;
  refresh_token: string;
  refresh_expires_at: string;
  user: AuthUser;
}

/** Verified against `LogoutRequest` (`backend/app/schemas/iam.py:49-55`). */
export interface LogoutRequest {
  refresh_token?: string;
  revoke_all_sessions?: boolean;
}

/** Verified against `LogoutResponse` (`backend/app/schemas/iam.py:88-91`). */
export interface LogoutResponse {
  success: boolean;
  message: string;
  sessions_revoked: number;
}

/**
 * Explicit frontend logout outcome separating local in-memory cleanup
 * from confirmed server-side token/session revocation.
 */
export interface LogoutOutcome {
  readonly localCleared: true;
  readonly serverRevoked: boolean;
  readonly sessionsRevoked: number;
  readonly message: string;
}

/** Verified against `ChangePasswordRequest` (`backend/app/schemas/iam.py:58-65`). */
export interface ChangePasswordRequest {
  current_password: string;
  new_password: string;
  confirm_new_password?: string;
}

/** Verified against `ChangePasswordResponse` (`backend/app/schemas/iam.py:94-99`). */
export interface ChangePasswordResponse {
  success: boolean;
  message: string;
  sessions_revoked: number;
  relogin_required: boolean;
  changed_at: string;
}

/** Verified against `AuthMeResponse` (`backend/app/schemas/iam.py:102-104`). */
export interface AuthMeResponse {
  success: boolean;
  data: RawAuthUser;
}

export interface ModuleAccessRule {
  /** User must satisfy at least one permission in `anyOf` (when provided). */
  readonly anyOf?: readonly PermissionCode[];
  /** User must satisfy every permission in `allOf` (when provided). */
  readonly allOf?: readonly PermissionCode[];
  /** Human-readable explanation of backend permission basis for diagnostics/placeholders. */
  readonly summary: string;
}
