"use strict";
/* Лоцман — каркас: боковая панель, палитра команд (Ctrl+K), тема, маршруты, мост для программ. */

Object.assign(ICONS, {
  home: '<path d="M4 11 12 4l8 7"/><path d="M6 9.5V20h12V9.5"/>',
  data: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M3.5 9.5h17M3.5 14.5h17M9.5 9.5v10"/>',
  scen: '<rect x="3.5" y="3.5" width="7" height="6" rx="1"/><rect x="13.5" y="14.5" width="7" height="6" rx="1"/><rect x="13.5" y="3.5" width="7" height="6" rx="1"/><path d="M10.5 6.5h3M17 9.5v5M10.5 7.5 14 15"/>',
  regs: '<path d="M12 4v16M6 20h12M5 8h14"/><path d="M5 8l-2.5 6a3 3 0 0 0 5 0zM19 8l-2.5 6a3 3 0 0 0 5 0z"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  lock: '<rect x="5" y="10.5" width="14" height="9.5" rx="2"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/>',
  code: '<path d="m9 7-5 5 5 5M15 7l5 5-5 5"/>',
  play: '<path d="M7 5v14l12-7z"/>',
  hist: '<path d="M4 12a8 8 0 1 0 2.4-5.7L4 8.5"/><path d="M4 4v4.5h4.5M12 8v4.5l3 2"/>',
  upload: '<path d="M12 16V4M7 9l5-5 5 5M5 20h14"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
  moon: '<path d="M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10z"/>',
  side: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M9.5 4.5v15"/>',
  logout: '<path d="M15 4h4a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1h-4M10 16l4-4-4-4M14 12H4"/>',
  shield: '<path d="M12 3.5 5 6v5.5c0 4.2 2.9 7.6 7 9 4.1-1.4 7-4.8 7-9V6z"/>',
  sparkle: '<path d="M12 3.5l1.8 5.2 5.2 1.8-5.2 1.8L12 17.5l-1.8-5.2L5 10.5l5.2-1.8z"/><path d="M18.5 15.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z"/>',
  filter: '<path d="M4 5h16l-6 7.5V19l-4-2v-4.5z"/>',
  table: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  chart: '<path d="M4 20V4M4 20h16"/><path d="M8 16v-5M12 16V8M16 16v-3"/>',
  copy: '<rect x="8.5" y="8.5" width="11" height="11" rx="2"/><path d="M15.5 8.5V6a1.5 1.5 0 0 0-1.5-1.5H6A1.5 1.5 0 0 0 4.5 6v8A1.5 1.5 0 0 0 6 15.5h2.5"/>',
  trash: '<path d="M5 7h14M10 7V5h4v2M7 7l1 13h8l1-13"/>',
  back: '<path d="M15 5l-7 7 7 7"/>',
  folder: '<path d="M3.5 7a1.5 1.5 0 0 1 1.5-1.5h4.5l2 2.5H19a1.5 1.5 0 0 1 1.5 1.5V18a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 18z"/>',
  file: '<path d="M6.5 3.5h7l4 4v13h-11z"/><path d="M13.5 3.5v4h4"/>',
  keyboard: '<rect x="2.5" y="6.5" width="19" height="11" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>',
  half: '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor"/>',
  save: '<path d="M5 4h11l3 3v13H5z"/><path d="M8 4v5h7V4M8 20v-6h8v6"/>',
  eye: '<path d="M2.5 12s3.5-6.5 9.5-6.5 9.5 6.5 9.5 6.5-3.5 6.5-9.5 6.5S2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>',
});

/* ---------- тема ---------- */
const THEME_KEY = "lotsman.theme";
function themePref() { try { return localStorage.getItem(THEME_KEY) || "auto"; } catch (_) { return "auto"; } }
function applyTheme() {
  const p = themePref();
  const dark = p === "dark" || (p === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  const m = document.querySelector('meta[name="theme-color"]');
  if (m) m.content = dark ? "#121213" : "#F7F6F2";
}
function setTheme(p) { try { localStorage.setItem(THEME_KEY, p); } catch (_) {} applyTheme(); paintSide(); }
matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", applyTheme);
applyTheme();

/* ---------- подтверждение вместо системного окна ---------- */
function ask(title, text, okText = "Удалить", danger = true) {
  return new Promise(res => {
    let done = false;
    const fin = v => { if (!done) { done = true; res(v); } };
    const bg = modal(title, h("p", { class: "ask-text" }, text), close => [
      h("button", { class: "btn ghost", onclick: () => { close(); fin(false); } }, "Отмена"),
      h("button", { class: "btn " + (danger ? "danger solid" : "amber"), onclick: () => { close(); fin(true); } }, okText)]);
    const obs = new MutationObserver(() => { if (!bg.isConnected) { obs.disconnect(); fin(false); } });
    obs.observe(document.body, { childList: true });
    setTimeout(() => bg.querySelector(".btn:last-child")?.focus(), 30);
  });
}

/* ---------- каркас ---------- */
const NAV_GROUPS = [
  [["home", "Главная", "home", "g h"], ["chat", "Ассистент", "chat", "g a"], ["tools", "Проекты", "tools", "g p"], ["data", "Данные", "data", "g d"]],
  [["map", "Карта", "map", "g m"], ["scen", "Сценарии", "scen", "g s"]],
  [["regs", "Регламенты", "regs", "g r"], ["news", "Новости", "news", "g n"], ["knowledge", "Знания", "book", "g k"]],
  [["journal", "А ты знал?", "quill", "g j"]],
];
const SIDE_KEY = "lotsman.side";
let $main, $side, $meter, $nav;
function sideCollapsed() { try { return localStorage.getItem(SIDE_KEY) === "1"; } catch (_) { return false; } }

function renderShell() {
  dropBgMaps();
  $side = h("aside", { class: "side" + (sideCollapsed() ? " mini" : ""), "aria-label": "Навигация" });
  $main = h("main", { class: "main", id: "main" });
  const mtop = h("header", { class: "mtop" },
    h("button", { class: "iconbtn onDark", "aria-label": "Открыть меню", onclick: () => document.body.classList.add("drawer-open") }, icon("menu")),
    brand(() => go("#/home")),
    h("span", { class: "grow" }),
    h("button", { class: "iconbtn onDark", "aria-label": "Поиск и команды", onclick: openPalette }, icon("search")));
  const scrim = h("div", { class: "scrim", onclick: () => document.body.classList.remove("drawer-open") });
  $app.replaceChildren(h("a", { class: "skip", href: "#main", onclick: e => { e.preventDefault(); $main.focus(); } }, "К содержимому"),
    h("div", { class: "app" }, $side, h("div", { class: "stage" }, mtop, $main)), scrim);
  $main.tabIndex = -1;
  paintSide();
}

function paintSide() {
  if (!$side) return;
  const mini = $side.classList.contains("mini");
  const navBtn = ([id, label, ic, keys]) => h("a", { class: "nav", href: "#/" + id, "data-id": id, title: mini ? label : `${label} (${keys})`,
    onclick: () => document.body.classList.remove("drawer-open") }, icon(ic), h("span", {}, label));
  const groups = (S.mode === "journal" ? [[["journal", "Редакция", "quill", "g j"]]] : NAV_GROUPS).map(g => h("div", { class: "navgroup" }, ...g.map(navBtn)));
  if (S.user.role === "admin") groups.push(h("div", { class: "navgroup" },
    navBtn(["admin", "Админка", "gear", ""]), navBtn(["code", "Код системы", "code", ""])));
  $nav = h("nav", { class: "navs" }, ...groups);
  const cabs = userCabs();
  const cab = cabs.length > 1
    ? h("div", { class: "cabsw", role: "group", "aria-label": "Кабинет" }, ...cabs.map(c =>
      h("button", { class: c === S.cab ? "on" : "", "aria-pressed": String(c === S.cab), title: "Кабинет «" + CAB_NAMES[c] + "»",
        onclick: () => switchCab(c) }, mini ? CAB_NAMES[c][0] : CAB_NAMES[c])))
    : h("div", { class: "cabone", title: "Кабинет «" + CAB_NAMES[S.cab] + "»" }, mini ? CAB_NAMES[S.cab][0] : "Кабинет «" + CAB_NAMES[S.cab] + "»");
  $meter = h("div", { class: "meter", title: "Месячный лимит на запросы к ИИ. Работа с данными и кодом его не тратит." });
  const theme = themePref(), nextTheme = { auto: "light", light: "dark", dark: "auto" }[theme];
  const themeLbl = { auto: "Тема как в системе", light: "Светлая тема", dark: "Тёмная тема" }[theme];
  const menu = h("div", { class: "menu up", hidden: true });
  const closeMenu = () => { menu.hidden = true; document.removeEventListener("click", outside); };
  const outside = e => { if (!menu.parentNode?.contains(e.target)) closeMenu(); };
  const mi = (ic, label, fn) => h("button", { onclick: () => { closeMenu(); fn(); } }, icon(ic), label);
  menu.append(mi("user", "Аккаунт", () => go("#/account")), mi("keyboard", "Горячие клавиши", showKeys), h("hr"),
    mi("logout", "Выйти", async () => { await api("/api/logout", { method: "POST" }); S.user = null; S.tool = null; boot(); }));
  $side.replaceChildren(
    h("div", { class: "sidetop" }, brand(() => go("#/home")),
      h("button", { class: "iconbtn onDark collapse", title: mini ? "Развернуть панель" : "Свернуть панель", "aria-label": "Свернуть или развернуть панель",
        onclick: () => { $side.classList.toggle("mini"); try { localStorage.setItem(SIDE_KEY, $side.classList.contains("mini") ? "1" : "0"); } catch (_) {} paintSide(); } }, icon("side"))),
    h("button", { class: "findbtn", onclick: openPalette, title: "Поиск и команды (Ctrl+K)" }, icon("search"), h("span", {}, "Поиск и команды"), h("kbd", {}, "Ctrl K")),
    cab, $nav,
    h("div", { class: "sidefoot" }, $meter,
      h("div", { class: "row tight" },
        h("div", { class: "usermenu" }, h("button", { class: "userbtn", "aria-haspopup": "true", title: S.user.login,
          onclick: e => { e.stopPropagation(); menu.hidden = !menu.hidden; if (!menu.hidden) document.addEventListener("click", outside); } },
          h("span", { class: "ava" }, (S.user.login || "?")[0]), h("span", { class: "uname" }, S.user.login)), menu),
        h("button", { class: "iconbtn onDark", title: themeLbl + ". Нажмите, чтобы сменить", "aria-label": themeLbl, onclick: () => setTheme(nextTheme) },
          icon(theme === "dark" ? "moon" : theme === "light" ? "sun" : "half")))));
  markNav();
  paintMeter();
}
function markNav() {
  if (!$nav) return;
  const v = (location.hash.replace(/^#\/?/, "").split(/[/?]/)[0]) || "home";
  $nav.querySelectorAll(".nav").forEach(b => { const on = b.dataset.id === v; b.classList.toggle("on", on); on ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"); });
}
function paintMeter() {
  if (!$meter || !S.me) return;
  if (S.mode === "journal") { $meter.replaceChildren(); $meter.hidden = true; return; }   // в редакции один общий бюджет, лимитов на человека нет
  const b = S.me.budget, p = Math.min(100, b.limit ? b.spent / b.limit * 100 : 100);
  $meter.replaceChildren(h("span", {}, "ИИ в этом месяце"), h("b", {}, `${usd(b.spent)} из ${usd(b.limit)}`), h("div", { class: "bar" }, h("i", { style: `width:${p}%` })));
}

/* ---------- маршруты ---------- */
function go(hash) { if (location.hash === hash) route(); else location.hash = hash; }
window.addEventListener("hashchange", () => S.user && route());
function route() {
  const [path, query] = location.hash.replace(/^#\/?/, "").split("?");
  const parts = path.split("/"), v = parts[0] || (S.mode === "journal" ? "journal" : "home");
  markNav();
  document.body.classList.remove("drawer-open");
  document.querySelectorAll(".modal-bg, .colmenu").forEach(x => x.remove());
  const qs = new URLSearchParams(query || "");
  if (qs.get("t")) { const t = qs.get("t"); S.tool = { kind: t[0], id: t.slice(1) }; S.toolMax = false; }
  if (BD.off) { BD.off(); BD.off = null; }
  if (v !== "map" && worldMap) { worldMap.remove(); worldMap = null; clearInterval(aisTimer); }
  if (PW.off) { PW.off(); PW.off = null; }
  dropBgMaps(); $wb = null; $list = null;
  const titles = { home: "Главная", chat: "Ассистент", tools: "Проекты", data: "Данные", map: "Карта", scen: "Сценарии", regs: "Регламенты",
    news: "Новости", knowledge: "Знания", journal: "А ты знал?", account: "Аккаунт", admin: "Админка", code: "Код системы" };
  document.title = S.mode === "journal" ? (v === "journal" ? "А ты знал? — редакция" : (titles[v] || "Редакция") + " — А ты знал?")
    : (titles[v] ? titles[v] + " — " : "") + "Лоцман";
  if (S.mode === "journal" && !["journal", "account", "admin", "code"].includes(v)) return go("#/journal");   // отдельная редакция: только журнал
  if (v === "home") return viewHome();
  if (v === "chat") return viewAssistant(parts[1] ? +parts[1] : null);
  if (v === "tools") return parts[1] ? viewProject(parts[1], parts[2]) : viewTools();
  if (v === "data") return parts[1] ? viewDataset(+parts[1]) : viewData();
  if (v === "map") return viewMap();
  if (v === "news") return viewNews();
  if (v === "scen") return parts[1] ? (parts[1][0] === "g" ? viewGame(+parts[1].slice(1)) : viewBoard(+parts[1])) : viewScenList(qs.get("m") === "game" ? "game" : "inv");
  if (v === "regs") return viewRegs(parts[1] ? decodeURIComponent(parts[1]) : null);
  if (v === "knowledge") return viewKnowledge(parts[1] || "kb", parts[2] ? +parts[2] : null);
  if (v === "journal") return parts[1] === "case" ? viewJournalCase(+parts[2]) : parts[1] === "issue" ? viewJournalIssue(+parts[2])
    : parts[1] === "graph" ? viewJournalGraph() : parts[1] === "lessons" ? viewJournalLessons() : parts[1] === "ask" ? viewJournalAsk() : parts[1] === "series" && parts[2] ? viewJournalSeries(+parts[2]) : parts[1] === "notes" ? viewJournalNotes(parts[2] ? +parts[2] : null) : parts[1] === "tool" ? viewJournalTool(+parts[2]) : viewJournal();
  if (v === "account") return viewAccount();
  if (v === "admin" && S.user.role === "admin") return viewAdmin();
  if (v === "code" && S.user.role === "admin") return viewCode(parts.slice(1).join("/"));
  go("#/home");
}
function pageWrap(...kids) { const w = h("div", { class: "wrap" }, ...kids); $main.replaceChildren(h("div", { class: "page" }, w)); return w; }
/* Заголовок страницы: название, одна строка пояснения (по желанию) и действия справа */
function pageHead(title, sub, ...actions) {
  return h("header", { class: "phead" }, h("div", { class: "grow" }, h("h1", {}, title), sub ? h("p", {}, sub) : null),
    actions.length ? h("div", { class: "row" }, ...actions) : null);
}
function emptyState(ic, title, text, ...actions) {
  return h("div", { class: "empty-state" }, h("div", { class: "es-ic" }, icon(ic)), h("b", {}, title), text ? h("p", {}, text) : null,
    actions.length ? h("div", { class: "row center" }, ...actions) : null);
}

/* ---------- палитра команд ---------- */
const PAL = { el: null };
function commands() {
  const c = [];
  NAV_GROUPS.flat().forEach(([id, label, ic, keys]) => c.push({ ic, title: label, sub: "Открыть раздел", keys, run: () => go("#/" + id) }));
  c.push({ ic: "chat", title: "Новый диалог с ассистентом", sub: "Создать", run: () => { S.tool = null; go("#/chat"); } });
  c.push({ ic: "plus", title: "Новый проект из шаблона", sub: "Создать — без ИИ", run: () => newProjectDialog() });
  c.push({ ic: "scen", title: "Штабная игра", sub: "Прогон замысла через риски", run: () => go("#/scen?m=game") });
  c.push({ ic: "sparkle", title: "Собрать проект с ассистентом", sub: "Создать", run: () => askToChatPrefill("Нужна программа: ") });
  c.push({ ic: "upload", title: "Загрузить таблицу в «Данные»", sub: "CSV, Excel, JSON — остаются на сервере", run: () => { go("#/data"); setTimeout(() => document.getElementById("dataFile")?.click(), 300); } });
  c.push({ ic: "scen", title: "Новое расследование", sub: "Создать", run: () => go("#/scen") });
  userCabs().filter(x => x !== S.cab).forEach(x => c.push({ ic: "globe", title: `Перейти в кабинет «${CAB_NAMES[x]}»`, sub: "Кабинет", run: () => switchCab(x) }));
  c.push({ ic: "sun", title: "Светлая тема", sub: "Вид", run: () => setTheme("light") });
  c.push({ ic: "moon", title: "Тёмная тема", sub: "Вид", run: () => setTheme("dark") });
  c.push({ ic: "half", title: "Тема как в системе", sub: "Вид", run: () => setTheme("auto") });
  c.push({ ic: "side", title: "Свернуть или развернуть панель", sub: "Вид", run: () => $side.querySelector(".collapse").click() });
  c.push({ ic: "keyboard", title: "Горячие клавиши", sub: "Справка", keys: "?", run: showKeys });
  c.push({ ic: "user", title: "Аккаунт и кабинеты", sub: "Открыть", run: () => go("#/account") });
  if (S.user.role === "admin") {
    c.push({ ic: "gear", title: "Админка", sub: "Открыть", run: () => go("#/admin") });
    c.push({ ic: "code", title: "Код системы", sub: "Исходники и инструкции ИИ", run: () => go("#/code") });
  }
  return c;
}
function openPalette() {
  if (PAL.el) return;
  const inp = h("input", { class: "pal-in", placeholder: "Раздел, проект, таблица, диалог или команда", "aria-label": "Поиск и команды", autocomplete: "off" });
  const list = h("div", { class: "pal-list", role: "listbox" });
  const box = h("div", { class: "pal", role: "dialog", "aria-label": "Поиск и команды" },
    h("div", { class: "pal-top" }, icon("search"), inp, h("kbd", {}, "Esc")), list,
    h("div", { class: "pal-foot" }, h("span", {}, h("kbd", {}, "↑"), h("kbd", {}, "↓"), " выбрать"), h("span", {}, h("kbd", {}, "Enter"), " открыть")));
  const bg = h("div", { class: "pal-bg", onclick: e => { if (e.target === bg) close(); } }, box);
  document.body.append(bg);
  PAL.el = bg;
  const prevFocus = document.activeElement;
  let items = [], sel = 0, timer, seq = 0;
  const ICK = { project: "tools", data: "data", chat: "chat", board: "scen", post: "book", news: "news" };
  function paint(remote) {
    const q = inp.value.trim().toLowerCase();
    const cmds = commands().filter(c => !q || (c.title + " " + c.sub).toLowerCase().includes(q));
    items = [...(remote || []).map(r => ({ ic: ICK[r.kind] || "file", title: r.title, sub: r.sub, run: () => r.url ? window.open(r.url, "_blank", "noopener") : go(r.href) })), ...cmds].slice(0, 40);
    sel = Math.min(sel, Math.max(0, items.length - 1));
    list.replaceChildren(...(items.length ? items.map((it, i) => h("button", { class: "pal-it" + (i === sel ? " on" : ""), role: "option", "aria-selected": String(i === sel),
      onmousemove: () => { if (sel !== i) { sel = i; mark(); } }, onclick: () => { close(); it.run(); } },
      icon(it.ic), h("span", { class: "t" }, it.title), h("small", {}, it.sub || ""), it.keys ? h("kbd", {}, it.keys) : null))
      : [h("p", { class: "pal-empty" }, q.length < 2 ? "Начните вводить" : "Ничего не нашлось")]));
  }
  function mark() { [...list.children].forEach((b, i) => { b.classList.toggle("on", i === sel); b.setAttribute("aria-selected", String(i === sel)); }); list.children[sel]?.scrollIntoView({ block: "nearest" }); }
  function close() { bg.remove(); PAL.el = null; prevFocus?.focus?.(); }
  inp.addEventListener("input", () => {
    sel = 0; paint(PAL.last && inp.value.trim().length >= 2 ? PAL.last : null);
    clearTimeout(timer);
    const q = inp.value.trim();
    if (q.length < 2) return;
    const my = ++seq;
    timer = setTimeout(async () => { try { const r = await api("/api/search?q=" + encodeURIComponent(q)); if (my === seq && PAL.el) { PAL.last = r.items; paint(r.items); } } catch (_) {} }, 160);
  });
  inp.addEventListener("keydown", e => {
    if (e.key === "ArrowDown") { e.preventDefault(); sel = Math.min(items.length - 1, sel + 1); mark(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); sel = Math.max(0, sel - 1); mark(); }
    else if (e.key === "Enter") { e.preventDefault(); const it = items[sel]; if (it) { close(); it.run(); } }
    else if (e.key === "Escape") { e.preventDefault(); close(); }
  });
  PAL.last = null;
  paint();
  inp.focus();
}

/* ---------- горячие клавиши ---------- */
const KEYS = [["Ctrl K", "Поиск и команды"], ["?", "Эта справка"], ["g, затем h", "Главная"], ["g, затем a", "Ассистент"], ["g, затем p", "Проекты"],
  ["g, затем d", "Данные"], ["g, затем m", "Карта"], ["g, затем s", "Сценарии"], ["g, затем r", "Регламенты"], ["g, затем n", "Новости"],
  ["g, затем k", "Знания"], ["Ctrl S", "Сохранить код проекта"], ["Ctrl Enter", "Выполнить Python в «Данных»"], ["Esc", "Закрыть окно"]];
function showKeys() {
  modal("Горячие клавиши", h("table", { class: "keys" }, ...KEYS.map(([k, d]) => h("tr", {}, h("td", {}, ...k.split(" ").map(x => x === "," || x === "затем" ? " " + x + " " : h("kbd", {}, x.replace(",", "")))), h("td", {}, d)))),
    close => [h("button", { class: "btn", onclick: close }, "Понятно")]);
}
let gPending = 0;
document.addEventListener("keydown", e => {
  if (!S.user) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); PAL.el ? PAL.el.remove() || (PAL.el = null) : openPalette(); return; }
  if (e.key === "Escape") {
    const m = document.querySelector(".modal-bg:last-of-type");
    if (m && !PAL.el) { m.remove(); return; }
    document.body.classList.remove("drawer-open");
  }
  const t = e.target, typing = t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.closest?.(".cm-editor");
  if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "?") { e.preventDefault(); showKeys(); return; }
  if (e.key === "g") { gPending = Date.now(); return; }
  if (gPending && Date.now() - gPending < 1200) {
    const hit = NAV_GROUPS.flat().find(x => x[3] === "g " + e.key);
    gPending = 0;
    if (hit) { e.preventDefault(); go("#/" + hit[0]); }
  }
});

/* ---------- мост для программ (Lotsman SDK) ----------
   Программы работают в изолированной рамке без сети. Таблицы и сохранённое состояние
   они получают только здесь: таблицы — после явного разрешения пользователя. В ИИ ничего не уходит. */
const GRANT = n => "lotsman.grant." + S.cab + "." + n;
function granted(tool) { try { return localStorage.getItem(GRANT(tool)) === "1"; } catch (_) { return false; } }
function setGrant(tool, v) { try { v ? localStorage.setItem(GRANT(tool), "1") : localStorage.removeItem(GRANT(tool)); } catch (_) {} }
const pendingGrant = {};
function askGrant(tool, title) {
  if (granted(tool)) return Promise.resolve(true);
  if (pendingGrant[tool]) return pendingGrant[tool];
  pendingGrant[tool] = ask("Доступ к вашим данным",
    `Проект «${title}» просит доступ к таблицам из раздела «Данные» этого кабинета. Проект работает в изолированной рамке без интернета: таблицы не уйдут ни в ИИ, ни за пределы Лоцмана. Разрешение можно отозвать на странице проекта.`,
    "Разрешить", false).then(ok => { if (ok) setGrant(tool, true); delete pendingGrant[tool]; return ok; });
  return pendingGrant[tool];
}
let DSCACHE = null;
async function dsList() { DSCACHE = await api("/api/data"); return DSCACHE; }
window.addEventListener("message", async e => {
  const d = e.data;
  if (!d || d.lotsman !== 1 || typeof d.op !== "string") return;
  const frame = [...document.querySelectorAll("iframe[data-tool]")].find(f => f.contentWindow === e.source);
  if (!frame) return;
  const tool = frame.dataset.tool, title = frame.dataset.title || "Проект", preview = frame.dataset.preview === "1";
  const reply = (result, error) => e.source.postMessage({ lotsmanReply: 1, id: d.id, result, error }, "*");
  try {
    const a = d.args || {};
    if (d.op === "state.load") return reply((await api("/api/tool-state/" + tool)).data);
    if (d.op === "state.save") { if (preview) return reply(true); await api("/api/tool-state/" + tool, { method: "PUT", body: { data: a.data ?? null } }); return reply(true); }
    if (d.op.startsWith("data.")) {
      if (preview) return reply(null, "Данные доступны после открытия проекта");
      if (!(await askGrant(tool, title))) return reply(null, "Доступ к данным не разрешён");
      const list = await dsList();
      if (d.op === "data.list") return reply(list.map(x => ({ name: x.name, rows: x.rows, columns: x.columns })));
      if (d.op === "data.get") {
        const ds = list.find(x => x.name === a.name) || list.find(x => String(x.id) === String(a.name));
        if (!ds) return reply(null, `Таблица «${a.name}» не найдена в «Данных»`);
        const all = await api(`/api/data/${ds.id}/all`);
        return reply({ name: all.name, columns: all.columns, rows: all.rows });
      }
      if (d.op === "data.save") {
        const cols = (a.columns || []).map(c => typeof c === "string" ? c : c.name);
        const r = await api("/api/data/table", { method: "POST", body: { name: String(a.name || "Результат").slice(0, 120), columns: cols, rows: a.rows || [] } });
        toast(`Проект сохранил таблицу «${a.name}» в «Данные»`);
        return reply({ id: r.id });
      }
    }
    reply(null, "Неизвестная операция: " + d.op);
  } catch (x) { reply(null, x.message || String(x)); }
});
/* Рамка с программой: единые атрибуты для моста и изоляции */
function toolFrame(kind, id, title, opts = {}) {
  const src = cq(kind === "b" ? "/run/builtin/" + id : "/run/program/" + id + "?v=" + (opts.v || Date.now()));
  return h("iframe", { src, title, sandbox: "allow-scripts allow-downloads allow-modals", "data-tool": kind + id, "data-title": title,
    ...(opts.preview ? { "data-preview": "1", loading: "lazy", tabindex: "-1", "aria-hidden": "true" } : {}) });
}
