import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const CHROME_PATH =
  process.env.CHROME_PATH ||
  (process.platform === "win32"
    ? `${process.env.LOCALAPPDATA}\\Google\\Chrome\\Application\\chrome.exe`
    : "google-chrome");
const PROFILE_DIR = process.env.NTX_CHROME_PROFILE || path.join(os.tmpdir(), "ntx-chrome-profile-e2e");
const QA_FILE = process.env.NTX_QA_ACCOUNTS_FILE || path.resolve("secrets/qa-accounts.json");
const CDP_PORT = Number(process.env.NTX_CDP_PORT || 9335);
const BASE_URL = process.env.NTX_FRONTEND_URL || "http://localhost:5174";

fs.mkdirSync(PROFILE_DIR, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const QA_PW = JSON.parse(fs.readFileSync(QA_FILE, "utf-8")).password;

class CDPClient {
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.id = 0;
    this.pending = new Map();
    this.events = [];
  }
  async connect() {
    this.ws = new WebSocket(this.wsUrl);
    await new Promise((resolve, reject) => {
      this.ws.addEventListener("open", resolve, { once: true });
      this.ws.addEventListener("error", reject, { once: true });
    });
    this.ws.addEventListener("message", (ev) => {
      const msg = JSON.parse(String(ev.data));
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(JSON.stringify(msg.error)));
        else resolve(msg.result);
      } else {
        for (const fn of this.events) fn(msg);
      }
    });
  }
  on(fn) {
    this.events.push(fn);
  }
  send(method, params = {}) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((resolve, reject) => this.pending.set(id, { resolve, reject }));
  }
  async eval(expression) {
    const res = await this.send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (res.exceptionDetails) throw new Error(`Eval error: ${JSON.stringify(res.exceptionDetails)}`);
    return res.result?.value;
  }
  close() {
    try { this.ws.close(); } catch {}
  }
}

async function waitForText(cdp, text, timeoutMs = 15000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    const ok = await cdp.eval(`Boolean(document.body && document.body.innerText.includes(${JSON.stringify(text)}))`);
    if (ok) return true;
    await sleep(250);
  }
  return false;
}

async function goto(cdp, path) {
  await cdp.send("Page.navigate", { url: `${BASE_URL}${path}` });
  await sleep(1200);
}

async function spaNavigate(cdp, path) {
  await cdp.eval(`(() => {
    const link = document.querySelector('a[href=' + JSON.stringify(${JSON.stringify(path)}) + ']');
    if (link) { link.click(); return; }
    window.history.pushState({}, "", ${JSON.stringify(path)});
    window.dispatchEvent(new PopStateEvent("popstate"));
  })()`);
  await sleep(900);
}

async function setInput(cdp, selector, value) {
  await cdp.eval(`(() => {
    const el = document.querySelector(${JSON.stringify(selector)});
    if (!el) throw new Error("Missing input " + ${JSON.stringify(selector)});
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value").set;
    setter.call(el, ${JSON.stringify(value)});
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  })()`);
}

async function clickButtonByText(cdp, text) {
  const ok = await cdp.eval(`(() => {
    const btns = Array.from(document.querySelectorAll("button"));
    const b = btns.find((el) => el.innerText && el.innerText.trim().includes(${JSON.stringify(text)}) && !el.disabled);
    if (!b) return false;
    b.click();
    return true;
  })()`);
  if (!ok) throw new Error(`Button not found: ${text}`);
}

async function hasButtonText(cdp, text) {
  return cdp.eval(`Array.from(document.querySelectorAll("button")).some((el) => el.innerText && el.innerText.trim().includes(${JSON.stringify(text)}))`);
}

async function login(cdp, email) {
  await goto(cdp, "/internal/login");
  await waitForText(cdp, "Đăng nhập");
  await setInput(cdp, 'input[type="email"]', email);
  await setInput(cdp, 'input[type="password"]', QA_PW);
  await clickButtonByText(cdp, "Đăng nhập");
  const start = Date.now();
  while (Date.now() - start < 15000) {
    const loc = await cdp.eval("window.location.pathname");
    if (loc.startsWith("/internal/") && !loc.includes("/login")) return true;
    await sleep(250);
  }
  return false;
}

const chrome = spawn(
  CHROME_PATH,
  [
    "--headless=new",
    "--disable-gpu",
    "--no-first-run",
    "--no-default-browser-check",
    `--remote-debugging-port=${CDP_PORT}`,
    `--user-data-dir=${PROFILE_DIR}`,
    "--window-size=1440,900",
    "about:blank",
  ],
  { stdio: "ignore" }
);

const results = [];
const consoleErrors = [];
const jsExceptions = [];
const http5xx = [];
const benchmarkCalls = [];

function check(label, ok, detail = "") {
  results.push({ label, ok, detail });
  console.log(`[${ok ? "PASS" : "FAIL"}] ${label}${detail ? ` — ${detail}` : ""}`);
}

try {
  let wsUrl = null;
  for (let i = 0; i < 40; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/list`)).json();
      const page = list.find((t) => t.type === "page");
      if (page?.webSocketDebuggerUrl) {
        wsUrl = page.webSocketDebuggerUrl;
        break;
      }
    } catch {}
    await sleep(250);
  }
  if (!wsUrl) throw new Error("CDP endpoint did not start");

  const cdp = new CDPClient(wsUrl);
  await cdp.connect();
  await cdp.send("Page.enable");
  await cdp.send("Runtime.enable");
  await cdp.send("Network.enable");
  await cdp.send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });

  cdp.on((msg) => {
    if (msg.method === "Runtime.consoleAPICalled" && msg.params?.type === "error") {
      consoleErrors.push(JSON.stringify(msg.params.args?.map((a) => a.value ?? a.description)));
    }
    if (msg.method === "Runtime.exceptionThrown") {
      jsExceptions.push(msg.params?.exceptionDetails?.text ?? "js_exception");
    }
    if (msg.method === "Network.responseReceived") {
      const url = msg.params?.response?.url ?? "";
      const st = msg.params?.response?.status ?? 0;
      if (url.includes("/ml/benchmark")) benchmarkCalls.push(`${st} ${url}`);
      if (st >= 500 && !url.includes("/ml/benchmark")) http5xx.push(`${st} ${url}`);
    }
  });

  // 1. Public Home & Projects images
  await goto(cdp, "/");
  await waitForText(cdp, "NTX");
  await sleep(1200);
  const homeImgsOk = await cdp.eval(`Array.from(document.images).every((img) => img.complete && img.naturalWidth > 0)`);
  check("UI-01 Public Home renders & hero-banner.png loads cleanly", homeImgsOk);

  await spaNavigate(cdp, "/du-an");
  await sleep(1200);
  const projImgsOk = await cdp.eval(`Array.from(document.images).every((img) => img.complete && img.naturalWidth > 0)`);
  check("UI-02 Public Projects renders & project-banner.png loads cleanly", projImgsOk);

  // 2. MARKETING_ANALYST -> Analytics KAG Tab -> Live Predict & Top 3
  check("UI-03 Login MARKETING_ANALYST", await login(cdp, "analyst@mip.vn"));
  await spaNavigate(cdp, "/internal/analytics");
  await waitForText(cdp, "Đối chứng Facebook Ads (KAG)");
  await clickButtonByText(cdp, "Đối chứng Facebook Ads (KAG)");
  const kagTabReady = await waitForText(cdp, "Dự báo & Gợi ý thử nghiệm nhắm mục tiêu");
  check("UI-04 KAG Tab renders Predictor form", kagTabReady);
  await clickButtonByText(cdp, "Dự báo & Gợi ý");
  const kagResultReady = await waitForText(cdp, "3 phân khúc gợi ý thử nghiệm");
  check("UI-05 KAG Predictor runs live & displays Top 3 high-support recommendations", kagResultReady);

  // 3. SALES_MANAGER -> Accounts Create/Edit/Assign + Contacts + Leads Create/Edit + Lead Priority/SLA card
  check("UI-06 Login SALES_MANAGER", await login(cdp, "sales.manager@mip.vn"));
  await spaNavigate(cdp, "/internal/crm/accounts");
  await waitForText(cdp, "Danh sách Doanh nghiệp");
  const hasCreateAcc = await hasButtonText(cdp, "+ Tạo doanh nghiệp");
  check("UI-07 SALES_MANAGER sees '+ Tạo doanh nghiệp' button", hasCreateAcc);

  await clickButtonByText(cdp, "+ Tạo doanh nghiệp");
  await waitForText(cdp, "Tạo doanh nghiệp mới");
  await setInput(cdp, "#acc-create-name", "Cong ty UI Chromium E2E");
  await setInput(cdp, "#acc-create-industry", "Phan mem B2B");
  await setInput(cdp, "#acc-create-contact-name", "Le Chromium Test");
  await setInput(cdp, "#acc-create-contact-email", "ui.e2e@ntx-demo.example");
  await cdp.eval(`(() => {
    const dialog = document.querySelector('[role="dialog"]');
    const btn = dialog?.querySelector('button[type="submit"]');
    if (!btn) throw new Error("Missing modal submit button");
    btn.click();
  })()`);
  const accCreated = await waitForText(cdp, "Đã tạo doanh nghiệp");
  check("UI-08 Create Account modal submits to PostgreSQL & refreshes list", accCreated);

  // Wait for the refreshed table row link to appear, then click it
  let clickedAccLink = false;
  for (let i = 0; i < 40; i++) {
    clickedAccLink = await cdp.eval(`(() => {
      const a = Array.from(document.querySelectorAll('a[href^="/internal/crm/accounts/"]'))
        .find((el) => el.innerText.includes("Cong ty UI Chromium E2E"));
      if (!a) return false;
      a.click();
      return true;
    })()`);
    if (clickedAccLink) break;
    await sleep(250);
  }
  await waitForText(cdp, "Thông tin tài khoản");
  await waitForText(cdp, "Le Chromium Test");
  const bEdit = await hasButtonText(cdp, "Chỉnh sửa");
  const bAssign = await hasButtonText(cdp, "Phân công");
  const bAddCt = await hasButtonText(cdp, "+ Thêm liên hệ");
  const bEditCt = await hasButtonText(cdp, "Sửa");
  check(
    "UI-09 Account Detail shows Edit, Assign Owner, + Add Contact & Edit Contact",
    clickedAccLink && bEdit && bAssign && bAddCt && bEditCt,
    `link=${clickedAccLink} edit=${bEdit} assign=${bAssign} addCt=${bAddCt} editCt=${bEditCt}`
  );

  await spaNavigate(cdp, "/internal/crm/leads");
  await waitForText(cdp, "Khách hàng tiềm năng");
  check("UI-10 SALES_MANAGER sees '+ Tạo Lead mới' button", await hasButtonText(cdp, "+ Tạo Lead mới"));

  // Open first lead detail and verify Edit button + Priority/SLA card
  let clickedLeadLink = false;
  for (let i = 0; i < 40; i++) {
    clickedLeadLink = await cdp.eval(`(() => {
      const a = Array.from(document.querySelectorAll('a[href^="/internal/crm/leads/"]'))[0];
      if (!a) return false;
      a.click();
      return true;
    })()`);
    if (clickedLeadLink) break;
    await sleep(250);
  }
  const leadDetailOk = clickedLeadLink && (await waitForText(cdp, "Ưu tiên & SLA:")) && (await hasButtonText(cdp, "Chỉnh sửa"));
  check("UI-11 Lead Detail shows 'Chỉnh sửa' button & 'Ưu tiên & SLA' intelligence card", leadDetailOk);

  // 4. SALES_STAFF -> sees Create buttons, does NOT see Assign button
  check("UI-12 Login SALES_STAFF (sales1)", await login(cdp, "sales1@mip.vn"));
  await spaNavigate(cdp, "/internal/crm/accounts");
  await waitForText(cdp, "Danh sách Doanh nghiệp");
  check("UI-13 SALES_STAFF sees '+ Tạo doanh nghiệp'", await hasButtonText(cdp, "+ Tạo doanh nghiệp"));
  await spaNavigate(cdp, "/internal/crm/leads");
  await waitForText(cdp, "Khách hàng tiềm năng");
  check("UI-14 SALES_STAFF sees '+ Tạo Lead mới'", await hasButtonText(cdp, "+ Tạo Lead mới"));

  // 5. ADMIN -> read-only CRM oversight (no Create Account / Create Lead buttons)
  check("UI-15 Login ADMIN", await login(cdp, "admin@mip.vn"));
  await spaNavigate(cdp, "/internal/crm/accounts");
  await waitForText(cdp, "Danh sách Doanh nghiệp");
  check("UI-16 ADMIN does NOT see '+ Tạo doanh nghiệp' (strict oversight)", !(await hasButtonText(cdp, "+ Tạo doanh nghiệp")));
  await spaNavigate(cdp, "/internal/crm/leads");
  await waitForText(cdp, "Khách hàng tiềm năng");
  check("UI-17 ADMIN does NOT see '+ Tạo Lead mới' (strict oversight)", !(await hasButtonText(cdp, "+ Tạo Lead mới")));

  check("UI-18 Zero console.error messages", consoleErrors.length === 0, consoleErrors.join(" | "));
  check("UI-19 Zero uncaught JS exceptions", jsExceptions.length === 0, jsExceptions.join(" | "));
  check("UI-20 Zero HTTP 5xx server errors", http5xx.length === 0, http5xx.join(" | "));
  check("UI-21 Zero calls to locked /ml/benchmarks", benchmarkCalls.length === 0, benchmarkCalls.join(" | "));

  cdp.close();
  const passed = results.filter((r) => r.ok).length;
  console.log(`\nFULL SYSTEM CHROMIUM UI E2E SUMMARY: ${passed}/${results.length} PASS | FAIL=${results.length - passed}`);
  if (passed !== results.length) process.exitCode = 1;
} finally {
  try { chrome.kill(); } catch {}
}
