/**
 * Jarvis Connector - MV3 service worker.
 *
 * Keeps a WebSocket open to the Jarvis desktop app (ws://127.0.0.1:5050) and
 * executes request/response ops sent by it. DOM ops are injected into the tab
 * with chrome.scripting.executeScript (see jarvisDom in content.js).
 *
 * Protocol (JSON text frames):
 *   server -> ext: {type:"request", id, op, params}
 *   ext -> server: {type:"response", id, ok:true, result} | {type:"response", id, ok:false, error}
 *   ext -> server: {type:"hello", version, browser} on connect, {type:"ping"} every 20s
 */

importScripts("content.js"); // defines jarvisDom

const WS_URL = "ws://127.0.0.1:5050";
const PING_INTERVAL_MS = 20000;
const BACKOFF_START_MS = 1000;
const BACKOFF_MAX_MS = 10000;
const LOAD_TIMEOUT_MS = 6000;
const WATCHDOG_ALARM = "jarvis-watchdog";

let ws = null;
let backoff = BACKOFF_START_MS;
let pingTimer = null;
let reconnectTimer = null;

// ------------------------------------------------------------------ connection

function browserName() {
  const brands = navigator.userAgentData && navigator.userAgentData.brands;
  if (brands && brands.length) {
    const real = brands.filter((b) => !/not.?a.?brand|chromium/i.test(b.brand));
    return (real[0] || brands[0]).brand;
  }
  return navigator.userAgent;
}

function send(obj) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(obj));
}

function stopPing() {
  if (pingTimer) clearInterval(pingTimer);
  pingTimer = null;
}

function scheduleReconnect() {
  if (reconnectTimer) return;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connect();
  }, backoff);
  backoff = Math.min(backoff * 2, BACKOFF_MAX_MS);
}

function connect() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  let sock;
  try {
    sock = new WebSocket(WS_URL);
  } catch (e) {
    scheduleReconnect();
    return;
  }
  ws = sock;

  sock.onopen = () => {
    backoff = BACKOFF_START_MS;
    send({ type: "hello", version: chrome.runtime.getManifest().version, browser: browserName() });
    stopPing();
    // Regular traffic keeps the service worker alive (Chrome >= 116).
    pingTimer = setInterval(() => send({ type: "ping" }), PING_INTERVAL_MS);
  };
  sock.onmessage = (event) => {
    let msg;
    try {
      msg = JSON.parse(event.data);
    } catch (e) {
      return;
    }
    if (msg && msg.type === "request") handleRequest(msg);
  };
  sock.onclose = () => {
    if (ws === sock) {
      ws = null;
      stopPing();
      scheduleReconnect();
    }
  };
  sock.onerror = () => { /* onclose follows */ };
}

async function handleRequest(msg) {
  const { id, op } = msg;
  try {
    const handler = OPS[op];
    if (!handler) throw new Error("Unknown op '" + op + "'.");
    const result = await handler(msg.params || {});
    send({ type: "response", id, ok: true, result: result === undefined ? null : result });
  } catch (e) {
    send({ type: "response", id, ok: false, error: String((e && e.message) || e) });
  }
}

// -------------------------------------------------------------------- helpers

const INTERNAL_URL = /^(chrome|edge|brave|opera|vivaldi|about|devtools|chrome-extension|chrome-search|view-source):/i;

function normalizeUrl(raw) {
  let url = String(raw || "").trim();
  if (!url) throw new Error("Missing 'url'.");
  if (/^(javascript|data|vbscript):/i.test(url)) throw new Error("Refusing to open a " + url.split(":")[0] + ": URL.");
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(url) || /^(about|mailto|file):/i.test(url)) return url;
  if (/^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(\/|$)/i.test(url)) return "http://" + url;
  return "https://" + url.replace(/^\/+/, "");
}

async function activeTab(params) {
  if (params && params.tabId !== undefined) return chrome.tabs.get(params.tabId);
  let tabs = [];
  try {
    const win = await chrome.windows.getLastFocused({ windowTypes: ["normal"] });
    tabs = await chrome.tabs.query({ active: true, windowId: win.id });
  } catch (e) { /* fall back below */ }
  if (!tabs.length) tabs = await chrome.tabs.query({ active: true });
  if (!tabs.length) throw new Error("No active browser tab found.");
  return tabs[0];
}

function waitForLoad(tabId, start) {
  return new Promise((resolve) => {
    const finish = () => {
      chrome.tabs.onUpdated.removeListener(listener);
      clearTimeout(timer);
      resolve();
    };
    const listener = (id, info) => {
      if (id === tabId && info.status === "complete") finish();
    };
    chrome.tabs.onUpdated.addListener(listener);
    const timer = setTimeout(finish, LOAD_TIMEOUT_MS);
    start().then((done) => done === true && finish(), finish);
  });
}

async function tabSummary(tabId) {
  const tab = await chrome.tabs.get(tabId);
  return { tabId: tab.id, url: tab.url || tab.pendingUrl || "", title: tab.title || "", status: tab.status };
}

/** Run a DOM op in the target tab and unwrap its {ok, result|error}. */
async function runDom(domOp, params) {
  const tab = await activeTab(params);
  const url = tab.url || tab.pendingUrl || "";
  if (INTERNAL_URL.test(url)) {
    throw new Error("Cannot run DOM operations on a browser-internal page (" + url + "). Navigate to a normal website first.");
  }
  let results;
  try {
    results = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: jarvisDom,
      args: [domOp, params],
    });
  } catch (e) {
    const message = String((e && e.message) || e);
    // A click that navigates tears down the frame before the script reports back.
    if (domOp === "click" && /frame|removed|context|closed|destroyed/i.test(message)) {
      return { clicked: true, navigated: true };
    }
    throw new Error(message);
  }
  const out = results && results[0] && results[0].result;
  if (!out) {
    if (domOp === "click") return { clicked: true, navigated: true };
    throw new Error("The page returned no result (it may have navigated).");
  }
  if (!out.ok) throw new Error(out.error);
  return out.result;
}

// ------------------------------------------------------------------------ ops

const OPS = {
  get_page: (p) => runDom("get_page", p),
  click: (p) => runDom("click", p),
  type: (p) => runDom("type", p),
  press_key: (p) => runDom("press_key", p),
  scroll: (p) => runDom("scroll", p),
  read_text: (p) => runDom("read_text", p),

  async navigate(p) {
    const url = normalizeUrl(p.url);
    const tab = await activeTab(p);
    await waitForLoad(tab.id, () => chrome.tabs.update(tab.id, { url }));
    return tabSummary(tab.id);
  },

  async open_tab(p) {
    const url = normalizeUrl(p.url);
    const tab = await chrome.tabs.create({ url, active: true });
    await waitForLoad(tab.id, async () => {
      const t = await chrome.tabs.get(tab.id);
      return t.status === "complete" && !t.pendingUrl;
    });
    return tabSummary(tab.id);
  },

  async close_tab(p) {
    const tab = await activeTab(p);
    await chrome.tabs.remove(tab.id);
    return { closed: tab.id, title: tab.title || "", url: tab.url || "" };
  },

  async go_back(p) {
    const tab = await activeTab(p);
    await waitForLoad(tab.id, () => chrome.tabs.goBack(tab.id));
    return tabSummary(tab.id);
  },

  async go_forward(p) {
    const tab = await activeTab(p);
    await waitForLoad(tab.id, () => chrome.tabs.goForward(tab.id));
    return tabSummary(tab.id);
  },

  async reload(p) {
    const tab = await activeTab(p);
    await waitForLoad(tab.id, () => chrome.tabs.reload(tab.id));
    return tabSummary(tab.id);
  },

  async list_tabs() {
    const tabs = await chrome.tabs.query({});
    return tabs.map((t) => ({ id: t.id, title: t.title || "", url: t.url || t.pendingUrl || "", active: !!t.active }));
  },

  async switch_tab(p) {
    const query = String(p.query || "").trim().toLowerCase();
    if (!query) throw new Error("Missing 'query'.");
    const tabs = await chrome.tabs.query({});
    const hit = tabs.find((t) => (t.title || "").toLowerCase().includes(query))
      || tabs.find((t) => (t.url || "").toLowerCase().includes(query));
    if (!hit) throw new Error("No open tab matches '" + p.query + "'.");
    await chrome.tabs.update(hit.id, { active: true });
    await chrome.windows.update(hit.windowId, { focused: true });
    return { id: hit.id, title: hit.title || "", url: hit.url || "" };
  },
};

// ------------------------------------------------------------------- lifecycle

// The alarm only revives the socket if the worker was restarted; the WebSocket
// traffic itself keeps the worker alive.
chrome.alarms.create(WATCHDOG_ALARM, { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === WATCHDOG_ALARM) connect();
});
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);

connect();
