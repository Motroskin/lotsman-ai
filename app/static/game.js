"use strict";
/* Лоцман — штабная игра: прогон замысла через риски.
   Каждая находка, решение и ход среды пересчитывают вероятность срыва на сервере (Монте-Карло, PERT, Байес). */

const GM = { id: null, d: null, v: 0, timer: 0, tab: "feed", comp: null, busy: false };
const CAT_CLS = { log: "c-log", pol: "c-pol", phys: "c-phys" };
const ICD = [["почти исключено", 0.03, "1–5%"], ["очень маловероятно", 0.12, "5–20%"], ["маловероятно", 0.32, "20–45%"],
  ["равные шансы", 0.5, "45–55%"], ["вероятно", 0.68, "55–80%"], ["очень вероятно", 0.88, "80–95%"], ["почти наверняка", 0.97, "95–99%"]];
const STRENGTH = [[0.2, "сильно"], [0.5, "умеренно"], [0.8, "слабо"], [1.25, "слабо"], [2, "умеренно"], [5, "сильно"]];
const REL_W = { a: 1, c: 0.7, d: 0.35, f: 0.5 };
const KIND = { start: ["Начало", "flag"], finding: ["Находка", "search"], inject: ["Вводная", "bolt"], decision: ["Решение", "check"],
  note: ["Заметка", "edit"], set: ["Факт", "pin"], turn: ["Ход среды", "dice"], factor: ["Фактор", "plus"], plan: ["Замысел", "gear"], join: ["Участник", "user"] };
Object.assign(ICONS, {
  flag: '<path d="M6 21V4M6 4h11l-2 4 2 4H6"/>',
  bolt: '<path d="M13 3 5 14h6l-1 7 8-11h-6z"/>',
  check: '<path d="m5 12 4.5 4.5L19 7"/>',
  pin: '<circle cx="12" cy="10" r="3"/><path d="M12 21s-6.5-5.6-6.5-11a6.5 6.5 0 0 1 13 0c0 5.4-6.5 11-6.5 11z"/>',
  dice: '<rect x="4" y="4" width="16" height="16" rx="3"/><circle cx="9" cy="9" r="1.2"/><circle cx="15" cy="15" r="1.2"/><circle cx="15" cy="9" r="1.2"/><circle cx="9" cy="15" r="1.2"/>',
  users: '<circle cx="9" cy="9" r="3"/><path d="M3.5 19c.8-3 3-4.5 5.5-4.5s4.7 1.5 5.5 4.5"/><path d="M15.5 6.5a3 3 0 0 1 0 5.5M17.5 14.8c1.4.6 2.4 1.9 3 4.2"/>',
  replay: '<path d="M4 12a8 8 0 1 0 2.4-5.7"/><path d="M4 4v4.5h4.5"/>',
  info: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5M12 8h.01"/>',
});

function fill(el, ...kids) { el.replaceChildren(...kids.flat().filter(k => k != null && k !== false)); return el; }
const pc = x => Math.round((x || 0) * 100) + "%";
const fx = x => nf(x, Math.abs(x) < 10 && x % 1 ? 1 : 0);
function oddsApply(p, lr) { if (p <= 0 || p >= 1 || lr === 1) return p; const o = p / (1 - p) * lr; return o / (1 + o); }
function riskTone(p) { return p >= 0.5 ? "bad" : p >= 0.2 ? "warn" : "ok"; }
function gmUnit() { return GM.d.game.plan.unit; }
function canDo(kind) {
  const r = GM.d.role, done = GM.d.game.status === "done";
  if (done) return kind === "note" && r !== "obs";
  return ({ finding: ["lead", "blue", "red"], note: ["lead", "blue", "red"], decision: ["lead", "blue"], inject: ["lead", "red"],
    set: ["lead"], factor: ["lead", "blue", "red"], turn: ["lead"] })[kind].includes(r);
}

/* ---------- список игр и создание ---------- */
async function gamesBlock(hero, list) {
  const tpls = await api("/api/games/templates").catch(() => []);
  hero.replaceChildren(
    h("h2", {}, "Штабная игра"),
    h("p", {}, "Прогон замысла через риски. Каждая находка, решение и ход среды пересчитывают вероятность срыва — числа считает код на сервере, ИИ в игре не участвует."),
    h("div", { class: "gm-tpls" }, ...tpls.map(t => h("button", { class: "gm-tpl" + (t.key === "blank" ? " blank" : ""), onclick: () => newGame(t) },
      h("b", {}, t.title), h("span", {}, t.about), t.factors ? h("small", {}, `${t.factors} фактора риска и подготовленные вводные`) : h("small", {}, "Пустой реестр рисков")))));
  const rows = await api("/api/games").catch(e => { list.replaceChildren(h("p", { class: "err" }, e.message)); return null; });
  if (!rows) return;
  list.replaceChildren(...(rows.length ? rows.map(g => h("a", { class: "sc-card gm-card", href: "#/scen/g" + g.id },
    h("div", { class: "gm-card-top" }, h("b", {}, g.title), g.risk ? h("span", { class: "gm-pf " + riskTone(g.risk.pf) }, "срыв " + pc(g.risk.pf)) : null),
    g.question && g.question !== g.title ? h("p", {}, g.question) : null,
    h("div", { class: "sc-stats" }, h("span", {}, g.status === "done" ? "завершена" : `ход ${g.turn} из ${g.horizon}`),
      h("span", {}, `${g.factors} факт.`), h("span", {}, `${g.members} уч.`), g.role !== "lead" ? h("span", {}, GM_ROLES[g.role].toLowerCase()) : null),
    h("small", {}, "Изменено " + fmtWhen(g.updated_at))))
    : [h("p", { class: "note" }, "Игр пока нет. Начните с шаблона выше — в нём уже есть факторы риска и вводные.")]));
}
const GM_ROLES = { lead: "Ведущий", blue: "Игрок", red: "Красная ячейка", obs: "Наблюдатель" };

function newGame(t) {
  const title = h("input", { value: t.key === "blank" ? "" : t.title, placeholder: "Например: Вывоз через Суэц в I квартале", maxlength: 140 });
  const q = h("textarea", { rows: 2, placeholder: "Какой вопрос проверяем? Например: уложимся ли в график, если…", maxlength: 1000 });
  const bg = modal("Новая игра — " + t.title.toLowerCase(), h("div", {},
    h("label", { class: "field" }, h("span", {}, "Название"), title),
    t.key === "blank" ? h("label", { class: "field" }, h("span", {}, "Вопрос игры"), q) : h("p", { class: "note" }, t.about)), close => [
    h("button", { class: "btn ghost", onclick: close }, "Отмена"),
    h("button", { class: "btn amber", onclick: async () => {
      try { const r = await api("/api/games", { method: "POST", body: { template: t.key, title: title.value.trim(), question: q.value.trim() } }); close(); go("#/scen/g" + r.id); }
      catch (e) { toast(e.message, true); } } }, "Начать игру")]);
  setTimeout(() => title.focus(), 30);
  return bg;
}

/* ---------- экран игры ---------- */
async function viewGame(id) {
  clearInterval(GM.timer);
  Object.assign(GM, { id, d: null, v: 0, tab: GM.id === id ? GM.tab : "feed", comp: GM.id === id && GM.comp ? GM.comp : { kind: "finding", fid: "", lr: null, rel: "a" } });
  try { GM.d = await api("/api/games/" + id); } catch (e) { return pageWrap(emptyState("scen", "Игра не найдена", e.message, h("a", { class: "btn ghost", href: "#/scen?m=game" }, "К списку игр"))); }
  GM.v = GM.d.game.version;
  const root = h("div", { class: "gm tab-" + GM.tab });
  GM.el = { root, head: h("header", { class: "gm-head" }), kpi: h("div", { class: "gm-kpi" }), tabs: h("div", { class: "seg gm-tabs" }),
    factors: h("section", { class: "gm-col gm-factors" }), feed: h("div", { class: "gm-feed" }), comp: h("div", { class: "gm-comp" }),
    risk: h("section", { class: "gm-col gm-risk" }) };
  const center = h("section", { class: "gm-col gm-center" }, GM.el.feed, GM.el.comp);
  root.append(GM.el.head, GM.el.kpi, GM.el.tabs, h("div", { class: "gm-body" }, GM.el.factors, center, GM.el.risk));
  $main.replaceChildren(root);
  [["feed", "Ход"], ["factors", "Факторы"], ["risk", "Риск"]].forEach(([k, l]) => GM.el.tabs.append(h("button", { class: GM.tab === k ? "on" : "", onclick: e => {
    GM.tab = k; root.className = "gm tab-" + k; [...GM.el.tabs.children].forEach(b => b.classList.toggle("on", b === e.currentTarget)); } }, l)));
  renderGame(true);
  renderComposer();
  GM.timer = setInterval(pollGame, 4000);
  PW.off = () => clearInterval(GM.timer);
}

async function pollGame() {
  if (document.hidden || !GM.d || GM.busy || !location.hash.startsWith("#/scen/g" + GM.id)) return;
  try { const r = await api(`/api/games/${GM.id}?v=${GM.v}`); if (!r.same) { GM.d = r; GM.v = r.game.version; renderGame(); } } catch (_) {}
}
async function reloadGame() {
  try { GM.d = await api("/api/games/" + GM.id); GM.v = GM.d.game.version; renderGame(); } catch (e) { toast(e.message, true); }
}

function renderGame(first) {
  const d = GM.d, g = d.game, R = d.result, P = g.plan;
  const lead = d.role === "lead";
  /* шапка */
  const steps = h("div", { class: "gm-steps", "aria-label": `Ход ${g.turn} из ${P.horizon}` }, ...Array.from({ length: P.horizon }, (_, i) =>
    h("span", { class: i + 1 < g.turn || g.status === "done" ? "past" : i + 1 === g.turn ? "now" : "" }, i + 1)));
  const turnBtn = g.status === "done" ? h("span", { class: "gm-done" }, "Игра окончена")
    : lead ? h("button", { class: "btn amber", onclick: endTurn }, icon("dice"), g.turn >= P.horizon ? "Завершить игру" : `Завершить ход ${g.turn}`) : null;
  fill(GM.el.head, 
    h("a", { class: "iconbtn", href: "#/scen?m=game", "aria-label": "К списку игр" }, icon("back")),
    h("div", { class: "gm-title" },
      h("h1", { title: lead ? "Нажмите, чтобы переименовать" : null, onclick: lead ? renameGame : null, class: lead ? "editable" : "" }, g.title),
      h("p", {}, g.question || P.brief || "")),
    h("div", { class: "gm-meta" },
      h("div", { class: "gm-turn" }, h("small", {}, g.status === "done" ? "Ходы" : "Ход"), steps),
      h("button", { class: "gm-plan", onclick: planDialog, title: "Замысел и правила" },
        h("small", {}, "Запас"), h("b", {}, `${fx(R.buffer)} ${P.unit}`)),
      h("button", { class: "gm-members", onclick: membersDialog, title: "Участники" },
        ...d.members.slice(0, 4).map(m => h("span", { class: "av r-" + m.role, title: `${m.login} — ${GM_ROLES[m.role].toLowerCase()}` }, m.login[0].toUpperCase())),
        d.members.length > 4 ? h("span", { class: "av more" }, "+" + (d.members.length - 4)) : null,
        lead ? h("span", { class: "av add", "aria-label": "Пригласить" }, icon("plus")) : null),
      gameMenu(), turnBtn));
  fill(GM.el.kpi, h("span", { class: "gm-pf " + riskTone(R.pf) }, "Срыв " + pc(R.pf)),
    h("span", {}, `P90 ${fx(R.p90)} из ${fx(R.buffer)} ${P.unit}`), h("span", {}, `ожидаемо ${fx(R.mean)}`));
  renderFactors(); renderFeed(first); renderRisk();
  if (!first) renderComposer(true);
}

function gameMenu() {
  const menu = h("div", { class: "menu", hidden: true });
  const item = (ic, t, fn) => h("button", { onclick: () => { menu.hidden = true; fn(); } }, icon(ic), t);
  menu.append(
    item("dl", "Разбор игры (.md)", () => { location.href = `/api/games/${GM.id}/report?cab=${S.cab}`; }),
    item("replay", "Переиграть с нуля", replayGame),
    item("info", "Как считается риск", howDialog),
    GM.d.game.owner_id === GM.d.me ? item("trash", "Удалить игру", async () => {
      if (!(await ask("Удалить игру?", "Журнал, факторы и участники будут удалены у всех.", "Удалить"))) return;
      try { await api("/api/games/" + GM.id, { method: "DELETE" }); go("#/scen?m=game"); } catch (e) { toast(e.message, true); } })
      : item("logout", "Выйти из игры", async () => {
        if (!(await ask("Выйти из игры?", "Вернуться сможете только по приглашению ведущего.", "Выйти"))) return;
        try { await api(`/api/games/${GM.id}/members/${GM.d.me}`, { method: "DELETE" }); go("#/scen?m=game"); } catch (e) { toast(e.message, true); } }));
  const btn = h("button", { class: "iconbtn", "aria-label": "Ещё", onclick: e => { e.stopPropagation(); menu.hidden = !menu.hidden;
    if (!menu.hidden) setTimeout(() => document.addEventListener("click", () => { menu.hidden = true; }, { once: true }), 0); } }, icon("menu"));
  return h("div", { class: "menuwrap" }, btn, menu);
}

/* ---------- факторы ---------- */
function renderFactors() {
  const d = GM.d, R = d.result, P = d.game.plan;
  const byId = Object.fromEntries(d.factors.map(f => [f.id, f]));
  const order = { open: 0, hit: 1, off: 2 };
  const fs = [...d.factors].sort((a, b) => {
    const A = R.factors[a.id], B = R.factors[b.id];
    return order[A.status] - order[B.status] || B.dpf - A.dpf || B.exp - A.exp;
  });
  fill(GM.el.factors, 
    h("div", { class: "gm-colhead" }, h("h2", {}, "Факторы риска"), canDo("factor") ? h("button", { class: "btn small ghost", onclick: () => factorDialog() }, icon("plus"), "Фактор") : null),
    fs.length ? h("div", { class: "gm-flist" }, ...fs.map(f => {
      const s = R.factors[f.id], par = byId[f.parent_id];
      const moved = s.status === "open" && (s.lr !== 1 || s.pm !== 1);
      return h("button", { class: "gm-f st-" + s.status, onclick: () => factorDialog(f) },
        h("div", { class: "gm-f-top" }, h("i", { class: "cat " + CAT_CLS[f.cat], title: d.cats[f.cat] }), h("b", {}, f.title),
          s.status === "open" && s.dpf >= 0.005 ? h("span", { class: "dpf", title: "Насколько упадёт риск срыва, если фактор исключить" }, "+" + Math.round(s.dpf * 100) + " п.п.") : null),
        s.status === "hit" ? h("div", { class: "gm-f-st hit" }, `Наступил: +${fx(s.real)} ${P.unit}`)
          : s.status === "off" ? h("div", { class: "gm-f-st off" }, "Исключён")
          : h("div", { class: "gm-f-bar" }, h("span", { class: "bar" }, h("span", { style: `width:${Math.max(1.5, s.p * 100)}%` })),
            h("b", {}, pc(s.p)), h("small", {}, `${fx(f.lo)}–${fx(f.hi)} ${P.unit}`)),
        par ? h("small", { class: "gm-f-par" }, `если «${par.title}» — ${pc(f.p_par)}`) : null,
        moved ? h("small", { class: "gm-f-mod" }, [s.lr !== 1 ? `находки ×${nf(s.lr, 2)}` : null, s.pm !== 1 ? `меры −${Math.round((1 - s.pm) * 100)}%` : null,
          s.im !== 1 ? `последствия −${Math.round((1 - s.im) * 100)}%` : null].filter(Boolean).join(", ")) : null);
    })) : emptyState("scen", "Реестр рисков пуст", "Добавьте первый фактор: что может сорвать замысел, насколько это вероятно и во что обойдётся.",
      canDo("factor") ? h("button", { class: "btn amber", onclick: () => factorDialog() }, "Добавить фактор") : null),
    h("p", { class: "gm-legend" }, h("span", {}, h("i", { class: "cat c-log" }), "логистика"), h("span", {}, h("i", { class: "cat c-pol" }), "политика"),
      h("span", {}, h("i", { class: "cat c-phys" }), "физика")));
}

function factorDialog(f) {
  const d = GM.d, P = d.game.plan, lead = d.role === "lead";
  const mine = !f || f.created_by === d.me;
  const editable = !f ? canDo("factor") : (lead || (mine && canDo("factor"))) && d.game.status !== "done";
  const v = f ? { ...f } : { title: "", cat: "log", p0: 0.32, lo: 1, ml: 2, hi: 5, parent_id: null, p_par: null, basis: "" };
  const title = h("input", { value: v.title, maxlength: 200, placeholder: "Что может сорвать замысел?" });
  let cat = v.cat;
  const catSeg = h("div", { class: "seg" }, ...Object.entries(d.cats).map(([k, l]) => h("button", { type: "button", class: (k === cat ? "on " : "") + "cs-" + k,
    onclick: e => { cat = k; [...catSeg.children].forEach(b => b.classList.toggle("on", b === e.currentTarget)); } }, l)));
  const pIn = h("input", { type: "number", min: 0, max: 100, step: 1, value: Math.round(v.p0 * 100), class: "num" });
  const chips = h("div", { class: "chips icd" }, ...ICD.map(([l, p, r]) => h("button", { type: "button", class: "chip", title: r, "data-p": p,
    onclick: () => { pIn.value = Math.round(p * 100); markIcd(); } }, l)));
  const markIcd = () => { const p = +pIn.value / 100; let best = null; ICD.forEach(([, c, r]) => { const [a, b] = r.replace("%", "").split("–").map(x => +x / 100); if (p >= a && p <= b && !best) best = c; });
    [...chips.children].forEach(b => b.classList.toggle("on", +b.dataset.p === best)); };
  pIn.addEventListener("input", markIcd); markIcd();
  const lo = h("input", { type: "number", min: 0, step: "any", value: v.lo, class: "num" }), ml = h("input", { type: "number", min: 0, step: "any", value: v.ml, class: "num" }),
    hi = h("input", { type: "number", min: 0, step: "any", value: v.hi, class: "num" });
  const others = d.factors.filter(x => !f || x.id !== f.id);
  const par = h("select", {}, h("option", { value: "" }, "Ни от чего"), ...others.map(x => h("option", { value: x.id, selected: x.id === v.parent_id }, x.title)));
  const pPar = h("input", { type: "number", min: 0, max: 100, step: 1, value: v.p_par != null ? Math.round(v.p_par * 100) : 70, class: "num" });
  const parRow = h("div", { class: "gm-inline", hidden: !v.parent_id }, h("span", {}, "если наступит — вероятность"), pPar, h("span", {}, "%"));
  par.onchange = () => { parRow.hidden = !par.value; };
  const basis = h("textarea", { rows: 2, maxlength: 2000, placeholder: "Откуда цифры: источник, расчёт или «оценка ведущего»" }, v.basis || "");
  /* помощник: последствия из лишних миль */
  const mi = h("input", { type: "number", min: 0, placeholder: "3600", class: "num" }), v1 = h("input", { type: "number", min: 1, value: 15, class: "num" }),
    v2 = h("input", { type: "number", min: 1, value: 19, class: "num" }), nv = h("input", { type: "number", min: 1, value: 1, class: "num" });
  const miOut = h("span", { class: "muted" });
  const miles = h("details", { class: "gm-miles" }, h("summary", {}, "Посчитать последствия из расстояния"),
    h("div", { class: "gm-inline wrap" }, h("span", {}, "лишних миль на рейс"), mi, h("span", {}, "скорость от"), v1, h("span", {}, "до"), v2, h("span", {}, "уз, рейсов"), nv),
    h("div", { class: "gm-inline" }, miOut, h("button", { type: "button", class: "btn small ghost", onclick: () => {
      const m = +mi.value, a = +v1.value, b = +v2.value, n = +nv.value || 1; if (!(m > 0 && a > 0 && b > 0)) return toast("Укажите мили и скорости", true);
      const days = s => m / (s * 24) * n, r1 = x => Math.round(x * 10) / 10;
      lo.value = r1(days(Math.max(a, b))); hi.value = r1(days(Math.min(a, b))); ml.value = r1(days((a + b) / 2));
      basis.value = (basis.value ? basis.value + " " : "") + `${nf(m)} миль × ${n} рейс. при ${Math.min(a, b)}–${Math.max(a, b)} уз = ${lo.value}–${hi.value} сут.`;
    } }, "Подставить")));
  const upd = () => { const m = +mi.value, a = +v1.value, b = +v2.value; miOut.textContent = m > 0 && a > 0 && b > 0 ? `≈ ${nf(m / (Math.max(a, b) * 24) * (+nv.value || 1), 1)}–${nf(m / (Math.min(a, b) * 24) * (+nv.value || 1), 1)} сут` : ""; };
  [mi, v1, v2, nv].forEach(x => x.addEventListener("input", upd));

  const s = f ? d.result.factors[f.id] : null;
  const status = s ? h("div", { class: "gm-fstat" },
    h("div", {}, h("small", {}, "Сейчас"), h("b", {}, s.status === "hit" ? "наступил" : s.status === "off" ? "исключён" : pc(s.p))),
    h("div", {}, h("small", {}, "Ожид. потери"), h("b", {}, `${fx(s.exp)} ${P.unit}`)),
    h("div", {}, h("small", {}, "Вклад в срыв"), h("b", {}, `${s.dpf >= 0 ? "+" : ""}${Math.round(s.dpf * 100)} п.п.`))) : null;
  const body = h("div", { class: "gm-fdlg" + (editable ? "" : " ro") }, status,
    h("label", { class: "field" }, h("span", {}, "Фактор"), title),
    h("div", { class: "field" }, h("span", {}, "Природа"), catSeg),
    h("div", { class: "field" }, h("span", {}, "Вероятность за всю игру"), h("div", { class: "gm-inline" }, pIn, h("span", {}, "%")), chips),
    h("div", { class: "field" }, h("span", {}, `Последствия, ${P.unit}: минимум, наиболее вероятно, максимум`), h("div", { class: "gm-inline" }, lo, ml, hi), miles),
    h("div", { class: "field" }, h("span", {}, "Зависит от"), par, parRow),
    h("label", { class: "field" }, h("span", {}, "Основание"), basis));
  if (!editable) body.querySelectorAll("input,select,textarea,.seg button,.chip,details").forEach(x => { x.disabled = true; if (x.tagName === "DETAILS") x.hidden = true; });
  const bg = modal(f ? (editable ? "Фактор риска" : f.title) : "Новый фактор риска", body, close => {
    const acts = [];
    if (f && lead && d.game.status !== "done") {
      const st = s.status;
      if (st !== "hit") acts.push(h("button", { class: "btn ghost", onclick: async () => {
        const val = await askNumber("Фактор наступил", `Во что он обошёлся, ${P.unit}? Обычно — между ${fx(f.lo)} и ${fx(f.hi)}.`, f.ml); if (val == null) return;
        await postEvent({ kind: "set", factor_id: f.id, status: "hit", real: val }); close(); } }, "Наступил"));
      if (st !== "off") acts.push(h("button", { class: "btn ghost", onclick: async () => { await postEvent({ kind: "set", factor_id: f.id, status: "off" }); close(); } }, "Исключить"));
      if (st !== "open") acts.push(h("button", { class: "btn ghost", onclick: async () => { await postEvent({ kind: "set", factor_id: f.id, status: "open" }); close(); } }, "Вернуть в игру"));
      acts.push(h("button", { class: "iconbtn", "aria-label": "Удалить фактор", title: "Удалить фактор", onclick: async () => {
        if (!(await ask("Удалить фактор?", "Находки и решения по нему останутся в журнале, но перестанут на что-то влиять.", "Удалить"))) return;
        try { await api(`/api/games/${GM.id}/factors/${f.id}`, { method: "DELETE" }); close(); reloadGame(); } catch (e) { toast(e.message, true); } } }, icon("trash")));
    }
    acts.push(h("span", { class: "grow" }), h("button", { class: "btn ghost", onclick: close }, editable ? "Отмена" : "Закрыть"));
    if (editable) acts.push(h("button", { class: "btn amber", onclick: async () => {
      const body = { title: title.value.trim(), cat, p0: Math.min(1, Math.max(0, +pIn.value / 100)), lo: +lo.value || 0, ml: +ml.value || 0, hi: +hi.value || 0,
        parent_id: par.value ? +par.value : null, p_par: par.value ? Math.min(1, Math.max(0, +pPar.value / 100)) : null, basis: basis.value.trim() };
      if (!body.title) return title.focus();
      try { await api(`/api/games/${GM.id}/factors` + (f ? "/" + f.id : ""), { method: f ? "PUT" : "POST", body }); close(); reloadGame(); }
      catch (e) { toast(e.message, true); } } }, f ? "Сохранить" : "Добавить"));
    return acts;
  });
  bg.querySelector(".modal").classList.add("wide");
  if (editable && !f) setTimeout(() => title.focus(), 30);
}

function askNumber(title, text, def) {
  return new Promise(res => {
    let done = false; const fin = v => { if (!done) { done = true; res(v); } };
    const inp = h("input", { type: "number", min: 0, step: "any", value: def, class: "num" });
    const bg = modal(title, h("div", {}, h("p", { class: "ask-text" }, text), inp), close => [
      h("button", { class: "btn ghost", onclick: () => { close(); fin(null); } }, "Отмена"),
      h("button", { class: "btn amber", onclick: () => { const v = parseFloat(String(inp.value).replace(",", ".")); if (!(v >= 0)) return inp.focus(); close(); fin(v); } }, "Записать")]);
    const obs = new MutationObserver(() => { if (!bg.isConnected) { obs.disconnect(); fin(null); } });
    obs.observe(document.body, { childList: true });
    setTimeout(() => { inp.focus(); inp.select(); }, 30);
  });
}

/* ---------- журнал хода ---------- */
function renderFeed(first) {
  const d = GM.d, P = d.game.plan, nm = Object.fromEntries(d.factors.map(f => [f.id, f.title]));
  const near = GM.el.feed.scrollHeight - GM.el.feed.scrollTop - GM.el.feed.clientHeight < 80;
  const items = [];
  let turn = 0, prev = null;
  for (const e of d.events) {
    if (e.turn !== turn && e.kind !== "turn") { turn = e.turn; items.push(h("div", { class: "gm-turnsep" }, h("span", {}, "Ход " + turn))); }
    const r = e.risk, dl = r && prev ? r.pf - prev.pf : 0;
    const [kl, ki] = KIND[e.kind] || ["Запись", "edit"];
    const dt = e.data || {};
    const eff = [];
    if (e.factor_id && nm[e.factor_id]) eff.push(h("span", { class: "ef-f" }, nm[e.factor_id]));
    if (dt.lr) eff.push(h("span", {}, (dt.lr > 1 ? "подтверждает" : "опровергает") + " · " + (STRENGTH.find(s => Math.abs(s[0] - dt.lr) < 1e-6)?.[1] || "×" + dt.lr)
      + (dt.rel && dt.rel !== "a" ? " · источник " + d.rel[dt.rel] : "")));
    if (dt.status) eff.push(h("span", {}, dt.status === "hit" ? `наступил: +${fx(dt.real)} ${P.unit}` : dt.status === "off" ? "исключён" : "снова открыт"));
    if (dt.dp) eff.push(h("span", {}, `вероятность −${Math.round(dt.dp * 100)}%`));
    if (dt.di) eff.push(h("span", {}, `последствия −${Math.round(dt.di * 100)}%`));
    if (dt.cost) eff.push(h("span", {}, `цена ${fx(dt.cost)} ${P.unit}`));
    if (dt.buf) eff.push(h("span", {}, `запас +${fx(dt.buf)} ${P.unit}`));
    const mine = e.user_id === d.me, delOk = !["start", "turn", "factor", "plan", "join"].includes(e.kind) && (d.role === "lead" || (mine && d.role !== "obs"));
    items.push(h("article", { class: "gm-ev k-" + e.kind + (e.kind === "turn" ? " sys" : "") },
      h("span", { class: "gm-ev-ic" }, icon(ki)),
      h("div", { class: "gm-ev-body" },
        h("div", { class: "gm-ev-meta" }, h("b", {}, kl), e.login && e.kind !== "turn" ? h("span", {}, e.login) : null, h("time", {}, fmtWhen(e.created_at)),
          delOk ? h("button", { class: "gm-ev-del", "aria-label": "Удалить запись", title: "Удалить запись", onclick: () => delEvent(e) }, icon("close")) : null),
        h("p", {}, e.text),
        eff.length ? h("div", { class: "gm-ev-eff" }, ...eff) : null),
      r && prev && Math.abs(dl) >= 0.005 ? h("span", { class: "gm-delta " + (dl > 0 ? "up" : "down"), title: "Вероятность срыва после этой записи" },
        `${pc(prev.pf)} → ${pc(r.pf)}`) : null));
    if (r) prev = r;
  }
  if (d.game.status === "done") {
    const R = d.result, ok = R.p90 <= R.buffer + 1e-9;
    items.push(h("div", { class: "gm-final " + (ok ? "ok" : "bad") },
      h("b", {}, ok ? "Уложились в запас" : "Запаса не хватило"),
      h("p", {}, `Потери ${fx(R.p50)} ${P.unit} при запасе ${fx(R.buffer)}${R.cost ? `, из них цена решений ${fx(R.cost)}` : ""}.`),
      h("div", { class: "row" }, h("a", { class: "btn small ghost", href: `/api/games/${GM.id}/report?cab=${S.cab}` }, icon("dl"), "Разбор (.md)"),
        h("button", { class: "btn small ghost", onclick: replayGame }, icon("replay"), "Переиграть"))));
  }
  fill(GM.el.feed, ...items);
  if (first || near) GM.el.feed.scrollTop = GM.el.feed.scrollHeight;
}

async function delEvent(e) {
  if (!(await ask("Удалить запись?", "Модель пересчитается без неё.", "Удалить"))) return;
  try { await api(`/api/games/${GM.id}/events/${e.id}`, { method: "DELETE" }); reloadGame(); } catch (x) { toast(x.message, true); }
}

/* ---------- композитор: находка, решение, вводная, факт, заметка ---------- */
function renderComposer(soft) {
  const d = GM.d, C = GM.comp, P = d.game.plan;
  const kinds = [["finding", "Находка"], ["decision", "Решение"], ["inject", "Вводная"], ["set", "Факт"], ["note", "Заметка"]].filter(([k]) => canDo(k));
  if (!kinds.length) { fill(GM.el.comp, h("p", { class: "note gm-ro" }, d.game.status === "done" ? "Игра окончена." : "Вы наблюдатель: журнал и модель обновляются сами.")); return; }
  if (!kinds.some(([k]) => k === C.kind)) C.kind = kinds[0][0];
  if (soft && GM.el.comp.contains(document.activeElement)) { paintPreview(); return; }
  const ta = h("textarea", { rows: 2, maxlength: 4000, placeholder: {
    finding: "Что выяснили? Например: страховщики подняли ставки за проход Красным морем",
    decision: "Что решаем? Например: заранее заложить обход для двух последних рейсов",
    inject: "Вводная для игроков. Например: у входа в канал выросла очередь",
    set: "Что произошло (можно оставить пустым)", note: "Мысль, вопрос, вывод для разбора" }[C.kind], "aria-label": "Текст записи",
    onkeydown: e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send(); } }, oninput: function () { C.text = this.value; autoGrow.call(this); } }, C.text || "");
  const fsel = h("select", { class: "inp", "aria-label": "Фактор", onchange: () => { C.fid = fsel.value; paintPreview(); } },
    h("option", { value: "" }, C.kind === "decision" ? "Общее решение, без фактора" : "Без фактора"),
    ...d.factors.filter(f => C.kind === "set" || d.result.factors[f.id].status !== "off" || C.kind === "note")
      .map(f => h("option", { value: f.id, selected: String(f.id) === String(C.fid) }, f.title)));
  const row = h("div", { class: "gm-comp-row" });
  let row2 = null;
  const num = (key, label, suffix, max) => h("label", { class: "gm-num" }, h("span", {}, label),
    h("input", { type: "number", min: 0, max, step: "any", value: C[key] ?? "", oninput: function () { C[key] = this.value; paintPreview(); } }), h("span", {}, suffix));
  if (C.kind === "finding" || C.kind === "inject") {
    const btn = ([lr, l], i) => h("button", { type: "button", class: (Math.abs((C.lr || 0) - lr) < 1e-6 ? "on " : "") + (i < 3 ? "neg" : "pos"),
      onclick: () => { C.lr = Math.abs((C.lr || 0) - lr) < 1e-6 ? null : lr; [...seg.querySelectorAll("button")].forEach((b, j) => b.classList.toggle("on", Math.abs((C.lr || 0) - STRENGTH[j][0]) < 1e-6)); paintPreview(); } }, l);
    const seg = h("div", { class: "gm-lr", role: "group", "aria-label": "Сила находки" },
      h("div", { class: "grp" }, h("span", { class: "lbl" }, "Опровергает"), ...STRENGTH.slice(0, 3).map((x, i) => btn(x, i))),
      h("div", { class: "grp" }, h("span", { class: "lbl" }, "Подтверждает"), ...STRENGTH.slice(3).map((x, i) => btn(x, i + 3))));
    const rel = h("select", { class: "inp", "aria-label": "Надёжность источника", onchange: () => { C.rel = rel.value; paintPreview(); } },
      ...Object.entries(d.rel).map(([k, l]) => h("option", { value: k, selected: k === C.rel }, "Источник: " + l)));
    fsel.onchange = () => { C.fid = fsel.value; renderComposer(); };
    fill(row, fsel, C.fid ? rel : null);
    if (C.fid) row2 = seg;
  } else if (C.kind === "decision") {
    fill(row, fsel, num("dp", "вероятность −", "%", 100), num("di", "последствия −", "%", 100), num("cost", "цена", P.unit), num("buf", "запас +", P.unit));
  } else if (C.kind === "set") {
    C.status = C.status || "hit";
    const seg = h("div", { class: "seg" }, ...[["hit", "Наступил"], ["off", "Исключён"], ["open", "Снова открыт"]].map(([k, l]) => h("button", { type: "button", class: C.status === k ? "on" : "",
      onclick: () => { C.status = k; renderComposer(); } }, l)));
    fill(row, fsel, seg, C.status === "hit" ? num("real", "последствие", P.unit) : null);
  }
  const msel = C.kind === "inject" && d.role === "lead" ? (d.game.plan.msel || []).map((m, i) => ({ ...m, i })).filter(m => !m.used && m.turn <= d.game.turn) : [];
  GM.el.prev = h("div", { class: "gm-prev" });
  const sendBtn = h("button", { class: "btn amber", onclick: send, title: "Ctrl + Enter" }, "Записать");
  fill(GM.el.comp, 
    h("div", { class: "gm-comp-kinds seg" }, ...kinds.map(([k, l]) => h("button", { class: k === C.kind ? "on" : "", onclick: () => { C.kind = k; renderComposer(); } }, l))),
    msel.length ? h("div", { class: "gm-msel" }, h("small", {}, "Подготовленные вводные"), ...msel.map(m => h("button", { class: "chip", title: m.text, onclick: () => {
      Object.assign(C, { text: m.text, fid: m.factor_id ? String(m.factor_id) : "", lr: m.lr || null, rel: "a", msel: m.i }); renderComposer(); } }, m.text.replace(/^Учебная вводная:\s*/, "")))) : null,
    h("div", { class: "gm-comp-main" }, ta, sendBtn), row.childNodes.length ? row : null, row2, GM.el.prev);
  autoGrow.call(ta);
  paintPreview();
  async function send() {
    const body = { kind: C.kind, text: (C.text || "").trim(), factor_id: C.fid ? +C.fid : null };
    if (C.kind === "finding" || C.kind === "inject") Object.assign(body, { lr: C.fid ? C.lr : null, rel: C.rel || "a", msel: C.msel ?? null });
    if (C.kind === "decision") for (const k of ["dp", "di"]) { if (+C[k]) body[k] = Math.min(1, +C[k] / 100); }
    if (C.kind === "decision") for (const k of ["cost", "buf"]) { if (+C[k]) body[k] = +C[k]; }
    if (C.kind === "set") { if (!C.fid) return toast("Выберите фактор", true); body.status = C.status; if (C.status === "hit" && C.real !== "" && C.real != null) body.real = +C.real; }
    if (!body.text && C.kind === "note") return ta.focus();
    if (!body.text && !body.factor_id && C.kind !== "decision") return ta.focus();
    sendBtn.disabled = true;
    const ok = await postEvent(body);
    sendBtn.disabled = false;
    if (ok) { Object.assign(C, { text: "", msel: null, dp: "", di: "", cost: "", buf: "", real: "" }); renderComposer(); }
  }
}

function paintPreview() {
  const el = GM.el.prev; if (!el) return;
  const C = GM.comp, d = GM.d, f = d.factors.find(x => String(x.id) === String(C.fid));
  const s = f && d.result.factors[f.id];
  el.replaceChildren();
  if (!s || s.status !== "open") return;
  if ((C.kind === "finding" || C.kind === "inject") && !C.lr) { el.append("Отметьте: находка подтверждает фактор или опровергает"); return; }
  let p2 = null;
  if ((C.kind === "finding" || C.kind === "inject") && C.lr) p2 = oddsApply(s.p, Math.pow(C.lr, REL_W[C.rel || "a"]));
  if (C.kind === "decision" && +C.dp) p2 = s.p * (1 - Math.min(100, +C.dp) / 100);
  if (p2 == null) return;
  el.append(h("span", {}, `«${f.title.length > 34 ? f.title.slice(0, 33) + "…" : f.title}»: `), h("b", {}, pc(s.p)), " → ", h("b", { class: p2 > s.p ? "up" : "down" }, pc(p2)));
}

async function postEvent(body) {
  GM.busy = true;
  try { await api(`/api/games/${GM.id}/events`, { method: "POST", body }); await reloadGame(); return true; }
  catch (e) { toast(e.message, true); return false; } finally { GM.busy = false; }
}

/* ---------- панель риска ---------- */
function renderRisk() {
  const d = GM.d, R = d.result, P = d.game.plan;
  const pts = d.events.filter(e => e.risk);
  const prevTurn = [...pts].reverse().find(e => e.turn < d.game.turn && e.kind === "turn");
  const base = prevTurn ? prevTurn.risk.pf : pts[0]?.risk.pf;
  const dl = base != null ? R.pf - base : 0;
  fill(GM.el.risk, 
    h("div", { class: "gm-big " + riskTone(R.pf) },
      h("small", {}, "Вероятность срыва"),
      h("b", {}, pc(R.pf)),
      Math.abs(dl) >= 0.005 ? h("span", { class: "gm-delta " + (dl > 0 ? "up" : "down") }, `${dl > 0 ? "+" : "−"}${Math.round(Math.abs(dl) * 100)} п.п. ${prevTurn ? "за ход" : "с начала"}`) : null,
      h("p", {}, `потери превысят запас ${fx(R.buffer)} ${P.unit}`)),
    h("div", { class: "gm-nums" },
      h("div", {}, h("small", {}, "Медиана"), h("b", {}, fx(R.p50))), h("div", {}, h("small", {}, "P90"), h("b", {}, fx(R.p90))),
      h("div", {}, h("small", {}, "Ожидаемо"), h("b", {}, fx(R.mean))), h("div", {}, h("small", {}, "Решения"), h("b", {}, fx(R.cost)))),
    h("div", { class: "gm-chart" }, h("div", { class: "gm-ch-h" }, h("b", {}, "Динамика риска"), h("small", {}, "после каждой записи")), dynChart(pts)),
    h("div", { class: "gm-chart" }, h("div", { class: "gm-ch-h" }, h("b", {}, "Распределение потерь"), h("small", {}, P.unit + ", 3000 прогонов")), histChart(R, P)),
    h("button", { class: "gm-how", onclick: howDialog }, icon("info"), "Как считается"));
}

function svgEl(tag, attrs, ...kids) { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [k, v] of Object.entries(attrs || {})) if (v != null) e.setAttribute(k, v); kids.forEach(k => k && e.append(k)); return e; }

function dynChart(pts) {
  const W = 320, H = 132, L = 30, T = 8, B = 20, Rr = 6, iw = W - L - Rr, ih = H - T - B;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, class: "gm-svg", role: "img", "aria-label": "Динамика вероятности срыва по ходу игры" });
  [0, 0.5, 1].forEach(y => { const yy = T + ih * (1 - y); svg.append(svgEl("line", { x1: L, x2: W - Rr, y1: yy, y2: yy, class: "grid" }), svgEl("text", { x: L - 5, y: yy + 3.5, class: "ax", "text-anchor": "end" }, document.createTextNode(Math.round(y * 100) + "%"))); });
  if (!pts.length) return svg;
  const n = pts.length, X = i => L + (n === 1 ? iw / 2 : iw * i / (n - 1)), Y = p => T + ih * (1 - p);
  let t = pts[0].turn;
  pts.forEach((e, i) => { if (e.turn !== t && i) { t = e.turn; const x = (X(i) + X(i - 1)) / 2; svg.append(svgEl("line", { x1: x, x2: x, y1: T, y2: T + ih, class: "turn" }), svgEl("text", { x: x + 3, y: H - 6, class: "ax" }, document.createTextNode("ход " + t))); } });
  svg.append(svgEl("path", { d: pts.map((e, i) => (i ? "L" : "M") + X(i).toFixed(1) + " " + Y(e.risk.pf).toFixed(1)).join(" ") + ` L${X(n - 1).toFixed(1)} ${T + ih} L${X(0).toFixed(1)} ${T + ih}Z`, class: "area" }));
  svg.append(svgEl("path", { d: pts.map((e, i) => (i ? "L" : "M") + X(i).toFixed(1) + " " + Y(e.risk.pf).toFixed(1)).join(" "), class: "line" }));
  pts.forEach((e, i) => { const c = svgEl("circle", { cx: X(i), cy: Y(e.risk.pf), r: e.kind === "turn" ? 3.6 : 2.6, class: "pt k-" + e.kind });
    c.append(svgEl("title", {}, document.createTextNode(`${KIND[e.kind]?.[0] || ""}: ${e.text}\nсрыв ${pc(e.risk.pf)}, P90 ${fx(e.risk.p90)}`))); svg.append(c); });
  return svg;
}

function histChart(R, P) {
  const W = 320, H = 110, L = 6, T = 6, B = 20, iw = W - L * 2, ih = H - T - B;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, class: "gm-svg", role: "img", "aria-label": "Распределение потерь" });
  const hs = R.hist; if (!hs) return svg;
  const mx = Math.max(...hs.n, 1), bw = iw / hs.n.length, step = (hs.hi - hs.lo) / hs.n.length;
  const xv = v => L + (v - hs.lo) / (hs.hi - hs.lo) * iw;
  hs.n.forEach((c, i) => { if (!c) return; const x = L + i * bw, hh = Math.max(1, c / mx * ih), mid = hs.lo + step * (i + 0.5);
    svg.append(svgEl("rect", { x: x + 0.5, y: T + ih - hh, width: Math.max(1, bw - 1), height: hh, class: mid > R.buffer ? "bar bad" : "bar" })); });
  const bx = Math.min(W - L, Math.max(L, xv(R.buffer)));
  svg.append(svgEl("line", { x1: bx, x2: bx, y1: T - 2, y2: T + ih, class: "buf" }));
  svg.append(svgEl("text", { x: bx + (bx > W - 70 ? -4 : 4), y: T + 9, class: "ax", "text-anchor": bx > W - 70 ? "end" : "start" }, document.createTextNode("запас " + fx(R.buffer))));
  svg.append(svgEl("text", { x: L, y: H - 6, class: "ax" }, document.createTextNode(fx(hs.lo))), svgEl("text", { x: W - L, y: H - 6, class: "ax", "text-anchor": "end" }, document.createTextNode(fx(hs.hi))));
  return svg;
}

/* ---------- ход среды, замысел, участники ---------- */
async function endTurn() {
  const g = GM.d.game, P = g.plan, last = g.turn >= P.horizon;
  const txt = P.roll ? `Система проверит каждый открытый фактор: наступил ли он на этом ходе. Бросок зависит от текущих вероятностей и не переигрывается.${last ? " Это последний ход — после него игра закончится." : ""}`
    : `Ход ${g.turn} будет закрыт.${last ? " Это последний ход — после него игра закончится." : ""}`;
  if (!(await ask(last ? "Завершить игру?" : `Завершить ход ${g.turn}?`, txt, last ? "Завершить игру" : "Завершить ход", false))) return;
  GM.busy = true;
  try {
    const r = await api(`/api/games/${GM.id}/turn`, { method: "POST" });
    const nm = Object.fromEntries(GM.d.factors.map(f => [f.id, f.title]));
    toast(r.hits.length ? "Наступило: " + r.hits.map(x => nm[x.fid]).join(", ") : P.roll ? "Ни один фактор не наступил" : "Ход закрыт", r.hits.length > 0);
    await reloadGame();
  } catch (e) { toast(e.message, true); } finally { GM.busy = false; }
}

function renameGame() {
  const g = GM.d.game, inp = h("input", { value: g.title, maxlength: 140 }), q = h("textarea", { rows: 3, maxlength: 1000 }, g.question || "");
  modal("Игра", h("div", {}, h("label", { class: "field" }, h("span", {}, "Название"), inp), h("label", { class: "field" }, h("span", {}, "Вопрос игры"), q)), close => [
    h("button", { class: "btn ghost", onclick: close }, "Отмена"),
    h("button", { class: "btn amber", onclick: async () => { try { await api("/api/games/" + GM.id, { method: "PUT", body: { title: inp.value.trim(), question: q.value.trim() } }); close(); reloadGame(); } catch (e) { toast(e.message, true); } } }, "Сохранить")]);
}

function planDialog() {
  const g = GM.d.game, P = g.plan, lead = GM.d.role === "lead" && g.status !== "done";
  const brief = h("textarea", { rows: 3, maxlength: 2000, placeholder: "Что делаем, какими силами и в какие сроки" }, P.brief || "");
  const buf = h("input", { type: "number", min: 0, step: "any", value: P.buffer, class: "num" });
  const unit = h("input", { value: P.unit, maxlength: 16, class: "num wide" });
  const hor = h("input", { type: "number", min: Math.max(1, g.turn), max: 12, value: P.horizon, class: "num" });
  let roll = P.roll;
  const seg = h("div", { class: "seg" }, ...[[true, "Бросок системы"], [false, "Решает ведущий"]].map(([v, l]) => h("button", { type: "button", class: v === roll ? "on" : "",
    onclick: e => { roll = v; [...seg.children].forEach(b => b.classList.toggle("on", b === e.currentTarget)); } }, l)));
  const body = h("div", {},
    h("label", { class: "field" }, h("span", {}, "Замысел"), brief),
    h("div", { class: "gm-inline wrap" }, h("label", { class: "field" }, h("span", {}, "Запас"), buf), h("label", { class: "field" }, h("span", {}, "Единицы"), unit),
      h("label", { class: "field" }, h("span", {}, "Ходов"), hor)),
    h("div", { class: "field" }, h("span", {}, "Ход среды"), seg,
      h("p", { class: "note" }, "Бросок: в конце каждого хода система сама решает, какие факторы наступили, — по их текущим вероятностям. Оставшийся риск тает с каждым ходом. «Решает ведущий»: факторы наступают только по записи «Факт».")),
    h("p", { class: "note" }, "Риск срыва — вероятность того, что потери превысят запас."));
  if (!lead) body.querySelectorAll("input,textarea,.seg button").forEach(x => { x.disabled = true; });
  modal("Замысел и правила", body, close => lead ? [h("button", { class: "btn ghost", onclick: close }, "Отмена"),
    h("button", { class: "btn amber", onclick: async () => {
      try { await api("/api/games/" + GM.id, { method: "PUT", body: { plan: { brief: brief.value.trim(), buffer: +buf.value || 0, unit: unit.value.trim() || "сут", horizon: +hor.value || P.horizon, roll } } }); close(); reloadGame(); }
      catch (e) { toast(e.message, true); } } }, "Сохранить")] : [h("button", { class: "btn ghost", onclick: close }, "Закрыть")]);
}

function membersDialog() {
  const d = GM.d, lead = d.role === "lead";
  const list = h("div", { class: "gm-mlist" }, ...d.members.map(m => h("div", { class: "gm-m" },
    h("span", { class: "av r-" + m.role }, m.login[0].toUpperCase()), h("b", { class: "grow" }, m.login, m.user_id === d.me ? h("small", {}, " (вы)") : null),
    lead && m.user_id !== d.game.owner_id ? h("select", { class: "inp", onchange: async e => { try { await api(`/api/games/${GM.id}/members/${m.user_id}`, { method: "PUT", body: { role: e.target.value } }); reloadGame(); } catch (x) { toast(x.message, true); } } },
      ...Object.entries(GM_ROLES).map(([k, l]) => h("option", { value: k, selected: k === m.role }, l))) : h("span", { class: "muted" }, GM_ROLES[m.role]),
    lead && m.user_id !== d.game.owner_id ? h("button", { class: "iconbtn", "aria-label": "Убрать из игры", onclick: async () => {
      try { await api(`/api/games/${GM.id}/members/${m.user_id}`, { method: "DELETE" }); bg.remove(); reloadGame(); membersDialog(); } catch (x) { toast(x.message, true); } } }, icon("close")) : null)));
  const login = h("input", { placeholder: "Логин коллеги", autocomplete: "off" });
  const role = h("select", {}, ...Object.entries(GM_ROLES).filter(([k]) => k !== "lead").map(([k, l]) => h("option", { value: k }, l)));
  const invite = lead ? h("div", { class: "gm-invite" }, login, role, h("button", { class: "btn amber", onclick: async () => {
    if (!login.value.trim()) return login.focus();
    try { await api(`/api/games/${GM.id}/members`, { method: "POST", body: { login: login.value.trim(), role: role.value } }); bg.remove(); await reloadGame(); membersDialog(); toast("Участник добавлен"); }
    catch (x) { toast(x.message, true); } } }, "Пригласить")) : null;
  const bg = modal("Участники", h("div", {}, list, invite,
    h("dl", { class: "gm-roles" },
      h("dt", {}, "Ведущий"), h("dd", {}, "Замысел, факторы, факты, завершение ходов."),
      h("dt", {}, "Игрок"), h("dd", {}, "Находки, решения, факторы."),
      h("dt", {}, "Красная ячейка"), h("dd", {}, "Вводные против замысла, находки, факторы."),
      h("dt", {}, "Наблюдатель"), h("dd", {}, "Видит всё, ничего не меняет.")),
    h("p", { class: "note" }, "Пригласить можно пользователя Лоцмана с подключённым кабинетом «" + CAB_NAMES[S.cab] + "». Игра появится у него в «Сценариях».")),
    close => [h("button", { class: "btn ghost", onclick: close }, "Готово")]);
  if (lead) setTimeout(() => login.focus(), 30);
}

async function replayGame() {
  if (!(await ask("Переиграть?", "Будет создана новая игра с тем же замыслом и исходными оценками факторов: пустой журнал и новый бросок. Эта игра останется как есть.", "Переиграть", false))) return;
  try { const r = await api(`/api/games/${GM.id}/replay`, { method: "POST" }); go("#/scen/g" + r.id); } catch (e) { toast(e.message, true); }
}

function howDialog() {
  modal("Как считается риск", h("div", { class: "gm-how-txt" },
    h("p", {}, h("b", {}, "Фактор риска"), " — событие с вероятностью за всю игру и последствиями «минимум — наиболее вероятно — максимум». Последствия разыгрываются по распределению PERT: оно гладкое и тяготеет к наиболее вероятному значению."),
    h("p", {}, h("b", {}, "Связь"), ": фактор может зависеть от другого — «если А наступит, вероятность Б такая-то»."),
    h("p", {}, h("b", {}, "Находка"), " умножает шансы фактора на силу свидетельства (формула Байеса): «слабо» ×1,25, «умеренно» ×2, «сильно» ×5, и наоборот для опровержений. Сомнительный источник двигает оценку слабее."),
    h("p", {}, h("b", {}, "Решение"), " снижает вероятность или последствия, может стоить времени и добавлять запас."),
    h("p", {}, h("b", {}, "Риск срыва"), " — доля из 3000 прогонов, где потери (наступившие последствия плюс цена решений) превысили запас. Прогоны используют одни и те же случайные числа, поэтому разница между записями — эффект записи, а не шум."),
    h("p", {}, h("b", {}, "Ход среды"), ": в конце хода каждый открытый фактор может наступить с одинаковой вероятностью на каждом ходе. Чем меньше ходов осталось, тем меньше остаточный риск. Бросок задан зерном игры и не переигрывается."),
    h("p", {}, h("b", {}, "Вклад в срыв"), " — на сколько процентных пунктов упал бы риск срыва без этого фактора.")),
    close => [h("button", { class: "btn ghost", onclick: close }, "Понятно")]).querySelector(".modal").classList.add("wide");
}
