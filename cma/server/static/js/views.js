/* CMA Views — 15 экранов интерфейса (синхронизировано с REST API cma/server/app.py) */
const Views = {
  /* ================= ПАНЕЛЬ ================= */
  dashboard: {
    interval: 15000,
    async render(el) {
      el.innerHTML = `
        <div class="grid c4" id="kpis"></div>
        <div class="grid c2" style="margin-top:14px">
          <div class="card"><h3>Состояние AI-модулей</h3><div id="mod-state"></div></div>
          <div class="card"><h3>Последние новости</h3><div id="news-latest"></div></div>
        </div>
        <div class="grid c2" style="margin-top:14px">
          <div class="card"><h3>Последние сигналы</h3><div id="sig-latest"></div></div>
          <div class="card"><h3>Открытые позиции</h3><div id="pos-latest"></div></div>
        </div>`;
      await this.refresh();
    },
    async refresh() {
      const [d, news, sigs, pos] = await Promise.all([
        API.get("/dashboard"), API.get("/news?limit=5"),
        API.get("/signals?limit=6"), API.get("/trading/positions"),
      ]);
      const st = d.status || {};
      document.getElementById("kpis").innerHTML = `
        <div class="card"><h3>Режим</h3><div class="big" style="font-size:18px">${UI.esc(d.mode_label || st.mode)}</div>
          <div class="sub">автотрейдинг: ${st.auto_trade ? "вкл" : "выкл"} · порог: ${d.threshold ?? st.threshold}%</div></div>
        <div class="card"><h3>Баланс</h3><div class="big">${UI.money(d.equity)}</div>
          <div class="sub">Bybit: ${st.bybit_configured ? "подключён" : "не подключён"}</div></div>
        <div class="card"><h3>Открытые позиции</h3><div class="big">${d.open_positions}</div>
          <div class="sub">сигналов активных: ${(d.last_signals || []).length}</div></div>
        <div class="card"><h3>PnL сегодня</h3><div class="big ${d.daily_pnl >= 0 ? "kpi-up" : "kpi-down"}">${UI.money(d.daily_pnl)}</div>
          <div class="sub">kill-switch: ${st.trading?.kill_switch ? "АКТИВЕН" : "нет"}</div></div>`;
      document.getElementById("mod-state").innerHTML = (d.modules || []).map(m =>
        `<div class="module-row"><span>${UI.esc(m.title || m.name)}</span>
         <span class="tag ${m.enabled ? "ok" : "err"}">${m.enabled ? "вкл" : "выкл"}</span></div>`).join("");
      document.getElementById("news-latest").innerHTML = (news.length ? news : (d.news || [])).slice(0, 5).map(n =>
        `<div class="news-item"><a href="${n.url}" target="_blank">${UI.esc(n.title)}</a>
         <div class="news-meta">${UI.esc(n.source)} · ${UI.ts(n.published_ts)}</div></div>`).join("")
        || `<div class="empty">Новостей пока нет</div>`;
      document.getElementById("sig-latest").innerHTML = (d.last_signals || sigs).length
        ? (d.last_signals || sigs).slice(0, 6).map(signalRow).join("")
        : `<div class="empty">Сигналов нет</div>`;
      document.getElementById("pos-latest").innerHTML = pos.length ? pos.map(p => positionRow(p)).join("")
        : `<div class="empty">Позиций нет</div>`;
    },
  },

  /* ================= РЫНОК ================= */
  market: {
    interval: 30000,
    async render(el) {
      el.innerHTML = `
        <div class="card"><h3>Скринер (топ инструментов)</h3>
          <div class="row"><input id="mk-q" placeholder="Поиск по символу…">
          <button id="mk-scan">Сканировать</button></div>
          <div id="mk-table" style="margin-top:10px"></div></div>
        <div class="card" style="margin-top:14px"><h3>График свечей</h3>
          <div class="row wrap">
            <select id="mk-sym"></select><select id="mk-tf"></select>
            <button id="mk-load">Загрузить</button>
          </div>
          <canvas id="mk-chart" style="margin-top:10px"></canvas>
          <div id="mk-info" class="muted tiny" style="margin-top:6px"></div>
        </div>`;
      const [tickers, cfg] = await Promise.all([API.get("/market/tickers"), API.get("/server/config")]);
      document.getElementById("mk-sym").innerHTML = tickers.map(t => `<option>${t.symbol}</option>`).join("");
      document.getElementById("mk-tf").innerHTML = (cfg.trading.timeframes || []).map(t => `<option>${t}</option>`).join("");
      document.getElementById("mk-load").onclick = () => this.loadChart();
      document.getElementById("mk-scan").onclick = () => this.scan();
      document.getElementById("mk-q").oninput = () => this.scan();
      await this.scan();
      await this.loadChart();
    },
    async scan() {
      const q = (document.getElementById("mk-q")?.value || "").toUpperCase();
      const rows = await API.get("/market/screener?limit=50");
      const filtered = q ? rows.filter(r => r.symbol.includes(q)) : rows;
      document.getElementById("mk-table").innerHTML = `
        <table><thead><tr><th>Инструмент</th><th class="num">Цена</th><th class="num">24h %</th>
        <th class="num">Объём 24h</th><th class="num">Score</th><th>Факторы</th></tr></thead>
        <tbody>${filtered.map(r => `<tr>
          <td class="mono">${r.symbol}</td><td class="num">${UI.fmt(r.price)}</td>
          <td class="num ${r.change_24h_pct >= 0 ? "kpi-up" : "kpi-down"}">${r.change_24h_pct >= 0 ? "+" : ""}${r.change_24h_pct.toFixed(2)}%</td>
          <td class="num">${UI.fmt(r.turnover_24h, 0)}</td><td class="num">${(r.score || 0).toFixed(1)}</td>
          <td class="tiny">${UI.esc((r.reasons || []).join(", "))}</td></tr>`).join("")}</tbody></table>`;
    },
    async loadChart() {
      const sym = document.getElementById("mk-sym").value;
      const tf = document.getElementById("mk-tf").value;
      const d = await API.get(`/market/candles/${sym}/${tf}?limit=200`);
      const candles = (d.ts || []).map((t, i) => ({
        t, o: d.open[i], h: d.high[i], l: d.low[i], c: d.close[i], v: d.volume[i],
      }));
      if (!candles.length) { document.getElementById("mk-chart").innerHTML = `<div class="empty">Нет свечей</div>`; return; }
      CCharts.candles(document.getElementById("mk-chart"), candles, { height: 300 });
      document.getElementById("mk-info").textContent = `${sym} · ${tf} · свечей: ${candles.length}`;
    },
    async refresh() {},
  },

  /* ================= СИГНАЛЫ ================= */
  signals: {
    interval: 20000,
    async render(el) {
      el.innerHTML = `
        <div class="row wrap">
          <select id="sg-status"><option value="">Все статусы</option>
            <option>PENDING</option><option>CONFIRMED</option><option>REJECTED</option>
            <option>EXECUTED</option><option>CLOSED</option><option>EXPIRED</option></select>
          <button id="sg-scan">Запустить скан</button>
          <span class="muted tiny">Скан анализирует watchlist по всем таймфреймам</span>
        </div>
        <div id="sg-list" style="margin-top:14px"></div>`;
      document.getElementById("sg-status").onchange = () => this.refresh();
      document.getElementById("sg-scan").onclick = async () => {
        UI.toast("Скан запущен…");
        await API.post("/signals/scan");
        UI.toast("Скан завершён", "ok");
        setTimeout(() => this.refresh(), 2500);
      };
      await this.refresh();
    },
    async refresh() {
      const st = document.getElementById("sg-status")?.value || "";
      const sigs = await API.get(`/signals?limit=100${st ? `&status=${st}` : ""}`);
      document.getElementById("sg-list").innerHTML = sigs.length ? sigs.map(signalCard).join("")
        : `<div class="card"><div class="empty">Сигналов нет</div></div>`;
    },
  },

  /* ================= AI-МОДУЛИ ================= */
  modules: {
    async render(el) {
      el.innerHTML = `
        <div class="card"><h3>Аналитические модули</h3>
        <div class="muted tiny" style="margin-bottom:8px">
          Отключение модуля не останавливает остальные: Ensemble перераспределяет веса.
          Если активных модулей меньше минимума — сигналы блокируются.</div>
        <div id="mod-list"></div></div>
        <div class="card" style="margin-top:14px"><h3>Ensemble Engine</h3><div id="ens"></div></div>`;
      await this.refresh();
    },
    async refresh() {
      const [mods, ens] = await Promise.all([API.get("/modules"), API.get("/ensemble")]);
      document.getElementById("mod-list").innerHTML = mods.map(m => `
        <div class="module-row">
          <div style="flex:1">
            <div>${UI.esc(m.title || m.name)} <span class="tag info">вес ${m.weight}</span></div>
            <div class="muted tiny">${UI.esc(m.description)}</div>
            <div class="muted tiny">прогнозов: ${m.stats?.predictions || 0} · hit-rate: ${UI.pct((m.stats?.hit_rate || 0) * 100)}</div>
          </div>
          <label class="switch"><input type="checkbox" data-mod="${m.name}" ${m.enabled ? "checked" : ""}>
            <span class="slider"></span></label>
          <input type="number" step="0.1" min="0" max="5" style="width:68px" data-weight="${m.name}" value="${m.weight}">
          <button class="small" data-params="${m.name}">Параметры</button>
        </div>`).join("");
      document.querySelectorAll("[data-mod]").forEach(cb => cb.onchange = async () => {
        await API.post(`/modules/${cb.dataset.mod}/toggle`, { enabled: cb.checked });
        UI.toast(`Модуль ${cb.dataset.mod}: ${cb.checked ? "включён" : "отключён"}`);
        this.refresh();
      });
      document.querySelectorAll("[data-weight]").forEach(inp => inp.onchange = async () => {
        await API.post(`/modules/${inp.dataset.weight}/weight`, { weight: +inp.value });
        UI.toast("Вес обновлён", "ok");
      });
      document.querySelectorAll("[data-params]").forEach(b => b.onclick = () => this.editParams(b.dataset.params));
      const c = ens.config || {};
      document.getElementById("ens").innerHTML = `
        <div class="row wrap">
          <span>Алгоритм: <b>${c.merge_algorithm}</b></span>
          <span>Минимум модулей: <b>${c.min_active_modules}</b></span>
          <span>Адаптивные веса: <b>${c.adaptive_weights ? "вкл" : "выкл"}</b></span>
          <span>Окно адаптации: <b>${c.adaptive_window}</b></span>
          <span>Сила сигмоиды: <b>${c.sigmoid_gain}</b></span>
        </div>
        <div class="section-title">Адаптивные множители по фактической эффективности</div>
        <div class="bf-breakdown">${Object.entries(ens.adaptive_multipliers || {}).map(([k, v]) =>
          `<span class="tag ${v > 1 ? "ok" : v < 1 ? "warn" : ""}">${k}: ×${UI.fmt(v, 2)}</span>`).join("")}</div>`;
    },
    async editParams(name) {
      const mods = await API.get("/modules");
      const m = mods.find(x => x.name === name);
      const cur = JSON.stringify(m.params, null, 1);
      const el = document.getElementById("mod-list");
      el.insertAdjacentHTML("afterbegin", `<div class="card" id="params-card" style="margin-bottom:12px">
        <h3>Параметры: ${name}</h3>
        <textarea id="params-json" rows="8" style="width:100%">${UI.esc(cur)}</textarea>
        <div class="row" style="margin-top:8px"><button class="primary" id="params-save">Сохранить</button>
        <button id="params-close">Закрыть</button></div></div>`);
      document.getElementById("params-close").onclick = () => document.getElementById("params-card").remove();
      document.getElementById("params-save").onclick = async () => {
        try {
          const params = JSON.parse(document.getElementById("params-json").value);
          await API.post(`/modules/${name}/params`, { params });
          UI.toast("Параметры сохранены", "ok");
          document.getElementById("params-card").remove();
          this.refresh();
        } catch (e) { UI.toast("Ошибка JSON: " + e.message, "err"); }
      };
    },
  },

  /* ================= ИНДИКАТОРЫ ================= */
  indicators: {
    async render(el) {
      el.innerHTML = `
        <div class="card"><h3>Индикаторы Technical Analysis AI</h3>
        <div class="muted tiny" style="margin-bottom:10px">
          Параметры индикаторов задаются через параметры модуля technical_analysis.
          Изменения применяются к следующему анализу.</div>
        <div id="ind-list"></div></div>`;
      await this.refresh();
    },
    async refresh() {
      const mods = await API.get("/modules");
      const tech = mods.find(m => m.name === "technical");
      const IND = ["rsi_n", "ema_fast", "ema_slow", "bb_n", "atr_n", "adx_n", "stoch_k", "vwap_n", "ichimoku", "cci_n", "obv", "mfi_n", "psar"];
      const params = tech?.params || {};
      document.getElementById("ind-list").innerHTML = Object.entries(params).map(([key, val]) => `
        <div class="module-row"><span class="mono">${UI.esc(key)}</span>
          <span>${typeof val === "boolean"
            ? `<label class="switch"><input type="checkbox" data-ind="${key}" ${val ? "checked" : ""}><span class="slider"></span></label>`
            : `<input type="number" step="any" data-ind="${key}" value="${UI.esc(val)}" style="width:100px">`}</span>
        </div>`).join("") || `<div class="empty">Параметров нет</div>`;
      document.querySelectorAll("[data-ind]").forEach(inp => inp.onchange = async () => {
        const val = inp.type === "checkbox" ? inp.checked : Number(inp.value);
        await API.post("/modules/technical/params", { params: { ...params, [inp.dataset.ind]: val } });
        UI.toast("Параметр сохранён", "ok");
      });
    },
  },

  /* ================= КАЧЕСТВО СИГНАЛОВ ================= */
  quality: {
    async render(el) {
      const q = await API.get("/quality");
      el.innerHTML = `
        <div class="grid c2">
          <div class="card">
            <h3>Минимальное качество торгового сигнала (%)</h3>
            <div class="big" id="q-val">${q.threshold_global}%</div>
            <input type="range" class="big" id="q-range" min="0" max="100" value="${q.threshold_global}">
            <div class="row"><input type="number" id="q-num" min="0" max="100" value="${q.threshold_global}" style="width:90px">
            <button class="primary" id="q-save">Применить</button></div>
            <div class="muted tiny" style="margin-top:10px">
              50% — мягкий отбор · 60% — умеренный · 70% — повышенный · 80% — строгий ·
              90% — очень строгий · 95–100% — максимально строгий.
              Порог влияет только на допуск к исполнению; новостная проверка и Risk Engine обязательны всегда.</div>
          </div>
          <div class="card">
            <h3>Веса компонентов качества</h3>
            <div id="q-comp">${Object.entries(q.quality_weights || {}).map(([k, v]) =>
              `<div class="row" style="padding:4px 0"><span>${k}</span><b>${v}</b></div>`).join("")}</div>
            <div class="field" style="margin-top:10px"><label>Требовать новостное подтверждение</label>
              <label class="switch"><input type="checkbox" id="q-news" ${q.require_news_confirmation ? "checked" : ""}>
              <span class="slider"></span></label></div>
            <div class="muted tiny" style="margin-top:8px">Вероятность направления, уверенность моделей,
              итоговый рейтинг и историческая статистика — разные величины и показываются отдельно.</div>
          </div>
        </div>
        <div class="card" style="margin-top:14px"><h3>Пороги по таймфреймам, сторонам и инструментам</h3>
          <div class="row wrap">
            <select id="q-kind"><option value="thresholds_by_tf">Таймфрейм</option>
              <option value="thresholds_by_symbol">Инструмент</option></select>
            <input id="q-key" placeholder="15m или BTCUSDT" style="width:150px">
            <input type="number" id="q-val2" min="0" max="100" placeholder="Порог %" style="width:110px">
            <button id="q-tf-save">Сохранить</button>
          </div>
          <div class="muted tiny" style="margin-top:8px">Отдельные пороги LONG/SHORT: ${q.threshold_long || "global"} / ${q.threshold_short || "global"}</div>
        </div>`;
      const sync = v => { document.getElementById("q-val").textContent = v + "%";
        document.getElementById("q-range").value = v; document.getElementById("q-num").value = v; };
      document.getElementById("q-range").oninput = e => sync(e.target.value);
      document.getElementById("q-num").oninput = e => sync(e.target.value);
      document.getElementById("q-save").onclick = async () => {
        await API.post("/quality", { threshold_global: +document.getElementById("q-num").value });
        UI.toast("Порог качества обновлён", "ok"); UI.updateTopbar();
      };
      document.getElementById("q-news").onchange = async e => {
        await API.post("/quality", { require_news_confirmation: e.target.checked });
        UI.toast("Настройка новостного фильтра сохранена", "ok");
      };
      document.getElementById("q-tf-save").onclick = async () => {
        const kind = document.getElementById("q-kind").value;
        const key = document.getElementById("q-key").value.trim();
        if (!key) { UI.toast("Укажите ключ", "err"); return; }
        await API.post("/quality", { [kind]: { [key]: +document.getElementById("q-val2").value } });
        UI.toast("Порог сохранён", "ok");
      };
    },
  },

  /* ================= НОВОСТИ ================= */
  news: {
    interval: 60000,
    async render(el) {
      el.innerHTML = `
        <div class="card"><h3>Новостной анализ</h3>
          <div class="row wrap"><button id="nw-fetch">Обновить новости</button>
          <span class="muted tiny">Новости — обязательный фильтр: негатив блокирует сигнал,
          отсутствие данных → «Не подтверждён», критические события → пауза новых позиций.</span></div>
          <div id="nw-list"></div></div>`;
      document.getElementById("nw-fetch").onclick = async () => {
        UI.toast("Получение новостей…");
        const r = await API.post("/news/fetch");
        UI.toast(r.error ? `Источники недоступны: ${r.error}` : `Новых новостей: ${r.fetched}`, r.error ? "err" : "ok");
        this.refresh();
      };
      await this.refresh();
    },
    async refresh() {
      const news = await API.get("/news?limit=30");
      document.getElementById("nw-list").innerHTML = news.length ? news.map(n => `
        <div class="news-item"><a href="${n.url}" target="_blank">${UI.esc(n.title)}</a>
          <div class="news-meta">${UI.esc(n.source)} · ${UI.ts(n.published_ts)} ·
          sentiment: <b class="${n.sentiment_score > 0.15 ? "kpi-up" : n.sentiment_score < -0.15 ? "kpi-down" : ""}">${UI.fmt(n.sentiment_score, 2)}</b> ·
          вес источника: ${UI.fmt(n.source_weight, 2)}${n.critical ? ' · <span class="tag err">КРИТИЧЕСКОЕ</span>' : ""}</div></div>`).join("")
        : `<div class="empty">Новостей нет — нажмите «Обновить»</div>`;
    },
  },

  /* ================= АВТОТРЕЙДИНГ ================= */
  trading: {
    async render(el) {
      const [st, cfg] = await Promise.all([API.get("/server/status"), API.get("/server/config")]);
      const modeLabels = { OFF: "Остановлено", LIVE_TESTING: "Live Testing", DEMO: "Демо-счёт", REAL: "Реальная торговля" };
      el.innerHTML = `
        <div class="grid c2">
          <div class="card"><h3>Торговый режим</h3>
            <div class="big">${modeLabels[st.mode] || st.mode}</div>
            <div class="field" style="margin-top:12px"><label>Режим</label>
              <select id="tr-mode">
                <option value="OFF">Остановлено</option>
                <option value="LIVE_TESTING">Live Testing (виртуальная торговля)</option>
                <option value="DEMO">Демо-счёт Bybit</option>
                <option value="REAL">Реальная торговля</option>
              </select></div>
            <div class="row wrap">
              <button class="primary" id="tr-apply">Применить режим</button>
              <button id="tr-auto">${st.auto_trade ? "Выключить автоторговлю" : "Включить автоторговлю"}</button>
              <button class="danger" id="tr-stop">⛔ Остановить всё</button>
              <button id="tr-resume">▶ Возобновить</button>
            </div>
            <div class="muted tiny" style="margin-top:10px">«Остановить всё» — kill-switch:
              новые позиции запрещены, анализ продолжается. Отключение исполнения ордеров
              не останавливает анализ рынка.</div>
          </div>
          <div class="card"><h3>Risk Management</h3>
            <div class="field"><label>Риск на сделку (%)</label>
              <input id="rk-risk" type="number" step="0.1" value="${cfg.risk.risk_per_trade_pct}"></div>
            <div class="field"><label>Макс. открытых позиций</label>
              <input id="rk-maxpos" type="number" value="${cfg.risk.max_open_positions}"></div>
            <div class="field"><label>Лимит дневного убытка (%)</label>
              <input id="rk-dd" type="number" step="0.5" value="${cfg.risk.daily_loss_limit_pct}"></div>
            <div class="field"><label>Макс. плечо</label>
              <input id="rk-lev" type="number" value="${cfg.risk.max_leverage}"></div>
            <button class="primary" id="rk-save">Сохранить риск-настройки</button>
          </div>
        </div>
        <div class="card" style="margin-top:14px"><h3>Сводка торговли</h3><div id="tr-sum"></div></div>`;
      document.getElementById("tr-mode").value = st.mode;
      document.getElementById("tr-apply").onclick = async () => {
        await API.post("/trading/mode", { mode: document.getElementById("tr-mode").value });
        UI.toast("Режим изменён", "ok"); UI.updateTopbar();
      };
      document.getElementById("tr-auto").onclick = async () => {
        await API.post("/trading/auto", { enabled: !st.auto_trade });
        UI.toast("Автоторговля переключена", "ok"); this.render(el);
      };
      document.getElementById("tr-stop").onclick = async () => {
        await API.post("/trading/stop"); UI.toast("Торговля остановлена (kill-switch)", "err"); UI.updateTopbar();
      };
      document.getElementById("tr-resume").onclick = async () => {
        await API.post("/trading/resume"); UI.toast("Торговля возобновлена", "ok"); UI.updateTopbar();
      };
      document.getElementById("rk-save").onclick = async () => {
        await API.post("/server/config", { risk: {
          risk_per_trade_pct: +document.getElementById("rk-risk").value,
          max_open_positions: +document.getElementById("rk-maxpos").value,
          daily_loss_limit_pct: +document.getElementById("rk-dd").value,
          max_leverage: +document.getElementById("rk-lev").value } });
        UI.toast("Риск-настройки сохранены", "ok");
      };
      await this.summary();
    },
    async summary() {
      const s = await API.get("/trading/summary");
      document.getElementById("tr-sum").innerHTML = `
        <div class="grid c4">
          <div><div class="muted tiny">Эквити</div><div class="big">${UI.money(s.equity)}</div></div>
          <div><div class="muted tiny">PnL сегодня</div><div class="big ${s.daily_pnl >= 0 ? "kpi-up" : "kpi-down"}">${UI.money(s.daily_pnl)}</div></div>
          <div><div class="muted tiny">Открытых позиций</div><div class="big">${s.open_positions}</div></div>
          <div><div class="muted tiny">Kill-switch</div><div class="big ${s.kill_switch ? "kpi-down" : ""}">${s.kill_switch ? "АКТИВЕН" : "нет"}</div></div>
        </div>`;
    },
  },

  /* ================= ПОЗИЦИИ ================= */
  positions: {
    interval: 10000,
    async render(el) {
      el.innerHTML = `<div class="card"><h3>Открытые позиции</h3><div id="pos-list"></div></div>`;
      await this.refresh();
    },
    async refresh() {
      const pos = await API.get("/trading/positions");
      document.getElementById("pos-list").innerHTML = pos.length ? pos.map(p => positionRow(p, true)).join("")
        : `<div class="empty">Открытых позиций нет</div>`;
      document.querySelectorAll("[data-close]").forEach(b => b.onclick = async () => {
        await API.post(`/trading/positions/${b.dataset.close}/close`);
        UI.toast("Позиция закрыта", "ok"); this.refresh();
      });
    },
  },

  /* ================= ИСТОРИЯ ================= */
  history: {
    async render(el) {
      el.innerHTML = `<div class="card"><h3>История сделок</h3><div id="hist"></div></div>`;
      await this.refresh();
    },
    async refresh() {
      const rows = await API.get("/history/trades?limit=200");
      document.getElementById("hist").innerHTML = rows.length ? `
        <table><thead><tr><th>Открыта</th><th>Инструмент</th><th>Сторона</th><th class="num">Вход</th>
        <th class="num">Выход</th><th class="num">Размер</th><th class="num">PnL</th><th>Причина</th><th>Режим</th></tr></thead>
        <tbody>${rows.map(t => `<tr><td>${UI.ts(t.opened_at)}</td><td class="mono">${t.symbol}</td>
          <td class="${t.side === "LONG" ? "long" : "short"}">${t.side}</td>
          <td class="num">${UI.fmt(t.entry_price)}</td><td class="num">${UI.fmt(t.exit_price)}</td>
          <td class="num">${UI.fmt(t.qty, 4)}</td>
          <td class="num ${(t.pnl || 0) >= 0 ? "kpi-up" : "kpi-down"}">${UI.money(t.pnl || 0)}</td>
          <td>${t.exit_reason || ""}</td><td>${t.mode}</td></tr>`).join("")}</tbody></table>`
        : `<div class="empty">Сделок пока нет</div>`;
    },
  },

  /* ================= БЭКТЕСТ ================= */
  backtest: {
    async render(el) {
      const cfg = await API.get("/server/config");
      el.innerHTML = `
        <div class="grid c2">
          <div class="card"><h3>Запуск бэктеста</h3>
            <div class="field"><label>Инструмент</label><input id="bt-sym" value="BTCUSDT"></div>
            <div class="field"><label>Таймфрейм</label>
              <select id="bt-tf">${(cfg.trading.timeframes || []).map(t => `<option>${t}</option>`).join("")}</select></div>
            <div class="field"><label>Количество баров</label><input id="bt-bars" type="number" value="600"></div>
            <div class="field"><label>Начальный депозит (USDT)</label><input id="bt-eq" type="number" value="10000"></div>
            <button class="primary" id="bt-run">Запустить</button>
            <div id="bt-progress" style="margin-top:10px"></div>
          </div>
          <div class="card"><h3>Результат</h3><div id="bt-result"><div class="empty">Не запускался</div></div></div>
        </div>
        <div class="card" style="margin-top:14px"><h3>Прошлые запуски</h3><div id="bt-runs"></div></div>`;
      document.getElementById("bt-run").onclick = async () => {
        const body = { symbol: document.getElementById("bt-sym").value,
          tf: document.getElementById("bt-tf").value,
          bars: +document.getElementById("bt-bars").value,
          initial_equity: +document.getElementById("bt-eq").value,
          use_synthetic: document.getElementById("badge-demo")?.classList.contains("hidden") === false };
        document.getElementById("bt-progress").innerHTML = `<span class="spin"></span> Бэктест выполняется…`;
        try {
          const r = await API.post("/backtest/run", body);
          document.getElementById("bt-progress").innerHTML = "";
          document.getElementById("bt-result").innerHTML = backtestResult(r);
          this.loadRuns();
        } catch (e) { document.getElementById("bt-progress").innerHTML = "";
          UI.toast(e.message, "err"); }
      };
      await this.loadRuns();
    },
    async loadRuns() {
      const runs = await API.get("/backtest/runs?limit=20");
      document.getElementById("bt-runs").innerHTML = runs.length ? `
        <table><thead><tr><th>Время</th><th>Инструмент</th><th>ТФ</th><th class="num">Сделок</th>
        <th class="num">Win Rate</th><th class="num">PnL %</th><th class="num">Max DD %</th><th class="num">PF</th></tr></thead>
        <tbody>${runs.map(r => { const m = r.metrics_json || {};
          return `<tr><td>${UI.ts(r.created_at)}</td><td class="mono">${r.symbol}</td><td>${r.tf}</td>
          <td class="num">${m.n_trades ?? "—"}</td><td class="num">${UI.pct((m.win_rate ?? 0) * 100)}</td>
          <td class="num ${(m.total_pnl_pct ?? 0) >= 0 ? "kpi-up" : "kpi-down"}">${(m.total_pnl_pct ?? 0).toFixed(2)}</td>
          <td class="num">${(m.max_drawdown_pct ?? 0).toFixed(2)}</td><td class="num">${UI.fmt(m.profit_factor)}</td></tr>`; }).join("")}</tbody></table>`
        : `<div class="empty">Запусков нет</div>`;
    },
  },

  /* ================= СТАТИСТИКА ================= */
  stats: {
    async render(el) {
      el.innerHTML = `
        <div class="card"><h3>Эффективность моделей (адаптивные веса)</h3>
          <div class="muted tiny" style="margin-bottom:8px">Статистика прогнозов каждой модели:
            количество, hit-rate, precision/recall/F1, средняя доходность, profit factor, просадка.
            Веса Ensemble пересчитываются по этой статистике.</div>
          <div id="st-models"></div></div>
        <div class="card" style="margin-top:14px"><h3>Сводка сигналов и сделок</h3><div id="st-sum"></div></div>
        <div class="card" style="margin-top:14px"><h3>ML-модели</h3><div id="st-ml"></div></div>`;
      await this.refresh();
    },
    async refresh() {
      const [stats, ml] = await Promise.all([API.get("/stats"), API.get("/ml/status")]);
      const rows = Object.values(stats.model_stats || {});
      document.getElementById("st-models").innerHTML = rows.length ? `
        <table><thead><tr><th>Модель</th><th class="num">Прогнозов</th><th class="num">Hit-rate</th>
        <th class="num">Precision</th><th class="num">Recall</th><th class="num">F1</th>
        <th class="num">Avg PnL %</th><th class="num">PF</th></tr></thead>
        <tbody>${rows.map(r => `<tr><td>${r.model}</td><td class="num">${r.predictions}</td>
          <td class="num">${UI.pct((r.hit_rate || 0) * 100)}</td><td class="num">${UI.pct((r.precision_up || 0) * 100)}</td>
          <td class="num">${UI.pct((r.recall_up || 0) * 100)}</td><td class="num">${UI.fmt(r.f1_up, 3)}</td>
          <td class="num">${UI.fmt(r.avg_return)}</td><td class="num">${UI.fmt(r.profit_factor)}</td></tr>`).join("")}</tbody></table>`
        : `<div class="empty">Статистики пока нет — модели начнут накапливать прогнозы после анализа</div>`;
      const sg = stats.signals || {}, tr = stats.trades || {};
      document.getElementById("st-sum").innerHTML = `<div class="grid c4">
        <div><div class="muted tiny">Подтверждено сигналов</div><div class="big">${sg.confirmed ?? 0}</div></div>
        <div><div class="muted tiny">Исполнено</div><div class="big">${sg.executed ?? 0}</div></div>
        <div><div class="muted tiny">Сделок</div><div class="big">${tr.total ?? 0}</div></div>
        <div><div class="muted tiny">Win Rate</div><div class="big">${UI.pct((tr.win_rate ?? 0) * 100)}</div></div></div>`;
      document.getElementById("st-ml").innerHTML = (ml.models || []).length ? `
        <table><thead><tr><th>Инструмент</th><th>ТФ</th><th class="num">Активная версия</th></tr></thead>
        <tbody>${ml.models.map(m => `<tr><td class="mono">${m.symbol}</td><td>${m.tf}</td>
          <td class="num">${m.active_version ? "v" + m.active_version : "не обучена"}</td></tr>`).join("")}</tbody></table>`
        : `<div class="empty">ML-модели не обучены. Обучение: <span class="mono">python -m cma train --symbol BTCUSDT --tf 15m</span></div>`;
    },
  },

  /* ================= BYBIT API ================= */
  bybit: {
    async render(el) {
      el.innerHTML = `
        <div class="grid c2">
          <div class="card"><h3>Ключи Bybit API</h3>
            <div class="muted tiny" style="margin-bottom:10px">
              Ключи хранятся в зашифрованном виде (Fernet). Разрешение на вывод средств не принимается.</div>
            <div id="kb-list"></div>
            <div class="field" style="margin-top:12px"><label>Название</label><input id="kb-name" placeholder="Основной аккаунт"></div>
            <div class="field"><label>API Key</label><input id="kb-key" placeholder="…"></div>
            <div class="field"><label>API Secret</label><input id="kb-secret" type="password" placeholder="…"></div>
            <div class="field"><label>Тип</label><select id="kb-type">
              <option value="demo">Демо-счёт</option><option value="real">Реальный счёт</option></select></div>
            <button class="primary" id="kb-add">Добавить ключ</button>
          </div>
          <div class="card"><h3>Статус подключения</h3><div id="kb-status"></div></div>
        </div>`;
      document.getElementById("kb-add").onclick = async () => {
        try {
          await API.post("/bybit/keys", { label: document.getElementById("kb-name").value,
            network: document.getElementById("kb-type").value,
            api_key: document.getElementById("kb-key").value,
            api_secret: document.getElementById("kb-secret").value });
          UI.toast("Ключ сохранён", "ok"); this.refresh();
        } catch (e) { UI.toast(e.message, "err"); }
      };
      await this.refresh();
    },
    async refresh() {
      const keys = await API.get("/bybit/keys");
      document.getElementById("kb-list").innerHTML = keys.length ? keys.map(k => `
        <div class="module-row"><span>${UI.esc(k.label)} <span class="tag">${k.network}</span>
          <span class="mono muted">${k.api_key_masked}</span></span>
          <span class="row"><button class="small" data-test="${k.id}">Проверить</button>
          <button class="small danger" data-del="${k.id}">Удалить</button></span></div>`).join("")
        : `<div class="empty">Ключей нет</div>`;
      document.querySelectorAll("[data-del]").forEach(b => b.onclick = async () => {
        await API.del(`/bybit/keys/${b.dataset.del}`); UI.toast("Ключ удалён"); this.refresh();
      });
      document.querySelectorAll("[data-test]").forEach(b => b.onclick = async () => {
        const r = await API.post(`/bybit/test?key_id=${encodeURIComponent(b.dataset.test)}`);
        UI.toast(r.ok ? "Подключение успешно" : "Ошибка: " + (r.error || ""), r.ok ? "ok" : "err");
      });
      const st = await API.get("/server/status");
      document.getElementById("kb-status").innerHTML = `
        <div class="row"><span>Bybit подключён</span><b>${st.bybit_configured ? "да" : "нет"}</b></div>
        <div class="row"><span>Режим</span><b>${st.mode}</b></div>
        <div class="row"><span>Демо-данные (синтетика)</span><b>${st.offline_demo ? "да" : "нет"}</b></div>`;
    },
  },

  /* ================= СЕРВЕР ================= */
  server: {
    interval: 15000,
    async render(el) {
      el.innerHTML = `
        <div class="grid c3" id="sv-kpis"></div>
        <div class="grid c2" style="margin-top:14px">
          <div class="card"><h3>Управление</h3>
            <div class="row wrap">
              <button id="sv-backup">Создать резервную копию</button>
              <button id="sv-pause">Пауза анализа</button>
            </div>
            <div class="muted tiny" style="margin-top:10px">Пауза анализа останавливает скан рынка,
              но не останавливает мониторинг открытых позиций и Risk Engine.</div>
          </div>
          <div class="card"><h3>Логи</h3><pre class="logs" id="sv-logs"></pre></div>
        </div>`;
      document.getElementById("sv-backup").onclick = async () => {
        const r = await API.post("/server/backup");
        UI.toast(`Резервная копия: ${r.path || r.file || "создана"}`, "ok");
      };
      document.getElementById("sv-pause").onclick = async () => {
        const st = await API.get("/server/status");
        await API.post("/trading/pause-analysis", { enabled: !st.analysis_enabled });
        UI.toast(st.analysis_enabled ? "Анализ на паузе" : "Анализ возобновлён");
        this.refresh();
      };
      await this.refresh();
    },
    async refresh() {
      const [st, logs] = await Promise.all([API.get("/server/status"), API.get("/server/logs?lines=60")]);
      document.getElementById("sv-kpis").innerHTML = `
        <div class="card"><h3>Режим</h3><div class="big" style="font-size:20px">${st.mode}</div>
          <div class="sub">автотрейдинг: ${st.auto_trade ? "вкл" : "выкл"}</div></div>
        <div class="card"><h3>Позиции</h3><div class="big">${st.trading?.open_positions ?? 0}</div>
          <div class="sub">kill-switch: ${st.trading?.kill_switch ? "АКТИВЕН" : "нет"}</div></div>
        <div class="card"><h3>Анализ</h3><div class="big">${st.analysis_enabled ? "работает" : "пауза"}</div>
          <div class="sub">версия: ${st.version || "—"}</div></div>`;
      document.getElementById("sv-logs").textContent = (logs.lines || []).join("\n") || "Логов пока нет";
    },
  },

  /* ================= НАСТРОЙКИ ================= */
  settings: {
    async render(el) {
      const cfg = await API.get("/server/config");
      const profiles = await API.get("/profiles");
      el.innerHTML = `
        <div class="grid c2">
          <div class="card"><h3>Система</h3>
            <div class="field"><label>Инструменты (через запятую)</label>
              <input id="set-syms" value="${(cfg.trading.symbols || []).join(", ")}"></div>
            <div class="field"><label>Таймфреймы</label>
              <input id="set-tfs" value="${(cfg.trading.timeframes || []).join(", ")}"></div>
            <div class="field"><label>Режим сканирования</label>
              <select id="set-scan"><option value="watchlist">watchlist</option><option value="top_volume">top_volume</option></select></div>
            <button class="primary" id="set-save">Сохранить</button>
          </div>
          <div class="card"><h3>Профили настроек</h3>
            <div id="prof-list">${profiles.map(p => `
              <div class="module-row"><span>${UI.esc(p.name)} ${p.is_active ? '<span class="tag ok">активен</span>' : ""}</span>
              <span class="row"><button class="small" data-act="${p.id}">Активировать</button>
              <button class="small danger" data-pdel="${p.id}">Удалить</button></span></div>`).join("") || '<div class="empty">Профилей нет</div>'}</div>
            <div class="field" style="margin-top:12px"><label>Новый профиль</label>
              <input id="prof-name" placeholder="Консервативный"></div>
            <button id="prof-add">Создать профиль из текущей конфигурации</button>
          </div>
        </div>
        <div class="card" style="margin-top:14px"><h3>Полная конфигурация (JSON)</h3>
          <textarea id="cfg-json" rows="14" style="width:100%">${UI.esc(JSON.stringify(cfg, null, 1))}</textarea>
          <div class="row" style="margin-top:8px"><button class="primary" id="cfg-save">Применить JSON</button>
          <span class="muted tiny">Конфигурация сохраняется на диск и переживает перезапуск.</span></div>
        </div>`;
      document.getElementById("set-scan").value = cfg.trading.scan_mode;
      document.getElementById("set-save").onclick = async () => {
        await API.post("/server/config", { trading: {
          symbols: document.getElementById("set-syms").value.split(",").map(s => s.trim()).filter(Boolean),
          timeframes: document.getElementById("set-tfs").value.split(",").map(s => s.trim()).filter(Boolean),
          scan_mode: document.getElementById("set-scan").value } });
        UI.toast("Настройки сохранены", "ok");
      };
      document.getElementById("cfg-save").onclick = async () => {
        try {
          await API.post("/server/config", JSON.parse(document.getElementById("cfg-json").value));
          UI.toast("Конфигурация применена", "ok");
        } catch (e) { UI.toast(e.message, "err"); }
      };
      document.getElementById("prof-add").onclick = async () => {
        const name = document.getElementById("prof-name").value.trim();
        if (!name) { UI.toast("Укажите имя профиля", "err"); return; }
        await API.post(`/profiles/${encodeURIComponent(name)}`);
        UI.toast("Профиль создан", "ok"); this.render(el);
      };
      document.querySelectorAll("[data-act]").forEach(b => b.onclick = async () => {
        await API.post(`/profiles/${encodeURIComponent(b.dataset.act)}/activate`);
        UI.toast("Профиль активирован", "ok"); this.render(el);
      });
      document.querySelectorAll("[data-pdel]").forEach(b => b.onclick = async () => {
        await API.del(`/profiles/${encodeURIComponent(b.dataset.pdel)}`);
        UI.toast("Профиль удалён"); this.render(el);
      });
    },
  },
};

/* ---------- общие компоненты ---------- */
function signalRow(s) {
  return `<div class="module-row">
    <span class="${s.side === "LONG" ? "long" : "short"}">${s.side} ${s.symbol} · ${s.tf || ""}</span>
    <span class="muted tiny">${UI.ts(s.created_at)}</span>
    <span class="tag ${s.status === "CONFIRMED" ? "ok" : s.status === "REJECTED" ? "err" : "warn"}">${s.status}</span>
    <span class="num">${UI.pct(s.quality)}</span></div>`;
}
function signalCard(s) {
  const bd = s.quality_breakdown || {};
  const comps = bd.components || {};
  return `<div class="card" style="margin-bottom:12px">
    <div class="row wrap">
      <span class="${s.side === "LONG" ? "long" : "short"}" style="font-size:16px">${s.side} ${s.symbol}</span>
      <span class="tag">${s.tf}</span><span class="tag info">${UI.esc(s.regime_label || s.regime || "")}</span>
      <span class="tag ${s.status === "CONFIRMED" ? "ok" : s.status === "REJECTED" ? "err" : "warn"}">${s.status}</span>
      <span class="muted tiny">${UI.ts(s.created_at)}</span>
    </div>
    <div class="grid c4" style="margin-top:10px">
      <div><div class="muted tiny">Вход</div><b class="mono">${UI.fmt(s.entry)}</b></div>
      <div><div class="muted tiny">Stop Loss</div><b class="mono">${UI.fmt(s.stop_loss)}</b></div>
      <div><div class="muted tiny">Take Profit</div><b class="mono">${UI.fmt(s.take_profit)}</b></div>
      <div><div class="muted tiny">Risk/Reward</div><b class="mono">${UI.fmt(s.rr)}</b></div>
    </div>
    <div class="quality-bar" style="margin-top:10px">
      <span class="muted tiny">Качество</span>
      <div class="progress"><div style="width:${s.quality}%"></div></div>
      <b>${UI.pct(s.quality)}</b>
      <span class="muted tiny">AI ${UI.pct((s.ai_confidence || 0) * 100)} · P ${UI.pct((s.p_direction || 0) * 100)}</span>
    </div>
    <div class="bf-breakdown">
      ${Object.entries(comps).map(([k, v]) => `<span class="tag">${k}: ${UI.fmt(v, 3)}</span>`).join("")}
      ${s.historical_hit_rate !== null && s.historical_hit_rate !== undefined
        ? `<span class="tag ok">исторический hit-rate: ${UI.pct(s.historical_hit_rate * 100)}</span>` : ""}
    </div>
    <div class="muted tiny" style="margin-top:8px">${UI.esc((s.rationale || []).join(" · "))}</div>
    <div class="muted tiny">Новости: ${UI.esc(s.news_verdict || "—")} · ${UI.esc(s.news_summary || "")} · действует до ${UI.ts(s.valid_until)}</div>
  </div>`;
}
function positionRow(p, withClose = false) {
  return `<div class="module-row">
    <span class="${p.side === "LONG" ? "long" : "short"}">${p.side} ${p.symbol}</span>
    <span class="mono muted">${UI.fmt(p.entry_price)} · qty ${UI.fmt(p.qty, 4)}</span>
    <span class="num ${p.unrealized_pnl >= 0 ? "kpi-up" : "kpi-down"}">${UI.money(p.unrealized_pnl || 0)}</span>
    <span class="tag">${p.leverage ? "x" + p.leverage : ""}</span>
    ${withClose ? `<button class="small danger" data-close="${p.symbol}">Закрыть</button>` : ""}
  </div>`;
}
function backtestResult(r) {
  const m = r.metrics || {};
  return `<div class="grid c3">
    <div><div class="muted tiny">Сделок</div><div class="big">${m.n_trades}</div></div>
    <div><div class="muted tiny">Win Rate</div><div class="big">${UI.pct((m.win_rate || 0) * 100)}</div></div>
    <div><div class="muted tiny">PnL</div><div class="big ${m.total_pnl_pct >= 0 ? "kpi-up" : "kpi-down"}">${(m.total_pnl_pct || 0).toFixed(2)}%</div></div>
    <div><div class="muted tiny">Profit Factor</div><div class="big">${UI.fmt(m.profit_factor)}</div></div>
    <div><div class="muted tiny">Max Drawdown</div><div class="big">${(m.max_drawdown_pct || 0).toFixed(2)}%</div></div>
    <div><div class="muted tiny">Sharpe</div><div class="big">${UI.fmt(m.sharpe)}</div></div>
  </div>
  <div class="muted tiny" style="margin-top:8px">Комиссии, проскальзывание и funding учтены.
  Look-ahead bias исключён: сигнал на закрытии бара i, исполнение по открытию i+1.</div>`;
}
