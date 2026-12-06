"use strict";
/* Лоцман — главная: спросить, начать, продолжить. */

async function viewHome() {
  const ta = h("textarea", { rows: 1, placeholder: ct("homePh", "Например: сколько судов нужно под 15 млн т в год с перевалкой в Мурманске?"), "aria-label": "Задача для Лоцмана",
    oninput: autoGrow, onkeydown: e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); go1(); } } });
  const go1 = () => { const t = ta.value.trim(); if (t) askToChat(t); else ta.focus(); };
  const mapbg = h("div", { class: "mapbg", "aria-hidden": "true" });
  const hour = new Date().getHours();
  const hello = hour < 5 ? "Доброй ночи" : hour < 12 ? "Доброе утро" : hour < 18 ? "Добрый день" : "Добрый вечер";
  const recent = h("div", { class: "recent" }, h("p", { class: "muted pad" }, "Загружаю…"));
  const news = h("div", { class: "lines" });
  const start = [
    ["plus", "Новый проект", "Шаблон, код и превью", () => newProjectDialog()],
    ["upload", "Загрузить данные", "Таблицы без ИИ", () => { go("#/data"); setTimeout(() => document.getElementById("dataFile")?.click(), 250); }],
    ["scen", "Расследование", "Улики, версии, вывод", () => go("#/scen")],
    ["map", "Карта", isRail() ? "Пути и перевалки" : "Терминалы, суда, маршруты", () => go("#/map")],
  ];
  const aiOff = !S.me.ai_ready;
  const page = h("div", { class: "page home" },
    h("section", { class: "hero" }, mapbg, h("div", { class: "shade" }),
      h("div", { class: "inner" },
        h("p", { class: "hello" }, `${hello}, ${S.user.login}`),
        h("h1", {}, "Какую задачу решаем?"),
        h("div", { class: "ask" }, ta, h("button", { class: "send", "aria-label": "Спросить", onclick: go1 }, icon("send"))),
        aiOff ? h("p", { class: "hint" }, S.user.role === "admin" ? h("a", { href: "#/admin" }, "Подключите ИИ в админке") : "ИИ ещё не подключён администратором", ". Данные, проекты и код работают и без него.")
          : h("div", { class: "ideas" }, ...ct("ideas", IDEAS).map(([t, q]) => h("button", { onclick: () => { ta.value = q; autoGrow.call(ta); ta.focus(); } }, t))))),
    h("div", { class: "wrap" },
      h("div", { class: "starts" }, ...start.map(([ic, t, s, fn]) => h("button", { class: "start", onclick: fn }, h("span", { class: "si" }, icon(ic)), h("span", {}, h("b", {}, t), h("small", {}, s))))),
      h("div", { class: "homegrid" },
        h("section", {}, h("div", { class: "section-title" }, "Продолжить"), recent),
        h("section", {}, h("div", { class: "section-title" }, "Новости", h("a", { class: "more", href: "#/news" }, "Вся лента")), news))));
  $main.replaceChildren(page);
  routesMap(mapbg, [35, 40], window.innerWidth > 900 ? 2.6 : 1.5, false);
  const [pr, ds, bd, cv] = await Promise.all([api("/api/programs").catch(() => null), api("/api/data").catch(() => []),
    api("/api/boards").catch(() => []), api("/api/conversations").catch(() => [])]);
  const items = [
    ...(pr?.mine || []).map(p => ({ ic: "tools", t: p.title, s: "Проект", ts: p.updated_at, href: "#/tools/u" + p.id })),
    ...ds.map(d => ({ ic: "data", t: d.name, s: `Таблица, ${nf(d.rows)} строк`, ts: d.updated_at, href: "#/data/" + d.id })),
    ...bd.map(b => ({ ic: "scen", t: b.title, s: "Расследование", ts: b.updated_at, href: "#/scen/" + b.id })),
    ...cv.map(c => ({ ic: "chat", t: c.title, s: "Диалог", ts: c.updated_at, href: "#/chat/" + c.id })),
  ].sort((a, b) => b.ts - a.ts).slice(0, 8);
  if (items.length) {
    recent.replaceChildren(h("div", { class: "lines" }, ...items.map(x => h("a", { href: x.href, class: "rline" },
      h("span", { class: "ri" }, icon(x.ic)), h("span", { class: "grow" }, h("b", {}, x.t), h("small", {}, x.s)), h("time", {}, fmtWhen(x.ts))))));
  } else {
    const base = (pr?.builtin || []).slice(0, 3);
    recent.replaceChildren(h("div", { class: "firststeps" },
      h("p", {}, "Здесь появятся ваши проекты, таблицы, расследования и диалоги. Для начала можно открыть готовый прибор:"),
      h("div", { class: "lines" }, ...base.map(b => h("a", { href: "#/tools/b" + b.slug, class: "rline" }, h("span", { class: "ri" }, icon("tools")),
        h("span", { class: "grow" }, h("b", {}, b.title), h("small", {}, (b.description || "").slice(0, 90))))))));
  }
  api("/api/news?topic=&source=&q=").then(d => news.replaceChildren(...(d.items.length ? d.items.slice(0, 5).map(n => h("a", { href: n.link, target: "_blank", rel: "noopener noreferrer" },
    n.title, h("small", {}, n.source + ", " + fmtWhen(n.published)))) : [h("p", { class: "note" }, "Лента собирается.")]))).catch(() => {});
  if (matchMedia("(min-width: 900px)").matches) ta.focus();
}
