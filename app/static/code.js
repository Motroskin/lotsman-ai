"use strict";
/* Лоцман — «Код системы» (администратор): исходники платформы для чтения и инструкции ИИ для правки. */

const LANG_BY_EXT = { py: "python", js: "js", html: "html", css: "css", json: "js", svg: "html" };
async function viewCode(path) {
  const tab = path === "prompts" || path.startsWith("prompts/") ? "prompts" : "src";
  const tabsEl = h("nav", { class: "pw-tabs" },
    h("a", { href: "#/code", class: tab === "src" ? "on" : "" }, icon("folder"), "Исходники"),
    h("a", { href: "#/code/prompts", class: tab === "prompts" ? "on" : "" }, icon("sparkle"), "Инструкции ИИ"));
  const body = h("div", { class: "pw-body" });
  $main.replaceChildren(h("div", { class: "pw" },
    h("header", { class: "pw-head" }, h("div", { class: "grow" }, h("h1", {}, "Код системы"),
      h("small", {}, "Исходники доступны для чтения, правки — через репозиторий. Инструкции ИИ можно менять здесь."))),
    tabsEl, body));
  if (tab === "prompts") return promptsTab(body, path.split("/")[1]);

  let files = [];
  try { files = await api("/api/admin/source"); } catch (e) { body.append(h("p", { class: "err" }, e.message)); return; }
  const cur = path || "app/main.py";
  const filter = h("input", { class: "inp search", type: "search", placeholder: "Файл…", "aria-label": "Фильтр файлов" });
  const tree = h("div", { class: "ftree" });
  const view = h("div", { class: "fview" });
  const paintTree = () => {
    const q = filter.value.trim().toLowerCase();
    const groups = {};
    files.filter(f => !q || f.path.toLowerCase().includes(q)).forEach(f => { const d = f.path.includes("/") ? f.path.slice(0, f.path.lastIndexOf("/")) : "."; (groups[d] ||= []).push(f); });
    tree.replaceChildren(...Object.entries(groups).sort().map(([d, fs]) => h("div", { class: "fgroup" }, h("div", { class: "fdir" }, icon("folder"), d),
      ...fs.map(f => h("a", { class: "ffile" + (f.path === cur ? " on" : ""), href: "#/code/" + f.path }, f.path.split("/").pop(), h("small", {}, kb(f.size)))))));
  };
  filter.addEventListener("input", paintTree);
  paintTree();
  body.append(h("div", { class: "codeview" }, h("aside", {}, filter, tree), view));
  try {
    const f = await api("/api/admin/source/file?path=" + encodeURIComponent(cur));
    const box = h("div", { class: "fcode" });
    view.replaceChildren(h("div", { class: "pw-bar" }, icon("file"), h("b", {}, f.path), h("small", { class: "muted" }, nf(f.text.split("\n").length) + " строк"), h("span", { class: "grow" }),
      h("button", { class: "btn ghost small", onclick: () => { navigator.clipboard?.writeText(f.text); toast("Скопировано"); } }, icon("copy"), "Скопировать")), box);
    await codeEditor(box, f.text, { lang: LANG_BY_EXT[cur.split(".").pop()] || "", readOnly: true });
  } catch (e) { view.replaceChildren(h("p", { class: "err pad" }, e.message)); }
}

async function promptsTab(body, key) {
  let list = [];
  try { list = await api("/api/admin/prompts"); } catch (e) { body.append(h("p", { class: "err" }, e.message)); return; }
  key = key || list[0]?.key;
  const p = list.find(x => x.key === key) || list[0];
  const side = h("aside", {}, ...list.map(x => h("a", { class: "ffile" + (x.key === p.key ? " on" : ""), href: "#/code/prompts/" + x.key },
    x.title, x.override ? h("small", { class: "warnc" }, "изменена") : h("small", {}, "исходная"))));
  const box = h("div", { class: "fcode" });
  const status = h("span", { class: "pw-status" }, p.override ? "Действует ваша редакция" : "Действует исходная из кода");
  let ed;
  const view = h("div", { class: "fview" }, h("div", { class: "pw-bar" }, h("b", {}, p.title), status, h("span", { class: "grow" }),
    p.override ? h("button", { class: "btn ghost small", onclick: async () => {
      if (!(await ask("Вернуть исходную инструкцию?", "Ваша редакция будет удалена.", "Вернуть"))) return;
      await api("/api/admin/prompts/" + p.key, { method: "PUT", body: { text: null } }); toast("Исходная инструкция восстановлена"); viewCode("prompts/" + p.key); } }, "Вернуть исходную") : null,
    h("button", { class: "btn amber small", onclick: async () => {
      await api("/api/admin/prompts/" + p.key, { method: "PUT", body: { text: ed.get() } }); toast("Инструкция сохранена — действует для новых диалогов"); viewCode("prompts/" + p.key); } }, icon("save"), "Сохранить")),
    h("p", { class: "note pad" }, "Изменение действует сразу для новых диалогов этого кабинета. Исходная инструкция остаётся в коде — к ней можно вернуться."), box);
  body.append(h("div", { class: "codeview" }, side, view));
  ed = await codeEditor(box, p.override || p.default, { lang: "", onSave: () => view.querySelector(".btn.amber").click() });
}
