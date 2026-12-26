/**
 * NTX-FE-AC02 Wave 4A Offline Contract & Row Validation Harness
 *
 * - Compiles ACTUAL `dashboardService.ts`, `crmService.ts`, and `analyticsService.ts` in memory
 *   using local `frontend/node_modules/esbuild` + `typescript` (zero new dependencies).
 * - Enforces strict offline guards: global network traps, canonical import allowlist verified
 *   BEFORE mock substitution, strict mock transport rejecting benchmark/unexpected routes, and
 *   post-build `Module._load` non-network built-in allowlist.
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
// 1. Runtime Global Network Traps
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
// 2. Load Local Tooling & Canonical Import Allowlists
// ============================================================================
const esbuildEntry = path.join(repoFrontend, "node_modules", "esbuild", "lib", "main.js");
const tsEntry = path.join(repoFrontend, "node_modules", "typescript", "lib", "typescript.js");
if (!fs.existsSync(esbuildEntry) || !fs.existsSync(tsEntry)) {
  console.error("[FATAL] Local esbuild/typescript not found in frontend/node_modules.");
  process.exit(1);
}
const esbuildMod = await import(pathToFileURL(esbuildEntry).href);
const esbuildBuild = esbuildMod.build ?? esbuildMod.default?.build;
const tsMod = await import(pathToFileURL(tsEntry).href);
const ts = tsMod.default ?? tsMod;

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
  "services/dashboardService",
  "services/crmService",
  "services/analyticsService",
  "features/dashboard/useDashboardWidget",
  "features/dashboard/DashboardWidgetShell",
  "types/api",
  "types/auth",
  "types/dashboard",
  "types/crm",
  "types/analytics",
]);

const APPROVED_CANONICAL_MOCK_MAP = new Map([
  ["services/apiClient", "mock-api-client"],
  ["components/internal/InternalStates", "mock-internal-states"],
  ["components/ui/Primitives", "mock-ui-primitives"],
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
// 3. Strict Mock Transport (Blocks benchmarks & unexpected routes)
// ============================================================================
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

const ALLOWED_PREFIXES = [
  "/crm/",
  "/analytics/",
  "/datasets",
  "/ml/registry",
  "/admin/users",
  "/admin/audit-logs",
];

function isAllowedWave4ARoute(rawPath) {
  const clean = String(rawPath ?? "").split("?")[0].toLowerCase();
  if (clean.includes("benchmark")) return false;
  return ALLOWED_PREFIXES.some((prefix) => clean === prefix || clean.startsWith(prefix));
}

export async function apiRequest(path, options = {}) {
  const method = String(options.method ?? "GET").toUpperCase();
  if (!isAllowedWave4ARoute(path)) {
    throw new Error("OFFLINE GUARD VIOLATION: unauthorized Wave 4A route " + method + " " + String(path));
  }
  const record = {
    path,
    method,
    params: options.params,
    body: options.body,
    signal: options.signal ?? null,
  };
  mockTransport.calls.push(record);
  if (!mockTransport.handler) {
    throw new ApiClientError({
      message: "No mock handler configured for " + method + " " + path,
      status: 500,
      code: "MOCK_UNCONFIGURED",
      isTransient: false,
    });
  }
  return mockTransport.handler(record);
}
`;

const VIRTUAL_REACT_HARNESS = `
const FRAGMENT = Symbol("Fragment");

let activeRoot = null;
let activeComp = null;

function depsChanged(prev, next) {
  if (!prev || !next || prev.length !== next.length) return true;
  for (let i = 0; i < prev.length; i += 1) {
    if (!Object.is(prev[i], next[i])) return true;
  }
  return false;
}

function getHookSlot(kind, initFn) {
  if (!activeRoot || !activeComp) {
    throw new Error("Harness error: hook invoked outside active component render.");
  }
  const idx = activeComp.hookCursor;
  activeComp.hookCursor += 1;
  if (idx >= activeComp.hooks.length) {
    activeComp.hooks.push(initFn());
  }
  const slot = activeComp.hooks[idx];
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
  const root = activeRoot;
  const slot = getHookSlot("state", () => ({
    kind: "state",
    value: typeof initial === "function" ? initial() : initial,
  }));
  const setState = (updater) => {
    const next = typeof updater === "function" ? updater(slot.value) : updater;
    if (Object.is(next, slot.value)) return;
    slot.value = next;
    root.dirty = true;
    if (root.mounted && !root.rendering && !root.scheduled) {
      root.scheduled = true;
      queueMicrotask(() => {
        root.scheduled = false;
        if (root.mounted && root.dirty) {
          root.render();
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
    activeRoot.pendingEffects.push({ slot, effect, deps: deps ?? null });
  }
}

function expandNode(node, treePath) {
  if (node === null || node === undefined || typeof node === "boolean") return [];
  if (typeof node === "string" || typeof node === "number") return [String(node)];
  if (Array.isArray(node)) {
    const out = [];
    for (let i = 0; i < node.length; i += 1) {
      out.push(...expandNode(node[i], treePath + "." + i));
    }
    return out;
  }
  if (typeof node === "object" && "type" in node) {
    if (node.type === FRAGMENT) {
      return expandNode(node.props?.children, treePath + ".f");
    }
    if (typeof node.type === "function") {
      const compKey = treePath + ":" + (node.type.name || "anon");
      let compState = activeRoot.componentStates.get(compKey);
      if (!compState) {
        compState = { hooks: [], hookCursor: 0 };
        activeRoot.componentStates.set(compKey, compState);
      }
      compState.hookCursor = 0;
      const prevComp = activeComp;
      activeComp = compState;
      let rendered;
      try {
        rendered = node.type(node.props ?? {});
      } finally {
        activeComp = prevComp;
      }
      return expandNode(rendered, treePath + ".c");
    }
    if (typeof node.type === "string") {
      return [
        {
          type: node.type,
          props: node.props ?? {},
          children: expandNode(node.props?.children, treePath + ".e"),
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
    componentStates: new Map(),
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
        inst.pendingEffects = [];
        activeRoot = inst;
        activeComp = null;
        try {
          inst.tree = expandNode({ type: Component, props: initialProps }, "root");
        } finally {
          activeRoot = null;
          activeComp = null;
        }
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
    findIn(node, predicate) {
      return node ? collectNodes([node], predicate) : [];
    },
    text() {
      return collectText(inst.tree);
    },
    textOf(node) {
      return node ? collectText([node]) : "";
    },
    unmount() {
      inst.mounted = false;
      for (const compState of inst.componentStates.values()) {
        for (const slot of compState.hooks) {
          if (slot.kind === "effect" && typeof slot.cleanup === "function") {
            const fn = slot.cleanup;
            slot.cleanup = null;
            fn();
          }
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
  useState,
  useRef,
  useMemo,
  useCallback,
  useEffect,
};
`;

const VIRTUAL_ROUTER_STUB = `
import { createElement } from "virtual:react-harness";
export function Link({ to, children, ...rest }) {
  return createElement("a", { href: to, ...rest }, children);
}
`;

const VIRTUAL_INTERNAL_STATES = `
import { createElement } from "virtual:react-harness";
export function InlineFeedback({ variant, title, message }) {
  return createElement("div", { "data-feedback-variant": variant, role: "alert" }, title + " | " + message);
}
export function SkeletonBlock({ label }) {
  return createElement("div", { "data-skeleton": "true" }, label ?? "loading");
}
`;

const VIRTUAL_UI_PRIMITIVES = `
import { createElement } from "virtual:react-harness";
export function Badge({ variant, children }) {
  return createElement("span", { "data-badge": variant ?? "neutral" }, children);
}
`;

function createAllowlistPlugin() {
  return {
    name: "ac02-u4-offline-allowlist",
    setup(build) {
      build.onResolve({ filter: /.*/ }, (args) => {
        if (args.path.startsWith("virtual:")) {
          return { path: args.path.slice("virtual:".length), namespace: "u4-virtual" };
        }
        if (
          args.path === "react" ||
          args.path === "react/jsx-runtime" ||
          args.path === "react/jsx-dev-runtime"
        ) {
          return { path: "react-harness", namespace: "u4-virtual" };
        }
        if (args.path === "react-router-dom") {
          return { path: "router-stub", namespace: "u4-virtual" };
        }
        if (!args.path.startsWith(".") && !path.isAbsolute(args.path)) {
          return {
            errors: [{ text: `OFFLINE GUARD: unapproved bare import "${args.path}"` }],
          };
        }
        const resolvedBase = path.resolve(args.resolveDir, args.path);
        const canonicalKey = toApprovedSrcKey(resolvedBase);
        if (!canonicalKey) {
          return {
            errors: [{ text: `OFFLINE GUARD: import escapes frontend/src: "${args.path}"` }],
          };
        }
        if (APPROVED_CANONICAL_MOCK_MAP.has(canonicalKey)) {
          return { path: APPROVED_CANONICAL_MOCK_MAP.get(canonicalKey), namespace: "u4-virtual" };
        }
        if (!APPROVED_SRC_FILES.has(canonicalKey)) {
          return {
            errors: [{ text: `OFFLINE GUARD: unapproved canonical import "${canonicalKey}"` }],
          };
        }
        return null;
      });

      build.onLoad({ filter: /.*/, namespace: "u4-virtual" }, (args) => {
        switch (args.path) {
          case "mock-api-client":
            return { contents: VIRTUAL_MOCK_API_CLIENT, loader: "js", resolveDir: repoFrontend };
          case "react-harness":
            return { contents: VIRTUAL_REACT_HARNESS, loader: "js", resolveDir: repoFrontend };
          case "router-stub":
            return { contents: VIRTUAL_ROUTER_STUB, loader: "js", resolveDir: repoFrontend };
          case "mock-internal-states":
            return { contents: VIRTUAL_INTERNAL_STATES, loader: "js", resolveDir: repoFrontend };
          case "mock-ui-primitives":
            return { contents: VIRTUAL_UI_PRIMITIVES, loader: "js", resolveDir: repoFrontend };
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
      export { dashboardService } from "./src/services/dashboardService.ts";
      export { crmService } from "./src/services/crmService.ts";
      export { analyticsService } from "./src/services/analyticsService.ts";
      export { useDashboardWidget } from "./src/features/dashboard/useDashboardWidget.ts";
      export { DashboardPanel } from "./src/features/dashboard/DashboardWidgetShell.tsx";
      export { ApiClientError } from "./src/types/api.ts";
      export { mockTransport } from "virtual:mock-api-client";
      export { mountComponent, createElement } from "virtual:react-harness";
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
  plugins: [createAllowlistPlugin()],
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
// 5. Valid Synthetic Fixtures
// ============================================================================
const VALID_CRM_SUMMARY = {
  success: true,
  data: {
    scope: "GLOBAL",
    period: { from: "2026-11-17T00:00:00Z", to: "2026-12-17T00:00:00Z" },
    accounts: {
      total_accounts: 0,
      active_accounts: 0,
      created_in_period: 0,
      unassigned_accounts: 0,
      duplicate_warning_accounts: 0,
    },
    leads: {
      total_leads: 0,
      open_leads: 0,
      created_in_period: 0,
      unassigned_leads: 0,
      won_leads: 0,
      lost_leads: 0,
      win_rate_closed: null,
      total_open_pipeline_value: 0,
      total_won_value: 0,
      by_stage: { NEW_LEAD: 0 },
    },
    follow_ups: {
      pending_total: 0,
      due_today: 0,
      overdue: 0,
      upcoming: 0,
      completed_in_period: 0,
    },
    appointments: {
      upcoming_scheduled: 0,
      completed_in_period: 0,
      cancelled_in_period: 0,
    },
    contact_inquiries: { new_unassigned_inquiries: null },
    notes: [],
  },
};

const VALID_ANALYTICS_SUMMARY = {
  success: true,
  data: {
    total_campaigns: 0,
    total_records: 0,
    total_spend: 0,
    total_conversions: 0,
    total_revenue: 0,
    average_ctr: 0,
    overall_roas: null,
    overall_cpa: null,
  },
  metadata: {
    source: "postgresql",
    period_start: null,
    period_end: null,
    ctr_calculation_method: "mean",
    revenue_calculation_method: "derived",
    audience_weighted_weekly_ctr: null,
    dataset_lineage: null,
    notes: null,
  },
};

const VALID_ML_REGISTRY = {
  success: true,
  data: {
    total_model_runs: 0,
    total_evaluations: 0,
    active_model_run: null,
    inactive_model_runs: [],
    runtime_verification: { status: "READY" },
  },
};

const VALID_EMPTY_PAGINATED = {
  success: true,
  data: [],
  items: [],
  pagination: { page: 1, page_size: 20, total: 0, total_pages: 0 },
};

const results = [];
async function runTest(id, name, fn) {
  mod.mockTransport.reset();
  try {
    await fn();
    assert.equal(forbiddenFetchCalls, 0, "globalThis.fetch must remain untouched");
    results.push({ id, name, pass: true });
    console.log(`[PASS] ${id}: ${name}`);
  } catch (err) {
    results.push({ id, name, pass: false, error: err?.message ?? String(err) });
    console.error(`[FAIL] ${id}: ${name}\n   -> ${err?.stack ?? err}`);
  }
}

function isInvalidResponseErr(err) {
  return (
    err instanceof mod.ApiClientError &&
    err.status === 502 &&
    err.code === "INVALID_RESPONSE" &&
    err.isTransient === false
  );
}

// ============================================================================
// TESTS
// ============================================================================
await runTest(
  "U4-01-VALID-ZERO-NULL-EMPTY-PAGINATION",
  "Preserves valid 0, nullable KPIs, empty collections, pagination, and lead needs data:null",
  async () => {
    const { dashboardService, crmService, analyticsService, mockTransport } = mod;

    mockTransport.setHandler(async (req) => {
      if (req.path === "/crm/dashboard/summary") return VALID_CRM_SUMMARY;
      if (req.path === "/crm/leads/42/needs") return { success: true, data: null };
      if (req.path === "/crm/leads" || req.path === "/crm/accounts" || req.path === "/crm/follow-ups") {
        return VALID_EMPTY_PAGINATED;
      }
      if (req.path === "/analytics/summary") return VALID_ANALYTICS_SUMMARY;
      if (req.path === "/analytics/funnel" || req.path === "/analytics/timeline") {
        return {
          success: true,
          data: [],
          metadata: { source: "postgresql", start_date: null, end_date: null, dataset_lineage: null },
        };
      }
      if (req.path === "/ml/registry") return VALID_ML_REGISTRY;
      throw new Error("Unexpected path in U4-01: " + req.path);
    });

    const summary = await dashboardService.getCrmDashboardSummary("default_30d");
    assert.equal(summary.leads.total_leads, 0);
    assert.equal(summary.leads.win_rate_closed, null);
    assert.equal(summary.contact_inquiries.new_unassigned_inquiries, null);

    const need = await crmService.getLeadCustomerNeed(42);
    assert.equal(need, null, "{success:true, data:null} must resolve to null");

    const leads = await crmService.listLeads();
    assert.deepEqual(leads.data, []);
    assert.equal(leads.pagination.total, 0);

    const analytics = await analyticsService.getSummary();
    assert.equal(analytics.data.total_spend, 0);
    assert.equal(analytics.data.overall_roas, null);
    assert.equal(analytics.data.overall_cpa, null);

    const funnel = await analyticsService.getFunnelBreakdown();
    assert.deepEqual(funnel.data, []);

    const reg = await dashboardService.getMlRegistryOverview();
    assert.equal(reg.total_model_runs, 0);
    assert.equal(reg.active_model_run, null);
  }
);

await runTest(
  "U4-02-MISSING-KEYS-AND-UNEXPECTED-204",
  "Rejects unexpected 204/empty (undefined), success:false, and missing required keys with INVALID_RESPONSE",
  async () => {
    const { dashboardService, crmService, analyticsService, mockTransport } = mod;

    // 1. Unexpected 204 / empty body (apiClient returns undefined)
    mockTransport.setHandler(async () => undefined);
    await assert.rejects(() => dashboardService.getCrmDashboardSummary("7d"), isInvalidResponseErr);
    await assert.rejects(() => crmService.listLeads(), isInvalidResponseErr);
    await assert.rejects(() => crmService.getLeadCustomerNeed(1), isInvalidResponseErr);
    await assert.rejects(() => analyticsService.getSummary(), isInvalidResponseErr);
    await assert.rejects(() => dashboardService.getMlRegistryOverview(), isInvalidResponseErr);

    // 2. Lead needs missing `data` key vs explicit null
    mockTransport.setHandler(async () => ({ success: true }));
    await assert.rejects(() => crmService.getLeadCustomerNeed(1), isInvalidResponseErr);

    // 3. Missing pagination / metadata / success:false
    mockTransport.setHandler(async () => ({ success: true, data: [] }));
    await assert.rejects(() => crmService.listLeads(), isInvalidResponseErr);
    await assert.rejects(() => analyticsService.getFunnelBreakdown(), isInvalidResponseErr);

    mockTransport.setHandler(async () => ({ success: false, data: VALID_CRM_SUMMARY.data }));
    await assert.rejects(() => dashboardService.getCrmDashboardSummary("default_30d"), isInvalidResponseErr);
  }
);

await runTest(
  "U4-03-NULL-AND-MALFORMED-ROWS",
  "Rejects null rows, malformed rows, and invalid consumed fields across CRM, Analytics, Datasets, and Registry",
  async () => {
    const { dashboardService, crmService, analyticsService, mockTransport } = mod;

    // Null row inside paginated data[]
    mockTransport.setHandler(async () => ({
      success: true,
      data: [null],
      pagination: { page: 1, page_size: 20, total: 1, total_pages: 1 },
    }));
    await assert.rejects(() => dashboardService.getCrmLeadsPreview(), isInvalidResponseErr);
    await assert.rejects(() => dashboardService.getCrmPendingFollowUps(), isInvalidResponseErr);
    await assert.rejects(() => dashboardService.getCrmUpcomingAppointments(), isInvalidResponseErr);
    await assert.rejects(() => dashboardService.getDatasetsOverview(), isInvalidResponseErr);
    await assert.rejects(() => crmService.listAccounts(), isInvalidResponseErr);
    await assert.rejects(() => crmService.listLeads(), isInvalidResponseErr);
    await assert.rejects(() => crmService.listFollowUps(), isInvalidResponseErr);
    await assert.rejects(() => crmService.listAppointments(), isInvalidResponseErr);
    await assert.rejects(() => crmService.listContactInquiries(), isInvalidResponseErr);
    await assert.rejects(() => analyticsService.listDatasets(), isInvalidResponseErr);

    // Null row inside non-paginated array catalog/admin endpoints (no silent [] coercion)
    mockTransport.setHandler(async () => ({ success: true, data: [null] }));
    await assert.rejects(() => crmService.getLeadSourcesCatalog(), isInvalidResponseErr);
    await assert.rejects(() => crmService.listLeadCustomerNeedHistories(1), isInvalidResponseErr);
    await assert.rejects(() => dashboardService.getAdminUsersOverview(), isInvalidResponseErr);

    // Malformed row with wrong field types
    mockTransport.setHandler(async () => ({
      success: true,
      data: [{ id: 1, account_code: "ACC-1", account_name: "Acme", account_type: "BUSINESS", access_tier: "UNKNOWN" }],
      pagination: { page: 1, page_size: 20, total: 1, total_pages: 1 },
    }));
    await assert.rejects(() => crmService.listAccounts(), isInvalidResponseErr);

    mockTransport.setHandler(async () => ({
      success: true,
      data: [{ funnel: "BOFU", record_count: 1, campaign_count: 1, spend: "100", conversions: 1, derived_revenue: 200, blended_roas: 2, blended_cpa: 100, arithmetic_mean_weekly_ctr: 1, mean_weekly_audience_size: 1000 }],
      metadata: { source: "postgresql", start_date: null, end_date: null, dataset_lineage: null },
    }));
    await assert.rejects(() => analyticsService.getFunnelBreakdown(), isInvalidResponseErr);

    // Anonymous lead funnel null row in by_pipeline_stage
    mockTransport.setHandler(async () => ({
      success: true,
      privacy_guarantee: "0% PII",
      generated_at: "2026-12-17T00:00:00Z",
      totals: { total_leads: 1, active_leads: 1, won_leads: 0, lost_leads: 0, total_consultation_requests: 0 },
      by_pipeline_stage: [null],
      by_lead_source: [],
      by_service: [],
    }));
    await assert.rejects(() => analyticsService.getAnonymousLeadFunnel(), isInvalidResponseErr);

    // ML Registry null row in inactive_model_runs
    mockTransport.setHandler(async () => ({
      success: true,
      data: { ...VALID_ML_REGISTRY.data, inactive_model_runs: [null] },
    }));
    await assert.rejects(() => dashboardService.getMlRegistryOverview(), isInvalidResponseErr);
  }
);

await runTest(
  "U4-04-WIDGET-ERROR-ISOLATION",
  "Mounted parent with two real useDashboardWidget + DashboardPanel siblings isolates malformed-row failure in Widget A while Sibling Widget B renders valid data",
  async () => {
    const {
      dashboardService,
      useDashboardWidget,
      DashboardPanel,
      mountComponent,
      createElement,
      mockTransport,
    } = mod;

    const VALID_SIBLING_B_SUMMARY = {
      ...VALID_CRM_SUMMARY,
      data: {
        ...VALID_CRM_SUMMARY.data,
        scope: "GLOBAL",
        leads: {
          ...VALID_CRM_SUMMARY.data.leads,
          total_leads: 12,
          open_leads: 7,
        },
      },
    };

    mockTransport.setHandler(async (req) => {
      if (req.path === "/crm/leads" || req.path.startsWith("/crm/leads?")) {
        // Inject a malformed null row into Widget A's response
        return {
          success: true,
          data: [null],
          pagination: { page: 1, page_size: 20, total: 1, total_pages: 1 },
        };
      }
      if (req.path === "/crm/dashboard/summary") {
        return VALID_SIBLING_B_SUMMARY;
      }
      throw new Error("Unexpected path in U4-04: " + req.path);
    });

    let latestStateA = null;
    let latestStateB = null;

    function WidgetAConsumer() {
      const state = useDashboardWidget(
        true,
        () => dashboardService.getCrmLeadsPreview(),
        []
      );
      latestStateA = state;
      return createElement(
        DashboardPanel,
        { title: "Widget A — CRM Leads Preview", state },
        (leads) =>
          createElement(
            "div",
            { "data-widget-a-ready": "true" },
            `Widget A Total Leads: ${leads.total}`
          )
      );
    }

    function WidgetBConsumer() {
      const state = useDashboardWidget(
        true,
        () => dashboardService.getCrmDashboardSummary("default_30d"),
        []
      );
      latestStateB = state;
      return createElement(
        DashboardPanel,
        { title: "Widget B — CRM Summary", state },
        (summary) =>
          createElement(
            "div",
            { "data-widget-b-ready": "true" },
            `Scope: ${summary.scope} | Total Leads: ${summary.leads.total_leads} | Open Leads: ${summary.leads.open_leads}`
          )
      );
    }

    function DashboardIsolationParent() {
      return createElement(
        "main",
        { "data-dashboard-parent": "intact" },
        createElement("h1", null, "Wave 4A Widget Isolation Parent"),
        createElement(WidgetAConsumer, null),
        createElement(WidgetBConsumer, null)
      );
    }

    const mounted = mountComponent(DashboardIsolationParent);
    try {
      await mounted.flushAsync();

      // 1. Parent tree stays intact (no page-wide crash)
      const parentNodes = mounted.findAll((n) => n.props?.["data-dashboard-parent"] === "intact");
      assert.equal(parentNodes.length, 1, "Parent container must remain mounted and intact");

      const panelA = mounted.findAll(
        (n) => n.type === "section" && n.props?.["aria-label"] === "Widget A — CRM Leads Preview"
      )[0];
      const panelB = mounted.findAll(
        (n) => n.type === "section" && n.props?.["aria-label"] === "Widget B — CRM Summary"
      )[0];
      assert.ok(panelA, "Widget A panel must remain mounted");
      assert.ok(panelB, "Widget B panel must remain mounted");

      // 2. Widget A enters & displays error state with zero fabricated fallback values
      assert.equal(latestStateA?.status, "error", "Widget A hook state must enter error");
      assert.equal(latestStateA?.errorCode, "INVALID_RESPONSE");
      assert.equal(latestStateA?.data, null, "Widget A must not fabricate fallback data");
      const panelAErrorFeedback = mounted.findIn(
        panelA,
        (n) => n.props?.["data-feedback-variant"] === "error"
      );
      assert.equal(panelAErrorFeedback.length, 1, "Widget A must display error feedback");
      assert.ok(
        mounted.textOf(panelA).includes("Không thể tải dữ liệu widget"),
        "Widget A must render widget error title"
      );
      assert.equal(
        mounted.findIn(panelA, (n) => n.props?.["data-widget-a-ready"] === "true").length,
        0,
        "Widget A must not render ready content or fabricated fallback values"
      );

      // 3. Sibling Widget B stays mounted and renders its valid data
      assert.equal(latestStateB?.status, "ready", "Sibling Widget B hook state must reach ready");
      assert.equal(latestStateB?.data?.leads?.open_leads, 7);
      const panelBReady = mounted.findIn(
        panelB,
        (n) => n.props?.["data-widget-b-ready"] === "true"
      );
      assert.equal(panelBReady.length, 1, "Sibling Widget B must render its valid data node");
      const panelBText = mounted.textOf(panelB);
      assert.ok(panelBText.includes("Scope: GLOBAL"), "Widget B must render valid scope");
      assert.ok(panelBText.includes("Total Leads: 12"), "Widget B must render valid total_leads");
      assert.ok(panelBText.includes("Open Leads: 7"), "Widget B must render valid open_leads");
      assert.equal(
        mounted.findIn(panelB, (n) => n.props?.["data-feedback-variant"] === "error").length,
        0,
        "Sibling Widget B must not enter error state"
      );
    } finally {
      mounted.unmount();
    }
  }
);

await runTest(
  "U4-05-PRESERVE-401-AND-403",
  "Preserves 401 UNAUTHORIZED and 403 FORBIDDEN without rewriting them to INVALID_RESPONSE",
  async () => {
    const { dashboardService, crmService, analyticsService, ApiClientError, mockTransport } = mod;

    for (const status of [401, 403]) {
      const code = status === 401 ? "UNAUTHORIZED" : "FORBIDDEN";
      mockTransport.setHandler(async () => {
        throw new ApiClientError({ message: `HTTP ${status}`, status, code, isTransient: false });
      });

      await assert.rejects(
        () => dashboardService.getCrmDashboardSummary("default_30d"),
        (err) => err instanceof ApiClientError && err.status === status && err.code === code
      );
      await assert.rejects(
        () => crmService.listLeads(),
        (err) => err instanceof ApiClientError && err.status === status && err.code === code
      );
      await assert.rejects(
        () => analyticsService.getSummary(),
        (err) => err instanceof ApiClientError && err.status === status && err.code === code
      );
    }
  }
);

await runTest(
  "U4-06-CONFIRM-PREDICTIONS-DERIVED-CPA-CONTRACT",
  "Confirms predictions.derived_cpa: number | null contract in frontend/src/types/ml.ts without modifying ML source",
  async () => {
    const mlTypesPath = path.join(srcRoot, "types", "ml.ts");
    const mlTypesText = fs.readFileSync(mlTypesPath, "utf8");
    const sf = ts.createSourceFile(mlTypesPath, mlTypesText, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);

    let foundDerivedCpaNullable = false;
    let foundPredictionsProp = false;

    function visit(node) {
      if (ts.isInterfaceDeclaration(node) && node.name.text === "PredictionOutputs") {
        for (const member of node.members) {
          if (ts.isPropertySignature(member) && member.name.getText(sf) === "derived_cpa") {
            const typeText = member.type?.getText(sf).replace(/\s+/g, " ");
            if (typeText === "number | null") {
              foundDerivedCpaNullable = true;
            }
          }
        }
      }
      if (ts.isInterfaceDeclaration(node) && node.name.text === "CampaignPredictionResponse") {
        for (const member of node.members) {
          if (ts.isPropertySignature(member) && member.name.getText(sf) === "predictions") {
            if (member.type?.getText(sf) === "PredictionOutputs") {
              foundPredictionsProp = true;
            }
          }
        }
      }
      ts.forEachChild(node, visit);
    }
    visit(sf);

    assert.equal(foundDerivedCpaNullable, true, "PredictionOutputs.derived_cpa must be `number | null`");
    assert.equal(foundPredictionsProp, true, "CampaignPredictionResponse.predictions must reference PredictionOutputs");
  }
);

// ============================================================================
// 6. Summary
// ============================================================================
const passed = results.filter((r) => r.pass).length;
const failed = results.length - passed;
console.log(`\nAC02 Wave 4A Offline Summary: ${passed}/${results.length} passed, ${failed} failed.`);
console.log(`Forbidden network fetch() calls observed: ${forbiddenFetchCalls}`);
if (failed > 0 || forbiddenFetchCalls > 0) process.exit(1);
