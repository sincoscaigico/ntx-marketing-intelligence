export interface ApiSuccessEnvelope<T> {
  success: true;
  data: T;
  message?: string;
  request_id?: string;
}

export interface ValidationFieldError {
  /** Dot-joined field path without FastAPI transport prefix ("body", "query", "path"). */
  field: string;
  /** Raw FastAPI location segments (e.g. ["body", "email"]). */
  loc: ReadonlyArray<string | number>;
  /** Safe validation error message returned by backend. */
  message: string;
  /** Optional Pydantic error type string. */
  type?: string;
}

export interface ApiErrorEnvelope {
  success?: false;
  code?: string;
  message?: string;
  detail?: string | Record<string, unknown> | Array<unknown>;
  details?: Array<unknown>;
  request_id?: string;
}

export type QueryParamPrimitive = string | number | boolean;
export type QueryParamValue = QueryParamPrimitive | null | undefined;
/**
 * Verified FastAPI query parameter contract across MIP endpoints:
 * all query parameters are scalar primitives (str, int, bool, ISO date/datetime).
 * Existing URLSearchParams instances are accepted verbatim.
 */
export type QueryParams = URLSearchParams | Record<string, QueryParamValue>;

export type NormalizedErrorCode =
  | "BAD_REQUEST"
  | "UNAUTHORIZED"
  | "FORBIDDEN"
  | "NOT_FOUND"
  | "CONFLICT"
  | "PAYLOAD_TOO_LARGE"
  | "VALIDATION_ERROR"
  | "ACCOUNT_LOCKED"
  | "RATE_LIMITED"
  | "SERVER_ERROR"
  | "SERVICE_UNAVAILABLE"
  | "NETWORK_ERROR"
  | "TIMEOUT"
  | "ABORTED"
  | "INVALID_RESPONSE"
  | "HTTP_ERROR";

export class ApiClientError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly requestId: string | null;
  public readonly fieldErrors: ReadonlyArray<ValidationFieldError>;
  public readonly isNetworkError: boolean;
  public readonly isAborted: boolean;
  /** True for network/5xx/503 failures that should not be conflated with invalid credentials. */
  public readonly isTransient: boolean;

  constructor(params: {
    message: string;
    status: number;
    code: string;
    requestId?: string | null;
    fieldErrors?: ReadonlyArray<ValidationFieldError>;
    isNetworkError?: boolean;
    isAborted?: boolean;
    isTransient?: boolean;
  }) {
    super(params.message);
    this.name = "ApiClientError";
    this.status = params.status;
    this.code = params.code;
    this.requestId = params.requestId ?? null;
    this.fieldErrors = params.fieldErrors ? [...params.fieldErrors] : [];
    this.isNetworkError = Boolean(params.isNetworkError);
    this.isAborted = Boolean(params.isAborted);
    this.isTransient =
      params.isTransient !== undefined
        ? params.isTransient
        : Boolean(params.isNetworkError) || params.status >= 500;
  }
}
