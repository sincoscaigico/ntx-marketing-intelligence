# Marketing Intelligence Platform (MIP) — Frontend

Phase 1 Foundation & Architecture for the MIP React + Vite + TypeScript Single Page Application.

## 1. Product Architecture (Strict Dual-Area Separation)

MIP Frontend enforces a strict separation between two product surfaces:

1. **Public Website (`PublicLayout`)**
   - Routes: `/`, `/about`, `/services`, `/services/:serviceCode`, `/insights`, `/contact`, `/consultation`
   - Purpose: Public agency presentation, live 9-service catalog (`GET /api/v1/public/services`, `GET /api/v1/public/services/{service_code}`), and public inquiry/consultation capture (Phase 2).
   - **No Customer Portal**, no public customer registration, no public customer login. The public header links only to internal staff authentication (`/internal/login`).

2. **Internal Business Platform (`InternalLayout` + `ProtectedInternalRoute`)**
   - Routes: `/internal/login`, `/internal/dashboard`, `/internal/crm`, `/internal/analytics`, `/internal/ml`, `/internal/decision-support`, `/internal/admin`
   - Roles: `ADMIN`, `SALES_MANAGER`, `SALES_STAFF`, `MARKETING_ANALYST`.
   - Separate standalone login shell (`/internal/login`) and dark sidebar SaaS workspace (`InternalLayout`).
   - Frontend role checks (`ModuleRoleGuard`, `canAccessModule`) are **presentation controls only**; FastAPI Backend authorization remains authoritative.

## 2. Stack & Development Requirements

- **React:** `^18.3.1`
- **React Router DOM:** `^6.28.0` (uses v6 `createBrowserRouter` + module-scope `React.lazy` + `Suspense`)
- **Vite:** `^5.4.10`
- **TypeScript:** `~5.6.2` (`strict: true`)
- **Package Manager:** `npm` (existing `package-lock.json`)
- **Node.js:** Verified on `v24.22.1` (LTS `>=20.19` supported)

## 3. Commands

Run inside `frontend/`:

```powershell
# Start local development server on http://localhost:5173
npm run dev

# Strict TypeScript check
npx tsc --noEmit

# Production build (runs tsc -b && vite build)
npm run build

# Preview production bundle locally
npm run preview
```

## 4. Directory Structure

```text
frontend/src/
  app/
    router.tsx                 # Central React Router v6 configuration + lazy route splitting
  components/
    feedback/FeedbackStates.tsx # LoadingState, EmptyState, ErrorState, NotFoundState, RouteErrorBoundary
    ui/Primitives.tsx          # Badge, PageHeader, ModulePlaceholder
  context/
    AuthContext.tsx            # Phase 1 in-memory auth state & session-expiration handling
  features/
    public/                    # home, about, services (live API), insights, contact, consultation
    auth/                      # InternalLoginPage, ProtectedInternalRoute, ModuleRoleGuard
    dashboard/                 # DashboardPage
    crm/                       # CrmPage
    analytics/                 # AnalyticsPage
    ml/                        # MlIntelligencePage
    decision-support/          # DecisionSupportPage
    admin/                     # AdminPage
    NotFoundPage.tsx           # 404 view
  layouts/
    PublicLayout.tsx           # Public agency chrome (light header + footer)
    InternalLayout.tsx         # Internal SaaS shell (dark sidebar + topbar)
  services/
    api.ts                     # Centralized API & Auth service barrel
    apiClient.ts               # Centralized Fetch client (relative /api/v1, AbortSignal, X-Request-ID)
    publicServices.ts          # Live public service list & detail endpoints with runtime validation
    authService.ts             # /api/v1/auth/* contract + in-memory token store + role helpers
  styles/
    tokens.css                 # CSS design tokens grounded in ui-ux-pro-max
  types/
    api.ts, auth.ts, services.ts
```

*(Unrouted pre-M6.3 prototype files under `src/pages/` and `src/components/Layout.tsx` are excluded from `tsconfig.json` and the Vite bundle.)*

## 5. Vite Development Proxy & Environment Variables

- `vite.config.ts` proxies `/api` to `http://127.0.0.1:8000` (`changeOrigin: true`), preserving the `/api` prefix:
  - Browser requests `http://localhost:5173/api/v1/public/services`
  - Vite forwards to `http://127.0.0.1:8000/api/v1/public/services`
- This avoids browser CORS errors against the Docker sandbox backend (`CORS_ORIGINS=["https://app.example.com"]`) without modifying production backend CORS configuration.
- **Environment variables** (see `.env.example` and `src/vite-env.d.ts`):
  - `VITE_API_BASE_URL=/api/v1` (non-sensitive relative base URL)
  - `VITE_APP_NAME=Marketing Intelligence Platform`
  - **NEVER** store database URLs, JWT secrets, HMAC secrets, or passwords in `VITE_*` variables — Vite inlines them into public browser bundles.

## 6. Centralized API Client & Route Guard Behavior

- Use `apiRequest<T>()` from `src/services/apiClient.ts` with relative paths (`/public/services`, `/auth/me`, etc.).
- Validates JSON `Content-Type`, supports `AbortSignal`, extracts `X-Request-ID`, normalizes FastAPI error envelopes (`{ success: false, code, message, detail, request_id }`) into `ApiClientError`, and triggers session-expiration cleanup on authenticated `401` responses.
- Access tokens are stored **in memory only** (`src/services/authService.ts`) — never persisted to `localStorage` in Phase 1.
- `ProtectedInternalRoute` checks `isAuthenticated` and redirects unauthenticated visitors to `/internal/login` without fabricating a session.

## 7. Known Backend API Limitations (From Phase 3D-4B-2)

1. **Public Services List vs Detail Shape:** List items (`PublicServiceListItem`) include `id` and omit `display_order`; detail (`PublicServiceDetail`) includes `display_order` and omits `id`. Keep interfaces separate.
2. **Untyped Dict-Like Responses (`66/109` ops):** Many Analytics, ML, Decision Support, Admin, and CRM routes return dict-like JSON without explicit Pydantic `$ref` response models — validate shapes explicitly in feature API adapters.
3. **ML Raw CSV Dependency Gap:** `/api/v1/ml/diagnostics`, `/api/v1/ml/benchmarks`, `/api/v1/ml/explainability`, and `/api/v1/ml/evaluation-horizons` are currently `BLOCKED` in the Docker sandbox because `/app/data/raw/Coffeeshop_Personalization_Campaign_Data.csv` is not mounted.
4. **Canonical Paths Only:** Prefer canonical endpoints (`/api/v1/public/services`, `/api/v1/ml/predictions`, `/api/v1/what-if/scenarios`, `/api/v1/recommendations`) rather than mixing alias paths.

## 8. Adding a New Feature Module

1. Create a domain folder under `src/features/<feature>/`.
2. Add strict TypeScript contracts under `src/types/` (or feature-local types) and API calls through `apiRequest<T>()` in `src/services/`.
3. Register a module-scope `lazy(() => import(...))` route entry in `src/app/router.tsx` wrapped in `withRouteSuspense(...)` and (for internal modules) `ModuleRoleGuard`.
4. Verify with `npx tsc --noEmit` and `npm run build`.

