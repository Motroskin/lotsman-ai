"use strict";
/* Лоцман — «Данные»: таблицы пользователя без ИИ. Хранятся и обрабатываются только на сервере Лоцмана. */

const TYPE_RU = { number: "число", date: "дата", text: "текст" };
const TYPE_IC = { number: "#", date: "◷", text: "Аа" };
function kb(n) { return n > 1048576 ? nf(n / 1048576, 1) + " МБ" : nf(Math.max(1, n / 1024), 0) + " КБ"; }
function cellText(v, type) {
  if (v == null) return "";
  if (type === "number" && typeof v === "number") return v.toLocaleString("ru-RU", { maximumFractionDigits: 6 });
  return String(v);
}
function privacyLine() {
  return h("div", { class: "privacy" }, icon("lock"),
    h("span", {}, h("b", {}, "Только на сервере Лоцмана. "), "Таблицы не передаются ИИ и внешним сервисам. Их видите вы и ваши проекты — с вашего разрешения."));
}

async function uploadData(files, after) {
  for (const f of files) {
    const fd = new FormData(); fd.append("file", f);
    const t = toast(`Загружаю «${f.name}»…`);
    try { const r = await api("/api/data", { method: "POST", body: fd }); toast(r.ids.length > 1 ? `«${f.name}»: ${r.ids.length} листа` : `«${f.name}» загружен`); after?.(r.ids); }
    catch (e) { toast(`«${f.name}»: ${e.message}`, true); }
    t?.remove?.();
  }
}

async function viewData() {
  const fileIn = h("input", { type: "file", id: "dataFile", multiple: true, hidden: true, accept: ".csv,.tsv,.txt,.xlsx,.xlsm,.json",
    onchange: e => uploadData([...e.target.files], ids => { if (e.target.files.length === 1 && ids.length === 1) go("#/data/" + ids[0]); else viewData(); }) });
  const listBox = h("div", {});
  const wrap = pageWrap(pageHead("Данные", null, h("button", { class: "btn amber", onclick: () => fileIn.click() }, icon("upload"), "Загрузить файл")),
    fileIn, privacyLine(), listBox);
  let rows = [];
  try { rows = await api("/api/data"); } catch (e) { listBox.append(h("p", { class: "err" }, e.message)); return; }
  const drop = h("div", { class: "dropzone" + (rows.length ? " slim" : ""), tabindex: "0", role: "button", "aria-label": "Загрузить файлы",
    onclick: () => fileIn.click(), onkeydown: e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileIn.click(); } } },
    icon("upload"), h("b", {}, rows.length ? "Перетащите сюда ещё файлы" : "Перетащите CSV, Excel или JSON"),
    h("span", {}, "до 30 МБ, до 300 000 строк. Каждый лист Excel станет отдельной таблицей."));
  ["dragenter", "dragover"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", e => uploadData([...e.dataTransfer.files], () => viewData()));
  if (!rows.length) {
    listBox.append(drop, h("div", { class: "howgrid" },
      h("div", {}, h("b", {}, "Смотрите и фильтруйте"), h("p", {}, "Сортировка, поиск, фильтры по столбцам, сводка по каждому столбцу.")),
      h("div", {}, h("b", {}, "Считайте на Python"), h("p", {}, "pandas, numpy, scipy и графики — на сервере Лоцмана, без интернета и без ИИ.")),
      h("div", {}, h("b", {}, "Подключайте к проектам"), h("p", {}, "Проекты читают таблицы через Lotsman SDK, только с вашего разрешения."))));
    return;
  }
  const tbl = h("table", { class: "dtable list" },
    h("thead", {}, h("tr", {}, h("th", {}, "Таблица"), h("th", { class: "n" }, "Строк"), h("th", { class: "n" }, "Столбцов"), h("th", { class: "n" }, "Размер"), h("th", {}, "Изменена"), h("th", {}))),
    h("tbody", {}, ...rows.map(r => h("tr", { class: "click", onclick: e => { if (!e.target.closest("button,a")) go("#/data/" + r.id); } },
      h("td", {}, h("a", { href: "#/data/" + r.id, class: "strong" }, r.name), r.filename && r.filename !== r.name ? h("small", { class: "muted block" }, r.filename) : null),
      h("td", { class: "n" }, nf(r.rows)), h("td", { class: "n" }, nf(r.cols)), h("td", { class: "n" }, kb(r.size || 0)), h("td", {}, fmtWhen(r.updated_at)),
      h("td", { class: "acts" },
        h("a", { class: "iconbtn", title: "Скачать CSV", "aria-label": "Скачать CSV", href: cq(`/api/data/${r.id}/download?fmt=csv`) }, icon("dl")),
        h("button", { class: "iconbtn", title: "Удалить", "aria-label": "Удалить таблицу", onclick: async () => {
          if (!(await ask("Удалить таблицу?", `«${r.name}» будет удалена с сервера безвозвратно.`))) return;
          await api("/api/data/" + r.id, { method: "DELETE" }); toast("Таблица удалена"); viewData(); } }, icon("trash")))))));
  listBox.append(h("div", { class: "sheet flush" }, tbl), drop);
}

/* ---------- одна таблица ---------- */
const DV = { tab: "table" };
async function viewDataset(id) {
  let meta;
  try { meta = (await api(`/api/data/${id}?limit=1`)).dataset; } catch (e) { toast(e.message, true); return go("#/data"); }
  const st = { offset: 0, limit: 100, q: "", sort: null, desc: false, filters: {} };
  const body = h("div", { class: "dv-body" });
  const tabs = [["table", "Таблица", "table"], ["stats", "Сводка", "chart"], ["py", "Python", "code"]];
  const tabsEl = h("nav", { class: "pw-tabs", role: "tablist" }, ...tabs.map(([k, l, ic]) => h("button", { class: k === DV.tab ? "on" : "", role: "tab", "aria-selected": String(k === DV.tab),
    onclick: () => { DV.tab = k; [...tabsEl.children].forEach((b, i) => { b.classList.toggle("on", tabs[i][0] === k); b.setAttribute("aria-selected", String(tabs[i][0] === k)); }); paintTab(); } }, icon(ic), l)));
  const nameEl = h("h1", { contenteditable: "plaintext-only", spellcheck: "false", title: "Нажмите, чтобы переименовать",
    onkeydown: e => { if (e.key === "Enter") { e.preventDefault(); e.target.blur(); } },
    onblur: async e => { const v = e.target.textContent.trim(); if (v && v !== meta.name) { await api("/api/data/" + id, { method: "PUT", body: { name: v } }); meta.name = v; toast("Переименовано"); } else e.target.textContent = meta.name; } }, meta.name);
  const dl = h("div", { class: "usermenu" });
  const dlMenu = h("div", { class: "menu", hidden: true }, ...[["csv", "CSV (Excel, разделитель ;)"], ["xlsx", "Excel .xlsx"], ["json", "JSON"]].map(([f, l]) =>
    h("a", { href: cq(`/api/data/${id}/download?fmt=${f}`), onclick: () => { dlMenu.hidden = true; } }, l)));
  dl.append(h("button", { class: "btn ghost", onclick: e => { e.stopPropagation(); dlMenu.hidden = !dlMenu.hidden; } }, icon("dl"), "Скачать"), dlMenu);
  document.addEventListener("click", () => { dlMenu.hidden = true; }, { once: false });
  $main.replaceChildren(h("div", { class: "pw dv" },
    h("header", { class: "pw-head" }, h("a", { class: "iconbtn", href: "#/data", title: "К данным", "aria-label": "К данным" }, icon("back")),
      h("div", { class: "grow" }, nameEl, h("small", {}, `${nf(meta.rows)} строк, ${meta.cols} столбцов`, meta.filename ? `, из файла ${meta.filename}` : "")),
      h("span", { class: "lockchip", title: "Таблица хранится только на сервере Лоцмана и не передаётся ИИ" }, icon("lock"), "Без ИИ"),
      dl, h("button", { class: "iconbtn", title: "Удалить таблицу", "aria-label": "Удалить таблицу", onclick: async () => {
        if (!(await ask("Удалить таблицу?", `«${meta.name}» будет удалена с сервера безвозвратно.`))) return;
        await api("/api/data/" + id, { method: "DELETE" }); toast("Таблица удалена"); go("#/data"); } }, icon("trash"))),
    tabsEl, body));
  function paintTab() { body.replaceChildren(); if (DV.tab === "table") tableTab(); else if (DV.tab === "stats") statsTab(); else pyTab(); }

  /* --- таблица: сортировка, поиск, фильтры, страницы --- */
  function tableTab() {
    const grid = h("div", { class: "dgrid" }), info = h("span", { class: "muted" }), chips = h("div", { class: "chips" });
    const search = h("input", { class: "inp search", type: "search", placeholder: "Поиск по всем столбцам", value: st.q, "aria-label": "Поиск по таблице" });
    let timer;
    search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { st.q = search.value.trim(); st.offset = 0; load(); }, 250); });
    const prev = h("button", { class: "iconbtn", "aria-label": "Предыдущая страница", onclick: () => { st.offset = Math.max(0, st.offset - st.limit); load(); } }, icon("back"));
    const next = h("button", { class: "iconbtn flip", "aria-label": "Следующая страница", onclick: () => { st.offset += st.limit; load(); } }, icon("back"));
    body.append(h("div", { class: "toolbar" }, search, chips, h("span", { class: "grow" }), info, prev, next), h("div", { class: "sheet flush scrollx" }, grid));
    async function load() {
      const f = Object.entries(st.filters).map(([col, v]) => ({ col: +col, ...v }));
      const qs = new URLSearchParams({ offset: st.offset, limit: st.limit, q: st.q, desc: st.desc, f: JSON.stringify(f) });
      if (st.sort != null) qs.set("sort", st.sort);
      let d;
      try { d = await api(`/api/data/${id}?` + qs); } catch (e) { grid.replaceChildren(h("p", { class: "err pad" }, e.message)); return; }
      info.textContent = d.total ? `${nf(d.offset + 1)}–${nf(Math.min(d.total, d.offset + d.rows.length))} из ${nf(d.total)}` + (d.total !== d.all ? ` (всего ${nf(d.all)})` : "") : "Нет строк";
      prev.disabled = d.offset <= 0; next.disabled = d.offset + d.rows.length >= d.total;
      chips.replaceChildren(...Object.entries(st.filters).map(([col, v]) => h("button", { class: "chip on", title: "Убрать фильтр",
        onclick: () => { delete st.filters[col]; st.offset = 0; load(); } },
        d.columns[col].name + ": " + [v.text ? `«${v.text}»` : "", v.min !== "" && v.min != null ? "от " + v.min : "", v.max !== "" && v.max != null ? "до " + v.max : ""].filter(Boolean).join(" "), " ✕")));
      const th = d.columns.map((c, j) => h("th", { class: c.type === "number" ? "n" : "", title: `${c.name}: ${TYPE_RU[c.type]}. Нажмите для сортировки и фильтра` },
        h("button", { class: "thbtn", onclick: e => colMenu(e.currentTarget, j, c) },
          h("i", { class: "ty" }, TYPE_IC[c.type]), h("span", {}, c.name), st.sort === j ? h("i", { class: "sorted" }, st.desc ? "↓" : "↑") : null, st.filters[j] ? h("i", { class: "filtered" }, "●") : null)));
      grid.replaceChildren(h("table", { class: "dtable" }, h("thead", {}, h("tr", {}, h("th", { class: "rn" }, "№"), ...th)),
        h("tbody", {}, ...d.rows.map((r, i) => h("tr", {}, h("td", { class: "rn" }, nf(d.offset + i + 1)),
          ...r.map((v, j) => h("td", { class: (d.columns[j].type === "number" ? "n" : "") + (v == null ? " nil" : "") }, cellText(v, d.columns[j].type))))))));
      if (!d.rows.length) grid.append(h("p", { class: "muted pad" }, "По этим условиям строк нет."));
    }
    function colMenu(btn, j, c) {
      document.querySelectorAll(".colmenu").forEach(m => m.remove());
      const f = st.filters[j] || {};
      const txt = h("input", { class: "inp", placeholder: "Содержит…", value: f.text || "" });
      const lo = h("input", { class: "inp", type: c.type === "date" ? "date" : "number", step: "any", placeholder: "от", value: f.min ?? "" });
      const hi = h("input", { class: "inp", type: c.type === "date" ? "date" : "number", step: "any", placeholder: "до", value: f.max ?? "" });
      const apply = () => { const v = { text: txt.value.trim(), min: lo.value, max: hi.value }; if (!v.text && v.min === "" && v.max === "") delete st.filters[j]; else st.filters[j] = v; st.offset = 0; m.remove(); load(); };
      const m = h("div", { class: "colmenu menu" },
        h("button", { onclick: () => { st.sort = j; st.desc = false; m.remove(); load(); } }, "Сортировать по возрастанию"),
        h("button", { onclick: () => { st.sort = j; st.desc = true; m.remove(); load(); } }, "Сортировать по убыванию"),
        st.sort === j ? h("button", { onclick: () => { st.sort = null; m.remove(); load(); } }, "Без сортировки") : null,
        h("hr"), h("div", { class: "pad-s" }, c.type === "text" ? txt : h("div", { class: "two-s" }, lo, hi),
          h("div", { class: "row", style: "margin-top:8px" }, h("button", { class: "btn small", onclick: apply }, "Фильтровать"),
            st.filters[j] ? h("button", { class: "btn ghost small", onclick: () => { delete st.filters[j]; m.remove(); load(); } }, "Сбросить") : null)));
      [txt, lo, hi].forEach(x => x.addEventListener("keydown", e => { if (e.key === "Enter") apply(); }));
      const r = btn.getBoundingClientRect();
      m.style.cssText = `position:fixed;top:${r.bottom + 4}px;left:${Math.min(r.left, innerWidth - 270)}px;width:260px;z-index:3000`;
      document.body.append(m);
      setTimeout(() => (c.type === "text" ? txt : lo).focus(), 20);
      const off = e => { if (!m.contains(e.target)) { m.remove(); document.removeEventListener("mousedown", off); } };
      setTimeout(() => document.addEventListener("mousedown", off), 0);
    }
    load();
  }

  /* --- сводка по столбцам --- */
  async function statsTab() {
    body.append(h("p", { class: "muted pad" }, "Считаю…"));
    let s;
    try { s = await api(`/api/data/${id}/stats`); } catch (e) { body.replaceChildren(h("p", { class: "err" }, e.message)); return; }
    const card = c => {
      const fill = c.filled / Math.max(1, c.filled + c.empty) * 100;
      const kv = (k, v) => h("div", { class: "kv" }, h("span", {}, k), h("b", {}, v));
      const parts = [h("div", { class: "sc-head" }, h("i", { class: "ty" }, TYPE_IC[c.type]), h("b", {}, c.name), h("small", {}, TYPE_RU[c.type])),
        h("div", { class: "fillbar", title: `Заполнено ${nf(fill, 0)} %` }, h("i", { style: `width:${fill}%` })),
        h("small", { class: "muted" }, `Заполнено ${nf(c.filled)} из ${nf(c.filled + c.empty)}`)];
      if (c.type === "number" && c.hist) {
        const mx = Math.max(...c.hist, 1);
        parts.push(h("div", { class: "hist", html: `<svg viewBox="0 0 160 40" preserveAspectRatio="none">${c.hist.map((v, i) => `<rect x="${i * 10 + 1}" y="${40 - v / mx * 38}" width="8" height="${v / mx * 38}" rx="1"/>`).join("")}</svg>` }),
          kv("Мин", cellText(c.min, "number")), kv("Макс", cellText(c.max, "number")), kv("Среднее", nf(c.mean, 3)), kv("Медиана", cellText(c.median, "number")),
          kv("Сумма", nf(c.sum, 2)), kv("Ст. откл.", nf(c.std, 3)));
      } else if (c.type === "date" && c.min) parts.push(kv("С", c.min), kv("По", c.max));
      else if (c.top) parts.push(kv("Разных значений", nf(c.unique)), h("div", { class: "tops" }, ...c.top.map(([v, n]) => h("div", {}, h("span", {}, v), h("b", {}, nf(n))))));
      return h("div", { class: "scard" }, ...parts);
    };
    body.replaceChildren(h("div", { class: "sgrid" }, ...s.columns.map(card)));
  }

  /* --- Python на сервере, без ИИ --- */
  async function pyTab() {
    const KEY = "lotsman.py." + S.cab + "." + id;
    const varName = meta.name.replace(/"/g, '\\"');
    const firstNum = (meta.columns.find(c => c.type === "number") || {}).name;
    const sample = `# Таблицы из «Данных» доступны через table("название"). Интернета и ИИ здесь нет.
df = table("${varName}")
print(df.shape)
print(df.head(10))
${firstNum ? `\n# Пример: описательная статистика и график\nprint(df["${firstNum.replace(/"/g, '\\"')}"].describe())\nax = df["${firstNum.replace(/"/g, '\\"')}"].plot(kind="hist", bins=20, title="${firstNum.replace(/"/g, '\\"')}")\nplt.savefig("гистограмма.png", bbox_inches="tight")\n` : ""}
# Результат можно сохранить как новую таблицу:
# save_table(df.head(100), "первые 100")
`;
    let code; try { code = localStorage.getItem(KEY) || sample; } catch (_) { code = sample; }
    let all = [];
    try { all = await api("/api/data"); } catch (_) {}
    const picked = new Set([id]);
    const chipsEl = h("div", { class: "chips" });
    const paintChips = () => chipsEl.replaceChildren(h("span", { class: "muted" }, "Таблицы в расчёте:"),
      ...all.map(d => h("button", { class: "chip" + (picked.has(d.id) ? " on" : ""), title: picked.has(d.id) ? "Убрать из расчёта" : "Добавить в расчёт",
        onclick: () => { if (d.id === id) return; picked.has(d.id) ? picked.delete(d.id) : picked.add(d.id); paintChips(); } }, d.name)));
    paintChips();
    const out = h("div", { class: "py-out" }, h("p", { class: "muted" }, "Нажмите «Выполнить» или Ctrl+Enter. Расчёт идёт на сервере Лоцмана до 90 секунд."));
    const runBtn = h("button", { class: "btn amber", onclick: () => run() }, icon("play"), "Выполнить");
    const edBox = h("div", { class: "py-editor" });
    body.append(h("div", { class: "toolbar" }, runBtn, h("small", { class: "muted" }, "Ctrl+Enter"), h("span", { class: "grow" }),
      h("button", { class: "btn ghost small", onclick: () => { ed.set(sample); } }, "Пример заново")), chipsEl,
      h("div", { class: "py" }, edBox, out));
    let ed;
    async function run() {
      const src = ed.get();
      try { localStorage.setItem(KEY, src); } catch (_) {}
      runBtn.disabled = true; out.replaceChildren(h("p", { class: "muted" }, "Считаю на сервере…"));
      let r;
      try { r = await api("/api/data/run", { method: "POST", body: { code: src, datasets: [...picked] } }); }
      catch (e) { out.replaceChildren(h("p", { class: "err" }, e.message)); runBtn.disabled = false; return; }
      runBtn.disabled = false;
      const parts = [h("div", { class: "py-meta " + (r.ok ? "ok" : "bad") }, r.ok ? "Готово" : "Ошибка", r.seconds != null ? `, ${nf(r.seconds, 2)} с` : "")];
      if (r.stdout) parts.push(h("pre", { class: "code" }, r.stdout));
      if (r.stderr) parts.push(h("pre", { class: "code err" }, r.stderr));
      for (const f of r.files || []) {
        const url = cq("/api/file/" + encodeURIComponent(f.name));
        if (/\.(png|jpe?g|svg)$/i.test(f.filename)) parts.push(h("figure", { class: "py-img" }, h("img", { src: url, alt: f.filename }), h("figcaption", {}, h("a", { href: url, download: f.filename }, f.filename))));
        else parts.push(h("div", { class: "py-file" }, icon("file"), h("a", { href: url, download: f.filename }, f.filename),
          /\.(csv|xlsx|json)$/i.test(f.filename) ? h("button", { class: "btn ghost small", onclick: async ev => {
            try { const rr = await api("/api/data/import-file", { method: "POST", body: { file: f.name } }); ev.target.replaceWith(h("a", { class: "btn ghost small", href: "#/data/" + rr.ids[0] }, "Открыть таблицу")); toast("Добавлено в «Данные»"); }
            catch (e) { toast(e.message, true); } } }, icon("plus"), "Добавить в «Данные»") : null));
      }
      if (parts.length === 1) parts.push(h("p", { class: "muted" }, "Код выполнился без вывода. Используйте print(), plt.savefig() или save_table()."));
      out.replaceChildren(...parts);
    }
    try {
      ed = await codeEditor(edBox, code, { lang: "python", onSave: () => run() });
      ed.view.dom.addEventListener("keydown", e => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); run(); } });
    } catch (e) { edBox.append(h("p", { class: "err" }, e.message)); }
  }
  paintTab();
}
