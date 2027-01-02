// Тесты JS-моста CMA (cma/server/static/bridge.js) без браузера и без Android.
// Запуск: node tests/js/bridge.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import vm from "node:vm";

const here = path.dirname(fileURLToPath(import.meta.url));
const source = readFileSync(path.join(here, "..", "..", "cma", "server", "static", "bridge.js"), "utf8");

function fakeDocument() {
  const node = () => ({
    style: {},
    innerHTML: "",
    textContent: "",
    value: "",
    onclick: null,
    appendChild() {},
    querySelector() {
      return node();
    },
  });
  return {
    readyState: "complete",
    addEventListener() {},
    createElement: node,
    body: node(),
    querySelector: () => node(),
    getElementById: () => node(),
  };
}

function makeStorage() {
  const data = new Map();
  return {
    getItem: (k) => (data.has(k) ? data.get(k) : null),
    setItem: (k, v) => data.set(k, String(v)),
    removeItem: (k) => data.delete(k),
  };
}

function loadBridge({ native = null, api = null, ui = null, href = "http://127.0.0.1:8000/", protocol = "http:" }) {
  const calls = { setToken: [], notify: [], setup: 0 };
  const window = { addEventListener() {} };
  if (native) window.CMA = native;
  const context = {
    window,
    document: fakeDocument(),
    localStorage: makeStorage(),
    location: { href, protocol },
    console,
  };
  if (api) context.API = api;
  if (ui) context.UI = ui;
  vm.runInNewContext(source, context, { filename: "bridge.js" });
  return { context, calls, window };
}

// 1. Веб-пульт в браузере (без window.CMA) — мост обязан ничего не ломать.
{
  const API = { post: async () => ({ ok: true }) };
  const UI = { toast: () => {} };
  const apiBefore = API.post;
  const { context } = loadBridge({ api: API, ui: UI });
  assert.equal(API.post, apiBefore, "API.post не должен подменяться без нативного моста");
  assert.equal(context.window.CMA, undefined);
}

// 2. WebView на странице Backend: JWT уезжает в нативное хранилище.
{
  const saved = [];
  const native = {
    getToken: () => JSON.stringify({ ok: true, value: "" }),
    setToken: (t) => {
      saved.push(t);
      return JSON.stringify({ ok: true });
    },
    getServerUrl: () => JSON.stringify({ ok: true, value: "http://10.0.2.2:8000" }),
    setServerUrl: () => JSON.stringify({ ok: true }),
    notify: () => JSON.stringify({ ok: true }),
  };
  const API = {
    post: async (pathName) => (pathName === "/auth/login" ? { token: "jwt-123" } : { ok: true }),
  };
  const toasts = [];
  const UI = { toast: (msg, type) => toasts.push([msg, type]) };
  const notified = [];
  native.notify = (t, m) => {
    notified.push([t, m]);
    return JSON.stringify({ ok: true });
  };
  const { context } = loadBridge({ native, api: API, ui: UI });
  const res = await API.post("/auth/login", {});
  assert.equal(res.token, "jwt-123");
  assert.deepEqual(saved, ["jwt-123"], "JWT должен сохраняться через CMA.setToken");
  assert.equal(context.localStorage.getItem("cma_token"), null);
  UI.toast("нет связи", "err");
  assert.equal(toasts.length, 1);
  assert.deepEqual(notified, [["CMA", "нет связи"]]);
}

// 3. Встроенная оболочка настройки (data:-страница, без core.js/views.js).
{
  const native = {
    getServerUrl: () => JSON.stringify({ ok: true, value: "http://192.168.1.10:8000" }),
    setServerUrl: () => JSON.stringify({ ok: true }),
    getToken: () => JSON.stringify({ ok: true, value: "" }),
    setToken: () => JSON.stringify({ ok: true }),
    notify: () => JSON.stringify({ ok: true }),
  };
  assert.doesNotThrow(() =>
    loadBridge({ native, href: "data:text/html,setup", protocol: "data:" }),
    "мост не должен падать без API/UI (экран настройки)");
}

// 4. Событие offline показывает предупреждение, если есть UI.
{
  const listeners = [];
  const native = {
    getServerUrl: () => JSON.stringify({ ok: true, value: "" }),
    getToken: () => JSON.stringify({ ok: true, value: "" }),
    setToken: () => JSON.stringify({ ok: true }),
    setServerUrl: () => JSON.stringify({ ok: true }),
    notify: () => JSON.stringify({ ok: true }),
  };
  const UI = { toast: () => {} };
  const API = { post: async () => ({}) };
  const context = {
    window: {
      CMA: native,
      addEventListener: (name, fn) => listeners.push([name, fn]),
    },
    document: fakeDocument(),
    localStorage: makeStorage(),
    location: { href: "http://127.0.0.1:8000/", protocol: "http:" },
    UI,
    API,
    console,
  };
  vm.runInNewContext(source, context, { filename: "bridge.js" });
  const offline = listeners.find(([name]) => name === "offline");
  assert.ok(offline, "должен регистрироваться обработчик offline");
  let toasted = null;
  UI.toast = (msg) => {
    toasted = msg;
  };
  assert.doesNotThrow(() => offline[1]());
  assert.match(String(toasted), /Нет сети/);
}

console.log("bridge.js: 4 сценария OK");
