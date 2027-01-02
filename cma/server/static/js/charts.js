/* CMA Charts — компактный canvas-рендер (линии/свечи/объёмы), без CDN */
const CCharts = {
  _prep(canvas, data, opts = {}) {
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth || opts.width || 600;
    const h = opts.height || 220;
    canvas.width = w * dpr; canvas.height = h * dpr;
    canvas.style.height = h + "px";
    const ctx = canvas.getContext("2d");
    ctx.scale(dpr, dpr);
    return { ctx, w, h };
  },
  _nice(min, max) {
    if (min === max) { const d = Math.abs(min) * 0.05 || 1; return [min - d, max + d]; }
    return [min, max];
  },
  line(canvas, series, opts = {}) {
    // series: [{name, color, data:[{x,y}], fill?}]
    const { ctx, w, h } = this._prep(canvas, series, opts);
    const pad = { l: 46, r: 10, t: 10, b: 20 };
    let ys = series.flatMap(s => s.data.map(p => p.y));
    if (!ys.length) return;
    let [minY, maxY] = this._nice(Math.min(...ys), Math.max(...ys));
    const xs = series[0].data.map(p => p.x);
    const minX = Math.min(...xs), maxX = Math.max(...xs) || 1;
    const X = x => pad.l + (x - minX) / (maxX - minX || 1) * (w - pad.l - pad.r);
    const Y = y => pad.t + (1 - (y - minY) / (maxY - minY || 1)) * (h - pad.t - pad.b);
    ctx.clearRect(0, 0, w, h);
    // сетка
    ctx.strokeStyle = "rgba(35,45,63,.7)"; ctx.fillStyle = "#8b96a8";
    ctx.font = "10px ui-monospace"; ctx.lineWidth = 1;
    for (let i = 0; i <= 4; i++) {
      const y = pad.t + i * (h - pad.t - pad.b) / 4;
      ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(w - pad.r, y); ctx.stroke();
      const val = maxY - i * (maxY - minY) / 4;
      ctx.fillText(this._fmt(val), 4, y + 3);
    }
    for (const s of series) {
      if (!s.data.length) continue;
      ctx.beginPath();
      s.data.forEach((p, i) => i ? ctx.lineTo(X(p.x), Y(p.y)) : ctx.moveTo(X(p.x), Y(p.y)));
      ctx.strokeStyle = s.color; ctx.lineWidth = s.width || 1.6; ctx.stroke();
      if (s.fill) {
        const g = ctx.createLinearGradient(0, pad.t, 0, h);
        g.addColorStop(0, s.color + "33"); g.addColorStop(1, s.color + "00");
        ctx.lineTo(X(s.data[s.data.length - 1].x), h - pad.b);
        ctx.lineTo(X(s.data[0].x), h - pad.b);
        ctx.closePath(); ctx.fillStyle = g; ctx.fill();
      }
    }
    if (opts.levels) for (const lv of opts.levels) {
      ctx.setLineDash([4, 4]); ctx.strokeStyle = lv.color; ctx.beginPath();
      ctx.moveTo(pad.l, Y(lv.y)); ctx.lineTo(w - pad.r, Y(lv.y)); ctx.stroke(); ctx.setLineDash([]);
    }
  },
  candles(canvas, candles, opts = {}) {
    // candles: [{t,o,h,l,c,v}]
    const { ctx, w, h } = this._prep(canvas, candles, opts);
    const pad = { l: 46, r: 10, t: 10, b: 46 };
    const priceH = h - pad.t - pad.b;
    let [minY, maxY] = this._nice(Math.min(...candles.map(c => c.l)), Math.max(...candles.map(c => c.h)));
    const maxV = Math.max(...candles.map(c => c.v)) || 1;
    const cw = (w - pad.l - pad.r) / candles.length;
    const Y = y => pad.t + (1 - (y - minY) / (maxY - minY || 1)) * priceH;
    ctx.clearRect(0, 0, w, h);
    ctx.strokeStyle = "rgba(35,45,63,.7)"; ctx.fillStyle = "#8b96a8"; ctx.font = "10px ui-monospace";
    for (let i = 0; i <= 4; i++) {
      const y = pad.t + i * priceH / 4;
      ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(w - pad.r, y); ctx.stroke();
      ctx.fillText(this._fmt(maxY - i * (maxY - minY) / 4), 4, y + 3);
    }
    candles.forEach((c, i) => {
      const x = pad.l + i * cw + cw / 2;
      const up = c.c >= c.o;
      const col = up ? "#34d399" : "#f87171";
      // объём
      const vh = (c.v / maxV) * 26;
      ctx.fillStyle = up ? "rgba(52,211,153,.25)" : "rgba(248,113,113,.25)";
      ctx.fillRect(x - cw * 0.35, h - pad.b / 2 + 6 - vh, cw * 0.7, vh);
      // тело
      ctx.strokeStyle = col; ctx.fillStyle = col;
      ctx.beginPath(); ctx.moveTo(x, Y(c.h)); ctx.lineTo(x, Y(c.l)); ctx.stroke();
      const yo = Y(c.o), yc = Y(c.c);
      ctx.fillRect(x - cw * 0.32, Math.min(yo, yc), cw * 0.64, Math.max(Math.abs(yc - yo), 1));
    });
    // подписи времени
    const step = Math.ceil(candles.length / 6);
    for (let i = 0; i < candles.length; i += step) {
      const d = new Date(candles[i].t);
      ctx.fillStyle = "#8b96a8";
      ctx.fillText(`${d.getDate()}.${d.getMonth() + 1} ${String(d.getHours()).padStart(2, "0")}:00`,
        pad.l + i * cw, h - 8);
    }
    if (opts.levels) for (const lv of opts.levels) {
      ctx.setLineDash([4, 4]); ctx.strokeStyle = lv.color; ctx.beginPath();
      ctx.moveTo(pad.l, Y(lv.y)); ctx.lineTo(w - pad.r, Y(lv.y)); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle = lv.color; ctx.fillText(lv.label || "", pad.l + 2, Y(lv.y) - 3);
    }
  },
  _fmt(v) {
    if (!isFinite(v)) return "—";
    if (Math.abs(v) >= 1000) return v.toFixed(0);
    if (Math.abs(v) >= 1) return v.toFixed(2);
    return v.toFixed(4);
  }
};
