/**
 * NTX-FE-AC02 Offline Verification Harness (Units 2 & 3)
 *
 * Requirements & safety boundaries:
 * - Uses ONLY Node 24 built-in modules + already-installed `frontend/node_modules/esbuild`.
 * - Compiles & executes the ACTUAL source files in memory (`write: false`).
 * - Enforces strict offline guards:
 *     - Strict 2-route mock transport allowing ONLY:
 *         1. `POST /ml/predictions` (or `/api/v1/ml/predictions`)
 *         2. `GET /ml/diagnostics` (or `/api/v1/ml/diagnostics`)
 *       All other methods/paths fail hard immediately.
 *     - Compile-time esbuild `onResolve` import allowlist rejecting any module outside the
 *       approved local frontend source set and virtual harness stubs.
 *     - Runtime global traps failing hard if `fetch`, `WebSocket`, `EventSource`, or
 *       `XMLHttpRequest` is ever invoked.
 *     - Post-build runtime `Module._load` strict allowlist permitting ONLY non-network Node
 *       built-ins required by this test runner.
 * - Zero disk writes, zero live API calls, zero DB/Docker access, zero new dependencies.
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
// 1. Runtime Global Network Traps (Installed BEFORE compilation & test run)
// ============================================================================
let forbiddenFetchCalls = 0;

globalThis.fetch = async (input, init) => {
  forbiddenFetchCalls += 1;
  throw new Error(
    `OFFLINE GUARD VIOLATION: real globalThis.fetch() called (${init?.method ?? "GET"} ${String(input)})`
  );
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
// 2. Load Local esbuild & Define Strict Module/Source Allowlists
// ============================================================================
const esbuildEntry = path.join(repoFrontend, "node_modules", "esbuild", "lib", "main.js");
if (!fs.existsSync(esbuildEntry)) {
  console.error(`[FATAL] Local esbuild not found at ${esbuildEntry}`);
  process.exit(1);
}
const esbuildMod = await import(pathToFileURL(esbuildEntry).href);
const esbuildBuild = esbuildMod.build ?? esbuildMod.default?.build;
assert.equal(typeof esbuildBuild, "function", "esbuild.build must be available locally");

const tsEntry = path.join(repoFrontend, "node_modules", "typescript", "lib", "typescript.js");
if (!fs.existsSync(tsEntry)) {
  console.error(`[FATAL] Local TypeScript not found at ${tsEntry}`);
  process.exit(1);
}
const tsMod = await import(pathToFileURL(tsEntry).href);
const ts = tsMod.default ?? tsMod;
assert.equal(typeof ts.createSourceFile, "function", "typescript.createSourceFile must be available locally");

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
  "services/mlService",
  "services/apiClient",
  "services/dashboardService",
  "services/permissions",
  "features/ml/pages/MlPredictionPage",
  "features/ml/pages/MlBenchmarksDiagnosticsPage",
  "features/ml/components/MlShared",
  "features/ml/mlAccess",
  "types/api",
  "types/analytics",
  "types/auth",
  "types/dashboard",
  "types/ml",
]);

const APPROVED_CANONICAL_MOCK_MAP = new Map([
  ["services/apiClient", "mock-api-client"],
  ["context/AuthContext", "mock-auth-context"],
  ["components/internal", "mock-internal-ui"],
  ["components/internal/index", "mock-internal-ui"],
  ["components/ui/Primitives", "mock-ui-primitives"],
]);

function normalizeNodeModuleName(specifier) {
  return specifier.startsWith("node:") ? specifier.slice(5) : specifier;
}

function toApprovedSrcKey(absPath) {
  const rel = path.relative(srcRoot, absPath);
  if (rel.startsWith("..") || path.isAbsolute(rel)) {
    return null;
  }
  return rel.replace(/\\/g, "/").replace(/\.(?:ts|tsx|js|mjs)$/, "");
}

// ============================================================================
// 3. Virtual In-Memory Harness Modules (React Hooks + Strict 2-Route Transport)
// ============================================================================
const VIRTUAL_REACT_HARNESS = `
const FRAGMENT = Symbol("Fragment");

let activeInstance = null;

function depsChanged(prev, next) {
  if (!prev || !next || prev.length !== next.length) return true;
  for (let i = 0; i < prev.length; i += 1) {
    if (!Object.is(prev[i], next[i])) return true;
  }
  return false;
}

function getHookSlot(kind, initFn) {
  if (!activeInstance) {
    throw new Error("Harness error: hook invoked outside active root component render.");
  }
  const idx = activeInstance.hookCursor;
  activeInstance.hookCursor += 1;
  if (idx >= activeInstance.hooks.length) {
    activeInstance.hooks.push(initFn());
  }
  const slot = activeInstance.hooks[idx];
  if (slot.kind !== kind) {
    throw new Error("Harness error: hook order mismatch (" + slot.kind + " vs " + kind + ").");
  }
  return slot;
}

export const Fragment = FRAGMENT;

export function createElement(type, props, ...children) {
  const mergedProps = props ? { ...props } : {};
  if (children.length === 1) {
    mergedProps.children = children[0];
  } else if (children.length > 1) {
    mergedProps.children = children;
  }
  return { type, props: mergedProps };
}

export function jsx(type, props) {
  return { type, props: props ?? {} };
}

export const jsxs = jsx;
export const jsxDEV = jsx;

export function useState(initial) {
  const inst = activeInstance;
  const slot = getHookSlot("state", () => ({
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
        if (inst.mounted && inst.dirty) {
          inst.render();
        }
      });
    }
  };
  return [slot.value, setState];
}

export function useRef(initial) {
  const slot = getHookSlot("ref", () => ({ kind: "ref", ref: { current: initial } }));
  return slot.ref;
}

export function useMemo(factory, deps) {
  const slot = getHookSlot("memo", () => ({ kind: "memo", deps: null, value: undefined }));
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
  const slot = getHookSlot("effect", () => ({ kind: "effect", deps: null, cleanup: null }));
  if (slot.deps === null || deps === undefined || depsChanged(slot.deps, deps)) {
    activeInstance.pendingEffects.push({ slot, effect, deps: deps ?? null });
  }
}

function expandNode(node) {
  if (node === null || node === undefined || typeof node === "boolean") return [];
  if (typeof node === "string" || typeof node === "number") return [String(node)];
  if (Array.isArray(node)) {
    const out = [];
    for (const item of node) {
      out.push(...expandNode(item));
    }
    return out;
  }
  if (typeof node === "object" && "type" in node) {
    if (node.type === FRAGMENT) {
      return expandNode(node.props?.children);
    }
    if (typeof node.type === "function") {
      return expandNode(node.type(node.props ?? {}));
    }
    if (typeof node.type === "string") {
      return [
        {
          type: node.type,
          props: node.props ?? {},
          children: expandNode(node.props?.children),
        },
      ];
    }
  }
  return [];
}

function collectNodes(nodes, predicate, acc = []) {
  for (const n of nodes) {
    if (n && typeof n === "object") {
      if (predicate(n)) acc.push(n);
      collectNodes(n.children ?? [], predicate, acc);
    }
  }
  return acc;
}

function collectText(nodes) {
  let out = "";
  for (const n of nodes) {
    if (typeof n === "string") {
      out += n + " ";
    } else if (n && typeof n === "object") {
      out += collectText(n.children ?? []);
    }
  }
  return out.replace(/\\s+/g, " ").trim();
}

export function mountComponent(Component, initialProps = {}) {
  const inst = {
    hooks: [],
    hookCursor: 0,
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
        if (passes > 12) {
          throw new Error("Harness error: exceeded max synchronous render passes.");
        }
        inst.rendering = true;
        inst.dirty = false;
        inst.hookCursor = 0;
        inst.pendingEffects = [];
        let rawTree;
        activeInstance = inst;
        try {
          rawTree = Component(initialProps);
        } finally {
          activeInstance = null;
        }
        inst.tree = expandNode(rawTree);
        const effectsToRun = inst.pendingEffects;
        inst.pendingEffects = [];
        for (const item of effectsToRun) {
          if (typeof item.slot.cleanup === "function") {
            const prevCleanup = item.slot.cleanup;
            item.slot.cleanup = null;
            prevCleanup();
          }
          item.slot.deps = item.deps;
          const nextCleanup = item.effect();
          item.slot.cleanup = typeof nextCleanup === "function" ? nextCleanup : null;
        }
        inst.rendering = false;
      } while (inst.mounted && inst.dirty);
    },
    async flushAsync(ticks = 10) {
      for (let i = 0; i < ticks; i += 1) {
        await new Promise((resolve) => setImmediate(resolve));
        if (inst.mounted && inst.dirty) {
          inst.render();
        }
      }
    },
    findAll(predicate) {
      return collectNodes(inst.tree, predicate);
    },
    findById(id) {
      const matches = collectNodes(inst.tree, (n) => n.props?.id === id);
      return matches[0] ?? null;
    },
    findButton(labelSubstring) {
      const matches = collectNodes(
        inst.tree,
        (n) => n.type === "button" && collectText(n.children).includes(labelSubstring)
      );
      return matches[0] ?? null;
    },
    text() {
      return collectText(inst.tree);
    },
    textOf(node) {
      return node ? collectText([node]) : "";
    },
    changeInput(id, value) {
      const el = inst.findById(id);
      if (!el) throw new Error("Input/select not found for id: " + id);
      if (typeof el.props.onChange !== "function") {
        throw new Error("Element has no onChange handler: " + id);
      }
      el.props.onChange({ target: { value } });
      if (inst.mounted && inst.dirty) inst.render();
    },
    changeCheckbox(id, checked) {
      const el = inst.findById(id);
      if (!el) throw new Error("Checkbox not found for id: " + id);
      el.props.onChange({ target: { checked } });
      if (inst.mounted && inst.dirty) inst.render();
    },
    clickButton(labelSubstring) {
      const btn = inst.findButton(labelSubstring);
      if (!btn) throw new Error("Button not found containing: " + labelSubstring);
      if (typeof btn.props.onClick !== "function") {
        throw new Error("Button has no onClick handler: " + labelSubstring);
      }
      btn.props.onClick({});
      if (inst.mounted && inst.dirty) inst.render();
    },
    async submitForm() {
      const forms = collectNodes(inst.tree, (n) => n.type === "form");
      if (forms.length === 0) throw new Error("No <form> rendered.");
      const form = forms[0];
      let prevented = false;
      const ret = form.props.onSubmit({
        preventDefault() {
          prevented = true;
        },
      });
      if (ret && typeof ret.then === "function") {
        await ret;
      }
      await inst.flushAsync();
      return { prevented, form };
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

const ReactDefault = {
  Fragment,
  createElement,
  useState,
  useMemo,
  useRef,
  useEffect,
  useCallback,
};
export default ReactDefault;
`;

const VIRTUAL_MOCK_API_CLIENT = `
import { ApiClientError } from "./src/types/api.ts";

export const mockTransport = {
  calls: [],
  handler: null,
  reset() {
    this.calls = [];
    this.handler = null;
  },
  setHandler(fn) {
    this.handler = fn;
  },
};

function isAllowedOfflineRoute(method, rawPath) {
  const cleanPath = String(rawPath ?? "").split("?")[0];
  if (method === "POST" && (cleanPath === "/ml/predictions" || cleanPath === "/api/v1/ml/predictions")) {
    return true;
  }
  if (method === "GET" && (cleanPath === "/ml/diagnostics" || cleanPath === "/api/v1/ml/diagnostics")) {
    return true;
  }
  return false;
}

export async function apiRequest(path, options = {}) {
  const method = String(options.method ?? "GET").toUpperCase();
  const record = {
    path,
    method,
    body: options.body,
    signal: options.signal ?? null,
  };

  if (!isAllowedOfflineRoute(method, path)) {
    throw new Error(
      "OFFLINE GUARD VIOLATION: unauthorized transport route " +
        method +
        " " +
        String(path) +
        " (strict allowlist permits ONLY POST /ml/predictions and GET /ml/diagnostics)"
    );
  }

  mockTransport.calls.push(record);

  if (!mockTransport.handler) {
    throw new ApiClientError({
      message: "No mock transport handler configured for " + record.method + " " + path,
      status: 500,
      code: "MOCK_UNCONFIGURED",
      isTransient: false,
    });
  }
  return mockTransport.handler(record);
}
`;

const VIRTUAL_MOCK_AUTH = `
export const mockAuth = {
  user: {
    id: 1,
    email: "analyst.synthetic@example.invalid",
    full_name: "Synthetic ML Analyst",
    role_code: "MARKETING_ANALYST",
    role_name: "Marketing Analyst",
    is_active: true,
    permissions: ["ml:model:execute"],
  },
  setUser(nextUser) {
    this.user = nextUser;
  },
};

export function useAuth() {
  return { user: mockAuth.user };
}
`;

const VIRTUAL_MOCK_INTERNAL_UI = `
import { createElement } from "virtual:react-harness";

export const mockToasts = {
  items: [],
  reset() {
    this.items = [];
  },
};

export function useToast() {
  return {
    pushToast(toast) {
      mockToasts.items.push(toast);
    },
  };
}

export function AccessDeniedState({ moduleLabel, roleCode, backHref, backLabel }) {
  return createElement(
    "div",
    { "data-component": "AccessDeniedState", "data-back-href": backHref },
    moduleLabel,
    " ",
    roleCode ?? "",
    " ",
    backLabel
  );
}

export function InlineFeedback({ variant, title, message }) {
  return createElement(
    "div",
    { "data-component": "InlineFeedback", "data-variant": variant },
    createElement("strong", null, title),
    createElement("p", null, message)
  );
}

export function SkeletonBlock({ height }) {
  return createElement("div", { "data-component": "SkeletonBlock", "data-height": height }, "Loading...");
}

export function KpiCard({ label, value, helperText }) {
  return createElement(
    "div",
    { "data-component": "KpiCard" },
    createElement("span", null, label),
    createElement("strong", null, value),
    helperText ? createElement("small", null, helperText) : null
  );
}

export function DataTable({ columns, rows, getRowKey, ariaLabel, emptyTitle, emptyDescription }) {
  if (!rows || rows.length === 0) {
    return createElement(
      "div",
      { "data-component": "DataTable-Empty", "aria-label": ariaLabel },
      emptyTitle,
      " ",
      emptyDescription
    );
  }
  return createElement(
    "table",
    { "data-component": "DataTable", "aria-label": ariaLabel },
    createElement(
      "tbody",
      null,
      rows.map((row) =>
        createElement(
          "tr",
          { key: getRowKey(row), "data-row-key": getRowKey(row) },
          columns.map((col) =>
            createElement("td", { key: col.key, "data-col": col.key }, col.render(row))
          )
        )
      )
    )
  );
}

export function Tabs({ ariaLabel, items }) {
  return createElement(
    "div",
    { "data-component": "Tabs", "aria-label": ariaLabel },
    items.map((item) =>
      createElement(
        "div",
        { key: item.id, "data-tab-id": item.id, "data-tab-label": item.label },
        createElement("div", { "data-tab-header": item.id }, item.label),
        item.content
      )
    )
  );
}
`;

const VIRTUAL_MOCK_UI_PRIMITIVES = `
import { createElement } from "virtual:react-harness";

export function Badge({ variant, children }) {
  return createElement("span", { "data-component": "Badge", "data-variant": variant }, children);
}

export function PageHeader({ title, subtitle, badge, actions }) {
  return createElement(
    "header",
    { "data-component": "PageHeader" },
    createElement("h1", null, title),
    subtitle ? createElement("p", null, subtitle) : null,
    badge ?? null,
    actions ? createElement("div", { "data-header-actions": "true" }, actions) : null
  );
}
`;

const VIRTUAL_ROUTER_STUB = `
export function NavLink() { return null; }
export function Outlet() { return null; }
`;

function createOfflineAllowlistPlugin({ mockApiClient }) {
  return {
    name: "ac02-offline-allowlist",
    setup(build) {
      build.onResolve({ filter: /.*/ }, (args) => {
        if (args.path.startsWith("virtual:")) {
          return { path: args.path.slice("virtual:".length), namespace: "ac02-virtual" };
        }
        if (
          args.path === "react" ||
          args.path === "react/jsx-runtime" ||
          args.path === "react/jsx-dev-runtime"
        ) {
          return { path: "react-harness", namespace: "ac02-virtual" };
        }
        if (args.path === "react-router-dom") {
          return { path: "router-stub", namespace: "ac02-virtual" };
        }

        // Strict bare-module allowlist: zero Node built-ins or external packages inside frontend src
        if (!args.path.startsWith(".") && !path.isAbsolute(args.path)) {
          return {
            errors: [
              {
                text: `OFFLINE GUARD: unapproved bare import "${args.path}" from ${args.importer || "<stdin>"}`,
              },
            ],
          };
        }

        const resolvedBase = path.resolve(args.resolveDir, args.path);
        const canonicalKey = toApprovedSrcKey(resolvedBase);

        // Enforce exact canonical path verification BEFORE any mock substitution
        if (!canonicalKey) {
          return {
            errors: [
              {
                text: `OFFLINE GUARD: relative import escapes frontend/src: "${args.path}" -> "${resolvedBase}"`,
              },
            ],
          };
        }

        if (mockApiClient && APPROVED_CANONICAL_MOCK_MAP.has(canonicalKey)) {
          return {
            path: APPROVED_CANONICAL_MOCK_MAP.get(canonicalKey),
            namespace: "ac02-virtual",
          };
        }

        if (!APPROVED_SRC_FILES.has(canonicalKey)) {
          return {
            errors: [
              {
                text: `OFFLINE GUARD: unapproved canonical source import "${args.path}" (canonical key: "${canonicalKey}")`,
              },
            ],
          };
        }

        return null;
      });

      build.onLoad({ filter: /.*/, namespace: "ac02-virtual" }, (args) => {
        switch (args.path) {
          case "react-harness":
            return { contents: VIRTUAL_REACT_HARNESS, loader: "js", resolveDir: repoFrontend };
          case "mock-api-client":
            return { contents: VIRTUAL_MOCK_API_CLIENT, loader: "js", resolveDir: repoFrontend };
          case "mock-auth-context":
            return { contents: VIRTUAL_MOCK_AUTH, loader: "js", resolveDir: repoFrontend };
          case "mock-internal-ui":
            return { contents: VIRTUAL_MOCK_INTERNAL_UI, loader: "js", resolveDir: repoFrontend };
          case "mock-ui-primitives":
            return { contents: VIRTUAL_MOCK_UI_PRIMITIVES, loader: "js", resolveDir: repoFrontend };
          case "router-stub":
            return { contents: VIRTUAL_ROUTER_STUB, loader: "js", resolveDir: repoFrontend };
          default:
            return { errors: [{ text: `Unknown virtual harness module: ${args.path}` }] };
        }
      });
    },
  };
}

async function buildInMemoryEsm(stdinContents, { mockApiClient }) {
  const result = await esbuildBuild({
    stdin: {
      contents: stdinContents,
      resolveDir: repoFrontend,
      loader: "ts",
    },
    bundle: true,
    write: false,
    format: "esm",
    platform: "neutral",
    mainFields: ["module", "main"],
    jsx: "automatic",
    define: {
      "import.meta.env.VITE_API_BASE_URL": '"/api/v1"',
    },
    plugins: [createOfflineAllowlistPlugin({ mockApiClient })],
  });

  assert.equal(result.outputFiles.length, 1, "Expected exactly 1 in-memory bundle output");
  const code = result.outputFiles[0].text;
  const dataUrl = `data:text/javascript;base64,${Buffer.from(code, "utf8").toString("base64")}`;
  return import(dataUrl);
}

// Compile ACTUAL source files in memory (zero temp files on disk)
const appBundle = await buildInMemoryEsm(
  `
    export * from "./src/services/mlService.ts";
    export { ApiClientError } from "./src/types/api.ts";
    export { MlPredictionPage } from "./src/features/ml/pages/MlPredictionPage.tsx";
    export { MlBenchmarksDiagnosticsPage } from "./src/features/ml/pages/MlBenchmarksDiagnosticsPage.tsx";
    export { mountComponent } from "virtual:react-harness";
    export { mockTransport, apiRequest as mockApiRequest } from "virtual:mock-api-client";
    export { mockAuth } from "virtual:mock-auth-context";
    export { mockToasts } from "virtual:mock-internal-ui";
  `,
  { mockApiClient: true }
);

// Independent bundle wiring ACTUAL `mlService.ts` directly to ACTUAL `apiClient.ts`
const realApiClientBundle = await buildInMemoryEsm(
  `
    export * from "./src/services/mlService.ts";
    export { ApiClientError } from "./src/types/api.ts";
  `,
  { mockApiClient: false }
);

// ============================================================================
// 4. Post-Build Runtime Module._load Strict Allowlist
// ============================================================================
const originalModuleLoad = Module._load;
Module._load = function guardedModuleLoad(request, parent, isMain) {
  const normalized = normalizeNodeModuleName(String(request));
  if (!APPROVED_NODE_BUILTINS.has(normalized)) {
    throw new Error(`OFFLINE GUARD VIOLATION: runtime load of unapproved module "${request}"`);
  }
  return originalModuleLoad.call(this, request, parent, isMain);
};

// ============================================================================
// 5. Synthetic Fixtures & Test Runner
// ============================================================================
function createPredictionResponseFixture(mode) {
  return {
    status: "OK",
    evidence_class: "MODEL_PREDICTION",
    model_info: {
      model_version: "2.0.0",
      prediction_mode: mode,
    },
    predictions: {
      predicted_conversions: 18.5,
      conversions_error_band_rmse: 2.1,
      predicted_roas: 3.45,
      roas_error_band_rmse: 0.42,
      derived_revenue: 621.0,
      derived_cpa: 9.73,
    },
    warnings: [],
    limitations: ["Synthetic offline unit test fixture."],
    reliability_diagnostics: null,
    local_explanation: null,
  };
}

const LAG_FIELDS = [
  { key: "conversions_lag1", inputId: "mip-lag-conv1" },
  { key: "roas_lag1", inputId: "mip-lag-roas1" },
  { key: "ctr_lag1", inputId: "mip-lag-ctr1" },
  { key: "spend_lag1", inputId: "mip-lag-spend1" },
  { key: "conversions_roll4_mean", inputId: "mip-lag-conv4" },
  { key: "roas_roll4_mean", inputId: "mip-lag-roas4" },
];

const BASE_VALID_REQ = {
  funnel: "BOFU",
  retargeting: "Dynamic",
  audience: "Custom",
  creative: "High",
  spend: 180.5,
  prediction_mode: "next_week_forecast",
};

const VALID_RAW_LAGS = {
  conversions_lag1: "12",
  roas_lag1: "3.2",
  ctr_lag1: "2.5",
  spend_lag1: "175",
  conversions_roll4_mean: "11.4",
  roas_roll4_mean: "3.1",
};

const results = [];
async function runTest(id, name, fn) {
  appBundle.mockTransport.reset();
  appBundle.mockToasts.reset();
  try {
    await fn();
    assert.equal(forbiddenFetchCalls, 0, "globalThis.fetch must remain untouched (0 calls)");
    results.push({ id, name, pass: true });
    console.log(`[PASS] ${id}: ${name}`);
  } catch (err) {
    results.push({ id, name, pass: false, error: err?.message ?? String(err) });
    console.error(`[FAIL] ${id}: ${name}\n   -> ${err?.stack ?? err}`);
  }
}

// ============================================================================
// UNIT 2 TESTS (T01-T04): Standalone Manual Lag Inputs & Baseline Spend Checks
// ============================================================================
await runTest(
  "T01-LAG-ALL6-INVALID",
  "All 6 lag_inputs reject blank, whitespace, invalid strings, non-finite, negative, negative underflow, and signed-zero before transport",
  async () => {
    const { parseManualLagInputs, validatePredictionRequest, mlService, ApiClientError } = appBundle;

    const invalidCases = [
      { label: "blank", value: "", expectNegativeMsg: false },
      { label: "whitespace", value: "   ", expectNegativeMsg: false },
      { label: "alpha", value: "abc", expectNegativeMsg: false },
      { label: "hex", value: "0x10", expectNegativeMsg: false },
      { label: "NaN string", value: "NaN", expectNegativeMsg: false },
      { label: "Infinity string", value: "Infinity", expectNegativeMsg: false },
      { label: "-Infinity string", value: "-Infinity", expectNegativeMsg: false },
      { label: "overflow string", value: "1e500", expectNegativeMsg: false },
      { label: "numeric NaN", value: Number.NaN, expectNegativeMsg: false },
      { label: "numeric Infinity", value: Number.POSITIVE_INFINITY, expectNegativeMsg: false },
      { label: "negative integer", value: "-1", expectNegativeMsg: true },
      { label: "negative decimal", value: "-0.01", expectNegativeMsg: true },
      { label: "negative underflow -1e-324", value: "-1e-324", expectNegativeMsg: true },
      { label: "negative underflow -1e-400", value: "-1e-400", expectNegativeMsg: true },
      { label: "signed-zero string -0", value: "-0", expectNegativeMsg: false },
      { label: "signed-zero string -0.0", value: "-0.0", expectNegativeMsg: false },
      { label: "signed-zero scientific -0e0", value: "-0e0", expectNegativeMsg: false },
      { label: "numeric -0", value: -0, expectNegativeMsg: false },
    ];

    for (const field of LAG_FIELDS) {
      for (const tc of invalidCases) {
        const raw = { ...VALID_RAW_LAGS, [field.key]: tc.value };
        const parsedLags = parseManualLagInputs(raw);
        const req = { ...BASE_VALID_REQ, lag_inputs: parsedLags };

        const msg = validatePredictionRequest(req, { includeLagInputs: true });
        assert.ok(
          typeof msg === "string" && msg.length > 0,
          `Expected validation rejection for ${field.key} = ${tc.label} (${String(tc.value)})`
        );

        if (tc.expectNegativeMsg) {
          assert.ok(
            msg.includes("không âm") || msg.includes("0 đến 100"),
            `Expected negative-value rejection for ${field.key} = ${tc.label}, got: ${msg}`
          );
          assert.ok(
            parsedLags[field.key] < 0,
            `Expected strictly negative parsed value for ${field.key} = ${tc.label}, got: ${parsedLags[field.key]}`
          );
        }

        await assert.rejects(
          () => mlService.predictCampaignOutcomes(req),
          (err) => err instanceof ApiClientError && err.status === 400 && err.code === "VALIDATION_ERROR"
        );
      }

      // Direct numeric -0 passed straight into validatePredictionRequest (bypassing parser)
      const directNegZeroReq = {
        ...BASE_VALID_REQ,
        lag_inputs: {
          conversions_lag1: 1,
          roas_lag1: 1,
          ctr_lag1: 1,
          spend_lag1: 1,
          conversions_roll4_mean: 1,
          roas_roll4_mean: 1,
          [field.key]: -0,
        },
      };
      const directMsg = validatePredictionRequest(directNegZeroReq, { includeLagInputs: true });
      assert.ok(
        typeof directMsg === "string" && directMsg.includes("-0"),
        `Expected direct numeric -0 rejection for ${field.key}, got: ${directMsg}`
      );
      await assert.rejects(
        () => realApiClientBundle.mlService.predictCampaignOutcomes(directNegZeroReq),
        (err) => err instanceof realApiClientBundle.ApiClientError && err.status === 400
      );
    }

    // ctr_lag1 upper bound > 100
    const ctrOver100 = {
      ...BASE_VALID_REQ,
      lag_inputs: parseManualLagInputs({ ...VALID_RAW_LAGS, ctr_lag1: "100.01" }),
    };
    assert.ok(
      validatePredictionRequest(ctrOver100, { includeLagInputs: true })?.includes("0 đến 100"),
      "ctr_lag1 > 100 must be rejected"
    );

    assert.equal(appBundle.mockTransport.calls.length, 0, "Zero transport calls allowed for invalid lag_inputs");
  }
);

await runTest(
  "T02-LAG-VALID-ZERO-AND-UI-FORM",
  "All 6 lag_inputs accept valid zero ('0', '0.0', 0) and MlPredictionPage blocks invalid manual lags before transport",
  async () => {
    const {
      parseManualLagInputs,
      validatePredictionRequest,
      mountComponent,
      MlPredictionPage,
      mockTransport,
    } = appBundle;

    for (const zeroRep of ["0", "0.0", 0]) {
      const parsed = parseManualLagInputs({
        conversions_lag1: zeroRep,
        roas_lag1: zeroRep,
        ctr_lag1: zeroRep,
        spend_lag1: zeroRep,
        conversions_roll4_mean: zeroRep,
        roas_roll4_mean: zeroRep,
      });
      for (const f of LAG_FIELDS) {
        assert.ok(Object.is(parsed[f.key], 0), `${f.key} must parse ${String(zeroRep)} to +0`);
      }
      assert.equal(
        validatePredictionRequest({ ...BASE_VALID_REQ, lag_inputs: parsed }, { includeLagInputs: true }),
        null,
        `Valid zero (${String(zeroRep)}) must pass validation`
      );
    }

    mockTransport.setHandler(async (req) => createPredictionResponseFixture(req.body.prediction_mode));
    const mounted = mountComponent(MlPredictionPage);
    try {
      mounted.changeInput("mip-ml-mode", "next_week_forecast");
      mounted.changeInput("mip-ml-spend", "180.50");
      mounted.changeCheckbox("mip-ml-manual-lags", true);

      // Blank lag_inputs -> blocked by MlPredictionPage handleSubmit before transport
      await mounted.submitForm();
      assert.equal(mockTransport.calls.length, 0, "Blank manual lags must not invoke transport");
      assert.ok(
        mounted.text().includes("bắt buộc là số hữu hạn hợp lệ"),
        "Validation error banner must render for blank lag input"
      );

      // Negative underflow "-1e-324" in spend_lag1 -> blocked as negative
      mounted.changeInput("mip-lag-conv1", "0");
      mounted.changeInput("mip-lag-roas1", "0.0");
      mounted.changeInput("mip-lag-ctr1", "0");
      mounted.changeInput("mip-lag-spend1", "-1e-324");
      mounted.changeInput("mip-lag-conv4", "0");
      mounted.changeInput("mip-lag-roas4", "0");
      await mounted.submitForm();
      assert.equal(mockTransport.calls.length, 0, "Negative underflow -1e-324 must not invoke transport");
      assert.ok(
        mounted.text().includes("phải là số không âm"),
        "Negative underflow must surface negative validation message"
      );

      // Signed-zero "-0" in ctr_lag1 -> blocked before transport
      mounted.changeInput("mip-lag-spend1", "0");
      mounted.changeInput("mip-lag-ctr1", "-0");
      await mounted.submitForm();
      assert.equal(mockTransport.calls.length, 0, "Signed-zero -0 must not invoke transport");

      // Valid zeros ("0" / "0.0") across all 6 fields -> succeeds and sends exact numeric +0 payload
      mounted.changeInput("mip-lag-ctr1", "0.0");
      await mounted.submitForm();
      assert.equal(mockTransport.calls.length, 1, "Valid zero manual lags must submit exactly once");
      assert.equal(mockTransport.calls[0].path, "/ml/predictions");
      assert.equal(mockTransport.calls[0].method, "POST");
      assert.deepEqual(mockTransport.calls[0].body.lag_inputs, {
        conversions_lag1: 0,
        roas_lag1: 0,
        ctr_lag1: 0,
        spend_lag1: 0,
        conversions_roll4_mean: 0,
        roas_roll4_mean: 0,
      });
    } finally {
      mounted.unmount();
    }
  }
);

await runTest(
  "T03-SPEND-NATIVE-VS-SYNTHETIC",
  "Restore native <form> validation (no noValidate) and distinguish native browser constraints (0.001, 10.005) from synthetic/service checks",
  async () => {
    const { mountComponent, MlPredictionPage, validatePredictionRequest, mockTransport } = appBundle;

    const mounted = mountComponent(MlPredictionPage);
    try {
      const forms = mounted.findAll((n) => n.type === "form");
      assert.equal(forms.length, 1, "MlPredictionPage must render exactly one <form>");
      const form = forms[0];

      // [NATIVE BROWSER CONSTRAINT CONTRACT — F1]
      assert.equal(
        form.props.noValidate,
        undefined,
        "F1: <form> must NOT set noValidate so native HTML5 constraint validation remains active"
      );

      const spendEl = mounted.findById("mip-ml-spend");
      assert.ok(spendEl, "Spend input (#mip-ml-spend) must be rendered");
      assert.equal(spendEl.props.type, "number");
      assert.equal(spendEl.props.min, "0.01");
      assert.equal(spendEl.props.step, "0.01");
      assert.equal(spendEl.props.required, true);

      const minVal = Number(spendEl.props.min); // 0.01
      const stepVal = Number(spendEl.props.step); // 0.01
      assert.ok(
        0.001 < minVal,
        "Native browser constraint: spend=0.001 triggers validity.rangeUnderflow (< min=0.01)"
      );
      const stepSteps = Math.round(((10.005 - minVal) / stepVal) * 1e6) / 1e6;
      assert.ok(
        !Number.isInteger(stepSteps),
        "Native browser constraint: spend=10.005 triggers validity.stepMismatch against step=0.01"
      );

      // [SYNTHETIC DOM / SERVICE VALIDATION LAYER]
      for (const badSpend of ["", "   ", "0", "-0", "-5", "-1e-324", "NaN", "Infinity"]) {
        mounted.changeInput("mip-ml-spend", badSpend);
        await mounted.submitForm();
      }
      assert.equal(
        mockTransport.calls.length,
        0,
        "Synthetic/service layer must reject blank, zero, negative, underflow, signed-zero, and non-finite spend"
      );

      assert.equal(
        validatePredictionRequest({
          ...BASE_VALID_REQ,
          prediction_mode: "configuration_estimate",
          spend: 0.001,
        }),
        null,
        "Service layer allows positive finite spend=0.001; min=0.01 enforcement relies on native browser constraint validation"
      );
      assert.equal(
        validatePredictionRequest({
          ...BASE_VALID_REQ,
          prediction_mode: "configuration_estimate",
          spend: 10.005,
        }),
        null,
        "Service layer allows positive finite spend=10.005; step=0.01 enforcement relies on native browser constraint validation"
      );
    } finally {
      mounted.unmount();
    }
  }
);

await runTest(
  "T04-NON-MANUAL-MODES-CONTRACT",
  "configuration_estimate and next_week_forecast (manual lags OFF) preserve exact payload contracts",
  async () => {
    const { mountComponent, MlPredictionPage, mockTransport } = appBundle;
    mockTransport.setHandler(async (req) => createPredictionResponseFixture(req.body.prediction_mode));

    const mounted = mountComponent(MlPredictionPage);
    try {
      mounted.changeInput("mip-ml-spend", "150.25");
      await mounted.submitForm();
      assert.equal(mockTransport.calls.length, 1);
      assert.equal(mockTransport.calls[0].path, "/ml/predictions");
      assert.equal(mockTransport.calls[0].method, "POST");
      assert.deepEqual(mockTransport.calls[0].body, {
        funnel: "BOFU",
        retargeting: "Dynamic",
        audience: "Custom",
        creative: "High",
        spend: 150.25,
        prediction_mode: "configuration_estimate",
      });
      assert.equal("lag_inputs" in mockTransport.calls[0].body, false);
      assert.equal("audience_size" in mockTransport.calls[0].body, false);

      mounted.changeInput("mip-ml-mode", "next_week_forecast");
      mounted.changeInput("mip-ml-spend", "200");
      mounted.changeInput("mip-ml-aud-size", "1000");
      await mounted.submitForm();
      assert.equal(mockTransport.calls.length, 2);
      assert.deepEqual(mockTransport.calls[1].body, {
        funnel: "BOFU",
        retargeting: "Dynamic",
        audience: "Custom",
        creative: "High",
        spend: 200,
        audience_size: 1000,
        prediction_mode: "next_week_forecast",
      });
      assert.equal(
        "lag_inputs" in mockTransport.calls[1].body,
        false,
        "lag_inputs must remain omitted when provideManualLags is false"
      );
    } finally {
      mounted.unmount();
    }
  }
);

// ============================================================================
// UNIT 3 TESTS (T05-T06): Benchmark Lock, Strict 2-Route Guard & Diagnostics Lifecycle
// ============================================================================
function createDiagnosticsFixture() {
  return {
    multi_horizon_evaluation: {
      horizons: {
        "1_week": {
          evaluation_classification: "Out-of-sample Temporal Rolling (Synthetic Fixture)",
          aggregation_window: "1 week",
          evaluated_configurations_count: 36,
          evaluated_observations_count: 432,
          prediction_target: "Weekly Conversions & ROAS",
          conversions: {
            ridge_v2: { mae: 1.42, rmse: 2.05, r2: 0.81, wape_pct: 9.4 },
            baseline_naive: { mae: 2.95, rmse: 3.88, r2: 0.44, wape_pct: 19.2 },
          },
          roas: {
            ridge_v2: { mae: 0.28, rmse: 0.41, r2: 0.76, wape_pct: 8.1 },
          },
        },
      },
    },
    poisson_experiment: {
      production_governance_decision: {
        active_production_model_version: "2.0.0",
        rationale: "Keep Ridge v2.0.0 active (synthetic offline test fixture).",
      },
    },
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

const BENCHMARK_ENDPOINT_ALIASES = [
  "/ml/benchmark",
  "/api/v1/ml/benchmark",
  "/ml/benchmarks",
  "/api/v1/ml/benchmarks",
];

function extractStaticStringsFromAstNode(node) {
  if (!node) return [];
  if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
    return [node.text];
  }
  if (ts.isTemplateExpression(node)) {
    let combined = node.head.text;
    const parts = [node.head.text];
    for (const span of node.templateSpans) {
      const inner = extractStaticStringsFromAstNode(span.expression);
      combined += inner.join("") + span.literal.text;
      parts.push(...inner, span.literal.text);
    }
    parts.push(combined);
    return parts;
  }
  if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.PlusToken) {
    const left = extractStaticStringsFromAstNode(node.left);
    const right = extractStaticStringsFromAstNode(node.right);
    const merged = left.length > 0 && right.length > 0 ? [left.join("") + right.join("")] : [];
    return [...left, ...right, ...merged];
  }
  if (
    ts.isParenthesizedExpression(node) ||
    ts.isAsExpression(node) ||
    ts.isTypeAssertionExpression(node) ||
    (typeof ts.isSatisfiesExpression === "function" && ts.isSatisfiesExpression(node))
  ) {
    return extractStaticStringsFromAstNode(node.expression);
  }
  return [];
}

function getAstCalleeName(expr) {
  if (ts.isIdentifier(expr)) return expr.text;
  if (ts.isPropertyAccessExpression(expr)) {
    const parent = getAstCalleeName(expr.expression);
    return parent ? `${parent}.${expr.name.text}` : expr.name.text;
  }
  return "";
}

function normalizeCandidateEndpointPath(raw) {
  return String(raw).trim().split("?")[0].replace(/\/+$/, "").toLowerCase();
}

function matchBenchmarkAlias(raw) {
  const normalized = normalizeCandidateEndpointPath(raw);
  for (const alias of BENCHMARK_ENDPOINT_ALIASES) {
    if (normalized === alias || normalized.endsWith(alias)) {
      return alias;
    }
  }
  return null;
}

function analyzeSourceCallsWithAst(filePath, scriptKind) {
  const sourceText = fs.readFileSync(filePath, "utf8");
  const sourceFile = ts.createSourceFile(filePath, sourceText, ts.ScriptTarget.Latest, true, scriptKind);
  const calls = [];
  const enclosingMethodStack = [];

  function visit(node) {
    const isNamedMethod = ts.isMethodDeclaration(node) && node.name;
    const isNamedFn = ts.isFunctionDeclaration(node) && node.name;
    if (isNamedMethod) {
      enclosingMethodStack.push(node.name.getText(sourceFile));
    } else if (isNamedFn) {
      enclosingMethodStack.push(node.name.text);
    }

    if (ts.isCallExpression(node)) {
      const callee = getAstCalleeName(node.expression);
      const argStrings = [];
      for (const arg of node.arguments) {
        argStrings.push(...extractStaticStringsFromAstNode(arg));
      }
      const matchedAliases = [];
      for (const s of argStrings) {
        const alias = matchBenchmarkAlias(s);
        if (alias && !matchedAliases.includes(alias)) {
          matchedAliases.push(alias);
        }
      }
      calls.push({
        callee,
        argStrings,
        matchedAliases,
        enclosingMethod: enclosingMethodStack[enclosingMethodStack.length - 1] ?? null,
      });
    }

    ts.forEachChild(node, visit);

    if (isNamedMethod || isNamedFn) {
      enclosingMethodStack.pop();
    }
  }

  visit(sourceFile);
  return { sourceFile, calls };
}

await runTest(
  "T05-BENCHMARKS-LOCK-AND-ALIASES",
  "Benchmarks lock rejects fail-closed (403) before transport, strict 2-route transport rejects all 4 aliases, and TypeScript AST analysis verifies mlService.ts & MlBenchmarksDiagnosticsPage.tsx",
  async () => {
    const {
      ML_BENCHMARKS_FRONTEND_LOCKED,
      ML_BENCHMARKS_LOCK_REASON,
      mlService,
      ApiClientError,
      mockTransport,
      mockApiRequest,
    } = appBundle;

    assert.equal(ML_BENCHMARKS_FRONTEND_LOCKED, true, "ML_BENCHMARKS_FRONTEND_LOCKED must be true");
    assert.ok(
      ML_BENCHMARKS_LOCK_REASON.includes("/api/v1/ml/benchmarks"),
      "Lock reason must identify /api/v1/ml/benchmarks"
    );
    assert.ok(
      ML_BENCHMARKS_LOCK_REASON.includes("không thay thế cơ chế kiểm soát từ Backend"),
      "Lock reason must state Frontend lock does not replace Backend enforcement"
    );

    // 1. Fail-closed before reaching transport (mocked transport bundle)
    const ac = new AbortController();
    await assert.rejects(
      () => mlService.getBenchmarks(ac.signal),
      (err) =>
        err instanceof ApiClientError &&
        err.status === 403 &&
        err.code === "BENCHMARKS_LOCKED_FRONTEND" &&
        err.isTransient === false
    );
    assert.equal(mockTransport.calls.length, 0, "0 transport calls allowed when getBenchmarks() is locked");

    // 2. Fail-closed through real apiClient.ts bundle (0 globalThis.fetch calls)
    await assert.rejects(
      () => realApiClientBundle.mlService.getBenchmarks(ac.signal),
      (err) =>
        err instanceof realApiClientBundle.ApiClientError &&
        err.status === 403 &&
        err.code === "BENCHMARKS_LOCKED_FRONTEND"
    );
    assert.equal(forbiddenFetchCalls, 0, "0 fetch calls allowed through real apiClient.ts");

    // 3. Verify strict 2-route mock transport rejects ALL 4 benchmark aliases + other unauthorized routes
    for (const alias of BENCHMARK_ENDPOINT_ALIASES) {
      for (const method of ["GET", "POST"]) {
        await assert.rejects(
          () => mockApiRequest(alias, { method }),
          /OFFLINE GUARD VIOLATION: unauthorized transport route/,
          `Strict 2-route transport must reject ${method} ${alias}`
        );
      }
    }
    for (const bad of [
      { path: "/ml/registry", method: "GET" },
      { path: "/ml/predictions", method: "GET" },
      { path: "/ml/diagnostics", method: "POST" },
    ]) {
      await assert.rejects(
        () => mockApiRequest(bad.path, { method: bad.method }),
        /OFFLINE GUARD VIOLATION: unauthorized transport route/
      );
    }
    assert.equal(mockTransport.calls.length, 0, "Unauthorized routes must be rejected before recording calls");

    // 4. TypeScript AST call-expression analysis on ACTUAL disk source files (comments ignored)
    const mlServicePath = path.join(srcRoot, "services", "mlService.ts");
    const benchPagePath = path.join(srcRoot, "features", "ml", "pages", "MlBenchmarksDiagnosticsPage.tsx");

    const mlServiceAst = analyzeSourceCallsWithAst(mlServicePath, ts.ScriptKind.TS);
    const mlServiceBenchmarkCalls = mlServiceAst.calls.filter((c) => c.matchedAliases.length > 0);
    assert.equal(
      mlServiceBenchmarkCalls.length,
      1,
      `mlService.ts must contain exactly 1 benchmark call expression, found ${mlServiceBenchmarkCalls.length}`
    );
    assert.equal(mlServiceBenchmarkCalls[0].callee, "apiRequest");
    assert.equal(mlServiceBenchmarkCalls[0].enclosingMethod, "getBenchmarks");
    assert.deepEqual(mlServiceBenchmarkCalls[0].matchedAliases, ["/ml/benchmarks"]);

    // Verify AST structure of ML_BENCHMARKS_FRONTEND_LOCKED = true and fail-closed guard at top of getBenchmarks()
    let foundLockConstTrue = false;
    let foundGuardedGetBenchmarks = false;
    function inspectMlServiceDeclarations(node) {
      if (
        ts.isVariableDeclaration(node) &&
        ts.isIdentifier(node.name) &&
        node.name.text === "ML_BENCHMARKS_FRONTEND_LOCKED" &&
        node.initializer?.kind === ts.SyntaxKind.TrueKeyword
      ) {
        foundLockConstTrue = true;
      }
      if (
        ts.isMethodDeclaration(node) &&
        node.name &&
        node.name.getText(mlServiceAst.sourceFile) === "getBenchmarks" &&
        node.body &&
        node.body.statements.length >= 2
      ) {
        const firstStmt = node.body.statements[0];
        if (
          ts.isIfStatement(firstStmt) &&
          ts.isIdentifier(firstStmt.expression) &&
          firstStmt.expression.text === "ML_BENCHMARKS_FRONTEND_LOCKED"
        ) {
          const thenStmts = ts.isBlock(firstStmt.thenStatement)
            ? firstStmt.thenStatement.statements
            : [firstStmt.thenStatement];
          if (thenStmts.some((stmt) => ts.isThrowStatement(stmt))) {
            foundGuardedGetBenchmarks = true;
          }
        }
      }
      ts.forEachChild(node, inspectMlServiceDeclarations);
    }
    inspectMlServiceDeclarations(mlServiceAst.sourceFile);
    assert.equal(foundLockConstTrue, true, "AST must verify ML_BENCHMARKS_FRONTEND_LOCKED is initialized to true");
    assert.equal(
      foundGuardedGetBenchmarks,
      true,
      "AST must verify getBenchmarks() first statement fails closed when ML_BENCHMARKS_FRONTEND_LOCKED is true"
    );

    const benchPageAst = analyzeSourceCallsWithAst(benchPagePath, ts.ScriptKind.TSX);
    const pageGetBenchCalls = benchPageAst.calls.filter(
      (c) => c.callee === "getBenchmarks" || c.callee.endsWith(".getBenchmarks")
    );
    assert.equal(
      pageGetBenchCalls.length,
      0,
      "AST: MlBenchmarksDiagnosticsPage.tsx must have ZERO getBenchmarks() call expressions"
    );
    const pageBenchmarkAliasCalls = benchPageAst.calls.filter((c) => c.matchedAliases.length > 0);
    assert.equal(
      pageBenchmarkAliasCalls.length,
      0,
      "AST: MlBenchmarksDiagnosticsPage.tsx must have ZERO call expressions referencing any of the 4 benchmark aliases"
    );
    const pageDiagnosticsCalls = benchPageAst.calls.filter(
      (c) => c.callee === "mlService.getDiagnostics"
    );
    assert.ok(
      pageDiagnosticsCalls.length >= 1,
      "AST: MlBenchmarksDiagnosticsPage.tsx must preserve mlService.getDiagnostics() call"
    );
  }
);

await runTest(
  "T06-DIAGNOSTICS-LIFECYCLE-AND-ABORT",
  "MlBenchmarksDiagnosticsPage runs Diagnostics mount, refresh, retry, error state, and AbortController cancellation with 0 benchmark calls",
  async () => {
    const {
      mountComponent,
      MlBenchmarksDiagnosticsPage,
      mockTransport,
      ApiClientError,
      ML_BENCHMARKS_LOCK_REASON,
    } = appBundle;

    const pendingRequests = [];
    mockTransport.setHandler((record) => {
      const deferred = createDeferred();
      pendingRequests.push({ record, deferred });
      return deferred.promise;
    });

    const mounted = mountComponent(MlBenchmarksDiagnosticsPage);
    try {
      assert.equal(mockTransport.calls.length, 1, "Mount must emit exactly 1 Diagnostics request");
      assert.equal(mockTransport.calls[0].path, "/ml/diagnostics");
      assert.equal(mockTransport.calls[0].method, "GET");
      assert.ok(mockTransport.calls[0].signal instanceof AbortSignal, "Mount request must pass AbortSignal");
      assert.equal(mockTransport.calls[0].signal.aborted, false);

      const benchTab = mounted.findAll((n) => n.props?.["data-tab-id"] === "benchmarks")[0];
      const verdictsTab = mounted.findAll((n) => n.props?.["data-tab-id"] === "verdicts")[0];
      assert.ok(benchTab && verdictsTab, "Both locked Benchmarks and Candidate Verdicts tabs must render");
      assert.ok(mounted.textOf(benchTab).includes(ML_BENCHMARKS_LOCK_REASON));
      assert.ok(mounted.textOf(verdictsTab).includes(ML_BENCHMARKS_LOCK_REASON));
      assert.equal(
        mounted.findAll((n) => n.type === "table").length,
        0,
        "No fabricated benchmark tables may render while diagnostics is loading and benchmarks is locked"
      );

      // Refresh while req #1 is still in flight -> aborts req #1 & issues req #2
      mounted.clickButton("Làm mới Diagnostics");
      assert.equal(
        pendingRequests[0].record.signal.aborted,
        true,
        "Refreshing must abort the previous in-flight Diagnostics AbortController"
      );
      assert.equal(mockTransport.calls.length, 2, "Refresh must issue a second Diagnostics request");
      assert.equal(mockTransport.calls[1].path, "/ml/diagnostics");
      assert.equal(mockTransport.calls[1].signal.aborted, false);

      // Late resolution of aborted req #1 must be ignored cleanly
      pendingRequests[0].deferred.resolve({ data: createDiagnosticsFixture() });
      await mounted.flushAsync();
      assert.equal(
        mounted.findAll((n) => n.type === "table").length,
        0,
        "Late response from aborted req #1 must not overwrite loading state for req #2"
      );

      // Error state on req #2 (HTTP 503 MODEL_UNAVAILABLE) -> renders MlErrorBanner + Retry button
      pendingRequests[1].deferred.reject(
        new ApiClientError({
          message: "Raw CSV missing in container",
          status: 503,
          code: "SERVICE_UNAVAILABLE",
          requestId: "req-diag-503",
          isTransient: true,
        })
      );
      await mounted.flushAsync();
      assert.ok(
        mounted.text().includes("HTTP 503 MODEL_UNAVAILABLE"),
        "Error banner must surface HTTP 503 MODEL_UNAVAILABLE state"
      );
      assert.ok(mounted.findButton("Thử lại"), "Error banner must expose Retry ('Thử lại') button");

      // Retry button -> issues req #3 (Diagnostics only) and renders Diagnostics table on success
      mounted.clickButton("Thử lại");
      assert.equal(mockTransport.calls.length, 3, "Retry must issue a third Diagnostics request");
      assert.equal(mockTransport.calls[2].path, "/ml/diagnostics");

      pendingRequests[2].deferred.resolve({ data: createDiagnosticsFixture() });
      await mounted.flushAsync();
      const pageText = mounted.text();
      assert.ok(pageText.includes("ridge_v2"), "Diagnostics metric row must render after retry succeeds");
      assert.ok(
        pageText.includes("Keep Ridge v2.0.0 active"),
        "Poisson governance rationale must render from Diagnostics response"
      );
      assert.equal(
        mounted.findAll((n) => n.type === "table").length,
        1,
        "Only the Diagnostics horizon table should render (zero fabricated benchmark tables)"
      );

      // Trigger refresh #4 (kept pending) then unmount -> aborts req #4 AbortController
      mounted.clickButton("Làm mới Diagnostics");
      assert.equal(mockTransport.calls.length, 4);
      assert.equal(pendingRequests[3].record.signal.aborted, false);

      mounted.unmount();
      assert.equal(
        pendingRequests[3].record.signal.aborted,
        true,
        "Unmounting MlBenchmarksDiagnosticsPage must abort in-flight Diagnostics request"
      );

      assert.ok(
        mockTransport.calls.every((c) => c.path === "/ml/diagnostics" && c.method === "GET"),
        "Every transport call during Diagnostics lifecycle must be GET /ml/diagnostics only"
      );
    } finally {
      mounted.unmount();
    }
  }
);

// ============================================================================
// 6. Summary & Exit Code
// ============================================================================
const passed = results.filter((r) => r.pass).length;
const failed = results.length - passed;
console.log(`\nAC02 Offline Verification Summary: ${passed}/${results.length} test cases passed, ${failed} failed.`);
console.log(`Forbidden network fetch() calls observed: ${forbiddenFetchCalls}`);

if (failed > 0 || forbiddenFetchCalls > 0) {
  process.exit(1);
}
