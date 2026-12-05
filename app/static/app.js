"use strict";
/* Лоцман — клиентское приложение (без фреймворков) */

const $app = document.getElementById("app");
const S = { user: null, me: null, convId: null, convs: [], busy: false, atts: [],
  model: "sol", effort: "medium", tools: { web: true, kb: true, code: true } };

/* ---------- утилиты ---------- */
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "html") el.innerHTML = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k != null && k !== false) el.append(k.nodeType ? k : String(k));
  return el;
}
async function api(path, opts = {}) {
  const o = { method: opts.method || "GET", headers: { "X-Lotsman": "1" }, credentials: "same-origin" };
  if (opts.body instanceof FormData) o.body = opts.body;
  else if (opts.body !== undefined) { o.body = JSON.stringify(opts.body); o.headers["Content-Type"] = "application/json"; }
  const r = await fetch(path, o);
  let data = null;
  try { data = await r.json(); } catch (_) {}
  if (!r.ok) {
    if (r.status === 401 && S.user && path !== "/api/login") { S.user = null; boot(); }
    let d = data && data.detail;
    if (Array.isArray(d)) d = d.map(x => x.msg).join("; ");
    throw new Error(d || `Ошибка ${r.status}`);
  }
  return data;
}
async function sse(path, body, onEvent) {
  const r = await fetch(path, { method: "POST", credentials: "same-origin",
    headers: { "X-Lotsman": "1", "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) {
    let msg = `Ошибка ${r.status}`;
    try { const d = await r.json(); msg = typeof d.detail === "string" ? d.detail : msg; } catch (_) {}
    throw new Error(msg);
  }
  const reader = r.body.getReader(), dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
      for (const line of chunk.split("\n")) if (line.startsWith("data: ")) {
        try { onEvent(JSON.parse(line.slice(6))); } catch (e) { console.error(e); }
      }
    }
  }
}
function md(text) {
  if (!window.marked || !window.DOMPurify) return h("div", {}, text).innerHTML;
  return DOMPurify.sanitize(marked.parse(text || "", { gfm: true, breaks: false }));
}
if (window.DOMPurify) {
  DOMPurify.addHook("afterSanitizeAttributes", n => { if (n.tagName === "A") { n.setAttribute("target", "_blank"); n.setAttribute("rel", "noopener noreferrer"); } });
}
function toast(msg, bad) {
  const t = h("div", { class: "toast" + (bad ? " bad" : "") }, msg);
  document.body.append(t); setTimeout(() => t.remove(), 3500);
}
function fmtDate(ts) { return new Date(ts * 1000).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric" }); }
function usd(x) { return "$" + (x || 0).toFixed(x < 1 ? 3 : 2); }
function modal(title, body, actions) {
  const bg = h("div", { class: "modal-bg", onclick: e => { if (e.target === bg) bg.remove(); } },
    h("div", { class: "modal" }, h("h3", {}, title), body, h("div", { class: "row", style: "justify-content:flex-end;margin-top:14px" }, actions(() => bg.remove()))));
  document.body.append(bg); return bg;
}

/* ---------- вход ---------- */
async function boot() {
  let st;
  try { st = await api("/api/state"); } catch (e) { $app.replaceChildren(h("div", { class: "boot" }, "Сервер недоступен: " + e.message)); return; }
  if (st.setup_needed) return renderAuth("setup", st);
  if (!st.user) return renderAuth("login", st);
  S.user = st.user;
  await refreshMe();
  renderShell();
  route();
}
async function refreshMe() { S.me = await api("/api/me"); paintBudget(); }

function renderAuth(mode, st) {
  const err = h("div", { class: "err" });
  const f = {};
  const inp = (key, label, type = "text", extra = {}) => h("label", { class: "field" }, h("span", {}, label),
    f[key] = h("input", { type, required: true, ...extra }));
  let title, sub, fields, btnText, endpoint;
  if (mode === "setup") {
    title = "Первичная настройка"; sub = "Создайте учётную запись администратора. Код установки выдаётся владельцу сервера.";
    fields = [inp("token", "Код установки"), inp("name", "Имя"), inp("email", "E-mail", "email", { autocomplete: "username" }),
      inp("password", "Пароль (не короче 10 символов)", "password", { autocomplete: "new-password", minlength: 10 })];
    btnText = "Создать администратора"; endpoint = "/api/setup";
  } else if (mode === "register") {
    title = "Регистрация"; sub = "Бесплатный доступ к ИИ-инструментам морской логистики.";
    fields = [inp("name", "Имя"), inp("email", "E-mail", "email", { autocomplete: "username" }),
      inp("password", "Пароль (не короче 10 символов)", "password", { autocomplete: "new-password", minlength: 10 })];
    btnText = "Зарегистрироваться"; endpoint = "/api/register";
  } else {
    title = "Вход"; sub = "ИИ-помощник морского логиста: расчёты, методики, поиск, программы.";
    fields = [inp("email", "E-mail", "email", { autocomplete: "username" }), inp("password", "Пароль", "password", { autocomplete: "current-password" })];
    btnText = "Войти"; endpoint = "/api/login";
  }
  const btn = h("button", { class: "btn block", type: "submit" }, btnText);
  const form = h("form", { onsubmit: async e => {
    e.preventDefault(); err.textContent = ""; btn.disabled = true;
    const body = {}; for (const k in f) body[k] = f[k].value;
    try { await api(endpoint, { method: "POST", body }); boot(); }
    catch (x) { err.textContent = x.message; btn.disabled = false; }
  } }, ...fields, err, btn);
  const foot = mode === "login" ? (st.registration_open ? h("p", { class: "note" }, "Нет аккаунта? ",
      h("button", { class: "link", type: "button", onclick: () => renderAuth("register", st) }, "Зарегистрироваться")) : h("p", { class: "note" }, "Регистрация сейчас закрыта."))
    : mode === "register" ? h("p", { class: "note" }, "Уже есть аккаунт? ", h("button", { class: "link", type: "button", onclick: () => renderAuth("login", st) }, "Войти")) : null;
  $app.replaceChildren(h("div", { class: "auth" }, h("div", { class: "auth-card" },
    h("div", { class: "brand" }, h("img", { src: "/static/favicon.svg", alt: "" }), "Лоцман"),
    h("h1", {}, title), h("p", { class: "sub" }, sub), form, foot,
    h("p", { class: "note", style: "margin-top:16px" }, "Платформа для открытых данных и обезличенных подходов. Не загружайте коммерческую тайну."))));
}

/* ---------- каркас ---------- */
const NAV = [
  ["chat", "💬", "Ассистент"], ["programs", "🧰", "Программы"], ["community", "📚", "Опыт сообщества"],
  ["kb", "🧭", "База методик"], ["account", "👤", "Кабинет"], ["admin", "⚙️", "Админка", true],
];
let $main, $nav, $budget;
function renderShell() {
  $budget = h("div", { class: "budget" });
  $nav = h("nav", { class: "nav" }, h("div", { class: "brand" }, h("img", { src: "/static/favicon.svg", alt: "" }), "Лоцман"),
    ...NAV.filter(n => !n[3] || S.user.role === "admin").map(([id, ic, label]) =>
      h("button", { "data-id": id, onclick: () => { location.hash = "#/" + id; } }, h("span", {}, ic), label)),
    h("div", { class: "spacer" }), $budget,
    h("div", { class: "who" }, S.user.name, h("br"), h("button", { class: "link", style: "color:#cfd9ee;font-size:12px",
      onclick: async () => { await api("/api/logout", { method: "POST" }); S.user = null; boot(); } }, "Выйти")));
  $main = h("main", { class: "main" });
  $app.replaceChildren(h("div", { class: "shell" }, $nav, $main));
  paintBudget();
}
function paintBudget() {
  if (!$budget || !S.me) return;
  const b = S.me.budget, p = Math.min(100, b.limit ? b.spent / b.limit * 100 : 100);
  $budget.replaceChildren("Лимит ИИ в этом месяце: " + usd(b.spent) + " из " + usd(b.limit), h("div", { class: "bar" }, h("i", { style: `width:${p}%` })));
}
function setActive(id) { $nav.querySelectorAll("button[data-id]").forEach(b => b.classList.toggle("active", b.dataset.id === id)); }
window.addEventListener("hashchange", () => S.user && route());
function route() {
  const parts = location.hash.replace(/^#\/?/, "").split("/");
  const v = parts[0] || "chat";
  setActive(v === "program" ? "programs" : v);
  if (v === "chat") return viewChat(parts[1] ? +parts[1] : null);
  if (v === "programs") return viewPrograms();
  if (v === "program") return viewRunner(parts[1], parts[2]);
  if (v === "community") return viewCommunity(parts[1] ? +parts[1] : null);
  if (v === "kb") return viewKB(parts[1] ? +parts[1] : null);
  if (v === "account") return viewAccount();
  if (v === "admin" && S.user.role === "admin") return viewAdmin();
  location.hash = "#/chat";
}

/* ---------- ассистент ---------- */
let $msgs, $convList, $input, $attsBox, $send;
const SUGG = [
  "Посчитай судосутки и TCE рейса газовоза 174 тыс. м³ на плече 6 500 миль при 17 узлах; ставка $60 тыс./сут",
  "Сколько судов нужно, чтобы вывозить 15 млн т СПГ в год на плече с круговым рейсом 32 суток?",
  "Найди свежие статьи о ставках фрахта СПГ-газовозов и кратко сведи тренд",
  "Собери Excel-шаблон годовой программы поставок (ADP): месяцы, партии, суда, окна погрузки",
];
async function viewChat(convId) {
  S.convId = convId;
  $convList = h("div");
  $msgs = h("div", { class: "msgs" });
  $attsBox = h("div", { class: "atts" });
  $input = h("textarea", { placeholder: "Спросите Лоцмана: расчёт рейса, флот, ледовая проводка, фрахт, Excel… (Enter — отправить, Shift+Enter — новая строка)",
    oninput: autoGrow, onkeydown: e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } } });
  $send = h("button", { class: "btn", onclick: send }, "Отправить");
  const fileInp = h("input", { type: "file", multiple: true, style: "display:none",
    accept: ".pdf,.png,.jpg,.jpeg,.webp,.gif,.xlsx,.xls,.csv,.txt,.md,.docx,.json,.dxf,.svg", onchange: e => uploadFiles(e.target.files) });
  const models = S.me.models || {};
  const modelSel = h("select", { title: "Модель", onchange: e => S.model = e.target.value },
    ...Object.entries(models).map(([k, label]) => h("option", { value: k, selected: S.model === k }, label.split(" — ")[0])));
  const effSel = h("select", { title: "Глубина рассуждения", onchange: e => S.effort = e.target.value },
    ...[["low", "Быстро"], ["medium", "Обдуманно"], ["high", "Глубоко"]].map(([v, l]) => h("option", { value: v, selected: S.effort === v }, l)));
  const chip = (key, label) => { const c = h("label", { class: "chip" + (S.tools[key] ? " on" : "") },
    h("input", { type: "checkbox", checked: S.tools[key], onchange: e => { S.tools[key] = e.target.checked; c.classList.toggle("on", e.target.checked); } }), label); return c; };
  const composer = h("div", { class: "composer" }, h("div", { class: "box" }, $attsBox, $input,
    h("div", { class: "tools" }, h("button", { class: "btn ghost small", onclick: () => fileInp.click(), title: "Чертёж, PDF, Excel, фото" }, "📎 Файл"), fileInp,
      modelSel, effSel, chip("web", "Интернет"), chip("kb", "Методики"), chip("code", "Python/Excel"),
      h("span", { style: "flex:1" }), $send)));
  $main.replaceChildren(h("div", { class: "chat" },
    h("aside", { class: "convs" }, h("button", { class: "btn new", onclick: () => { location.hash = "#/chat"; } }, "+ Новый диалог"), $convList),
    h("div", { class: "thread" }, $msgs, composer)));
  loadConvs();
  if (!S.me.ai_ready) $msgs.append(h("div", { class: "card", style: "max-width:860px;margin:0 auto 16px" },
    "ИИ ещё не подключён. ", S.user.role === "admin" ? h("a", { href: "#/admin" }, "Укажите ключ OpenAI в админке.") : "Администратор скоро всё настроит."));
  if (convId) {
    try {
      const c = await api("/api/conversations/" + convId);
      for (const m of c.messages) $msgs.append(renderMsg(m.role, m.content, m.meta));
      scrollDown();
    } catch (e) { toast(e.message, true); location.hash = "#/chat"; }
  } else {
    $msgs.append(h("div", { class: "empty" }, h("h3", {}, "Чем помочь, " + S.user.name + "?"),
      h("p", { class: "note" }, "Лоцман считает рейсы и флот, ищет статьи и данные в интернете, разбирает чертежи и PDF, собирает Excel и программы."),
      h("div", { class: "sugg" }, ...SUGG.map(s => h("button", { onclick: () => { $input.value = s; autoGrow.call($input); $input.focus(); } }, s)))));
  }
  $input.focus();
}
function autoGrow() { this.style.height = "auto"; this.style.height = Math.min(240, this.scrollHeight) + "px"; }
function scrollDown() { $msgs.scrollTop = $msgs.scrollHeight; }
async function loadConvs() {
  try { S.convs = await api("/api/conversations"); } catch (_) { return; }
  $convList.replaceChildren(...S.convs.map(c => h("div", { class: "conv" + (c.id === S.convId ? " active" : ""), onclick: () => { location.hash = "#/chat/" + c.id; } },
    h("span", {}, c.title), h("button", { class: "x", title: "Удалить", onclick: async e => {
      e.stopPropagation(); if (!confirmDel()) return;
      await api("/api/conversations/" + c.id, { method: "DELETE" }); if (c.id === S.convId) location.hash = "#/chat"; else loadConvs(); } }, "✕"))));
}
function confirmDel() { return window.confirm("Удалить безвозвратно?"); }
async function uploadFiles(files) {
  for (const f of files) {
    const pill = h("span", { class: "att" }, "⏳ " + f.name); $attsBox.append(pill);
    const fd = new FormData(); fd.append("file", f);
    try {
      const r = await api("/api/upload", { method: "POST", body: fd });
      S.atts.push(r);
      pill.replaceChildren("📄 " + r.filename + " ", h("button", { class: "link", onclick: () => { S.atts = S.atts.filter(a => a.id !== r.id); pill.remove(); } }, "✕"));
    } catch (e) { pill.remove(); toast(f.name + ": " + e.message, true); }
  }
}
function renderMsg(role, content, meta = {}) {
  if (role === "user") return h("div", { class: "msg user" }, h("div", { class: "bubble" }, content,
    meta.files && meta.files.length ? h("div", { style: "font-size:12px;opacity:.8;margin-top:4px" }, "📎 " + meta.files.join(", ")) : null));
  const bubble = h("div", { class: "bubble", html: md(content) });
  const wrap = h("div", { class: "msg assistant" }, bubble);
  decorate(wrap, meta);
  return wrap;
}
function decorate(wrap, meta) {
  wrap.querySelectorAll(".sources,.files,.meta").forEach(n => n.remove());
  const bubble = wrap.querySelector(".bubble");
  if (meta.files && meta.files.length) bubble.append(h("div", { class: "files" }, ...meta.files.map(f =>
    h("a", { class: "btn ghost small", href: `/api/cfile/${encodeURIComponent(f.container_id)}/${encodeURIComponent(f.file_id)}` }, "⬇ " + (f.filename || "файл")))));
  if (meta.sources && meta.sources.length) bubble.append(h("div", { class: "sources" }, h("b", {}, "Источники: "),
    ...meta.sources.map(s => h("a", { href: s.url, target: "_blank", rel: "noopener noreferrer", title: s.url }, s.title))));
  if (meta.error) bubble.append(h("div", { class: "err" }, meta.error));
  if (meta.cost != null) wrap.append(h("div", { class: "meta" }, (meta.model === "astra" ? "Astra" : "Sol") + " · " + usd(meta.cost)));
}
async function send() {
  const text = $input.value.trim();
  if (!text || S.busy) return;
  S.busy = true; $send.disabled = true;
  const empty = $msgs.querySelector(".empty"); if (empty) empty.remove();
  $msgs.append(renderMsg("user", text, { files: S.atts.map(a => a.filename) }));
  $input.value = ""; autoGrow.call($input);
  const atts = S.atts.map(a => a.id); S.atts = []; $attsBox.replaceChildren();
  const think = h("div"), thinkBox = h("details", { class: "think", style: "display:none" }, h("summary", {}, "Ход рассуждения"), think);
  const bubble = h("div", { class: "bubble" }), status = h("div", { class: "status" }, h("span", { class: "dot" }), h("span", {}, "Думаю…"));
  const wrap = h("div", { class: "msg assistant" }, thinkBox, bubble, status);
  $msgs.append(wrap); scrollDown();
  let text2 = "", raf = 0;
  const paint = () => { raf = 0; const near = $msgs.scrollHeight - $msgs.scrollTop - $msgs.clientHeight < 120; bubble.innerHTML = md(text2); if (near) scrollDown(); };
  try {
    await sse("/api/chat", { conv_id: S.convId, text, model: S.model, effort: S.effort, tools: S.tools, attachments: atts }, ev => {
      if (ev.t === "conv" && !S.convId) { S.convId = ev.id; history.replaceState(null, "", "#/chat/" + ev.id); }
      else if (ev.t === "delta") { text2 += ev.v; status.lastChild.textContent = "Пишу…"; if (!raf) raf = requestAnimationFrame(paint); }
      else if (ev.t === "think") { thinkBox.style.display = ""; think.textContent += ev.v; }
      else if (ev.t === "status") { status.lastChild.textContent = ev.v; }
      else if (ev.t === "done") { status.remove(); paint(); decorate(wrap, ev); if (ev.budget) { S.me.budget = ev.budget; paintBudget(); } }
      else if (ev.t === "error") { status.remove(); paint(); bubble.append(h("div", { class: "err" }, ev.v)); }
    });
  } catch (e) { status.remove(); bubble.append(h("div", { class: "err" }, e.message)); }
  if (status.isConnected) status.remove();
  S.busy = false; $send.disabled = false; loadConvs();
}

/* ---------- программы ---------- */
async function viewPrograms() {
  const box = h("div", { class: "page" }, h("h2", {}, "Программы"),
    h("p", { class: "lead" }, "Встроенные инструменты логиста и ваша мастерская: опишите словами, какая программа нужна, — ИИ соберёт её и сохранит в кабинете."));
  $main.replaceChildren(box);
  const prompt = h("textarea", { rows: 3, placeholder: "Например: калькулятор испарения СПГ (boil-off) в рейсе: вместимость, BOR %/сут, дни в пути, heel; график остатка по дням и экспорт в Excel" });
  const modelSel = h("select", {}, h("option", { value: "sol" }, "GPT-6.2 Sol"), h("option", { value: "astra" }, "GPT-6.2 Astra (сложные программы)"));
  const st = h("div", { class: "note" });
  const go = h("button", { class: "btn", onclick: async () => {
    if (prompt.value.trim().length < 3) return;
    go.disabled = true; st.textContent = "Собираю программу… это займёт 1–3 минуты.";
    try {
      await sse("/api/programs/generate", { prompt: prompt.value, model: modelSel.value }, ev => {
        if (ev.t === "progress") st.textContent = `Собираю программу… ${ev.chars} символов кода`;
        if (ev.t === "done") { refreshMe(); location.hash = "#/program/u/" + ev.id; }
        if (ev.t === "error") { st.textContent = ev.v; go.disabled = false; }
      });
    } catch (e) { st.textContent = e.message; go.disabled = false; }
  } }, "Собрать программу");
  box.append(h("div", { class: "card" }, h("b", {}, "🛠 Мастерская"), h("label", { class: "field", style: "margin-top:8px" }, prompt), h("div", { class: "row" }, modelSel, go, st)));
  let data;
  try { data = await api("/api/programs"); } catch (e) { box.append(h("div", { class: "err" }, e.message)); return; }
  const tile = (title, desc, href, extra) => h("div", { class: "tile", onclick: () => { location.hash = href; } }, h("b", {}, title), h("small", {}, desc || ""), extra || null);
  box.append(h("div", { class: "section-title" }, "Встроенные инструменты"),
    h("div", { class: "grid" }, ...data.builtin.map(b => tile(b.title, b.description, "#/program/b/" + b.slug))));
  box.append(h("div", { class: "section-title" }, "Мои программы"),
    data.mine.length ? h("div", { class: "grid" }, ...data.mine.map(p => tile(p.title, (p.description || "").slice(0, 140), "#/program/u/" + p.id,
      h("small", {}, p.shared ? h("span", { class: "tag" }, "опубликована") : "", fmtDate(p.updated_at)))))
      : h("p", { class: "note" }, "Пока пусто — соберите первую программу в мастерской."));
  if (data.shared.length) box.append(h("div", { class: "section-title" }, "Программы сообщества"),
    h("div", { class: "grid" }, ...data.shared.map(p => tile(p.title, (p.description || "").slice(0, 140), "#/program/u/" + p.id, h("small", {}, "Автор: " + p.author)))));
}
async function viewRunner(kind, id) {
  const isB = kind === "b";
  let p = null;
  if (!isB) { try { p = await api("/api/programs/" + id); } catch (e) { toast(e.message, true); location.hash = "#/programs"; return; } }
  const title = isB ? (({ voyage: "Калькулятор рейса и судосуток", fleet: "Потребность во флоте", scenarios: "Сценарный анализ — «золотое сечение»", ice: "Симулятор ледовой проводки" })[id] || "Инструмент") : p.title;
  const src = isB ? "/run/builtin/" + id : "/run/program/" + id + "?v=" + Date.now();
  const frame = h("iframe", { src, sandbox: "allow-scripts allow-downloads allow-modals", title });
  const head = h("div", { class: "head" }, h("button", { class: "btn ghost small", onclick: () => { location.hash = "#/programs"; } }, "← Программы"), h("h3", {}, title));
  if (p && p.own) {
    head.append(
      h("button", { class: "btn ghost small", onclick: () => editMeta(p) }, "Свойства"),
      h("button", { class: "btn ghost small", onclick: () => { const b = new Blob([p.html], { type: "text/html" }); const a = h("a", { href: URL.createObjectURL(b), download: (p.title || "program") + ".html" }); a.click(); } }, "Скачать HTML"),
      h("button", { class: "btn danger small", onclick: async () => { if (!confirmDel()) return; await api("/api/programs/" + p.id, { method: "DELETE" }); location.hash = "#/programs"; } }, "Удалить"));
  } else if (p) {
    head.append(h("button", { class: "btn ghost small", onclick: async () => { const r = await api(`/api/programs/${p.id}/copy`, { method: "POST" }); location.hash = "#/program/u/" + r.id; } }, "Скопировать себе"));
  }
  const parts = [head, frame];
  if (p && p.own) {
    const inp = h("input", { placeholder: "Что доработать? Например: добавь экспорт в Excel и второй сценарий для сравнения" });
    const st = h("span", { class: "note" });
    const btn = h("button", { class: "btn", onclick: async () => {
      if (!inp.value.trim()) return; btn.disabled = true; st.textContent = "Дорабатываю…";
      try { await sse("/api/programs/generate", { prompt: inp.value, program_id: p.id }, ev => {
        if (ev.t === "progress") st.textContent = `Дорабатываю… ${ev.chars} символов`;
        if (ev.t === "done") { refreshMe(); viewRunner("u", p.id); }
        if (ev.t === "error") { st.textContent = ev.v; btn.disabled = false; } }); }
      catch (e) { st.textContent = e.message; btn.disabled = false; }
    } }, "Доработать");
    parts.push(h("div", { class: "refine" }, inp, btn, st));
  }
  $main.replaceChildren(h("div", { class: "runner" }, ...parts));
}
function editMeta(p) {
  const t = h("input", { value: p.title }), d = h("textarea", { rows: 3 }, p.description || ""), sh = h("input", { type: "checkbox", checked: !!p.shared });
  modal("Свойства программы", h("div", {}, h("label", { class: "field" }, h("span", {}, "Название"), t), h("label", { class: "field" }, h("span", {}, "Описание"), d),
    h("label", { class: "row" }, sh, "Опубликовать для сообщества (без конфиденциальных данных!)")),
    close => [h("button", { class: "btn ghost", onclick: close }, "Отмена"), h("button", { class: "btn", onclick: async () => {
      await api("/api/programs/" + p.id, { method: "PUT", body: { title: t.value, description: d.value, shared: sh.checked } }); close(); viewRunner("u", p.id); } }, "Сохранить")]);
}

/* ---------- сообщество ---------- */
async function viewCommunity(postId) {
  const box = h("div", { class: "page" });
  $main.replaceChildren(box);
  if (postId) {
    try {
      const p = await api("/api/posts/" + postId);
      box.append(h("button", { class: "btn ghost small", onclick: () => { location.hash = "#/community"; } }, "← Все заметки"),
        h("div", { class: "doc", style: "margin-top:14px" }, h("h2", {}, p.title), h("p", { class: "note" }, p.author + " · " + fmtDate(p.created_at), " ", ...(p.tags || "").split(",").filter(Boolean).map(t => h("span", { class: "tag" }, t.trim()))),
          h("div", { class: "bubble", html: md(p.body) }),
          (p.user_id === S.user.id || S.user.role === "admin") ? h("button", { class: "btn danger small", style: "margin-top:16px", onclick: async () => { if (!confirmDel()) return; await api("/api/posts/" + p.id, { method: "DELETE" }); location.hash = "#/community"; } }, "Удалить") : null));
    } catch (e) { box.append(h("div", { class: "err" }, e.message)); }
    return;
  }
  const q = h("input", { placeholder: "Поиск по опыту: перевалка, ледовый класс, демередж…", style: "flex:1;padding:9px 12px;border:1px solid var(--border);border-radius:10px",
    onkeydown: e => { if (e.key === "Enter") load(); } });
  const list = h("div", { class: "grid" });
  box.append(h("h2", {}, "Опыт сообщества"), h("p", { class: "lead" }, "Заметки, кейсы и подходы логистов. Ассистент тоже ищет здесь, когда отвечает."),
    h("div", { class: "row", style: "margin-bottom:16px" }, q, h("button", { class: "btn ghost", onclick: load }, "Найти"), h("button", { class: "btn", onclick: newPost }, "+ Поделиться опытом")), list);
  async function load() {
    try {
      const rows = await api("/api/posts?q=" + encodeURIComponent(q.value));
      list.replaceChildren(...(rows.length ? rows.map(p => h("div", { class: "tile", onclick: () => { location.hash = "#/community/" + p.id; } },
        h("b", {}, p.title), h("small", {}, p.excerpt + "…"), h("small", {}, p.author + " · " + fmtDate(p.created_at), " ", ...(p.tags || "").split(",").filter(Boolean).map(t => h("span", { class: "tag" }, t.trim())))))
        : [h("p", { class: "note" }, "Пока ничего нет. Станьте первым, кто поделится опытом.")]));
    } catch (e) { toast(e.message, true); }
  }
  load();
}
function newPost() {
  const t = h("input"), tags = h("input", { placeholder: "через запятую: СПГ, перевалка, лёд" }), b = h("textarea", { rows: 10, placeholder: "Подход, кейс, формула, источник. Поддерживается Markdown. Без конфиденциальных данных." });
  modal("Поделиться опытом", h("div", {}, h("label", { class: "field" }, h("span", {}, "Заголовок"), t), h("label", { class: "field" }, h("span", {}, "Текст"), b), h("label", { class: "field" }, h("span", {}, "Теги"), tags)),
    close => [h("button", { class: "btn ghost", onclick: close }, "Отмена"), h("button", { class: "btn", onclick: async () => {
      try { const r = await api("/api/posts", { method: "POST", body: { title: t.value, body: b.value, tags: tags.value } }); close(); location.hash = "#/community/" + r.id; }
      catch (e) { toast(e.message, true); } } }, "Опубликовать")]);
}

/* ---------- база методик ---------- */
async function viewKB(id) {
  const box = h("div", { class: "page" });
  $main.replaceChildren(box);
  if (id) {
    box.append(h("button", { class: "btn ghost small", onclick: () => { location.hash = "#/kb"; } }, "← База методик"));
    try {
      const r = await fetch("/api/kb/" + id, { credentials: "same-origin" });
      if ((r.headers.get("content-type") || "").includes("application/json")) {
        const d = await r.json(); box.append(h("div", { class: "doc", style: "margin-top:14px" }, h("div", { class: "bubble", html: md(d.text) })));
      } else { const b = await r.blob(); box.append(h("p", {}, h("a", { class: "btn", href: URL.createObjectURL(b), download: "document" }, "Скачать документ"))); }
    } catch (e) { box.append(h("div", { class: "err" }, e.message)); }
    return;
  }
  box.append(h("h2", {}, "База методик"), h("p", { class: "lead" }, "Фундаментальные подходы морской логистики. Ассистент опирается на них при ответах (поиск по базе)."));
  try {
    const rows = await api("/api/kb");
    box.append(rows.length ? h("div", { class: "grid" }, ...rows.map(k => h("div", { class: "tile", onclick: () => { location.hash = "#/kb/" + k.id; } },
      h("b", {}, k.filename.replace(/\.(md|txt)$/i, "")), h("small", {}, fmtDate(k.created_at)))))
      : h("p", { class: "note" }, "База пока пуста. Администратор загружает методики в админке."));
  } catch (e) { box.append(h("div", { class: "err" }, e.message)); }
}

/* ---------- кабинет ---------- */
async function viewAccount() {
  await refreshMe();
  const b = S.me.budget;
  const o = h("input", { type: "password", autocomplete: "current-password" }), n = h("input", { type: "password", autocomplete: "new-password" });
  $main.replaceChildren(h("div", { class: "page" }, h("h2", {}, "Кабинет"), h("p", { class: "lead" }, S.user.name + " · " + S.user.email),
    h("div", { class: "two" },
      h("div", { class: "card" }, h("b", {}, "Лимит ИИ в этом месяце"), h("p", { style: "font-size:26px;margin:8px 0;color:var(--navy)" }, usd(b.spent) + " из " + usd(b.limit)),
        h("p", { class: "note" }, "Платформа бесплатна. Чтобы хватило всем, у каждого аккаунта есть месячный лимит на запросы к ИИ; он обновляется 1-го числа. Модель Astra расходует лимит примерно в 4 раза быстрее Sol.")),
      h("div", { class: "card" }, h("b", {}, "Сменить пароль"), h("label", { class: "field", style: "margin-top:8px" }, h("span", {}, "Текущий"), o), h("label", { class: "field" }, h("span", {}, "Новый (от 10 символов)"), n),
        h("button", { class: "btn", onclick: async () => { try { await api("/api/password", { method: "POST", body: { old: o.value, new: n.value } }); o.value = n.value = ""; toast("Пароль изменён"); } catch (e) { toast(e.message, true); } } }, "Сохранить")))));
}

/* ---------- админка ---------- */
async function viewAdmin() {
  const box = h("div", { class: "page" }, h("h2", {}, "Админка"), h("p", { class: "lead" }, "Ключ ИИ, лимиты расходов, пользователи и база методик."));
  $main.replaceChildren(box);
  let s; try { s = await api("/api/admin/settings"); } catch (e) { box.append(h("div", { class: "err" }, e.message)); return; }
  const key = h("input", { type: "password", autocomplete: "off", placeholder: s.openai_key_set ? "Ключ задан (…" + s.openai_key_tail + "). Введите новый, чтобы заменить" : "sk-…" });
  const ul = h("input", { type: "number", step: "0.5", min: "0", value: s.user_monthly_limit_usd });
  const gl = h("input", { type: "number", step: "1", min: "0", value: s.global_monthly_limit_usd });
  const reg = h("input", { type: "checkbox", checked: s.registration_open });
  const testOut = h("span", { class: "note" });
  const mrow = k => { const m = s.models[k]; const f = {}; const inp = (n, w = 90) => f[n] = h("input", { value: m[n], style: `width:${w}px` });
    return [h("tr", {}, h("td", {}, k), h("td", {}, inp("id", 150)), h("td", {}, inp("in", 70)), h("td", {}, inp("cached", 70)), h("td", {}, inp("out", 70))), f]; };
  const [rs, fs] = mrow("sol"), [ra, fa] = mrow("astra");
  box.append(h("div", { class: "two" },
    h("div", { class: "card" }, h("b", {}, "Ключ OpenAI и лимиты"),
      h("label", { class: "field", style: "margin-top:8px" }, h("span", {}, "API-ключ OpenAI (хранится зашифрованным, наружу не отдаётся)"), key),
      h("label", { class: "field" }, h("span", {}, "Лимит на одного пользователя, $/мес"), ul),
      h("label", { class: "field" }, h("span", {}, "Общий лимит платформы, $/мес (страховка)"), gl),
      h("label", { class: "row", style: "margin-bottom:12px" }, reg, "Открытая регистрация"),
      h("p", { class: "note" }, "Израсходовано в этом месяце: " + usd(s.spent_month) + ". Дополнительно поставьте жёсткий лимит в кабинете OpenAI (Billing → Limits)."),
      h("div", { class: "row" }, h("button", { class: "btn", onclick: async () => {
        try { await api("/api/admin/settings", { method: "PUT", body: { openai_key: key.value || null, user_monthly_limit_usd: +ul.value, global_monthly_limit_usd: +gl.value, registration_open: reg.checked,
          models: { sol: { ...s.models.sol, id: fs.id.value, in: +fs.in.value, cached: +fs.cached.value, out: +fs.out.value }, astra: { ...s.models.astra, id: fa.id.value, in: +fa.in.value, cached: +fa.cached.value, out: +fa.out.value } } } });
          key.value = ""; toast("Сохранено"); refreshMe(); viewAdmin(); } catch (e) { toast(e.message, true); } } }, "Сохранить"),
        h("button", { class: "btn ghost", onclick: async () => { testOut.textContent = "Проверяю…"; const r = await api("/api/admin/test", { method: "POST" }); testOut.textContent = r.ok ? "✅ Работает: " + r.answer : "❌ " + r.error; } }, "Проверить связь с OpenAI"), testOut)),
    h("div", { class: "card" }, h("b", {}, "Модели и цены ($ за 1 млн токенов)"),
      h("table", { class: "list", style: "margin-top:8px" }, h("tr", {}, h("th", {}, ""), h("th", {}, "ID модели"), h("th", {}, "Вход"), h("th", {}, "Кэш"), h("th", {}, "Выход")), rs, ra),
      h("p", { class: "note" }, "Цены нужны для учёта лимитов. При выходе новых моделей достаточно поменять ID и цены."))));
  // база методик
  const kbList = h("div");
  const kbFile = h("input", { type: "file", multiple: true, accept: ".md,.txt,.pdf,.docx,.json,.csv" });
  const kbSt = h("span", { class: "note" });
  box.append(h("div", { class: "section-title" }, "База методик (поиск по файлам для ассистента)"),
    h("div", { class: "card" }, h("div", { class: "row" }, kbFile, h("button", { class: "btn", onclick: async () => {
      for (const f of kbFile.files) { kbSt.textContent = "Загружаю " + f.name + "…"; const fd = new FormData(); fd.append("file", f);
        try { await api("/api/admin/kb", { method: "POST", body: fd }); } catch (e) { toast(f.name + ": " + e.message, true); } }
      kbSt.textContent = "Готово"; kbFile.value = ""; loadKb(); } }, "Загрузить"), kbSt), h("div", { style: "margin-top:10px" }, kbList)));
  async function loadKb() {
    const rows = await api("/api/kb");
    kbList.replaceChildren(rows.length ? h("table", { class: "list" }, h("tr", {}, h("th", {}, "Документ"), h("th", {}, "Размер"), h("th", {}, "")),
      ...rows.map(k => h("tr", {}, h("td", {}, k.filename), h("td", {}, Math.round(k.size / 1024) + " КБ"),
        h("td", {}, h("button", { class: "btn danger small", onclick: async () => { if (!confirmDel()) return; await api("/api/admin/kb/" + k.id, { method: "DELETE" }); loadKb(); } }, "Удалить")))))
      : h("p", { class: "note" }, "Документов пока нет."));
  }
  loadKb();
  // пользователи
  const users = await api("/api/admin/users");
  box.append(h("div", { class: "section-title" }, "Пользователи"),
    h("table", { class: "list" }, h("tr", {}, h("th", {}, "Имя"), h("th", {}, "E-mail"), h("th", {}, "Роль"), h("th", {}, "Расход/мес"), h("th", {}, "Свой лимит $"), h("th", {}, "")),
      ...users.map(x => { const lim = h("input", { type: "number", step: "0.5", placeholder: "общий", value: x.monthly_limit_usd ?? "" });
        return h("tr", {}, h("td", {}, x.name), h("td", {}, x.email), h("td", {}, x.role === "admin" ? "админ" : "пользователь"), h("td", {}, usd(x.spent_month)), h("td", {}, lim),
          h("td", {}, h("div", { class: "row" },
            h("button", { class: "btn ghost small", onclick: async () => { await api("/api/admin/users/" + x.id, { method: "PUT", body: { monthly_limit_usd: lim.value === "" ? -1 : +lim.value } }); toast("Лимит сохранён"); } }, "OK"),
            x.id !== S.user.id ? h("button", { class: "btn ghost small", onclick: async () => { await api("/api/admin/users/" + x.id, { method: "PUT", body: { disabled: !x.disabled } }); viewAdmin(); } }, x.disabled ? "Включить" : "Заблокировать") : null))); })));
  const usage = await api("/api/admin/usage");
  if (usage.length) box.append(h("div", { class: "section-title" }, "Расход за месяц"),
    h("table", { class: "list" }, h("tr", {}, h("th", {}, "День"), h("th", {}, "Модель"), h("th", {}, "Тип"), h("th", {}, "Запросов"), h("th", {}, "Сумма")),
      ...usage.map(r => h("tr", {}, h("td", {}, r.day), h("td", {}, r.model), h("td", {}, r.kind), h("td", {}, r.n), h("td", {}, usd(r.cost))))));
}

boot();
