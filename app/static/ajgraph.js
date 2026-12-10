"use strict";
/* Картотека «А ты знал?»: граф знаний и рассуждений редакции на canvas.
   Силовая раскладка (своя, без библиотек), масштаб колесом и щипком, перетаскивание узлов, фильтры по классам онтологии,
   поиск, карточка узла с происхождением каждой связи. Схема онтологии рисуется тем же движком. */

const AJG = {
  colors: {
    company: "#4C7BD9", asset: "#A0703C", facility: "#D9912B", vessel: "#2AA198", route: "#7FA33A", region: "#8A99A8",
    commodity: "#D9574A", market: "#9B6BD6", technology: "#3FA7D6", concept: "#B19C55", regulation: "#C2456E", person: "#E07BB0",
    event: "#E0703A", metric: "#45A874",
    note: "#94A3B3", model: "#3E9E6E", evidence: "#4C7BD9", hypothesis: "#D9574A", finding: "#D9A62B", forecast: "#9B6BD6",
  },
  shapes: { note: "square", model: "square", evidence: "triangle", hypothesis: "diamond", finding: "hexagon", forecast: "star" },
  edge: { "факт": "#4C7BD9", "расчёт": "#3E9E6E", "прогноз": "#9B6BD6", "версия": "#D9574A" },
  lbl: { "факт": "fact", "расчёт": "calc", "прогноз": "fc", "версия": "ver", "связь": "link" },
  onto: null,
};

async function ajOnto() {
  if (!AJG.onto) AJG.onto = await api("/api/aj/ontology");
  return AJG.onto;
}
const ajCls = k => (AJG.onto?.classes || []).find(c => c.key === k) || { key: k, label: k, layer: "k", desc: "" };
const ajRel = k => (AJG.onto?.relations || []).find(r => r.key === k) || { key: k, label: k };

/* ---------- движок ---------- */
class AjCanvas {
  constructor(host, opts = {}) {
    this.host = host; this.opts = opts;
    this.cv = h("canvas", { class: "ajg-cv", tabindex: 0, role: "img", "aria-label": opts.label || "Граф картотеки" });
    this.tip = h("div", { class: "ajg-tip", hidden: true });
    host.append(this.cv, this.tip);
    this.ctx = this.cv.getContext("2d");
    this.view = { x: 0, y: 0, k: 1 };
    this.nodes = []; this.edges = []; this.byId = new Map();
    this.hidden = new Set(); this.sel = null; this.hover = null; this.match = null; this.alpha = 0; this.raf = 0;
    this.reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(host);
    this.bind();
    this.resize();
  }
  destroy() { cancelAnimationFrame(this.raf); this.ro.disconnect(); this.dead = true; }

  setData(nodes, edges, { target = null, edgeLabels = false, layoutSeed = null } = {}) {
    const old = this.byId;
    this.target = target; this.edgeLabels = edgeLabels;
    const types = [...new Set(nodes.map(n => n.type))];
    this.nodes = nodes.map(n => {
      const o = old.get(n.id);
      const a = (types.indexOf(n.type) / Math.max(1, types.length)) * Math.PI * 2 + Math.random() * 0.6;
      const R = 60 + Math.random() * 220;
      return { ...n, x: o ? o.x : n.id === target ? 0 : Math.cos(a) * R, y: o ? o.y : n.id === target ? 0 : Math.sin(a) * R, vx: 0, vy: 0, fixed: o?.fixed || n.id === target,
        r: n.r || Math.min(24, 7 + 2.4 * Math.sqrt(n.deg || 0)) + (n.id === target ? 6 : 0) };
    });
    this.byId = new Map(this.nodes.map(n => [n.id, n]));
    this.edges = edges.map(e => ({ ...e, s: this.byId.get(e.src ?? e.s), d: this.byId.get(e.dst ?? e.d) })).filter(e => e.s && e.d);
    this.adj = new Map(this.nodes.map(n => [n.id, new Set()]));
    for (const e of this.edges) { this.adj.get(e.s.id).add(e.d.id); this.adj.get(e.d.id).add(e.s.id); }
    const fresh = !old.size;
    this.heat(fresh ? 1 : 0.5);
    if (fresh) { for (let i = 0; i < (this.reduce ? 400 : 160); i++) this.step(); this.fit(); this.autoFit = !this.reduce; }
    this.draw();
  }

  visible(n) { return !this.hidden.has(n.type) && !this.hidden.has("layer:" + n.layer); }

  /* силы: отталкивание по сетке, пружины связей, притяжение к центру */
  step() {
    const ns = this.nodes.filter(n => this.visible(n)), a = this.alpha || 0.3;
    const cell = 110, grid = new Map();
    for (const n of ns) { const k = Math.floor(n.x / cell) + "," + Math.floor(n.y / cell); (grid.get(k) || grid.set(k, []).get(k)).push(n); }
    for (const n of ns) {
      const cx = Math.floor(n.x / cell), cy = Math.floor(n.y / cell);
      for (let i = -2; i <= 2; i++) for (let j = -2; j <= 2; j++) {
        const g = grid.get((cx + i) + "," + (cy + j)); if (!g) continue;
        for (const m of g) {
          if (m === n) continue;
          let dx = n.x - m.x, dy = n.y - m.y, d2 = dx * dx + dy * dy;
          if (d2 > 240 * 240) continue;
          if (d2 < 1) { dx = Math.random() - 0.5; dy = Math.random() - 0.5; d2 = 1; }
          const minD = n.r + m.r + 10, f = ((this.edgeLabels ? 2600 : 900) + (d2 < minD * minD ? 4000 : 0)) / d2;
          n.vx += dx * f * a * 0.5; n.vy += dy * f * a * 0.5;
        }
      }
    }
    for (const e of this.edges) {
      if (!this.visible(e.s) || !this.visible(e.d)) continue;
      const dx = e.d.x - e.s.x, dy = e.d.y - e.s.y, d = Math.hypot(dx, dy) || 1;
      const L = (this.edgeLabels ? 150 : 46) + e.s.r + e.d.r, f = (d - L) / d * 0.06 * a;
      e.s.vx += dx * f; e.s.vy += dy * f; e.d.vx -= dx * f; e.d.vy -= dy * f;
    }
    for (const n of ns) {
      n.vx -= n.x * 0.004 * a; n.vy -= n.y * 0.004 * a;
      if (n.fixed || n === this.drag) { n.vx = n.vy = 0; continue; }
      n.vx *= 0.6; n.vy *= 0.6;
      const v = Math.hypot(n.vx, n.vy); if (v > 30) { n.vx *= 30 / v; n.vy *= 30 / v; }
      n.x += n.vx; n.y += n.vy;
    }
    this.alpha *= 0.985;
  }
  heat(a) {
    this.alpha = Math.max(this.alpha, a);
    if (this.reduce) { for (let i = 0; i < 120; i++) this.step(); this.alpha = 0; return this.draw(); }
    if (!this.raf) this.loop();
  }
  loop() {
    this.raf = requestAnimationFrame(() => {
      this.raf = 0;
      if (this.dead) return;
      this.step();
      if (this.autoFit && this.alpha < 0.08) { this.autoFit = false; this.fit(); }
      this.draw();
      if (this.alpha > 0.02) this.loop();
    });
  }

  resize() {
    const r = this.host.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
    this.W = Math.max(200, r.width); this.H = Math.max(200, r.height);
    this.cv.width = this.W * dpr; this.cv.height = this.H * dpr;
    this.cv.style.width = this.W + "px"; this.cv.style.height = this.H + "px";
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.draw();
  }
  fit(pad = 40) {
    const ns = this.nodes.filter(n => this.visible(n));
    if (!ns.length) return;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const n of ns) { x0 = Math.min(x0, n.x - n.r); y0 = Math.min(y0, n.y - n.r); x1 = Math.max(x1, n.x + n.r); y1 = Math.max(y1, n.y + n.r); }
    const k = Math.min(2, Math.max(0.15, Math.min((this.W - pad * 2) / (x1 - x0 || 1), (this.H - pad * 2) / (y1 - y0 || 1))));
    this.view = { k, x: -(x0 + x1) / 2 * k, y: -(y0 + y1) / 2 * k };
    this.draw();
  }
  centerOn(n, k) {
    this.view.k = k || Math.max(this.view.k, 1.1);
    this.view.x = -n.x * this.view.k; this.view.y = -n.y * this.view.k;
    this.draw();
  }
  toWorld(px, py) { return [(px - this.W / 2 - this.view.x) / this.view.k, (py - this.H / 2 - this.view.y) / this.view.k]; }
  hit(px, py) {
    const [x, y] = this.toWorld(px, py);
    let best = null, bd = Infinity;
    for (const n of this.nodes) {
      if (!this.visible(n)) continue;
      const d = Math.hypot(n.x - x, n.y - y);
      if (d < n.r + 6 / this.view.k && d < bd) { best = n; bd = d; }
    }
    return best;
  }

  bind() {
    const cv = this.cv, pts = new Map();
    let down = null, pinch = null;
    const pos = e => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    cv.addEventListener("pointerdown", e => {
      cv.setPointerCapture(e.pointerId);
      this.autoFit = false;
      pts.set(e.pointerId, pos(e));
      if (pts.size === 2) { const [a, b] = [...pts.values()]; pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]), k: this.view.k }; down = null; return; }
      const [px, py] = pos(e), n = this.hit(px, py);
      down = { px, py, n, vx: this.view.x, vy: this.view.y, moved: false };
      if (n) { this.drag = n; }
    });
    cv.addEventListener("pointermove", e => {
      const [px, py] = pos(e);
      if (pts.has(e.pointerId)) pts.set(e.pointerId, [px, py]);
      if (pinch && pts.size === 2) {
        const [a, b] = [...pts.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
        this.zoomAt((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, pinch.k * d / pinch.d / this.view.k);
        return;
      }
      if (down) {
        if (Math.hypot(px - down.px, py - down.py) > 4) down.moved = true;
        if (down.n && down.moved) { const [x, y] = this.toWorld(px, py); down.n.x = x; down.n.y = y; down.n.fixed = true; this.heat(0.2); }
        else if (!down.n && down.moved) { this.view.x = down.vx + px - down.px; this.view.y = down.vy + py - down.py; this.draw(); }
        return;
      }
      const n = this.hit(px, py);
      if (n !== this.hover) { this.hover = n; cv.style.cursor = n ? "pointer" : "grab"; this.draw(); }
      this.showTip(n, px, py);
    });
    const up = e => {
      pts.delete(e.pointerId);
      if (pts.size < 2) pinch = null;
      if (down && !down.moved) this.select(down.n);
      this.drag = null; down = null;
    };
    cv.addEventListener("pointerup", up);
    cv.addEventListener("pointercancel", up);
    cv.addEventListener("pointerleave", () => { this.hover = null; this.tip.hidden = true; this.draw(); });
    cv.addEventListener("dblclick", e => { const [px, py] = pos(e), n = this.hit(px, py); if (n) { n.fixed = n.id === this.target; this.heat(0.3); this.centerOn(n, 1.4); } });
    cv.addEventListener("wheel", e => { e.preventDefault(); this.autoFit = false; const [px, py] = pos(e); this.zoomAt(px, py, Math.exp(-e.deltaY * 0.0015)); }, { passive: false });
    cv.addEventListener("keydown", e => {
      const s = 60;
      if (e.key === "+" || e.key === "=") this.zoomAt(this.W / 2, this.H / 2, 1.2);
      else if (e.key === "-") this.zoomAt(this.W / 2, this.H / 2, 1 / 1.2);
      else if (e.key === "ArrowLeft") this.view.x += s; else if (e.key === "ArrowRight") this.view.x -= s;
      else if (e.key === "ArrowUp") this.view.y += s; else if (e.key === "ArrowDown") this.view.y -= s;
      else if (e.key === "Escape") this.select(null);
      else if (e.key === "0") this.fit();
      else return;
      e.preventDefault(); this.draw();
    });
  }
  zoomAt(px, py, f) {
    const k = Math.min(4, Math.max(0.08, this.view.k * f)), [wx, wy] = this.toWorld(px, py);
    this.view.k = k;
    this.view.x = px - this.W / 2 - wx * k; this.view.y = py - this.H / 2 - wy * k;
    this.draw();
  }
  select(n) {
    this.sel = n || null;
    this.draw();
    this.opts.onSelect && this.opts.onSelect(this.sel);
  }
  selectId(id) { const n = this.byId.get(id); if (n) { this.select(n); this.centerOn(n); } }
  showTip(n, px, py) {
    if (!n) { this.tip.hidden = true; return; }
    const t = (this.opts.tip || (x => x.name))(n);
    this.tip.textContent = t;
    this.tip.hidden = false;
    this.tip.style.left = Math.min(this.W - 220, px + 14) + "px";
    this.tip.style.top = (py + 14) + "px";
  }

  /* ---------- рисование ---------- */
  draw() {
    if (this.dead || !this.W) return;
    const c = this.ctx, cs = getComputedStyle(this.host);
    const ink = cs.getPropertyValue("--ink").trim() || "#0A1724", ink3 = cs.getPropertyValue("--ink-3").trim() || "#7D8E9F";
    const paper = cs.getPropertyValue("--paper").trim() || "#fff", bad = "#E0533F";
    c.clearRect(0, 0, this.W, this.H);
    c.save();
    c.translate(this.W / 2 + this.view.x, this.H / 2 + this.view.y);
    c.scale(this.view.k, this.view.k);
    const k = this.view.k, focus = this.sel || this.hover;
    const near = focus ? this.adj.get(focus.id) : null;
    const lit = n => !focus || n === focus || near.has(n.id);
    const dimNode = n => (this.match && !this.match.has(n.id)) || (focus && !lit(n));
    // связи
    for (const e of this.edges) {
      if (!this.visible(e.s) || !this.visible(e.d)) continue;
      const on = focus && (e.s === focus || e.d === focus);
      const col = AJG.edge[e.l] || ink3;
      c.globalAlpha = focus ? (on ? 0.95 : 0.08) : this.match ? 0.12 : (e.l === "связь" ? 0.35 : 0.6);
      c.strokeStyle = col;
      c.lineWidth = (on ? 2 : 1) * (1 + Math.log2(e.n || 1) * 0.5) / Math.max(0.6, k);
      c.setLineDash(e.l === "версия" ? [5 / k, 4 / k] : e.l === "прогноз" ? [2 / k, 3 / k] : []);
      const dx = e.d.x - e.s.x, dy = e.d.y - e.s.y, d = Math.hypot(dx, dy) || 1, ux = dx / d, uy = dy / d;
      const x1 = e.s.x + ux * e.s.r, y1 = e.s.y + uy * e.s.r, x2 = e.d.x - ux * (e.d.r + 2), y2 = e.d.y - uy * (e.d.r + 2);
      c.beginPath(); c.moveTo(x1, y1); c.lineTo(x2, y2); c.stroke();
      if ((k > 0.55 || on) && !e.both) {
        const s = 6 / Math.max(0.7, k);
        c.setLineDash([]); c.fillStyle = col;
        c.beginPath(); c.moveTo(x2, y2); c.lineTo(x2 - ux * s - uy * s * 0.55, y2 - uy * s + ux * s * 0.55); c.lineTo(x2 - ux * s + uy * s * 0.55, y2 - uy * s - ux * s * 0.55); c.fill();
      }
      const len = Math.hypot(x2 - x1, y2 - y1) * k;
      if (len > 70 && ((this.edgeLabels && (k > 0.8 || on)) || (on && k > 0.5))) {
        const lab = e.label || ajRel(e.rel).label;
        c.globalAlpha = focus && !on ? 0.15 : 0.95;
        c.font = `${11 / k}px system-ui, sans-serif`;
        c.textAlign = "center"; c.textBaseline = "middle";
        const t = focus === e.s ? 0.62 : focus === e.d ? 0.38 : 0.5;   // подпись ближе к соседу, а не к узлу в фокусе
        const mx = x1 + (x2 - x1) * t, my = y1 + (y2 - y1) * t;
        c.lineWidth = 3 / k; c.strokeStyle = paper; c.strokeText(lab, mx, my);
        c.fillStyle = col === ink3 ? ink : col; c.fillText(lab, mx, my);
      }
    }
    c.setLineDash([]);
    // узлы
    const top = new Set([...this.nodes].filter(n => this.visible(n)).sort((a, b) => b.deg - a.deg).slice(0, 14).map(n => n.id));
    for (const n of this.nodes) {
      if (!this.visible(n)) continue;
      c.globalAlpha = dimNode(n) ? 0.18 : 1;
      const col = AJG.colors[n.type] || ink3;
      this.shape(c, n, col, paper);
      if (n.id === this.target) { c.lineWidth = 2.5 / k; c.strokeStyle = ink; c.beginPath(); c.arc(n.x, n.y, n.r + 5, 0, 7); c.stroke(); }
      if (n === this.sel) { c.lineWidth = 3 / k; c.strokeStyle = "#E8A33A"; c.beginPath(); c.arc(n.x, n.y, n.r + 4, 0, 7); c.stroke(); }
      if (n.conflict) { c.fillStyle = bad; c.beginPath(); c.arc(n.x + n.r * 0.75, n.y - n.r * 0.75, Math.max(3.5, n.r * 0.38), 0, 7); c.fill(); }
      const st = n.p?.status;
      if (st === "hit" || st === "miss") { c.lineWidth = 2.5 / k; c.strokeStyle = st === "hit" ? "#3E9E6E" : bad; c.beginPath(); c.arc(n.x, n.y, n.r + 2.5, 0, 7); c.stroke(); }
    }
    // подписи: важные первыми, перекрывающиеся не рисуем (кроме узла в фокусе и найденных)
    c.textAlign = "left"; c.textBaseline = "middle";
    const prio = n => (n === focus ? 1e6 : 0) + (n.id === this.target ? 1e5 : 0) + (this.match && this.match.has(n.id) ? 1e4 : 0) + (focus && near.has(n.id) ? 1e3 : 0) + n.deg;
    const cand = this.nodes.filter(n => this.visible(n) && (n === focus || (focus && near.has(n.id)) || (this.match && this.match.has(n.id)) || n.id === this.target
      || this.edgeLabels || (!focus && !this.match && (k * n.r > 13 || (top.has(n.id) && k > 0.35)) ))).sort((a, b) => prio(b) - prio(a));
    const boxes = [];
    for (const n of cand) {
      const must = n === focus || (this.match && this.match.has(n.id));
      const fs = (n === focus || n.id === this.target ? 13.5 : 12) / k;      // на экране размер подписи постоянный
      c.font = `${n === focus || n.id === this.target ? 600 : 500} ${fs}px system-ui, sans-serif`;
      let t = n.name.length > 42 ? n.name.slice(0, 40) + "…" : n.name;
      if (n.type === "metric" && n.p?.last) t += " = " + n.p.last;
      const x = n.x + n.r + 4 / k, w = c.measureText(t).width;
      const b = [x * k, (n.y - fs * 0.6) * k, (x + w) * k, (n.y + fs * 0.6) * k];
      if (!must && boxes.some(o => b[0] < o[2] && b[2] > o[0] && b[1] < o[3] && b[3] > o[1])) continue;
      boxes.push(b);
      c.globalAlpha = dimNode(n) ? 0.25 : 1;
      c.lineWidth = 3.5 / k; c.strokeStyle = paper; c.lineJoin = "round"; c.strokeText(t, x, n.y);
      c.fillStyle = ink; c.fillText(t, x, n.y);
    }
    c.restore();
    c.globalAlpha = 1;
  }
  shape(c, n, col, paper) {
    const r = n.r, x = n.x, y = n.y, sh = AJG.shapes[n.type];
    c.fillStyle = col; c.strokeStyle = paper; c.lineWidth = 1.5 / this.view.k;
    c.beginPath();
    if (sh === "square") { const s = r * 0.9; c.rect(x - s, y - s, s * 2, s * 2); }
    else if (sh === "triangle") { c.moveTo(x, y - r * 1.15); c.lineTo(x + r, y + r * 0.75); c.lineTo(x - r, y + r * 0.75); c.closePath(); }
    else if (sh === "diamond") { c.moveTo(x, y - r * 1.15); c.lineTo(x + r * 1.15, y); c.lineTo(x, y + r * 1.15); c.lineTo(x - r * 1.15, y); c.closePath(); }
    else if (sh === "hexagon") { for (let i = 0; i < 6; i++) { const a = Math.PI / 3 * i; c[i ? "lineTo" : "moveTo"](x + Math.cos(a) * r, y + Math.sin(a) * r); } c.closePath(); }
    else if (sh === "star") { for (let i = 0; i < 10; i++) { const a = -Math.PI / 2 + Math.PI / 5 * i, rr = i % 2 ? r * 0.5 : r * 1.2; c[i ? "lineTo" : "moveTo"](x + Math.cos(a) * rr, y + Math.sin(a) * rr); } c.closePath(); }
    else c.arc(x, y, r, 0, Math.PI * 2);
    if (n.type === "metric") { c.fillStyle = paper; c.fill(); c.lineWidth = 2.2 / this.view.k; c.strokeStyle = col; c.stroke(); return; }
    if (n.type === "hypothesis") { c.globalAlpha *= 0.9; }
    c.fill(); c.stroke();
  }
}

/* ---------- панель: граф + фильтры + карточка узла ---------- */
function ajGraphPanel({ caseId = null, height = 560, onLoaded = null } = {}) {
  const root = h("section", { class: "ajg", style: `--ajg-h:${height}px` });
  const bar = h("div", { class: "ajg-bar" });
  const legend = h("div", { class: "ajg-legend", role: "group", "aria-label": "Классы онтологии" });
  const stage = h("div", { class: "ajg-stage" });
  const panel = h("aside", { class: "ajg-panel", "aria-live": "polite" });
  const twin = h("div", { class: "ajg-twin" });
  const body = h("div", { class: "ajg-body" }, stage, panel);
  root.append(twin, bar, legend, body);
  let G = null, data = null, mode = "graph";

  const search = h("input", { class: "inp ajg-search", type: "search", placeholder: "Найти: компания, порт, судно…", "aria-label": "Поиск по картотеке" });
  const results = h("div", { class: "ajg-results", role: "listbox" });
  const layerSeg = h("div", { class: "seg", role: "group", "aria-label": "Слои" });
  const LAYERS = [["all", "Всё"], ["k", "Знания"], ["r", "Рассуждения"]];
  let layer = "all";
  const paintLayers = () => ajFill(layerSeg, ...LAYERS.map(([k, l]) => h("button", { type: "button", class: k === layer ? "on" : "", "aria-pressed": k === layer ? "true" : "false",
    onclick: () => { layer = k; G.hidden.delete("layer:k"); G.hidden.delete("layer:r"); if (k !== "all") G.hidden.add("layer:" + (k === "k" ? "r" : "k")); paintLayers(); paintLegend(); G.heat(0.3); G.fit(); } }, l)));
  const modeBtn = h("button", { class: "btn ghost small", type: "button", onclick: () => { mode = mode === "graph" ? "schema" : "graph"; load(); } }, "Схема онтологии");
  ajFill(bar, h("div", { class: "ajg-find" }, search, results), layerSeg,
    h("button", { class: "btn ghost small", type: "button", title: "Показать весь граф (клавиша 0)", onclick: () => G && G.fit() }, "Весь граф"),
    h("button", { class: "btn ghost small", type: "button", onclick: () => load() }, "Обновить"),
    modeBtn);

  search.addEventListener("input", () => {
    const q = search.value.trim().toLowerCase();
    if (!G) return;
    if (!q) { G.match = null; results.replaceChildren(); G.draw(); return; }
    const hits = G.nodes.filter(n => n.name.toLowerCase().includes(q)).slice(0, 8);
    G.match = new Set(hits.map(n => n.id));
    G.draw();
    ajFill(results, ...hits.map(n => h("button", { type: "button", role: "option", onclick: () => { results.replaceChildren(); G.match = null; G.selectId(n.id); } },
      h("i", { class: "ajg-dot", style: `background:${AJG.colors[n.type]}` }), n.name, h("small", {}, ajCls(n.type).label))));
  });
  search.addEventListener("keydown", e => { if (e.key === "Enter") results.querySelector("button")?.click(); if (e.key === "Escape") { search.value = ""; search.dispatchEvent(new Event("input")); } });

  const paintLegend = () => {
    if (!G) return;
    const counts = {};
    for (const n of G.nodes) counts[n.type] = (counts[n.type] || 0) + 1;
    const keys = Object.keys(AJG.colors).filter(k => counts[k] && (layer === "all" || ajCls(k).layer === layer));
    ajFill(legend, ...keys.map(k => h("button", { type: "button", class: "ajg-chip" + (G.hidden.has(k) ? " off" : ""), "aria-pressed": G.hidden.has(k) ? "false" : "true",
      title: ajCls(k).desc, onclick: () => { G.hidden.has(k) ? G.hidden.delete(k) : G.hidden.add(k); paintLegend(); G.heat(0.25); } },
      h("i", { class: "ajg-dot sh-" + (AJG.shapes[k] || (k === "metric" ? "ring" : "circle")), style: `--c:${AJG.colors[k]}` }), ajCls(k).label, mode === "graph" ? h("small", {}, counts[k]) : null)),
      mode === "graph" ? h("span", { class: "ajg-edgekey" }, ...Object.entries(AJG.edge).map(([l, col]) => h("span", {}, h("i", { class: "ajg-line l-" + AJG.lbl[l], style: `--c:${col}` }), l))) : null);
  };

  const prov = p => {
    const bits = [h("span", { class: "aj-lbl l-" + (AJG.lbl[p.l] || "link") }, p.l || "связь")];
    if (p.u) bits.push(h("a", { href: p.u, target: "_blank", rel: "noopener noreferrer" }, p.u.replace(/^https?:\/\/(www\.)?/, "").slice(0, 48)));
    return bits;
  };
  const showNode = async n => {
    if (!n) return paintIdle();
    if (mode === "schema") return showClass(n);
    ajFill(panel, h("p", { class: "muted" }, "Загружаю…"));
    if (matchMedia("(max-width: 900px)").matches) setTimeout(() => panel.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
    let d;
    try { d = await api(`/api/aj/graph/node/${n.id}`); } catch (e) { return ajFill(panel, h("p", { class: "err" }, e.message)); }
    const N = d.node, cls = ajCls(N.type), R = d.refs;
    const groups = {};
    for (const e of d.edges) (groups[(e.out ? "→ " : "← ") + e.label] ||= []).push(e);
    const obs = N.props.obs || [];
    ajFill(panel,
      h("div", { class: "ajg-ph" }, h("i", { class: "ajg-dot sh-" + (AJG.shapes[N.type] || "circle"), style: `--c:${AJG.colors[N.type]}` }),
        h("small", {}, cls.label + (N.layer === "r" ? " · рассуждение" : "")),
        h("button", { class: "iconbtn", "aria-label": "Закрыть карточку", onclick: () => G.select(null) }, icon("close"))),
      h("h3", {}, N.name),
      N.summary && N.summary !== N.name ? h("p", { class: "ajg-sum" }, N.summary.slice(0, 600)) : null,
      d.aliases.length ? h("p", { class: "muted" }, "Также: " + d.aliases.join(", ")) : null,
      N.props.verdict ? h("p", {}, h("b", {}, "Вердикт сверки: "), N.props.verdict) : null,
      N.props.status ? h("p", {}, h("b", {}, "Прогноз: "), AJ_FST[N.props.status] || N.props.status, N.props.probability != null ? ` · ${Math.round(N.props.probability * 100)}%` : "") : null,
      N.props.url ? h("p", {}, h("a", { href: N.props.url, target: "_blank", rel: "noopener noreferrer" }, "Источник улики")) : null,
      N.props.tool_id ? h("p", {}, h("a", { href: "#/journal/tool/" + N.props.tool_id }, "Открыть модель")) : null,
      N.props.note_id ? h("p", {}, h("a", { href: "#/journal/notes/" + N.props.note_id }, "Открыть заметку")) : null,
      obs.length ? h("div", { class: "ajg-blk" }, h("h4", {}, "Наблюдения"), h("table", { class: "ajg-obs" }, ...obs.map(o => h("tr", {},
        h("td", {}, h("b", {}, nf(o.v, 2)), " ", o.u || ""), h("td", {}, o.y || ""), h("td", {}, ...prov({ l: o.l, u: o.src }), o.tool ? h("a", { href: "#/journal/tool/" + o.tool }, " модель") : null))))) : null,
      d.conflicts.length ? h("div", { class: "ajg-blk ajg-bad" }, h("h4", {}, "Расхождения"), ...d.conflicts.map(x => h("p", {}, `${x.name}: ${nf(x.low.v, 2)} [${x.low.l}] против ${nf(x.high.v, 2)} [${x.high.l}] ${x.unit} — в ${nf(x.ratio, 1)} раза`))) : null,
      d.cq.length ? h("div", { class: "ajg-blk" }, h("h4", {}, "Что картотека знает об этом"), ajCQ(d.cq)) : null,
      (d.timeline || []).length ? h("div", { class: "ajg-blk" }, h("h4", {}, "Что менялось"),
        ...d.timeline.map(t => t.series
          ? h("div", { class: "ajg-tl" }, h("b", {}, t.what), h("span", { class: "ajg-ser" }, ...t.series.flatMap((p, i) => [i ? h("i", { "aria-hidden": "true" }, "→") : null,
              h("span", { title: p.l + (p.src ? " · " + p.src : "") }, h("small", {}, p.y + " "), nf(p.v, 2))]), " " + (t.series.at(-1).u || "")))
          : h("div", { class: "ajg-tl" }, h("b", {}, t.what), " ", h("span", { class: "was" }, t.old || "—"), h("i", { "aria-hidden": "true" }, " → "), h("span", {}, t.new),
              t.at ? h("small", {}, " · с " + t.at) : null, /^https?:/.test(t.src) ? [" ", h("a", { href: t.src, target: "_blank", rel: "noopener noreferrer" }, "источник")] : null))) : null,
      ...Object.entries(groups).map(([g, es]) => h("div", { class: "ajg-blk" }, h("h4", {}, g, h("small", {}, " · " + es.length)),
        ...es.slice(0, 30).map(e => h("div", { class: "ajg-edge" },
          h("button", { type: "button", class: "ajg-link", onclick: () => G.selectId(e.other.id) }, h("i", { class: "ajg-dot", style: `background:${AJG.colors[e.other.type]}` }), e.other.name),
          h("div", { class: "ajg-prov" }, ...e.prov.slice(-4).flatMap(p => [h("span", { class: "ajg-pv" }, ...prov(p),
            p.note && R.notes[p.note] ? h("a", { href: "#/journal/notes/" + p.note }, "заметка «" + R.notes[p.note] + "»") : null,
            p.ev && R.evidence[p.ev] ? h("span", { class: "muted", title: R.evidence[p.ev] }, "улика E" + p.ev) : null,
            p.tool && R.tools[p.tool] ? h("a", { href: "#/journal/tool/" + p.tool }, "модель «" + R.tools[p.tool] + "»") : null,
            p.c && p.c !== caseId ? h("a", { href: "#/journal/case/" + p.c }, "дело " + p.c) : null)])))))),
      d.cases.length ? h("div", { class: "ajg-blk" }, h("h4", {}, "В делах"), ...d.cases.map(c => h("a", { class: "ajg-case", href: "#/journal/case/" + c.id }, c.title))) : null);
  };
  const showClass = n => {
    const O = AJG.onto, k = n.id, cls = ajCls(k);
    const out = O.relations.filter(r => r.dom.includes(k)), inn = O.relations.filter(r => r.rng.includes(k));
    ajFill(panel,
      h("div", { class: "ajg-ph" }, h("i", { class: "ajg-dot sh-" + (AJG.shapes[k] || "circle"), style: `--c:${AJG.colors[k]}` }), h("small", {}, cls.layer === "k" ? "Класс знаний" : "Класс рассуждений"),
        h("button", { class: "iconbtn", "aria-label": "Закрыть карточку", onclick: () => G.select(null) }, icon("close"))),
      h("h3", {}, cls.label), h("p", { class: "ajg-sum" }, cls.desc), h("p", { class: "muted" }, `В картотеке: ${cls.count}`),
      (O.cq[k] || []).length ? h("div", { class: "ajg-blk" }, h("h4", {}, "Компетентностные вопросы"), h("ol", {}, ...O.cq[k].map(q => h("li", {}, q)))) : null,
      h("div", { class: "ajg-blk" }, h("h4", {}, "Исходящие связи"), ...out.map(r => h("p", {}, h("b", {}, r.label), " → ", r.rng.map(x => ajCls(x).label).join(", "), h("small", { class: "muted" }, ` · ${r.count}`)))),
      h("div", { class: "ajg-blk" }, h("h4", {}, "Входящие связи"), ...inn.map(r => h("p", {}, r.dom.length > 8 ? "любая сущность" : r.dom.map(x => ajCls(x).label).join(", "), " → ", h("b", {}, r.label)))));
  };
  const paintIdle = () => {
    if (mode === "schema") return ajFill(panel, h("h3", {}, "Онтология редакции"),
      h("p", { class: "ajg-sum" }, "Словарь, которым редакция описывает мир: классы сущностей и допустимые связи между ними. Связь, которая не подходит по классам, в картотеку не попадает."),
      h("p", { class: "muted" }, "Нажмите на класс, чтобы увидеть его связи и вопросы, на которые картотека должна уметь отвечать."),
      h("div", { class: "ajg-blk" }, h("h4", {}, "Общие связи"), ...AJG.onto.relations.filter(r => r.generic && !r.auto).map(r => h("p", {}, h("b", {}, r.label), h("small", { class: "muted" }, ` · ${r.count}`)))),
      h("div", { class: "ajg-blk" }, h("h4", {}, "Связи рассуждений (строит код)"), ...AJG.onto.relations.filter(r => r.auto).map(r => h("p", {}, h("b", {}, r.label), " · ", r.dom.map(x => ajCls(x).label).join(", "), h("small", { class: "muted" }, ` · ${r.count}`)))));
    const k = G.nodes.filter(n => n.layer === "k").length, r = G.nodes.length - k;
    ajFill(panel, h("h3", {}, caseId ? "Картотека дела" : "Картотека редакции"),
      h("p", { class: "ajg-sum" }, `${k} сущностей и ${r} шагов рассуждения, ${G.edges.length} связей. У каждой связи — происхождение: ссылка, заметка, улика или модель.`),
      h("ul", { class: "ajg-help" }, h("li", {}, "Нажмите на узел — карточка с источниками."), h("li", {}, "Колесо или щипок — масштаб, перетаскивание — сдвиг."),
        h("li", {}, "Узел можно перетащить и закрепить; двойной щелчок — открепить и приблизить."), h("li", {}, "Красная точка — числа из разных источников расходятся больше чем на 25%.")),
      data.conflicts?.length ? h("div", { class: "ajg-blk ajg-bad" }, h("h4", {}, "Расхождения чисел"),
        ...data.conflicts.slice(0, 8).map(x => h("button", { type: "button", class: "ajg-link", onclick: () => G.selectId(x.metric_id) },
          `${x.name}: ${nf(x.low.v, 2)} [${x.low.l}] против ${nf(x.high.v, 2)} [${x.high.l}] ${x.unit}`))) : null);
  };

  const load = async () => {
    modeBtn.textContent = mode === "graph" ? "Схема онтологии" : "Вернуться к графу";
    layerSeg.hidden = mode === "schema";
    try {
      await ajOnto();
      if (mode === "schema") {
        AJG.onto = null; await ajOnto();
        const O = AJG.onto, nodes = O.classes.map(c => ({ id: c.key, type: c.key, name: c.label + (c.count ? ` · ${c.count}` : ""), layer: c.layer, deg: 4, r: 10 + Math.min(10, Math.sqrt(c.count || 0)) }));
        // одна линия на пару классов: все допустимые связи между ними — в подписи
        const pairs = new Map();
        for (const r of O.relations) if (!r.generic) for (const a of r.dom) for (const b of r.rng) {
          if (a === b) continue;
          const key = [a, b].sort().join("|"), e = pairs.get(key) || { src: a, dst: b, rels: new Set(), dirs: new Set(), l: r.auto ? "связь" : "факт", n: 1 };
          e.rels.add(r.label); e.dirs.add(a + ">" + b); pairs.set(key, e);
        }
        const edges = [...pairs.values()].map(e => ({ ...e, label: [...e.rels].slice(0, 2).join(", ") + (e.rels.size > 2 ? "…" : ""), both: e.dirs.size > 1, n: e.rels.size }));
        data = { nodes, edges, conflicts: [] };
      } else {
        data = await api(caseId ? `/api/aj/graph?case=${caseId}` : "/api/aj/graph");
        const bad = new Set((data.conflicts || []).map(x => x.metric_id));
        data.nodes.forEach(n => { n.conflict = bad.has(n.id); });
      }
    } catch (e) { return ajFill(stage, h("p", { class: "err" }, e.message)); }
    if (!G) G = new AjCanvas(stage, { onSelect: showNode, label: caseId ? "Граф картотеки дела" : "Граф картотеки редакции",
      tip: n => mode === "schema" ? ajCls(n.id).desc : `${n.name} — ${ajCls(n.type).label}` + (n.cases > 1 ? ` · в ${n.cases} делах` : "") });
    if (G.mode !== mode) { G.byId = new Map(); G.sel = null; G.mode = mode; }
    G.hidden.clear(); layer = "all"; paintLayers();
    search.value = ""; G.match = null; results.replaceChildren();
    if (!data.nodes.length) { G.setData([], []); ajFill(panel, h("h3", {}, "Картотека пуста"), h("p", { class: "ajg-sum" }, caseId ? "Ева заводит карточки после каждого шага: объекта, заметок, улик и моделей." : "Закажите расследование — картотека начнёт заполняться с первой заметки.")); }
    else { G.setData(data.nodes, data.edges, { target: data.target, edgeLabels: mode === "schema" }); paintIdle(); }
    paintLegend();
    ajFill(twin, mode === "graph" && caseId && data.target ? ajTwin(data, G) : null);
    onLoaded && onLoaded(data);
  };
  root.reload = load;
  root.destroy = () => G && G.destroy();
  load();
  return root;
}

function ajCQ(list) {
  return h("ul", { class: "ajg-cq" }, ...list.map(q => h("li", { class: q.ok ? "ok" : "gap" }, h("i", { "aria-hidden": "true" }, q.ok ? "✓" : "?"), q.q,
    h("small", {}, q.ok ? ` · ${q.n}` : q.n ? ` · ${q.n} из ${q.need}` : " · пробел"))));
}

/* Цифровой двойник объекта: что о нём известно по компетентностным вопросам и где числа спорят */
function ajTwin(data, G) {
  const t = data.nodes.find(n => n.id === data.target);
  const ok = data.cq.filter(q => q.ok).length;
  return h("div", { class: "ajg-twincard" },
    h("div", { class: "ajg-twinhead" },
      h("div", {}, h("small", {}, "Цифровой двойник объекта"), h("b", {}, h("button", { type: "button", class: "ajg-link", onclick: () => G.selectId(t.id) }, t ? t.name : ""))),
      h("div", { class: "ajg-cover", title: "Сколько компетентностных вопросов картотека закрывает" },
        h("span", { class: "bar" }, h("span", { style: `width:${Math.round(ok / Math.max(1, data.cq.length) * 100)}%` })), `${ok} из ${data.cq.length} вопросов`)),
    ajCQ(data.cq),
    data.conflicts.length ? h("p", { class: "ajg-twinbad" }, `Расхождений чисел: ${data.conflicts.length}. `,
      h("button", { type: "button", class: "ajg-link", onclick: () => G.selectId(data.conflicts[0].metric_id) }, "Самое сильное: " + data.conflicts[0].name)) : null);
}

/* ---------- страница картотеки ---------- */
async function viewJournalGraph() {
  ajStop();
  const box = pageWrap();
  box.classList.add("aj", "aj-wide");
  let d = {};
  try { d = await api("/api/aj"); } catch (_) { /* шапка без чисел */ }
  const g = d.graph || {};
  const panel = ajGraphPanel({ height: Math.max(420, innerHeight - 410) });
  ajFill(box,
    ajMast("Картотека редакции: всё, что Детектив и Журналист узнали, — как сеть сущностей и связей. У каждой связи есть источник."),
    h("div", { class: "aj-strip" }, h("a", { href: "#/journal" }, icon("back"), "Журнал"),
      h("span", {}, `Сущностей · ${nf(g.nodes)}`), h("span", {}, `Шагов рассуждения · ${nf(g.reasoning)}`), h("span", {}, `Связей · ${nf(g.edges)}`),
      g.conflicts ? h("span", { class: "ajg-badtxt" }, `Расхождений чисел · ${g.conflicts}`) : null),
    panel);
  PW.off = () => panel.destroy();
}
