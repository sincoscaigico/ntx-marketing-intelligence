/**
 * NTX-FE-AC02 Unit 1 Offline Auth Hardening Harness
 *
 * - Compiles ACTUAL `apiClient.ts`, `authService.ts`, `permissions.ts`, `AuthContext.tsx`,
 *   and `ProtectedInternalRoute.tsx` in memory using local `frontend/node_modules/esbuild`.
 * - Uses a strict mocked `globalThis.fetch` allowing ONLY synthetic relative `/api/v1/auth/*`
 *   and `/api/v1/protected/*` paths (fails hard on external hosts, protocols, or benchmark paths).
 * - Enforces canonical import allowlist BEFORE mock substitution and post-build `Module._load`
 *   non-network built-in allowlist.
 * - Note: JavaScript traps are application-level guards only and do NOT provide OS-level isolation.
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import Module from "node:module";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const repoFrontend = path.resolve(__dirname, "..");
const srcRoot = path.join(repoFrontend, "src");

// ============================================================================
// 1. Strict Mocked Fetch & Forbidden Network Primitives
// ============================================================================
let activeFetchHandler = null;
const fetchLog = [];

function resetMockFetch(handler = null) {
  fetchLog.length = 0;
  activeFetchHandler = handler;
}

function makeJsonResponse(status, body, headers = {}) {
  const raw = body === undefined ? "" : JSON.stringify(body);
  const hdrs = new Headers({
    ...(body === undefined ? {} : { "content-type": "application/json" }),
    ...headers,
  });
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: hdrs,
    async text() {
      return raw;
    },
  };
}

globalThis.fetch = async (input, init = {}) => {
  const url = String(input);
  const method = String(init?.method ?? "GET").toUpperCase();
  if (
    !url.startsWith("/api/v1/auth/") &&
    !url.startsWith("/api/v1/protected/")
  ) {
    throw new Error(`OFFLINE GUARD VIOLATION: unauthorized fetch target ${method} ${url}`);
  }
  const headersObj = {};
  if (init?.headers && typeof init.headers === "object") {
    for (const [k, v] of Object.entries(init.headers)) {
      headersObj[k.toLowerCase()] = String(v);
    }
  }
  const record = {
    url,
    method,
    headers: headersObj,
    body: typeof init?.body === "string" ? JSON.parse(init.body) : init?.body,
    signal: init?.signal ?? null,
  };
  fetchLog.push(record);
  if (!activeFetchHandler) {
    throw new Error(`No mock fetch handler configured for ${method} ${url}`);
  }
  return activeFetchHandler(record);
};

for (const globalName of ["XMLHttpRequest", "WebSocket", "EventSource"]) {
  Object.defineProperty(globalThis, globalName, {
    configurable: true,
    writable: true,
    value: class ForbiddenNetworkPrimitive {
      constructor() {
        throw new Error(`OFFLINE GUARD VIOLATION: ${globalName} is forbidden in offline tests.`);
      }
    },
  });
}

// ============================================================================
// 2. Load Local esbuild & Canonical Import Allowlists
// ============================================================================
const esbuildEntry = path.join(repoFrontend, "node_modules", "esbuild", "lib", "main.js");
if (!fs.existsSync(esbuildEntry)) {
  console.error("[FATAL] Local esbuild not found in frontend/node_modules.");
  process.exit(1);
}
const esbuildMod = await import(pathToFileURL(esbuildEntry).href);
const esbuildBuild = esbuildMod.build ?? esbuildMod.default?.build;

const APPROVED_NODE_BUILTINS = new Set([
  "assert",
  "assert/strict",
  "buffer",
  "events",
  "fs",
  "module",
  "path",
  "stream",
  "timers",
  "url",
  "util",
]);

const APPROVED_SRC_FILES = new Set([
  "services/apiClient",
  "services/authService",
  "services/permissions",
  "context/AuthContext",
  "features/auth/ProtectedInternalRoute",
  "types/api",
  "types/auth",
]);

const APPROVED_CANONICAL_MOCK_MAP = new Map([
  ["components/feedback/FeedbackStates", "mock-feedback"],
  ["components/internal/InternalStates", "mock-internal-states"],
]);

function normalizeNodeModuleName(specifier) {
  return specifier.startsWith("node:") ? specifier.slice(5) : specifier;
}

function toApprovedSrcKey(absPath) {
  const rel = path.relative(srcRoot, absPath);
  if (rel.startsWith("..") || path.isAbsolute(rel)) return null;
  return rel.replace(/\\/g, "/").replace(/\.(?:ts|tsx|js|mjs)$/, "");
}

// ============================================================================
// 3. Minimal In-Memory React Context/Hook Harness for AuthProvider + ProtectedInternalRoute
// ============================================================================
const VIRTUAL_REACT_HARNESS = `
const FRAGMENT = Symbol("Fragment");
let activeInst = null;

function depsChanged(prev, next) {
  if (!prev || !next || prev.length !== next.length) return true;
  for (let i = 0; i < prev.length; i += 1) {
    if (!Object.is(prev[i], next[i])) return true;
  }
  return false;
}

function getSlot(kind, init) {
  if (!activeInst) throw new Error("Hook called outside render");
  const idx = activeInst.cursor;
  activeInst.cursor += 1;
  if (idx >= activeInst.hooks.length) activeInst.hooks.push(init());
  return activeInst.hooks[idx];
}

export const Fragment = FRAGMENT;
export function createElement(type, props, ...children) {
  const merged = props ? { ...props } : {};
  if (children.length === 1) merged.children = children[0];
  else if (children.length > 1) merged.children = children;
  return { type, props: merged };
}
export function jsx(type, props) {
  return { type, props: props ?? {} };
}
export const jsxs = jsx;
export const jsxDEV = jsx;

export function createContext(defaultValue) {
  const ctx = { _currentValue: defaultValue };
  ctx.Provider = function Provider({ value, children }) {
    ctx._currentValue = value;
    return children ?? null;
  };
  return ctx;
}

export function useContext(ctx) {
  return ctx._currentValue;
}

export function useState(initial) {
  const inst = activeInst;
  const slot = getSlot("state", () => ({
    kind: "state",
    value: typeof initial === "function" ? initial() : initial,
  }));
  const setState = (updater) => {
    const next = typeof updater === "function" ? updater(slot.value) : updater;
    if (Object.is(next, slot.value)) return;
    slot.value = next;
    inst.dirty = true;
    if (inst.mounted && !inst.rendering && !inst.scheduled) {
      inst.scheduled = true;
      queueMicrotask(() => {
        inst.scheduled = false;
        if (inst.mounted && inst.dirty) inst.render();
      });
    }
  };
  return [slot.value, setState];
}

export function useRef(initial) {
  return getSlot("ref", () => ({ kind: "ref", ref: { current: initial } })).ref;
}

export function useMemo(factory, deps) {
  const slot = getSlot("memo", () => ({ kind: "memo", deps: null, value: undefined }));
  if (slot.deps === null || depsChanged(slot.deps, deps)) {
    slot.value = factory();
    slot.deps = deps;
  }
  return slot.value;
}

export function useCallback(fn, deps) {
  return useMemo(() => fn, deps);
}

export function useEffect(effect, deps) {
  const slot = getSlot("effect", () => ({ kind: "effect", deps: null, cleanup: null }));
  if (slot.deps === null || deps === undefined || depsChanged(slot.deps, deps)) {
    activeInst.pendingEffects.push({ slot, effect, deps: deps ?? null });
  }
}

function expand(node) {
  if (node === null || node === undefined || typeof node === "boolean") return [];
  if (typeof node === "string" || typeof node === "number") return [String(node)];
  if (Array.isArray(node)) return node.flatMap(expand);
  if (typeof node === "object" && "type" in node) {
    if (node.type === FRAGMENT) return expand(node.props?.children);
    if (typeof node.type === "function") return expand(node.type(node.props ?? {}));
    if (typeof node.type === "string") {
      return [{ type: node.type, props: node.props ?? {}, children: expand(node.props?.children) }];
    }
  }
  return [];
}

function collectNodes(nodes, pred, acc = []) {
  for (const n of nodes) {
    if (n && typeof n === "object") {
      if (pred(n)) acc.push(n);
      collectNodes(n.children ?? [], pred, acc);
    }
  }
  return acc;
}

export function mountRoot(Component, initialProps = {}) {
  const inst = {
    hooks: [],
    cursor: 0,
    pendingEffects: [],
    tree: [],
    mounted: true,
    rendering: false,
    dirty: false,
    scheduled: false,
    render() {
      if (!inst.mounted) return;
      let passes = 0;
      do {
        passes += 1;
        if (passes > 12) throw new Error("Max render passes exceeded");
        inst.rendering = true;
        inst.dirty = false;
        inst.cursor = 0;
        inst.pendingEffects = [];
        let raw;
        activeInst = inst;
        try {
          raw = Component(initialProps);
        } finally {
          activeInst = null;
        }
        inst.tree = expand(raw);
        const effects = inst.pendingEffects;
        inst.pendingEffects = [];
        for (const item of effects) {
          if (typeof item.slot.cleanup === "function") {
            const fn = item.slot.cleanup;
            item.slot.cleanup = null;
            fn();
          }
          item.slot.deps = item.deps;
          const cleanup = item.effect();
          item.slot.cleanup = typeof cleanup === "function" ? cleanup : null;
        }
        inst.rendering = false;
      } while (inst.mounted && inst.dirty);
    },
    async flush(ticks = 8) {
      for (let i = 0; i < ticks; i += 1) {
        await new Promise((r) => setImmediate(r));
        if (inst.mounted && inst.dirty) inst.render();
      }
    },
    findAll(pred) {
      return collectNodes(inst.tree, pred);
    },
    unmount() {
      inst.mounted = false;
      for (const slot of inst.hooks) {
        if (slot.kind === "effect" && typeof slot.cleanup === "function") {
          const fn = slot.cleanup;
          slot.cleanup = null;
          fn();
        }
      }
    },
  };
  inst.render();
  return inst;
}

export default {
  Fragment,
  createElement,
  createContext,
  useContext,
  useState,
  useRef,
  useMemo,
  useCallback,
  useEffect,
};
`;

const VIRTUAL_ROUTER = `
import { createElement } from "virtual:react-harness";
export function useLocation() {
  return { pathname: "/internal/dashboard", search: "", hash: "" };
}
export function Navigate({ to }) {
  return createElement("div", { "data-navigate-to": to }, "NAVIGATE:" + to);
}
export function Outlet() {
  return createElement("div", { "data-outlet": "mounted" }, "PROTECTED_OUTLET_STATE");
}
`;

const VIRTUAL_FEEDBACK = `
import { createElement } from "virtual:react-harness";
export function LoadingState({ title }) {
  return createElement("div", { "data-loading": "true" }, title);
}
`;

const VIRTUAL_INTERNAL_STATES = `
import { createElement } from "virtual:react-harness";
export function AccessDeniedState({ moduleLabel }) {
  return createElement("div", { "data-access-denied": "true" }, "403:" + moduleLabel);
}
export function InlineFeedback({ variant, title, message }) {
  return createElement("div", { "data-feedback": variant }, title + " | " + message);
}
`;

function createU1AllowlistPlugin() {
  return {
    name: "ac02-u1-offline-allowlist",
    setup(build) {
      build.onResolve({ filter: /.*/ }, (args) => {
        if (args.path.startsWith("virtual:")) {
          return { path: args.path.slice("virtual:".length), namespace: "u1-virtual" };
        }
        if (
          args.path === "react" ||
          args.path === "react/jsx-runtime" ||
          args.path === "react/jsx-dev-runtime"
        ) {
          return { path: "react-harness", namespace: "u1-virtual" };
        }
        if (args.path === "react-router-dom") {
          return { path: "router-stub", namespace: "u1-virtual" };
        }
        if (!args.path.startsWith(".") && !path.isAbsolute(args.path)) {
          return { errors: [{ text: `OFFLINE GUARD: unapproved bare import "${args.path}"` }] };
        }
        const resolvedBase = path.resolve(args.resolveDir, args.path);
        const canonicalKey = toApprovedSrcKey(resolvedBase);
        if (!canonicalKey) {
          return { errors: [{ text: `OFFLINE GUARD: import escapes frontend/src: "${args.path}"` }] };
        }
        if (APPROVED_CANONICAL_MOCK_MAP.has(canonicalKey)) {
          return { path: APPROVED_CANONICAL_MOCK_MAP.get(canonicalKey), namespace: "u1-virtual" };
        }
        if (!APPROVED_SRC_FILES.has(canonicalKey)) {
          return { errors: [{ text: `OFFLINE GUARD: unapproved canonical import "${canonicalKey}"` }] };
        }
        return null;
      });

      build.onLoad({ filter: /.*/, namespace: "u1-virtual" }, (args) => {
        switch (args.path) {
          case "react-harness":
            return { contents: VIRTUAL_REACT_HARNESS, loader: "js", resolveDir: repoFrontend };
          case "router-stub":
            return { contents: VIRTUAL_ROUTER, loader: "js", resolveDir: repoFrontend };
          case "mock-feedback":
            return { contents: VIRTUAL_FEEDBACK, loader: "js", resolveDir: repoFrontend };
          case "mock-internal-states":
            return { contents: VIRTUAL_INTERNAL_STATES, loader: "js", resolveDir: repoFrontend };
          default:
            return { errors: [{ text: `Unknown virtual module: ${args.path}` }] };
        }
      });
    },
  };
}

const buildResult = await esbuildBuild({
  stdin: {
    contents: `
      export * from "./src/services/apiClient.ts";
      export * from "./src/services/authService.ts";
      export { AuthProvider, useAuth } from "./src/context/AuthContext.tsx";
      export { ProtectedInternalRoute } from "./src/features/auth/ProtectedInternalRoute.tsx";
      export { ApiClientError } from "./src/types/api.ts";
      export { mountRoot, createElement } from "virtual:react-harness";
    `,
    resolveDir: repoFrontend,
    loader: "ts",
  },
  bundle: true,
  write: false,
  format: "esm",
  platform: "neutral",
  mainFields: ["module", "main"],
  jsx: "automatic",
  define: { "import.meta.env.VITE_API_BASE_URL": '"/api/v1"' },
  plugins: [createU1AllowlistPlugin()],
});

const mod = await import(
  `data:text/javascript;base64,${Buffer.from(buildResult.outputFiles[0].text, "utf8").toString("base64")}`
);

// ============================================================================
// 4. Post-Build Runtime Module._load Strict Allowlist
// ============================================================================
const originalModuleLoad = Module._load;
Module._load = function guardedModuleLoad(request, parent, isMain) {
  const normalized = normalizeNodeModuleName(String(request));
  if (!APPROVED_NODE_BUILTINS.has(normalized)) {
    throw new Error(`OFFLINE GUARD VIOLATION: unapproved runtime module "${request}"`);
  }
  return originalModuleLoad.call(this, request, parent, isMain);
};

// ============================================================================
// 5. Synthetic Auth Fixtures & Harness Helper
// ============================================================================
function makeUser(id, email, roleCode = "ADMIN") {
  return {
    id,
    email,
    full_name: `Synthetic User ${id}`,
    phone: null,
    role_code: roleCode,
    role_name: roleCode,
    is_active: true,
    employee_id: id,
    employee_code: `EMP-00${id}`,
    permissions: ["crm:lead:read_all", "analytics:campaign:read", "ml:model:execute"],
    last_login_at: "2026-12-17T00:00:00Z",
  };
}

function makeTokenPair(user, suffix) {
  return {
    success: true,
    access_token: `at-${user.id}-${suffix}`,
    token_type: "bearer",
    expires_at: "2026-12-17T23:00:00Z",
    refresh_token: `rt-${user.id}-${suffix}`,
    refresh_expires_at: "2026-12-18T23:00:00Z",
    user,
  };
}

function createDeferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function captureSettlement(promise) {
  return promise.then(
    (value) => ({ status: "fulfilled", value }),
    (reason) => ({ status: "rejected", reason })
  );
}

async function assertSettledAborted(settledPromise, contextLabel) {
  const settled = await settledPromise;
  assert.equal(
    settled.status,
    "rejected",
    `${contextLabel}: expected aborted rejection, got fulfilled`
  );
  assert.ok(
    settled.reason instanceof mod.ApiClientError &&
      settled.reason.code === "ABORTED" &&
      settled.reason.isAborted === true &&
      settled.reason.isNetworkError === false,
    `${contextLabel}: expected ApiClientError(ABORTED, isAborted=true, isNetworkError=false), got ${settled.reason}`
  );
}

function mountAuthApp() {
  let latestAuth = null;
  function Probe() {
    latestAuth = mod.useAuth();
    return mod.createElement(mod.ProtectedInternalRoute, null);
  }
  const mounted = mod.mountRoot(mod.AuthProvider, {
    children: mod.createElement(Probe, null),
  });
  return {
    mounted,
    getAuth: () => latestAuth,
  };
}

const results = [];
async function runTest(id, name, fn) {
  resetMockFetch(null);
  mod.clearInMemorySessionTokens({ advanceEpoch: true });
  try {
    await fn();
    results.push({ id, name, pass: true });
    console.log(`[PASS] ${id}: ${name}`);
  } catch (err) {
    results.push({ id, name, pass: false, error: err?.message ?? String(err) });
    console.error(`[FAIL] ${id}: ${name}\n   -> ${err?.stack ?? err}`);
  }
}

// ============================================================================
// TESTS
// ============================================================================
await runTest(
  "U1-01-EPOCH-ACCOUNT-SWITCH-AND-STALE-CALLBACKS",
  "Monotonic sessionEpoch discards stale GET/refresh/me callbacks across logout and account switch",
  async () => {
    const userA = makeUser(1, "usera@example.invalid");
    const userB = makeUser(2, "userb@example.invalid");
    const slowData = createDeferred();
    const slowRefresh = createDeferred();
    let refreshCalls = 0;

    resetMockFetch(async (req) => {
      if (req.url === "/api/v1/auth/login") {
        const u = req.body.email === userA.email ? userA : userB;
        return makeJsonResponse(200, makeTokenPair(u, "init"));
      }
      if (req.url === "/api/v1/protected/slow-a") return slowData.promise;
      if (req.url === "/api/v1/protected/401-a" || req.url === "/api/v1/protected/401-fast-a") {
        return makeJsonResponse(401, { message: "Expired" });
      }
      if (req.url === "/api/v1/auth/refresh") {
        refreshCalls += 1;
        return slowRefresh.promise;
      }
      if (req.url === "/api/v1/auth/logout") {
        return makeJsonResponse(200, { success: true, sessions_revoked: 1, message: "Revoked" });
      }
      throw new Error("Unexpected fetch: " + req.url);
    });

    const app = mountAuthApp();
    try {
      await app.getAuth().login({ email: userA.email, password: "pw" });
      await app.mounted.flush();
      const epochA = app.getAuth().sessionEpoch;
      assert.equal(app.getAuth().user?.id, 1);

      // Attach settlement capture synchronously so any request superseded during logout/login
      // never becomes an unhandled rejection across intervening macrotask ticks.
      const inFlightGet = captureSettlement(mod.apiRequest("/protected/slow-a", { method: "GET" }));
      const inFlight401Refresh = captureSettlement(mod.apiRequest("/protected/401-a", { method: "GET" }));
      await app.mounted.flush(4);
      assert.equal(refreshCalls, 1, "Initial 401 request must have entered in-flight refresh before logout");

      // Regression: a fast 401 started right before synchronous logout epoch advance must
      // reject via createSupersededEpochError without triggering an unhandled rejection.
      const inFlightFast401 = captureSettlement(mod.apiRequest("/protected/401-fast-a", { method: "GET" }));

      // Logout User A and immediately login User B while User A requests are still pending
      await app.getAuth().logout();
      await app.getAuth().login({ email: userB.email, password: "pw" });
      await app.mounted.flush();

      assert.ok(app.getAuth().sessionEpoch > epochA, "sessionEpoch must advance monotonically");
      assert.equal(app.getAuth().user?.id, 2);

      // Resolve User A's stale responses late -> must be discarded without touching User B
      slowData.resolve(makeJsonResponse(200, { secret: "user-a-data" }));
      slowRefresh.resolve(makeJsonResponse(200, makeTokenPair(userA, "stale-rot")));

      await assertSettledAborted(inFlightGet, "U1-01 inFlightGet");
      await assertSettledAborted(inFlight401Refresh, "U1-01 inFlight401Refresh");
      await assertSettledAborted(inFlightFast401, "U1-01 inFlightFast401");
      await app.mounted.flush();

      assert.equal(refreshCalls, 1, "Stale 401 after epoch advance must not trigger an extra refresh");
      assert.equal(app.getAuth().user?.id, 2, "User B must remain active");
      assert.equal(app.getAuth().sessionState, "authenticated");
      assert.equal(mod.getInMemoryAccessToken(), "at-2-init");
    } finally {
      app.mounted.unmount();
    }
  }
);

await runTest(
  "U1-02-SINGLE-FLIGHT-REFRESH-AND-NO-MUTATION-REPLAY",
  "Same-epoch concurrent GETs share one single-flight refresh; POST/PATCH/DELETE never auto-replay",
  async () => {
    const user = makeUser(10, "sf@example.invalid");
    let refreshCount = 0;
    let postCount = 0;

    resetMockFetch(async (req) => {
      if (req.url === "/api/v1/auth/login") return makeJsonResponse(200, makeTokenPair(user, "v1"));
      if (req.url === "/api/v1/auth/refresh") {
        refreshCount += 1;
        return makeJsonResponse(200, makeTokenPair(user, `v${refreshCount + 1}`));
      }
      if (req.url === "/api/v1/protected/item-1" || req.url === "/api/v1/protected/item-2") {
        if (req.headers.authorization === "Bearer at-10-v1") {
          return makeJsonResponse(401, { message: "Expired" });
        }
        return makeJsonResponse(200, { ok: true, path: req.url });
      }
      if (req.url === "/api/v1/protected/mutate") {
        postCount += 1;
        return makeJsonResponse(401, { message: "Expired" });
      }
      throw new Error("Unexpected fetch: " + req.url);
    });

    const app = mountAuthApp();
    try {
      await app.getAuth().login({ email: user.email, password: "pw" });
      await app.mounted.flush();

      const [r1, r2] = await Promise.all([
        mod.apiRequest("/protected/item-1", { method: "GET" }),
        mod.apiRequest("/protected/item-2", { method: "GET" }),
      ]);
      assert.equal(refreshCount, 1, "Concurrent same-epoch 401 GETs must trigger exactly 1 refresh");
      assert.equal(r1.ok, true);
      assert.equal(r2.ok, true);

      // Mutation hitting 401 must NEVER auto-replay
      await assert.rejects(
        () => mod.apiRequest("/protected/mutate", { method: "POST", body: { x: 1 } }),
        (e) => e instanceof mod.ApiClientError && e.status === 401
      );
      assert.equal(postCount, 1, "POST mutation must NOT be replayed automatically after 401 refresh");
    } finally {
      app.mounted.unmount();
    }
  }
);

await runTest(
  "U1-03-403-DEGRADED-AND-EXPIRED-STATES",
  "Distinguishes 403 forbidden, 503/transient degraded (preserves Outlet & blocks calls), and confirmed 401 expired",
  async () => {
    const user = makeUser(20, "states@example.invalid");
    let meShouldSucceed = false;

    resetMockFetch(async (req) => {
      if (req.url === "/api/v1/auth/login") return makeJsonResponse(200, makeTokenPair(user, "s1"));
      if (req.url === "/api/v1/protected/forbidden") return makeJsonResponse(403, { message: "No RBAC" });
      if (req.url === "/api/v1/protected/need-refresh") return makeJsonResponse(401, { message: "Expired" });
      if (req.url === "/api/v1/auth/refresh") return makeJsonResponse(503, { message: "Unavailable" });
      if (req.url === "/api/v1/auth/me") {
        if (meShouldSucceed) return makeJsonResponse(200, { success: true, data: user });
        return makeJsonResponse(401, { message: "Revoked" });
      }
      throw new Error("Unexpected fetch: " + req.url);
    });

    const app = mountAuthApp();
    try {
      await app.getAuth().login({ email: user.email, password: "pw" });
      await app.mounted.flush();

      // 403 preserves session without refresh
      await assert.rejects(
        () => mod.apiRequest("/protected/forbidden", { method: "GET" }),
        (e) => e instanceof mod.ApiClientError && e.status === 403
      );
      assert.equal(app.getAuth().sessionState, "authenticated");

      // 503 on refresh -> enters degraded, keeps Outlet mounted inside blocked wrapper
      await assert.rejects(() => mod.apiRequest("/protected/need-refresh", { method: "GET" }));
      await app.mounted.flush();
      assert.equal(app.getAuth().sessionState, "degraded");
      assert.equal(app.getAuth().isDegraded, true);
      assert.equal(app.getAuth().user?.id, 20, "User state must be preserved during degraded");
      assert.equal(
        app.mounted.findAll((n) => n.props?.["data-session-gate"] === "degraded-blocked").length,
        1,
        "ProtectedInternalRoute must preserve Outlet inside degraded-blocked wrapper"
      );

      // Protected API calls blocked while degraded
      await assert.rejects(
        () => mod.apiRequest("/protected/forbidden", { method: "GET" }),
        (e) => e instanceof mod.ApiClientError && e.status === 503
      );

      // Independent /auth/me success recovers from degraded
      meShouldSucceed = true;
      const recovered = await app.getAuth().refreshCurrentUser();
      await app.mounted.flush();
      assert.equal(recovered?.id, 20);
      assert.equal(app.getAuth().sessionState, "authenticated");
      assert.equal(app.getAuth().isDegraded, false);
    } finally {
      app.mounted.unmount();
    }
  }
);

await runTest(
  "U1-04-AMBIGUOUS-REFRESH-TOKEN-POISONING",
  "Marks refresh token unusable after timeout/network error and prevents reuse via /me, 401 recovery, or logout fallback",
  async () => {
    const user = makeUser(30, "ambig@example.invalid");
    let refreshAttempts = 0;

    resetMockFetch(async (req) => {
      if (req.url === "/api/v1/auth/login") {
        return makeJsonResponse(200, makeTokenPair(user, req.body.password === "reauth" ? "fresh" : "ambig"));
      }
      if (req.url === "/api/v1/auth/refresh") {
        refreshAttempts += 1;
        throw new DOMException("Timed out", "TimeoutError");
      }
      if (req.url === "/api/v1/protected/trigger" || req.url === "/api/v1/auth/me" || req.url === "/api/v1/auth/logout") {
        return makeJsonResponse(401, { message: "Expired access token" });
      }
      throw new Error("Unexpected fetch: " + req.url);
    });

    const app = mountAuthApp();
    try {
      await app.getAuth().login({ email: user.email, password: "pw1" });
      await app.mounted.flush();

      // 1. Trigger ambiguous timeout on /auth/refresh
      await assert.rejects(() => mod.apiRequest("/protected/trigger", { method: "GET" }));
      await app.mounted.flush();
      assert.equal(refreshAttempts, 1);
      assert.equal(mod.isRefreshTokenUnusable("rt-30-ambig"), true);
      assert.equal(app.getAuth().sessionState, "degraded");

      // 2. /auth/me 401 recovery must NOT resubmit the poisoned refresh token
      const meRes = await app.getAuth().refreshCurrentUser();
      await app.mounted.flush();
      assert.equal(meRes, null);
      assert.equal(refreshAttempts, 1, "/me 401 recovery must NOT resubmit ambiguous refresh token");
      assert.equal(app.getAuth().sessionState, "degraded");

      // 3. Direct authService.refresh() must also refuse poisoned token
      await assert.rejects(
        () => mod.authService.refresh("rt-30-ambig"),
        (e) => e instanceof mod.ApiClientError && e.code === "AMBIGUOUS_REFRESH_UNUSABLE"
      );
      assert.equal(refreshAttempts, 1);

      // 4. Logout fallback (when /auth/logout returns 401) must NOT resubmit poisoned refresh token
      const logoutOutcome = await app.getAuth().logout();
      assert.equal(refreshAttempts, 1, "Logout fallback must NOT resubmit ambiguous refresh token");
      assert.equal(logoutOutcome.localCleared, true);
      assert.equal(logoutOutcome.serverRevoked, false);

      // 5. Explicit reauthentication with fresh token recovers cleanly
      await app.getAuth().login({ email: user.email, password: "reauth" });
      await app.mounted.flush();
      assert.equal(app.getAuth().sessionState, "authenticated");
      assert.equal(mod.isRefreshTokenUnusable("rt-30-fresh"), false);
    } finally {
      app.mounted.unmount();
    }
  }
);

await runTest(
  "U1-05-LOGOUT-RESPONSE-CONTRACT-VALIDATION",
  "Validates logout response (rejects 204, success:false, missing/malformed message or count, timeout; accepts valid message + sessions_revoked:0) and separates localCleared from serverRevoked",
  async () => {
    const user = makeUser(40, "logout@example.invalid");

    const cases = [
      { label: "unexpected 204", resp: () => makeJsonResponse(204, undefined), expectRevoked: false, expectCount: 0 },
      { label: "success:false", resp: () => makeJsonResponse(200, { success: false, sessions_revoked: 1, message: "No" }), expectRevoked: false, expectCount: 0 },
      { label: "missing message", resp: () => makeJsonResponse(200, { success: true, sessions_revoked: 1 }), expectRevoked: false, expectCount: 0 },
      { label: "null message", resp: () => makeJsonResponse(200, { success: true, sessions_revoked: 1, message: null }), expectRevoked: false, expectCount: 0 },
      { label: "numeric message 123", resp: () => makeJsonResponse(200, { success: true, sessions_revoked: 1, message: 123 }), expectRevoked: false, expectCount: 0 },
      { label: "boolean message", resp: () => makeJsonResponse(200, { success: true, sessions_revoked: 1, message: true }), expectRevoked: false, expectCount: 0 },
      { label: "object message", resp: () => makeJsonResponse(200, { success: true, sessions_revoked: 1, message: { text: "ok" } }), expectRevoked: false, expectCount: 0 },
      { label: "array message", resp: () => makeJsonResponse(200, { success: true, sessions_revoked: 1, message: ["ok"] }), expectRevoked: false, expectCount: 0 },
      { label: "missing sessions_revoked", resp: () => makeJsonResponse(200, { success: true, message: "ok" }), expectRevoked: false, expectCount: 0 },
      { label: "negative sessions_revoked", resp: () => makeJsonResponse(200, { success: true, sessions_revoked: -1, message: "bad" }), expectRevoked: false, expectCount: 0 },
      { label: "string sessions_revoked", resp: () => makeJsonResponse(200, { success: true, sessions_revoked: "1", message: "bad" }), expectRevoked: false, expectCount: 0 },
      { label: "timeout error", resp: () => { throw new DOMException("Timed out", "TimeoutError"); }, expectRevoked: false, expectCount: 0 },
      { label: "valid message + sessions_revoked:0", resp: () => makeJsonResponse(200, { success: true, message: "Logged out", sessions_revoked: 0 }), expectRevoked: true, expectCount: 0, expectMessage: "Logged out" },
      { label: "valid sessions_revoked:2", resp: () => makeJsonResponse(200, { success: true, sessions_revoked: 2, message: "Revoked 2" }), expectRevoked: true, expectCount: 2, expectMessage: "Revoked 2" },
    ];

    let idx = 0;
    for (const tc of cases) {
      idx += 1;
      resetMockFetch(async (req) => {
        if (req.url === "/api/v1/auth/login") return makeJsonResponse(200, makeTokenPair(user, `c${idx}`));
        if (req.url === "/api/v1/auth/logout") return tc.resp();
        throw new Error("Unexpected fetch: " + req.url);
      });

      const app = mountAuthApp();
      try {
        await app.getAuth().login({ email: user.email, password: "pw" });
        await app.mounted.flush();
        const beforeEpoch = mod.getSessionEpoch();

        const logoutPromise = app.getAuth().logout();
        // Verify local session is cleared & epoch advanced synchronously BEFORE server resolves
        assert.equal(mod.getInMemoryAccessToken(), null, `${tc.label}: local token must clear immediately`);
        assert.ok(mod.getSessionEpoch() > beforeEpoch, `${tc.label}: epoch must advance immediately`);

        const outcome = await logoutPromise;
        assert.equal(outcome.localCleared, true, `${tc.label}: localCleared must be true`);
        assert.equal(outcome.serverRevoked, tc.expectRevoked, `${tc.label}: serverRevoked mismatch`);
        assert.equal(outcome.sessionsRevoked, tc.expectCount, `${tc.label}: sessionsRevoked mismatch`);
        if (tc.expectMessage !== undefined) {
          assert.equal(outcome.message, tc.expectMessage, `${tc.label}: message mismatch`);
        }
      } finally {
        app.mounted.unmount();
      }
    }
  }
);

await runTest(
  "U1-06-DEFERRED-REFRESH-IN-FLIGHT-LOGOUT-401",
  "Deferred refresh in flight + logout 401 sends 0 additional /auth/refresh requests, clears locally, never replays mutations, and leaves next session unaffected on late resolve or reject",
  async () => {
    const userA1 = makeUser(50, "race-a1@example.invalid");
    const userB1 = makeUser(51, "race-b1@example.invalid");
    const userA2 = makeUser(52, "race-a2@example.invalid");
    const userB2 = makeUser(53, "race-b2@example.invalid");

    // Phase 1: Deferred refresh resolves late after logout 401 and User B1 login
    {
      const deferredRefresh = createDeferred();
      let refreshCalls = 0;
      let logoutCalls = 0;

      resetMockFetch(async (req) => {
        if (req.url === "/api/v1/auth/login") {
          const u = req.body.email === userA1.email ? userA1 : userB1;
          return makeJsonResponse(200, makeTokenPair(u, u.id === userA1.id ? "race1" : "next1"));
        }
        if (req.url === "/api/v1/protected/trigger-race-1") {
          return makeJsonResponse(401, { message: "Expired access token" });
        }
        if (req.url === "/api/v1/auth/refresh") {
          refreshCalls += 1;
          return deferredRefresh.promise;
        }
        if (req.url === "/api/v1/auth/logout") {
          logoutCalls += 1;
          return makeJsonResponse(401, { message: "Expired access token on logout" });
        }
        throw new Error("Unexpected fetch: " + req.url);
      });

      const app = mountAuthApp();
      try {
        await app.getAuth().login({ email: userA1.email, password: "pw" });
        await app.mounted.flush();
        const epochA1 = mod.getSessionEpoch();

        const inFlightGet = captureSettlement(mod.apiRequest("/protected/trigger-race-1", { method: "GET" }));
        await app.mounted.flush(4);
        assert.equal(refreshCalls, 1, "Initial deferred refresh must be in flight");

        const logoutPromise = app.getAuth().logout();
        assert.equal(mod.getInMemoryAccessToken(), null, "Local access token must clear immediately");
        assert.equal(mod.getInMemoryRefreshToken(), null, "Local refresh token must clear immediately");
        assert.ok(mod.getSessionEpoch() > epochA1, "sessionEpoch must advance immediately on logout");

        const outcome = await logoutPromise;
        assert.equal(refreshCalls, 1, "Logout 401 MUST send 0 additional /auth/refresh requests while rotation is in flight");
        assert.equal(logoutCalls, 1, "Logout POST mutation must not replay");
        assert.equal(outcome.localCleared, true);
        assert.equal(outcome.serverRevoked, false);
        assert.equal(mod.isRefreshTokenUnusable("rt-50-race1"), true, "Raced refresh token must be marked unusable");

        // Start next session (User B1), then resolve User A1's deferred refresh late
        await app.getAuth().login({ email: userB1.email, password: "pw" });
        await app.mounted.flush();
        assert.equal(app.getAuth().user?.id, userB1.id);

        deferredRefresh.resolve(makeJsonResponse(200, makeTokenPair(userA1, "late-rotated")));
        await assertSettledAborted(inFlightGet, "U1-06 phase 1 inFlightGet");
        await app.mounted.flush();

        assert.equal(app.getAuth().user?.id, userB1.id, "Next session user must be unaffected by late resolve");
        assert.equal(app.getAuth().sessionState, "authenticated");
        assert.equal(mod.getInMemoryAccessToken(), "at-51-next1");
        assert.equal(refreshCalls, 1);
      } finally {
        app.mounted.unmount();
      }
    }

    // Phase 2: Deferred refresh rejects late after logout 401 and User B2 login
    {
      const deferredRefresh = createDeferred();
      let refreshCalls = 0;
      let logoutCalls = 0;

      resetMockFetch(async (req) => {
        if (req.url === "/api/v1/auth/login") {
          const u = req.body.email === userA2.email ? userA2 : userB2;
          return makeJsonResponse(200, makeTokenPair(u, u.id === userA2.id ? "race2" : "next2"));
        }
        if (req.url === "/api/v1/protected/trigger-race-2") {
          return makeJsonResponse(401, { message: "Expired access token" });
        }
        if (req.url === "/api/v1/auth/refresh") {
          refreshCalls += 1;
          return deferredRefresh.promise;
        }
        if (req.url === "/api/v1/auth/logout") {
          logoutCalls += 1;
          return makeJsonResponse(401, { message: "Expired access token on logout" });
        }
        throw new Error("Unexpected fetch: " + req.url);
      });

      const app = mountAuthApp();
      try {
        await app.getAuth().login({ email: userA2.email, password: "pw" });
        await app.mounted.flush();

        const inFlightGet = captureSettlement(mod.apiRequest("/protected/trigger-race-2", { method: "GET" }));
        await app.mounted.flush(4);
        assert.equal(refreshCalls, 1, "Initial deferred refresh must be in flight (phase 2)");

        const outcome = await app.getAuth().logout();
        assert.equal(refreshCalls, 1, "Logout 401 MUST send 0 additional /auth/refresh requests (phase 2)");
        assert.equal(logoutCalls, 1);
        assert.equal(outcome.localCleared, true);
        assert.equal(outcome.serverRevoked, false);
        assert.equal(mod.isRefreshTokenUnusable("rt-52-race2"), true);

        await app.getAuth().login({ email: userB2.email, password: "pw" });
        await app.mounted.flush();

        deferredRefresh.reject(new DOMException("Timed out", "TimeoutError"));
        await assertSettledAborted(inFlightGet, "U1-06 phase 2 inFlightGet");
        await app.mounted.flush();

        assert.equal(app.getAuth().user?.id, userB2.id, "Next session user must be unaffected by late reject");
        assert.equal(app.getAuth().sessionState, "authenticated");
        assert.equal(mod.getInMemoryAccessToken(), "at-53-next2");
        assert.equal(refreshCalls, 1);
      } finally {
        app.mounted.unmount();
      }
    }
  }
);

await runTest(
  "U1-07-AMBIGUOUS-REFRESH-THEN-ME-200-THEN-PROTECTED-401",
  "Ambiguous refresh failure followed by /auth/me 200 and protected GET 401 keeps total /auth/refresh calls at 1",
  async () => {
    const user = makeUser(60, "me-recover@example.invalid");
    let refreshCalls = 0;

    resetMockFetch(async (req) => {
      if (req.url === "/api/v1/auth/login") {
        return makeJsonResponse(200, makeTokenPair(user, "ambig-me"));
      }
      if (req.url === "/api/v1/protected/first-401" || req.url === "/api/v1/protected/second-401") {
        return makeJsonResponse(401, { message: "Expired access token" });
      }
      if (req.url === "/api/v1/auth/refresh") {
        refreshCalls += 1;
        return makeJsonResponse(503, { message: "Gateway unavailable" });
      }
      if (req.url === "/api/v1/auth/me") {
        return makeJsonResponse(200, { success: true, data: user });
      }
      throw new Error("Unexpected fetch: " + req.url);
    });

    const app = mountAuthApp();
    try {
      await app.getAuth().login({ email: user.email, password: "pw" });
      await app.mounted.flush();

      // 1. Trigger ambiguous 5xx refresh failure
      await assert.rejects(() => mod.apiRequest("/protected/first-401", { method: "GET" }));
      await app.mounted.flush();
      assert.equal(refreshCalls, 1);
      assert.equal(app.getAuth().sessionState, "degraded");
      assert.equal(mod.isRefreshTokenUnusable("rt-60-ambig-me"), true);

      // 2. /auth/me succeeds (200) -> recovers degraded flag, but MUST NOT restore ambiguous refresh token
      const freshUser = await app.getAuth().refreshCurrentUser();
      await app.mounted.flush();
      assert.equal(freshUser?.id, user.id);
      assert.equal(app.getAuth().sessionState, "authenticated");
      assert.equal(app.getAuth().isDegraded, false);
      assert.equal(mod.isRefreshTokenUnusable("rt-60-ambig-me"), true);

      // 3. Subsequent protected GET returns 401 -> MUST NOT call /auth/refresh again
      await assert.rejects(
        () => mod.apiRequest("/protected/second-401", { method: "GET" }),
        (e) => e instanceof mod.ApiClientError && e.code === "AMBIGUOUS_REFRESH_UNUSABLE"
      );
      await app.mounted.flush();
      assert.equal(refreshCalls, 1, "Total /auth/refresh calls must remain 1 after /auth/me 200");
      assert.equal(app.getAuth().sessionState, "degraded");
    } finally {
      app.mounted.unmount();
    }
  }
);

// ============================================================================
// 6. Summary
// ============================================================================
const passed = results.filter((r) => r.pass).length;
const failed = results.length - passed;
console.log(`\nAC02 Unit 1 Offline Summary: ${passed}/${results.length} passed, ${failed} failed.`);
if (failed > 0) process.exit(1);
