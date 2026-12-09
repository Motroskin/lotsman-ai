"""Реестр противоречий дела «А ты знал?».

Противоречие — два утверждения об одном и том же, которые не могут быть верны одновременно:
- число: один показатель из разных источников (или расчёт против заявления) расходится больше чем на 25%;
- дата: у одного объекта или санкционной записи разные даты начала;
- владелец: у объекта несколько разных владельцев или операторов из разных источников;
- статус: проверка реальности дала одному объекту разные статусы; санкции подтверждены и не подтверждены;
- модель: сверка Детектива показала, что расчёт расходится с уликой; источник опроверг утверждение.

У каждого — приоритет: насколько близко к объекту расследования, насколько велик разрыв и опирается ли на это
модель или прогноз. Детектив обязан разобрать верхние по приоритету: что верно, почему, на чём держится.
Неразобранные важные противоречия уходят в раздел выпуска «Где не сходится». Без вызовов ИИ.
"""
import json
import re
import time

from . import ajgraph, db

TOP = 6
KIND_W = {"status": 1.0, "owner": 0.9, "number": 0.8, "model": 0.85, "date": 0.6, "source": 0.9}
KIND_RU = {"number": "число", "date": "дата", "owner": "владелец", "status": "статус", "model": "модель и улика", "source": "источник опроверг"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS aj_conflicts (
  id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL, key TEXT NOT NULL, kind TEXT NOT NULL, subject TEXT, a TEXT NOT NULL, b TEXT NOT NULL,
  a_src TEXT, b_src TEXT, gap REAL, priority REAL NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'open', verdict TEXT, resolution TEXT,
  basis TEXT, created_at REAL NOT NULL, resolved_at REAL, UNIQUE(case_id, key)
);
"""


def init():
    db.conn().executescript(SCHEMA)


def _n(s):
    return re.sub(r"\s+", " ", re.sub(r"[«»\"'()]", " ", (s or "").lower().replace("ё", "е"))).strip()


def _year(s):
    m = re.search(r"(19|20)\d{2}", str(s or ""))
    return m.group(0) if m else ""


def _near(case_id, plan):
    """Сущности рядом с объектом: сам объект — 1.0, соседи — 0.7, остальное в деле — 0.4."""
    tid = plan.get("target_node")
    near = {}
    if tid:
        near[tid] = 1.0
        for e in db.q("SELECT src,dst FROM aj_edges WHERE (src=? OR dst=?) AND rel NOT IN ('about','computed_by')", (tid, tid)):
            for x in (e["src"], e["dst"]):
                near.setdefault(x, 0.7)
    return near


def _closeness(name, near, target):
    if target and _n(target)[:6] and _n(target)[:6] in _n(name):
        return 1.0
    n = ajgraph.find(name) if name else None
    if n and n["id"] in near:
        return near[n["id"]]
    return 0.4


def collect(case_id, plan):
    """Найти противоречия дела. Возвращает список словарей (ещё без сохранения)."""
    target = plan.get("target") or ""
    near = _near(case_id, plan)
    out = []

    # числа — из картотеки: показатели сущностей этого дела
    ids = [r["node_id"] for r in db.q("SELECT nc.node_id FROM aj_node_cases nc JOIN aj_nodes n ON n.id=nc.node_id WHERE nc.case_id=? AND n.type='metric'", (case_id,))]
    used = {r["src"] for r in db.q("SELECT src FROM aj_edges WHERE rel='computed_by'")}
    for x in ajgraph.conflicts(ids) if ids else []:
        p = json.loads((db.one("SELECT props FROM aj_nodes WHERE id=?", (x["metric_id"],)) or {}).get("props") or "{}")
        ent = db.one("SELECT name FROM aj_nodes WHERE id=?", (p.get("of"),)) if p.get("of") else None
        lo, hi = x["low"], x["high"]
        out.append({"key": f"num:{x['metric_id']}:{x['year']}", "kind": "model" if x["calc_vs_fact"] else "number", "subject": x["name"],
                    "a": f"{lo['v']:g} {lo.get('u') or ''} ({lo.get('l') or 'источник'}{', ' + lo['y'] if lo.get('y') else ''})",
                    "b": f"{hi['v']:g} {hi.get('u') or ''} ({hi.get('l') or 'источник'}{', ' + hi['y'] if hi.get('y') else ''})",
                    "a_src": lo.get("src") or (f"M{lo['tool']}" if lo.get("tool") else ""), "b_src": hi.get("src") or (f"M{hi['tool']}" if hi.get("tool") else ""),
                    "gap": x["ratio"], "close": _closeness(ent["name"] if ent else x["name"], near, target),
                    "feeds": x["metric_id"] in used or x["calc_vs_fact"]})

    # статусы и даты — из проверки реальности: один объект, разные ответы
    by_obj = {}
    for r in plan.get("reality") or []:
        k = _n(r.get("object") or "")
        if k and r.get("status") != "не удалось проверить":
            by_obj.setdefault(k, []).append(r)
    yes = {"уже есть", "объявлено или строится", "есть, но недоступно участнику"}
    no = {"нет и не планируется", "опровергнуто"}
    for k, rows in by_obj.items():
        st = {r["status"] for r in rows}
        if st & yes and st & no:
            a = next(r for r in rows if r["status"] in yes)
            b = next(r for r in rows if r["status"] in no)
            out.append({"key": f"st:{k}", "kind": "status", "subject": a.get("object"), "a": f"{a['status']}: {a.get('found', '')[:200]}",
                        "b": f"{b['status']}: {b.get('found', '')[:200]}", "a_src": a.get("url"), "b_src": b.get("url"), "gap": None,
                        "close": max(_closeness(a.get("actor") or a.get("object"), near, target), 0.7), "feeds": True})
        elif "уже есть" in st and "есть, но недоступно участнику" in st and len({r.get("actor") for r in rows}) == 1:
            a = next(r for r in rows if r["status"] == "уже есть")
            b = next(r for r in rows if r["status"] == "есть, но недоступно участнику")
            out.append({"key": f"acc:{k}", "kind": "status", "subject": f"{a.get('object')} — доступ для {a.get('actor') or 'участника'}",
                        "a": f"доступен: {a.get('found', '')[:200]}", "b": f"недоступен: {b.get('found', '')[:200]}", "a_src": a.get("url"), "b_src": b.get("url"),
                        "gap": None, "close": 1.0, "feeds": True})
        ys = {_year(r.get("since")) for r in rows} - {""}
        if len(ys) > 1:
            srt = sorted(ys)
            a = next(r for r in rows if _year(r.get("since")) == srt[0])
            b = next(r for r in rows if _year(r.get("since")) == srt[-1])
            out.append({"key": f"dt:{k}", "kind": "date", "subject": f"{a.get('object')} — с какого года", "a": f"с {a.get('since')}", "b": f"с {b.get('since')}",
                        "a_src": a.get("url"), "b_src": b.get("url"), "gap": int(srt[-1]) - int(srt[0]), "close": 0.7, "feeds": False})

    # санкции: одна сущность и юрисдикция — подтверждено и не подтверждено, или разные даты
    by_ent = {}
    for x in plan.get("sanctions") or []:
        by_ent.setdefault((_n(x.get("entity")), _n(x.get("jurisdiction"))), []).append(x)
    for (e, j), rows in by_ent.items():
        st = {x.get("listed") for x in rows}
        if "да" in st and len(st) > 1:
            a = next(x for x in rows if x.get("listed") == "да")
            b = next(x for x in rows if x.get("listed") != "да")
            out.append({"key": f"sa:{e}:{j}", "kind": "status", "subject": f"Санкции {a.get('jurisdiction')}: {a.get('entity')}", "a": f"в списке: {a.get('list') or ''}",
                        "b": "не подтверждено", "a_src": a.get("url"), "b_src": b.get("url"), "gap": None, "close": _closeness(a.get("entity"), near, target), "feeds": True})
        ys = {_year(x.get("since")) for x in rows if x.get("listed") == "да"} - {""}
        if len(ys) > 1:
            srt = sorted(ys)
            out.append({"key": f"sd:{e}:{j}", "kind": "date", "subject": f"Санкции {rows[0].get('jurisdiction')}: {rows[0].get('entity')} — с какой даты",
                        "a": f"с {srt[0]}", "b": f"с {srt[-1]}", "a_src": "", "b_src": "", "gap": int(srt[-1]) - int(srt[0]),
                        "close": _closeness(rows[0].get("entity"), near, target), "feeds": False})

    # владельцы и операторы: у объекта разные компании из разных источников
    obj_ids = [r["node_id"] for r in db.q("SELECT nc.node_id FROM aj_node_cases nc JOIN aj_nodes n ON n.id=nc.node_id WHERE nc.case_id=? "
                                          "AND n.type IN ('asset','facility','vessel','company')", (case_id,))]
    if obj_ids:
        ph = ",".join("?" * len(obj_ids))
        for rel in ("owns", "operates"):
            rows = db.q(f"SELECT e.dst, e.src, e.prov, s.name sname, d.name dname FROM aj_edges e JOIN aj_nodes s ON s.id=e.src JOIN aj_nodes d ON d.id=e.dst "
                        f"WHERE e.rel=? AND e.dst IN ({ph})", (rel, *obj_ids))
            grp = {}
            for r in rows:
                grp.setdefault(r["dst"], []).append(r)
            for dst, rs in grp.items():
                srcs = {r["src"] for r in rs}
                if len(srcs) < 2:
                    continue
                # материнская компания и её дочка — не противоречие
                pairs = [(a, b) for a in rs for b in rs if a["src"] < b["src"]]
                if all(db.one("SELECT 1 FROM aj_edges WHERE ((src=? AND dst=?) OR (src=? AND dst=?)) AND rel IN ('owns','part_of')",
                              (a["src"], b["src"], b["src"], a["src"])) for a, b in pairs):
                    continue
                a, b = rs[0], rs[1]
                url = lambda r: next((p.get("u") for p in json.loads(r["prov"] or "[]") if p.get("u")), "")  # noqa: E731
                out.append({"key": f"own:{rel}:{dst}", "kind": "owner", "subject": f"{a['dname']} — кто {'владеет' if rel == 'owns' else 'управляет'}",
                            "a": a["sname"], "b": ", ".join(r["sname"] for r in rs[1:4]), "a_src": url(a), "b_src": url(b), "gap": None,
                            "close": max(_closeness(a["dname"], near, target), _closeness(a["sname"], near, target)), "feeds": True})

    # сверка Детектива: расчёт расходится с уликой
    for i, x in enumerate(plan.get("checks") or []):
        if str(x.get("verdict") or "").startswith("расход"):
            out.append({"key": f"chk:{_n(x.get('claim'))[:80]}", "kind": "model", "subject": str(x.get("claim") or "")[:200],
                        "a": f"улика {x.get('evidence') or ''}: {str(x.get('claim') or '')[:200]}", "b": f"модель {x.get('model') or ''}: {str(x.get('model_says') or '')[:200]}",
                        "a_src": str(x.get("evidence") or ""), "b_src": str(x.get("model") or ""), "gap": None, "close": 0.8, "feeds": True})

    # источник прямо опроверг улику
    for e in db.q("SELECT id, claim, subject, source_url, trust_note FROM aj_evidence WHERE case_id=? AND trust_verdict='contra'", (case_id,)):
        out.append({"key": f"src:{e['id']}", "kind": "source", "subject": e["subject"] or e["claim"][:120], "a": f"улика E{e['id']}: {e['claim'][:220]}",
                    "b": f"источник говорит обратное: {e['trust_note'] or ''}", "a_src": f"E{e['id']}", "b_src": e["source_url"], "gap": None,
                    "close": _closeness(e["subject"], near, target), "feeds": False})

    for x in out:
        mag = 1.0 if x["gap"] is None else min(1.0, 0.4 + 0.3 * (x["gap"] - 1)) if x["kind"] in ("number", "model") else min(1.0, 0.3 + 0.2 * x["gap"])
        x["priority"] = round(KIND_W[x["kind"]] * x["close"] * mag * (1.2 if x["feeds"] else 1.0), 3)
    return out


def refresh(case_id, plan):
    """Обновить реестр: новые противоречия — добавить, разобранные — не трогать. Возвращает число новых."""
    new = 0
    for x in collect(case_id, plan):
        row = db.one("SELECT id, status FROM aj_conflicts WHERE case_id=? AND key=?", (case_id, x["key"]))
        if row:
            db.run("UPDATE aj_conflicts SET priority=?, a=?, b=? WHERE id=?", (x["priority"], x["a"][:600], x["b"][:600], row["id"]))
            continue
        db.run("INSERT INTO aj_conflicts(case_id,key,kind,subject,a,b,a_src,b_src,gap,priority,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
               (case_id, x["key"][:200], x["kind"], str(x["subject"] or "")[:200], x["a"][:600], x["b"][:600], str(x["a_src"] or "")[:400],
                str(x["b_src"] or "")[:400], x["gap"], x["priority"], time.time()))
        new += 1
    return new


def top(case_id, n=TOP, status="open"):
    return db.q("SELECT * FROM aj_conflicts WHERE case_id=? AND status=? ORDER BY priority DESC, id LIMIT ?", (case_id, status, n))


def text(rows):
    return "\n".join(f"- [C{r['id']}] ({KIND_RU[r['kind']]}, приоритет {r['priority']:.2f}) {r['subject']}: А — {r['a']}" + (f" [{r['a_src']}]" if r["a_src"] else "")
                     + f"; Б — {r['b']}" + (f" [{r['b_src']}]" if r["b_src"] else "") for r in rows)


def resolve(case_id, items):
    """Записать разбор Детектива. items: [{id: "C3", verdict, resolution, by}] → множество разобранных id."""
    done = set()
    for x in items or []:
        if not isinstance(x, dict):
            continue
        m = re.match(r"C?(\d+)", str(x.get("id") or ""))
        if not m:
            continue
        cid = int(m.group(1))
        v = str(x.get("verdict") or "").strip()[:40]
        res = str(x.get("resolution") or "").strip()[:800]
        if not db.one("SELECT 1 FROM aj_conflicts WHERE id=? AND case_id=?", (cid, case_id)) or len(res) < 10:
            continue
        st = "open" if v.startswith("не ясно") else "resolved"
        db.run("UPDATE aj_conflicts SET status=?, verdict=?, resolution=?, basis=?, resolved_at=? WHERE id=?",
               (st, v, res, json.dumps([str(b)[:20] for b in (x.get("by") or [])][:8]), time.time(), cid))
        done.add(cid)
    return done


def for_case(case_id):
    return db.q("SELECT * FROM aj_conflicts WHERE case_id=? ORDER BY status='resolved', priority DESC, id", (case_id,))


def stats(case_id):
    r = db.one("SELECT COUNT(*) n, SUM(status='resolved') ok FROM aj_conflicts WHERE case_id=?", (case_id,))
    return {"total": r["n"] or 0, "resolved": r["ok"] or 0}


def forget_case(case_id):
    db.run("DELETE FROM aj_conflicts WHERE case_id=?", (case_id,))
