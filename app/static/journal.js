"use strict";
/* «А ты знал?» — журнал расследований. Отдельная редакция: Детектив, Журналист и Ева.
   Своя память и свой бюджет; с остальным Лоцманом не связана. Читают все, заказывает администратор. */

const AJ = { timer: 0, last: 0 };
const AJ_PHASES = ["brief", "study", "law", "model", "field", "recalc", "verify", "check", "ceo", "forecast", "write", "review", "art", "done"];
const AJ_PH = { brief: "Постановка", study: "Учёба", law: "Право", model: "Модели", field: "Реальность", recalc: "Пересчёт", verify: "Источники", check: "Сверка", ceo: "Гендир", forecast: "Прогноз",
  write: "Текст", review: "Редактура", art: "Фото", done: "Выпуск" };
const ajRead = id => "/journal/" + id;
const ajPlain = t => String(t || "").replace(/\[(факт|расчёт|прогноз|версия)\]\s*/gi, "").replace(/\[([^\]]+)\]\((https?:[^)]+)\)/g, "$1").replace(/\*\*/g, "");
const AJ_WHO = { detective: ["Детектив", "Д"], journalist: ["Журналист", "Ж"], eva: ["Ева", "Е"], economist: ["Экономист", "Э"], scout: ["Поисковик", "П"], system: ["Редакция", "·"] };
const AJ_CREW = ["eva", "detective", "economist", "journalist"];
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

const AJ_LBL = { "факт": "fact", "расчёт": "calc", "прогноз": "fc", "версия": "ver" };
function ajMark(html) {
  return html.replace(/\[(факт|расчёт|прогноз|версия)\]/gi, (m, w) => `<span class="aj-lbl l-${AJ_LBL[w.toLowerCase()]}">${w.toLowerCase()}</span>`);
}

/* ---------- прогнозы: главная работа Журналиста ---------- */
const AJ_FST = { open: "ждёт срока", hit: "сбылся", miss: "не сбылся" };
function ajFcRange(f) {
  const parts = [];
  if (f.low != null && f.high != null) parts.push(`${nf(f.low)}–${nf(f.high)} ${f.unit || ""}`.trim());
  if (f.probability != null) parts.push(`вероятность ${Math.round(f.probability * 100)}%`);
  if (f.horizon) parts.push("срок: " + f.horizon);
  return parts;
}
function ajCalib(C) {
  if (!C || !C.resolved) return null;
  const pct = x => Math.round(x * 100) + "%";
  return h("div", { class: "aj-calib" },
    C.brier != null ? h("div", { class: "aj-calib-b", title: "Оценка Брайера: средний квадрат ошибки вероятности. 0 — идеально, 0,25 — как подбрасывать монету" },
      h("b", {}, nf(C.brier, 2)), h("small", {}, "оценка Брайера · 0 — идеально, 0,25 — монетка")) : null,
    C.bins.length ? h("div", { class: "aj-calib-bins", role: "img", "aria-label": "Калибровка: " + C.bins.map(b => `говорили ${pct(b.said)} — сбылось ${pct(b.came)}`).join("; ") },
      ...C.bins.map(b => h("div", { class: "bin", title: `${b.n} прогнозов: говорили ${pct(b.said)}, сбылось ${pct(b.came)}` },
        h("span", { class: "col" }, h("i", { class: "said", style: `height:${b.said * 100}%` }), h("i", { class: "came", style: `height:${b.came * 100}%` })),
        h("small", {}, `${Math.round(b.from * 100)}–${Math.round(Math.min(b.to, 1) * 100)}%`))),
      h("small", { class: "aj-calib-leg" }, h("i", { class: "said" }), " говорили ", h("i", { class: "came" }), " сбылось")) : null,
    C.ranges.n ? h("div", { class: "aj-calib-b" }, h("b", {}, pct(C.ranges.in / C.ranges.n)), h("small", {}, `фактов в диапазоне P10–P90 из ${C.ranges.n} · должно быть ~80%`)) : null);
}

function ajForecastCards(list, canManage, onChange) {
  return h("div", { class: "aj-fcs" }, ...list.map(f => h("article", { class: "aj-fc st-" + f.status },
    h("div", { class: "aj-fc-top" }, h("span", { class: "aj-fc-q" }, f.question), h("span", { class: "aj-fst s-" + f.status }, AJ_FST[f.status])),
    h("b", { class: "aj-fc-a" }, f.grade === "version" ? h("span", { class: "aj-lbl l-ver", title: "Держится только на допущениях редакции" }, "версия") : null, f.grade === "version" ? " " : null, f.answer),
    h("div", { class: "aj-fc-meta" }, ...ajFcRange(f).map(x => h("span", {}, x))),
    f.probability != null ? h("span", { class: "aj-prob", title: "Вероятность по оценке редакции" }, h("span", { style: `width:${Math.round(f.probability * 100)}%` })) : null,
    f.basis ? h("p", {}, h("small", {}, "Основание: "), f.basis) : null,
    f.signals ? h("p", {}, h("small", {}, "Как проверить: "), f.signals) : null,
    f.note ? h("p", { class: "aj-fc-note" }, f.note, f.source_url && /^https?:\/\//.test(f.source_url) ? [" ", h("a", { href: f.source_url, target: "_blank", rel: "noopener noreferrer" }, "источник")] : null) : null,
    canManage ? h("div", { class: "aj-fc-act" }, ...[["hit", "Сбылся"], ["miss", "Не сбылся"], ["open", "Ждёт срока"]].filter(([k]) => k !== f.status).map(([k, l]) =>
      h("button", { class: "btn ghost small", onclick: async () => {
        try { await api(`/api/aj/forecasts/${f.id}`, { method: "POST", body: { status: k } }); toast("Отмечено"); onChange && onChange(); } catch (e) { toast(e.message, true); } } }, l))) : null)));
}

/* ---------- главная журнала ---------- */
async function viewJournal() {
  ajStop();
  const box = pageWrap();
  box.classList.add("aj");
  let d;
  try { d = await api("/api/aj"); } catch (e) { return box.append(ajMast(), h("p", { class: "err" }, e.message)); }
  const B = d.budget;
  const order = ajOrderBox(d);
  const active = d.cases.filter(c => c.status === "active" || c.status === "queued");
  const past = d.cases.filter(c => !(c.status === "active" || c.status === "queued"));
  const [lead, ...rest] = d.issues;
  ajFill(box,
    ajMast(),
    h("div", { class: "aj-strip" },
      h("span", { class: "aj-state s-" + (d.engine.state || "idle") }, h("i"), d.engine.msg || "Ждём заказа"),
      h("a", { href: "#/journal/notes" }, `Записная книжка · ${d.notes}`),
      h("a", { href: "#/journal/graph" }, `Картотека · ${nf((d.graph || {}).nodes)} сущностей`),
      h("a", { href: "#/journal/lessons" }, "Уроки и экзамен"),
      h("a", { href: "#/journal/ask" }, "Спросить редакцию"),
      h("span", {}, `Моделей посчитано · ${d.tools}`),
      h("span", { class: "aj-budget", title: "Общий месячный бюджет редакции, отдельный от лимитов платформы" },
        h("span", { class: "bar" }, h("span", { style: `width:${Math.min(100, B.spent / Math.max(B.limit, 0.01) * 100)}%` })),
        `${nf(B.spent, 2)} из ${nf(B.limit)} $`)),
    order,
    active.length ? h("section", { class: "aj-sec" }, h("h2", {}, "В работе"), ...active.map(ajCaseCard)) : null,
    (d.series || []).length ? h("section", { class: "aj-sec" }, h("h2", {}, "Серии"),
      h("p", { class: "aj-sub" }, "Редакция продолжает писать про компанию: Ева сама находит следующие темы."),
      h("div", { class: "aj-series-list" }, ...d.series.map(x => h("a", { class: "aj-series-card", href: "#/journal/series/" + x.id },
        h("b", {}, x.target), h("small", {}, `выпусков ${x.issues}` + (x.topics ? ` · тем ждёт ${x.topics}` : "") + " · "
          + ({ active: x.auto ? "Ева ведёт сама" : "ждёт выбора темы", done: "завершена", stopped: "остановлена" }[x.status] || x.status)))))) : null,
    ajIdeasBlock(),
    d.forecasts.latest.length ? h("section", { class: "aj-sec" }, h("h2", {}, "Прогнозы редакции"),
      h("p", { class: "aj-sub" }, `Ждут срока: ${d.forecasts.open} · сбылись: ${d.forecasts.hit} · не сбылись: ${d.forecasts.miss}`
        + (d.forecasts.hit + d.forecasts.miss ? ` · точность ${Math.round(d.forecasts.hit / (d.forecasts.hit + d.forecasts.miss) * 100)}%` : "")
        + ". Когда срок проходит, Журналист сам проверяет, что случилось, и сверяет ответ с источником."),
      ajCalib(d.forecasts.calib),
      h("div", { class: "aj-fclist" }, ...d.forecasts.latest.map(f => h("a", { class: "aj-fcrow st-" + f.status, href: "#/journal/case/" + f.case_id },
        h("span", { class: "q" }, f.question), h("b", {}, f.answer),
        h("small", {}, [f.probability != null ? Math.round(f.probability * 100) + "%" : null, f.horizon, f.case_title].filter(Boolean).join(" · ")),
        h("span", { class: "aj-fst s-" + f.status }, AJ_FST[f.status]))))) : null,
    h("section", { class: "aj-sec" }, h("h2", {}, "Выпуски"),
      lead ? h("a", { class: "aj-cover", href: ajRead(lead.id) }, h("small", {}, fmtWhen(lead.published_at), " ", ajTrustTag(lead.trust)), h("h3", {}, lead.short || lead.title),
        lead.short ? h("p", { class: "aj-cover-q" }, lead.title) : null, h("p", {}, ajPlain(lead.lead).slice(0, 320) + (ajPlain(lead.lead).length > 320 ? "…" : "")),
        h("span", { class: "aj-cover-go" }, "Читать выпуск")) :
        h("p", { class: "aj-empty" }, "Выпусков пока нет. Закажите первое расследование — редакция начнёт с азов."),
      rest.length ? h("div", { class: "aj-issues" }, ...rest.map(i => h("a", { class: "aj-issue", href: ajRead(i.id) },
        h("b", {}, i.short || i.title), h("span", {}, i.short ? i.title : ajPlain(i.lead).slice(0, 200)), h("small", {}, fmtWhen(i.published_at), " ", ajTrustTag(i.trust))))) : null),
    past.length ? h("section", { class: "aj-sec" }, h("h2", {}, "Архив дел"), ...past.map(ajCaseCard)) : null);
  if (active.length) AJ.timer = setInterval(() => { if (!document.hidden && location.hash.replace(/\/$/, "") === "#/journal") viewJournalSoft(); }, 8000);
}
function ajIdeasBlock() {
  const sec = h("section", { class: "aj-sec aj-scout" });
  const paint = async () => {
    let d;
    try { d = await api("/api/aj/ideas"); } catch (e) { return sec.replaceChildren(); }
    const S_ = d.settings, hot = d.ideas.filter(i => i.status === "hot"), cold = d.ideas.filter(i => i.status === "cold");
    if (!d.admin && !d.ideas.length) return sec.replaceChildren();
    const set = body => api("/api/aj/scout", { method: "PUT", body }).then(paint);
    const every = h("input", { class: "inp", type: "number", min: 0.5, max: 48, step: 0.5, value: S_.every_h, title: "Раз в сколько часов Поисковик листает новости" });
    every.onchange = () => set({ every_h: +every.value || 3 });
    const idea = i => h("div", { class: "aj-idea" + (i.status === "hot" ? " hot" : "") },
      h("b", {}, i.title), i.hook ? h("span", {}, i.hook) : null,
      h("small", {}, [`интерес ${nf(i.score, 1)} из 5`, i.links.length ? "связка со старой идеей" : null, i.vector ? "вектор: " + i.vector : null].filter(Boolean).join(" · ")),
      h("div", { class: "row" }, ...i.sources.slice(0, 3).map(x => h("a", { href: x.url, target: "_blank", rel: "noopener noreferrer", title: x.what }, (x.date || "источник"))),
        d.admin ? h("button", { class: "btn sm", onclick: async () => { const r = await api(`/api/aj/ideas/${i.id}/take`, { method: "POST" }); go("#/journal/case/" + r.case_id); } }, "Взять в работу") : null,
        d.admin && i.status === "hot" ? h("button", { class: "btn ghost sm", onclick: () => api(`/api/aj/ideas/${i.id}/drop`, { method: "POST" }).then(paint) }, "В запас") : null));
    sec.replaceChildren(
      h("h2", {}, h("span", { class: "aj-own w-scout" }, "П"), "Поисковик"),
      h("p", { class: "aj-sub" }, "Пока редакция свободна, Поисковик листает новости и приносит идеи; Ева оценивает интерес. "
        + "Неинтересное неделю лежит в запасе и участвует в поиске связок — так интересное находится сквозь время."
        + (S_.last ? ` Последний заход: ${fmtWhen(S_.last)}.` : "")),
      d.admin ? h("div", { class: "aj-scout-set" },
        h("label", {}, h("input", { type: "checkbox", checked: S_.on, onchange: e => set({ on: e.target.checked }) }), " ищет"),
        h("label", {}, "раз в ", every, " ч"),
        h("label", {}, h("input", { type: "checkbox", checked: S_.auto, onchange: e => set({ auto: e.target.checked }) }), ` Ева сама берёт лучшую (до ${S_.daily} в сутки)`),
        h("button", { class: "btn ghost sm", onclick: () => api("/api/aj/scout/run", { method: "POST" }).then(() => { toast("Поисковик начнёт, как только редакция освободится"); paint(); }) }, "Искать сейчас")) : null,
      hot.length ? h("div", { class: "aj-ideas" }, ...hot.map(idea)) : h("p", { class: "aj-empty" }, "Горячих идей пока нет."),
      cold.length ? h("details", {}, h("summary", {}, `В запасе · ${cold.length}`), h("div", { class: "aj-ideas" }, ...cold.map(idea))) : null);
  };
  paint();
  return sec;
}
async function viewJournalSoft() { if (!document.querySelector(".aj textarea:focus")) viewJournal(); }

function ajOrderBox(d) {
  const B = d.budget;
  let kind = "investigate";
  const ta = h("textarea", { rows: 3, maxlength: 3000, placeholder: "Например: разберите, как устроен бизнес компании «…» — сколько она реально может вывезти и на чём держится её экономика" });
  ta.value = sessionStorage.getItem("aj_order") || "";
  const seg = h("div", { class: "seg" }, ...[["investigate", "Расследование"], ["outside", "Взгляд извне на нас"]].map(([k, l]) => h("button", { type: "button", class: k === kind ? "on" : "",
    onclick: e => { kind = k; [...seg.children].forEach(b => b.classList.toggle("on", b === e.currentTarget));
      ta.placeholder = k === "outside" ? "Назовите вашу компанию: редакция посмотрит на неё глазами внимательного стороннего аналитика — что можно узнать и посчитать по открытым данным" : "Например: разберите, как устроен бизнес компании «…» — сколько она реально может вывезти и на чём держится её экономика"; } }, l)));
  const model = h("select", { class: "inp", title: "Модель редакции", onchange: () => api("/api/aj/settings", { method: "PUT", body: { model: model.value } }).then(() => toast("Модель редакции изменена")) },
    ...Object.entries(B.models).map(([k, l]) => h("option", { value: k, selected: k === B.model }, l.split(" — ")[0])));
  const lim = h("input", { class: "inp", type: "number", min: 0, step: 10, value: B.limit, title: "Месячный бюджет редакции, $" });
  lim.onchange = () => api("/api/aj/settings", { method: "PUT", body: { limit_usd: +lim.value || 0 } }).then(() => toast("Бюджет сохранён"));
  return h("section", { class: "aj-order" },
    h("div", { class: "aj-order-head" }, h("b", {}, "Заказ в редакцию"), S.mode === "journal" ? null : seg),
    ta,
    h("div", { class: "aj-order-foot" },
      d.admin ? h("label", {}, "Модель ", model) : null, d.admin ? h("label", {}, "Бюджет в месяц, $ ", lim) : null,
      d.admin ? h("button", { class: "btn ghost small", onclick: async () => { await api("/api/aj/settings", { method: "PUT", body: { paused: !B.paused } }); viewJournal(); } },
        B.paused ? "Продолжить работу" : "Пауза") : h("span", { class: "muted" }, "Дела идут по очереди; у каждого — до двух дел в работе одновременно."),
      h("span", { class: "grow" }),
      h("button", { class: "btn amber", onclick: async () => {
        if (ta.value.trim().length < 3) return ta.focus();
        try { const r = await api("/api/aj/cases", { method: "POST", body: { text: ta.value.trim(), kind } }); sessionStorage.removeItem("aj_order"); go("#/journal/case/" + r.id); }
        catch (e) { toast(e.message, true); } } }, "Отправить в редакцию")),
    B.paused ? h("p", { class: "note" }, d.admin ? "Редакция на паузе: дела ждут, деньги не тратятся." : "Редакция на паузе: заказ встанет в очередь.") : null,
    d.admin ? h("p", { class: "note" }, h("a", { href: "#/admin" }, "Telegram-канал, ключи и сотрудники — в админке")) : null);
}

// ---------- админка редакции (APP_MODE=journal): только то, что нужно журналу ----------

async function viewAdminJournal() {
  const box = pageWrap(pageHead("Админка редакции", "ИИ и бюджет, Telegram-канал, сотрудники редакции."));
  let s, d;
  try { [s, d] = await Promise.all([api("/api/admin/settings"), api("/api/aj")]); } catch (e) { box.append(h("div", { class: "err" }, e.message)); return; }
  const pending = await api("/api/admin/pending-credentials").catch(() => []);
  if (pending.length) {
    const card = credsCard(pending, "Выданные аккаунты", "Пароли показаны один раз. После кнопки «Я сохранил» их не увидит никто, даже администратор.");
    card.append(h("div", { class: "row" }, h("button", { class: "btn amber", onclick: async () => {
      if (!(await ask("Убрать пароли?", "Убедитесь, что скопировали их: восстановить будет нельзя.", "Я сохранил", false))) return;
      await api("/api/admin/pending-credentials", { method: "DELETE" }); card.remove(); toast("Пароли убраны"); } }, "Я сохранил")));
    box.append(card);
  }
  const B = d.budget;
  const key = h("input", { class: "inp", type: "password", autocomplete: "off", placeholder: s.openai_key_set ? `Ключ задан (…${s.openai_key_tail}). Введите новый, чтобы заменить` : "sk-…" });
  const model = h("select", { class: "inp" }, ...Object.entries(B.models).map(([k, l]) => h("option", { value: k, selected: k === B.model }, l)));
  const lim = h("input", { class: "inp", type: "number", min: 0, step: 5, value: B.limit });
  const testOut = h("span", { class: "note" });
  const saveAi = async () => {
    try {
      if (key.value) await api("/api/admin/settings", { method: "PUT", body: { openai_key: key.value } });
      await api("/api/aj/settings", { method: "PUT", body: { model: model.value, limit_usd: +lim.value } });
      key.value = ""; toast("Сохранено"); viewAdminJournal();
    } catch (e) { toast(e.message, true); }
  };
  const tgBox = h("div", { class: "sheet" });
  box.append(h("div", { class: "two" },
    h("div", { class: "sheet" }, h("h3", { style: "font-size:22px;margin-bottom:12px" }, "ИИ и бюджет"),
      h("label", { class: "field" }, h("span", {}, "API-ключ OpenAI. Хранится зашифрованным, наружу не отдаётся"), key),
      h("div", { class: "two", style: "gap:12px" }, h("label", { class: "field" }, h("span", {}, "Модель редакции"), model), h("label", { class: "field" }, h("span", {}, "Бюджет редакции, $ в месяц"), lim)),
      h("p", { class: "note" }, `Потрачено в этом месяце: ${nf(B.spent, 2)} $ из ${nf(B.limit, 0)} $. ` + (B.paused ? "Редакция на паузе." : "Редакция работает.")),
      h("div", { class: "row" }, h("button", { class: "btn", onclick: saveAi }, "Сохранить"),
        h("button", { class: "btn ghost", onclick: async () => { await api("/api/aj/settings", { method: "PUT", body: { paused: !B.paused } }); viewAdminJournal(); } }, B.paused ? "Снять с паузы" : "Поставить на паузу"),
        h("button", { class: "btn ghost", onclick: async () => { testOut.textContent = "Проверяю…"; const r = await api("/api/admin/test", { method: "POST" }); testOut.textContent = r.ok ? "Связь с OpenAI есть" : "Ошибка: " + r.error; } }, "Проверить связь"), testOut)),
    tgBox));
  ajTgPanel(tgBox);
  const users = await api("/api/admin/users");
  box.append(h("div", { class: "section-title row", style: "justify-content:space-between" }, "Сотрудники редакции",
      h("button", { class: "btn small", onclick: newUserDialog }, icon("plus"), "Добавить сотрудника")),
    h("table", { class: "list" }, h("tr", {}, h("th", {}, "Логин"), h("th", {}, "Роль"), h("th", {}, "Статус"), h("th", {}, "")),
      ...users.map(x => h("tr", {}, h("td", {}, x.login), h("td", {}, x.role === "admin" ? "главный редактор" : "редактор"),
        h("td", {}, x.disabled ? "заблокирован" : "активен"),
        h("td", {}, h("div", { class: "row" },
          h("button", { class: "btn ghost small", onclick: () => renameUser(x) }, "Сменить логин"),
          h("button", { class: "btn ghost small", onclick: () => resetPw(x) }, "Новый пароль"),
          x.id !== S.user.id ? h("button", { class: "btn ghost small", onclick: async () => { await api("/api/admin/users/" + x.id, { method: "PUT", body: { disabled: !x.disabled } }); viewAdminJournal(); } }, x.disabled ? "Разблокировать" : "Заблокировать") : null))))));
  const mrow = k => { const m = s.models[k], f = {}; const inp = (n, w = 90) => f[n] = h("input", { value: m[n], style: `width:${w}px` });
    return [h("tr", {}, h("td", {}, m.label ? m.label.split(" — ")[0] : k), h("td", {}, inp("id", 150)), h("td", {}, inp("in", 64)), h("td", {}, inp("cached", 64)), h("td", {}, inp("out", 64))), f]; };
  const [rs, fs] = mrow("sol"), [ra, fa] = mrow("astra");
  box.append(h("details", { class: "sheet", style: "margin-top:18px" }, h("summary", { style: "cursor:pointer" }, "Модели и цены, $ за 1 млн токенов"),
    h("table", { class: "list" }, h("tr", {}, h("th", {}, ""), h("th", {}, "ID модели"), h("th", {}, "Вход"), h("th", {}, "Кэш"), h("th", {}, "Выход")), rs, ra),
    h("p", { class: "note" }, "Цены нужны для учёта бюджета. Когда выйдут новые модели, поменяйте ID и цены."),
    h("button", { class: "btn", onclick: async () => { try {
      await api("/api/admin/settings", { method: "PUT", body: { models: { sol: { ...s.models.sol, id: fs.id.value, in: +fs.in.value, cached: +fs.cached.value, out: +fs.out.value }, astra: { ...s.models.astra, id: fa.id.value, in: +fa.in.value, cached: +fa.cached.value, out: +fa.out.value } } } });
      toast("Сохранено"); } catch (e) { toast(e.message, true); } } }, "Сохранить цены")));
  const usage = await api("/api/admin/usage").catch(() => []);
  if (usage.length) box.append(h("div", { class: "section-title" }, "Расход за месяц"),
    h("table", { class: "list" }, h("tr", {}, h("th", {}, "День"), h("th", {}, "Модель"), h("th", {}, "Тип"), h("th", {}, "Запросов"), h("th", {}, "Сумма")),
      ...usage.map(r => h("tr", {}, h("td", {}, r.day), h("td", {}, r.model), h("td", {}, r.kind), h("td", {}, r.n), h("td", {}, usd(r.cost))))));
}

async function ajTgPanel(box, autoCheck = false) {
  let st;
  try { st = await api("/api/aj/telegram"); } catch (e) { return ajFill(box, h("p", { class: "err" }, e.message)); }
  const tok = h("input", { class: "inp", type: "password", autocomplete: "off", placeholder: st.token ? "Токен сохранён. Введите новый, чтобы заменить" : "токен от @BotFather, вида 123456:ABC…" });
  const chat = h("input", { class: "inp", placeholder: "@имя_канала", value: st.chat });
  const auto = h("input", { type: "checkbox", checked: st.auto });
  const out = h("p", { class: "note" });
  const check = async () => {
    out.textContent = "Проверяю…";
    try { const r = await api("/api/aj/telegram/check", { method: "POST" });
      out.textContent = `Бот ${r.bot}` + (r.chat ? `, канал «${r.chat}»: ` + (r.can_post ? "может публиковать." : "не может публиковать — дайте боту право публикации в настройках канала.") : ". Канал не задан."); }
    catch (e) { out.textContent = e.message; } };
  const msg = h("textarea", { class: "inp", rows: 3, maxlength: 4000, placeholder: "Свой пост в канал: анонс, поправка, объявление" });
  const posts = h("div");
  const paintPosts = list => ajFill(posts, list.length ? h("table", { class: "list" },
    h("tr", {}, h("th", {}, "Выпуск"), h("th", {}, "В канале"), h("th", {}, "")),
    ...list.map(p => h("tr", {}, h("td", {}, h("a", { href: "/i/" + p.id, target: "_blank", rel: "noopener" }, p.title)),
      h("td", {}, p.tg_message_id ? fmtWhen(p.tg_at) : "нет"),
      h("td", {}, h("div", { class: "row" },
        h("button", { class: "btn ghost small", onclick: async () => {
          if (p.tg_message_id && !(await ask("Опубликовать ещё раз?", "Выпуск уже есть в канале. Появится второй пост.", "Опубликовать", false))) return;
          try { await api(`/api/aj/issues/${p.id}/telegram` + (p.tg_message_id ? "?force=true" : ""), { method: "POST" }); toast("Опубликовано в канале"); ajTgPanel(box); } catch (e) { toast(e.message, true); } } },
          p.tg_message_id ? "Ещё раз" : "Опубликовать"),
        h("button", { class: "btn ghost small", title: "Те же улики и расчёты — новый живой текст с графиками", onclick: async () => {
          if (!(await ask("Переписать выпуск?", "Журналист перепишет текст по новым правилам редакции, Ева проверит. Страница и пост останутся те же.", "Переписать", false))) return;
          try { await api(`/api/aj/issues/${p.id}/rewrite`, { method: "POST" }); toast("Выпуск ушёл на переписку"); } catch (e) { toast(e.message, true); } } }, "Переписать"),
        p.tg_message_id ? h("button", { class: "btn ghost small", onclick: async () => {
          if (!(await ask("Убрать пост из канала?", "Telegram позволяет боту удалять посты не старше 48 часов."))) return;
          try { await api(`/api/aj/issues/${p.id}/telegram`, { method: "DELETE" }); toast("Пост убран из канала"); ajTgPanel(box); } catch (e) { toast(e.message, true); } } }, "Убрать") : null)))))
    : h("p", { class: "note" }, "Готовых выпусков пока нет."));
  paintPosts(st.posts || []);
  const ready = st.token && st.chat;
  ajFill(box,
    h("h3", { style: "font-size:22px;margin-bottom:12px" }, "Telegram-канал"),
    h("p", { class: "note", style: "margin-top:0" }, ready ? "Бот подключён. " + (st.auto ? "Каждый готовый выпуск уходит в канал сам." : "Выпуски публикуются вручную кнопкой ниже.")
      : "Как подключить: в Telegram у @BotFather создайте бота командой /newbot и скопируйте токен; добавьте бота администратором канала с правом публиковать; впишите токен и канал сюда."),
    h("label", { class: "field" }, h("span", {}, "Токен бота. Хранится зашифрованным, наружу не отдаётся"), tok),
    h("label", { class: "field" }, h("span", {}, "Канал"), chat),
    h("label", { class: "row", style: "margin-bottom:12px" }, auto, "Публиковать каждый готовый выпуск автоматически"),
    st.public ? null : h("p", { class: "note" }, "Это не сервер редакции: ссылки в постах будут вести на закрытые страницы."),
    h("div", { class: "row" },
      h("button", { class: "btn", onclick: async () => {
        const body = { chat: chat.value.trim(), auto: auto.checked };
        if (tok.value.trim()) body.token = tok.value.trim();
        try { await api("/api/aj/telegram", { method: "PUT", body }); toast("Сохранено"); ajTgPanel(box, true); } catch (e) { toast(e.message, true); } } }, "Сохранить"),
      st.token ? h("button", { class: "btn ghost", onclick: check }, "Проверить бота") : null),
    out,
    ready ? h("div", { class: "field", style: "margin-top:14px" }, h("span", {}, "Пост в канал"), msg,
      h("div", { class: "row", style: "margin-top:8px" }, h("button", { class: "btn ghost small", onclick: async () => {
        if (!msg.value.trim()) return msg.focus();
        if (!(await ask("Отправить в канал?", "Пост увидят все подписчики.", "Отправить", false))) return;
        try { await api("/api/aj/telegram/send", { method: "POST", body: { text: msg.value } }); msg.value = ""; toast("Пост в канале"); } catch (e) { toast(e.message, true); } } }, "Отправить"))) : null,
    ready ? h("div", { class: "field", style: "margin-top:14px" }, h("span", {}, "Выпуски"), posts) : null);
  if (autoCheck && st.token) check();
}

const ajPct = x => x == null ? "—" : (x >= 0 ? "+" : "") + nf(x * 100, 1) + "%";

function ajCaseCard(c) {
  const p = c.progress;
  return h("a", { class: "aj-case", href: "#/journal/case/" + c.id },
    h("div", { class: "aj-case-top" }, h("b", {}, c.title),
      c.status === "active" ? h("span", { class: "aj-mini", title: "Сейчас работает: " + AJ_WHO[AJ_LEAD[c.phase] || "eva"][0] },
        ...AJ_CREW.map(a => h("span", { class: `aj-av sm a-${a}` + (AJ_LEAD[c.phase] === a ? " on" : "") }, AJ_WHO[a][1]))) : null,
      h("span", { class: "aj-st st-" + c.status }, AJ_STATUS[c.status] || c.status)),
    ajPhaseTrack(c.phase, c.status),
    h("small", {}, `понятия ${p.concepts[0]}/${p.concepts[1]} · модели ${p.models[0]}/${p.models[1]} · поле ${p.field[0]}/${p.field[1]} · ${nf(c.spent, 2)} $`
      + (c.kind === "outside" ? " · взгляд извне" : "")));
}

/* ---------- дело: редакция за работой ---------- */
const AJ_ROLE = {
  eva: "Главный редактор и оркестратор: тема и вектор по системе интереса, фильтр, приёмка работы, редактура и короткая версия для Telegram.",
  detective: "Модель мира: основы, право, расчёт на реальных данных, «гендиректор» объекта. Сам строит прогноз — Монте-Карло с вероятностями.",
  economist: "Котировки и финансы: резкие движения, странные сделки, экономическая модель классической школы. «Кто мог заработать» — только при сильных доказательствах.",
  journalist: "Реальность и новости: сверяет их с моделями по времени и логике и возвращает находки Детективу. Пишет текст, берёт графики моделей, подбирает фото.",
  scout: "Листает новости, пока редакция свободна, и приносит Еве идеи. Неинтересное неделю ждёт связки.",
};
const AJ_LEAD = { brief: "eva", study: "detective", law: "detective", model: "detective", market: "economist", field: "journalist", match: "journalist", recalc: "detective",
  verify: "eva", check: "detective", ceo: "detective", approve: "journalist", forecast: "detective", write: "journalist", art: "journalist", review: "eva" };
const ajLead = (c, P) => { P = P || {};
  if (c.phase === "ceo" && P.ceo) return "journalist";
  if (c.phase === "check" && P.det_checked) return "economist";
  if (c.phase === "approve" && "fresh_checked" in P) return "eva";
  if (c.phase === "forecast") return !P.fq_revised && !P.fc_model_done ? "eva" : P.fc_model_done && !P.fc_critic ? "eva" : "detective";
  return AJ_LEAD[c.phase]; };

function ajDoing(agent, c, P) {
  if (c.status === "done") return { t: { eva: "Выпуск проверен и опубликован", detective: "Расчёты и прогнозы сданы в выпуск", journalist: "Выпуск написан", economist: "Рынок и деньги сданы в выпуск" }[agent], on: false };
  if (c.status === "failed" || c.status === "stopped") return { t: "Дело остановлено", on: false };
  if (c.status === "queued") return { t: "Ждёт своей очереди", on: false };
  const todo = k => (P[k] || []).find(x => x.status === "todo");
  const ph = c.phase, lead = ajLead(c, P) === agent;
  const map = {
    brief: { eva: "Ищет, где тут интересно: выбирает вектор и составляет план", detective: "Ждёт план от Евы", journalist: "Ждёт план от Евы", economist: "Ждёт план от Евы" },
    market: P.market && P.market.symbols ? { economist: "Строит экономическую модель вместе с Детективом", detective: "Отдал модели Экономисту как входы", eva: "Ждёт, что скажет рынок", journalist: "Ждёт странности рынка, чтобы искать их причины" }
      : { economist: "Подбирает бумаги и индексы, качает котировки, ищет резкие движения", detective: "Модели посчитаны", eva: "Следит, чтобы показатели были со ссылками", journalist: "Ждёт: в поле — после рынка" },
    match: { journalist: "Сопоставляет новости с моделями по времени и логике: сходства, различия, пробелы", detective: "Ждёт находки Журналиста", economist: "Ждёт находки по рынку", eva: "Решает, не сменить ли вектор" },
    approve: "fresh_checked" in P ? { eva: "Утверждает модель для прогноза или возвращает Детективу", journalist: "Проверил свежесть знаний", detective: "Ждёт утверждения модели", economist: "Ждёт утверждения" }
      : { journalist: "Проверяет, не устарели ли знания: что случилось за последние недели", eva: "Готовится утверждать модель", detective: "Ждёт согласования перед прогнозом", economist: "Ждёт согласования" },
    study: { detective: todo("concepts") ? `Изучает с нуля «${todo("concepts").name}»` : "Дочитывает основы", eva: "Проверяет каждую заметку: основы, а не новости",
      journalist: "Рвётся в поле — Ева не пускает, пока нет модели" },
    law: { detective: todo("law") ? `Читает право: «${todo("law").question}»` : "Сводит правовые рамки", eva: "Следит, чтобы нормы были из первоисточников",
      journalist: "Ждёт: сначала право и модели" },
    ceo: P.ceo ? { journalist: "Проверяет, поступает ли компания так, как решил «гендиректор»", detective: `Решил на месте гендиректора: ${P.ceo.decision}`, eva: "Следит, чтобы решение было среди доступных вариантов" }
      : { detective: "Становится генеральным директором объекта: перебирает варианты с учётом санкций", eva: "Не пустит вариант, закрытый для компании", journalist: "Ждёт решение, чтобы сверить с реальностью" },
    recalc: { detective: todo("recalc") ? `Пересчитывает «${todo("recalc").name}» на реальных данных` : "Досчитывает", eva: "Сравнивает учебную и реальную версии моделей",
      journalist: "Передал Детективу улики и проверку реальности" },
    model: { detective: todo("models") ? `Строит модель «${todo("models").name}»` : "Досчитывает модели", eva: "Ждёт посчитанную модель, чтобы открыть поле",
      journalist: "Ждёт: новости только после моделей" },
    field: { journalist: todo("field") ? (todo("field").type === "reality" ? `Проверяет реальность: модель «${todo("field").model}»` : todo("field").type === "sanctions" ? "Сверяет санкционные списки" : `В поле: «${todo("field").query}»`) : "Возвращается с поля", detective: "Ждёт, что из выводов модели уже есть в мире",
      eva: "Следит, чтобы у каждой улики была ссылка" },
    verify: { eva: "Открывает каждый источник: назван ли там участник, есть ли числа, следует ли утверждение из текста", detective: "Ждёт: на неподтверждённые улики опираться нельзя",
      journalist: "Ждёт вердикт по своим уликам" },
    check: P.det_checked ? { economist: "Считает, кто и как мог заработать — в текст только при сильных доказательствах", detective: "Сверил", eva: "Ждёт", journalist: "Ждёт" }
      : { detective: "Сверяет улики с расчётами и разбирает реестр противоречий", economist: "Ждёт сверку", eva: "Ждёт сверку", journalist: "Ждёт сверку" },
    forecast: P.fc_model_done && P.fc_critic
      ? { detective: "Ставит прогнозы: ответ, диапазон P10–P90, вероятность, срок", eva: "Следит, чтобы у прогноза были диапазон, вероятность и срок", journalist: "Ждёт прогнозы для текста", economist: "Отдал рынок в прогноз" }
      : P.fc_model_done ? { eva: "Критикует прогнозную модель", detective: "Ждёт вердикт Евы", journalist: "Ждёт", economist: "Ждёт" }
      : P.fq_revised ? { detective: "Считает прогнозную модель: Монте-Карло по диапазонам", eva: "Следит, чтобы входы были из заметок и улик", journalist: "Ждёт", economist: "Отдал входы по рынку" }
      : { eva: "Ставит вопросы для прогноза: что читателю интереснее узнать с вероятностью", detective: "Ждёт вопросы", journalist: "Ждёт", economist: "Ждёт" },
    write: { journalist: "Пишет выпуск: графики моделей, таблицы, схемы", detective: "Передал расчёты и прогнозы", economist: "Передал рынок и деньги", eva: "Готовит чек-лист редактуры" },
    art: { journalist: "Подбирает фото со свободной лицензией: порты, суда, заводы, карты", detective: "Выпуск сдан", economist: "Выпуск сдан", eva: "Ждёт выпуск на проверку" },
    review: { eva: "Сверяет каждый [факт] с источником, проверяет по чек-листу и пишет короткую версию для Telegram", detective: "Ждёт решения Евы", journalist: "Ждёт решения Евы", economist: "Ждёт решения Евы" },
  };
  return { t: (map[ph] || {})[agent] || "", on: lead };
}

const ajTrustTag = t => t == null ? null : h("span", { class: "aj-issue-trust " + (t >= 0.75 ? "hi" : t >= 0.45 ? "mid" : "lo"),
  title: "Средняя надёжность фактов выпуска: каждый [факт] сверен с его источником" }, "надёжность " + nf(t, 2));
const AJ_TV = { ok: "подтверждено", part: "частично", fail: "не подтверждено", other: "о другом участнике", contra: "опровергнуто", closed: "нет доступа" };
const ajTrustCls = v => ({ ok: "yes", part: "soon", fail: "no", other: "no", contra: "no" }[v] || "unk");

function ajTrustBlock(data, who) {
  const T = data.trust || {}, ev = data.evidence || [];
  if (!T.checked) return null;
  const bad = ev.filter(e => e.trust_at && ["fail", "other", "contra"].includes(e.trust_verdict));
  const by = T.by || {};
  return h("div", { class: "aj-pblock" }, h("h3", {}, who("eva"), "Сверка с источниками"),
    h("p", { class: "aj-trust-sum" }, T.mean != null ? h("b", {}, nf(T.mean, 2)) : null, T.mean != null ? " средняя надёжность · " : "",
      `${T.checked} улик открыто и прочитано сервером`),
    h("div", { class: "aj-trust-bar", role: "img", "aria-label": Object.entries(by).map(([k, n]) => `${AJ_TV[k] || k}: ${n}`).join(", ") },
      ...["ok", "part", "closed", "fail", "other", "contra"].filter(k => by[k]).map(k => h("i", { class: "t-" + k, style: `flex:${by[k]}`, title: `${AJ_TV[k]}: ${by[k]}` }))),
    h("small", { class: "muted" }, ["ok", "part", "closed", "fail", "other", "contra"].filter(k => by[k]).map(k => `${AJ_TV[k]} ${by[k]}`).join(" · ")),
    ...bad.slice(0, 8).map(e => h("div", { class: "aj-real" }, h("span", { class: "aj-rst r-no" }, AJ_TV[e.trust_verdict]),
      h("span", {}, ajPlain(e.claim).slice(0, 220)), e.trust_note ? h("small", {}, e.trust_note) : null,
      h("a", { href: e.source_url, target: "_blank", rel: "noopener noreferrer" }, "источник"))));
}

function ajConflictBlock(data, who) {
  const C = data.conflicts || [];
  if (!C.length) return null;
  const done = C.filter(x => x.status === "resolved").length;
  return h("div", { class: "aj-pblock" }, h("h3", {}, who("detective"), "Противоречия"),
    h("small", { class: "muted" }, `Разобрано ${done} из ${C.length}. Сверху — самые важные: ближе к объекту, больше разрыв, на них стоит расчёт.`),
    ...C.slice(0, 10).map(x => h("details", { class: "aj-conf" + (x.status === "resolved" ? " ok" : "") },
      h("summary", {}, h("span", { class: "aj-rst r-" + (x.status === "resolved" ? "yes" : x.resolution ? "soon" : "no") },
        x.status === "resolved" ? (x.verdict || "разобрано") : x.resolution ? "не ясно" : "не разобрано"), " ", x.subject),
      h("p", {}, h("b", {}, "А: "), x.a), h("p", {}, h("b", {}, "Б: "), x.b),
      x.resolution ? h("p", { class: "aj-conf-res" }, x.resolution) : null)));
}

function ajTeam(data) {
  const c = data.case, P = data.plan || {}, T = data.team || {};
  const k = (a, x) => (T[a]?.kinds?.[x]) || 0;
  const stats = {
    eva: [["планов", k("eva", "plan")], ["решений у ворот", k("eva", "gate")]],
    detective: [["заметок", k("detective", "note")], ["моделей", k("detective", "tool")], ["сверок", k("detective", "check")]],
    journalist: [["выходов в поле", k("journalist", "evidence")], ["улик", data.evidence.length], ["сопоставлений", k("journalist", "match")]],
    economist: [["инструментов", (data.quotes || []).length], ["моделей", k("economist", "tool")], ["версий «кому выгодно»", (P.beneficiaries || []).length]],
  };
  stats.detective.push(["прогнозов", (data.forecasts || []).length]);
  return h("section", { class: "aj-team", "aria-label": "Редакция за работой" }, ...AJ_CREW.map(a => {
    const d = ajDoing(a, c, P);
    return h("div", { class: `aj-agent a-${a}` + (d.on ? " on" : "") },
      h("div", { class: "aj-agent-top" }, h("span", { class: "aj-av big" }, AJ_WHO[a][1]),
        h("div", {}, h("b", {}, AJ_WHO[a][0]), h("small", {}, AJ_ROLE[a]))),
      h("p", { class: "aj-doing" }, h("i", { class: "dot" }), d.t),
      h("div", { class: "aj-agent-stats" }, ...stats[a].map(([l, n]) => h("span", {}, h("b", {}, n), " " + l)),
        h("span", { class: "cost", title: "Сколько потратил этот агент на дело" }, nf(T[a]?.cost || 0, 2) + " $")));
  }));
}

function ajLanes(rows) {
  const ev = rows.filter(r => r.agent !== "system");
  const lanes = AJ_CREW, LH = 34, top = 22, left = 92;
  const avail = Math.max(560, Math.min(1060, (document.querySelector(".aj")?.clientWidth || 1000) - 8));
  const step = Math.max(18, Math.min(44, (avail - left - 30) / Math.max(1, ev.length)));
  const W = Math.max(avail, left + 30 + ev.length * step), H = top + LH * lanes.length + 8;
  const svg = svgEl("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, class: "aj-lanes-svg", role: "img", "aria-label": "Кто из агентов и когда работал над делом" });
  const y = a => top + LH * lanes.indexOf(a) + LH / 2, x = i => left + 10 + i * step;
  let i0 = 0;
  for (let i = 1; i <= ev.length; i++) {      // полосы этапов
    const ph = ev[i0]?.data?.ph;
    if (i === ev.length || ev[i]?.data?.ph !== ph) {
      if (ph) {
        const x0 = x(i0) - step / 2, x1 = x(i - 1) + step / 2;
        svg.append(svgEl("rect", { x: x0, y: top - 4, width: x1 - x0, height: LH * lanes.length + 8, class: "band b-" + (lanes.indexOf(AJ_LEAD[ph]) + 1) }));
        if (x1 - x0 > 46) svg.append(svgEl("text", { x: x0 + 4, y: top - 8, class: "ph" }, document.createTextNode(AJ_PH[ph] || ph)));
      }
      i0 = i;
    }
  }
  lanes.forEach(a => {
    svg.append(svgEl("line", { x1: left, x2: W - 6, y1: y(a), y2: y(a), class: "lane l-" + a }));
    svg.append(svgEl("text", { x: 6, y: y(a) + 4, class: "who w-" + a }, document.createTextNode(AJ_WHO[a][0])));
  });
  ev.forEach((r, i) => {                       // передача хода между «людьми»
    const p = ev[i - 1];
    if (p && p.agent !== r.agent) {
      const x0 = x(i - 1), y0 = y(p.agent), x1 = x(i), y1 = y(r.agent), mx = (x0 + x1) / 2;
      svg.append(svgEl("path", { d: `M${x0} ${y0} C${mx} ${y0} ${mx} ${y1} ${x1} ${y1}`, class: "hand h-" + p.agent }));
    }
  });
  ev.forEach((r, i) => {
    const cx = x(i), cy = y(r.agent), cls = `pt a-${r.agent} k-${r.kind}`;
    const shape = r.kind === "note" ? svgEl("rect", { x: cx - 5, y: cy - 5, width: 10, height: 10, rx: 2, class: cls })
      : r.kind === "tool" ? svgEl("path", { d: `M${cx} ${cy - 7} L${cx + 7} ${cy} L${cx} ${cy + 7} L${cx - 7} ${cy}Z`, class: cls })
      : r.kind === "evidence" ? svgEl("path", { d: `M${cx} ${cy - 7} L${cx + 6.5} ${cy + 5} L${cx - 6.5} ${cy + 5}Z`, class: cls })
      : r.kind === "gate" || r.kind === "plan" ? svgEl("circle", { cx, cy, r: 6, class: cls + " ring" })
      : svgEl("circle", { cx, cy, r: r.kind === "say" ? 3.2 : 4.5, class: cls });
    shape.append(svgEl("title", {}, document.createTextNode(`${AJ_WHO[r.agent][0]}: ${r.text}`)));
    shape.style.cursor = "pointer";
    shape.addEventListener("click", () => { const m = document.getElementById("ajm" + r.id); if (m) { m.scrollIntoView({ behavior: "smooth", block: "center" }); m.classList.add("flash"); setTimeout(() => m.classList.remove("flash"), 1400); } });
    svg.append(shape);
  });
  return h("section", { class: "aj-lanes" },
    h("div", { class: "aj-lanes-head" }, h("h2", { class: "aj-h2" }, "Как работала редакция"),
      h("p", { class: "aj-legend2" }, h("span", {}, h("i", { class: "lg sq" }), "заметка"), h("span", {}, h("i", { class: "lg dm" }), "модель"),
        h("span", {}, h("i", { class: "lg tr" }), "улики"), h("span", {}, h("i", { class: "lg rg" }), "решение Евы"), h("span", {}, h("i", { class: "lg ln" }), "передача хода"))),
    h("div", { class: "aj-lanes-scroll" }, svg));
}

async function viewJournalCase(id) {
  ajStop();
  if (PW.off) { PW.off(); PW.off = null; }
  const box = pageWrap();
  box.classList.add("aj");
  let d;
  try { d = await api(`/api/aj/cases/${id}`); } catch (e) { return box.append(ajMast(), h("p", { class: "err" }, e.message)); }
  const me = d.can_manage;
  const feed = h("div", { class: "aj-feed" });
  const side = h("aside", { class: "aj-plan" });
  const head = h("div", { class: "aj-case-head" });
  const team = h("div"), lanes = h("div"), fcBox = h("div");
  const graph = ajGraphPanel({ caseId: id, height: Math.min(620, Math.max(420, innerHeight - 260)) });
  let graphTimer = 0;
  const graphSec = h("section", { class: "aj-sec", id: "ajg-case" }, h("h2", { class: "aj-h2 ajg-h2" }, "Картотека дела",
    h("a", { href: "#/journal/graph" }, "Вся картотека редакции")),
    h("p", { class: "aj-sub" }, "Ева раскладывает каждый шаг по онтологии: сущности, связи и числа с источниками. Агенты думают по этому графу: берут из него окрестность объекта, видят пробелы и расхождения."),
    graph);
  let all = [];
  AJ.last = 0;
  const paint = data => {
    const c = data.case, P = data.plan || {};
    ajFill(head,
      h("a", { class: "aj-back", href: "#/journal" }, icon("back"), "Журнал"),
      h("h1", {}, c.title),
      h("p", { class: "aj-order-txt" }, c.order),
      h("div", { class: "aj-case-meta" }, h("span", { class: "aj-st st-" + c.status }, AJ_STATUS[c.status]), c.author ? h("span", {}, "заказал " + c.author) : null, c.kind === "outside" ? h("span", {}, "взгляд извне") : null,
        h("span", {}, nf(c.spent, 2) + " $"),
        c.issue_id ? h("a", { class: "btn small amber", href: ajRead(c.issue_id) }, "Читать выпуск") : null,
        S.user.role === "admin" && c.issue_id ? h("button", { class: "btn small ghost", title: "Опубликовать выпуск в Telegram-канал редакции", onclick: async () => {
          try { await api(`/api/aj/issues/${c.issue_id}/telegram`, { method: "POST" }); toast("Выпуск в Telegram-канале"); } catch (e) { toast(e.message, true); } } }, "В Telegram") : null,
        S.user.role === "admin" && c.issue_id && !["active", "queued"].includes(c.status) ? h("button", { class: "btn small ghost", title: "Те же улики, расчёты и прогнозы — новый живой текст с графиками. Страница и пост в канале останутся те же.", onclick: async () => {
          if (!(await ask("Переписать выпуск?", "Журналист перепишет текст по новым правилам редакции, Ева проверит. Улики и расчёты те же. Стоит как одна правка текста.", "Переписать", false))) return;
          try { await api(`/api/aj/issues/${c.issue_id}/rewrite`, { method: "POST" }); toast("Выпуск ушёл на переписку"); route(); } catch (e) { toast(e.message, true); } } }, "Переписать текст") : null,
        c.series_id ? h("a", { class: "btn small ghost", href: "#/journal/series/" + c.series_id }, c.target ? `Серия про «${c.target}»` : "Серия") : null,
        me && c.status === "done" && c.issue_id ? h("button", { class: "btn small ghost", onclick: e => ajContinue(id, c, e.currentTarget) }, "Продолжить про компанию") : null,
        me && (c.status === "active" || c.status === "queued") ? h("button", { class: "btn small ghost", onclick: async () => { await api(`/api/aj/cases/${id}/stop`, { method: "POST" }); viewJournalCase(id); } }, "Остановить") : null,
        me && (c.status === "failed" || c.status === "stopped") ? h("button", { class: "btn small ghost", onclick: async () => { await api(`/api/aj/cases/${id}/resume`, { method: "POST" }); viewJournalCase(id); } }, "Вернуть в работу") : null,
        me ? h("button", { class: "iconbtn", "aria-label": "Удалить дело", title: "Удалить дело", onclick: async () => {
          if (!(await ask("Удалить дело?", "Удалятся журнал работы, модели, улики и выпуск этого дела. Заметки в записной книжке останутся.", "Удалить"))) return;
          await api(`/api/aj/cases/${id}`, { method: "DELETE" }); go("#/journal"); } }, icon("trash")) : null),
      ajPhaseTrack(c.phase, c.status));
    ajFill(team, ajTeam(data));
    ajFill(fcBox, (data.forecasts || []).length ? h("section", { class: "aj-sec aj-fcsec" },
      h("h2", {}, "Прогнозы Детектива"),
      h("p", { class: "aj-sub" }, "Посчитаны прогнозной моделью Детектива — Монте-Карло по открытым данным, физике и экономике, без инсайда. Когда наступит срок, Журналист проверит, что случилось."),
      ajForecastCards(data.forecasts, me, () => viewJournalCase(id))) : null);
    const item = (x, kind) => {
      const href = kind === "c" && x.note_id ? "#/journal/notes/" + x.note_id : kind === "m" && x.tool_id ? "#/journal/tool/" + x.tool_id : null;
      const st = x.status === "done" ? "✓" : x.status === "failed" ? "×" : "";
      const body = [h("i", { class: "ck " + (x.status || "todo") }, st), h("span", {}, x.name || x.query), x.reused ? h("small", {}, "из книжки") : null];
      return href ? h("a", { class: "aj-pi", href }, ...body) : h("div", { class: "aj-pi" }, ...body);
    };
    const who = a => h("span", { class: "aj-own w-" + a, title: "Отвечает: " + AJ_WHO[a][0] }, AJ_WHO[a][1]);
    ajFill(side,
      P.object ? h("div", { class: "aj-pblock" }, h("h3", {}, who("eva"), "Объект"), h("p", {}, P.object)) : null,
      P.question ? h("div", { class: "aj-pblock" }, h("h3", {}, who("eva"), "Вопрос"), h("p", {}, P.question)) : null,
      P.vector ? h("div", { class: "aj-pblock" }, h("h3", {}, who("eva"), "Вектор"), h("p", {}, P.vector), P.hook ? h("small", {}, "Зацепка: " + P.hook) : null) : null,
      (data.quotes || []).length ? h("div", { class: "aj-pblock" }, h("h3", {}, who("economist"), "Рынок"),
        ...data.quotes.map(q => h("div", { class: "aj-real" }, h("span", { class: "aj-rst r-" + ((q.stats.chg_1y || 0) >= 0 ? "yes" : "no") }, ajPct(q.stats.chg_1y) + " за год"),
          h("span", {}, q.name + " · " + q.symbol), h("small", {}, `месяц ${ajPct(q.stats.chg_1m)} · просадка ${ajPct(q.stats.max_drawdown)} · волатильность ${ajPct(q.stats.vol_year).replace("+", "")}`),
          ...(q.stats.events || []).slice(0, 3).map(e => h("small", {}, `${e.date}: ${e.kind} ${ajPct(e.move)}` + (e.vol_x ? `, объём ×${nf(e.vol_x, 1)}` : "")))))) : null,
      (P.beneficiaries || []).length ? h("div", { class: "aj-pblock" }, h("h3", {}, who("economist"), "Кому выгодно"),
        h("small", { class: "muted" }, "В выпуск идут только версии, на которые сильно указывают и модель Детектива, и модель Экономиста. Остальные остаются здесь."),
        ...P.beneficiaries.map(b => h("div", { class: "aj-real" }, h("span", { class: "aj-rst r-" + (b.publish ? "soon" : "unk") }, b.publish ? "в выпуск, как версия" : b.strength || "версия"),
          h("span", {}, b.who), b.how ? h("small", {}, b.how) : null))) : null,
      (P.matches || []).length ? h("div", { class: "aj-pblock" }, h("h3", {}, who("journalist"), "Новости против моделей"),
        ...P.matches.map(m => h("div", { class: "aj-real" }, h("span", { class: "aj-rst r-" + (String(m.kind).startsWith("сход") ? "yes" : String(m.kind).startsWith("разл") ? "no" : "soon") }, m.kind),
          h("span", {}, m.what), h("small", {}, [m.dates, m.to ? "→ " + (AJ_WHO[m.to] || [m.to])[0] : null, m.ask].filter(Boolean).join(" · "))))) : null,
      P.concepts ? h("div", { class: "aj-pblock" }, h("h3", {}, who("detective"), "Учёба"), ...P.concepts.map(x => item(x, "c"))) : null,
      P.law ? h("div", { class: "aj-pblock" }, h("h3", {}, who("detective"), "Право"), ...P.law.map(x => item({ ...x, name: x.question + (x.norms ? ` · норм ${x.norms}` : "") }, "l"))) : null,
      P.models ? h("div", { class: "aj-pblock" }, h("h3", {}, who("detective"), "Модели"), ...P.models.map(x => item(x, "m"))) : null,
      (P.reality || []).length ? h("div", { class: "aj-pblock" }, h("h3", {}, who("journalist"), "Модель и реальность"),
        ...P.reality.map(r => h("div", { class: "aj-real" }, h("span", { class: "aj-rst r-" + ({ "уже есть": "yes", "объявлено или строится": "soon", "опровергнуто": "no", "нет и не планируется": "no", "есть, но недоступно участнику": "no" }[r.status] || "unk") }, r.status),
          h("span", {}, r.claim), r.found ? h("small", {}, r.found) : null, r.url ? h("a", { href: r.url, target: "_blank", rel: "noopener noreferrer" }, "источник") : null))) : null,
      (P.sanctions || []).filter(x => x.listed === "да").length ? h("div", { class: "aj-pblock" }, h("h3", {}, who("journalist"), "Санкции"),
        ...P.sanctions.filter(x => x.listed === "да").map(x => h("div", { class: "aj-real" }, h("span", { class: "aj-rst r-no" }, x.jurisdiction || "санкции"),
          h("span", {}, x.entity + (x.list ? " · " + x.list : "")), x.since ? h("small", {}, "с " + x.since) : null, x.url ? h("a", { href: x.url, target: "_blank", rel: "noopener noreferrer" }, "первоисточник") : null))) : null,
      P.ceo ? h("div", { class: "aj-pblock" }, h("h3", {}, who("detective"), "На месте гендиректора"),
        P.ceo.situation ? h("p", { class: "aj-ceo-sit" }, P.ceo.situation) : null,
        ...(P.ceo.options || []).map(o => h("div", { class: "aj-real" }, h("span", { class: "aj-rst r-" + (o.feasible ? (o.name === P.ceo.decision ? "yes" : "unk") : "no") }, o.feasible ? (o.name === P.ceo.decision ? "выбран" : "доступен") : "закрыт"),
          h("span", {}, o.name), o.effect ? h("small", {}, o.effect) : null, (o.blocked_by || []).length ? h("small", {}, "Закрыт: " + o.blocked_by.join("; ")) : null)),
        ...(P.ceo_check || []).map(x => h("div", { class: "aj-real" }, h("span", { class: "aj-rst r-" + (x.status.startsWith("уже") ? "yes" : x.status.startsWith("готов") ? "soon" : x.status.startsWith("поступ") ? "no" : "unk") }, x.status),
          h("span", {}, x.action), x.found ? h("small", {}, x.found) : null, x.url ? h("a", { href: x.url, target: "_blank", rel: "noopener noreferrer" }, "источник") : null))) : null,
      ajTrustBlock(data, who),
      ajConflictBlock(data, who),
      (P.recalc || []).length ? h("div", { class: "aj-pblock" }, h("h3", {}, who("detective"), "Пересчёт на данных"),
        ...P.recalc.map(x => item({ ...x, tool_id: x.new_tool_id }, "m"))) : null,
      P.field ? h("div", { class: "aj-pblock" }, h("h3", {}, who("journalist"), "Поле"), ...P.field.map(x => item(x, "f")),
        data.evidence.length ? h("small", { class: "muted" }, `Улик со ссылками: ${data.evidence.length}`) : null) : null,
      !P.concepts ? h("p", { class: "note" }, "Ева составляет план: что изучить, что посчитать и где потом искать.") : null);
  };
  const addLog = rows => {
    all = all.concat(rows);
    ajFill(lanes, all.some(r => r.agent !== "system") ? ajLanes(all) : null);
    for (const r of rows) {
      AJ.last = Math.max(AJ.last, r.id);
      const [name, letter] = AJ_WHO[r.agent] || ["", "·"];
      const extra = [];
      if (r.data?.note_id) extra.push(h("a", { href: "#/journal/notes/" + r.data.note_id }, "Открыть заметку"));
      if (r.data?.tool_id) extra.push(h("a", { href: "#/journal/tool/" + r.data.tool_id }, "Открыть модель"));
      if (r.data?.issue_id) extra.push(h("a", { href: ajRead(r.data.issue_id) }, "Читать выпуск"));
      if (r.data?.result) extra.push(h("pre", { class: "aj-res" }, r.data.result));
      if (r.data?.fix) extra.push(h("p", { class: "aj-fix" }, r.data.fix));
      if (r.kind === "graph" || r.data?.gaps) extra.push(h("button", { type: "button", class: "ajg-link", onclick: () => graphSec.scrollIntoView({ behavior: "smooth" }) }, "Открыть картотеку"));
      if (r.data?.untrusted?.length) extra.push(h("ul", { class: "aj-fix" }, ...r.data.untrusted.map(e => h("li", {}, e.claim, " — ", h("b", {}, e.verdict), e.note ? ": " + e.note : "", " ",
        h("a", { href: e.url, target: "_blank", rel: "noopener noreferrer" }, "источник")))));
      if (r.data?.failed?.length) extra.push(h("ul", { class: "aj-fix" }, ...r.data.failed.map(e => h("li", {}, "«" + e.claim + "» — ", h("b", {}, AJ_TV[e.verdict] || e.verdict), e.note ? ": " + e.note : "", " ",
        h("a", { href: e.url, target: "_blank", rel: "noopener noreferrer" }, "источник")))));
      if (r.data?.conflicts?.length) extra.push(h("ul", { class: "aj-fix" }, ...r.data.conflicts.map(x => h("li", {}, `C${x.id} · ${x.kind}: ${x.subject}`))));
      if (r.data?.resolved?.length) extra.push(h("ul", { class: "aj-find" }, ...r.data.resolved.map(x => h("li", {}, h("b", {}, x.subject + ": "), (x.verdict ? x.verdict + " — " : "") + (x.resolution || "")))));
      if (r.data?.fixes) extra.push(h("ul", { class: "aj-fix" }, ...r.data.fixes.map(f => h("li", {}, f))));
      if (r.data?.findings?.length) extra.push(h("ul", { class: "aj-find" }, ...r.data.findings.map(f => h("li", {}, h("span", { class: "aj-lbl l-" + (AJ_LBL[f.label] || "ver") }, f.label || "версия"), " ", f.text))));
      const prev = feed.lastElementChild;
      const cont = prev && prev.dataset.agent === r.agent;
      feed.append(h("article", { id: "ajm" + r.id, "data-agent": r.agent, class: `aj-msg a-${r.agent} k-${r.kind}` + (cont ? " cont" : "") },
        h("span", { class: "aj-av" }, letter),
        h("div", { class: "aj-bubble" }, cont ? null : h("div", { class: "aj-who" }, h("b", {}, name), h("time", {}, fmtWhen(r.created_at))),
          h("p", {}, r.text), extra.length ? h("div", { class: "aj-extra" }, ...extra) : null)));
    }
  };
  ajFill(box, head, team, fcBox, lanes, graphSec, h("div", { class: "aj-case-body" }, h("section", {}, h("h2", { class: "aj-h2" }, "Журнал работы"), feed), side));
  paint(d); addLog(d.log);
  if (!d.log.length) feed.append(h("p", { class: "note" }, "Редакция ещё не начала."));
  const live = c => c.status === "active" || c.status === "queued";
  if (live(d.case)) AJ.timer = setInterval(async () => {
    if (document.hidden || !location.hash.startsWith("#/journal/case/" + id)) return;
    try {
      const n = await api(`/api/aj/cases/${id}?after=${AJ.last}`); paint(n);
      if (n.log.length) { addLog(n.log); if (n.log.some(r => r.kind === "graph" || r.kind === "tool" || r.kind === "check" || r.kind === "forecast")) { clearTimeout(graphTimer); graphTimer = setTimeout(() => graph.reload(), 1500); } }
      if (!live(n.case)) ajStop();
    } catch (_) {}
  }, 5000);
  PW.off = () => { ajStop(); clearTimeout(graphTimer); graph.destroy(); };
}

/* ---------- выпуск ---------- */
async function viewJournalIssue(id) {
  ajStop();
  location.replace(ajRead(id));     // выпуск читается в журнальном формате
}

/* ---------- серии: продолжить про компанию ---------- */
function ajContinue(id, c, btn) {
  const auto = h("input", { type: "checkbox", checked: true });
  const n = h("input", { class: "inp", type: "number", min: 1, max: 12, value: 3, style: "width:70px" });
  const box = h("div", { class: "aj-continue" },
    h("b", {}, c.target ? `Продолжить про «${c.target}»` : "Продолжить про компанию"),
    h("p", {}, "Ева сама найдёт следующие темы: что картотека ещё не знает, неразобранные противоречия, близкие сроки прогнозов, изменения и свежие события. Повторы вышедших выпусков отсекаются."),
    h("label", { class: "chk" }, auto, " Ева сама берёт лучшую тему и запускает дело"),
    h("label", {}, "Сколько новых выпусков ", n),
    h("div", { class: "aj-order-foot" }, h("span", { class: "grow" }),
      h("button", { class: "btn ghost small", onclick: () => box.remove() }, "Отмена"),
      h("button", { class: "btn amber small", onclick: async () => {
        try { const r = await api(`/api/aj/cases/${id}/continue`, { method: "POST", body: { auto: auto.checked, max_issues: +n.value || 3 } }); go("#/journal/series/" + r.id); }
        catch (e) { toast(e.message, true); } } }, "Продолжить")));
  btn.closest(".aj-case-meta").after(box);
  btn.disabled = true;
}

async function viewJournalSeries(sid) {
  ajStop();
  const box = pageWrap();
  box.classList.add("aj");
  let d;
  try { d = await api("/api/aj/series/" + sid); } catch (e) { return box.append(ajMast(), h("p", { class: "err" }, e.message)); }
  const S = d.series, M = d.can_manage;
  const put = async body => { try { await api("/api/aj/series/" + sid, { method: "PUT", body }); viewJournalSeries(sid); } catch (e) { toast(e.message, true); } };
  const ST = { proposed: "предложена", started: "в работе", done: "вышла", rejected: "отклонена" };
  const SC = { novelty: "новизна", interest: "интерес", verifiable: "проверяемость", consequence: "значимость" };
  ajFill(box,
    ajMast(`Серия про «${S.target}». Ева ищет следующие темы и ` + (S.auto ? "сама запускает лучшую." : "ждёт, какую выберете.")),
    h("a", { class: "aj-back", href: "#/journal" }, icon("back"), "Журнал"),
    h("div", { class: "aj-case-meta" },
      h("span", { class: "aj-st st-" + (S.status === "active" ? "active" : S.status === "done" ? "done" : "stopped") },
        { active: "идёт", done: "завершена", stopped: "остановлена" }[S.status]),
      h("span", {}, `выпусков: ${d.issues} · цель — ещё ${S.max_issues} после первого`),
      /Ева ищет новые темы/.test(d.engine.msg || "") ? h("span", { class: "aj-state s-working" }, h("i"), d.engine.msg) : null),
    M ? h("div", { class: "aj-order-foot" },
      h("label", { class: "chk" }, h("input", { type: "checkbox", checked: !!S.auto, onchange: e => put({ auto: e.target.checked }) }), " Ева ведёт серию сама"),
      h("label", {}, "Новых выпусков ", h("input", { class: "inp", type: "number", min: 1, max: 12, value: S.max_issues, style: "width:70px", onchange: e => put({ max_issues: +e.target.value || 3 }) })),
      h("span", { class: "grow" }),
      h("button", { class: "btn ghost small", onclick: async () => { await api(`/api/aj/series/${sid}/propose`, { method: "POST" }); toast("Ева поищет темы, когда редакция освободится"); viewJournalSeries(sid); } }, "Найти ещё темы"),
      S.status === "active" ? h("button", { class: "btn ghost small", onclick: () => put({ status: "stopped" }) }, "Остановить серию")
        : h("button", { class: "btn ghost small", onclick: () => put({ status: "active" }) }, "Возобновить")) : null,
    h("section", { class: "aj-sec" }, h("h2", {}, "Темы"),
      d.topics.length ? null : h("p", { class: "aj-empty" }, "Ева ещё ищет темы — это займёт пару минут, когда редакция свободна."),
      ...d.topics.map(t => h("article", { class: "aj-topic st-" + t.status },
        h("div", { class: "aj-lesson-top" }, h("span", { class: "aj-rst r-" + ({ proposed: "soon", started: "yes", done: "yes" }[t.status] || "no") }, ST[t.status] || t.status),
          h("span", { class: "grow" }), h("b", { class: "aj-topic-score", title: "Средняя оценка Евы из 5" }, nf(t.score, 1))),
        h("h3", {}, t.title),
        t.hook ? h("p", {}, h("small", {}, "Почему сейчас: "), t.hook) : null,
        t.angle ? h("p", {}, h("small", {}, "Что нового: "), t.angle) : null,
        t.find ? h("p", {}, h("small", {}, "Что найти и посчитать: "), t.find) : null,
        h("div", { class: "aj-topic-sc" }, ...Object.entries(t.scores || {}).map(([k, v]) => h("span", {}, SC[k] || k, h("i", { style: `--v:${v / 5}` }), v))),
        h("div", { class: "aj-lesson-act" },
          t.case_id ? h("a", { class: "btn ghost small", href: "#/journal/case/" + t.case_id }, "Открыть дело") : null,
          M && t.status === "proposed" ? h("button", { class: "btn amber small", onclick: async () => {
            try { const r = await api(`/api/aj/topics/${t.id}/start`, { method: "POST" }); go("#/journal/case/" + r.case_id); } catch (e) { toast(e.message, true); } } }, "Взять в работу") : null,
          M && t.status === "proposed" ? h("button", { class: "btn ghost small", onclick: async () => { await api(`/api/aj/topics/${t.id}/reject`, { method: "POST" }); viewJournalSeries(sid); } }, "Не надо") : null)))),
    h("section", { class: "aj-sec" }, h("h2", {}, "Дела и выпуски серии"),
      ...d.cases.map(c => h("div", { class: "aj-real" }, h("span", { class: "aj-st st-" + c.status }, AJ_STATUS[c.status] || c.status),
        h("a", { href: c.issue_id ? ajRead(c.issue_id) : "#/journal/case/" + c.id }, c.issue_title || c.title),
        c.issue_id ? ajTrustTag(c.trust) : h("small", {}, AJ_PH[c.phase] || c.phase)))));
}

/* ---------- спросить редакцию ---------- */
const AJ_REF = { E: "улика", N: "норма", G: "картотека", F: "прогноз", I: "выпуск", L: "урок", M: "модель" };

function ajAnswer(a) {
  const refs = a.refs || {};
  const md = String(a.answer || "").split(/(\[[EFGILMN]\d+\])/).map(part => {
    const m = part.match(/^\[([EFGILMN]\d+)\]$/);
    if (!m || !refs[m[1]]) return part;
    const r = refs[m[1]];
    return h("a", { class: "aj-ref k-" + m[1][0], href: r.href, title: `${r.kind}: ${r.title}`, ...(/^https?:/.test(r.href) ? { target: "_blank", rel: "noopener noreferrer" } : {}) }, m[1]);
  });
  return h("article", { class: "aj-ans" },
    h("p", { class: "aj-ans-q" }, a.question),
    h("div", { class: "aj-ans-a" }, ...md),
    h("div", { class: "aj-ans-meta" },
      h("span", { class: "aj-rst r-" + ({ "высокая": "yes", "средняя": "soon" }[a.confidence] || "no") }, "уверенность: " + (a.confidence || "—")),
      a.dropped ? h("small", {}, ` · убрано ${a.dropped} ссылок не из базы`) : null),
    a.gaps ? h("p", { class: "aj-ans-gap" }, h("b", {}, "Чего нет в базе: "), a.gaps) : null,
    Object.keys(refs).length ? h("details", { class: "aj-ans-refs" }, h("summary", {}, `Основания · ${Object.keys(refs).length}`),
      h("ul", {}, ...Object.entries(refs).map(([k, r]) => h("li", {}, h("b", {}, k), ` ${AJ_REF[k[0]] || r.kind}: `,
        h("a", { href: r.href, ...(/^https?:/.test(r.href) ? { target: "_blank", rel: "noopener noreferrer" } : {}) }, r.title),
        r.verdict ? h("small", {}, ` · ${AJ_TV[r.verdict] || r.verdict}`) : null)))) : null,
    a.case_order ? h("div", { class: "aj-order-foot" }, h("span", { class: "grow" }), h("button", { class: "btn ghost small", onclick: () => {
      sessionStorage.setItem("aj_order", a.case_order); go("#/journal"); } }, "Открыть расследование")) : null);
}

async function viewJournalAsk() {
  ajStop();
  const box = pageWrap();
  box.classList.add("aj");
  let d;
  try { d = await api("/api/aj/ask"); } catch (e) { return box.append(ajMast(), h("p", { class: "err" }, e.message)); }
  const list = h("div", { class: "aj-asks" }, ...d.asks.map(ajAnswer));
  const ta = h("textarea", { class: "inp", rows: 3, maxlength: 1000, placeholder: "Например: какими перевалочными объектами может пользоваться «Ямал СПГ» и что закрыто санкциями?" });
  const btn = h("button", { class: "btn amber", onclick: async () => {
    const q = ta.value.trim();
    if (q.length < 5) return ta.focus();
    btn.disabled = true; btn.textContent = "Ева ищет в базе…";
    try { const a = await api("/api/aj/ask", { method: "POST", body: { question: q } }); list.prepend(ajAnswer(a)); ta.value = ""; }
    catch (e) { toast(e.message, true); }
    btn.disabled = false; btn.textContent = "Спросить";
  } }, "Спросить");
  ajFill(box,
    ajMast("Ответ только из базы редакции — картотеки, улик со сверкой, норм, прогнозов, выпусков и уроков. Без поиска в интернете: чего нет в базе, того нет в ответе."),
    h("a", { class: "aj-back", href: "#/journal" }, icon("back"), "Журнал"),
    h("section", { class: "aj-order" }, h("div", { class: "aj-order-head" }, h("b", {}, "Вопрос редакции")), ta,
      h("div", { class: "aj-order-foot" }, h("small", { class: "muted" }, "Вопрос уходит в языковую модель — не пишите в нём закрытых данных." + (d.left != null ? ` Осталось сегодня: ${d.left}.` : "")),
        h("span", { class: "grow" }), btn)),
    list);
}

/* ---------- уроки редакции и экзамен агентов ---------- */
async function viewJournalLessons() {
  ajStop();
  const box = pageWrap();
  box.classList.add("aj");
  let d;
  try { d = await api("/api/aj/lessons"); } catch (e) { return box.append(ajMast(), h("p", { class: "err" }, e.message)); }
  const pct = x => x == null ? "—" : Math.round(x * 100) + "%";
  const mname = k => d.models[k] || k;
  const form = d.admin ? ajLessonForm(null, () => viewJournalLessons()) : null;
  const running = d.exams.find(e => e.status === "queued" || e.status === "running");
  const examSel = h("select", { class: "inp" }, ...Object.entries(d.models).map(([k, l]) => h("option", { value: k, selected: k === d.model }, l)));
  ajFill(box,
    ajMast("Уроки редакции: поправки главного редактора. Агенты получают их в каждом задании, а экзамен проверяет, что они их слушают."),
    h("a", { class: "aj-back", href: "#/journal" }, icon("back"), "Журнал"),
    d.block ? h("p", { class: "aj-exam-block" }, `Модель ${mname(d.block.model)} не сдала экзамен: ${pct(d.block.score)} верных ответов с уроками при пороге ${pct(d.pass)}. `
      + "Редакция на паузе — смените модель или снимите паузу на главной журнала.") : null,
    h("section", { class: "aj-sec" }, h("h2", {}, "Экзамен агентов"),
      h("p", { class: "aj-sub" }, `Каждый урок с вопросом — экзаменационный билет. Модель отвечает дважды: без уроков (что знает и как рассуждает сама) и с уроками (слушает ли поправки). `
        + `Допуск к работе — от ${pct(d.pass)} верных ответов с уроками. Экзамен идёт при смене модели и раз в неделю.`),
      d.board.length ? h("table", { class: "list aj-board" },
        h("tr", {}, h("th", {}, "Модель"), h("th", {}, "Без уроков"), h("th", {}, "С уроками"), h("th", {}, "Допуск"), h("th", {}, "Когда"), h("th", {}, "Стоило")),
        ...d.board.map(e => h("tr", { class: e.model === d.model ? "cur" : "" },
          h("td", {}, mname(e.model), e.model === d.model ? h("small", {}, " · рабочая") : null),
          h("td", { class: "num" }, pct(e.score_raw)), h("td", { class: "num" }, h("b", {}, pct(e.score_taught))),
          h("td", {}, h("span", { class: "aj-rst r-" + (e.score_taught >= d.pass ? "yes" : "no") }, e.score_taught >= d.pass ? "допущена" : "не допущена")),
          h("td", {}, fmtWhen(e.finished_at)), h("td", { class: "num" }, nf(e.cost, 3) + " $")))) : h("p", { class: "aj-empty" }, "Экзаменов ещё не было."),
      d.board.length ? h("details", { class: "aj-exam-det" }, h("summary", {}, "Ответы последнего экзамена рабочей модели"),
        ...((d.board.find(e => e.model === d.model) || d.board[0]).results || []).map(x => h("div", { class: "aj-exam-q" },
          h("b", {}, x.question),
          ...["raw", "taught"].map(m => x[m] ? h("p", {}, h("span", { class: "aj-rst r-" + (x[m].ok ? "yes" : "no") }, (m === "raw" ? "без уроков: " : "с уроками: ") + (x[m].ok ? "верно" : "ошибка")),
            " ", x[m].answer) : null)))) : null,
      running ? h("p", { class: "note" }, `Экзамен ${mname(running.model)} ${running.status === "running" ? "идёт" : "в очереди"} (${running.reason}).`) : null,
      d.admin ? h("div", { class: "aj-order-foot" }, h("label", {}, "Модель ", examSel),
        h("button", { class: "btn ghost small", onclick: async () => {
          try { await api("/api/aj/exams", { method: "POST", body: { model: examSel.value } }); toast("Экзамен поставлен в очередь"); viewJournalLessons(); }
          catch (e) { toast(e.message, true); } } }, "Провести экзамен")) : null),
    h("section", { class: "aj-sec" }, h("h2", {}, "Уроки"),
      form,
      ...d.lessons.map(l => h("article", { class: "aj-lesson" + (l.active ? "" : " off") },
        h("div", { class: "aj-lesson-top" }, h("span", { class: "aj-rst" }, "L" + l.id + " · " + (l.kind === "rule" ? "правило" : "факт")),
          l.subject ? h("small", {}, l.subject) : null, h("span", { class: "grow" }), h("small", { class: "muted" }, l.source || ""),
          !l.active ? h("small", {}, "выключен") : null),
        h("p", {}, l.text),
        l.question ? h("p", { class: "aj-lesson-q" }, h("b", {}, "Билет: "), l.question, l.answer_key ? h("small", {}, "Ключ: " + l.answer_key) : null) : null,
        d.admin ? h("div", { class: "aj-lesson-act" },
          h("button", { class: "btn ghost small", onclick: e => e.currentTarget.closest(".aj-lesson").replaceWith(ajLessonForm(l, () => viewJournalLessons())) }, "Изменить"),
          h("button", { class: "btn ghost small", onclick: async () => {
            if (!(await ask("Удалить урок?", "Агенты перестанут его получать, билет уйдёт из экзамена.", "Удалить"))) return;
            await api("/api/aj/lessons/" + l.id, { method: "DELETE" }); viewJournalLessons(); } }, "Удалить")) : null))));
}

function ajLessonForm(l, done) {
  const f = {};
  const inp = (k, ph, rows) => (f[k] = rows ? h("textarea", { class: "inp", rows, placeholder: ph }, l?.[k] || "") : h("input", { class: "inp", placeholder: ph, value: l?.[k] || "" }));
  const kind = h("select", { class: "inp" }, h("option", { value: "fact", selected: l?.kind !== "rule" }, "факт"), h("option", { value: "rule", selected: l?.kind === "rule" }, "правило"));
  const active = h("input", { type: "checkbox", checked: l ? !!l.active : true });
  const raw = h("textarea", { class: "inp", rows: 3, placeholder: "Поправка своими словами. Например: «Ямал СПГ через хранилища Арктической перевалки не переваливается — они под санкциями»" });
  const fields = h("div", { class: "aj-lesson-fields", hidden: !l },
    h("label", {}, "Урок", inp("text", "Факт или правило — коротко и точно", 3)),
    h("div", { class: "row" }, h("label", {}, "О ком", inp("subject", "участник; пусто — общее правило")), h("label", {}, "Вид", kind)),
    h("label", {}, "Экзаменационный вопрос", inp("question", "Вопрос, на котором агент без урока ошибся бы", 2)),
    h("label", {}, "Ключ", inp("answer_key", "Правильный ответ в одну фразу")),
    h("div", { class: "row" }, h("label", {}, "Обязательные слова", inp("must", "через |, например: нет|не может")),
      h("label", {}, "Слова-ошибки", inp("must_not", "через |"))),
    h("label", { class: "chk" }, active, " урок включён"));
  const body = () => ({ text: f.text.value.trim(), subject: f.subject.value.trim(), kind: kind.value, question: f.question.value.trim(), answer_key: f.answer_key.value.trim(),
    must: f.must.value.trim(), must_not: f.must_not.value.trim(), active: active.checked });
  const save = h("button", { class: "btn amber small", hidden: !l, onclick: async () => {
    if (f.text.value.trim().length < 5) return f.text.focus();
    try { await api("/api/aj/lessons" + (l ? "/" + l.id : ""), { method: l ? "PUT" : "POST", body: body() }); toast(l ? "Урок изменён" : "Урок добавлен"); done(); }
    catch (e) { toast(e.message, true); } } }, l ? "Сохранить" : "Добавить урок");
  const draft = l ? null : h("button", { class: "btn ghost small", onclick: async e => {
    if (raw.value.trim().length < 5) return raw.focus();
    const b = e.currentTarget; b.disabled = true; b.textContent = "Ева составляет урок…";
    try {
      const x = await api("/api/aj/lessons/draft", { method: "POST", body: { text: raw.value.trim() } });
      for (const k of Object.keys(f)) f[k].value = x[k] || "";
      kind.value = x.kind; fields.hidden = false; save.hidden = false;
    } catch (err) { toast(err.message, true); }
    b.disabled = false; b.textContent = "Составить урок";
  } }, "Составить урок");
  const manual = l ? null : h("button", { class: "btn ghost small", onclick: () => { f.text.value = raw.value; fields.hidden = false; save.hidden = false; } }, "Заполнить вручную");
  return h("div", { class: "aj-lesson-form" },
    l ? null : h("b", {}, "Новая поправка"), l ? null : raw,
    l ? null : h("div", { class: "aj-order-foot" }, draft, manual, h("span", { class: "grow" })),
    fields, h("div", { class: "aj-order-foot" }, h("span", { class: "grow" }), l ? h("button", { class: "btn ghost small", onclick: done }, "Отмена") : null, save));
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
