"""Штабная игра: прогон сценария с динамической моделью риска.

Модель (всё считается кодом на сервере, ИИ в игре не участвует):
  * Факторы риска — события с вероятностью за всю игру и последствиями «мин / наиболее вероятно / макс»
    в единицах плана (по умолчанию судосутки). Последствия — распределение PERT (бета), как в
    расчётах рисков графиков. Фактор может зависеть от другого: «если А наступит — вероятность Б = X».
  * Находки и вводные меняют вероятность фактора по Байесу: шансы × отношение правдоподобия (LR).
    Сила LR ослабляется надёжностью источника (по мотивам шкалы Адмиралтейства A–F).
  * Решения снижают вероятность или последствия, могут стоить времени и добавлять запас.
  * Монте-Карло (3000 прогонов, общие случайные числа на фактор, поэтому соседние оценки сравнимы):
    потери = наступившие последствия + цена решений; риск срыва = P(потери > запаса).
  * Ход среды: у каждого открытого фактора одинаковая вероятность наступить на каждом ходе,
    h = 1 − (1 − p)^(1/ходов). Оставшийся риск тает по мере ходов: p_ост = 1 − (1 − h)^(ходов осталось).
    Бросок детерминирован зерном игры, его нельзя переиграть.
Состояние игры выводится из журнала событий: удалили событие — модель пересчиталась.
"""
import json
import math
import os
import random
import re
import threading
from collections import OrderedDict

from fastapi import Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import db

N_RUNS = 3000
CATS = {"log": "Логистика", "pol": "Политика", "phys": "Физика"}
ROLES = {"lead": "Ведущий", "blue": "Игрок", "red": "Красная ячейка", "obs": "Наблюдатель"}
# Надёжность источника → показатель степени для LR (1 — полная сила, 0 — не влияет)
REL = {"a": 1.0, "c": 0.7, "d": 0.35, "f": 0.5}
REL_NAMES = {"a": "надёжный", "c": "обычно надёжный", "d": "сомнительный", "f": "не оценить"}
LRS = (0.2, 0.5, 0.8, 1.25, 2.0, 5.0)

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
  id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, domain TEXT NOT NULL DEFAULT 'sea',
  title TEXT NOT NULL, question TEXT, plan TEXT NOT NULL, turn INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'active', seed INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1,
  created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS game_members (
  game_id INTEGER NOT NULL, user_id INTEGER NOT NULL, role TEXT NOT NULL, joined_at REAL NOT NULL,
  PRIMARY KEY (game_id, user_id)
);
CREATE INDEX IF NOT EXISTS game_members_u ON game_members(user_id);
CREATE TABLE IF NOT EXISTS game_factors (
  id INTEGER PRIMARY KEY, game_id INTEGER NOT NULL, title TEXT NOT NULL, cat TEXT NOT NULL,
  p0 REAL NOT NULL, lo REAL NOT NULL, ml REAL NOT NULL, hi REAL NOT NULL,
  parent_id INTEGER, p_par REAL, basis TEXT, created_by INTEGER, sort INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS game_factors_g ON game_factors(game_id);
CREATE TABLE IF NOT EXISTS game_events (
  id INTEGER PRIMARY KEY, game_id INTEGER NOT NULL, turn INTEGER NOT NULL, kind TEXT NOT NULL,
  user_id INTEGER, text TEXT, factor_id INTEGER, data TEXT, risk TEXT, created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS game_events_g ON game_events(game_id, id);
"""


def init():
    db.conn().executescript(SCHEMA)


# ---------- математика ----------

def pert_params(lo, ml, hi):
    if hi - lo <= 1e-9:
        return None
    ml = min(max(ml, lo), hi)
    return 1 + 4 * (ml - lo) / (hi - lo), 1 + 4 * (hi - ml) / (hi - lo)


def pert_mean(lo, ml, hi):
    return (lo + 4 * ml + hi) / 6


_streams, _slock = OrderedDict(), threading.Lock()


def _stream(seed, fid, lo, ml, hi):
    """Общие случайные числа фактора: равномерные для наступления и выборка PERT для последствий."""
    key = (seed, fid, lo, ml, hi)
    with _slock:
        if key in _streams:
            _streams.move_to_end(key)
            return _streams[key]
    ru = random.Random(f"{seed}:{fid}:u")
    us = [ru.random() for _ in range(N_RUNS)]
    pp = pert_params(lo, ml, hi)
    if pp:
        rb = random.Random(f"{seed}:{fid}:b")
        vals = [lo + (hi - lo) * rb.betavariate(*pp) for _ in range(N_RUNS)]
    else:
        vals = [lo] * N_RUNS
    with _slock:
        _streams[key] = (us, vals)
        while len(_streams) > 400:
            _streams.popitem(last=False)
    return us, vals


def odds_apply(p, lr):
    p = min(max(p, 0.0), 1.0)
    if p <= 0 or p >= 1 or lr == 1:
        return p
    o = p / (1 - p) * lr
    return o / (1 + o)


def topo(factors):
    by = {f["id"]: f for f in factors}
    out, seen = [], set()

    def visit(f, depth=0):
        if f["id"] in seen or depth > 50:
            return
        par = by.get(f.get("parent_id"))
        if par:
            visit(par, depth + 1)
        seen.add(f["id"])
        out.append(f)
    for f in factors:
        visit(f)
    return out


def derive(plan, factors, events):
    """Состояние модели по журналу: модификаторы факторов, статусы, цена решений, добавленный запас."""
    st = {f["id"]: {"lr": 1.0, "pm": 1.0, "im": 1.0, "status": "open", "real": None} for f in factors}
    cost = buf = 0.0
    for e in events:
        d = e.get("data") or {}
        fid = e.get("factor_id")
        s = st.get(fid)
        k = e["kind"]
        if k in ("finding", "inject") and s and d.get("lr"):
            s["lr"] *= float(d["lr"]) ** REL.get(d.get("rel", "a"), 1.0)
        if k == "decision":
            cost += float(d.get("cost") or 0)
            buf += float(d.get("buf") or 0)
            if s:
                s["pm"] *= 1 - min(max(float(d.get("dp") or 0), 0), 1)
                s["im"] *= 1 - min(max(float(d.get("di") or 0), 0), 1)
        if k in ("set", "inject", "finding") and s and d.get("status") in ("hit", "off", "open"):
            s["status"] = d["status"]
            s["real"] = float(d["real"]) if d.get("status") == "hit" and d.get("real") is not None else None
        if k == "turn":
            for hit in d.get("hits", []):
                if hit["fid"] in st and st[hit["fid"]]["status"] == "open":
                    st[hit["fid"]]["status"] = "hit"
                    st[hit["fid"]]["real"] = float(hit["real"])
    return st, cost, buf


def effective_p(f, s, parent_occurs, plan, turn, status):
    """Вероятность наступления за оставшуюся игру."""
    base = f["p_par"] if (parent_occurs and f.get("p_par") is not None) else f["p0"]
    q = odds_apply(base, s["lr"]) * s["pm"]
    if plan.get("roll", True):
        H = max(1, int(plan.get("horizon") or 1))
        left = 0 if status == "done" else max(0, H - turn + 1)
        h = 1 - (1 - q) ** (1 / H) if q < 1 else 1
        q = 1 - (1 - h) ** left if left else 0.0
    return q


def simulate(game, plan, factors, events, detail=True):
    st, cost, buf = derive(plan, factors, events)
    order = topo(factors)
    by = {f["id"]: f for f in factors}
    buffer_total = float(plan.get("buffer") or 0) + buf
    turn, status = game["turn"], game["status"]
    occ_cache, loss = {}, [cost] * N_RUNS
    contrib = {}
    for f in order:
        s = st[f["id"]]
        us, vals = _stream(game["seed"], f["id"], f["lo"], f["ml"], f["hi"])
        im = s["im"]
        if s["status"] == "hit":
            v = (s["real"] if s["real"] is not None else f["ml"]) * im
            occ = [True] * N_RUNS
            fv = [v] * N_RUNS
        elif s["status"] == "off":
            occ, fv = [False] * N_RUNS, [0.0] * N_RUNS
        else:
            par = by.get(f.get("parent_id"))
            pocc = occ_cache.get(par["id"]) if par else None
            q_no = effective_p(f, s, False, plan, turn, status)
            q_yes = effective_p(f, s, True, plan, turn, status) if par else q_no
            occ, fv = [], []
            for i in range(N_RUNS):
                o = us[i] < (q_yes if (pocc and pocc[i]) else q_no)
                occ.append(o)
                fv.append(vals[i] * im if o else 0.0)
        occ_cache[f["id"]] = occ
        contrib[f["id"]] = fv
        loss = [a + b for a, b in zip(loss, fv)]
    srt = sorted(loss)

    def pct(p):
        return srt[min(N_RUNS - 1, int(p * N_RUNS))]
    fail = [x > buffer_total + 1e-9 for x in loss]
    pf = sum(fail) / N_RUNS
    out = {"pf": round(pf, 4), "mean": round(sum(loss) / N_RUNS, 2), "p50": round(pct(0.5), 2),
           "p90": round(pct(0.9), 2), "buffer": round(buffer_total, 2), "cost": round(cost, 2)}
    if not detail:
        return out
    lo_, hi_ = srt[0], srt[-1]
    bins = 24
    width = (hi_ - lo_) / bins if hi_ > lo_ else 1
    hist = [0] * bins
    for x in loss:
        hist[min(bins - 1, int((x - lo_) / width))] += 1
    out["hist"] = {"lo": round(lo_, 2), "hi": round(hi_ if hi_ > lo_ else lo_ + bins, 2), "n": hist}
    fstats = {}
    for f in factors:
        fv, occ = contrib[f["id"]], occ_cache[f["id"]]
        nfail = sum(1 for i in range(N_RUNS) if (loss[i] - fv[i]) > buffer_total + 1e-9)
        s = st[f["id"]]
        fstats[f["id"]] = {"p": round(sum(occ) / N_RUNS, 4), "exp": round(sum(fv) / N_RUNS, 2),
                           "dpf": round(pf - nfail / N_RUNS, 4), "status": s["status"],
                           "real": None if s["real"] is None else round(s["real"] * s["im"], 2),
                           "lr": round(s["lr"], 3), "pm": round(s["pm"], 3), "im": round(s["im"], 3)}
    out["factors"] = fstats
    return out


def roll_turn(game, plan, factors, events):
    """Ход среды: какие открытые факторы наступили на этом ходе."""
    st, _, _ = derive(plan, factors, events)
    H = max(1, int(plan.get("horizon") or 1))
    t = game["turn"]
    hits, occurred = [], {fid for fid, s in st.items() if s["status"] == "hit"}
    for f in topo(factors):
        s = st[f["id"]]
        if s["status"] != "open":
            continue
        par = f.get("parent_id")
        base = f["p_par"] if (par in occurred and f.get("p_par") is not None) else f["p0"]
        q = odds_apply(base, s["lr"]) * s["pm"]
        h = 1 - (1 - q) ** (1 / H) if q < 1 else 1
        if random.Random(f"{game['seed']}:{f['id']}:roll:{t}").random() < h:
            pp = pert_params(f["lo"], f["ml"], f["hi"])
            real = f["lo"] + (f["hi"] - f["lo"]) * random.Random(f"{game['seed']}:{f['id']}:real").betavariate(*pp) if pp else f["lo"]
            hits.append({"fid": f["id"], "real": round(real, 2)})
            occurred.add(f["id"])
    return hits


# ---------- шаблоны ----------

ASSUME = "Стартовая оценка для игры — замените своей."
TEMPLATES = {
    "sea": [
        {"key": "blank", "title": "С чистого листа", "about": "Замысел, запас и факторы задаёте сами.",
         "plan": {"unit": "сут", "buffer": 10, "horizon": 4, "roll": True}, "factors": [], "msel": []},
        {"key": "suez", "title": "Суэц и Красное море",
         "about": "Серия из четырёх гружёных рейсов Европа — Азия через Суэц. Что, если придётся идти вокруг Африки?",
         "question": "Уложится ли серия из 4 гружёных рейсов Роттердам — Сингапур в график, если обстановка в Красном море ухудшится?",
         "plan": {"unit": "судосут", "buffer": 12, "horizon": 4, "roll": True,
                  "brief": "4 гружёных рейса Роттердам — Сингапур через Суэц, 15–19 уз. Запас графика — 12 судосуток на серию."},
         "factors": [
             {"title": "Уход с Суэца на маршрут вокруг мыса Доброй Надежды", "cat": "pol", "p0": 0.3,
              "lo": 31, "ml": 35, "hi": 40,
              "basis": "+≈3 600 миль на рейс Сингапур — Роттердам при обходе вокруг Африки (Drewry, Hellenic Shipping News); "
                       "4 рейса × 3 600 миль при 19/17/15 уз = 32/35/40 судосут. Вероятность — " + ASSUME},
             {"title": "Ожидание конвоя и очередь у канала", "cat": "log", "p0": 0.35, "lo": 1, "ml": 2, "hi": 6,
              "basis": "Обычный транзит канала 12–16 ч в составе конвоя (Kuehne+Nagel). Задержка на серию — " + ASSUME},
             {"title": "Шторм у южной оконечности Африки", "cat": "phys", "p0": 0.0, "lo": 1, "ml": 2, "hi": 5,
              "parent": 0, "p_par": 0.35, "basis": "Возможен только при обходе Африки. " + ASSUME},
             {"title": "Задержка согласований и оплаты сборов", "cat": "pol", "p0": 0.15, "lo": 1, "ml": 3, "hi": 7,
              "basis": ASSUME},
         ],
         "msel": [
             {"turn": 1, "text": "Учебная вводная: сообщения об атаках на торговые суда в южной части Красного моря.", "f": 0, "lr": 2.0},
             {"turn": 2, "text": "Учебная вводная: крупные линии объявили, что временно ведут суда вокруг Африки.", "f": 0, "lr": 5.0},
             {"turn": 2, "text": "Учебная вводная: у входа в канал выросла очередь ожидания.", "f": 1, "lr": 2.0},
             {"turn": 3, "text": "Учебная вводная: объявлена международная операция по сопровождению судов.", "f": 0, "lr": 0.5},
         ]},
    ],
    "rail": [
        {"key": "blank", "title": "С чистого листа", "about": "Замысел, запас и факторы задаёте сами.",
         "plan": {"unit": "сут", "buffer": 7, "horizon": 4, "roll": True}, "factors": [], "msel": []},
        {"key": "winter", "title": "Зимний вывоз через порт",
         "about": "Стык вагон — склад — судно в зимний месяц: подход вагонов, склад и швартовка.",
         "question": "Успеем ли вывезти месячный объём через порт, если зима ударит по подходу вагонов и швартовке?",
         "plan": {"unit": "сут", "buffer": 5, "horizon": 4, "roll": True,
                  "brief": "Месячный план вывоза через порт: ж/д подход, склад, отгрузка на суда. Запас графика — 5 сут."},
         "factors": [
             {"title": "Ограничение погрузки на направление", "cat": "log", "p0": 0.3, "lo": 1, "ml": 3, "hi": 6, "basis": ASSUME},
             {"title": "Нехватка вагонов нужного типа", "cat": "log", "p0": 0.35, "lo": 1, "ml": 2, "hi": 5, "basis": ASSUME},
             {"title": "Шторм: порт закрыт для швартовки", "cat": "phys", "p0": 0.4, "lo": 0.5, "ml": 1.5, "hi": 3, "basis": ASSUME},
             {"title": "Склад переполнен — вагоны ждут выгрузки", "cat": "log", "p0": 0.1, "lo": 1, "ml": 2, "hi": 4,
              "parent": 2, "p_par": 0.5, "basis": "Чаще всего — следствие закрытого порта. " + ASSUME},
         ],
         "msel": [
             {"turn": 1, "text": "Учебная вводная: прогноз — штормовое предупреждение на конец недели.", "f": 2, "lr": 2.0},
             {"turn": 2, "text": "Учебная вводная: дорога сообщает о сокращении подачи вагонов на станцию.", "f": 1, "lr": 2.0},
         ]},
    ],
}


def templates(dom):
    return [{"key": t["key"], "title": t["title"], "about": t["about"], "factors": len(t["factors"])} for t in TEMPLATES[dom]]


# ---------- хранение ----------

def _plan_clean(p):
    p = dict(p or {})
    out = {"unit": str(p.get("unit") or "сут")[:16], "buffer": max(0.0, float(p.get("buffer") or 0)),
           "horizon": int(min(max(int(p.get("horizon") or 4), 1), 12)), "roll": bool(p.get("roll", True)),
           "brief": str(p.get("brief") or "")[:2000]}
    if isinstance(p.get("msel"), list):
        out["msel"] = [{"turn": int(m.get("turn") or 1), "text": str(m.get("text") or "")[:600],
                        "factor_id": m.get("factor_id"), "lr": m.get("lr"), "used": bool(m.get("used"))} for m in p["msel"][:40]]
    return out


def load_game(gid):
    g = db.one("SELECT * FROM games WHERE id=?", (gid,))
    if g:
        g["plan"] = json.loads(g["plan"])
    return g


def load_factors(gid):
    return db.q("SELECT * FROM game_factors WHERE game_id=? ORDER BY sort, id", (gid,))


def load_events(gid):
    ev = db.q("SELECT e.*, u.email AS login FROM game_events e LEFT JOIN users u ON u.id=e.user_id WHERE e.game_id=? ORDER BY e.id", (gid,))
    for e in ev:
        e["data"] = json.loads(e["data"]) if e["data"] else {}
        e["risk"] = json.loads(e["risk"]) if e["risk"] else None
    return ev


def bump(gid):
    db.run("UPDATE games SET version=version+1, updated_at=? WHERE id=?", (db.now(), gid))


def snapshot(gid):
    g = load_game(gid)
    return simulate(g, g["plan"], load_factors(gid), load_events(gid), detail=False)


def log(gid, u, kind, text, factor_id=None, data=None, turn=None):
    g = load_game(gid)
    eid = db.run("INSERT INTO game_events(game_id,turn,kind,user_id,text,factor_id,data,created_at) VALUES(?,?,?,?,?,?,?,?)",
                 (gid, turn or g["turn"], kind, u["id"] if u else None, text, factor_id,
                  json.dumps(data or {}, ensure_ascii=False), db.now()))
    db.run("UPDATE game_events SET risk=? WHERE id=?", (json.dumps(snapshot(gid)), eid))
    bump(gid)
    return eid


def resnap_from(gid, eid):
    """После удаления события пересчитать оценки последующих точек динамики."""
    g = load_game(gid)
    fs, ev = load_factors(gid), load_events(gid)
    for i, e in enumerate(ev):
        if e["id"] > eid:
            r = simulate(g, g["plan"], fs, ev[:i + 1], detail=False)
            db.run("UPDATE game_events SET risk=? WHERE id=?", (json.dumps(r), e["id"]))


def create(u, title, question, tkey):
    dom = u["_cab"]
    tpl = next((t for t in TEMPLATES[dom] if t["key"] == tkey), TEMPLATES[dom][0])
    t = db.now()
    plan = _plan_clean(tpl["plan"])
    gid = db.run("INSERT INTO games(owner_id,domain,title,question,plan,turn,status,seed,version,created_at,updated_at)"
                 " VALUES(?,?,?,?,?,1,'active',?,1,?,?)",
                 (u["id"], dom, (title or tpl["title"])[:140], (question or tpl.get("question") or "")[:1000],
                  json.dumps(plan, ensure_ascii=False), random.SystemRandom().randrange(1, 2**31), t, t))
    db.run("INSERT INTO game_members(game_id,user_id,role,joined_at) VALUES(?,?,?,?)", (gid, u["id"], "lead", t))
    ids = []
    for i, f in enumerate(tpl["factors"]):
        par = ids[f["parent"]] if "parent" in f else None
        ids.append(db.run("INSERT INTO game_factors(game_id,title,cat,p0,lo,ml,hi,parent_id,p_par,basis,created_by,sort,created_at,updated_at)"
                          " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (gid, f["title"], f["cat"], f["p0"], f["lo"], f["ml"], f["hi"], par, f.get("p_par"),
                           f.get("basis", ""), u["id"], i, t, t)))
    if tpl["msel"]:
        plan["msel"] = [{"turn": m["turn"], "text": m["text"], "factor_id": ids[m["f"]] if m.get("f") is not None else None,
                         "lr": m.get("lr"), "used": False} for m in tpl["msel"]]
        db.run("UPDATE games SET plan=? WHERE id=?", (json.dumps(plan, ensure_ascii=False), gid))
    log(gid, u, "start", "Игра начата" + (f" по шаблону «{tpl['title']}»" if tpl["key"] != "blank" else ""))
    return gid


def report_md(g, fs, ev, res):
    unit = g["plan"]["unit"]
    nm = {f["id"]: f["title"] for f in fs}
    L = [f"# {g['title']}", "", g["question"] or "", "",
         f"Запас: {g['plan']['buffer']:g} {unit}. Ходов: {g['plan']['horizon']}. "
         f"Статус: {'завершена' if g['status'] == 'done' else 'идёт, ход ' + str(g['turn'])}.", "",
         "## Итог модели", "",
         f"- Вероятность срыва: {res['pf'] * 100:.0f}%",
         f"- Потери: ожидаемые {res['mean']:g}, медиана {res['p50']:g}, P90 {res['p90']:g} {unit}",
         f"- Цена принятых решений: {res['cost']:g} {unit}; запас с учётом решений: {res['buffer']:g} {unit}", "",
         "## Факторы риска", "", "| Фактор | Тип | Сейчас | Ожид. потери | Вклад в срыв | Статус |", "|---|---|---|---|---|---|"]
    for f in fs:
        s = res["factors"][f["id"]]
        stt = f"наступил, {s['real']:g} {unit}" if s["status"] == "hit" else {"off": "исключён", "open": "открыт"}[s["status"]]
        L.append(f"| {f['title']} | {CATS.get(f['cat'], '')} | {s['p'] * 100:.0f}% | {s['exp']:g} | {s['dpf'] * 100:+.0f} п.п. | {stt} |")
    L += ["", "## Журнал", ""]
    prev = None
    for e in ev:
        r = e.get("risk") or {}
        d = (r.get("pf", 0) - prev) * 100 if prev is not None and r else 0
        prev = r.get("pf", prev)
        fx = f" [{nm[e['factor_id']]}]" if e.get("factor_id") in nm else ""
        L.append(f"- Ход {e['turn']}, {e.get('login') or 'система'}: {e['text']}{fx} — срыв {r.get('pf', 0) * 100:.0f}%"
                 + (f" ({d:+.0f} п.п.)" if abs(d) >= 0.5 else ""))
    L += ["", "Расчёт: Монте-Карло, 3000 прогонов, последствия — распределение PERT; находки меняют шансы фактора "
          "на отношение правдоподобия с поправкой на надёжность источника."]
    return "\n".join(L)


# ---------- API ----------

class GameNew(BaseModel):
    title: str = Field(default="", max_length=140)
    question: str = Field(default="", max_length=1000)
    template: str = Field(default="blank", max_length=40)


class GameUpd(BaseModel):
    title: str | None = Field(default=None, max_length=140)
    question: str | None = Field(default=None, max_length=1000)
    plan: dict | None = None


class FactorIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    cat: str = Field(default="log", pattern="^(log|pol|phys)$")
    p0: float = Field(ge=0, le=1)
    lo: float = Field(ge=0, le=1e6)
    ml: float = Field(ge=0, le=1e6)
    hi: float = Field(ge=0, le=1e6)
    parent_id: int | None = None
    p_par: float | None = Field(default=None, ge=0, le=1)
    basis: str = Field(default="", max_length=2000)


class EventIn(BaseModel):
    kind: str = Field(pattern="^(finding|inject|decision|note|set)$")
    text: str = Field(default="", max_length=4000)
    factor_id: int | None = None
    lr: float | None = Field(default=None, gt=0, le=100)
    rel: str = Field(default="a", pattern="^(a|c|d|f)$")
    dp: float | None = Field(default=None, ge=0, le=1)
    di: float | None = Field(default=None, ge=0, le=1)
    cost: float | None = Field(default=None, ge=0, le=1e6)
    buf: float | None = Field(default=None, ge=0, le=1e6)
    status: str | None = Field(default=None, pattern="^(hit|off|open)$")
    real: float | None = Field(default=None, ge=0, le=1e6)
    msel: int | None = None


class MemberIn(BaseModel):
    login: str = Field(min_length=1, max_length=64)
    role: str = Field(default="blue", pattern="^(lead|blue|red|obs)$")


class RoleIn(BaseModel):
    role: str = Field(pattern="^(lead|blue|red|obs)$")


_res_cache, _rlock = OrderedDict(), threading.Lock()


def full_result(g, fs, ev):
    key = (g["id"], g["version"])
    with _rlock:
        if key in _res_cache:
            return _res_cache[key]
    r = simulate(g, g["plan"], fs, ev)
    with _rlock:
        _res_cache[key] = r
        while len(_res_cache) > 64:
            _res_cache.popitem(last=False)
    return r


def mount(app, cab_user):

    def access(gid, u, need=None):
        g = load_game(gid)
        if not g or g["domain"] != u["_cab"]:
            raise HTTPException(404, "Игра не найдена")
        m = db.one("SELECT role FROM game_members WHERE game_id=? AND user_id=?", (gid, u["id"]))
        if not m:
            raise HTTPException(404, "Игра не найдена")
        if need and m["role"] not in need:
            raise HTTPException(403, "Для вашей роли это действие недоступно")
        return g, m["role"]

    def check_factor(gid, fid):
        if fid is None:
            return None
        f = db.one("SELECT * FROM game_factors WHERE id=? AND game_id=?", (fid, gid))
        if not f:
            raise HTTPException(400, "Фактор не найден")
        return f

    @app.get("/api/games")
    def games_list(u=Depends(cab_user)):
        rows = db.q("SELECT g.id,g.title,g.question,g.plan,g.turn,g.status,g.updated_at,g.owner_id,m.role,"
                    " (SELECT COUNT(*) FROM game_members WHERE game_id=g.id) AS members,"
                    " (SELECT COUNT(*) FROM game_factors WHERE game_id=g.id) AS factors,"
                    " (SELECT risk FROM game_events WHERE game_id=g.id ORDER BY id DESC LIMIT 1) AS risk"
                    " FROM games g JOIN game_members m ON m.game_id=g.id AND m.user_id=?"
                    " WHERE g.domain=? ORDER BY g.updated_at DESC", (u["id"], u["_cab"]))
        for r in rows:
            p = json.loads(r.pop("plan"))
            r["horizon"], r["unit"] = p["horizon"], p["unit"]
            r["risk"] = json.loads(r["risk"]) if r["risk"] else None
        return rows

    @app.get("/api/games/templates")
    def games_templates(u=Depends(cab_user)):
        return templates(u["_cab"])

    @app.post("/api/games")
    def games_new(b: GameNew, u=Depends(cab_user)):
        return {"id": create(u, b.title.strip(), b.question.strip(), b.template)}

    @app.get("/api/games/{gid}")
    def game_get(gid: int, v: int = 0, u=Depends(cab_user)):
        g, role = access(gid, u)
        if v and v == g["version"]:
            return {"same": True, "version": v}
        fs, ev = load_factors(gid), load_events(gid)
        res = full_result(g, fs, ev)
        members = db.q("SELECT m.user_id, m.role, u.email AS login FROM game_members m JOIN users u ON u.id=m.user_id"
                       " WHERE m.game_id=? ORDER BY m.joined_at", (gid,))
        return {"game": g, "role": role, "me": u["id"], "factors": fs, "events": ev, "result": res, "members": members,
                "roles": ROLES, "cats": CATS, "rel": REL_NAMES}

    @app.put("/api/games/{gid}")
    def game_put(gid: int, b: GameUpd, u=Depends(cab_user)):
        g, _ = access(gid, u, ("lead",))
        if b.title is not None and b.title.strip():
            db.run("UPDATE games SET title=? WHERE id=?", (b.title.strip(), gid))
        if b.question is not None:
            db.run("UPDATE games SET question=? WHERE id=?", (b.question.strip(), gid))
        if b.plan is not None:
            old = g["plan"]
            try:
                plan = _plan_clean({**old, **b.plan, "msel": old.get("msel")})
                plan["horizon"] = max(plan["horizon"], g["turn"])
            except (TypeError, ValueError):
                raise HTTPException(400, "Проверьте параметры плана")
            db.run("UPDATE games SET plan=? WHERE id=?", (json.dumps(plan, ensure_ascii=False), gid))
            changed = [k for k, n in (("buffer", "запас"), ("horizon", "число ходов"), ("roll", "ход среды"), ("unit", "единицы"))
                       if old.get(k) != plan.get(k)]
            if changed:
                log(gid, u, "plan", "Изменён замысел: " + ", ".join(n for k, n in (("buffer", "запас"), ("horizon", "число ходов"),
                                                                              ("roll", "ход среды"), ("unit", "единицы")) if k in changed))
                return {"ok": True}
        bump(gid)
        return {"ok": True}

    @app.delete("/api/games/{gid}")
    def game_del(gid: int, u=Depends(cab_user)):
        g, _ = access(gid, u)
        if g["owner_id"] != u["id"]:
            raise HTTPException(403, "Удалить игру может только её автор")
        for t in ("game_events", "game_factors", "game_members"):
            db.run(f"DELETE FROM {t} WHERE game_id=?", (gid,))
        db.run("DELETE FROM games WHERE id=?", (gid,))
        return {"ok": True}

    def factor_vals(gid, b, fid=None):
        lo, ml, hi = sorted([b.lo, b.ml, b.hi])[0], b.ml, sorted([b.lo, b.ml, b.hi])[2]
        ml = min(max(ml, lo), hi)
        par = b.parent_id
        if par is not None:
            check_factor(gid, par)
            if fid is not None:      # без циклов: родитель не может зависеть от этого фактора
                cur, seen = par, set()
                while cur is not None and cur not in seen:
                    if cur == fid:
                        raise HTTPException(400, "Связь по кругу: фактор не может зависеть сам от себя")
                    seen.add(cur)
                    cur = (db.one("SELECT parent_id FROM game_factors WHERE id=?", (cur,)) or {}).get("parent_id")
        return (b.title.strip(), b.cat, b.p0, lo, ml, hi, par, b.p_par if par is not None else None, b.basis.strip())

    @app.post("/api/games/{gid}/factors")
    def factor_add(gid: int, b: FactorIn, u=Depends(cab_user)):
        g, _ = access(gid, u, ("lead", "blue", "red"))
        vals = factor_vals(gid, b)
        t = db.now()
        n = (db.one("SELECT MAX(sort) AS m FROM game_factors WHERE game_id=?", (gid,)) or {}).get("m") or 0
        fid = db.run("INSERT INTO game_factors(game_id,title,cat,p0,lo,ml,hi,parent_id,p_par,basis,created_by,sort,created_at,updated_at)"
                     " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (gid, *vals, u["id"], n + 1, t, t))
        log(gid, u, "factor", f"Новый фактор: {vals[0]} — {b.p0 * 100:.0f}%, {vals[3]:g}–{vals[5]:g} {g['plan']['unit']}", fid)
        return {"id": fid}

    @app.put("/api/games/{gid}/factors/{fid}")
    def factor_put(gid: int, fid: int, b: FactorIn, u=Depends(cab_user)):
        g, role = access(gid, u, ("lead", "blue", "red"))
        f = check_factor(gid, fid)
        if role != "lead" and f["created_by"] != u["id"]:
            raise HTTPException(403, "Чужой фактор меняет ведущий")
        vals = factor_vals(gid, b, fid)
        db.run("UPDATE game_factors SET title=?,cat=?,p0=?,lo=?,ml=?,hi=?,parent_id=?,p_par=?,basis=?,updated_at=? WHERE id=?",
               (*vals, db.now(), fid))
        numeric = (f["p0"], f["lo"], f["ml"], f["hi"], f["parent_id"], f["p_par"]) != vals[2:8]
        if numeric:
            log(gid, u, "factor", f"Переоценён фактор: {vals[0]} — {b.p0 * 100:.0f}%, {vals[3]:g}–{vals[5]:g} {g['plan']['unit']}", fid)
        else:
            bump(gid)
        return {"ok": True}

    @app.delete("/api/games/{gid}/factors/{fid}")
    def factor_del(gid: int, fid: int, u=Depends(cab_user)):
        access(gid, u, ("lead",))
        f = check_factor(gid, fid)
        db.run("UPDATE game_factors SET parent_id=NULL, p_par=NULL WHERE parent_id=? AND game_id=?", (fid, gid))
        db.run("DELETE FROM game_factors WHERE id=?", (fid,))
        db.run("UPDATE game_events SET factor_id=NULL WHERE factor_id=? AND game_id=?", (fid, gid))
        log(gid, u, "factor", f"Удалён фактор: {f['title']}")
        return {"ok": True}

    @app.post("/api/games/{gid}/events")
    def event_add(gid: int, b: EventIn, u=Depends(cab_user)):
        allowed = {"finding": ("lead", "blue", "red"), "note": ("lead", "blue", "red"), "decision": ("lead", "blue"),
                   "inject": ("lead", "red"), "set": ("lead",)}[b.kind]
        g, role = access(gid, u, allowed)
        if g["status"] == "done" and b.kind != "note":
            raise HTTPException(400, "Игра завершена: можно только оставлять заметки")
        f = check_factor(gid, b.factor_id)
        text = b.text.strip()
        data = {}
        if b.kind in ("finding", "inject") and f and b.lr:
            data.update(lr=round(b.lr, 4), rel=b.rel)
        if b.kind in ("inject", "set") and f and b.status:
            data["status"] = b.status
            if b.status == "hit":
                data["real"] = b.real if b.real is not None else f["ml"]
        if b.kind == "set" and not (f and b.status):
            raise HTTPException(400, "Укажите фактор и что с ним произошло")
        if b.kind == "decision":
            data.update({k: v for k, v in (("dp", b.dp), ("di", b.di), ("cost", b.cost), ("buf", b.buf)) if v})
            if f is None:
                data.pop("dp", None)
                data.pop("di", None)
        if not text:
            if b.kind == "set":
                text = {"hit": "Фактор наступил", "off": "Фактор исключён", "open": "Фактор снова открыт"}[b.status]
            elif not data:
                raise HTTPException(400, "Опишите, что произошло")
            else:
                text = {"finding": "Находка", "inject": "Вводная", "decision": "Решение"}.get(b.kind, "Запись")
        eid = log(gid, u, b.kind, text, b.factor_id, data)
        if b.msel is not None and b.kind == "inject":
            plan = load_game(gid)["plan"]
            if 0 <= b.msel < len(plan.get("msel", [])):
                plan["msel"][b.msel]["used"] = True
                db.run("UPDATE games SET plan=? WHERE id=?", (json.dumps(plan, ensure_ascii=False), gid))
        return {"id": eid}

    @app.delete("/api/games/{gid}/events/{eid}")
    def event_del(gid: int, eid: int, u=Depends(cab_user)):
        g, role = access(gid, u, ("lead", "blue", "red"))
        e = db.one("SELECT * FROM game_events WHERE id=? AND game_id=?", (eid, gid))
        if not e:
            raise HTTPException(404, "Запись не найдена")
        if e["kind"] in ("start", "turn", "factor", "plan"):
            raise HTTPException(400, "Эту запись журнала удалить нельзя")
        if role != "lead" and e["user_id"] != u["id"]:
            raise HTTPException(403, "Чужую запись удаляет ведущий")
        db.run("DELETE FROM game_events WHERE id=?", (eid,))
        resnap_from(gid, eid)
        bump(gid)
        return {"ok": True}

    @app.post("/api/games/{gid}/turn")
    def turn_end(gid: int, u=Depends(cab_user)):
        g, _ = access(gid, u, ("lead",))
        if g["status"] == "done":
            raise HTTPException(400, "Игра уже завершена")
        plan, fs, ev = g["plan"], load_factors(gid), load_events(gid)
        hits = roll_turn(g, plan, fs, ev) if plan.get("roll", True) else []
        nm = {f["id"]: f["title"] for f in fs}
        t = g["turn"]
        last = t >= plan["horizon"]
        db.run("UPDATE games SET turn=?, status=? WHERE id=?", (t if last else t + 1, "done" if last else "active", gid))
        if hits:
            text = f"Ход {t} завершён. Наступило: " + "; ".join(f"{nm[h['fid']]} (+{h['real']:g} {plan['unit']})" for h in hits)
        elif plan.get("roll", True):
            text = f"Ход {t} завершён. Ни один фактор не наступил"
        else:
            text = f"Ход {t} завершён"
        if last:
            text += ". Игра окончена"
        log(gid, u, "turn", text, data={"hits": hits}, turn=t)
        return {"hits": hits, "done": last}

    @app.post("/api/games/{gid}/members")
    def member_add(gid: int, b: MemberIn, u=Depends(cab_user)):
        g, _ = access(gid, u, ("lead",))
        x = db.one("SELECT id, cabinets FROM users WHERE email=? AND disabled=0", (b.login.strip().lower(),))
        if not x or g["domain"] not in (x["cabinets"] or "sea").split(","):
            raise HTTPException(404, "Нет пользователя с таким логином и подключённым кабинетом этой игры")
        if db.one("SELECT 1 FROM game_members WHERE game_id=? AND user_id=?", (gid, x["id"])):
            raise HTTPException(400, "Уже участвует")
        db.run("INSERT INTO game_members(game_id,user_id,role,joined_at) VALUES(?,?,?,?)", (gid, x["id"], b.role, db.now()))
        log(gid, u, "join", f"{b.login.strip()} — {ROLES[b.role].lower()}")
        return {"ok": True}

    @app.put("/api/games/{gid}/members/{uid}")
    def member_role(gid: int, uid: int, b: RoleIn, u=Depends(cab_user)):
        g, _ = access(gid, u, ("lead",))
        if uid == g["owner_id"] and b.role != "lead":
            raise HTTPException(400, "Автор игры остаётся ведущим")
        db.run("UPDATE game_members SET role=? WHERE game_id=? AND user_id=?", (b.role, gid, uid))
        bump(gid)
        return {"ok": True}

    @app.delete("/api/games/{gid}/members/{uid}")
    def member_del(gid: int, uid: int, u=Depends(cab_user)):
        g, role = access(gid, u)
        if uid != u["id"] and role != "lead":
            raise HTTPException(403, "Участников убирает ведущий")
        if uid == g["owner_id"]:
            raise HTTPException(400, "Автор не может выйти из своей игры — её можно удалить")
        db.run("DELETE FROM game_members WHERE game_id=? AND user_id=?", (gid, uid))
        bump(gid)
        return {"ok": True}

    @app.post("/api/games/{gid}/replay")
    def game_replay(gid: int, u=Depends(cab_user)):
        """Переиграть: тот же замысел и исходные оценки факторов, новый журнал и новый бросок."""
        g, _ = access(gid, u)
        fs = load_factors(gid)
        t = db.now()
        plan = dict(g["plan"])
        for m in plan.get("msel", []):
            m["used"] = False
        ng = db.run("INSERT INTO games(owner_id,domain,title,question,plan,turn,status,seed,version,created_at,updated_at)"
                    " VALUES(?,?,?,?,?,1,'active',?,1,?,?)",
                    (u["id"], g["domain"], (g["title"] + " — повтор")[:140], g["question"], json.dumps(plan, ensure_ascii=False),
                     random.SystemRandom().randrange(1, 2**31), t, t))
        db.run("INSERT INTO game_members(game_id,user_id,role,joined_at) VALUES(?,?,?,?)", (ng, u["id"], "lead", t))
        idmap = {}
        for f in topo(fs):
            idmap[f["id"]] = db.run(
                "INSERT INTO game_factors(game_id,title,cat,p0,lo,ml,hi,parent_id,p_par,basis,created_by,sort,created_at,updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ng, f["title"], f["cat"], f["p0"], f["lo"], f["ml"], f["hi"], idmap.get(f["parent_id"]), f["p_par"],
                 f["basis"], u["id"], f["sort"], t, t))
        for m in plan.get("msel", []):
            m["factor_id"] = idmap.get(m.get("factor_id"))
        db.run("UPDATE games SET plan=? WHERE id=?", (json.dumps(plan, ensure_ascii=False), ng))
        log(ng, u, "start", f"Повтор игры «{g['title']}»")
        return {"id": ng}

    @app.get("/api/games/{gid}/report")
    def game_report(gid: int, u=Depends(cab_user)):
        g, _ = access(gid, u)
        fs, ev = load_factors(gid), load_events(gid)
        md = report_md(g, fs, ev, full_result(g, fs, ev))
        name = re.sub(r"[^\w\- ]+", "", g["title"])[:60].strip() or "игра"
        from urllib.parse import quote
        return Response(md, media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name + ' — разбор.md')}"})
