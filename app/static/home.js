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
  const pulse = h("div", { class: "pulse", hidden: true });
  const start = [
    ["plus", "Новый проект", "Шаблон, код и превью", () => newProjectDialog()],
    ["upload", "Загрузить данные", "Таблицы без ИИ", () => { go("#/data"); setTimeout(() => document.getElementById("dataFile")?.click(), 250); }],
    ["scen", "Сценарии", "Расследование и штабная игра", () => go("#/scen")],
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
      pulse,
      h("div", { class: "homegrid" },
        h("section", {}, h("div", { class: "section-title" }, "Продолжить"), recent),
        h("section", {}, h("div", { class: "section-title" }, "Новости", h("a", { class: "more", href: "#/news" }, "Вся лента")), news))));
  $main.replaceChildren(page);
  routesMap(mapbg, [35, 40], window.innerWidth > 900 ? 2.6 : 1.5, false);
  const [pr, ds, bd, cv, gm] = await Promise.all([api("/api/programs").catch(() => null), api("/api/data").catch(() => []),
    api("/api/boards").catch(() => []), api("/api/conversations").catch(() => []), api("/api/games").catch(() => [])]);
  const items = [
    ...(pr?.mine || []).map(p => ({ ic: "tools", t: p.title, s: "Проект", ts: p.updated_at, href: "#/tools/u" + p.id })),
    ...ds.map(d => ({ ic: "data", t: d.name, s: `Таблица, ${nf(d.rows)} строк`, ts: d.updated_at, href: "#/data/" + d.id })),
    ...bd.map(b => ({ ic: "scen", t: b.title, s: "Расследование", ts: b.updated_at, href: "#/scen/" + b.id })),
    ...gm.map(g => ({ ic: "dice", t: g.title, s: g.status === "done" ? "Штабная игра, завершена" : `Штабная игра, ход ${g.turn} из ${g.horizon}` + (g.risk ? `, срыв ${Math.round(g.risk.pf * 100)}%` : ""), ts: g.updated_at, href: "#/scen/g" + g.id })),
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
  api("/api/news/pulse").then(p => paintPulse(pulse, p)).catch(() => {});
  if (matchMedia("(min-width: 900px)").matches) ta.focus();
}

/* Пульс ленты: что пишут чаще обычного. Неделя против среднего за четыре предыдущие недели. */
function paintPulse(box, p) {
  if (!p || p.total.week < 15) return;          // мало новостей — сравнение ничего не скажет
  const change = x => x.norm >= 1 ? x.week / x.norm - 1 : null;
  const tag = x => { const c = change(x); if (c == null) return x.week >= 3 ? h("span", { class: "pc up" }, "новое") : h("span", { class: "pc" });
    const pct = Math.round(c * 100); return h("span", { class: "pc " + (pct >= 25 ? "up" : pct <= -25 ? "down" : "") }, (pct > 0 ? "+" : pct < 0 ? "−" : "") + Math.abs(pct) + "%"); };
  const score = x => (change(x) ?? (x.week >= 3 ? 1 : -1));
  const topics = p.topics.filter(t => t.week + t.norm >= 2).sort((a, b) => score(b) - score(a)).slice(0, 5);
  const mx = Math.max(1, ...topics.map(t => Math.max(t.week, t.norm)));
  const spark = days => { const m = Math.max(1, ...days); const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 90 22"); svg.setAttribute("class", "spark"); svg.setAttribute("aria-hidden", "true");
    days.forEach((v, i) => { if (!v) return; const r = document.createElementNS("http://www.w3.org/2000/svg", "rect"); const hh = Math.max(1.5, v / m * 20);
      r.setAttribute("x", i * 3); r.setAttribute("y", 22 - hh); r.setAttribute("width", 2.2); r.setAttribute("height", hh); if (i >= days.length - 7) r.setAttribute("class", "wk"); svg.append(r); });
    return svg; };
  const places = p.places.filter(x => x.week + x.norm > 0).sort((a, b) => b.week - a.week).slice(0, 5);
  box.hidden = false;
  box.replaceChildren(
    h("section", { class: "pcard" }, h("div", { class: "section-title" }, "Темы недели", h("small", {}, "к средней неделе месяца")),
      ...topics.map(t => h("button", { class: "prow", onclick: () => { S.newsPreset = { topic: t.key }; go("#/news"); } },
        h("span", { class: "pn" }, TOPIC_NAME[t.key] || t.key),
        h("span", { class: "pbar", title: `${t.week} за неделю, в среднем ${nf(t.norm, 1)}` }, h("span", { style: `width:${t.week / mx * 100}%` }), h("i", { style: `left:${t.norm / mx * 100}%` })),
        h("b", {}, t.week), tag(t)))),
    places.length ? h("section", { class: "pcard" }, h("div", { class: "section-title" }, isRail() ? "Погранпереходы и порты" : "Узкие места", h("small", {}, "упоминания за 30 дней")),
      ...places.map(x => h("button", { class: "prow", onclick: () => { S.newsPreset = { place: x.name }; go("#/news"); } },
        h("span", { class: "pn" }, x.name), spark(x.days), h("b", {}, x.week), tag(x)))) : null);
}
