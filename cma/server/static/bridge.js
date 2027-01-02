/* CMA Android Bridge: подключает веб-пульт к нативному мосту window.CMA.
 * Подключение к Backend выбирается экраном настройки при первом запуске
 * или экраном ошибки сети. На устройстве сохраняются только URL сервера и JWT.
 */
(function () {
  const NATIVE = (typeof window.CMA !== "undefined") ? window.CMA : null;
  function parse(raw) {
    try { return JSON.parse(raw); } catch (e) { return { ok: false }; }
  }
  function setupUrl() {
    if (!NATIVE) return;
    const box = document.createElement("div");
    box.id = "cma-native-setup";
    box.style.cssText = "position:fixed;inset:0;z-index:99999;background:#0b1220;color:#e5e7eb;display:flex;align-items:center;justify-content:center;padding:20px;font:15px/1.5 system-ui,sans-serif";
    box.innerHTML = '<div style="max-width:420px;width:100%;background:#111c31;border:1px solid #1e293b;border-radius:14px;padding:24px">' +
      '<h2 style="color:#22d3ee;margin:0 0 8px">CMA — подключение к Backend</h2>' +
      '<p style="color:#94a3b8;margin:0 0 16px">Укажите адрес запущенного CMA Backend (Ubuntu VPS или сервер в локальной сети). Все расчёты и ключи остаются на сервере.</p>' +
      '<label style="display:block;margin-bottom:6px">URL сервера</label>' +
      '<input id="cma-url-input" style="width:100%;padding:10px;border-radius:8px;border:1px solid #334155;background:#0b1220;color:#e5e7eb;font:inherit" placeholder="http://192.168.1.100:8000">' +
      '<button id="cma-url-go" style="width:100%;margin-top:12px;padding:11px;border:0;border-radius:8px;background:#0891b2;color:#fff;font:inherit;font-weight:600">Подключить и открыть пульт</button>' +
      '<p id="cma-url-msg" style="color:#f87171;min-height:20px;margin:10px 0 0"></p></div>';
    document.body.appendChild(box);
    const inp = box.querySelector("#cma-url-input");
    const msg = box.querySelector("#cma-url-msg");
    inp.value = parse(NATIVE.getServerUrl()).value || "";
    box.querySelector("#cma-url-go").onclick = function () {
      const url = inp.value.trim().replace(/\/+$/, "");
      if (!/^https?:\/\/[^\s/]+(:[0-9]+)?$/.test(url)) {
        msg.textContent = "Некорректный адрес: нужен http://... или https://...";
        return;
      }
      const r = parse(NATIVE.setServerUrl(url));
      if (!r.ok) { msg.textContent = r.error || "Не удалось сохранить адрес"; return; }
      location.href = url + "/";
    };
  }
  function patch() {
    const hasUI = (typeof API !== "undefined" && typeof UI !== "undefined");
    if (NATIVE && hasUI) {
      const saved = parse(NATIVE.getToken());
      if (saved.ok && saved.value && !localStorage.getItem("cma_token")) {
        localStorage.setItem("cma_token", saved.value);
      }
      const origPost = API.post.bind(API);
      API.post = function (path, body) {
        return origPost(path, body).then(function (res) {
          if (path === "/auth/login" || path === "/auth/bootstrap") {
            if (res && res.token && NATIVE.setToken) NATIVE.setToken(res.token);
          }
          return res;
        });
      };
      const origToast = UI.toast.bind(UI);
      UI.toast = function (msg, type) {
        origToast(msg, type);
        if (type === "err" && NATIVE.notify) { try { NATIVE.notify("CMA", String(msg)); } catch (e) {} }
      };
    }
    // Экран настройки нужен и во встроенной оболочке (без core.js/views.js),
    // поэтому вызывается вне блока hasUI.
    if (NATIVE && (location.protocol === "about:" || location.href.startsWith("data:"))) {
      if (document.body) setupUrl();
      else document.addEventListener("DOMContentLoaded", setupUrl);
    }
    window.addEventListener("offline", function () {
      if (UI && UI.toast) UI.toast("Нет сети: проверьте подключение к CMA Backend", "err");
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", patch);
  else patch();
})();
