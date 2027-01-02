/* CMA core: API-клиент, роутер, WS, тосты */
const API = {
  token: localStorage.getItem("cma_token") || "",
  async req(method, path, body) {
    const headers = {};
    if (this.token) headers["Authorization"] = "Bearer " + this.token;
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const resp = await fetch("/api" + path, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined });
    if (resp.status === 401 && !path.startsWith("/auth/")) {
      UI.showAuth();
      throw new Error("Требуется авторизация");
    }
    if (!resp.ok) {
      let detail = resp.statusText;
      try { detail = (await resp.json()).detail || detail; } catch (e) {}
      throw new Error(detail);
    }
    return resp.json();
  },
  get(path) { return this.req("GET", path); },
  post(path, body) { return this.req("POST", path, body ?? {}); },
  del(path) { return this.req("DELETE", path); },
};

const UI = {
  views: {},
  current: "dashboard",
  ws: null,
  refreshTimer: null,

  fmt(v, digits = 2) {
    if (v === null || v === undefined || v === "" || (typeof v === "number" && !isFinite(v))) return "—";
    if (typeof v === "number") return v.toLocaleString("ru-RU", { maximumFractionDigits: digits });
    return v;
  },
  money(v) { return this.fmt(v) + " USDT"; },
  pct(v, digits = 1) { return (v === null || v === undefined || !isFinite(v)) ? "—" : v.toFixed(digits) + "%"; },
  ts(ms) {
    if (!ms) return "—";
    const d = new Date(ms);
    return d.toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  },
  esc(s) { return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); },

  toast(msg, type = "info") {
    const el = document.createElement("div");
    el.className = "toast " + type;
    el.textContent = msg;
    document.getElementById("toasts").appendChild(el);
    setTimeout(() => el.remove(), 6000);
  },

  async init() {
    const health = await API.get("/health").catch(() => null);
    document.getElementById("ver").textContent = health ? `v${health.version}` : "";
    document.getElementById("badge-demo").classList.toggle("hidden", !health?.offline_demo);

    const boot = await API.get("/auth/needs_bootstrap").catch(() => ({ needs_bootstrap: true }));
    if (!API.token || boot.needs_bootstrap) { this.showAuth(boot.needs_bootstrap); return; }
    this.showApp();
  },

  showAuth(needsBootstrap = false) {
    document.getElementById("view").innerHTML = "";
    const scr = document.getElementById("auth-screen");
    scr.classList.remove("hidden");
    scr.innerHTML = `
      <div class="card" style="max-width:380px;margin:8vh auto;">
        <h3>${needsBootstrap ? "Создание администратора" : "Вход в CMA"}</h3>
        <div class="field"><label>Логин</label><input id="auth-user" value="admin"></div>
        <div class="field"><label>Пароль${needsBootstrap ? " (минимум 8 символов)" : ""}</label>
          <input id="auth-pass" type="password"></div>
        <button class="primary" id="auth-btn" style="width:100%">${needsBootstrap ? "Создать и войти" : "Войти"}</button>
      </div>`;
    document.getElementById("auth-btn").onclick = async () => {
      const username = document.getElementById("auth-user").value.trim();
      const password = document.getElementById("auth-pass").value;
      try {
        const r = await API.post(needsBootstrap ? "/auth/bootstrap" : "/auth/login", { username, password });
        API.token = r.token; localStorage.setItem("cma_token", r.token);
        scr.classList.add("hidden");
        this.showApp();
      } catch (e) { this.toast(e.message, "err"); }
    };
  },

  showApp() {
    this.buildNav();
    this.connectWS();
    this.route(location.hash.replace("#", "") || "dashboard");
    setInterval(() => { document.getElementById("clock").textContent = new Date().toLocaleTimeString("ru-RU"); }, 1000);
    window.onhashchange = () => this.route(location.hash.replace("#", "") || "dashboard");
  },

  NAV: [
    ["dashboard", "◫", "Панель"],
    ["market", "◔", "Обзор рынка"],
    ["signals", "⚡", "Сигналы"],
    ["modules", "🧠", "AI-модули"],
    ["indicators", "⚙", "Индикаторы"],
    ["quality", "◎", "Качество сигналов"],
    ["news", "📰", "Новости"],
    ["trading", "🤖", "Автотрейдинг"],
    ["positions", "📊", "Позиции"],
    ["history", "🗂", "История сделок"],
    ["backtest", "⏱", "Бэктест"],
    ["stats", "📈", "Статистика"],
    ["bybit", "🔑", "API Bybit"],
    ["server", "🖧", "Сервер"],
    ["settings", "✧", "Настройки"],
  ],

  buildNav() {
    const nav = document.getElementById("nav");
    nav.innerHTML = this.NAV.map(([id, ico, label]) =>
      `<a href="#${id}" data-view="${id}"><span class="ico">${ico}</span>${label}</a>`).join("");
  },

  connectWS() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const url = `${proto}://${location.host}/ws?token=${encodeURIComponent(API.token)}`;
    const connect = () => {
      try {
        this.ws = new WebSocket(url);
        this.ws.onopen = () => { document.getElementById("ws-status").textContent = "WS online";
          document.getElementById("ws-status").className = "ws-online"; };
        this.ws.onclose = () => { document.getElementById("ws-status").textContent = "WS offline";
          document.getElementById("ws-status").className = "ws-offline";
          setTimeout(connect, 5000); };
        this.ws.onmessage = (ev) => {
          try {
            const msg = JSON.parse(ev.data);
            this.onEvent(msg);
          } catch (e) {}
        };
      } catch (e) { setTimeout(connect, 5000); }
    };
    connect();
  },

  onEvent(msg) {
    const t = msg.type, p = msg.payload || {};
    if (t === "signal.new") {
      if (p.status === "CONFIRMED") this.toast(`Сигнал ${p.side} ${p.symbol} (${p.tf}) — качество ${p.quality}%`, "ok");
      else if (p.status === "REJECTED") this.toast(`Сигнал ${p.side} ${p.symbol} отклонён (${p.quality}%)`, "err");
      else if (p.status === "PENDING") this.toast(`Сигнал ${p.side} ${p.symbol} ожидает подтверждения`, "info");
    } else if (t === "trade.open") this.toast(`Открыта позиция ${p.side} ${p.symbol} [${p.mode}]`, "ok");
    else if (t === "trade.close") this.toast(`Позиция ${p.symbol} закрыта: PnL ${this.money(p.pnl)} (${p.reason})`, p.pnl >= 0 ? "ok" : "err");
    else if (t === "risk.event" && p.kind === "TRADE_REJECTED") this.toast(`Risk Engine отклонил сделку ${p.symbol}: ${p.reasons?.join("; ")}`, "err");
    else if (t === "engine.status" && p.trading_mode) this.updateTopbar();
    // обновить текущий вид лениво
    clearTimeout(this._wsRefresh);
    this._wsRefresh = setTimeout(() => { if (Views[this.current]?.refresh) Views[this.current].refresh(); }, 1500);
  },

  async updateTopbar() {
    try {
      const st = await API.get("/server/status");
      const badge = document.getElementById("badge-mode");
      const modeLabels = { OFF: "Остановлено", LIVE_TESTING: "Live Testing", DEMO: "Демо-счёт", REAL: "Реальная торговля" };
      badge.textContent = modeLabels[st.mode] || st.mode;
      badge.className = "badge " + (st.mode === "REAL" ? "stop" : st.mode === "OFF" ? "" : "live");
      document.getElementById("badge-threshold").textContent = `Порог ${st.threshold}%`;
    } catch (e) {}
  },

  route(name) {
    if (!Views[name]) name = "dashboard";
    this.current = name;
    location.hash = name;
    document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("active", a.dataset.view === name));
    document.getElementById("view-title").textContent = (this.NAV.find(n => n[0] === name) || [,"",""])[2];
    clearInterval(this.refreshTimer);
    const v = Views[name];
    v.render(document.getElementById("view")).catch(e => {
      document.getElementById("view").innerHTML = `<div class="card"><div class="empty">Ошибка: ${this.esc(e.message)}</div></div>`;
    });
    this.updateTopbar();
    if (v.interval) this.refreshTimer = setInterval(() => v.refresh?.(), v.interval);
  },
};

window.addEventListener("DOMContentLoaded", () => UI.init());
