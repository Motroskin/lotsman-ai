"use strict";
/* Лоцман — проекты: список, создание из шаблона, рабочее место с кодом, превью и версиями. */

const SBX = { tab: "all", q: "" };
const PW = { off: null };

/* Редактор кода подгружается только когда нужен (~600 КБ) */
let cmLoading = null;
function loadCM() {
  if (window.CM) return Promise.resolve(window.CM);
  if (!cmLoading) cmLoading = new Promise((res, rej) => {
    const s = h("script", { src: "/static/vendor/codemirror.js?v=1" });
    s.onload = () => res(window.CM); s.onerror = () => rej(new Error("Не загрузился редактор кода"));
    document.head.append(s);
  });
  return cmLoading;
}
async function codeEditor(parent, doc, { lang = "html", readOnly = false, onChange, onSave } = {}) {
  const CM = await loadCM();
  const langExt = { html: CM.html, python: CM.python, js: CM.javascript, css: CM.css }[lang];
  const ext = [CM.basicSetup, CM.highlight, CM.EditorView.lineWrapping,
    CM.keymap.of([CM.indentWithTab, { key: "Mod-s", preventDefault: true, run: () => { onSave?.(); return true; } }]),
    CM.EditorState.readOnly.of(readOnly),
    CM.EditorView.updateListener.of(u => { if (u.docChanged) onChange?.(u.state.doc.toString()); })];
  if (langExt) ext.push(langExt());
  const view = new CM.EditorView({ doc, extensions: ext, parent });
  return { view, get: () => view.state.doc.toString(), set: t => view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: t } }) };
}

function sbxPreview(kind, id, title, v) {
  const box = h("div", { class: "sbx-shot" });
  const fr = toolFrame(kind, id, title, { preview: true, v });
  box.append(fr, h("div", { class: "sbx-glass" }));
  const fit = () => { const w = box.clientWidth || 360; fr.style.transform = `scale(${w / 1280})`; };
  requestAnimationFrame(fit); new ResizeObserver(fit).observe(box);
  return box;
}

async function newProjectDialog() {
  let tpls = [];
  try { tpls = await api("/api/programs-templates"); } catch (e) { return toast(e.message, true); }
  let pick = tpls[0]?.slug || "blank";
  const name = h("input", { class: "inp", value: "", placeholder: "Например: Оборот танкера под план", maxlength: 120 });
  const grid = h("div", { class: "tplgrid", role: "radiogroup", "aria-label": "Шаблон" }, ...tpls.map(t => h("button", { type: "button", role: "radio",
    class: t.slug === pick ? "on" : "", "aria-checked": String(t.slug === pick),
    onclick: e => { pick = t.slug; [...grid.children].forEach(b => { const on = b === e.currentTarget; b.classList.toggle("on", on); b.setAttribute("aria-checked", String(on)); }); } },
    h("b", {}, t.title), h("small", {}, t.desc))));
  const create = async close => {
    try {
      const r = await api("/api/programs", { method: "POST", body: { title: name.value.trim() || tpls.find(t => t.slug === pick)?.title || "Новый проект", template: pick } });
      close(); go(`#/tools/u${r.id}/code`);
    } catch (e) { toast(e.message, true); }
  };
  modal("Новый проект", h("div", { class: "newproj" },
    h("label", { class: "field" }, h("span", {}, "Название"), name),
    h("div", { class: "field" }, h("span", {}, "С чего начать"), grid),
    h("p", { class: "note" }, "Откроется редактор кода с живым превью. Можно править самому или попросить ассистента. ",
      h("button", { class: "link", onclick: () => { document.querySelector(".modal-bg")?.remove(); askToChatPrefill("Нужна программа: "); } }, "Описать задачу словами"))),
  close => [h("button", { class: "btn ghost", onclick: close }, "Отмена"), h("button", { class: "btn amber", onclick: () => create(close) }, "Создать")]);
  setTimeout(() => name.focus(), 30);
  name.addEventListener("keydown", e => { if (e.key === "Enter") document.querySelector(".modal .btn.amber")?.click(); });
}

async function viewTools() {
  const listBox = h("div", { class: "sbx-grid" });
  const search = h("input", { class: "inp search", type: "search", placeholder: "Найти проект", value: SBX.q, "aria-label": "Поиск по проектам",
    oninput: e => { SBX.q = e.target.value.toLowerCase(); paint(); } });
  const TABS = [["all", "Все"], ["mine", "Мои"], ["shared", "Библиотека"], ["builtin", "Базовые"]];
  const tabs = h("div", { class: "seg", role: "tablist" }, ...TABS.map(([k, l]) => h("button", { class: SBX.tab === k ? "on" : "", "data-k": k, role: "tab",
    onclick: () => { SBX.tab = k; [...tabs.children].forEach(b => b.classList.toggle("on", b.dataset.k === k)); paint(); } }, l)));
  pageWrap(pageHead("Проекты", "Приборы и расчёты: базовые, ваши и из библиотеки.",
      h("button", { class: "btn ghost", onclick: () => askToChatPrefill("Нужна программа: ") }, icon("sparkle"), "С ассистентом"),
      h("button", { class: "btn amber", onclick: newProjectDialog }, icon("plus"), "Новый проект")),
    h("div", { class: "toolbar" }, tabs, h("span", { class: "grow" }), search), listBox);
  let d;
  try { d = await api("/api/programs"); } catch (e) { listBox.replaceChildren(h("p", { class: "err" }, e.message)); return; }
  const all = [
    ...d.mine.map(p => ({ g: "mine", kind: "u", id: p.id, v: Math.round(p.updated_at), title: p.title, desc: p.description, meta: (p.shared ? "Опубликован, " : "") + "изменён " + fmtDate(p.updated_at) })),
    ...d.shared.map(p => ({ g: "shared", kind: "u", id: p.id, v: Math.round(p.updated_at), title: p.title, desc: p.description, meta: "Автор: " + p.author })),
    ...d.builtin.map(b => ({ g: "builtin", kind: "b", id: b.slug, title: b.title, desc: b.description, meta: "Базовый" })),
  ];
  function paint() {
    const q = SBX.q.trim();
    const rows = all.filter(x => (SBX.tab === "all" || x.g === SBX.tab) && (!q || (x.title + " " + (x.desc || "")).toLowerCase().includes(q)));
    const tiles = rows.map(x => h("a", { class: "sbx-tile", href: `#/tools/${x.kind}${x.id}` },
      sbxPreview(x.kind, x.id, x.title, x.v),
      h("div", { class: "sbx-cap" }, h("b", {}, x.title), h("p", {}, (x.desc || "").slice(0, 140)), h("small", { class: "tag-" + x.g }, x.meta))));
    const blank = h("button", { class: "sbx-tile sbx-new", onclick: newProjectDialog },
      h("div", { class: "sbx-shot sbx-blank" }, icon("plus")),
      h("div", { class: "sbx-cap" }, h("b", {}, "Новый проект"), h("p", {}, "Из шаблона, с кодом и живым превью. Или попросите ассистента.")));
    listBox.replaceChildren(...(SBX.tab === "all" || SBX.tab === "mine") && !q ? [blank] : [], ...tiles);
    if (!rows.length && (q || SBX.tab !== "mine")) listBox.append(h("p", { class: "muted" }, q ? "По этому запросу проектов нет." : "Здесь пока пусто."));
  }
  paint();
}

/* ---------- рабочее место проекта ---------- */
async function viewProject(ref, tab = "run") {
  const kind = ref[0], id = ref.slice(1);
  let p = null, title = BUILTIN_NAMES[id] || "Прибор", desc = "";
  if (kind === "u") {
    try { p = await api("/api/programs/" + id); } catch (e) { toast(e.message, true); return go("#/tools"); }
    title = p.title; desc = p.description || "";
  } else {
    try { const d = await api("/api/programs"); const b = d.builtin.find(x => x.slug === id); if (!b) return go("#/tools"); title = b.title; desc = b.description || ""; } catch (_) {}
  }
  const own = !!(p && p.own), tool = kind + id;
  const TABS = [["run", "Прибор", "play"], ["code", own ? "Код" : "Код (чтение)", "code"], ...(own ? [["versions", "Версии", "hist"]] : []), ["about", "О проекте", "file"]];
  if (!TABS.some(t => t[0] === tab)) tab = "run";
  const body = h("div", { class: "pw-body" });
  const tabsEl = h("nav", { class: "pw-tabs", role: "tablist" }, ...TABS.map(([k, l, ic]) => h("a", { href: `#/tools/${ref}/${k}`, role: "tab",
    class: k === tab ? "on" : "", "aria-selected": String(k === tab) }, icon(ic), l)));
  const actions = [];
  if (own) actions.push(h("button", { class: "btn amber", onclick: () => { S.tool = { kind, id: String(id) }; S.toolMax = false; S.drawerTab = "tools"; go("#/chat"); } }, icon("sparkle"), "Доработать с ИИ"));
  else if (p) actions.push(h("button", { class: "btn amber", onclick: async () => { const r = await api(`/api/programs/${p.id}/copy`, { method: "POST" }); toast("Копия в ваших проектах"); go("#/tools/u" + r.id); } }, icon("copy"), "Скопировать себе"));
  else actions.push(h("button", { class: "btn amber", onclick: async () => { const r = await api(`/api/builtin/${id}/copy`, { method: "POST" }); toast("Своя версия создана — можно править код"); go(`#/tools/u${r.id}/code`); } }, icon("copy"), "Сделать свою версию"));
  actions.push(h("a", { class: "iconbtn", title: "Открыть в отдельной вкладке", "aria-label": "Открыть в отдельной вкладке", href: cq(kind === "b" ? "/run/builtin/" + id : "/run/program/" + id), target: "_blank", rel: "noopener" }, icon("ext")));
  const head = h("header", { class: "pw-head" },
    h("a", { class: "iconbtn", href: "#/tools", title: "К проектам", "aria-label": "К проектам" }, icon("back")),
    h("div", { class: "grow" }, h("h1", {}, title), h("small", {}, p ? (own ? (p.shared ? "Ваш, опубликован в библиотеке" : "Ваш, виден только вам") : "Автор: " + p.author) + ", изменён " + fmtDate(p.updated_at) : "Базовый прибор Лоцмана")),
    h("div", { class: "row" }, ...actions));
  $main.replaceChildren(h("div", { class: "pw" }, head, tabsEl, body));

  if (tab === "run") {
    body.append(h("div", { class: "pw-frame" }, toolFrame(kind, id, title, { v: p ? Math.round(p.updated_at) : 1 })));
  } else if (tab === "code") {
    await codeTab(body, { kind, id, p, own, title });
  } else if (tab === "versions") {
    await versionsTab(body, p);
  } else {
    aboutTab(body, { kind, id, p, own, title, desc, tool });
  }
}

async function codeTab(body, { kind, id, p, own, title }) {
  let html = p ? p.html : "";
  if (!p) { try { html = (await api(`/api/builtin/${id}/source`)).html; } catch (e) { body.append(h("p", { class: "err" }, e.message)); return; } }
  let saved = html, dirty = false, auto = true, timer = null, seq = 0;
  const status = h("span", { class: "pw-status" }, own ? "Сохранено" : "Только чтение");
  const frameBox = h("div", { class: "pw-preview" });
  const edBox = h("div", { class: "pw-editor" }, h("div", { class: "muted pad" }, "Загружаю редактор…"));
  const setStatus = (t, cls = "") => { status.textContent = t; status.className = "pw-status " + cls; };
  async function preview(code) {
    const my = ++seq;
    try {
      const r = await api("/api/programs-preview", { method: "POST", body: { html: code } });
      if (my !== seq) return;
      const fr = h("iframe", { src: cq(r.url), title: "Превью", sandbox: "allow-scripts allow-downloads allow-modals", "data-tool": kind + id, "data-title": title });
      frameBox.replaceChildren(fr);
    } catch (e) { setStatus(e.message, "bad"); }
  }
  async function save() {
    if (!own || !dirty) return;
    const code = ed.get();
    setStatus("Сохраняю…");
    try { await api("/api/programs/" + p.id, { method: "PUT", body: { html: code } }); saved = code; dirty = false; setStatus("Сохранено", "ok"); }
    catch (e) { setStatus("Не сохранено: " + e.message, "bad"); }
  }
  const autoBox = h("label", { class: "check small", title: "Обновлять превью через секунду после правки" },
    h("input", { type: "checkbox", checked: true, onchange: e => { auto = e.target.checked; } }), "Живое превью");
  const bar = h("div", { class: "pw-bar" },
    own ? h("button", { class: "btn small", onclick: save, title: "Ctrl+S" }, icon("save"), "Сохранить") : null,
    h("button", { class: "btn ghost small", onclick: () => preview(ed.get()), title: "Показать код в превью" }, icon("play"), "Запустить"),
    autoBox, status, h("span", { class: "grow" }),
    h("button", { class: "btn ghost small", onclick: () => download(safeName(title) + ".html", ed.get(), "text/html") }, icon("dl"), "HTML"),
    h("button", { class: "btn ghost small", onclick: sdkHelp }, "Справка по Lotsman SDK"));
  body.append(h("div", { class: "pw-code" }, bar, h("div", { class: "pw-split" }, edBox, frameBox)));
  let ed;
  try {
    edBox.replaceChildren();
    ed = await codeEditor(edBox, html, { lang: "html", readOnly: !own, onSave: save,
      onChange: code => { dirty = code !== saved; if (own) setStatus(dirty ? "Есть несохранённые правки" : "Сохранено", dirty ? "warn" : "ok");
        clearTimeout(timer); if (auto) timer = setTimeout(() => preview(code), 900); } });
  } catch (e) { edBox.replaceChildren(h("p", { class: "err pad" }, e.message)); return; }
  preview(html);
  const before = e => { if (dirty) { e.preventDefault(); e.returnValue = ""; } };
  window.addEventListener("beforeunload", before);
  PW.off = () => { window.removeEventListener("beforeunload", before); clearTimeout(timer); if (dirty && own) { api("/api/programs/" + p.id, { method: "PUT", body: { html: ed.get() } }).then(() => toast("Правки кода сохранены")).catch(() => {}); } };
}

function sdkHelp() {
  const ex = `// Таблицы пользователя из «Данных» (с его разрешения; в ИИ не уходят)
const tables = await Lotsman.data.list();        // [{name, rows, columns}]
const t = await Lotsman.data.get("Рейсы 2026");   // {columns:[{name,type}], rows:[[...]]}
const objs = await Lotsman.data.objects("Рейсы 2026"); // [{Судно: "...", ...}]
await Lotsman.data.save("Итог", [{Порт: "Мурманск", Т: 120}]); // новая таблица

// Запомнить введённые значения между запусками
const s = await Lotsman.state.load();
await Lotsman.state.save({ speed: 17 });

// Выгрузка
Lotsman.download("итог.csv", Lotsman.csv(rows, ["A", "B"]), "text/csv");
Lotsman.fmt(1234.5, 1);  // "1 234,5"`;
  modal("Lotsman SDK", h("div", {}, h("p", { class: "note", style: "margin-top:0" }, "Программа работает в изолированной рамке без интернета. С платформой она общается только через объект Lotsman, он подключён автоматически. Библиотеки можно брать с cdn.jsdelivr.net и cdnjs.cloudflare.com."),
    h("pre", { class: "code" }, ex)), close => [h("button", { class: "btn ghost", onclick: () => { navigator.clipboard?.writeText(ex); toast("Пример скопирован"); } }, "Скопировать"), h("button", { class: "btn", onclick: close }, "Понятно")]);
}

async function versionsTab(body, p) {
  let rows = [];
  try { rows = await api(`/api/programs/${p.id}/versions`); } catch (e) { body.append(h("p", { class: "err" }, e.message)); return; }
  if (!rows.length) { body.append(emptyState("hist", "Версий пока нет", "Перед каждой доработкой с ИИ и перед правкой кода Лоцман сохраняет прошлую версию. Сюда можно будет вернуться.")); return; }
  const view = h("div", { class: "ver-view" }, h("p", { class: "muted pad" }, "Выберите версию слева, чтобы посмотреть её код."));
  const list = h("div", { class: "ver-list" }, h("div", { class: "ver-item cur" }, h("b", {}, "Текущая"), h("small", {}, fmtWhen(p.updated_at))),
    ...rows.map(v => h("button", { class: "ver-item", onclick: async e => {
      list.querySelectorAll(".ver-item").forEach(b => b.classList.toggle("on", b === e.currentTarget));
      const full = await api(`/api/programs/${p.id}/versions/${v.id}`);
      const box = h("div", { class: "ver-code" });
      view.replaceChildren(h("div", { class: "pw-bar" }, h("b", {}, v.note || "Версия"), h("small", { class: "muted" }, new Date(v.created_at * 1000).toLocaleString("ru-RU")), h("span", { class: "grow" }),
        h("button", { class: "btn amber small", onclick: async () => {
          if (!(await ask("Восстановить версию?", "Текущий код тоже сохранится в истории — к нему можно будет вернуться.", "Восстановить", false))) return;
          await api(`/api/programs/${p.id}/versions/${v.id}/restore`, { method: "POST" }); toast("Версия восстановлена"); go(`#/tools/u${p.id}/run`); } }, icon("hist"), "Восстановить")), box);
      codeEditor(box, full.html, { readOnly: true }).catch(() => box.append(h("pre", { class: "code" }, full.html)));
    } }, h("b", {}, v.note || "Версия"), h("small", {}, fmtWhen(v.created_at) + ", " + nf(v.size / 1024, 0) + " КБ"))));
  body.append(h("div", { class: "ver" }, list, view));
}

function aboutTab(body, { kind, id, p, own, title, desc, tool }) {
  const blocks = [];
  if (own) {
    const t = h("input", { class: "inp", value: p.title, maxlength: 120 }), d = h("textarea", { class: "inp", rows: 5 }, p.description || "");
    const sh = h("input", { type: "checkbox", checked: !!p.shared });
    blocks.push(h("section", { class: "sheet" }, h("h3", {}, "Описание"),
      h("label", { class: "field" }, h("span", {}, "Название"), t),
      h("label", { class: "field" }, h("span", {}, "Что делает и как считает"), d),
      h("label", { class: "check" }, sh, "Опубликовать в библиотеке кабинета — коллеги смогут открыть и скопировать"),
      h("div", { class: "row" }, h("button", { class: "btn", onclick: async () => {
        await api("/api/programs/" + p.id, { method: "PUT", body: { title: t.value.trim() || p.title, description: d.value, shared: sh.checked } });
        toast("Сохранено"); go(`#/tools/u${p.id}/about`); } }, "Сохранить"))));
  } else if (desc) blocks.push(h("section", { class: "sheet" }, h("h3", {}, "Описание"), h("p", { class: "pre" }, desc)));
  const grantRow = h("div", { class: "row" });
  const paintGrant = () => grantRow.replaceChildren(granted(tool)
    ? h("span", { class: "okline" }, icon("shield"), "Проекту разрешён доступ к вашим таблицам")
    : h("span", { class: "muted" }, "Доступа к таблицам нет. Проект спросит разрешение, когда оно понадобится."),
    granted(tool) ? h("button", { class: "btn ghost small", onclick: () => { setGrant(tool, false); paintGrant(); toast("Доступ отозван"); } }, "Отозвать") : null);
  paintGrant();
  blocks.push(h("section", { class: "sheet" }, h("h3", {}, "Данные и изоляция"),
    h("p", { class: "note" }, "Проект работает в изолированной рамке: без интернета и без доступа к Лоцману. Таблицы из «Данных» и сохранённые значения он получает только через окно Лоцмана, и только с вашего разрешения."), grantRow,
    h("div", { class: "row" }, h("button", { class: "btn ghost small", onclick: async () => {
      if (!(await ask("Сбросить сохранённые значения?", "Проект откроется со значениями по умолчанию.", "Сбросить"))) return;
      await api("/api/tool-state/" + tool, { method: "PUT", body: { data: null } }); toast("Сброшено"); } }, "Сбросить сохранённые значения"))));
  if (p) blocks.push(h("section", { class: "sheet" }, h("h3", {}, "Файл"), h("div", { class: "row" },
    h("button", { class: "btn ghost", onclick: () => exportProject(p) }, icon("dl"), "Выгрузить"),
    own ? h("button", { class: "btn danger", onclick: async () => {
      if (!(await ask("Удалить проект?", `«${p.title}» и его версии будут удалены безвозвратно.`))) return;
      await api("/api/programs/" + p.id, { method: "DELETE" }); toast("Проект удалён"); go("#/tools"); } }, icon("trash"), "Удалить") : null)));
  body.append(h("div", { class: "wrap narrow" }, ...blocks));
}
