"use strict";
/* Лоцман — клиентское приложение (без фреймворков) */

const $app = document.getElementById("app");
const S = { user: null, me: null, convId: null, busy: false, atts: [], drawerTab: "chats",
  tool: null, toolMax: false, prefill: "",
  model: "sol", effort: "medium", tools: { web: true, kb: true, img: true }, cab: null };

/* ---------- кабинеты «Море» и «Ж/д»: данные не пересекаются, сервер проверяет кабинет в каждом запросе ---------- */
const CAB_NAMES = { sea: "Море", rail: "Ж/д" };
function userCabs() { return String((S.user && S.user.cabinets) || "sea").split(",").filter(c => c in CAB_NAMES); }
function isRail() { return S.cab === "rail"; }
function ct(key, sea) { return isRail() && RAIL_TX[key] !== undefined ? RAIL_TX[key] : sea; }
function cq(u) { return S.cab && /^\/(api|run)\//.test(u) ? u + (u.includes("?") ? "&" : "?") + "cab=" + S.cab : u; }
function setCab(c) { S.cab = c; document.documentElement.dataset.cab = c; try { localStorage.setItem("lotsman.cab", c); } catch (_) {} }
function pickCab() {
  const cs = userCabs(); let c = S.user.last_cab;
  if (!cs.includes(c)) { try { c = localStorage.getItem("lotsman.cab"); } catch (_) { c = null; } }
  if (!cs.includes(c)) c = cs.includes(S.user.primary_cab) ? S.user.primary_cab : cs[0];
  setCab(c);
}
async function switchCab(c) {
  if (c === S.cab || !userCabs().includes(c)) return;
  setCab(c); S.user.last_cab = c;
  S.convId = null; S.tool = null; REGS = null; LG.convId = null;
  api("/api/me/last-cabinet", { method: "PUT", body: { cab: c } }).catch(() => {});
  await refreshMe(); renderShell(); go("#/home");
}
function cabSwitch() {
  const cs = userCabs();
  if (cs.length < 2) return isRail() ? h("span", { class: "cabtag" }, CAB_NAMES.rail) : null;
  return h("div", { class: "cabsw", role: "group", "aria-label": "Кабинет" }, ...cs.map(c =>
    h("button", { class: c === S.cab ? "on" : "", "aria-pressed": String(c === S.cab), title: "Кабинет «" + CAB_NAMES[c] + "»", onclick: () => switchCab(c) }, CAB_NAMES[c])));
}
const RAIL_TX = {
  ideas: [
    ["Парк вагонов под план", "Хочу программу, которая считает, сколько вагонов нужно под план перевозки: объём в месяц, плечо, оборот вагона, простой у порта. Задай вопросы, что нужно учесть"],
    ["Оборот вагона", "Разложи оборот полувагона: гружёный рейс 3 200 км, порожний возврат тем же плечом, погрузка и выгрузка. Каких данных не хватает?"],
    ["Колея 1520 и 1435", "Как устроена перевалка с колеи 1520 на 1435 на переходах в Китай и что ограничивает пропускную способность? Дай источники с датами"],
    ["Записка с графиком", "Подготовь записку для руководства в Word с графиком: сравнение двух маршрутов вывоза по железной дороге до порта. Сначала спроси исходные данные"]],
  starters: [
    ["Собрать «вагонометр»", "Хочу программу, которая считает потребность в вагонах под план погрузки с учётом оборота и простоя у порта. Задай вопросы, что нужно учесть"],
    ["Претензия за просрочку", "Груз пришёл на 4 дня позже срока доставки. Как посчитать пени по Уставу ЖДТ и что приложить к претензии? Дай ссылки на нормы"],
    ["Оборот и вагоно-сутки", "Разложи оборот полувагона на элементы: гружёный рейс, порожний возврат, погрузка, выгрузка, ожидание у порта. Каких данных не хватает?"],
    ["Записка с графиками", "Подготовь записку для руководства в Word с графиком: сравнение двух маршрутов вывоза по железной дороге. Сначала спроси исходные данные"]],
  homePh: "Например: сколько полувагонов нужно под 3 млн т угля в год до Усть-Луги?",
  homeSub: "Опишите её словами — Лоцман уточнит данные, посчитает парк, оборот и вагоно-сутки и, если нужно, соберёт программу.",
  mapCap: "Железные дороги, перевалки ж/д–море, порты",
  emptyP: "Лоцман задаст вопросы, подсветит нюансы и посчитает парк, оборот вагона и вагоно-сутки — или соберёт под задачу программу. Программы сохраняются в «Проектах» кабинета «Ж/д»: их можно дорабатывать словами, запускать, выгружать и публиковать. Цифры без источника Лоцман не придумывает и попросит данные.",
  scenEx: [
    "Хватит ли пропускной способности Восточного полигона под рост экспорта угля к 2030 году?",
    "Что будет с контейнерным транзитом Китай — Европа, если ограничат проход через один из погранпереходов?",
    "Куда уйдёт вывоз удобрений, если порты Балтики окажутся перегружены?",
    "Как индексация тарифов на перевозку повлияет на экономику дальних перевозок угля?"],
  calcAsk: "Что здесь стоит посчитать? Предложи расчёт (парк вагонов, оборот, вагоно-сутки, расстояния), выполни его и положи итог на доску.",
  regsPh: "Найти: СМГС, накладная, пени, ГУ-12…",
  logi: "железнодорожной логистики",
  lgHello: "Разберу норму Устава ЖДТ, правила перевозок, тарифный вопрос или условия СМГС, проверю действующую редакцию по официальным источникам и помогу составить претензию. Можно приложить договор в PDF или DOCX.",
  lgPh: "Вопрос юристу: «Как считать пени за просрочку, если вагон переадресовали в пути?»",
  newsP: "Железнодорожные издания России и мира в одной ленте. ",
  kbP: "Методики железнодорожной логистики и опыт, которым делятся пользователи. Ассистент опирается на оба раздела.",
  kbSearchPh: "Поиск: оборот вагона, тариф, погранпереход",
  tagsPh: "через запятую: вагоны, тариф, перевалка",
};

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
const ICONS = {
  chat: '<path d="M4 5h16v11H9l-5 4z"/>',
  tools: '<path d="M14.5 4.5a4 4 0 0 0-5.2 5.2L4 15v5h5l5.3-5.3a4 4 0 0 0 5.2-5.2l-2.8 2.8-2.5-.5-.5-2.5z"/>',
  map: '<circle cx="12" cy="12" r="8.5"/><path d="M12 3.5v3M12 17.5v3M3.5 12h3M17.5 12h3"/><path d="M14.8 9.2 13 13l-3.8 1.8L11 11z"/>',
  news: '<path d="M5 5h11v14H6a1 1 0 0 1-1-1z"/><path d="M16 9h3v9a1 1 0 0 1-2 0V9M8 9h5M8 12h5M8 15h3"/>',
  book: '<path d="M4 5.5c3-1 5.5-1 8 1 2.5-2 5-2 8-1V19c-3-1-5.5-1-8 1-2.5-2-5-2-8-1z"/><path d="M12 6.5V20"/>',
  user: '<circle cx="12" cy="8.5" r="3.5"/><path d="M5 20c1-3.5 3.8-5 7-5s6 1.5 7 5"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M12 3v2.5M12 18.5V21M3 12h2.5M18.5 12H21M5.6 5.6l1.8 1.8M16.6 16.6l1.8 1.8M5.6 18.4l1.8-1.8M16.6 7.4l1.8-1.8"/>',
  max: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
  min: '<path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/>',
  close: '<path d="M6 6l12 12M18 6 6 18"/>',
  dl: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
  edit: '<path d="M4 20h4L19 9l-4-4L4 16z"/>',
  ext: '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
  send: '<path d="M12 19V5M6 11l6-6 6 6"/>',
  clip: '<path d="M20 11.5 12.2 19.3a5 5 0 0 1-7.1-7.1l8-8a3.3 3.3 0 0 1 4.7 4.7l-8 8a1.7 1.7 0 0 1-2.4-2.4l7.4-7.4"/>',
  globe: '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.5 2.6 3.6 5.4 3.6 8.5s-1.1 5.9-3.6 8.5c-2.5-2.6-3.6-5.4-3.6-8.5S9.5 6.1 12 3.5z"/>',
  image: '<rect x="3.5" y="5" width="17" height="14" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="m20.5 16-5-5-8.5 8"/>',
};
function icon(name) { const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"); s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("class", "i"); s.setAttribute("aria-hidden", "true"); s.innerHTML = ICONS[name]; return s; }
async function api(path, opts = {}) {
  const o = { method: opts.method || "GET", headers: { "X-Lotsman": "1", ...(S.cab ? { "X-Cabinet": S.cab } : {}) }, credentials: "same-origin" };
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
    headers: { "X-Lotsman": "1", "Content-Type": "application/json", ...(S.cab ? { "X-Cabinet": S.cab } : {}) }, body: JSON.stringify(body) });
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
if (window.DOMPurify) DOMPurify.addHook("afterSanitizeAttributes", n => {
  if (n.tagName === "A") { n.setAttribute("target", "_blank"); n.setAttribute("rel", "noopener noreferrer"); if (n.getAttribute("href")) n.setAttribute("href", cq(n.getAttribute("href"))); }
  if (n.tagName === "IMG" && n.getAttribute("src")) n.setAttribute("src", cq(n.getAttribute("src"))); });
function toast(msg, bad) { const t = h("div", { class: "toast" + (bad ? " bad" : "") }, msg); document.body.append(t); setTimeout(() => t.remove(), 3500); }
function fmtDate(ts) { return new Date(ts * 1000).toLocaleDateString("ru-RU", { day: "numeric", month: "short", year: "numeric" }); }
function fmtWhen(ts) {
  const d = new Date(ts * 1000), now = new Date();
  const time = d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === now.toDateString()) return "сегодня, " + time;
  const y = new Date(now); y.setDate(now.getDate() - 1);
  if (d.toDateString() === y.toDateString()) return "вчера, " + time;
  return d.toLocaleDateString("ru-RU", { day: "numeric", month: "short" });
}
function usd(x) { return "$" + (x || 0).toFixed(x < 1 ? 3 : 2); }
function nf(x, d = 0) { return (x || 0).toLocaleString("ru-RU", { maximumFractionDigits: d, minimumFractionDigits: d }); }
function confirmDel() { return window.confirm("Удалить безвозвратно?"); }
function modal(title, body, actions) {
  const bg = h("div", { class: "modal-bg", onclick: e => { if (e.target === bg) bg.remove(); } },
    h("div", { class: "modal", role: "dialog" }, h("h3", {}, title), body, h("div", { class: "row", style: "justify-content:flex-end;margin-top:16px" }, actions(() => bg.remove()))));
  document.body.append(bg); return bg;
}
function brand(onclick) { return h(onclick ? "button" : "div", { class: "brand", onclick, "aria-label": "Лоцман — на главную" }, h("img", { src: "/static/favicon.svg", alt: "" }), h("span", {}, "Лоцман")); }

/* ---------- главная и вход ---------- */
async function boot() {
  let st;
  try { st = await api("/api/state"); } catch (e) { $app.replaceChildren(h("div", { class: "boot" }, "Сервер недоступен: " + e.message)); return; }
  if (!st.user) return renderLanding(st, st.setup_needed ? "setup" : "login");
  S.user = st.user;
  pickCab();
  await refreshMe();
  renderShell();
  route();
}
async function refreshMe() { S.me = await api("/api/me"); paintMeter(); }

function renderLanding(st, mode) {
  const card = h("div", { class: "authcard", id: "auth" });
  const toAuth = m => () => { fillAuth(card, st, m); card.scrollIntoView({ behavior: "smooth", block: "center" }); };
  const page = h("div", { class: "landing" },
    h("header", { class: "topbar" }, brand(), h("span", { class: "grow" }),
      h("button", { class: "btn onDark", onclick: toAuth(st.setup_needed ? "setup" : "login") }, st.setup_needed ? "Настроить" : "Войти")),
    h("section", { class: "lhero" }, h("div", { id: "heromap", "aria-hidden": "true" }), h("div", { class: "veil" }),
      h("div", { class: "inner" },
        h("div", {},
          h("h1", {}, "Рабочее место морского логиста"),
          h("p", { class: "lede" }, "Опишите задачу словами. Лоцман уточнит исходные данные, посчитает рейс в судосутках на сервере и соберёт под задачу программу, которая останется у вас в проектах.")),
        card)),
    h("section", { class: "lsec" },
      h("h2", {}, "От вопроса до рабочей программы"),
      h("div", { class: "steps" },
        h("div", {}, h("b", {}, "Опишите задачу"), h("p", {}, "Например: сколько газовозов нужно под план вывоза с перевалкой через хаб. Можно приложить Excel, PDF или чертёж.")),
        h("div", {}, h("b", {}, "Ответьте на вопросы"), h("p", {}, "Лоцман спросит то, без чего расчёт неверен: скорость, стоянки, ледовые окна, балластное плечо. Цифр без источника он не придумывает.")),
        h("div", {}, h("b", {}, "Работайте с результатом"), h("p", {}, "Программа сохраняется в «Проектах». Её можно доработать словами, выгрузить в HTML или опубликовать для коллег.")))),
    h("section", { class: "lsec demo" },
      h("div", {}, h("h2", {}, "Всё считается в судосутках"),
        h("p", { class: "intro" }, "Единая мера для рейса, флота и перевалки. Расчёты выполняются кодом на сервере платформы, а не «на глаз» языковой моделью, поэтому каждую цифру можно проверить."),
        h("p", { class: "intro" }, "Правовую сторону — санкции, ограничения, новые возможности — Лоцман проверяет по свежим источникам и указывает дату.")),
      h("div", { class: "chatdemo", "aria-label": "Пример ответа" },
        h("div", { class: "me" }, "Разложи рейс газовоза: 6 500 миль, 17 узлов, стоянки по 1,5 сут"),
        h("div", { class: "bot" }, h("p", {}, "Круговой рейс, пример расчёта:"),
          h("table", {}, h("tr", {}, h("th", {}, "Этап"), h("th", { class: "n" }, "Судосутки")),
            h("tr", {}, h("td", {}, "Гружёный переход"), h("td", { class: "n" }, "15,9")),
            h("tr", {}, h("td", {}, "Балластный переход"), h("td", { class: "n" }, "15,9")),
            h("tr", {}, h("td", {}, "Погрузка и выгрузка"), h("td", { class: "n" }, "3,0")),
            h("tr", { class: "total" }, h("td", {}, "Круговой рейс"), h("td", { class: "n" }, "34,9"))),
          h("p", { class: "ask-more" }, "Чтобы уточнить: есть ли ледовый участок, ожидание у терминала и ограничения по осадке?")))),
    h("section", { class: "lsec" },
      h("h2", {}, "Что внутри"),
      h("div", { class: "feats" },
        h("div", {}, h("b", {}, "Ассистент-программист"), h("p", {}, "Перевалки, гружёные и балластные плечи, записки для руководства с графиками и картинками.")),
        h("div", {}, h("b", {}, "Проекты"), h("p", {}, "Флотометры, симуляторы, планировщики. Лоцман сначала ищет готовую программу и дорабатывает её, а не пишет с нуля.")),
        h("div", {}, h("b", {}, "Карта"), h("p", {}, "Терминалы СПГ, узкие места, морские маршруты с расстоянием и временем в пути, живые суда по AIS.")),
        h("div", {}, h("b", {}, "Новости и знания"), h("p", {}, "Ведущие отраслевые издания в одной ленте, база методик и опыт, которым делятся пользователи.")),
        h("div", {}, h("b", {}, "Два кабинета: Море и Ж/д"), h("p", {}, "У каждого свои проекты, карта, новости и регламенты. Основной кабинет выбирается при регистрации, второй включается в настройках.")))),
    h("footer", { class: "lfoot" }, h("div", { class: "lsec" },
      h("span", {}, "Лоцман работает с открытыми данными и обезличенными подходами."), h("span", {}, "Бесплатно, с месячным лимитом на запросы к ИИ."))));
  $app.replaceChildren(page);
  fillAuth(card, st, mode);
  drawHeroMap();
}
function fillAuth(card, st, mode) {
  const err = h("div", { class: "err" }), f = {};
  const inp = (key, label, type = "text", extra = {}) => h("label", { class: "field" }, h("span", {}, label), f[key] = h("input", { type, required: true, ...extra }));
  let title, sub, fields, btnText, endpoint;
  if (mode === "setup") {
    title = "Первичная настройка"; sub = "Создайте учётную запись администратора. Код установки выдаётся владельцу сервера.";
    fields = [inp("token", "Код установки"), inp("login", "Логин", "text", { autocomplete: "username" }),
      inp("password", "Пароль, не короче 10 символов", "password", { autocomplete: "new-password", minlength: 10 })];
    btnText = "Создать администратора"; endpoint = "/api/setup";
  } else if (mode === "register") {
    title = "Регистрация"; sub = "Нужны только логин и пароль. Почту и имя мы не спрашиваем.";
    fields = [inp("login", "Логин: латиница, цифры, точка, дефис", "text", { autocomplete: "username", pattern: "[A-Za-z0-9_.\\-]{3,32}" }),
      inp("password", "Пароль, не короче 10 символов", "password", { autocomplete: "new-password", minlength: 10 })];
    const cabIn = f.cabinet = h("input", { type: "hidden", value: "sea" });
    const cabPick = h("div", { class: "cabpick", role: "radiogroup", "aria-label": "Основной кабинет" }, ...[["sea", "Море", "Суда, фрахт, порты, перевалка"], ["rail", "Ж/д", "Вагоны, тарифы, станции, переходы"]].map(([k, l, d]) =>
      h("button", { type: "button", role: "radio", class: k === "sea" ? "on" : "", "aria-checked": String(k === "sea"), onclick: e => { cabIn.value = k;
        [...cabPick.children].forEach(b => { const on = b === e.currentTarget; b.classList.toggle("on", on); b.setAttribute("aria-checked", String(on)); }); } }, h("b", {}, l), h("small", {}, d))));
    fields.push(h("div", { class: "field" }, h("span", {}, "Основной кабинет. Второй можно включить позже в настройках аккаунта"), cabPick, cabIn));
    btnText = "Зарегистрироваться"; endpoint = "/api/register";
  } else {
    title = "Вход"; sub = "Рады видеть снова.";
    fields = [inp("login", "Логин", "text", { autocomplete: "username" }), inp("password", "Пароль", "password", { autocomplete: "current-password" })];
    btnText = "Войти"; endpoint = "/api/login";
  }
  const btn = h("button", { class: "btn amber block", type: "submit" }, btnText);
  const form = h("form", { onsubmit: async e => {
    e.preventDefault(); err.textContent = ""; btn.disabled = true;
    const body = {}; for (const k in f) body[k] = f[k].value;
    try { await api(endpoint, { method: "POST", body }); boot(); } catch (x) { err.textContent = x.message; btn.disabled = false; }
  } }, ...fields, err, btn);
  const sw = mode === "login" ? (st.registration_open ? h("p", { class: "switch" }, "Нет аккаунта? ", h("button", { class: "link", type: "button", onclick: () => fillAuth(card, st, "register") }, "Зарегистрироваться")) : h("p", { class: "switch" }, "Регистрация сейчас закрыта."))
    : mode === "register" ? h("p", { class: "switch" }, "Уже есть аккаунт? ", h("button", { class: "link", type: "button", onclick: () => fillAuth(card, st, "login") }, "Войти")) : null;
  card.replaceChildren(...[h("h2", {}, title), h("p", { class: "sub" }, sub), form, sw].filter(Boolean),
    h("p", { class: "fine" }, "Платформа работает с открытыми данными и обезличенными подходами. Не загружайте коммерческую тайну. Пароль восстанавливает администратор."));
  setTimeout(() => form.querySelector("input")?.focus(), 50);
}
/* Подложка «морская карта»: суша Natural Earth + сетка координат, без внешних тайлов */
let LAND = null;
async function chartBase(map) {
  map.getContainer().classList.add("chart");
  map.attributionControl.setPrefix(false);
  map.attributionControl.addAttribution("Суша: Natural Earth");
  const r = L.canvas({ padding: .5 });
  const grat = [];
  for (let lat = -60; lat <= 80; lat += 20) grat.push(L.polyline([[lat, -540], [lat, 540]], { renderer: r, color: "#173350", weight: 1, dashArray: "2 6", interactive: false }));
  for (let lon = -540; lon <= 540; lon += 30) grat.push(L.polyline([[-85, lon], [85, lon]], { renderer: r, color: "#173350", weight: 1, dashArray: "2 6", interactive: false }));
  L.layerGroup(grat).addTo(map);
  try {
    if (!LAND) LAND = await (await fetch("/static/geo/land.json")).json();
    [-360, 0, 360].forEach(dx => L.geoJSON(LAND, { renderer: r, interactive: false,
      coordsToLatLng: c => L.latLng(c[1], c[0] + dx),
      style: { color: "#2B4F73", weight: .7, fillColor: "#183450", fillOpacity: 1 } }).addTo(map));
  } catch (_) {}
}
/* Границы стран и подписи: страны, океаны, моря, проливы — появляются по мере приближения */
let BORDERS = null, LABELS = null;
async function mapOverlays(map) {
  try {
    if (!BORDERS) [BORDERS, LABELS] = await Promise.all([fetch("/static/geo/borders.json").then(r => r.json()), fetch("/static/geo/labels.json").then(r => r.json())]);
  } catch (_) { return; }
  const r = L.canvas({ padding: .5 });
  [-360, 0, 360].forEach(dx => L.geoJSON(BORDERS, { renderer: r, interactive: false, coordsToLatLng: c => L.latLng(c[1], c[0] + dx),
    style: { color: "#3A6187", weight: .7, opacity: .8 } }).addTo(map));
  const pane = map.createPane("labels"); pane.style.zIndex = 450; pane.style.pointerEvents = "none";
  const group = L.layerGroup().addTo(map);
  const mk = l => L.marker([l.lat, l.lon], { pane: "labels", interactive: false, keyboard: false,
    icon: L.divIcon({ className: "mlabel k" + l.k, html: `<span>${escH(l.n)}</span>`, iconSize: null }) });
  const all = LABELS.map(l => [l, mk(l)]);
  const paint = () => { const z = map.getZoom(); group.clearLayers(); all.forEach(([l, m]) => { if (l.z <= z && (l.k !== "o" || z <= 5)) group.addLayer(m); }); };
  map.on("zoomend", paint); paint();
}
/* Серверы тайлов OpenStreetMap и OpenRailwayMap держат волонтёры и требуют заголовок Referer (политика использования тайлов).
   Сайт в целом отдаёт Referrer-Policy: same-origin, поэтому тайлам отдельно разрешаем передать только адрес сайта, без пути. */
const TILE_REFERRER = "strict-origin-when-cross-origin";
function osmDetail() {
  return L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 14, className: "osm-dark", referrerPolicy: TILE_REFERRER,
    attribution: '© <a href="https://www.openstreetmap.org/copyright">участники OpenStreetMap</a>' });
}
/* Декоративная карта с курсовыми линиями (лендинг, главная) */
let bgMaps = [];
function dropBgMaps() { bgMaps.forEach(m => m.remove()); bgMaps = []; }
async function routesMap(el, center, zoom, animate = true) {
  if (!window.L) { await new Promise(r => setTimeout(r, 150)); if (!window.L) return; }
  if (!el.isConnected) return;
  const m = L.map(el, { zoomControl: false, attributionControl: true, dragging: false, scrollWheelZoom: false, doubleClickZoom: false,
    boxZoom: false, keyboard: false, touchZoom: false, zoomSnap: 0.1 }).setView(center, zoom);
  bgMaps.push(m);
  await chartBase(m);
  if (!bgMaps.includes(m)) return m;   // карту уже убрали, пока грузилась подложка
  if (isRail()) {
    ormLayer().addTo(m);
    try { const d = await railNodes(); if (bgMaps.includes(m)) d.nodes.forEach(n => L.circleMarker([n.lat, n.lon], { radius: 3, color: "#E9A23B", fillOpacity: 1, interactive: false }).addTo(m)); } catch (_) {}
    return m;
  }
  try {
    const routes = await (await fetch("/static/geo/hero_routes.json")).json();
    const still = !animate || matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (!bgMaps.includes(m)) return m;
    routes.forEach((pts, i) => {
      const line = L.polyline([], { color: "#E9A23B", weight: 2, opacity: .9, interactive: false }).addTo(m);
      L.circleMarker(pts[0], { radius: 3, color: "#E9A23B", fillOpacity: 1, interactive: false }).addTo(m);
      const end = () => bgMaps.includes(m) && L.circleMarker(pts[pts.length - 1], { radius: 3, color: "#E9A23B", fillOpacity: 1, interactive: false }).addTo(m);
      if (still) { line.setLatLngs(pts); end(); return; }
      let k = 0; const step = () => { if (!bgMaps.includes(m)) return; k += 2; line.setLatLngs(pts.slice(0, k)); if (k < pts.length) requestAnimationFrame(step); else end(); };
      setTimeout(step, 300 + i * 600);
    });
  } catch (_) {}
  return m;
}
function drawHeroMap() { dropBgMaps(); const el = document.getElementById("heromap"); if (el) routesMap(el, [28, 30], window.innerWidth > 900 ? 2.7 : 1.6); }

/* ---------- каркас ---------- */
const NAV = [["home", "Главная"], ["chat", "Ассистент"], ["tools", "Проекты"], ["map", "Карта"], ["scen", "Сценарии"], ["regs", "Регламенты"], ["news", "Новости"], ["knowledge", "Знания"]];
let $main, $nav, $meter;
function renderShell() {
  dropBgMaps();
  $meter = h("div", { class: "meter", title: "Месячный лимит на запросы к ИИ" });
  const menu = h("div", { class: "menu", hidden: true });
  const close = () => { menu.hidden = true; document.removeEventListener("click", outside); };
  const outside = e => { if (!menu.parentNode.contains(e.target)) close(); };
  const mi = (label, fn) => h("button", { onclick: () => { close(); fn(); } }, label);
  menu.append(mi("Аккаунт", () => go("#/account")), ...(S.user.role === "admin" ? [mi("Админка", () => go("#/admin"))] : []), h("hr"),
    mi("Выйти", async () => { await api("/api/logout", { method: "POST" }); S.user = null; S.tool = null; boot(); }));
  const userBtn = h("button", { "aria-haspopup": "true", onclick: e => { e.stopPropagation(); menu.hidden = !menu.hidden; if (!menu.hidden) document.addEventListener("click", outside); } },
    h("span", { class: "ava" }, (S.user.login || "?")[0]), h("span", {}, S.user.login));
  $nav = h("nav", { class: "topnav", "aria-label": "Разделы" }, ...NAV.map(([id, label]) => h("button", { "data-id": id, onclick: () => go("#/" + id) }, label)));
  $main = h("main", { class: "main" });
  $app.replaceChildren(h("div", { class: "app" }, h("header", { class: "topbar" }, brand(() => go("#/home")), cabSwitch(), $nav, h("span", { class: "grow" }), $meter,
    h("div", { class: "usermenu" }, userBtn, menu)), $main));
  paintMeter();
}
function paintMeter() {
  if (!$meter || !S.me) return;
  const b = S.me.budget, p = Math.min(100, b.limit ? b.spent / b.limit * 100 : 100);
  $meter.replaceChildren(`Лимит ИИ: ${usd(b.spent)} из ${usd(b.limit)}`, h("div", { class: "bar" }, h("i", { style: `width:${p}%` })));
}
function go(hash) { if (location.hash === hash) route(); else location.hash = hash; }
window.addEventListener("hashchange", () => S.user && route());
function route() {
  const [path, query] = location.hash.replace(/^#\/?/, "").split("?");
  const parts = path.split("/"), v = parts[0] || "home";
  $nav.querySelectorAll("button").forEach(b => b.classList.toggle("on", b.dataset.id === v));
  const qs = new URLSearchParams(query || "");
  if (qs.get("t")) { const t = qs.get("t"); S.tool = { kind: t[0], id: t.slice(1) }; S.toolMax = false; }
  if (BD.off) { BD.off(); BD.off = null; }
  if (v !== "map" && worldMap) { worldMap.remove(); worldMap = null; clearInterval(aisTimer); }
  dropBgMaps(); $wb = null; $list = null;
  if (v === "home") return viewHome();
  if (v === "chat") return viewAssistant(parts[1] ? +parts[1] : null);
  if (v === "tools") return viewTools(parts[1]);
  if (v === "map") return viewMap();
  if (v === "news") return viewNews();
  if (v === "scen") return parts[1] ? viewBoard(+parts[1]) : viewScenList();
  if (v === "regs") return viewRegs(parts[1] ? decodeURIComponent(parts[1]) : null);
  if (v === "knowledge") return viewKnowledge(parts[1] || "kb", parts[2] ? +parts[2] : null);
  if (v === "account") return viewAccount();
  if (v === "admin" && S.user.role === "admin") return viewAdmin();
  go("#/home");
}
function pageWrap(...kids) { const w = h("div", { class: "wrap" }, ...kids); $main.replaceChildren(h("div", { class: "page" }, w)); return w; }

/* ---------- главная после входа ---------- */
const IDEAS = [
  ["Флотометр под план вывоза", "Хочу программу, которая считает, сколько судов и судосуток нужно под план вывоза с перевалкой через хаб. Задай вопросы, что нужно учесть"],
  ["Рейс в судосутках", "Разложи рейс газовоза на судосутки: гружёное плечо 6 500 миль, балласт обратно, 17 уз, стоянки по 1,5 сут. Каких данных не хватает?"],
  ["Санкции на маршруте", "Какие действующие санкционные ограничения и возможности касаются перевалки СПГ в европейском порту? Дай источники с датами"],
  ["Записка с графиком", "Подготовь записку для руководства в Word с графиком: сравнение двух схем перевалки в судосутках. Сначала спроси исходные данные"],
];
function askToChat(text) { S.prefill = text; S.autoSend = true; S.tool = null; go("#/chat"); }
async function viewHome() {
  const ta = h("textarea", { rows: 1, placeholder: ct("homePh", "Например: сколько судов нужно под 15 млн т в год с перевалкой в Мурманске?"), "aria-label": "Задача для Лоцмана",
    oninput: autoGrow, onkeydown: e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); go1(); } } });
  const go1 = () => { const t = ta.value.trim(); if (t) askToChat(t); else ta.focus(); };
  const mapbg = h("div", { class: "mapbg", "aria-hidden": "true" });
  const hour = new Date().getHours();
  const hello = hour < 5 ? "Доброй ночи" : hour < 12 ? "Доброе утро" : hour < 18 ? "Добрый день" : "Добрый вечер";
  const projects = h("div", { class: "gallery" }), chats = h("div", { class: "lines" }), news = h("div", { class: "lines" });
  const mapcard = h("button", { class: "mapcard", onclick: () => go("#/map") }, h("div", { class: "m" }),
    h("div", { class: "cap" }, h("b", {}, "Карта"), h("span", {}, ct("mapCap", "Терминалы СПГ, узкие места, маршруты и суда AIS"))));
  const page = h("div", { class: "page" },
    h("section", { class: "hero" }, mapbg, h("div", { class: "shade" }),
      h("div", { class: "inner" },
        h("h1", {}, `${hello}, ${S.user.login}. Какую задачу решаем?`),
        h("p", { class: "sub" }, ct("homeSub", "Опишите её словами — Лоцман уточнит данные, посчитает в судосутках и, если нужно, соберёт программу.")),
        h("div", { class: "ask" }, ta, h("button", { class: "send", "aria-label": "Отправить", onclick: go1 }, icon("send"))),
        h("div", { class: "ideas" }, ...ct("ideas", IDEAS).map(([t, q]) => h("button", { onclick: () => { ta.value = q; autoGrow.call(ta); ta.focus(); } }, t))))),
    h("div", { class: "wrap" }, h("div", { class: "homegrid" },
      h("div", {}, h("div", { class: "section-title" }, "Мои проекты", h("button", { class: "more", onclick: () => go("#/tools") }, "Все проекты")), projects),
      h("div", {}, h("div", { class: "section-title" }, "Последние диалоги", h("button", { class: "more", onclick: () => go("#/chat") }, "Новый диалог")), chats,
        h("div", { class: "section-title" }, "Новости", h("button", { class: "more", onclick: () => go("#/news") }, "Вся лента")), news, mapcard))));
  $main.replaceChildren(page);
  if (!S.me.ai_ready) page.querySelector(".hero .sub").textContent = S.user.role === "admin" ? "ИИ ещё не подключён: укажите ключ OpenAI в админке (меню справа вверху)." : "ИИ ещё не подключён — администратор скоро всё настроит.";
  routesMap(mapbg, [35, 40], window.innerWidth > 900 ? 2.6 : 1.5, false);
  routesMap(mapcard.firstChild, [30, 40], 0.9, false);
  const openIn = (kind, id) => () => go(`#/tools/${kind}${id}`);
  api("/api/programs").then(d => {
    const mine = d.mine.slice(0, 3).map(p => h("button", { class: "pcard", onclick: openIn("u", p.id) }, h("b", {}, p.title),
      h("small", {}, (p.description || "").slice(0, 110)), h("small", { class: "when" }, "Изменён " + fmtDate(p.updated_at))));
    const base = d.builtin.slice(0, Math.max(0, 3 - mine.length)).map(b => h("button", { class: "pcard", onclick: openIn("b", b.slug) }, h("b", {}, b.title), h("small", {}, b.description || ""), h("small", { class: "when" }, "Базовая программа")));
    projects.replaceChildren(...mine, ...base, h("button", { class: "pcard new", onclick: () => askToChatPrefill("Нужна программа: ") }, h("b", {}, "Новый проект"), h("small", {}, "Опишите задачу в чате — Лоцман задаст вопросы и соберёт программу.")));
  }).catch(() => {});
  api("/api/conversations").then(rows => chats.replaceChildren(...(rows.length ? rows.slice(0, 5).map(c => h("a", { href: "#/chat/" + c.id }, c.title, h("small", {}, fmtWhen(c.updated_at))))
    : [h("p", { class: "note" }, "Диалогов пока нет.")]))).catch(() => {});
  api("/api/news?topic=&source=&q=").then(d => news.replaceChildren(...(d.items.length ? d.items.slice(0, 4).map(n => h("a", { href: n.link, target: "_blank", rel: "noopener noreferrer" }, n.title, h("small", {}, n.source + ", " + fmtWhen(n.published))))
    : [h("p", { class: "note" }, "Лента собирается.")]))).catch(() => {});
  ta.focus();
}
function askToChatPrefill(text) { S.prefill = text; S.autoSend = false; S.tool = null; go("#/chat"); }

/* ---------- ассистент: список | чат | инструмент ---------- */
let $wb, $list, $msgs, $input, $attsBox, $send, $toolpane, $openNote;
const BUILTIN_NAMES = { wagons: "ВагоноМетр — потребность в парке", delay: "Пени за просрочку доставки", voyage: "Калькулятор рейса и судосуток", fleet: "Потребность во флоте", scenarios: "Сценарный анализ — «золотое сечение»", ice: "Симулятор ледовой проводки" };
const STARTERS = [
  ["Собрать «флотометр»", "Хочу программу, которая считает, сколько судов и судосуток нужно под план вывоза с перевалкой через хаб. Задай вопросы, что нужно учесть"],
  ["Проверить маршрут на санкции", "Какие действующие санкционные ограничения и возможности касаются перевалки СПГ в европейском порту? Дай источники с датами"],
  ["Посчитать рейс в судосутках", "Разложи рейс газовоза на судосутки: гружёное плечо 6 500 миль, балласт обратно, 17 уз, стоянки по 1,5 сут. Каких данных не хватает?"],
  ["Записка с графиками", "Подготовь записку для руководства в Word с графиком: сравнение двух схем перевалки в судосутках. Сначала спроси исходные данные"],
];
async function viewAssistant(convId) {
  S.convId = convId;
  $list = h("div", { class: "list" });
  const tabs = h("div", { class: "utabs", role: "tablist" },
    h("button", { class: S.drawerTab === "chats" ? "on" : "", onclick: () => { S.drawerTab = "chats"; paintTabs(); loadDrawer(); } }, "Диалоги"),
    h("button", { class: S.drawerTab === "tools" ? "on" : "", onclick: () => { S.drawerTab = "tools"; paintTabs(); loadDrawer(); } }, "Проекты"));
  function paintTabs() { tabs.children[0].className = S.drawerTab === "chats" ? "on" : ""; tabs.children[1].className = S.drawerTab === "tools" ? "on" : ""; }
  const drawer = h("aside", { class: "drawer" }, h("div", { class: "top" },
    h("button", { class: "btn ghost block", onclick: () => { S.tool = null; go("#/chat"); } }, "Новый диалог"), tabs), $list);

  $msgs = h("div", { class: "msgs" });
  $attsBox = h("div", { class: "atts" });
  $openNote = h("div", { class: "opentool", style: "display:none" });
  $input = h("textarea", { placeholder: "Опишите задачу или попросите программу. Enter — отправить, Shift+Enter — новая строка", "aria-label": "Сообщение",
    oninput: autoGrow, onkeydown: e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } } });
  $send = h("button", { class: "send", onclick: send, title: "Отправить", "aria-label": "Отправить" }, icon("send"));
  const fileInp = h("input", { type: "file", multiple: true, style: "display:none",
    accept: ".pdf,.png,.jpg,.jpeg,.webp,.gif,.xlsx,.xls,.csv,.txt,.md,.docx,.json,.dxf,.svg", onchange: e => uploadFiles(e.target.files) });
  const models = S.me.models || {};
  const modelSel = h("select", { title: "Модель", "aria-label": "Модель", onchange: e => S.model = e.target.value },
    ...Object.entries(models).map(([k, label]) => h("option", { value: k, selected: S.model === k }, label.split(" — ")[0])));
  const effSel = h("select", { title: "Глубина рассуждения", "aria-label": "Глубина рассуждения", onchange: e => S.effort = e.target.value },
    ...[["low", "Быстро"], ["medium", "Обдуманно"], ["high", "Глубоко"]].map(([v, l]) => h("option", { value: v, selected: S.effort === v }, l)));
  const tog = (key, ic, label) => { const b = h("button", { class: "iconbtn", type: "button", title: label, "aria-label": label, "aria-pressed": String(!!S.tools[key]),
    onclick: () => { S.tools[key] = !S.tools[key]; b.setAttribute("aria-pressed", String(S.tools[key])); } }, icon(ic)); return b; };
  const thread = h("section", { class: "thread" }, $msgs, h("div", { class: "composer" }, $openNote, h("div", { class: "box" }, $attsBox, $input,
    h("div", { class: "ctl" }, h("button", { class: "iconbtn", type: "button", onclick: () => fileInp.click(), title: "Приложить файл: Excel, PDF, чертёж, фото", "aria-label": "Приложить файл" }, icon("clip")), fileInp,
      tog("web", "globe", "Искать в интернете"), tog("kb", "book", "Опираться на базу методик"), tog("img", "image", "Разрешить картинки"),
      h("span", { class: "sep" }), modelSel, effSel, $send))));
  $toolpane = h("section", { class: "toolpane" });
  $wb = h("div", { class: "workbench" }, drawer, thread, $toolpane);
  $main.replaceChildren($wb);
  loadDrawer();
  paintTool();
  let auto = false;
  if (S.prefill) { $input.value = S.prefill; auto = S.autoSend && !convId; S.prefill = ""; S.autoSend = false; setTimeout(() => autoGrow.call($input), 0); }

  if (!S.me.ai_ready) $msgs.append(h("div", { class: "sheet", style: "max-width:780px;margin:0 auto 16px" },
    "ИИ ещё не подключён. ", S.user.role === "admin" ? h("a", { href: "#/admin" }, "Укажите ключ OpenAI в админке.") : "Администратор скоро всё настроит."));
  if (convId) {
    try {
      const c = await api("/api/conversations/" + convId);
      for (const m of c.messages) $msgs.append(renderMsg(m.role, m.content, m.meta));
      scrollDown();
    } catch (e) { toast(e.message, true); go("#/chat"); }
  } else {
    $msgs.append(h("div", { class: "empty" }, h("h3", {}, "Опишите техническую задачу"),
      h("p", {}, ct("emptyP", "Лоцман задаст вопросы, подсветит нюансы и посчитает в судосутках — или соберёт под задачу программу. Программы сохраняются в «Проектах»: их можно дорабатывать словами, запускать, выгружать и публиковать для других. Цифры без источника Лоцман не придумывает и попросит данные.")),
      h("div", { class: "starters" }, ...ct("starters", STARTERS).map(([t, s]) => h("button", { onclick: () => { $input.value = s; autoGrow.call($input); $input.focus(); } }, h("b", {}, t), s)))));
  }
  $input.focus();
  if (auto && S.me.ai_ready) send();
}
function autoGrow() { this.style.height = "auto"; this.style.height = Math.min(240, this.scrollHeight) + "px"; }
function scrollDown() { $msgs.scrollTop = $msgs.scrollHeight; }
async function loadDrawer() {
  if (!$list) return;
  if (S.drawerTab === "chats") {
    let rows = []; try { rows = await api("/api/conversations"); } catch (_) {}
    $list.replaceChildren(...(rows.length ? rows.map(c => h("div", { class: "item" + (c.id === S.convId ? " on" : ""), onclick: () => go("#/chat/" + c.id) },
      h("span", { class: "t" }, c.title), h("button", { class: "x", title: "Удалить", "aria-label": "Удалить диалог", onclick: async e => {
        e.stopPropagation(); if (!confirmDel()) return; await api("/api/conversations/" + c.id, { method: "DELETE" }); if (c.id === S.convId) go("#/chat"); else loadDrawer(); } }, "✕")))
      : [h("p", { class: "note", style: "padding:8px 10px" }, "Диалогов пока нет.")]));
  } else {
    let d = { builtin: [], mine: [] }; try { d = await api("/api/programs"); } catch (_) {}
    const cur = S.tool ? S.tool.kind + S.tool.id : "";
    const it = (kind, id, title, sub) => h("div", { class: "item" + (cur === kind + id ? " on" : ""), onclick: () => openTool(kind, String(id)) },
      h("span", { class: "t" }, title, sub ? h("small", {}, sub) : null));
    $list.replaceChildren(h("div", { class: "group" }, "Созданные вами"),
      ...(d.mine.length ? d.mine.map(p => it("u", p.id, p.title, fmtDate(p.updated_at))) : [h("p", { class: "note", style: "padding:2px 10px" }, "Пока пусто. Опишите задачу в чате — Лоцман соберёт программу.")]),
      ...(d.shared.length ? [h("div", { class: "group" }, "Библиотека сообщества"), ...d.shared.slice(0, 30).map(p => it("u", p.id, p.title, p.author))] : []),
      h("div", { class: "group" }, "Базовые"), ...d.builtin.map(b => it("b", b.slug, b.title)));
  }
}
function openTool(kind, id) { S.tool = { kind, id }; S.toolMax = false; S.drawerTab = "tools"; paintTool(); loadDrawer(); }
async function paintTool() {
  if (!$wb) return;
  if (!S.tool) { $wb.className = "workbench"; $toolpane.replaceChildren(); $openNote.style.display = "none"; return; }
  $wb.className = "workbench with-tool" + (S.toolMax ? " tool-max" : "");
  const t = S.tool;
  let title = BUILTIN_NAMES[t.id] || "Проект", own = false, p = null;
  if (t.kind === "u") {
    try { p = await api("/api/programs/" + t.id); title = p.title; own = p.own; } catch (e) { toast(e.message, true); S.tool = null; return paintTool(); }
  }
  t.title = title; t.own = own;
  const src = cq(t.kind === "b" ? "/run/builtin/" + t.id : "/run/program/" + t.id + "?v=" + Date.now());
  const btns = [];
  if (p && own) btns.push(h("button", { class: "iconbtn", title: "Название и публикация", "aria-label": "Свойства", onclick: () => editMeta(p) }, icon("edit")));
  if (p) btns.push(h("button", { class: "iconbtn", title: "Выгрузить", "aria-label": "Выгрузить", onclick: () => exportProject(p) }, icon("dl")));
  btns.push(h("a", { class: "iconbtn", title: "Запустить в отдельной вкладке", "aria-label": "Запустить отдельно", href: src, target: "_blank", rel: "noopener" }, icon("ext")));
  if (p && !own) btns.push(h("button", { class: "btn ghost small", onclick: async () => { const r = await api(`/api/programs/${p.id}/copy`, { method: "POST" }); openTool("u", String(r.id)); } }, "Скопировать себе"));
  btns.push(h("button", { class: "iconbtn", title: S.toolMax ? "Вернуть чат" : "На весь экран", "aria-label": "Размер", onclick: () => { S.toolMax = !S.toolMax; paintTool(); } }, icon(S.toolMax ? "min" : "max")));
  btns.push(h("button", { class: "iconbtn", title: "Закрыть", "aria-label": "Закрыть инструмент", onclick: () => { S.tool = null; paintTool(); loadDrawer(); } }, icon("close")));
  $toolpane.replaceChildren(h("div", { class: "head" }, h("h3", {}, title), ...btns),
    h("iframe", { src, sandbox: "allow-scripts allow-downloads allow-modals", title }));
  if (own) { $openNote.style.display = ""; $openNote.textContent = `Открыт проект «${title}». Напишите, что изменить, — Лоцман доработает его.`; }
  else $openNote.style.display = "none";
}
function download(name, data, type) { const a = h("a", { href: URL.createObjectURL(new Blob([data], { type })), download: name }); a.click(); }
function safeName(t) { return (t || "project").replace(/[^\p{L}\p{N} ._-]+/gu, "").trim().slice(0, 80) || "project"; }
function exportProject(p) {
  const base = safeName(p.title);
  const spec = `# ${p.title}\n\nАвтор: ${p.author || ""}\nОбновлён: ${new Date((p.updated_at || 0) * 1000).toLocaleString("ru-RU")}\n\n## Задача и спецификация\n\n${p.description || "—"}\n\n---\nСоздано на платформе «Лоцман» (lotsmanai.com).\n`;
  modal("Выгрузить проект", h("div", {}, h("p", { class: "note", style: "margin-top:0" }, "Программа — один HTML-файл: открывается в любом браузере без интернета (кроме библиотек, которые она подгружает). Спецификация — описание задачи и формул, по которому Лоцман собирал программу.")),
    close => [h("button", { class: "btn ghost", onclick: () => { download(base + " - спецификация.md", spec, "text/markdown"); } }, "Спецификация (.md)"),
      h("button", { class: "btn ghost", onclick: () => { download(base + ".json", JSON.stringify({ title: p.title, spec: p.description, html: p.html, exported: new Date().toISOString(), source: "lotsmanai.com" }, null, 2), "application/json"); } }, "Пакет (.json)"),
      h("button", { class: "btn", onclick: () => { download(base + ".html", p.html, "text/html"); close(); } }, "Программа (.html)")]);
}
function editMeta(p) {
  const t = h("input", { class: "inp", value: p.title }), d = h("textarea", { class: "inp", rows: 3 }, p.description || ""), sh = h("input", { type: "checkbox", checked: !!p.shared });
  modal("Свойства проекта", h("div", {}, h("label", { class: "field" }, h("span", {}, "Название"), t), h("label", { class: "field" }, h("span", {}, "Описание"), d),
    h("label", { class: "row" }, sh, "Опубликовать в библиотеке сообщества: другие смогут запускать и копировать, а Лоцман — предлагать как основу (без конфиденциальных данных)")),
    close => [h("button", { class: "btn danger", onclick: async () => { if (!confirmDel()) return; await api("/api/programs/" + p.id, { method: "DELETE" }); close(); S.tool = null; paintTool(); loadDrawer(); if (location.hash.startsWith("#/tools")) go("#/tools"); } }, "Удалить"),
      h("span", { style: "flex:1" }), h("button", { class: "btn ghost", onclick: close }, "Отмена"),
      h("button", { class: "btn", onclick: async () => { await api("/api/programs/" + p.id, { method: "PUT", body: { title: t.value, description: d.value, shared: sh.checked } }); close(); paintTool(); loadDrawer(); if (location.hash.startsWith("#/tools/")) route(); } }, "Сохранить")]);
}
async function uploadFiles(files) {
  for (const f of files) {
    const pill = h("span", { class: "att" }, "Загружаю " + f.name); $attsBox.append(pill);
    const fd = new FormData(); fd.append("file", f);
    try {
      const r = await api("/api/upload", { method: "POST", body: fd });
      S.atts.push(r);
      pill.replaceChildren(r.filename + " ", h("button", { class: "link", "aria-label": "Убрать файл", onclick: () => { S.atts = S.atts.filter(a => a.id !== r.id); pill.remove(); } }, "✕"));
    } catch (e) { pill.remove(); toast(f.name + ": " + e.message, true); }
  }
}
function renderMsg(role, content, meta = {}) {
  if (role === "user") return h("div", { class: "msg user" }, h("div", { class: "bubble" }, content.replace(/\n\n\[Открыт (?:инструмент|проект) #\d+ «.*»\]$/, ""),
    meta.files && meta.files.length ? h("div", { style: "font-size:13px;opacity:.8;margin-top:4px" }, "Файлы: " + meta.files.join(", ")) : null));
  const wrap = h("div", { class: "msg assistant" }, h("div", { class: "bubble", html: md(content) }));
  decorate(wrap, meta);
  return wrap;
}
function toolCard(t) {
  return h("div", { class: "toolcard" }, h("div", { class: "tt" }, h("b", {}, t.title), h("small", {}, t.forked ? "Скопирован в ваши проекты" : t.created ? "Новый проект сохранён в «Проектах»" : "Проект обновлён")),
    h("button", { class: "btn amber small", onclick: () => openTool("u", String(t.id)) }, "Открыть"));
}
function imageBlock(name) {
  const url = cq("/api/img/" + encodeURIComponent(name));
  return h("figure", { class: "genimg" }, h("img", { src: url, alt: "Сгенерированное изображение", loading: "lazy" }),
    h("figcaption", {}, h("a", { href: url, download: name }, "Скачать PNG")));
}
function lfileBlock(f) {
  const url = cq("/api/file/" + encodeURIComponent(f.name));
  if (/\.(png|jpe?g|webp|gif|svg)$/i.test(f.filename || "")) return h("figure", { class: "genimg" }, h("img", { src: url, alt: f.filename, loading: "lazy" }),
    h("figcaption", {}, h("a", { href: url, download: f.filename }, "Скачать " + f.filename)));
  return h("a", { class: "btn ghost small", href: url, download: f.filename }, icon("dl"), f.filename);
}
function lfilesBlock(list) {
  const imgs = list.filter(f => /\.(png|jpe?g|webp|gif|svg)$/i.test(f.filename || "")), other = list.filter(f => !imgs.includes(f));
  return [...imgs.map(lfileBlock), other.length ? h("div", { class: "files lf" }, ...other.map(lfileBlock)) : null].filter(Boolean);
}
function decorate(wrap, meta) {
  wrap.querySelectorAll(".sources,.files,.meta,.toolcard,.err,.genimg").forEach(n => n.remove());
  const bubble = wrap.querySelector(".bubble");
  (meta.images || []).forEach(im => bubble.append(imageBlock(im.name)));
  bubble.append(...lfilesBlock(meta.lfiles || []));
  (meta.tools || []).forEach(t => bubble.append(toolCard(t)));
  if (meta.files && meta.files.length) bubble.append(h("div", { class: "files" }, ...meta.files.map(f =>
    h("a", { class: "btn ghost small", href: cq(`/api/cfile/${encodeURIComponent(f.container_id)}/${encodeURIComponent(f.file_id)}`) }, "Скачать " + (f.filename || "файл")))));
  if (meta.sources && meta.sources.length) bubble.append(h("div", { class: "sources" }, "Источники: ",
    ...meta.sources.map(s => h("a", { href: s.url, target: "_blank", rel: "noopener noreferrer", title: s.url }, s.title))));
  if (meta.error) bubble.append(h("div", { class: "err" }, meta.error));
  if (meta.cost != null) wrap.append(h("div", { class: "meta" }, (meta.model === "astra" ? "GPT-6.2 Astra" : "GPT-6.2 Sol") + ", " + usd(meta.cost)));
}
async function send() {
  const text = $input.value.trim();
  if (!text || S.busy) return;
  S.busy = true; $send.disabled = true;
  $msgs.querySelector(".empty")?.remove();
  $msgs.append(renderMsg("user", text, { files: S.atts.map(a => a.filename) }));
  $input.value = ""; autoGrow.call($input);
  const atts = S.atts.map(a => a.id); S.atts = []; $attsBox.replaceChildren();
  const think = h("div"), thinkBox = h("details", { class: "think", style: "display:none" }, h("summary", {}, "Ход рассуждения"), think);
  const bubble = h("div", { class: "bubble" }), status = h("div", { class: "status" }, h("span", { class: "dot" }), h("span", {}, "Думаю…"));
  const wrap = h("div", { class: "msg assistant" }, thinkBox, bubble, status);
  $msgs.append(wrap); scrollDown();
  let acc = "", raf = 0; const made = [], imgs = [], lf = [];
  const paint = () => { raf = 0; const near = $msgs.scrollHeight - $msgs.scrollTop - $msgs.clientHeight < 140; bubble.innerHTML = md(acc); imgs.forEach(n => bubble.append(imageBlock(n))); bubble.append(...lfilesBlock(lf)); made.forEach(t => bubble.append(toolCard(t))); if (near) scrollDown(); };
  const openId = S.tool && S.tool.kind === "u" && S.tool.own ? +S.tool.id : null;
  try {
    await sse("/api/chat", { conv_id: S.convId, text, model: S.model, effort: S.effort, tools: S.tools, attachments: atts, open_tool_id: openId }, ev => {
      if (ev.t === "conv" && !S.convId) { S.convId = ev.id; history.replaceState(null, "", "#/chat/" + ev.id); }
      else if (ev.t === "delta") { acc += ev.v; status.lastChild.textContent = "Пишу…"; if (!raf) raf = requestAnimationFrame(paint); }
      else if (ev.t === "think") { thinkBox.style.display = ""; think.textContent += ev.v; }
      else if (ev.t === "status") { status.lastChild.textContent = ev.v; }
      else if (ev.t === "image") { imgs.push(ev.name); paint(); }
      else if (ev.t === "lfile") { lf.push(ev); paint(); }
      else if (ev.t === "tool") { made.push(ev); paint(); S.drawerTab = "tools"; openTool("u", String(ev.id)); }
      else if (ev.t === "done") { status.remove(); paint(); decorate(wrap, ev); if (ev.budget) { S.me.budget = ev.budget; paintMeter(); } }
      else if (ev.t === "error") { status.remove(); paint(); bubble.append(h("div", { class: "err" }, ev.v)); }
    });
  } catch (e) { status.remove(); bubble.append(h("div", { class: "err" }, e.message)); }
  if (status.isConnected) status.remove();
  S.busy = false; $send.disabled = false; loadDrawer();
}

/* ---------- песочница: проекты как живые приборы ---------- */
const SBX = { tab: "all", q: "" };
function sbxPreview(src, title) {
  const box = h("div", { class: "sbx-shot" });
  const fr = h("iframe", { src, title: "Предпросмотр: " + title, loading: "lazy", tabindex: "-1", "aria-hidden": "true", sandbox: "allow-scripts" });
  box.append(fr, h("div", { class: "sbx-glass" }));
  const fit = () => { const w = box.clientWidth || 360; fr.style.transform = `scale(${w / 1280})`; };
  requestAnimationFrame(fit); new ResizeObserver(fit).observe(box);
  return box;
}
async function viewTools(ref) {
  if (ref) return viewProject(ref);
  const listBox = h("div", { class: "sbx-grid" });
  const ta = h("textarea", { rows: 1, placeholder: "Например: прибор, который по осадке и скорости показывает, успевает ли судно к окну погрузки", "aria-label": "Опишите программу",
    oninput: autoGrow, onkeydown: e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); build(); } } });
  const build = () => { const t = ta.value.trim(); if (!t) return ta.focus(); askToChat("Нужна программа: " + t); };
  const search = h("input", { class: "sbx-search", type: "search", placeholder: "Найти прибор", value: SBX.q, "aria-label": "Поиск по проектам",
    oninput: e => { SBX.q = e.target.value.toLowerCase(); paint(); } });
  const TABS = [["all", "Все"], ["mine", "Мои"], ["shared", "Сообщество"], ["builtin", "Базовые"]];
  const tabs = h("div", { class: "sbx-tabs", role: "tablist" }, ...TABS.map(([k, l]) => h("button", { class: SBX.tab === k ? "on" : "", "data-k": k,
    onclick: () => { SBX.tab = k; [...tabs.children].forEach(b => b.classList.toggle("on", b.dataset.k === k)); paint(); } }, l)));
  const page = h("div", { class: "page sbx" },
    h("section", { class: "sbx-head" }, h("div", { class: "sbx-inner" },
      h("h1", {}, "Песочница"),
      h("p", { class: "sbx-sub" }, "Здесь живут ваши приборы: калькуляторы, флотометры, симуляторы. Каждый работает прямо на странице — откройте, покрутите, доработайте словами."),
      h("div", { class: "sbx-compose" }, h("span", { class: "sbx-prompt" }, "Собрать прибор"), ta, h("button", { class: "send", "aria-label": "Собрать", onclick: build }, icon("send"))))),
    h("div", { class: "sbx-inner" }, h("div", { class: "sbx-bar" }, tabs, search), listBox));
  $main.replaceChildren(page);
  let d;
  try { d = await api("/api/programs"); } catch (e) { listBox.replaceChildren(h("p", { class: "err" }, e.message)); return; }
  const all = [
    ...d.mine.map(p => ({ g: "mine", ref: "u" + p.id, title: p.title, desc: p.description, src: cq(`/run/program/${p.id}?v=${Math.round(p.updated_at)}`), meta: (p.shared ? "Опубликован · " : "Мой · ") + "изменён " + fmtDate(p.updated_at) })),
    ...d.shared.map(p => ({ g: "shared", ref: "u" + p.id, title: p.title, desc: p.description, src: cq(`/run/program/${p.id}?v=${Math.round(p.updated_at)}`), meta: "Сообщество · " + p.author })),
    ...d.builtin.map(b => ({ g: "builtin", ref: "b" + b.slug, title: b.title, desc: b.description, src: cq("/run/builtin/" + b.slug), meta: "Базовый прибор" })),
  ];
  function paint() {
    const q = SBX.q.trim();
    const rows = all.filter(x => (SBX.tab === "all" || x.g === SBX.tab) && (!q || (x.title + " " + (x.desc || "")).toLowerCase().includes(q)));
    const tiles = rows.map(x => h("a", { class: "sbx-tile", href: "#/tools/" + x.ref },
      sbxPreview(x.src, x.title),
      h("div", { class: "sbx-cap" }, h("b", {}, x.title), h("p", {}, (x.desc || "").slice(0, 150)), h("small", {}, x.meta))));
    const blank = h("button", { class: "sbx-tile sbx-new", onclick: () => ta.focus() },
      h("div", { class: "sbx-shot sbx-blank" }, h("span", {}, "+")),
      h("div", { class: "sbx-cap" }, h("b", {}, "Новый прибор"), h("p", {}, "Опишите задачу в строке сверху — Лоцман задаст вопросы и соберёт программу."), h("small", {}, "Сборка в чате с ассистентом")));
    listBox.replaceChildren(...(SBX.tab === "all" || SBX.tab === "mine" ? [blank] : []), ...tiles,
      ...(rows.length ? [] : [h("p", { class: "sbx-empty" }, q ? "По этому запросу приборов нет." : SBX.tab === "mine" ? "Своих приборов пока нет — соберите первый." : "Здесь пока пусто.")]));
  }
  paint();
  ta.focus();
}

async function viewProject(ref) {
  const kind = ref[0], id = ref.slice(1);
  let p = null, title = BUILTIN_NAMES[id] || "Прибор", desc = "", src;
  if (kind === "u") {
    try { p = await api("/api/programs/" + id); } catch (e) { toast(e.message, true); return go("#/tools"); }
    title = p.title; desc = p.description || ""; src = cq(`/run/program/${id}?v=${Math.round(p.updated_at)}`);
  } else {
    src = cq("/run/builtin/" + id);
    try { const d = await api("/api/programs"); const b = d.builtin.find(x => x.slug === id); if (b) { title = b.title; desc = b.description || ""; } } catch (_) {}
  }
  const frame = h("iframe", { src, title, sandbox: "allow-scripts allow-downloads allow-modals" });
  const openChat = () => { S.tool = { kind, id: String(id) }; S.toolMax = false; S.drawerTab = "tools"; go("#/chat"); };
  const actions = [];
  if (p && p.own) {
    actions.push(h("button", { class: "btn amber block", onclick: openChat }, "Доработать словами"));
    actions.push(h("button", { class: "btn onDark block", onclick: () => editMeta(p) }, p.shared ? "Название и публикация" : "Опубликовать или переименовать"));
  } else if (p) {
    actions.push(h("button", { class: "btn amber block", onclick: async () => { const r = await api(`/api/programs/${p.id}/copy`, { method: "POST" }); toast("Копия в ваших приборах"); go("#/tools/u" + r.id); } }, "Скопировать себе и доработать"));
  } else {
    actions.push(h("button", { class: "btn amber block", onclick: () => askToChatPrefill(`Возьми базовую программу «${title}» за основу и доработай: `) }, "Сделать свою версию"));
  }
  if (p) actions.push(h("button", { class: "btn onDark block", onclick: () => exportProject(p) }, "Выгрузить"));
  actions.push(h("a", { class: "btn onDark block", href: src, target: "_blank", rel: "noopener" }, "Открыть в отдельной вкладке"));
  const bench = h("div", { class: "bench" },
    h("aside", { class: "bench-side" },
      h("a", { class: "bench-back", href: "#/tools" }, "← Песочница"),
      h("h2", {}, title),
      h("p", { class: "bench-meta" }, p ? (p.own ? (p.shared ? "Ваш · опубликован" : "Ваш · виден только вам") : "Автор: " + p.author) + " · изменён " + fmtDate(p.updated_at) : "Базовый прибор Лоцмана"),
      desc ? h("div", { class: "bench-desc" }, desc) : null,
      h("div", { class: "bench-actions" }, ...actions),
      h("p", { class: "bench-note" }, "Прибор работает в изолированной среде: без доступа к интернету и вашим данным. Расчёты — внутри страницы.")),
    h("section", { class: "bench-stage" }, h("div", { class: "bench-frame" }, frame)));
  $main.replaceChildren(bench);
}

/* ---------- карта ---------- */
let worldMap = null, aisTimer = null;
const AVOID = [["suez", "Суэц"], ["panama", "Панама"], ["babalmandab", "Баб-эль-Мандеб"], ["malacca", "Малакка"], ["ormuz", "Ормуз"], ["south_africa", "мыс Доброй Надежды"]];
const VCOL = { gas: "#E9A23B", cargo: "#7DB8EA" };
const vkind = t => t >= 80 && t <= 89 ? "gas" : "cargo";
const vkindLabel = t => t >= 80 && t <= 89 ? "Танкер или газовоз" : "Грузовое судно";
const SRC_NAME = { digitraffic: "Digitraffic (Финляндия)", barentswatch: "BarentsWatch (Норвегия)", kystverket: "Kystverket (Норвегия)", aisstream: "aisstream.io", vesselfinder: "VesselFinder (платно)" };
const SRC_REGION = { digitraffic: "Балтика", barentswatch: "Норвегия и Баренцево море", aisstream: "Весь мир" };
const mtLink = v => `https://www.marinetraffic.com/en/ais/home/centerx:${(+v.lon).toFixed(3)}/centery:${(+v.lat).toFixed(3)}/zoom:12`;
const vfLink = v => `https://www.vesselfinder.com/vessels/details/${v.imo || v.mmsi}`;
const escH = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
function ago(ts) { const m = Math.round((Date.now() / 1000 - ts) / 60); return m < 1 ? "только что" : m < 60 ? `${m} мин назад` : m < 1440 ? `${Math.floor(m / 60)} ч ${m % 60} мин назад` : fmtWhen(ts); }
function vIcon(v, sel, mine) {
  const col = mine ? "#FFD27A" : VCOL[vkind(v.shiptype)], moving = (v.sog || 0) >= 0.8 && v.cog != null && v.cog < 360;
  const ring = sel ? "stroke:#fff;stroke-width:2" : mine ? "stroke:#fff;stroke-width:1.4" : "stroke:#0A1A2A;stroke-width:1";
  const html = moving
    ? `<svg width="14" height="18" viewBox="0 0 14 18" style="transform:rotate(${v.cog}deg)"><path d="M7 1 13 17 7 13 1 17Z" style="fill:${col};${ring}"/></svg>`
    : `<svg width="10" height="10" viewBox="0 0 10 10"><circle cx="5" cy="5" r="3.6" style="fill:${col};${ring}"/></svg>`;
  return L.divIcon({ className: "vmark" + (mine ? " mine" : ""), html: html + (mine ? `<b class="vname">${escH(v.name || v.mmsi)}</b>` : ""), iconSize: moving ? [14, 18] : [10, 10], iconAnchor: moving ? [7, 9] : [5, 5] });
}
/* Ж/д слой: пути OpenRailwayMap и узлы перевалки ж/д–море (у каждого узла — открытый источник) */
const ORM_STYLES = [["standard", "Инфраструктура"], ["electrification", "Электрификация"], ["gauge", "Колея"], ["maxspeed", "Скорости"]];
function ormLayer(style = "standard") {
  return L.tileLayer("https://tiles.openrailwaymap.org/{style}/{z}/{x}/{y}.png", { style, maxZoom: 19, opacity: .95, className: "orm", referrerPolicy: TILE_REFERRER,
    attribution: 'Ж/д: <a href="https://www.openrailwaymap.org/" target="_blank" rel="noopener noreferrer">OpenRailwayMap</a>, CC-BY-SA 2.0; данные © участники OpenStreetMap' });
}
let RSN = null;
async function railNodes() { if (!RSN) RSN = await api("/api/map/rail-sea-nodes"); return RSN; }
function nodePopup(n) {
  return `<b>${escH(n.name)}</b><br>${escH(n.port)}, ${escH(n.country)}<br>Грузы: ${escH((n.cargo || []).join(", "))}`
    + (n.note ? `<br><span style="color:#b9cadb">${escH(n.note)}</span>` : "")
    + `<br><a href="${escH(n.source_url)}" target="_blank" rel="noopener noreferrer">Источник: ${escH(n.source_name || "открытый источник")}</a>`
    + `<br><span style="color:#8ea7bf">Координаты приблизительные</span>`;
}
const NODE_COL = "#C9A0FF";
function nodeMarker(n) {
  return L.circleMarker([n.lat, n.lon], { radius: 6, color: NODE_COL, weight: 2, fillColor: "#0A1A2A", fillOpacity: 1 })
    .bindPopup(nodePopup(n), { maxWidth: 320 }).bindTooltip(escH(n.port), { direction: "top", offset: [0, -6] });
}

async function viewRailMap() {
  const panel = h("aside", { class: "mappanel" }), count = h("div", { class: "mapcount" }), sres = h("div", { class: "sres", hidden: true });
  const sinp = h("input", { class: "inp", type: "search", placeholder: "Найти порт, перевалку или груз", "aria-label": "Поиск на карте" });
  $main.replaceChildren(h("div", { class: "mapwrap" }, h("div", { id: "worldmap" }), h("div", { class: "mapsearch" }, sinp, sres), panel, count));
  if (!window.L) { await new Promise(r => setTimeout(r, 300)); if (!window.L) { panel.textContent = "Не загрузилась библиотека карты."; return; } }
  worldMap = L.map("worldmap", { worldCopyJump: true, zoomControl: false, minZoom: 2, maxZoom: 16 }).setView([52, 60], 3);
  L.control.zoom({ position: "bottomright", zoomInTitle: "Приблизить", zoomOutTitle: "Отдалить" }).addTo(worldMap);
  const me = worldMap;
  await chartBase(worldMap);
  if (worldMap !== me) return;
  mapOverlays(worldMap);
  const detail = osmDetail(), orm = ormLayer("standard").addTo(worldMap), nodesLayer = L.layerGroup().addTo(worldMap);
  const F = { ru: true, world: true };
  let nodes = [], checked = "";
  const marks = new Map();
  function paintNodes() {
    nodesLayer.clearLayers();
    const shown = nodes.filter(n => F[n.region === "ru" ? "ru" : "world"]);
    shown.forEach(n => nodesLayer.addLayer(marks.get(n.id)));
    count.textContent = `Перевалки ж/д–море: ${shown.length} из ${nodes.length}` + (checked ? ` · проверено ${checked}` : "");
  }
  try { const d = await railNodes(); if (worldMap !== me) return; nodes = d.nodes; checked = d.checked || ""; nodes.forEach(n => marks.set(n.id, nodeMarker(n))); paintNodes(); }
  catch (e) { count.textContent = e.message; }
  sinp.addEventListener("input", () => {
    const q = sinp.value.trim().toLowerCase();
    if (q.length < 2) { sres.hidden = true; return; }
    const found = nodes.filter(n => [n.name, n.port, n.country, ...(n.cargo || [])].join(" ").toLowerCase().includes(q)).slice(0, 8);
    sres.hidden = false;
    sres.replaceChildren(...(found.length ? found.map(n => h("button", { onclick: () => { sres.hidden = true; worldMap.flyTo([n.lat, n.lon], 9); marks.get(n.id).openPopup(); } },
      h("span", { class: "sw", style: `background:${NODE_COL}` }), h("span", {}, n.port, h("small", {}, `${n.country} · ${(n.cargo || []).slice(0, 3).join(", ")}`))))
      : [h("p", { class: "note" }, "Такого узла в каталоге нет. Узлы добавляются, только если есть открытый источник.")]));
  });
  sinp.addEventListener("blur", () => setTimeout(() => { sres.hidden = true; }, 200));
  sinp.addEventListener("keydown", e => { if (e.key === "Escape") { sinp.value = ""; sres.hidden = true; } if (e.key === "Enter") sres.querySelector("button")?.click(); });
  const box = (on, label, color, fn) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: on, onchange: e => fn(e.target.checked) }),
    h("span", { class: "sw", style: `background:${color}` }), label);
  const toggle = (layer, on) => { if (on) layer.addTo(worldMap); else worldMap.removeLayer(layer); };
  const styleSeg = h("div", { class: "seg", style: "margin:6px 0 4px" }, ...ORM_STYLES.map(([k, l]) => h("button", { class: k === "standard" ? "on" : "",
    onclick: e => { orm.options.style = k; orm.redraw(); [...styleSeg.children].forEach(b => b.classList.toggle("on", b === e.currentTarget)); } }, l)));
  panel.append(h("div", { class: "pbody" },
    h("h4", {}, "Слои"),
    box(true, "Железные дороги (OpenRailwayMap)", "#E9A23B", on => toggle(orm, on)), styleSeg,
    box(true, "Перевалки ж/д–море и порты", NODE_COL, on => toggle(nodesLayer, on)),
    box(false, "Подробная подложка: города, берега", "#7f98b0", on => { toggle(detail, on); if (on) detail.bringToBack(); }),
    h("h4", {}, "Районы"),
    box(true, "Россия", NODE_COL, on => { F.ru = on; paintNodes(); }),
    box(true, "Крупные порты мира", NODE_COL, on => { F.world = on; paintNodes(); }),
    h("p", { class: "note", style: "margin-top:10px" }, "Пути и станции — OpenRailwayMap, данные участников OpenStreetMap. Узел перевалки попадает на карту, только если у него есть открытый источник: он указан в карточке узла. Координаты — центр портового района, ±2–5 км.")));
}

async function viewMap() {
  if (isRail()) return viewRailMap();
  const panel = h("aside", { class: "mappanel" }), card = h("aside", { class: "vcard", hidden: true });
  const count = h("div", { class: "mapcount" }), sres = h("div", { class: "sres", hidden: true });
  const sinp = h("input", { class: "inp", type: "search", placeholder: "Найти судно, MMSI, порт назначения или терминал", "aria-label": "Поиск на карте" });
  $main.replaceChildren(h("div", { class: "mapwrap" }, h("div", { id: "worldmap" }), h("div", { class: "mapsearch" }, sinp, sres), panel, card, count));
  if (!window.L) { await new Promise(r => setTimeout(r, 300)); if (!window.L) { panel.textContent = "Не загрузилась библиотека карты."; return; } }
  worldMap = L.map("worldmap", { worldCopyJump: true, zoomControl: false, minZoom: 2, maxZoom: 13 }).setView([55, 25], 3);
  L.control.zoom({ position: "bottomright", zoomInTitle: "Приблизить", zoomOutTitle: "Отдалить" }).addTo(worldMap);
  await chartBase(worldMap);
  mapOverlays(worldMap);
  const [terminals, chokes] = await Promise.all([fetch("/static/geo/terminals.json").then(r => r.json()), fetch("/static/geo/chokepoints.json").then(r => r.json())]);
  const termMarker = t => t.kind === "export"
    ? L.circleMarker([t.lat, t.lon], { radius: 6, color: "#E9A23B", weight: 2, fillColor: "#E9A23B", fillOpacity: .85 }).bindPopup(`<b>${escH(t.name)}</b><br>${escH(t.country)} — экспорт СПГ<br><span style="color:#8ea7bf">Координаты ориентировочные</span>`)
    : L.circleMarker([t.lat, t.lon], { radius: 5, color: "#7FB3E0", weight: 2, fillColor: "#0A1A2A", fillOpacity: 1 }).bindPopup(`<b>${escH(t.name)}</b><br>${escH(t.country)} — приём / регазификация<br><span style="color:#8ea7bf">Координаты ориентировочные</span>`);
  const tmarks = new Map(terminals.map(t => [t.name, termMarker(t)]));
  const iceDay = d => { const x = new Date(Date.now() - d * 86400000); return x.toISOString().slice(0, 10); };
  const ice = L.tileLayer("https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/GHRSST_L4_MUR_Sea_Ice_Concentration/default/{time}/GoogleMapsCompatible_Level7/{z}/{y}/{x}.png",
    { time: iceDay(1), referrerPolicy: TILE_REFERRER, maxNativeZoom: 7, maxZoom: 13, opacity: .8, attribution: "Лёд: NASA GIBS, GHRSST MUR" });
  const layers = {
    export: L.layerGroup(terminals.filter(t => t.kind === "export").map(t => tmarks.get(t.name))),
    import: L.layerGroup(terminals.filter(t => t.kind === "import").map(t => tmarks.get(t.name))),
    chokes: L.layerGroup(chokes.map(c => L.circleMarker([c.lat, c.lon], { radius: 9, color: "#C8473D", weight: 2, fillOpacity: 0, dashArray: "3 3" }).bindPopup(`<b>${escH(c.name)}</b><br>${escH(c.note)}`))),
    ais: L.layerGroup(), ice, detail: osmDetail(), rail: L.layerGroup(),
  };
  let railLoaded = false;
  async function ensureRail() {
    if (railLoaded) return; railLoaded = true;
    layers.rail.addLayer(ormLayer());
    try { (await railNodes()).nodes.forEach(n => layers.rail.addLayer(nodeMarker(n))); } catch (e) { toast(e.message, true); }
  }
  ["export", "import", "chokes", "ais"].forEach(k => layers[k].addTo(worldMap));
  const trackLayer = L.layerGroup().addTo(worldMap), routeLayer = L.layerGroup().addTo(worldMap);

  /* --- суда --- */
  const F = { gas: true, cargo: true, state: "all", vmin: 0, vmax: 30, src: { digitraffic: true, barentswatch: true, aisstream: true }, fleet: true };
  let V = [], sel = null, aisInfo = null, FL = { items: [], quota: 0 };
  const fleetSet = () => new Set(FL.items.map(i => i.mmsi).filter(Boolean));
  const pass = v => F[vkind(v.shiptype)] && F.src[v.src] !== false && (F.state === "all" || (F.state === "moving") === ((v.sog || 0) >= 0.8)) && (v.sog || 0) >= F.vmin && (v.sog || 0) <= F.vmax;
  function paintVessels() {
    layers.ais.clearLayers();
    const mine = fleetSet();
    const shown = V.filter(v => !mine.has(v.mmsi) && pass(v));
    shown.forEach(v => L.marker([v.lat, v.lon], { icon: vIcon(v, sel === v.mmsi), keyboard: false, zIndexOffset: sel === v.mmsi ? 1000 : 0 })
      .on("click", () => openVessel(v.mmsi)).bindTooltip(escH(v.name || "MMSI " + v.mmsi), { direction: "top", offset: [0, -8] }).addTo(layers.ais));
    let nMine = 0;
    if (F.fleet) FL.items.forEach(i => { if (!i.pos || !i.mmsi) return; nMine++;
      const v = { ...i.pos, mmsi: i.mmsi, name: i.name || i.pos.name };
      L.marker([v.lat, v.lon], { icon: vIcon(v, sel === v.mmsi, true), keyboard: false, zIndexOffset: 2000 })
        .on("click", () => openVessel(v.mmsi)).addTo(layers.ais); });
    count.textContent = `Суда на карте: ${nf(shown.length + nMine)}${nMine ? ` (мой флот: ${nMine})` : ""} · Терминалы СПГ: ${terminals.length}`;
    aisNote.textContent = V.length ? "Береговые станции: Балтика и побережье Норвегии с Баренцевым морем. В открытом океане покрытия нет." : "Данные AIS собираются — через пару минут суда появятся.";
  }
  async function loadAis() {
    try {
      const [d, f] = await Promise.all([api("/api/ais"), api("/api/fleet").catch(() => FL)]);
      V = d.vessels; aisInfo = d.status; FL = f; paintVessels(); paintSources(); if (cur === "fleet") paintFleet();
    } catch (e) { aisNote.textContent = e.message; }
  }
  clearInterval(aisTimer); aisTimer = setInterval(() => { if (worldMap && worldMap.hasLayer(layers.ais)) loadAis(); }, 60000);

  async function openVessel(mmsi) {
    sel = mmsi; paintVessels(); trackLayer.clearLayers();
    card.hidden = false; card.replaceChildren(h("p", { class: "note" }, "Загружаю…"));
    let d; try { d = await api("/api/ais/" + mmsi); } catch (e) { card.replaceChildren(h("p", { class: "err" }, e.message)); return; }
    const v = d.vessel, tr = d.track.map(p => [p.lat, p.lon]);
    if (tr.length > 1) {
      L.polyline(tr, { color: "#E9A23B", weight: 2, opacity: .9, dashArray: "4 4", interactive: false }).addTo(trackLayer);
      d.track.forEach(p => L.circleMarker([p.lat, p.lon], { radius: 2, color: "#E9A23B", weight: 0, fillOpacity: .9 }).bindTooltip(`${fmtWhen(p.ts)}, ${nf(p.sog, 1)} уз`).addTo(trackLayer));
    }
    let nm = 0; for (let i = 1; i < tr.length; i++) nm += hav(tr[i - 1], tr[i]);
    const row = (k, val) => val == null || val === "" ? null : h("div", {}, h("small", {}, k), h("b", {}, val));
    const ask = `Судно ${v.name || "MMSI " + v.mmsi} (MMSI ${v.mmsi}${v.imo ? ", IMO " + v.imo : ""}), по AIS: ${vkindLabel(v.shiptype).toLowerCase()}, позиция ${v.lat.toFixed(3)}, ${v.lon.toFixed(3)}, скорость ${nf(v.sog, 1)} уз, курс ${nf(v.cog, 0)}°${v.draught ? ", осадка " + nf(v.draught, 1) + " м" : ""}${v.dest ? ", назначение «" + v.dest + "»" : ""}${v.eta ? ", ETA " + v.eta : ""}. Данные получены ${fmtWhen(v.ts)}. Что можно сказать о рейсе: куда вероятно идёт, сколько судосуток до назначения при текущей скорости, гружёное или балластное (по осадке — какие данные нужны, чтобы это проверить)?`;
    card.replaceChildren(
      h("div", { class: "vhead" }, h("div", {}, h("h3", {}, v.name || "Без названия"), h("p", {}, `${vkindLabel(v.shiptype)} · MMSI ${v.mmsi}${v.imo ? " · IMO " + v.imo : ""}`)),
        h("button", { class: "iconbtn", "aria-label": "Закрыть карточку", onclick: () => { card.hidden = true; sel = null; trackLayer.clearLayers(); paintVessels(); } }, icon("close"))),
      h("div", { class: "vgrid" }, row("Скорость", nf(v.sog, 1) + " уз"), row("Курс", v.cog != null && v.cog < 360 ? nf(v.cog, 0) + "°" : "—"),
        row("Осадка", v.draught ? nf(v.draught, 1) + " м" : "—"), row("ETA по AIS", v.eta || "—"),
        h("div", { class: "wide" }, h("small", {}, "Назначение (как ввёл экипаж)"), h("b", {}, v.dest || "—")),
        h("div", { class: "wide" }, h("small", {}, "Сигнал"), h("b", {}, `${ago(v.ts)} · ${SRC_NAME[v.src] || v.src || "AIS"}`))),
      h("p", { class: "note", style: "margin:10px 0" }, tr.length > 1 ? `Трек за ${Math.max(1, Math.round((d.track[d.track.length - 1].ts - d.track[0].ts) / 86400))} сут по береговым станциям: ${nf(tr.length)} точек, около ${nf(nm)} миль.` : "Трек появится, когда накопятся новые позиции (храним 7 суток)."),
      h("div", { class: "row", style: "margin-bottom:8px" },
        d.tracked ? h("button", { class: "btn onDark small", onclick: async () => { await api("/api/fleet/" + d.tracked.id, { method: "DELETE" }); toast("Убрано из моего флота"); await loadAis(); openVessel(v.mmsi); } }, "Убрать из моего флота")
          : h("button", { class: "btn onDark small", onclick: () => addToFleet({ mmsi: v.mmsi, imo: v.imo || undefined, name: v.name || undefined }, () => openVessel(v.mmsi)) }, "Отслеживать"),
        h("a", { class: "btn onDark small", href: mtLink(v), target: "_blank", rel: "noopener noreferrer", title: "MarineTraffic откроется на месте судна" }, "MarineTraffic"),
        h("a", { class: "btn onDark small", href: vfLink(v), target: "_blank", rel: "noopener noreferrer" }, "VesselFinder")),
      h("div", { class: "row" },
        h("button", { class: "btn amber small", onclick: () => askToChat(ask) }, "Спросить Лоцмана"),
        h("button", { class: "btn onDark small", onclick: () => { setPoint("from", [+v.lon.toFixed(3), +v.lat.toFixed(3)], v.name || "MMSI " + v.mmsi); showTab("route"); } }, "Маршрут отсюда"),
        h("button", { class: "btn onDark small", onclick: () => worldMap.flyTo([v.lat, v.lon], Math.max(worldMap.getZoom(), 7)) }, "Приблизить")));
  }
  async function addToFleet(body, then) {
    try { await api("/api/fleet", { method: "POST", body: { interval_h: 6, ...body } }); toast("Судно в моём флоте"); await loadAis(); then && then(); }
    catch (e) { toast(e.message, true); }
  }
  const hav = (a, b) => { const R = 3440.065, r = Math.PI / 180, dl = (b[0] - a[0]) * r, dn = (b[1] - a[1]) * r;
    const x = Math.sin(dl / 2) ** 2 + Math.cos(a[0] * r) * Math.cos(b[0] * r) * Math.sin(dn / 2) ** 2; return 2 * R * Math.asin(Math.sqrt(x)); };

  /* --- поиск --- */
  sinp.addEventListener("input", () => {
    const q = sinp.value.trim().toLowerCase();
    if (q.length < 2) { sres.hidden = true; return; }
    const vs = V.filter(v => (v.name || "").toLowerCase().includes(q) || String(v.mmsi).startsWith(q) || (v.dest || "").toLowerCase().includes(q)).slice(0, 6);
    const ts = terminals.filter(t => (t.name + " " + t.country).toLowerCase().includes(q)).slice(0, 5);
    sres.hidden = false;
    sres.replaceChildren(...vs.map(v => h("button", { onclick: () => { sres.hidden = true; worldMap.flyTo([v.lat, v.lon], Math.max(worldMap.getZoom(), 7)); openVessel(v.mmsi); } },
      h("span", { class: "sw", style: `background:${VCOL[vkind(v.shiptype)]}` }), h("span", {}, v.name || "MMSI " + v.mmsi, h("small", {}, `${vkindLabel(v.shiptype)} · ${nf(v.sog, 1)} уз${v.dest ? " · " + v.dest : ""}`)))),
      ...ts.map(t => h("button", { onclick: () => { sres.hidden = true; worldMap.flyTo([t.lat, t.lon], 7); tmarks.get(t.name).openPopup(); } },
        h("span", { class: "sw", style: `background:${t.kind === "export" ? "#E9A23B" : "#7FB3E0"}` }), h("span", {}, t.name, h("small", {}, `${t.country} · ${t.kind === "export" ? "экспорт СПГ" : "приём СПГ"}`)))),
      ...(vs.length + ts.length ? [] : [h("p", { class: "note" }, "На нашей карте не нашлось: живые суда видны в Балтике и у Норвегии.")]),
      h("div", { class: "sext" },
        /^\d{9}$/.test(q) || /^\d{7}$/.test(q) ? h("button", { onclick: () => { sres.hidden = true; addToFleet(q.length === 9 ? { mmsi: +q } : { imo: +q }); } }, `Отслеживать ${q.length === 9 ? "MMSI" : "IMO"} ${q}`) : null,
        h("a", { href: /^\d{7,9}$/.test(q) ? `https://www.vesselfinder.com/vessels/details/${q}` : `https://www.vesselfinder.com/vessels?name=${encodeURIComponent(sinp.value.trim())}`, target: "_blank", rel: "noopener noreferrer" }, `Найти «${sinp.value.trim()}» в VesselFinder`),
        h("a", { href: "https://www.marinetraffic.com/", target: "_blank", rel: "noopener noreferrer",
          onclick: () => { try { navigator.clipboard.writeText(sinp.value.trim()); toast("Запрос скопирован — вставьте его в поиск MarineTraffic"); } catch (_) {} } }, "Искать в MarineTraffic (запрос скопируется)")));
  });
  sinp.addEventListener("blur", () => setTimeout(() => { sres.hidden = true; }, 200));
  sinp.addEventListener("focus", () => { if (sinp.value.trim().length >= 2) sinp.dispatchEvent(new Event("input")); });
  sinp.addEventListener("keydown", e => { if (e.key === "Escape") { sinp.value = ""; sres.hidden = true; } if (e.key === "Enter") sres.querySelector("button")?.click(); });

  /* --- панель: слои / суда / маршрут --- */
  const chk = (key, label, color, on) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: on, onchange: e => {
    if (e.target.checked) { layers[key].addTo(worldMap); if (key === "detail") layers.detail.bringToBack(); if (key === "ais") loadAis(); if (key === "ice") iceBox.hidden = false; if (key === "rail") { ensureRail(); railBox.hidden = false; } }
    else { worldMap.removeLayer(layers[key]); if (key === "ice") iceBox.hidden = true; if (key === "rail") railBox.hidden = true; } } }),
    h("span", { class: "sw", style: `background:${color}` }), label);
  const aisNote = h("p", { class: "note", style: "margin:4px 0 0" });
  const iceSel = h("select", { class: "inp", "aria-label": "Дата ледовой обстановки", onchange: e => { ice.options.time = e.target.value; ice.redraw(); } },
    ...[1, 2, 3, 4, 5, 6, 7].map(d => h("option", { value: iceDay(d) }, new Date(Date.now() - d * 86400000).toLocaleDateString("ru-RU", { day: "numeric", month: "long", weekday: "short" }))));
  const railBox = h("div", { class: "icebox", hidden: true }, h("p", { class: "note", style: "margin:0" }, "Только для просмотра. Пути — OpenRailwayMap, узлы перевалки ж/д–море — по открытым источникам: ссылка в карточке узла. Расчёты по железной дороге — в кабинете «Ж/д»."));
  const iceBox = h("div", { class: "icebox", hidden: true }, iceSel, h("p", { class: "note", style: "margin:6px 0 0" }, "Концентрация морского льда по спутниковым данным NASA (GHRSST MUR), суточный снимок. Чем ярче цвет, тем плотнее лёд. Это наблюдение, не прогноз."));
  const tabLayers = h("div", {}, h("h4", {}, "Слои"), chk("ais", "Суда AIS", "#7DB8EA", true), chk("export", "Экспорт СПГ", "#E9A23B", true), chk("import", "Приём СПГ", "#7FB3E0", true),
    chk("chokes", "Узкие места", "#C8473D", true), chk("ice", "Ледовая обстановка", "#cfe8f3", false), iceBox, chk("detail", "Подробная подложка: порты, берега", "#7f98b0", false),
    chk("rail", "Ж/д пути и перевалки ж/д–море", NODE_COL, false), railBox);
  const sources = h("div", { class: "srcs" });
  function paintSources() {
    const s = (aisInfo && aisInfo.sources) || {};
    const keys = ["digitraffic", "barentswatch", ...Object.keys(s).filter(k => !["digitraffic", "barentswatch", "kystverket"].includes(k))];
    sources.replaceChildren(...keys.map(k => { const st = s[k], n = V.filter(v => v.src === k).length;
      return h("label", { class: "check" }, h("input", { type: "checkbox", checked: F.src[k] !== false, disabled: !st, onchange: e => { F.src[k] = e.target.checked; paintVessels(); } }),
        h("span", { class: "sw", style: `background:${!st ? "#4A5D70" : st.ok ? "#2A9165" : "#C8473D"}` }),
        h("span", {}, SRC_REGION[k] || SRC_NAME[k] || k, h("small", { class: "srcn" }, !st ? (k === "barentswatch" ? "не подключено — нужен бесплатный ключ" : "не подключено") : `${SRC_NAME[k] || k} · ${st.ok ? nf(n) + " судов" : "нет связи"}`))); }));
  }
  const kindChk = (k, label) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: F[k], onchange: e => { F[k] = e.target.checked; paintVessels(); } }),
    h("span", { class: "sw", style: `background:${VCOL[k]}` }), label);
  const stTabs = h("div", { class: "seg" }, ...[["all", "Все"], ["moving", "Идут"], ["stopped", "Стоят"]].map(([k, l]) =>
    h("button", { class: F.state === k ? "on" : "", onclick: e => { F.state = k; [...stTabs.children].forEach(b => b.classList.toggle("on", b === e.currentTarget)); paintVessels(); } }, l)));
  const vmin = h("input", { class: "inp", type: "number", min: 0, max: 40, value: 0, "aria-label": "Скорость от, уз", oninput: e => { F.vmin = +e.target.value || 0; paintVessels(); } });
  const vmax = h("input", { class: "inp", type: "number", min: 0, max: 40, value: 30, "aria-label": "Скорость до, уз", oninput: e => { F.vmax = e.target.value === "" ? 99 : +e.target.value; paintVessels(); } });
  const tabShips = h("div", {}, h("h4", {}, "Тип"), kindChk("gas", "Танкеры и газовозы"), kindChk("cargo", "Грузовые"),
    h("h4", {}, "Состояние"), stTabs, h("h4", {}, "Скорость, уз"), h("div", { class: "row", style: "flex-wrap:nowrap" }, vmin, h("span", { class: "note" }, "—"), vmax),
    h("h4", {}, "Районы (живые данные)"), sources, aisNote,
    h("p", { class: "note", style: "margin-top:8px" }, "Стрелка — судно на ходу и его курс, кружок — стоит. Клик по судну открывает карточку и трек."));

  // маршрут
  const dl = h("datalist", { id: "termlist" }, ...terminals.map(t => h("option", { value: t.name })));
  const from = h("input", { class: "inp", list: "termlist", placeholder: "Откуда: терминал, судно или клик по карте" });
  const to = h("input", { class: "inp", list: "termlist", placeholder: "Куда" });
  const speed = h("input", { class: "inp", type: "number", value: 15, min: 5, max: 30, step: 0.5, "aria-label": "Скорость, узлов" });
  const pts = { from: null, to: null };
  let pickMode = "from";
  function setPoint(key, p, label) { pts[key] = p; (key === "from" ? from : to).value = label || `${p[1]}, ${p[0]}`; pickMode = key === "from" ? "to" : "from"; }
  const resolve = (inp, key) => { const t = terminals.find(x => x.name === inp.value); if (t) pts[key] = [t.lon, t.lat]; };
  from.addEventListener("change", () => resolve(from, "from")); to.addEventListener("change", () => resolve(to, "to"));
  const avoidBoxes = AVOID.map(([k, l]) => h("label", { class: "check", style: "margin:0" }, h("input", { type: "checkbox", value: k }), l));
  const result = h("div");
  worldMap.on("click", e => {
    if (cur !== "route") return;
    const ll = e.latlng.wrap(); setPoint(pickMode, [+ll.lng.toFixed(3), +ll.lat.toFixed(3)]);
  });
  const build = h("button", { class: "btn amber block", style: "margin-top:10px", onclick: async () => {
    resolve(from, "from"); resolve(to, "to");
    if (!pts.from || !pts.to) { result.replaceChildren(h("p", { class: "note" }, "Выберите две точки: терминал из списка, судно («Маршрут отсюда») или клик по карте.")); return; }
    build.disabled = true; result.replaceChildren(h("p", { class: "note" }, "Прокладываю маршрут…"));
    try {
      const r = await api("/api/route", { method: "POST", body: { origin: pts.from, dest: pts.to, speed: +speed.value || 15,
        avoid: avoidBoxes.map(b => b.firstChild).filter(i => i.checked).map(i => i.value) } });
      routeLayer.clearLayers();
      const line = L.polyline(r.coords.map(([lon, lat]) => [lat, lon]), { color: "#E9A23B", weight: 3 }).addTo(routeLayer);
      [pts.from, pts.to].forEach(p => L.circleMarker([p[1], p[0]], { radius: 6, color: "#fff", weight: 2, fillColor: "#E9A23B", fillOpacity: 1 }).addTo(routeLayer));
      worldMap.fitBounds(line.getBounds(), { padding: [40, 40] });
      const ask = `Маршрут ${from.value} → ${to.value}: ${nf(r.nm)} морских миль, ${nf(r.days, 1)} сут в пути при ${r.speed} уз. Оцени рейс: круговой рейс, судосутки, риски и узкие места на маршруте.`;
      result.replaceChildren(h("div", { class: "result" }, h("div", { class: "big" }, nf(r.nm) + " миль"),
        h("div", { style: "margin-top:6px" }, `${nf(r.days, 1)} сут в одну сторону при ${r.speed} уз; круговой ход без стоянок — ${nf(r.days * 2, 1)} сут`),
        h("p", { class: "note", style: "margin:8px 0" }, "Расчёт по сетке морских путей для оценки, не для навигации."),
        h("button", { class: "btn amber small", onclick: () => askToChat(ask) }, "Обсудить с Лоцманом")));
    } catch (e) { result.replaceChildren(h("p", { class: "err" }, e.message)); }
    build.disabled = false;
  } }, "Проложить маршрут");
  const tabRoute = h("div", {}, dl, h("div", { style: "display:grid;gap:8px;margin-top:12px" }, from, to,
      h("label", { class: "row", style: "font-size:15px;flex-wrap:nowrap" }, "Скорость, уз", speed)),
    h("p", { class: "note", style: "margin:10px 0 6px" }, "Обходить:"), h("div", { class: "avoid" }, ...avoidBoxes), build, result,
    h("p", { class: "note", style: "margin-top:8px" }, "Пока открыта эта вкладка, клик по карте ставит точки «откуда» и «куда»."));

  const tabFleet = h("div");
  function paintFleet() {
    const used = FL.items.length, q = FL.quota || 0;
    const id = h("input", { class: "inp", placeholder: "MMSI (9 цифр) или IMO (7 цифр)", inputmode: "numeric" });
    const add = h("button", { class: "btn amber small", onclick: () => { const t = id.value.replace(/\D/g, ""); if (!/^\d{7}$|^\d{9}$/.test(t)) return toast("Нужен MMSI из 9 цифр или IMO из 7", true); addToFleet(t.length === 9 ? { mmsi: +t } : { imo: +t }); } }, "Добавить");
    const AGE = ts => ts ? ago(ts) : "нет данных";
    tabFleet.replaceChildren(
      h("h4", {}, `Мой флот · ${used} из ${q}`),
      q ? h("div", { class: "row", style: "flex-wrap:nowrap" }, id, add)
        : h("p", { class: "note" }, "Отслеживание конкретных судов — платная функция. Лимит судов выдаёт администратор."),
      h("p", { class: "note", style: "margin:8px 0" }, FL.paid_source
        ? "Когда судно вне Балтики и Норвегии, позиция запрашивается у VesselFinder с выбранной частотой (береговые станции)."
        : "Платный источник пока не подключён: позиции берутся из открытых данных Балтики и Норвегии."),
      h("label", { class: "check" }, h("input", { type: "checkbox", checked: F.fleet, onchange: e => { F.fleet = e.target.checked; paintVessels(); } }), h("span", { class: "sw", style: "background:#FFD27A" }), "Показывать мой флот на карте"),
      h("div", { class: "fleetlist" }, ...(FL.items.length ? FL.items.map(i => {
        const p = i.pos, sel2 = h("select", { class: "inp", "aria-label": "Частота обновления", onchange: async e => { await api("/api/fleet/" + i.id, { method: "PUT", body: { interval_h: +e.target.value } }); toast("Частота сохранена"); } },
          ...[[1, "каждый час"], [6, "каждые 6 ч"], [12, "каждые 12 ч"], [24, "раз в сутки"]].map(([v, l]) => h("option", { value: v, selected: i.interval_h === v }, l)));
        return h("div", { class: "fitem" },
          h("button", { class: "fname", onclick: () => { if (p && i.mmsi) { worldMap.flyTo([p.lat, p.lon], Math.max(worldMap.getZoom(), 7)); openVessel(i.mmsi); } else toast("Позиции пока нет: судно вне зоны открытых данных" + (FL.paid_source ? ", ждём ответа VesselFinder" : ""), !p); } },
            h("b", {}, i.name || (i.mmsi ? "MMSI " + i.mmsi : "IMO " + i.imo)),
            h("small", {}, p ? `${nf(p.sog, 1)} уз · ${p.dest || "назначение не указано"} · ${AGE(p.ts)} · ${SRC_NAME[p.src] || p.src}` : `${i.mmsi ? "MMSI " + i.mmsi : "IMO " + i.imo} · позиции пока нет`)),
          h("div", { class: "row", style: "flex-wrap:nowrap;margin-top:6px" }, sel2,
            h("button", { class: "iconbtn", title: "Убрать из флота", "aria-label": "Убрать из флота", onclick: async () => { await api("/api/fleet/" + i.id, { method: "DELETE" }); loadAis(); } }, icon("close"))));
      }) : [h("p", { class: "note" }, "Пока пусто. Найдите судно на карте и нажмите «Отслеживать» или введите его MMSI / IMO.")])));
  }
  const TABS = { layers: ["Слои", tabLayers], ships: ["Суда", tabShips], fleet: ["Мой флот", tabFleet], route: ["Маршрут", tabRoute] };
  let cur = "layers";
  const tabBar = h("div", { class: "utabs dark", role: "tablist" }, ...Object.entries(TABS).map(([k, [l]]) => h("button", { "data-k": k, onclick: () => showTab(k) }, l)));
  const body = h("div", { class: "pbody" });
  function showTab(k) { cur = k; [...tabBar.children].forEach(b => b.classList.toggle("on", b.dataset.k === k)); if (k === "fleet") paintFleet(); body.replaceChildren(TABS[k][1]); worldMap.getContainer().style.cursor = k === "route" ? "crosshair" : ""; }
  panel.append(tabBar, body);
  showTab("layers");
  loadAis();
}

/* ---------- сценарное моделирование: доска расследования ---------- */
const BD = { off: null };
const KIND_RU = { question: "Вопрос", plan: "План", actor: "Участник", evidence: "Улика", hypothesis: "Версия", indicator: "Индикатор", calc: "Расчёт", note: "Заметка" };
const REL_RU = { supports: "подтверждает", contradicts: "опровергает", causes: "влияет на", involves: "касается", related: "связано" };
const REL_HINT = { supports: "Улика говорит в пользу версии", contradicts: "Улика против версии", causes: "Одно ведёт к другому", involves: "Участник причастен", related: "Просто связь" };
const REL_ORDER = ["supports", "contradicts", "causes", "involves", "related"];
const RELIAB = { high: "Надёжно", medium: "Проверить", low: "Слух" };
const SCEN_EXAMPLES = [
  "Уйдёт ли Dynagas из российских СПГ-проектов на американские и что будет с вывозом?",
  "Что будет с вывозом СПГ из Арктики, если Евросоюз запретит перевалку в своих портах раньше срока?",
  "Хватит ли ледокольного флота на круглогодичную навигацию по Севморпути к 2030 году?",
  "Как изменятся ставки фрахта газовозов, если Ормузский пролив закроют на месяц?",
];

async function viewScenList() {
  const q = h("textarea", { class: "sc-q", rows: 2, placeholder: "Какой вопрос расследуем? Например: уйдёт ли перевозчик из проекта и что будет с вывозом", "aria-label": "Вопрос расследования", oninput: autoGrow,
    onkeydown: e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); start(); } } });
  const start = async () => {
    const text = q.value.trim(); if (!text) return q.focus();
    try { const r = await api("/api/boards", { method: "POST", body: { question: text } }); S.boardKick = text; go("#/scen/" + r.id); } catch (e) { toast(e.message, true); }
  };
  const imp = h("input", { type: "file", accept: ".canvas,application/json", style: "display:none", onchange: async e => {
    const f = e.target.files[0]; if (!f) return; const fd = new FormData(); fd.append("file", f);
    try { const r = await api("/api/boards/import", { method: "POST", body: fd }); toast("Доска загружена из Obsidian"); go("#/scen/" + r.id); } catch (x) { toast(x.message, true); } } });
  const grid = h("div", { class: "sc-grid" }, h("p", { class: "note" }, "Загружаю…")), exBox = h("div", { class: "sc-exbox" });
  $main.replaceChildren(h("div", { class: "npage sc-page" },
    h("header", { class: "sc-hero" }, h("div", { class: "sc-hero-in" },
      h("h2", {}, "Сценарное моделирование"),
      h("p", {}, "Доска расследования для сложных вопросов мировой логистики. Улики, участники и версии висят на доске, нити показывают, что что подтверждает. Аналитик составит план, соберёт данные с источниками, посчитает и поможет написать записку."),
      h("div", { class: "sc-ask" }, q, h("button", { class: "btn", onclick: start }, "Начать расследование")),
      h("div", { class: "sc-ex" }, ...ct("scenEx", SCEN_EXAMPLES).map(t => h("button", { onclick: () => { q.value = t; autoGrow.call(q); q.focus(); } }, t))))),
    h("div", { class: "nwrap" },
      exBox,
      h("div", { class: "sc-listhead" }, h("h3", {}, "Мои расследования"), h("button", { class: "btn ghost small", onclick: () => imp.click() }, "Загрузить из Obsidian"), imp),
      grid)));
  api("/api/boards/examples").then(ex => exBox.replaceChildren(...(ex.length ? [h("div", { class: "sc-listhead" }, h("h3", {}, "Пример расследования")),
    h("div", { class: "sc-exgrid" }, ...ex.map(e => h("button", { class: "sc-excard", onclick: async () => {
      try { const r = await api("/api/boards/examples/" + e.slug, { method: "POST" }); go("#/scen/" + r.id); } catch (x) { toast(x.message, true); } } },
      h("div", { class: "sc-ex-board", "aria-hidden": "true" }, h("i"), h("i"), h("i"), h("i"), h("i")),
      h("div", { class: "sc-ex-txt" }, h("b", {}, e.title), h("p", {}, e.question), h("p", { class: "sc-ex-about" }, e.about),
        h("div", { class: "sc-stats" }, ...[["evidence", "улик"], ["actor", "участников"], ["hypothesis", "версий"], ["indicator", "индикаторов"]].map(([k, l]) => h("span", { class: "k-" + k }, h("i", {}), `${e.counts[k] || 0} ${l}`)), h("span", {}, `${e.links} нитей`)),
        h("span", { class: "btn small" }, "Открыть копию примера"))))),
    h("p", { class: "note" }, "Пример откроется как ваша копия: двигайте карточки, спорьте с выводами, просите аналитика пересчитать.")] : []))).catch(() => {});
  try {
    const rows = await api("/api/boards");
    grid.replaceChildren(...(rows.length ? rows.map(b => h("a", { class: "sc-card", href: "#/scen/" + b.id },
      h("b", {}, b.title), b.question && b.question !== b.title ? h("p", {}, b.question) : null,
      h("div", { class: "sc-stats" }, ...[["evidence", "улик"], ["actor", "участников"], ["hypothesis", "версий"]].map(([k, l]) => h("span", { class: "k-" + k }, h("i", {}), `${b.counts[k] || 0} ${l}`)), h("span", {}, `${b.links} нитей`)),
      h("small", {}, "Изменено " + fmtWhen(b.updated_at))))
      : [h("p", { class: "note" }, "Расследований пока нет. Задайте вопрос выше — аналитик начнёт с плана.")]));
  } catch (e) { grid.replaceChildren(h("p", { class: "err" }, e.message)); }
  q.focus();
}

async function viewBoard(id) {
  let B; try { B = await api("/api/boards/" + id); } catch (e) { return pageWrap(h("p", { class: "err" }, e.message)); }
  const data = B.data, view = { x: 0, y: 0, k: 0.8 };
  let saveT = 0, dirty = false;
  const save = () => { dirty = true; clearTimeout(saveT); saveT = setTimeout(async () => { dirty = false; try { await api("/api/boards/" + id, { method: "PUT", body: { data } }); } catch (e) { toast(e.message, true); } }, 600); };
  const layer = h("div", { class: "bd-layer" });
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"); svg.setAttribute("class", "bd-threads");
  const tags = h("div", { class: "bd-tags" });
  layer.append(svg, tags);
  const cardsBox = h("div"); layer.append(cardsBox);
  const area = h("div", { class: "bd-area", tabindex: "0", "aria-label": "Доска расследования" }, layer);
  const els = {};
  const applyView = () => { layer.style.transform = `translate(${view.x}px,${view.y}px) scale(${view.k})`; area.classList.toggle("far", view.k < 0.4); area.style.backgroundPosition = `${view.x}px ${view.y}px`; };
  const byId = id => data.cards.find(c => c.id === id);
  const tilt = id => { let n = 0; for (const ch of id) n = (n * 31 + ch.charCodeAt(0)) % 997; return ((n % 25) - 12) / 10; };
  const pin = c => { const el = els[c.id]; return { x: c.x + (c.w || 260) / 2, y: c.y + 10, h: el ? el.offsetHeight : 180 }; };

  function cardEl(c) {
    const kids = [h("span", { class: "pin", "aria-hidden": "true" }), h("div", { class: "cd-k" }, KIND_RU[c.kind] || "Заметка",
      c.kind === "evidence" && c.source_date ? h("span", {}, c.source_date) : null,
      c.kind === "indicator" && c.status ? h("span", { class: "st" }, c.status) : null)];
    if (c.kind === "hypothesis" && c.probability != null) kids.push(h("div", { class: "cd-prob" }, c.probability, h("small", {}, "%")));
    kids.push(h("h4", {}, c.title || "Без названия"));
    if (c.text) kids.push(h("p", { class: "cd-t" }, c.text));
    if (c.steps && c.steps.length) kids.push(h("ul", { class: "cd-steps" }, ...c.steps.map((st, i) => h("li", { class: st.done ? "done" : "" },
      h("button", { class: "chk", "aria-label": st.done ? "Отметить невыполненным" : "Отметить выполненным", onclick: e => { e.stopPropagation(); st.done = !st.done; save(); render(); } }), st.text))));
    if (c.source_url || c.source_name) kids.push(h("div", { class: "cd-src" }, c.source_url ? h("a", { href: c.source_url, target: "_blank", rel: "noopener noreferrer", onpointerdown: e => e.stopPropagation() }, c.source_name || new URL(c.source_url).hostname) : c.source_name));
    if (c.kind === "evidence" && c.reliability) kids.push(h("span", { class: "stamp r-" + c.reliability }, RELIAB[c.reliability]));
    if (c.tool_ref) kids.push(h("button", { class: "btn small cd-tool", onpointerdown: e => e.stopPropagation(), onclick: e => { e.stopPropagation(); openToolModal(c.tool_ref, c); } }, "Открыть программу"));
    kids.push(h("span", { class: "knot", title: "Протянуть нить к другой карточке", "aria-hidden": "true" }));
    const el = h("div", { class: "cd k-" + c.kind, "data-id": c.id, style: `left:${c.x}px;top:${c.y}px;width:${c.w || 260}px;--tilt:${tilt(c.id)}deg`, tabindex: "0",
      onkeydown: e => { if (e.key === "Enter") editCard(c); if (e.key === "Delete") removeCard(c); } }, ...kids);
    return el;
  }
  function render() {
    for (const k in els) delete els[k];
    cardsBox.replaceChildren(...data.cards.map(c => (els[c.id] = cardEl(c))));
    threads();
  }
  function curve(a, b) {
    const dx = b.x - a.x, dy = b.y - a.y, dist = Math.hypot(dx, dy), sag = Math.min(90, 18 + dist * 0.12);
    const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2 + sag;
    return { d: `M${a.x},${a.y} Q${mx},${my} ${b.x},${b.y}`, lx: (a.x + 2 * mx + b.x) / 4, ly: (a.y + 2 * my + b.y) / 4 };
  }
  function threads() {
    const ns = "http://www.w3.org/2000/svg", paths = [], labels = [];
    for (const l of data.links) {
      const a = byId(l.from), b = byId(l.to); if (!a || !b) continue;
      const cv = curve(pin(a), pin(b));
      const sh = document.createElementNS(ns, "path"); sh.setAttribute("d", cv.d); sh.setAttribute("class", "shadow");
      const p = document.createElementNS(ns, "path"); p.setAttribute("d", cv.d); p.setAttribute("class", "yarn r-" + l.relation);
      paths.push(sh, p);
      labels.push(h("button", { class: "tag r-" + l.relation + (l.label ? "" : " dot"), style: `left:${cv.lx}px;top:${cv.ly}px`, title: REL_RU[l.relation] + " — изменить нить", "aria-label": REL_RU[l.relation],
        onclick: e => { e.stopPropagation(); linkMenu(l, e.currentTarget); }, onpointerdown: e => e.stopPropagation() }, l.label || ""));
    }
    svg.replaceChildren(...paths); tags.replaceChildren(...labels);
  }
  function linkMenu(l, anchor) {
    document.querySelector(".bd-menu")?.remove();
    const r = anchor.getBoundingClientRect(), ar = area.getBoundingClientRect();
    const left = Math.max(8, Math.min(r.left - ar.left, area.clientWidth - 290)), top = Math.min(r.bottom - ar.top + 6, area.clientHeight - 360);
    const m = h("div", { class: "bd-menu", style: `left:${left}px;top:${Math.max(56, top)}px`, onpointerdown: e => e.stopPropagation() },
      h("div", { class: "bd-menu-h" }, `${byId(l.from)?.title || ""} → ${byId(l.to)?.title || ""}`),
      ...REL_ORDER.map(k => h("button", { class: (l.relation === k ? "on " : "") + "r-" + k, onclick: () => { l.relation = k; m.remove(); save(); threads(); } }, h("i", {}), REL_RU[k], h("small", {}, REL_HINT[k]))),
      h("button", { class: "del", onclick: () => { data.links = data.links.filter(x => x !== l); m.remove(); save(); threads(); } }, "Обрезать нить"));
    area.append(m);
    setTimeout(() => document.addEventListener("pointerdown", function close(e) { if (!m.contains(e.target)) { m.remove(); document.removeEventListener("pointerdown", close); } }), 0);
  }
  // --- мышь: перетаскивание карточек, нити, панорама ---
  let drag = null, last = null;
  const toBoard = (cx, cy) => { const r = area.getBoundingClientRect(); return { x: (cx - r.left - view.x) / view.k, y: (cy - r.top - view.y) / view.k }; };
  area.addEventListener("pointerdown", e => {
    if (e.button !== 0 || e.target.closest("a,button,.bd-menu,.bd-tools")) return;
    const knot = e.target.closest(".knot"), cd = e.target.closest(".cd");
    const tgt = cd ? cd.dataset.id : "bg", now = performance.now();
    const dbl = last && last.t > now - 380 && last.tgt === tgt && Math.hypot(last.x - e.clientX, last.y - e.clientY) < 8;
    last = dbl ? null : { t: now, tgt, x: e.clientX, y: e.clientY };
    if (dbl) {   // двойной щелчок: по карточке — править, по доске — новая заметка
      if (cd) editCard(byId(cd.dataset.id));
      else if (!knot) { const p = toBoard(e.clientX, e.clientY); editCard({ kind: "note", x: Math.round(p.x), y: Math.round(p.y) }, true); }
      return;
    }
    if (knot && cd) {
      const c = byId(cd.dataset.id), from = pin(c);
      const tmp = document.createElementNS("http://www.w3.org/2000/svg", "path"); tmp.setAttribute("class", "yarn r-related tmp"); svg.append(tmp);
      drag = { mode: "thread", c, from, tmp };
    } else if (cd) {
      const c = byId(cd.dataset.id), p = toBoard(e.clientX, e.clientY);
      drag = { mode: "card", c, el: cd, dx: p.x - c.x, dy: p.y - c.y, moved: false };
      cd.classList.add("lift");
    } else drag = { mode: "pan", sx: e.clientX - view.x, sy: e.clientY - view.y };
    area.setPointerCapture(e.pointerId);
  });
  area.addEventListener("pointermove", e => {
    if (!drag) return;
    if (drag.mode === "pan") { view.x = e.clientX - drag.sx; view.y = e.clientY - drag.sy; applyView(); }
    else if (drag.mode === "card") { const p = toBoard(e.clientX, e.clientY); drag.c.x = Math.round(p.x - drag.dx); drag.c.y = Math.round(p.y - drag.dy); drag.el.style.left = drag.c.x + "px"; drag.el.style.top = drag.c.y + "px"; drag.moved = true; threads(); }
    else { const p = toBoard(e.clientX, e.clientY); drag.tmp.setAttribute("d", curve(drag.from, p).d); }
  });
  area.addEventListener("pointerup", e => {
    if (!drag) return;
    const d = drag; drag = null;
    if (d.mode === "card") { d.el.classList.remove("lift"); if (d.moved) save(); }
    if (d.mode === "thread") {
      d.tmp.remove();
      const t = document.elementsFromPoint(e.clientX, e.clientY).find(n => n.classList && n.classList.contains("cd"));
      const to = t && byId(t.dataset.id);
      if (to && to.id !== d.c.id && !data.links.some(l => l.from === d.c.id && l.to === to.id)) {
        const rel = d.c.kind === "evidence" && to.kind === "hypothesis" ? "supports" : d.c.kind === "actor" ? "involves" : "related";
        const l = { id: Math.random().toString(16).slice(2, 10), from: d.c.id, to: to.id, relation: rel, label: null };
        data.links.push(l); save(); threads();
        const tag = [...tags.children].pop(); if (tag) linkMenu(l, tag);
      }
    }
  });
  area.addEventListener("wheel", e => {
    e.preventDefault();
    const r = area.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    const k = Math.min(1.8, Math.max(0.15, view.k * Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015))));
    view.x = mx - (mx - view.x) * k / view.k; view.y = my - (my - view.y) * k / view.k; view.k = k; applyView();
  }, { passive: false });
  function fit(minK = 0.2) {
    if (!data.cards.length) { view.k = 0.9; view.x = area.clientWidth / 2; view.y = area.clientHeight / 2; return applyView(); }
    let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    data.cards.forEach(c => { const hgt = els[c.id]?.offsetHeight || 180; x0 = Math.min(x0, c.x); y0 = Math.min(y0, c.y); x1 = Math.max(x1, c.x + (c.w || 260)); y1 = Math.max(y1, c.y + hgt); });
    const W = area.clientWidth, H = area.clientHeight, pad = 60;
    view.k = Math.min(1.1, Math.max(minK, Math.min((W - pad * 2) / (x1 - x0 || 1), (H - pad * 2 - 50) / (y1 - y0 || 1))));
    view.x = (W - (x1 - x0) * view.k) / 2 - x0 * view.k; view.y = 60 + (H - 50 - (y1 - y0) * view.k) / 2 - y0 * view.k;
    const q = data.cards.find(c => c.kind === "question");
    if (q && view.k === minK && minK > 0.2) { view.x = W / 2 - (q.x + (q.w || 340) / 2) * view.k; view.y = 110 - q.y * view.k; }
    applyView();
  }
  const zoomBy = f => { const W = area.clientWidth / 2, H = area.clientHeight / 2, k = Math.min(1.8, Math.max(0.15, view.k * f)); view.x = W - (W - view.x) * k / view.k; view.y = H - (H - view.y) * k / view.k; view.k = k; applyView(); };

  // --- редактирование карточки ---
  function removeCard(c) { if (!confirmDel()) return; data.cards = data.cards.filter(x => x !== c); data.links = data.links.filter(l => l.from !== c.id && l.to !== c.id); save(); render(); }
  function editCard(c, isNew) {
    const f = {};
    const fld = (label, el) => h("label", { class: "field" }, h("span", {}, label), el);
    f.kind = h("select", { class: "inp" }, ...Object.entries(KIND_RU).map(([k, n]) => h("option", { value: k, selected: c.kind === k }, n)));
    f.title = h("input", { class: "inp", value: c.title || "", placeholder: "Коротко: что это" });
    f.text = h("textarea", { class: "inp", rows: 5, placeholder: "Суть, интересы участника, условия версии, что наблюдать" }, c.text || "");
    f.source_name = h("input", { class: "inp", value: c.source_name || "", placeholder: "Издание, регулятор, отчёт" });
    f.source_url = h("input", { class: "inp", value: c.source_url || "", placeholder: "https://…" });
    f.source_date = h("input", { class: "inp", value: c.source_date || "", placeholder: "Дата" });
    f.reliability = h("select", { class: "inp" }, h("option", { value: "" }, "Не оценена"), ...Object.entries({ high: "Надёжно: первоисточник", medium: "Проверить: профильные СМИ", low: "Слух: один источник" }).map(([k, n]) => h("option", { value: k, selected: c.reliability === k }, n)));
    f.probability = h("input", { class: "inp", type: "number", min: 0, max: 100, value: c.probability ?? "", placeholder: "%" });
    f.status = h("select", { class: "inp" }, ...["", "наблюдается", "нет", "неясно"].map(v => h("option", { value: v, selected: (c.status || "") === v }, v || "Не отмечено")));
    f.steps = h("textarea", { class: "inp", rows: 6, placeholder: "Один шаг на строку; выполненный — с [x] в начале" }, (c.steps || []).map(s => (s.done ? "[x] " : "") + s.text).join("\n"));
    const extra = h("div");
    const paintExtra = () => {
      const k = f.kind.value;
      extra.replaceChildren(...(k === "evidence" ? [h("div", { class: "two" }, fld("Источник", f.source_name), fld("Дата", f.source_date)), fld("Ссылка", f.source_url), fld("Достоверность", f.reliability)]
        : k === "hypothesis" ? [fld("Вероятность, %", f.probability)] : k === "indicator" ? [fld("Наблюдается ли сейчас", f.status), fld("Где смотреть (ссылка)", f.source_url)]
        : k === "plan" ? [fld("Шаги", f.steps)] : k === "actor" || k === "calc" || k === "note" ? [fld("Ссылка", f.source_url)] : []));
    };
    f.kind.onchange = paintExtra; paintExtra();
    modal(isNew ? "Новая карточка" : "Карточка", h("div", { class: "bd-edit" }, h("div", { class: "two" }, fld("Тип", f.kind), fld("Заголовок", f.title)), fld("Текст", f.text), extra), close => [
      isNew ? null : h("button", { class: "btn danger", onclick: () => { close(); removeCard(c); } }, "Удалить"), h("span", { style: "flex:1" }),
      h("button", { class: "btn ghost", onclick: close }, "Отмена"),
      h("button", { class: "btn", onclick: () => {
        const k = f.kind.value;
        Object.assign(c, { kind: k, title: f.title.value.trim(), text: f.text.value.trim() || null, source_url: f.source_url.value.trim() || null });
        if (k === "evidence") Object.assign(c, { source_name: f.source_name.value.trim() || null, source_date: f.source_date.value.trim() || null, reliability: f.reliability.value || null });
        if (k === "hypothesis") c.probability = f.probability.value === "" ? null : Math.max(0, Math.min(100, +f.probability.value));
        if (k === "indicator") c.status = f.status.value || null;
        if (k === "plan") c.steps = f.steps.value.split("\n").map(t => t.trim()).filter(Boolean).map(t => ({ done: /^\[x\]/i.test(t), text: t.replace(/^\[[x ]\]\s*/i, "") }));
        if (isNew) { c.id = Math.random().toString(16).slice(2, 10); c.w = k === "question" ? 340 : 260; data.cards.push(c); }
        close(); save(); render();
      } }, "Сохранить")]);
    setTimeout(() => f.title.focus(), 50);
  }
  const addAtCenter = kind => { const p = toBoard(area.getBoundingClientRect().left + area.clientWidth / 2 - 130, area.getBoundingClientRect().top + area.clientHeight / 2 - 80); editCard({ kind, x: Math.round(p.x), y: Math.round(p.y) }, true); };

  // --- программы из «Проектов» прямо на доске ---
  async function openToolModal(ref, card) {
    const src = cq(ref[0] === "b" ? "/run/builtin/" + ref.slice(1) : "/run/program/" + ref.slice(1));
    const res = h("textarea", { class: "inp", rows: 2, placeholder: "Итог расчёта, который положить на доску: цифры и допущения" });
    const bg = modal(card?.title || "Программа", h("div", { class: "bd-toolmodal" }, h("iframe", { src, sandbox: "allow-scripts allow-downloads allow-modals", title: "Программа" }), res), close => [
      h("a", { class: "btn ghost", href: src, target: "_blank", rel: "noopener" }, "В отдельной вкладке"), h("span", { style: "flex:1" }),
      h("button", { class: "btn ghost", onclick: close }, "Закрыть"),
      h("button", { class: "btn", onclick: () => {
        const t = res.value.trim(); if (!t) return res.focus();
        if (card && card.kind === "calc" && !card.text) card.text = t;
        else { const p = toBoard(area.getBoundingClientRect().left + area.clientWidth / 2, area.getBoundingClientRect().top + area.clientHeight / 2); data.cards.push({ id: Math.random().toString(16).slice(2, 10), kind: "calc", title: "Расчёт: " + (card?.title || "программа"), text: t, tool_ref: ref, x: Math.round(p.x), y: Math.round(p.y), w: 260 }); }
        close(); save(); render();
      } }, "Положить итог на доску")]);
    bg.classList.add("wide");
  }
  async function pickTool() {
    let d; try { d = await api("/api/programs"); } catch (e) { return toast(e.message, true); }
    const item = (ref, title, sub) => h("button", { class: "tp-item", onclick: () => { bg.remove(); openToolModal(ref, { title }); } }, h("b", {}, title), sub ? h("small", {}, sub) : null);
    const bg = modal("Программы для расчёта", h("div", { class: "tp-list" },
      h("div", { class: "tp-g" }, "Базовые"), ...d.builtin.map(b => item("b" + b.slug, b.title, b.description)),
      d.mine.length ? h("div", { class: "tp-g" }, "Мои проекты") : null, ...d.mine.map(p => item("u" + p.id, p.title, (p.description || "").slice(0, 100))),
      d.shared.length ? h("div", { class: "tp-g" }, "Библиотека сообщества") : null, ...d.shared.slice(0, 30).map(p => item("u" + p.id, p.title, (p.description || "").slice(0, 100)))),
      close => [h("button", { class: "btn ghost", onclick: close }, "Закрыть")]);
  }

  // --- аналитик ---
  const A = { convId: B.conv_id, busy: false, atts: [] };
  const msgs = h("div", { class: "lg-msgs" }), atts = h("div", { class: "atts" });
  const input = h("textarea", { placeholder: "Спросите аналитика или попросите собрать улики. «А что если…» — тоже сюда.", "aria-label": "Сообщение аналитику", oninput: autoGrow,
    onkeydown: e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } } });
  const sendB = h("button", { class: "send", "aria-label": "Отправить", onclick: () => send() }, icon("send"));
  const fileInp = h("input", { type: "file", multiple: true, style: "display:none", accept: ".pdf,.docx,.txt,.md,.xlsx,.csv,.png,.jpg,.jpeg", onchange: async e => {
    for (const fl of e.target.files) { const pill = h("span", { class: "att" }, "Загружаю " + fl.name); atts.append(pill); const fd = new FormData(); fd.append("file", fl);
      try { const r = await api("/api/upload", { method: "POST", body: fd }); A.atts.push(r); pill.textContent = r.filename; } catch (x) { pill.remove(); toast(x.message, true); } } } });
  const QUICK = [["План расследования", "Составь план расследования по вопросу на доске: какие улики нужны и где их искать. Запиши план на доску."],
    ["Собрать улики", "Иди по плану: найди улики с источниками и датами, положи на доску участников и факты, отметь выполненные шаги."],
    ["Версии", "Сформулируй 3–5 версий с вероятностями, протяни нити от улик (подтверждает или опровергает) и добавь индикаторы."],
    ["А что если…", null], ["Посчитать", ct("calcAsk", "Что здесь стоит посчитать? Предложи расчёт (флот, судосутки, тонно-мили, расстояния), выполни его и положи итог на доску.")],
    ["Записка", "Напиши аналитическую записку для руководства по этой доске."]];
  const quick = h("div", { class: "sc-quick" }, ...QUICK.map(([l, t]) => h("button", { onclick: () => { if (t) send(t); else { input.value = "А что если "; autoGrow.call(input); input.focus(); } } }, l)));
  const wordBtn = (text) => h("button", { class: "btn ghost small sc-word", onclick: async () => {
    try { const r = await fetch("/api/docx", { method: "POST", credentials: "same-origin", headers: { "X-Lotsman": "1", "Content-Type": "application/json" }, body: JSON.stringify({ title: B.title, markdown: text }) });
      if (!r.ok) throw new Error("Не удалось собрать документ"); const bl = await r.blob(); h("a", { href: URL.createObjectURL(bl), download: safeName(B.title) + ".docx" }).click(); } catch (e) { toast(e.message, true); } } }, icon("dl"), "В Word");
  const asstMsg = (content, meta) => { const w = renderMsg("assistant", content, meta || {}); if ((content || "").length > 700) w.querySelector(".bubble").append(wordBtn(content)); return w; };
  async function loadConv() {
    msgs.replaceChildren();
    if (!A.convId) { msgs.append(h("div", { class: "lg-hello" }, h("b", {}, "Аналитик"),
      h("p", {}, "Начнём с плана: уточню вопрос и горизонт, затем соберу улики с источниками, разложу участников и их интересы, предложу версии с вероятностями и индикаторы. Карточки можно двигать, править двойным щелчком и связывать нитями — тяните за узелок в углу карточки."),
      h("p", { class: "lg-disc" }, "Факты — только с источником и датой. Оценки помечаются как оценки."))); return; }
    try { const c = await api("/api/conversations/" + A.convId); c.messages.forEach(m => msgs.append(m.role === "user" ? renderMsg("user", m.content, m.meta) : asstMsg(m.content, m.meta))); msgs.scrollTop = msgs.scrollHeight; } catch (e) { A.convId = null; loadConv(); }
  }
  async function send(prefill) {
    const text = (prefill || input.value).trim();
    if (!text || A.busy) return;
    if (!S.me.ai_ready) return toast("ИИ ещё не подключён администратором", true);
    if (dirty) { clearTimeout(saveT); dirty = false; try { await api("/api/boards/" + id, { method: "PUT", body: { data } }); } catch (_) {} }
    A.busy = true; sendB.disabled = true; msgs.querySelector(".lg-hello")?.remove();
    msgs.append(renderMsg("user", text, { files: A.atts.map(a => a.filename) })); if (!prefill) { input.value = ""; autoGrow.call(input); }
    const ids = A.atts.map(a => a.id); A.atts = []; atts.replaceChildren();
    const bubble = h("div", { class: "bubble" }), status = h("div", { class: "status" }, h("span", { class: "dot" }), h("span", {}, "Изучаю доску…"));
    const wrap = h("div", { class: "msg assistant" }, bubble, status); msgs.append(wrap); msgs.scrollTop = msgs.scrollHeight;
    let acc = "", raf = 0; const paint = () => { raf = 0; bubble.innerHTML = md(acc); msgs.scrollTop = msgs.scrollHeight; };
    try {
      await sse("/api/chat", { mode: "scen", board_id: id, conv_id: A.convId, text, model: S.model, effort: S.effort === "low" ? "medium" : S.effort, tools: { web: true, kb: true }, attachments: ids }, ev => {
        if (ev.t === "conv") A.convId = ev.id;
        else if (ev.t === "delta") { acc += ev.v; status.lastChild.textContent = "Пишу…"; if (!raf) raf = requestAnimationFrame(paint); }
        else if (ev.t === "status") status.lastChild.textContent = ev.v;
        else if (ev.t === "board") { data.cards = ev.data.cards; data.links = ev.data.links; render(); area.classList.add("pulse"); setTimeout(() => area.classList.remove("pulse"), 700); }
        else if (ev.t === "lfile") { bubble.append(...lfilesBlock([ev])); }
        else if (ev.t === "done") { status.remove(); paint(); decorate(wrap, ev); if (acc.length > 700) bubble.append(wordBtn(acc)); if (ev.budget) { S.me.budget = ev.budget; paintMeter(); } }
        else if (ev.t === "error") { status.remove(); bubble.append(h("div", { class: "err" }, ev.v)); }
      });
    } catch (e) { status.remove(); bubble.append(h("div", { class: "err" }, e.message)); }
    if (status.isConnected) status.remove();
    A.busy = false; sendB.disabled = false;
  }
  const chat = h("aside", { class: "lg sc-chat" },
    h("div", { class: "lg-head" }, h("span", { class: "lg-title" }, "Аналитик"), h("span", { style: "flex:1" }),
      h("button", { class: "iconbtn sc-close", "aria-label": "Скрыть аналитика", onclick: () => root.classList.remove("chat-open") }, icon("close")),
      h("button", { class: "btn ghost small", title: "Начать разговор заново; доска останется", onclick: async () => { if (A.busy) return; await api(`/api/boards/${id}/reset-chat`, { method: "POST" }); A.convId = null; loadConv(); } }, "Новый разговор")),
    msgs,
    h("div", { class: "lg-compose" }, quick, atts, input, h("div", { class: "row", style: "flex-wrap:nowrap" },
      h("button", { class: "iconbtn", title: "Приложить документ или таблицу", "aria-label": "Приложить файл", onclick: () => fileInp.click() }, icon("clip")), fileInp,
      h("span", { class: "note", style: "font-size:12.5px" }, "Ищет в интернете и считает на сервере"), h("span", { style: "flex:1" }), sendB)));

  // --- панель доски ---
  const titleInp = h("input", { class: "bd-title", value: B.title, "aria-label": "Название расследования", onchange: async e => { const t = e.target.value.trim(); if (t) { B.title = t; await api("/api/boards/" + id, { method: "PUT", body: { title: t } }); } } });
  const tb = (label, kind) => h("button", { class: "k-" + kind, onclick: () => addAtCenter(kind) }, h("i", {}), label);
  const bar = h("div", { class: "bd-tools" },
    h("a", { class: "bd-back", href: "#/scen", "aria-label": "Все расследования" }, "‹"), titleInp,
    h("div", { class: "bd-add" }, tb("Улика", "evidence"), tb("Участник", "actor"), tb("Версия", "hypothesis"), tb("Индикатор", "indicator"), tb("Заметка", "note")),
    h("span", { style: "flex:1" }),
    h("button", { class: "bd-btn", onclick: pickTool }, "Программы"),
    h("a", { class: "bd-btn", href: cq(`/api/boards/${id}/canvas`), title: "Выгрузить доску в Obsidian Canvas" }, "В Obsidian"),
    h("button", { class: "bd-btn sc-toggle", onclick: () => root.classList.toggle("chat-open") }, "Аналитик"));
  const zoomCtl = h("div", { class: "bd-zoom" }, h("button", { "aria-label": "Приблизить", onclick: () => zoomBy(1.2) }, "+"), h("button", { "aria-label": "Отдалить", onclick: () => zoomBy(1 / 1.2) }, "−"), h("button", { onclick: () => fit() }, "Вся доска"));
  const legend = h("div", { class: "bd-legend" }, ...REL_ORDER.slice(0, 4).map(k => h("span", { class: "r-" + k }, h("i", {}), REL_RU[k])));
  const root = h("div", { class: "sc" }, h("div", { class: "sc-board" }, area, bar, zoomCtl, legend), chat);
  $main.replaceChildren(root);
  render(); applyView(); requestAnimationFrame(() => fit(0.62)); loadConv();
  const onKey = e => { if (e.target.closest("input,textarea,select")) return; if (e.key === "f") fit(); };
  document.addEventListener("keydown", onKey);
  BD.off = () => document.removeEventListener("keydown", onKey);
  if (S.boardKick) { const q = S.boardKick; S.boardKick = null; send(`Начинаем расследование. Вопрос: «${q}». Уточни, если нужно, горизонт и цель, и составь план расследования на доске. Затем начни собирать первые улики и участников.`); }
}

/* ---------- регламенты: каталог, образцы и юрист ---------- */
let REGS = null;
const LG = { convId: null, busy: false, atts: [] };
async function viewRegs(sel) {
  if (!REGS) { try { REGS = await api("/api/regs"); } catch (e) { return pageWrap(h("p", { class: "err" }, e.message)); } }
  const R = REGS, q = { text: "" };
  const list = h("div", { class: "rg-list" }), reader = h("article", { class: "rg-reader" });
  const search = h("input", { class: "rg-search", type: "search", placeholder: ct("regsPh", "Найти: СМП, NOR, демерредж, Сабетта…"), "aria-label": "Поиск по регламентам",
    oninput: e => { q.text = e.target.value.toLowerCase(); paintList(); } });
  const hit = x => !q.text || (x.title + " " + (x.summary || x.desc || "") + " " + (x.tags || []).join(" ") + " " + (x.ref || "")).toLowerCase().includes(q.text);
  function paintList() {
    const blocks = [];
    for (const [k, name] of Object.entries(R.cats)) {
      const items = R.items.filter(x => x.cat === k && hit(x));
      if (!items.length) continue;
      blocks.push(h("div", { class: "rg-group" }, name, h("span", {}, items.length)),
        ...items.map(x => h("a", { class: "rg-item" + (sel === x.id ? " on" : ""), href: "#/regs/" + x.id }, h("b", {}, x.title), h("small", {}, [x.issuer, x.ref].filter(Boolean).join(" · ")))));
    }
    for (const [aud, name] of [["legal", "Образцы: юристам"], ["commercial", "Образцы: коммерции"]]) {
      const items = R.templates.filter(t => t.audience === aud && hit(t));
      if (!items.length) continue;
      blocks.push(h("div", { class: "rg-group" }, name, h("span", {}, items.length)),
        ...items.map(t => h("a", { class: "rg-item tpl" + (sel === "t:" + t.id ? " on" : ""), href: "#/regs/t:" + t.id }, h("b", {}, t.title), h("small", {}, t.lang === "en" ? "Английский" : "Русский"))));
    }
    list.replaceChildren(...(blocks.length ? blocks : [h("p", { class: "note", style: "padding:0 14px" }, "Ничего не нашлось.")]));
  }
  async function paintReader() {
    if (sel && sel.startsWith("t:")) {
      const tid = sel.slice(2);
      let t; try { t = await api("/api/regs/template/" + tid); } catch (e) { reader.replaceChildren(h("p", { class: "err" }, e.message)); return; }
      reader.replaceChildren(
        h("div", { class: "rg-kicker" }, t.audience === "legal" ? "Образец для юристов" : "Образец для коммерции", " · ", t.lang === "en" ? "на английском" : "на русском"),
        h("h1", {}, t.title), h("p", { class: "rg-lead" }, t.desc),
        h("div", { class: "row rg-actions" },
          h("a", { class: "btn", href: cq(`/api/regs/template/${tid}/docx`) }, icon("dl"), "Скачать .docx"),
          h("button", { class: "btn ghost", onclick: async () => { try { await navigator.clipboard.writeText(t.body); toast("Текст скопирован"); } catch (_) { toast("Буфер недоступен — скачайте .docx", true); } } }, "Скопировать текст"),
          h("button", { class: "btn ghost", onclick: () => legalAsk(`Помоги заполнить образец «${t.title}». Задай вопросы по недостающим данным, затем выдай готовый текст.`) }, "Заполнить с юристом")),
        h("div", { class: "rg-doc bubble", html: md(t.body) }),
        h("p", { class: "rg-foot" }, "Образец составлен для платформы «Лоцман» и не является юридической консультацией. Сверьте с условиями вашего договора."));
      return;
    }
    const x = sel && R.items.find(i => i.id === sel);
    if (!x) {
      const count = k => R.items.filter(i => i.cat === k).length;
      reader.replaceChildren(
        h("div", { class: "rg-kicker" }, "Проверено ", R.checked),
        h("h1", {}, "Регламенты"),
        h("p", { class: "rg-lead" }, "Конвенции, российские законы и правила портов, санкционные режимы, стандартные формы чартеров и образцы документов — в одном месте. Рядом — юрист: разберёт документ, проверит актуальную редакцию по официальным источникам и поможет составить письмо."),
        h("div", { class: "rg-cats" }, ...Object.entries(R.cats).filter(([k]) => count(k)).map(([k, n]) => h("button", { onclick: () => { const f = R.items.find(i => i.cat === k); go("#/regs/" + f.id); } }, h("b", {}, count(k)), n)),
          h("button", { onclick: () => go("#/regs/t:" + R.templates[0].id) }, h("b", {}, R.templates.length), "Образцы документов")),
        h("div", { class: "rg-note" }, h("b", {}, "Почему здесь ссылки, а не полные тексты конвенций и форм BIMCO. "),
          "Тексты конвенций IMO и стандартных форм BIMCO охраняются авторским правом, их распространяют сами правообладатели. Мы даём ссылку на официальный источник и разбор по сути. Свой экземпляр чартера можно приложить в чате юриста — он разберёт именно ваш текст."));
      return;
    }
    reader.replaceChildren(
      h("div", { class: "rg-kicker" }, R.cats[x.cat] || ""),
      h("h1", {}, x.title),
      h("p", { class: "rg-meta" }, [x.issuer, x.ref].filter(Boolean).join(" · ")),
      (x.tags || []).length ? h("div", { class: "rg-tags" }, ...x.tags.map(t => h("span", {}, t))) : null,
      h("p", { class: "rg-summary" }, x.summary || ""),
      h("div", { class: "row rg-actions" },
        x.url ? h("a", { class: "btn", href: x.url, target: "_blank", rel: "noopener noreferrer" }, icon("ext"), "Первоисточник") : h("span", { class: "note" }, "Ссылка на официальный текст не указана — юрист найдёт актуальную редакцию."),
        h("button", { class: "btn ghost", onclick: () => legalAsk(`Разбери документ «${x.title}» (${[x.issuer, x.ref].filter(Boolean).join(", ")}): действующая редакция, ключевые требования для ${ct("logi", "морской логистики")} и на что обратить внимание. Дай ссылки на официальные источники.`) }, "Разобрать с юристом")),
      h("p", { class: "rg-foot" }, `Каталог проверен ${R.checked}. Редакции и санкционные режимы меняются — перед решением сверяйте с первоисточником.`));
  }
  // --- чат юриста ---
  const msgs = h("div", { class: "lg-msgs" }), atts = h("div", { class: "atts" });
  const input = h("textarea", { placeholder: ct("lgPh", "Вопрос юристу: «С какого момента считается сталийное время, если NOR подали до свободной практики?»"), "aria-label": "Вопрос юристу",
    oninput: autoGrow, onkeydown: e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); legalSend(); } } });
  const sendB = h("button", { class: "send", "aria-label": "Отправить", onclick: () => legalSend() }, icon("send"));
  const fileInp = h("input", { type: "file", multiple: true, style: "display:none", accept: ".pdf,.docx,.txt,.md,.png,.jpg,.jpeg", onchange: async e => {
    for (const f of e.target.files) { const pill = h("span", { class: "att" }, "Загружаю " + f.name); atts.append(pill); const fd = new FormData(); fd.append("file", f);
      try { const r = await api("/api/upload", { method: "POST", body: fd }); LG.atts.push(r); pill.textContent = r.filename; } catch (x) { pill.remove(); toast(x.message, true); } } } });
  const convSel = h("select", { class: "lg-conv", "aria-label": "Диалоги с юристом", onchange: e => { LG.convId = e.target.value ? +e.target.value : null; loadConv(); } });
  async function loadConvs() {
    let rows = []; try { rows = await api("/api/conversations?mode=legal"); } catch (_) {}
    convSel.replaceChildren(h("option", { value: "" }, "Новый вопрос"), ...rows.map(c => h("option", { value: c.id, selected: c.id === LG.convId }, c.title)));
  }
  async function loadConv() {
    msgs.replaceChildren();
    if (!LG.convId) { msgs.append(h("div", { class: "lg-hello" }, h("b", {}, "Юрист Лоцмана"),
      h("p", {}, ct("lgHello", "Разберу норму, оговорку чартера или санкционный режим, проверю действующую редакцию по официальным источникам и помогу составить письмо. Можно приложить договор в PDF или DOCX.")),
      h("p", { class: "lg-disc" }, "Не заменяет консультацию юриста по конкретному делу."))); return; }
    try { const c = await api("/api/conversations/" + LG.convId); c.messages.forEach(m => msgs.append(renderMsg(m.role, m.content, m.meta))); msgs.scrollTop = msgs.scrollHeight; } catch (e) { toast(e.message, true); }
  }
  async function legalSend(prefill) {
    const text = (prefill || input.value).trim();
    if (!text || LG.busy) return;
    if (!S.me.ai_ready) return toast("ИИ ещё не подключён администратором", true);
    LG.busy = true; sendB.disabled = true; msgs.querySelector(".lg-hello")?.remove();
    msgs.append(renderMsg("user", text, { files: LG.atts.map(a => a.filename) })); input.value = ""; autoGrow.call(input);
    const ids = LG.atts.map(a => a.id); LG.atts = []; atts.replaceChildren();
    const bubble = h("div", { class: "bubble" }), status = h("div", { class: "status" }, h("span", { class: "dot" }), h("span", {}, "Изучаю…"));
    const wrap = h("div", { class: "msg assistant" }, bubble, status); msgs.append(wrap); msgs.scrollTop = msgs.scrollHeight;
    let acc = "", raf = 0; const paint = () => { raf = 0; bubble.innerHTML = md(acc); msgs.scrollTop = msgs.scrollHeight; };
    try {
      await sse("/api/chat", { mode: "legal", conv_id: LG.convId, text, model: S.model, effort: "medium", tools: { web: true, kb: true }, attachments: ids }, ev => {
        if (ev.t === "conv" && !LG.convId) { LG.convId = ev.id; loadConvs(); }
        else if (ev.t === "delta") { acc += ev.v; status.lastChild.textContent = "Пишу…"; if (!raf) raf = requestAnimationFrame(paint); }
        else if (ev.t === "status") status.lastChild.textContent = ev.v;
        else if (ev.t === "done") { status.remove(); paint(); decorate(wrap, ev); if (ev.budget) { S.me.budget = ev.budget; paintMeter(); } }
        else if (ev.t === "error") { status.remove(); bubble.append(h("div", { class: "err" }, ev.v)); }
      });
    } catch (e) { status.remove(); bubble.append(h("div", { class: "err" }, e.message)); }
    if (status.isConnected) status.remove();
    LG.busy = false; sendB.disabled = false;
  }
  window.legalAsk = t => { LG.convId = null; convSel.value = ""; msgs.replaceChildren(); legalSend(t); };
  const chat = h("aside", { class: "lg" },
    h("div", { class: "lg-head" }, h("span", { class: "lg-title" }, "Юрист"), convSel),
    msgs,
    h("div", { class: "lg-compose" }, atts, input, h("div", { class: "row", style: "flex-wrap:nowrap" },
      h("button", { class: "iconbtn", title: "Приложить договор или письмо", "aria-label": "Приложить файл", onclick: () => fileInp.click() }, icon("clip")), fileInp,
      h("span", { class: "note", style: "font-size:12.5px" }, "Проверяет по официальным источникам"), h("span", { style: "flex:1" }), sendB)));
  $main.replaceChildren(h("div", { class: "rg" }, h("nav", { class: "rg-side", "aria-label": "Каталог регламентов" }, h("div", { class: "rg-top" }, h("a", { class: "rg-home", href: "#/regs" }, "Регламенты"), search), list), h("div", { class: "rg-main" }, reader), chat));
  paintList(); paintReader(); loadConvs(); loadConv();
}

/* ---------- новости ---------- */
const TOPICS_SEA = [["", "Все"], ["lng", "СПГ"], ["tankers", "Танкеры"], ["containers", "Контейнеры"], ["dry", "Сухогрузы"], ["ports", "Порты"], ["arctic", "Арктика"], ["regulation", "Регулирование"]];
const TOPICS_RAIL = [["", "Все"], ["loading", "Погрузка"], ["tariff", "Тарифы"], ["containers", "Контейнеры"], ["east", "Восток"], ["border", "Погранпереходы"], ["corridors", "Коридоры"], ["rolling", "Подвижной состав"], ["ports", "Порты"]];
const TOPIC_NAME = Object.fromEntries([...TOPICS_SEA, ...TOPICS_RAIL].filter(t => t[0]));
// Картинка новости: своя (через кэш сервера) или обложка в цвете темы, если картинки нет или она не загрузилась
function newsCover(n, cls) {
  const cover = () => h("div", { class: `ncover t-${n.topic || "none"} ${cls}`, "aria-hidden": "true" },
    h("span", { class: "ncover-word" }, TOPIC_NAME[n.topic] || "Судоходство"), h("span", { class: "ncover-src" }, n.source));
  if (!n.img) return cover();
  const box = h("div", { class: `nimg ${cls}` });
  const img = h("img", { src: cq("/api/news/img/" + n.id), alt: "", loading: "lazy", decoding: "async", onerror: () => box.replaceWith(cover()), onload: () => box.classList.add("ready") });
  box.append(img);
  return box;
}
function newsTag(n) { return n.topic ? h("span", { class: "ntag t-" + n.topic }, TOPIC_NAME[n.topic]) : null; }
function newsMeta(n) { return h("div", { class: "nmeta" }, h("b", {}, n.source), h("time", {}, fmtWhen(n.published))); }
const newsLink = (n, cls, ...kids) => h("a", { class: cls, href: n.link, target: "_blank", rel: "noopener noreferrer" }, ...kids);

async function viewNews() {
  const st = { topic: "", source: "", q: "" };
  const list = h("div", { class: "nfeed" });
  const digestBox = h("div");
  const srcSel = h("select", { class: "inp", style: "width:auto", "aria-label": "Источник", onchange: e => { st.source = e.target.value; load(); } }, h("option", { value: "" }, "Все издания"));
  const q = h("input", { class: "inp nsearch", type: "search", placeholder: "Поиск по заголовкам", "aria-label": "Поиск по заголовкам", onkeydown: e => { if (e.key === "Enter") { st.q = q.value; load(); } } });
  const TOPICS = isRail() ? TOPICS_RAIL : TOPICS_SEA;
  const chips = TOPICS.map(([k, l]) => h("button", { class: (k === "" ? "on " : "") + "t-" + (k || "all"), onclick: () => { st.topic = k; chips.forEach((c, i) => c.classList.toggle("on", TOPICS[i][0] === k)); load(); } }, h("i", {}), l));
  const dbtn = h("button", { class: "btn", onclick: async () => {
    dbtn.disabled = true; digestBox.replaceChildren(h("div", { class: "digest" }, h("p", {}, "Собираю сводку…")));
    try { const d = await api("/api/news/digest", { method: "POST" }); digestBox.replaceChildren(h("div", { class: "digest" }, h("div", { class: "digest-k" }, "Сводка дня ", h("span", {}, new Date().toLocaleDateString("ru-RU", { day: "numeric", month: "long" }))), h("div", { class: "bubble", html: md(d.text) }), h("p", { class: "digest-n" }, `По ${d.count} заголовкам за последние сутки. Сводку пишет ИИ — важное проверяйте по первоисточнику.`))); refreshMe(); }
    catch (e) { digestBox.replaceChildren(h("p", { class: "err" }, e.message)); }
    dbtn.disabled = false;
  } }, "Сводка дня от ИИ");
  const stamp = h("span", {});
  $main.replaceChildren(h("div", { class: "npage" },
    h("header", { class: "nhead" }, h("div", { class: "nhead-in" },
      h("div", {}, h("h2", {}, "Новости отрасли"), h("p", {}, ct("newsP", "Морские и энергетические издания в одной ленте. "), stamp)), dbtn)),
    h("div", { class: "nbar" }, h("div", { class: "nbar-in" }, h("div", { class: "nchips", role: "toolbar", "aria-label": "Темы" }, ...chips), h("div", { class: "nfilters" }, srcSel, q))),
    h("div", { class: "nwrap" }, digestBox, list)));
  async function load() {
    list.replaceChildren(h("div", { class: "nskel" }, ...Array.from({ length: 6 }, () => h("div", {}))));
    try {
      const d = await api(`/api/news?topic=${st.topic}&source=${encodeURIComponent(st.source)}&q=${encodeURIComponent(st.q)}`);
      if (srcSel.options.length === 1) d.sources.forEach(s => srcSel.append(h("option", { value: s }, s)));
      stamp.textContent = d.last_fetch ? "Обновлено " + fmtWhen(d.last_fetch) + "." : "Обновляется каждые 30 минут.";
      const items = d.items;
      if (!items.length) return list.replaceChildren(h("div", { class: "nempty" }, h("b", {}, d.last_fetch ? "По этому фильтру новостей нет" : "Лента собирается"),
        h("p", {}, d.last_fetch ? "Попробуйте другую тему или уберите поиск." : "Первые новости появятся через пару минут.")));
      // главная — первая новость с картинкой среди свежих, рядом — следующие четыре
      const li = Math.max(0, items.slice(0, 6).findIndex(n => n.img));
      const lead = items[li], rest = items.filter((_, i) => i !== li), side = rest.slice(0, 4), feed = rest.slice(4);
      const top = h("section", { class: "ntop" },
        newsLink(lead, "nlead", newsCover(lead, "r-lead"), h("div", { class: "nlead-txt" }, newsTag(lead), h("h3", {}, lead.title), lead.summary ? h("p", {}, lead.summary) : null, newsMeta(lead))),
        h("div", { class: "nside" }, ...side.map(n => newsLink(n, "nrow", h("div", {}, newsTag(n), h("h4", {}, n.title), newsMeta(n)), newsCover(n, "r-thumb")))));
      list.replaceChildren(top, feed.length ? h("h3", { class: "nday" }, "Лента") : "",
        h("div", { class: "ngrid" }, ...feed.map(n => newsLink(n, "ncard", newsCover(n, "r-card"), h("div", { class: "ncard-txt" }, newsTag(n), h("h4", {}, n.title), n.summary ? h("p", {}, n.summary) : null, newsMeta(n))))));
    } catch (e) { list.replaceChildren(h("p", { class: "err" }, e.message)); }
  }
  load();
}

/* ---------- знания: методики и опыт сообщества ---------- */
async function viewKnowledge(tab, id) {
  const box = pageWrap(h("div", { class: "page-head" }, h("div", { class: "grow" }, h("h2", {}, "Знания"),
    h("p", {}, ct("kbP", "Методики морской логистики и опыт, которым делятся пользователи. Ассистент опирается на оба раздела.")))),
    h("div", { class: "utabs", style: "margin-bottom:24px" }, h("button", { class: tab === "kb" ? "on" : "", onclick: () => go("#/knowledge/kb") }, "Методики"),
      h("button", { class: tab === "community" ? "on" : "", onclick: () => go("#/knowledge/community") }, "Опыт сообщества")));
  if (tab === "kb") {
    if (id) {
      box.append(h("button", { class: "btn ghost small", onclick: () => go("#/knowledge/kb") }, "Все методики"));
      try {
        const r = await fetch(cq("/api/kb/" + id), { credentials: "same-origin" });
        if ((r.headers.get("content-type") || "").includes("application/json")) { const d = await r.json(); box.append(h("div", { class: "doc", style: "margin-top:14px" }, h("div", { class: "bubble", html: md(d.text) }))); }
        else { const b = await r.blob(); box.append(h("p", {}, h("a", { class: "btn", href: URL.createObjectURL(b), download: "document" }, "Скачать документ"))); }
      } catch (e) { box.append(h("div", { class: "err" }, e.message)); }
      return;
    }
    try {
      const rows = await api("/api/kb");
      box.append(rows.length ? h("div", { class: "gallery" }, ...rows.map(k => h("button", { class: "pcard", onclick: () => go("#/knowledge/kb/" + k.id) },
        h("b", {}, k.filename.replace(/\.(md|txt)$/i, "").replace(/^\d+\s*/, "")), h("small", {}, "Добавлено " + fmtDate(k.created_at)))))
        : h("p", { class: "note" }, "База пока пуста. Администратор загружает методики в админке."));
    } catch (e) { box.append(h("div", { class: "err" }, e.message)); }
    return;
  }
  if (id) {
    try {
      const p = await api("/api/posts/" + id);
      box.append(h("button", { class: "btn ghost small", onclick: () => go("#/knowledge/community") }, "Все заметки"),
        h("div", { class: "doc", style: "margin-top:14px" }, h("h2", { style: "font-size:30px" }, p.title),
          h("p", { class: "note" }, p.author + ", " + fmtDate(p.created_at), " ", ...(p.tags || "").split(",").filter(Boolean).map(t => h("span", { class: "tag" }, t.trim()))),
          h("div", { class: "bubble", html: md(p.body) }),
          (p.user_id === S.user.id || S.user.role === "admin") ? h("button", { class: "btn danger small", style: "margin-top:16px", onclick: async () => { if (!confirmDel()) return; await api("/api/posts/" + p.id, { method: "DELETE" }); go("#/knowledge/community"); } }, "Удалить") : null));
    } catch (e) { box.append(h("div", { class: "err" }, e.message)); }
    return;
  }
  const q = h("input", { class: "inp", style: "flex:1;max-width:420px", placeholder: ct("kbSearchPh", "Поиск: перевалка, ледовый класс, демерредж"), onkeydown: e => { if (e.key === "Enter") load(); } });
  const list = h("div", { class: "gallery" });
  box.append(h("div", { class: "row", style: "margin-bottom:16px" }, q, h("button", { class: "btn ghost", onclick: load }, "Найти"), h("span", { style: "flex:1" }), h("button", { class: "btn", onclick: newPost }, "Поделиться опытом")), list);
  async function load() {
    try {
      const rows = await api("/api/posts?q=" + encodeURIComponent(q.value));
      list.replaceChildren(...(rows.length ? rows.map(p => h("button", { class: "pcard", onclick: () => go("#/knowledge/community/" + p.id) },
        h("b", {}, p.title), h("small", {}, p.excerpt + "…"), h("small", { class: "when" }, p.author + ", " + fmtDate(p.created_at))))
        : [h("p", { class: "note" }, "Пока ничего нет. Поделитесь первым подходом или кейсом.")]));
    } catch (e) { toast(e.message, true); }
  }
  load();
}
function newPost() {
  const t = h("input", { class: "inp" }), tags = h("input", { class: "inp", placeholder: ct("tagsPh", "через запятую: СПГ, перевалка, лёд") }),
    b = h("textarea", { class: "inp", rows: 10, placeholder: "Подход, кейс, формула, источник. Поддерживается Markdown. Без конфиденциальных данных." });
  modal("Поделиться опытом", h("div", {}, h("label", { class: "field" }, h("span", {}, "Заголовок"), t), h("label", { class: "field" }, h("span", {}, "Текст"), b), h("label", { class: "field" }, h("span", {}, "Теги"), tags)),
    close => [h("button", { class: "btn ghost", onclick: close }, "Отмена"), h("button", { class: "btn", onclick: async () => {
      try { const r = await api("/api/posts", { method: "POST", body: { title: t.value, body: b.value, tags: tags.value } }); close(); go("#/knowledge/community/" + r.id); }
      catch (e) { toast(e.message, true); } } }, "Опубликовать")]);
}

/* ---------- кабинет ---------- */
async function viewAccount() {
  await refreshMe();
  const b = S.me.budget;
  const o = h("input", { class: "inp", type: "password", autocomplete: "current-password" }), n = h("input", { class: "inp", type: "password", autocomplete: "new-password" });
  const primary = S.user.primary_cab || "sea";
  const cabRow = c => h("label", { class: "check cabrow" }, h("input", { type: "checkbox", checked: userCabs().includes(c), disabled: c === primary, onchange: async e => {
    const on = e.target.checked;
    try {
      const r = await api("/api/me/cabinets", { method: "PUT", body: { [c]: on } });
      S.user.cabinets = r.cabinets.join(","); S.user.last_cab = r.last_cab;
      if (!userCabs().includes(S.cab)) setCab(r.last_cab);
      toast(on ? `Кабинет «${CAB_NAMES[c]}» включён — переключатель в шапке` : `Кабинет «${CAB_NAMES[c]}» скрыт, его данные сохранены`);
      renderShell(); route();
    } catch (x) { e.target.checked = !on; toast(x.message, true); } } }),
    h("span", {}, h("b", {}, CAB_NAMES[c]), c === primary ? h("small", { class: "srcn" }, "Основной кабинет, выбран при регистрации") : h("small", { class: "srcn" }, c === "rail" ? "Вагоны, тарифы, станции, перевалка ж/д–море" : "Суда, фрахт, порты, перевалка")));
  pageWrap(h("div", { class: "page-head" }, h("div", { class: "grow" }, h("h2", {}, "Аккаунт"), h("p", {}, "Логин: " + S.user.login))),
    h("div", { class: "sheet cabsheet" }, h("h3", { style: "font-size:22px;margin-bottom:6px" }, "Кабинеты"),
      h("p", { class: "note", style: "margin-top:0" }, "Кабинеты не пересекаются: у каждого свои проекты, диалоги, расследования, карта, новости и регламенты. Когда включены оба, в шапке появляется переключатель."),
      cabRow("sea"), cabRow("rail")),
    h("div", { class: "two" },
      h("div", { class: "sheet" }, h("h3", { style: "font-size:22px" }, "Лимит ИИ в этом месяце"),
        h("p", { class: "bignum" }, usd(b.spent) + " из " + usd(b.limit)),
        h("p", { class: "note" }, "Платформа бесплатна. Чтобы хватило всем, у каждого аккаунта есть месячный лимит на запросы к ИИ; он обновляется 1-го числа. Astra расходует лимит примерно в 4 раза быстрее Sol.")),
      h("div", { class: "sheet" }, h("h3", { style: "font-size:22px;margin-bottom:12px" }, "Сменить пароль"),
        h("label", { class: "field" }, h("span", {}, "Текущий"), o), h("label", { class: "field" }, h("span", {}, "Новый, от 10 символов"), n),
        h("button", { class: "btn", onclick: async () => { try { await api("/api/password", { method: "POST", body: { old: o.value, new: n.value } }); o.value = n.value = ""; toast("Пароль изменён"); } catch (e) { toast(e.message, true); } } }, "Сменить пароль"))));
}

/* ---------- админка ---------- */
function resetPw(x) {
  const p = h("input", { class: "inp", type: "text", autocomplete: "off", value: Array.from(crypto.getRandomValues(new Uint8Array(9)), b => "abcdefghjkmnpqrstuvwxyz23456789"[b % 31]).join("") + "-" + (100 + Math.floor(Math.random() * 900)) });
  modal("Новый пароль для " + x.login, h("div", {}, h("label", { class: "field" }, h("span", {}, "Пароль, не короче 10 символов. Передайте его пользователю — он сможет сменить его в кабинете."), p)),
    close => [h("button", { class: "btn ghost", onclick: close }, "Отмена"), h("button", { class: "btn", onclick: async () => {
      try { await api("/api/admin/users/" + x.id, { method: "PUT", body: { new_password: p.value } }); close(); toast("Пароль обновлён"); } catch (e) { toast(e.message, true); } } }, "Установить")]);
}
function renameUser(x) {
  const inp = h("input", { class: "inp", value: x.login, autocomplete: "off" });
  modal("Новый логин для " + x.login, h("div", {}, h("label", { class: "field" }, h("span", {}, "Латиница, цифры, точка, дефис, 3–32 символа. Логин виден другим как автор опубликованных проектов."), inp)),
    close => [h("button", { class: "btn ghost", onclick: close }, "Отмена"), h("button", { class: "btn", onclick: async () => {
      try { await api("/api/admin/users/" + x.id, { method: "PUT", body: { new_login: inp.value } }); close(); toast("Логин изменён"); viewAdmin(); } catch (e) { toast(e.message, true); } } }, "Сохранить")]);
}
async function viewAdmin() {
  const box = pageWrap(h("div", { class: "page-head" }, h("div", { class: "grow" }, h("h2", {}, "Админка"), h("p", {}, "Ключи сервисов, лимиты расходов, пользователи, база методик и источники новостей."))));
  let s; try { s = await api("/api/admin/settings"); } catch (e) { box.append(h("div", { class: "err" }, e.message)); return; }
  const key = h("input", { class: "inp", type: "password", autocomplete: "off", placeholder: s.openai_key_set ? `Ключ задан (…${s.openai_key_tail}). Введите новый, чтобы заменить` : "sk-…" });
  const aisKey = h("input", { class: "inp", type: "password", autocomplete: "off", placeholder: s.aisstream_key_set ? "Ключ задан. Введите новый, чтобы заменить" : "Ключ aisstream.io (бесплатно)" });
  const ul = h("input", { class: "inp", type: "number", step: "0.5", min: "0", value: s.user_monthly_limit_usd });
  const gl = h("input", { class: "inp", type: "number", step: "1", min: "0", value: s.global_monthly_limit_usd });
  const reg = h("input", { type: "checkbox", checked: s.registration_open });
  const feeds = h("textarea", { class: "inp", rows: 7, style: "font-size:14px" }, (s.news_feeds || []).map(f => f[0] + " | " + f[1]).join("\n"));
  const feedsRail = h("textarea", { class: "inp", rows: 4, style: "font-size:14px" }, (s.news_feeds_rail || []).map(f => f[0] + " | " + f[1]).join("\n"));
  const parseFeeds = el => el.value.split("\n").map(l => l.split("|").map(x => x.trim())).filter(x => x.length === 2 && x[1]);
  const testOut = h("span", { class: "note" });
  const bwId = h("input", { class: "inp", autocomplete: "off", value: s.bw_client_id || "", placeholder: "например, you@example.com:lotsman" });
  const bwSecret = h("input", { class: "inp", type: "password", autocomplete: "off", placeholder: s.bw_secret_set ? "Задан. Введите новый, чтобы заменить" : "secret из личного кабинета BarentsWatch" });
  const vfKey = h("input", { class: "inp", type: "password", autocomplete: "off", placeholder: s.vf_key_set ? "Ключ задан. Введите новый, чтобы заменить" : "userkey VesselFinder API" });
  const vfLim = h("input", { class: "inp", type: "number", min: 0, step: 100, value: s.vf_month_limit });
  const fq = h("input", { class: "inp", type: "number", min: 0, max: 1000, value: s.fleet_default_quota });
  const mrow = k => { const m = s.models[k], f = {}; const inp = (n, w = 90) => f[n] = h("input", { value: m[n], style: `width:${w}px` });
    return [h("tr", {}, h("td", {}, k), h("td", {}, inp("id", 150)), h("td", {}, inp("in", 64)), h("td", {}, inp("cached", 64)), h("td", {}, inp("out", 64))), f]; };
  const [rs, fs] = mrow("sol"), [ra, fa] = mrow("astra");
  const SRCN = { digitraffic: "Digitraffic", kystverket: "Kystverket", aisstream: "aisstream.io" };
  const aisSt = s.ais_status ? `судов в базе ${nf(s.ais_status.vessels || 0)}; ` + Object.entries(s.ais_status.sources || {}).map(([k, v]) => `${SRCN[k] || k} — ${v.ok ? "работает" : "нет связи" + (v.error ? " (" + v.error + ")" : "")}`).join(", ") : "собирается";
  const save = async () => {
    try {
      await api("/api/admin/settings", { method: "PUT", body: { openai_key: key.value || null, aisstream_key: aisKey.value || null,
        bw_client_id: bwId.value.trim(), bw_secret: bwSecret.value || null, vf_key: vfKey.value || null, vf_month_limit: +vfLim.value, fleet_default_quota: +fq.value,
        user_monthly_limit_usd: +ul.value, global_monthly_limit_usd: +gl.value, registration_open: reg.checked,
        news_feeds: parseFeeds(feeds), news_feeds_rail: parseFeeds(feedsRail),
        models: { sol: { ...s.models.sol, id: fs.id.value, in: +fs.in.value, cached: +fs.cached.value, out: +fs.out.value }, astra: { ...s.models.astra, id: fa.id.value, in: +fa.in.value, cached: +fa.cached.value, out: +fa.out.value } } } });
      toast("Сохранено"); refreshMe(); viewAdmin();
    } catch (e) { toast(e.message, true); }
  };
  box.append(h("div", { class: "two" },
    h("div", { class: "sheet" }, h("h3", { style: "font-size:22px;margin-bottom:12px" }, "ИИ и лимиты"),
      h("label", { class: "field" }, h("span", {}, "API-ключ OpenAI. Хранится зашифрованным, наружу не отдаётся"), key),
      h("div", { class: "two", style: "gap:12px" }, h("label", { class: "field" }, h("span", {}, "Лимит на пользователя, $/мес"), ul), h("label", { class: "field" }, h("span", {}, "Общий лимит, $/мес"), gl)),
      h("label", { class: "row", style: "margin-bottom:12px" }, reg, "Открытая регистрация"),
      h("p", { class: "note" }, `Израсходовано в этом месяце: ${usd(s.spent_month)}. Поставьте и жёсткий лимит в кабинете OpenAI (Billing → Limits).`),
      h("div", { class: "row" }, h("button", { class: "btn", onclick: save }, "Сохранить"),
        h("button", { class: "btn ghost", onclick: async () => { testOut.textContent = "Проверяю…"; const r = await api("/api/admin/test", { method: "POST" }); testOut.textContent = r.ok ? "✅ Работает: " + r.answer : "❌ " + r.error; } }, "Проверить связь с OpenAI"), testOut)),
    h("div", { class: "sheet" }, h("h3", { style: "font-size:22px;margin-bottom:12px" }, "Карта и новости"),
      h("p", { class: "note", style: "margin-top:0" }, "Живые суда. Статус: " + aisSt),
      h("label", { class: "field" }, h("span", {}, "BarentsWatch (Норвегия, бесплатно): client_id"), bwId),
      h("label", { class: "field" }, h("span", {}, "BarentsWatch: client secret. Хранится зашифрованным"), bwSecret),
      h("label", { class: "field" }, h("span", {}, "aisstream.io (если ключ уже есть; новые не выдают)"), aisKey),
      h("label", { class: "field" }, h("span", {}, "Новости кабинета «Море» (RSS), по одному в строке: Название | адрес"), feeds),
      h("label", { class: "field" }, h("span", {}, "Новости кабинета «Ж/д» (RSS), в том же формате"), feedsRail),
      h("div", { class: "row" }, h("button", { class: "btn", onclick: save }, "Сохранить"),
        h("button", { class: "btn ghost", onclick: async () => { const r = await api("/api/admin/news/refresh", { method: "POST" }); toast("Лента обновлена, обработано записей: " + r.added); } }, "Обновить ленту сейчас")))));
  const vb = s.vf_balance, vs = s.vf_status;
  box.append(h("div", { class: "section-title" }, "Платное отслеживание судов"),
    h("div", { class: "sheet" },
      h("p", { class: "note", style: "margin-top:0" }, "Суда из «Моих флотов» пользователей, которых нет в открытых данных, запрашиваются у VesselFinder (1 кредит за позицию, береговые станции). Кредиты покупаются у VesselFinder пакетами. Прежде чем показывать данные пользователям, проверьте условия лицензии VesselFinder."),
      h("div", { class: "two", style: "gap:12px" }, h("label", { class: "field" }, h("span", {}, "Ключ VesselFinder API"), vfKey), h("label", { class: "field" }, h("span", {}, "Предел кредитов в месяц"), vfLim)),
      h("label", { class: "field", style: "max-width:320px" }, h("span", {}, "Судов на пользователя по умолчанию (0 — функция выключена)"), fq),
      h("p", { class: "note" }, `Отслеживается судов: ${s.fleet_total}. Потрачено в этом месяце: ${nf(s.vf_used.credits)} кр.` + (vb ? (vb.error ? ` Баланс: ошибка (${vb.error}).` : ` Остаток у VesselFinder: ${nf(vb.CREDITS)} кр.`) : "") + (vs ? ` Последний опрос: ${vs.ok ? "успешно" : "ошибка — " + vs.error}, ${fmtWhen(vs.at)}.` : "")),
      h("button", { class: "btn", onclick: save }, "Сохранить")));
  box.append(h("div", { class: "section-title" }, "Модели и цены, $ за 1 млн токенов"),
    h("div", { class: "sheet" }, h("table", { class: "list" }, h("tr", {}, h("th", {}, ""), h("th", {}, "ID модели"), h("th", {}, "Вход"), h("th", {}, "Кэш"), h("th", {}, "Выход")), rs, ra),
      h("p", { class: "note", style: "margin-bottom:0" }, "Цены нужны для учёта лимитов. Когда выйдут новые модели, достаточно поменять ID и цены и нажать «Сохранить» выше.")));
  const kbList = h("div"), kbFile = h("input", { type: "file", multiple: true, accept: ".md,.txt,.pdf,.docx,.json,.csv" }), kbSt = h("span", { class: "note" });
  box.append(h("div", { class: "section-title" }, `База методик кабинета «${CAB_NAMES[S.cab]}»`),
    h("div", { class: "sheet" }, h("div", { class: "row" }, kbFile, h("button", { class: "btn", onclick: async () => {
      for (const f of kbFile.files) { kbSt.textContent = "Загружаю " + f.name + "…"; const fd = new FormData(); fd.append("file", f);
        try { await api("/api/admin/kb?domain=" + S.cab, { method: "POST", body: fd }); } catch (e) { toast(f.name + ": " + e.message, true); } }
      kbSt.textContent = "Готово"; kbFile.value = ""; loadKb(); } }, "Загрузить"), kbSt), h("div", { style: "margin-top:12px" }, kbList)));
  async function loadKb() {
    const rows = await api("/api/kb");
    kbList.replaceChildren(rows.length ? h("table", { class: "list" }, h("tr", {}, h("th", {}, "Документ"), h("th", {}, "Размер"), h("th", {}, "")),
      ...rows.map(k => h("tr", {}, h("td", {}, k.filename), h("td", {}, Math.round(k.size / 1024) + " КБ"),
        h("td", {}, h("button", { class: "btn danger small", onclick: async () => { if (!confirmDel()) return; await api("/api/admin/kb/" + k.id, { method: "DELETE" }); loadKb(); } }, "Удалить")))))
      : h("p", { class: "note" }, "Документов пока нет."));
  }
  loadKb();
  const rf = { cat: h("select", { class: "inp" }, ...Object.entries((REGS || (REGS = await api("/api/regs"))).cats).map(([k, n]) => h("option", { value: k }, n))),
    title: h("input", { class: "inp", placeholder: "Название документа" }), issuer: h("input", { class: "inp", placeholder: "Кто принял (IMO, Минтранс, порт…)" }),
    ref: h("input", { class: "inp", placeholder: "Номер и дата" }), url: h("input", { class: "inp", placeholder: "https://… официальный источник" }),
    tags: h("input", { class: "inp", placeholder: "Теги через запятую" }), summary: h("textarea", { class: "inp", rows: 3, placeholder: "Суть своими словами: что регулирует и кому важно" }) };
  box.append(h("div", { class: "section-title" }, `Регламенты кабинета «${CAB_NAMES[S.cab]}»: добавить документ`),
    h("div", { class: "sheet" }, h("div", { class: "two", style: "gap:10px" }, rf.cat, rf.title, rf.issuer, rf.ref, rf.url, rf.tags), h("div", { style: "margin-top:10px" }, rf.summary),
      h("p", { class: "note" }, "Указывайте ссылку на официальный источник. Полные тексты, защищённые авторским правом (IMO, BIMCO), не загружайте — достаточно ссылки и пересказа. Файлы для поиска юристом загружайте в «Базу методик» выше."),
      h("button", { class: "btn", onclick: async () => { try { await api("/api/admin/regs", { method: "POST", body: { ...Object.fromEntries(Object.entries(rf).map(([k, el]) => [k, el.value || null])), domain: S.cab } }); REGS = null; toast("Документ добавлен в каталог"); viewAdmin(); } catch (e) { toast(e.message, true); } } }, "Добавить в каталог")));
  const users = await api("/api/admin/users");
  box.append(h("div", { class: "section-title" }, "Пользователи"),
    h("table", { class: "list" }, h("tr", {}, h("th", {}, "Логин"), h("th", {}, "Роль"), h("th", {}, "Расход за месяц"), h("th", {}, "Свой лимит, $"), h("th", {}, "Судов"), h("th", {}, "Кабинеты"), h("th", {}, "")),
      ...users.map(x => { const lim = h("input", { type: "number", step: "0.5", placeholder: "общий", value: x.monthly_limit_usd ?? "" });
        const fql = h("input", { type: "number", min: 0, max: 1000, placeholder: "общий", value: x.fleet_quota ?? "" });
        const xc = String(x.cabinets || "sea").split(","), xp = x.primary_cab || "sea";
        const cb = Object.fromEntries(Object.keys(CAB_NAMES).map(c => [c, h("input", { type: "checkbox", checked: xc.includes(c), disabled: c === xp, title: c === xp ? "Основной кабинет" : "" })]));
        const cabCell = h("div", { class: "row", style: "gap:10px;flex-wrap:nowrap" }, ...Object.keys(CAB_NAMES).map(c => h("label", { class: "row", style: "gap:4px;flex-wrap:nowrap" }, cb[c], CAB_NAMES[c] + (c === xp ? "*" : ""))));
        return h("tr", {}, h("td", {}, x.login), h("td", {}, x.role === "admin" ? "админ" : "пользователь"), h("td", {}, usd(x.spent_month)), h("td", {}, lim), h("td", {}, fql), h("td", {}, cabCell),
          h("td", {}, h("div", { class: "row" },
            h("button", { class: "btn ghost small", onclick: async () => { await api("/api/admin/users/" + x.id, { method: "PUT", body: { monthly_limit_usd: lim.value === "" ? -1 : +lim.value, fleet_quota: fql.value === "" ? -1 : +fql.value, cabinets: Object.keys(cb).filter(c => cb[c].checked) } }); toast("Сохранено"); } }, "Сохранить"),
            h("button", { class: "btn ghost small", onclick: () => renameUser(x) }, "Сменить логин"),
            h("button", { class: "btn ghost small", onclick: () => resetPw(x) }, "Новый пароль"),
            x.id !== S.user.id ? h("button", { class: "btn ghost small", onclick: async () => { await api("/api/admin/users/" + x.id, { method: "PUT", body: { disabled: !x.disabled } }); viewAdmin(); } }, x.disabled ? "Разблокировать" : "Заблокировать") : null))); })));
  const usage = await api("/api/admin/usage");
  if (usage.length) box.append(h("div", { class: "section-title" }, "Расход за месяц"),
    h("table", { class: "list" }, h("tr", {}, h("th", {}, "День"), h("th", {}, "Модель"), h("th", {}, "Тип"), h("th", {}, "Запросов"), h("th", {}, "Сумма")),
      ...usage.map(r => h("tr", {}, h("td", {}, r.day), h("td", {}, r.model), h("td", {}, r.kind), h("td", {}, r.n), h("td", {}, usd(r.cost))))));
}

boot();
