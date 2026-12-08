"use strict";
/* «А ты знал?» — журнал расследований. Отдельная редакция: Детектив, Журналист и Ева.
   Своя память и свой бюджет; с остальным Лоцманом не связана. Читают все, заказывает администратор. */

const AJ = { timer: 0, last: 0 };
const AJ_PHASES = ["brief", "study", "model", "field", "check", "write", "review", "done"];
const AJ_PH = { brief: "Постановка", study: "Учёба", model: "Модели", field: "Поле", check: "Сверка", write: "Текст", review: "Редактура", done: "Выпуск" };
const AJ_WHO = { detective: ["Детектив", "Д"], journalist: ["Журналист", "Ж"], eva: ["Ева", "Е"], system: ["Редакция", "·"] };
const AJ_STATUS = { queued: "в очереди", active: "в работе", done: "выпущено", failed: "сбой", stopped: "остановлено" };
Object.assign(ICONS, {
  quill: '<path d="M20 4c-6 0-11 4.5-12.5 11L6 20"/><path d="M20 4c0 6-4 10-9.5 11"/><path d="M8.5 15.5 12 12"/>',
});

function ajFill(el, ...kids) { el.replaceChildren(...kids.flat().filter(k => k != null && k !== false)); return el; }
function ajStop() { clearInterval(AJ.timer); AJ.timer = 0; }

function ajMast(sub) {
  return h("header", { class: "aj-mast" },
    h("a", { class: "aj-logo", href: "#/journal" }, "А ты знал?"),
    h("p", {}, sub || "Журнал расследований. Детектив и Журналист не верят статьям — они верят физике и математике."));
}

function ajPhaseTrack(phase, status) {
  const i = AJ_PHASES.indexOf(phase);
  return h("ol", { class: "aj-track" + (status === "failed" || status === "stopped" ? " halted" : ""), "aria-label": "Этап: " + AJ_PH[phase] },
    ...AJ_PHASES.map((p, j) => h("li", { class: j < i || phase === "done" ? "past" : j === i ? "now" : "" }, AJ_PH[p])));
}

function ajMark(html) {
  return html.replace(/\[(факт|расчёт|версия)\]/gi, (m, w) => `<span class="aj-lbl l-${w.toLowerCase() === "факт" ? "fact" : w.toLowerCase() === "расчёт" ? "calc" : "ver"}">${w.toLowerCase()}</span>`);
}

/* ---------- главная журнала ---------- */
async function viewJournal() {
  ajStop();
  const box = pageWrap();
  box.classList.add("aj");
  let d;
  try { d = await api("/api/aj"); } catch (e) { return box.append(ajMast(), h("p", { class: "err" }, e.message)); }
  const B = d.budget;
  const order = d.admin ? ajOrderBox(d) : null;
  const active = d.cases.filter(c => c.status === "active" || c.status === "queued");
  const past = d.cases.filter(c => !(c.status === "active" || c.status === "queued"));
  const [lead, ...rest] = d.issues;
  ajFill(box,
    ajMast(),
    h("div", { class: "aj-strip" },
      h("span", { class: "aj-state s-" + (d.engine.state || "idle") }, h("i"), d.engine.msg || "Ждём заказа"),
      h("a", { href: "#/journal/notes" }, `Записная книжка · ${d.notes}`),
      h("span", {}, `Моделей посчитано · ${d.tools}`),
      d.admin ? h("span", { class: "aj-budget", title: "Бюджет редакции, отдельный от лимитов платформы" },
        h("span", { class: "bar" }, h("span", { style: `width:${Math.min(100, B.spent / Math.max(B.limit, 0.01) * 100)}%` })),
        `${nf(B.spent, 2)} из ${nf(B.limit)} $`) : null),
    order,
    active.length ? h("section", { class: "aj-sec" }, h("h2", {}, "В работе"), ...active.map(ajCaseCard)) : null,
    h("section", { class: "aj-sec" }, h("h2", {}, "Выпуски"),
      lead ? h("a", { class: "aj-cover", href: "#/journal/issue/" + lead.id }, h("small", {}, fmtWhen(lead.published_at)), h("h3", {}, lead.title), h("p", {}, lead.lead)) :
        h("p", { class: "aj-empty" }, d.admin ? "Выпусков пока нет. Закажите первое расследование — редакция начнёт с азов." : "Выпусков пока нет: редакция работает над первым расследованием."),
      rest.length ? h("div", { class: "aj-issues" }, ...rest.map(i => h("a", { class: "aj-issue", href: "#/journal/issue/" + i.id },
        h("b", {}, i.title), h("span", {}, i.lead), h("small", {}, fmtWhen(i.published_at))))) : null),
    past.length ? h("section", { class: "aj-sec" }, h("h2", {}, "Архив дел"), ...past.map(ajCaseCard)) : null);
  if (active.length) AJ.timer = setInterval(() => { if (!document.hidden && location.hash.replace(/\/$/, "") === "#/journal") viewJournalSoft(); }, 8000);
}
async function viewJournalSoft() { if (!document.querySelector(".aj textarea:focus")) viewJournal(); }

function ajOrderBox(d) {
  const B = d.budget;
  let kind = "investigate";
  const ta = h("textarea", { rows: 3, maxlength: 3000, placeholder: "Например: разберите, как устроен бизнес компании «…» — сколько она реально может вывезти и на чём держится её экономика" });
  const seg = h("div", { class: "seg" }, ...[["investigate", "Расследование"], ["outside", "Взгляд извне на нас"]].map(([k, l]) => h("button", { type: "button", class: k === kind ? "on" : "",
    onclick: e => { kind = k; [...seg.children].forEach(b => b.classList.toggle("on", b === e.currentTarget));
      ta.placeholder = k === "outside" ? "Назовите вашу компанию: редакция посмотрит на неё глазами внимательного стороннего аналитика — что можно узнать и посчитать по открытым данным" : "Например: разберите, как устроен бизнес компании «…» — сколько она реально может вывезти и на чём держится её экономика"; } }, l)));
  const model = h("select", { class: "inp", title: "Модель редакции", onchange: () => api("/api/aj/settings", { method: "PUT", body: { model: model.value } }).then(() => toast("Модель редакции изменена")) },
    ...Object.entries(B.models).map(([k, l]) => h("option", { value: k, selected: k === B.model }, l.split(" — ")[0])));
  const lim = h("input", { class: "inp", type: "number", min: 0, step: 10, value: B.limit, title: "Месячный бюджет редакции, $" });
  lim.onchange = () => api("/api/aj/settings", { method: "PUT", body: { limit_usd: +lim.value || 0 } }).then(() => toast("Бюджет сохранён"));
  return h("section", { class: "aj-order" },
    h("div", { class: "aj-order-head" }, h("b", {}, "Заказ в редакцию"), seg),
    ta,
    h("div", { class: "aj-order-foot" },
      h("label", {}, "Модель ", model), h("label", {}, "Бюджет в месяц, $ ", lim),
      h("button", { class: "btn ghost small", onclick: async () => { await api("/api/aj/settings", { method: "PUT", body: { paused: !B.paused } }); viewJournal(); } },
        B.paused ? "Продолжить работу" : "Пауза"),
      h("span", { class: "grow" }),
      h("button", { class: "btn amber", onclick: async () => {
        if (ta.value.trim().length < 3) return ta.focus();
        try { const r = await api("/api/aj/cases", { method: "POST", body: { text: ta.value.trim(), kind } }); go("#/journal/case/" + r.id); }
        catch (e) { toast(e.message, true); } } }, "Отправить в редакцию")),
    B.paused ? h("p", { class: "note" }, "Редакция на паузе: дела ждут, деньги не тратятся.") : null);
}

function ajCaseCard(c) {
  const p = c.progress;
  return h("a", { class: "aj-case", href: "#/journal/case/" + c.id },
    h("div", { class: "aj-case-top" }, h("b", {}, c.title), h("span", { class: "aj-st st-" + c.status }, AJ_STATUS[c.status] || c.status)),
    ajPhaseTrack(c.phase, c.status),
    h("small", {}, `понятия ${p.concepts[0]}/${p.concepts[1]} · модели ${p.models[0]}/${p.models[1]} · поле ${p.field[0]}/${p.field[1]} · ${nf(c.spent, 2)} $`
      + (c.kind === "outside" ? " · взгляд извне" : "")));
}

/* ---------- дело: журнал работы редакции ---------- */
async function viewJournalCase(id) {
  ajStop();
  const box = pageWrap();
  box.classList.add("aj");
  let d;
  try { d = await api(`/api/aj/cases/${id}`); } catch (e) { return box.append(ajMast(), h("p", { class: "err" }, e.message)); }
  const me = S.user.role === "admin";
  const feed = h("div", { class: "aj-feed" });
  const side = h("aside", { class: "aj-plan" });
  const head = h("div", { class: "aj-case-head" });
  AJ.last = 0;
  const paint = data => {
    const c = data.case, P = data.plan || {};
    ajFill(head,
      h("a", { class: "aj-back", href: "#/journal" }, icon("back"), "Журнал"),
      h("h1", {}, c.title),
      h("p", { class: "aj-order-txt" }, c.order),
      h("div", { class: "aj-case-meta" }, h("span", { class: "aj-st st-" + c.status }, AJ_STATUS[c.status]), c.kind === "outside" ? h("span", {}, "взгляд извне") : null,
        h("span", {}, nf(c.spent, 2) + " $"),
        c.issue_id ? h("a", { class: "btn small amber", href: "#/journal/issue/" + c.issue_id }, "Читать выпуск") : null,
        me && (c.status === "active" || c.status === "queued") ? h("button", { class: "btn small ghost", onclick: async () => { await api(`/api/aj/cases/${id}/stop`, { method: "POST" }); viewJournalCase(id); } }, "Остановить") : null,
        me && (c.status === "failed" || c.status === "stopped") ? h("button", { class: "btn small ghost", onclick: async () => { await api(`/api/aj/cases/${id}/resume`, { method: "POST" }); viewJournalCase(id); } }, "Вернуть в работу") : null,
        me ? h("button", { class: "iconbtn", "aria-label": "Удалить дело", title: "Удалить дело", onclick: async () => {
          if (!(await ask("Удалить дело?", "Удалятся журнал работы, модели, улики и выпуск этого дела. Заметки в записной книжке останутся.", "Удалить"))) return;
          await api(`/api/aj/cases/${id}`, { method: "DELETE" }); go("#/journal"); } }, icon("trash")) : null),
      ajPhaseTrack(c.phase, c.status));
    const item = (x, kind) => {
      const href = kind === "c" && x.note_id ? "#/journal/notes/" + x.note_id : kind === "m" && x.tool_id ? "#/journal/tool/" + x.tool_id : null;
      const st = x.status === "done" ? "✓" : x.status === "failed" ? "×" : "";
      const body = [h("i", { class: "ck " + (x.status || "todo") }, st), h("span", {}, x.name || x.query), x.reused ? h("small", {}, "из книжки") : null];
      return href ? h("a", { class: "aj-pi", href }, ...body) : h("div", { class: "aj-pi" }, ...body);
    };
    ajFill(side,
      P.object ? h("div", { class: "aj-pblock" }, h("h3", {}, "Объект"), h("p", {}, P.object)) : null,
      P.question ? h("div", { class: "aj-pblock" }, h("h3", {}, "Вопрос"), h("p", {}, P.question)) : null,
      P.concepts ? h("div", { class: "aj-pblock" }, h("h3", {}, "Учёба"), ...P.concepts.map(x => item(x, "c"))) : null,
      P.models ? h("div", { class: "aj-pblock" }, h("h3", {}, "Модели"), ...P.models.map(x => item(x, "m"))) : null,
      P.field ? h("div", { class: "aj-pblock" }, h("h3", {}, "Поле"), ...P.field.map(x => item(x, "f")),
        data.evidence.length ? h("small", { class: "muted" }, `Улик со ссылками: ${data.evidence.length}`) : null) : null,
      !P.concepts ? h("p", { class: "note" }, "Ева составляет план: что изучить, что посчитать и где потом искать.") : null);
  };
  const addLog = rows => {
    for (const r of rows) {
      AJ.last = Math.max(AJ.last, r.id);
      const [name, letter] = AJ_WHO[r.agent] || ["", "·"];
      const extra = [];
      if (r.data?.note_id) extra.push(h("a", { href: "#/journal/notes/" + r.data.note_id }, "Открыть заметку"));
      if (r.data?.tool_id) extra.push(h("a", { href: "#/journal/tool/" + r.data.tool_id }, "Открыть модель"));
      if (r.data?.issue_id) extra.push(h("a", { href: "#/journal/issue/" + r.data.issue_id }, "Читать выпуск"));
      if (r.data?.result) extra.push(h("pre", { class: "aj-res" }, r.data.result));
      if (r.data?.fix) extra.push(h("p", { class: "aj-fix" }, r.data.fix));
      if (r.data?.fixes) extra.push(h("ul", { class: "aj-fix" }, ...r.data.fixes.map(f => h("li", {}, f))));
      if (r.data?.findings?.length) extra.push(h("ul", { class: "aj-find" }, ...r.data.findings.map(f => h("li", {}, h("span", { class: "aj-lbl l-" + (f.label === "факт" ? "fact" : f.label === "расчёт" ? "calc" : "ver") }, f.label || "версия"), " ", f.text))));
      feed.append(h("article", { class: `aj-msg a-${r.agent} k-${r.kind}` },
        h("span", { class: "aj-av" }, letter),
        h("div", {}, h("div", { class: "aj-who" }, h("b", {}, name), h("time", {}, fmtWhen(r.created_at))),
          h("p", {}, r.text), extra.length ? h("div", { class: "aj-extra" }, ...extra) : null)));
    }
  };
  ajFill(box, head, h("div", { class: "aj-case-body" }, h("section", {}, h("h2", { class: "aj-h2" }, "Журнал работы"), feed), side));
  paint(d); addLog(d.log);
  if (!d.log.length) feed.append(h("p", { class: "note" }, "Редакция ещё не начала."));
  const live = c => c.status === "active" || c.status === "queued";
  if (live(d.case)) AJ.timer = setInterval(async () => {
    if (document.hidden || !location.hash.startsWith("#/journal/case/" + id)) return;
    try { const n = await api(`/api/aj/cases/${id}?after=${AJ.last}`); paint(n); addLog(n.log); if (!live(n.case)) ajStop(); } catch (_) {}
  }, 5000);
  PW.off = ajStop;
}

/* ---------- выпуск ---------- */
async function viewJournalIssue(id) {
  ajStop();
  const box = pageWrap();
  box.classList.add("aj");
  let i;
  try { i = await api(`/api/aj/issues/${id}`); } catch (e) { return box.append(ajMast(), h("p", { class: "err" }, e.message)); }
  document.title = i.title + " — А ты знал?";
  ajFill(box,
    ajMast(),
    h("article", { class: "aj-article" },
      h("small", { class: "aj-date" }, fmtWhen(i.published_at)),
      h("h1", {}, i.title),
      i.lead ? h("p", { class: "aj-lead" }, i.lead) : null,
      h("p", { class: "aj-legend" }, h("span", { class: "aj-lbl l-fact" }, "факт"), " со ссылкой · ", h("span", { class: "aj-lbl l-calc" }, "расчёт"), " по модели редакции · ",
        h("span", { class: "aj-lbl l-ver" }, "версия"), " — гипотеза редакции"),
      h("div", { class: "aj-body", html: ajMark(md(i.body)) }),
      i.tools.length ? h("section", { class: "aj-foot" }, h("h2", {}, "Модели редакции"), ...i.tools.map(t => h("a", { class: "aj-pi", href: "#/journal/tool/" + t.id }, h("i", { class: "ck done" }, "∑"), h("span", {}, t.name)))) : null,
      i.sources.length ? h("section", { class: "aj-foot" }, h("h2", {}, "Все источники дела"), h("ol", { class: "aj-src" }, ...i.sources.map(u => h("li", {}, h("a", { href: u, target: "_blank", rel: "noopener noreferrer" }, u))))) : null,
      h("p", { class: "aj-foot-links" }, h("a", { href: "#/journal/case/" + i.case_id }, "Как шло расследование"),
        S.user.role === "admin" ? h("button", { class: "btn ghost small", onclick: async () => {
          if (!(await ask("Снять выпуск?", "Выпуск исчезнет из журнала. Журнал работы и модели останутся.", "Снять"))) return;
          await api(`/api/aj/issues/${id}`, { method: "DELETE" }); go("#/journal"); } }, "Снять выпуск") : null)));
  box.querySelectorAll(".aj-body a").forEach(a => { a.target = "_blank"; a.rel = "noopener noreferrer"; });
}

/* ---------- записная книжка и модели ---------- */
async function viewJournalNotes(id) {
  ajStop();
  const box = pageWrap();
  box.classList.add("aj");
  if (id) {
    let n;
    try { n = await api(`/api/aj/notes/${id}`); } catch (e) { return box.append(ajMast(), h("p", { class: "err" }, e.message)); }
    return ajFill(box, ajMast("Записная книжка редакции"),
      h("article", { class: "aj-article aj-note" },
        h("a", { class: "aj-back", href: "#/journal/notes" }, icon("back"), "Все заметки"),
        h("h1", {}, n.topic),
        h("small", { class: "aj-date" }, "Обновлено " + fmtWhen(n.updated_at) + (n.case_id ? " · " : ""), n.case_id ? h("a", { href: "#/journal/case/" + n.case_id }, "из какого дела") : null),
        h("div", { class: "aj-body", html: md(n.summary) }),
        n.facts.length ? h("section", { class: "aj-foot" }, h("h2", {}, "Факты"), h("ul", { class: "aj-facts" }, ...n.facts.map(f => h("li", {}, f.text,
          f.value ? h("b", {}, ` ${f.value} ${f.unit || ""}`) : null, " ", h("a", { href: f.source_url, target: "_blank", rel: "noopener noreferrer" }, "источник"))))) : null,
        n.formulas.length ? h("section", { class: "aj-foot" }, h("h2", {}, "Формулы"), h("ul", { class: "aj-facts" }, ...n.formulas.map(f => h("li", {}, h("code", {}, f.expr), " — ", f.name, f.meaning ? `: ${f.meaning}` : "")))) : null,
        S.user.role === "admin" ? h("p", { class: "aj-foot-links" }, h("button", { class: "btn ghost small", onclick: async () => {
          if (!(await ask("Забыть заметку?", "Редакция изучит тему заново, когда она понадобится.", "Забыть"))) return;
          await api(`/api/aj/notes/${id}`, { method: "DELETE" }); go("#/journal/notes"); } }, "Забыть заметку")) : null));
  }
  let rows;
  try { rows = await api("/api/aj/notes"); } catch (e) { return box.append(ajMast(), h("p", { class: "err" }, e.message)); }
  ajFill(box, ajMast("Записная книжка редакции: всё, что Детектив и Журналист выучили с нуля. Каждый факт — со ссылкой."),
    h("a", { class: "aj-back", href: "#/journal" }, icon("back"), "Журнал"),
    rows.length ? h("div", { class: "aj-notes" }, ...rows.map(n => h("a", { class: "aj-notecard", href: "#/journal/notes/" + n.id },
      h("b", {}, n.topic), h("p", {}, n.summary), h("small", {}, `${n.facts} фактов · ${fmtWhen(n.updated_at)}`))))
      : h("p", { class: "aj-empty" }, "Книжка пуста: редакция ещё ничего не изучала."));
}

async function viewJournalTool(id) {
  ajStop();
  const box = pageWrap();
  box.classList.add("aj");
  let t;
  try { t = await api(`/api/aj/tools/${id}`); } catch (e) { return box.append(ajMast(), h("p", { class: "err" }, e.message)); }
  ajFill(box, ajMast("Модели редакции считаются на сервере Лоцмана, без сети. Каждое число — из заметок или явное допущение."),
    h("article", { class: "aj-article" },
      h("a", { class: "aj-back", href: "#/journal/case/" + t.case_id }, icon("back"), "К делу"),
      h("h1", {}, t.name),
      t.purpose ? h("p", { class: "aj-lead" }, t.purpose) : null,
      t.how ? h("div", { class: "aj-body", html: md(t.how) }) : null,
      t.params.length ? h("section", { class: "aj-foot" }, h("h2", {}, "Параметры"), h("table", { class: "list" },
        h("tr", {}, h("th", {}, "Параметр"), h("th", {}, "Значение"), h("th", {}, "Откуда")),
        ...t.params.map(p => h("tr", {}, h("td", {}, p.name), h("td", {}, `${p.value ?? ""} ${p.unit || ""}`), h("td", {}, p.basis || ""))))) : null,
      h("section", { class: "aj-foot" }, h("h2", {}, t.ok ? "Результат" : "Ошибка"), h("pre", { class: "aj-res" }, t.result || "")),
      ...t.files.map(f => h("img", { class: "aj-chart", src: "/api/aj/file/" + encodeURIComponent(f), alt: "График модели «" + t.name + "»" })),
      h("details", { class: "aj-code" }, h("summary", {}, "Код модели"), h("pre", {}, t.code || ""))));
}
