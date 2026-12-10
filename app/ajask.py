"""«Спросить редакцию»: ответ на вопрос только из базы «А ты знал?», со ссылкой на каждое основание.

База — это картотека (связи, показатели, история изменений, санкции), улики со сверкой и сроком годности,
нормы права, прогнозы с их исходом, выпуски и уроки редакции. Поиска в интернете нет: если в базе ответа нет,
так и говорится, и предлагается открыть расследование.

Каждое основание в ответе — метка [E…] улика, [N…] норма, [M…] модель, [F…] прогноз, [I…] выпуск, [L…] урок, [G…] сущность картотеки.
Код проверяет, что все метки взяты из выданного контекста; выдуманные метки вычищаются, и это видно в ответе.
"""
import json
import re
import time

from . import ajgraph, ajlearn, ajlib, ajtrust, db

DAY_LIMIT = 40

SCHEMA = """
CREATE TABLE IF NOT EXISTS aj_asks (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, question TEXT NOT NULL, answer TEXT, refs TEXT, confidence TEXT, gaps TEXT, case_order TEXT,
  dropped INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL
);
"""


def init():
    db.conn().executescript(SCHEMA)


def used_today(user_id):
    return db.one("SELECT COUNT(*) n FROM aj_asks WHERE user_id=? AND created_at>?", (user_id, time.time() - 86400))["n"]


def _nodes_in(question):
    """Сущности картотеки, названные в вопросе (по имени или другому имени)."""
    qn = ajtrust.norm(question)
    hits = []
    for r in db.q("SELECT id, name, type FROM aj_nodes WHERE layer='k' AND type IN ('company','asset','facility','vessel','route','commodity','region','market','technology','regulation','event') "
                  "ORDER BY id DESC LIMIT 3000"):
        names = [r["name"]] + [a["norm"] for a in db.q("SELECT norm FROM aj_aliases WHERE node_id=?", (r["id"],))]
        nm, at = ajtrust.find_subject(qn, [x for x in names if len(x) >= 3])
        if nm:
            hits.append((len(nm), r["id"]))
    return [i for _, i in sorted(hits, reverse=True)[:8]]


def _graph_block(ids):
    if not ids:
        return "", {}
    refs, lines = {}, []
    nb = ajgraph.neighborhood(ids, hops=1, limit=80)
    allids = list(nb)
    ph = ",".join("?" * len(allids))
    names = {r["id"]: r for r in db.q(f"SELECT id,name,type,props FROM aj_nodes WHERE id IN ({ph})", tuple(allids))}
    for i in ids:
        n = names.get(i)
        if n:
            refs[f"G{i}"] = {"kind": "сущность", "title": n["name"], "href": "#/journal/graph"}
    for e in db.q(f"SELECT src,dst,rel,prov,n FROM aj_edges WHERE src IN ({ph}) AND dst IN ({ph}) AND rel NOT IN ('about','computed_by') LIMIT 160", tuple(allids) * 2):
        s, d = names.get(e["src"]), names.get(e["dst"])
        if not s or not d:
            continue
        if e["rel"] == "has_metric":
            obs = json.loads(d["props"] or "{}").get("obs", [])[-3:]
            if obs:
                lines.append(f"- [G{s['id']}] {s['name']} · {d['name']}: " + "; ".join(f"{o['v']:g} {o.get('u') or ''}".strip() + (f" ({o['y']})" if o.get("y") else "")
                                                                         + f" [{o.get('l') or ''}]" for o in obs))
                refs.setdefault(f"G{s['id']}", {"kind": "сущность", "title": s["name"], "href": "#/journal/graph"})
            continue
        pr = json.loads(e["prov"] or "[]")
        lab = sorted({x.get("l", "связь") for x in pr})
        lines.append(f"- [G{s['id']}] {s['name']} —{ajgraph.RELATIONS.get(e['rel'], {}).get('label', e['rel'])}→ [G{d['id']}] {d['name']} [{', '.join(lab)}; подтверждений {e['n']}]")
        for x in (s, d):
            refs.setdefault(f"G{x['id']}", {"kind": "сущность", "title": x["name"], "href": "#/journal/graph"})
    out = ajgraph.access_text(allids) + "СВЯЗИ И ЧИСЛА:\n" + "\n".join(lines[:90])
    tl = ajgraph.timeline_text(allids)
    if tl:
        out += "\n" + tl
    return out, refs


def context(question):
    """Контекст из базы и словарь меток → что за ними стоит (для ссылок в ответе)."""
    refs, parts = {}, []
    gtxt, grefs = _graph_block(_nodes_in(question))
    if gtxt:
        parts.append("КАРТОТЕКА:\n" + gtxt)
        refs.update(grefs)
    now = time.time()
    ev = []
    for e in db.q("SELECT * FROM aj_evidence WHERE reused_from IS NULL ORDER BY id DESC LIMIT 4000"):
        if not ajtrust.usable(e):
            continue
        s = ajlib._score(question, f"{e.get('subject') or ''} {e['claim']}")
        if s >= 0.12:
            ev.append((s, e))
    ev = [e for _, e in sorted(ev, key=lambda x: -x[0])[:25]]
    if ev:
        parts.append("УЛИКИ (с итогом сверки с источником; «устарело» — срок годности вышел, могло измениться):\n" + "\n".join(
            f"- [E{e['id']}] {e['claim'][:300]} — {e['source_name'] or ''} {e['source_date'] or ''}; {ajtrust.badge(e)}"
            + ("; устарело" if ajlib.expires_at(e) < now else "") for e in ev))
        for e in ev:
            refs[f"E{e['id']}"] = {"kind": "улика", "title": e["claim"][:200], "href": e["source_url"], "trust": e.get("trust"), "verdict": e.get("trust_verdict")}
    norms, _ = ajlib.law_for(0, question, limit=10)
    if norms:
        parts.append("НОРМЫ ПРАВА (действующие):\n" + "\n".join(f"- [N{n['id']}] {n['jurisdiction'] or ''} {n['act']} {n['article'] or ''}: {n['rule'][:300]}"
                                                                + f" С {n['effective_from'] or '?'}" + (f" по {n['effective_to']}" if n["effective_to"] else "") for n in norms))
        for n in norms:
            refs[f"N{n['id']}"] = {"kind": "норма", "title": f"{n['act']} {n['article'] or ''}".strip(), "href": n["source_url"]}
    fcs = sorted(((ajlib._score(question, f"{f['question']} {f['answer']}"), f) for f in db.q("SELECT * FROM aj_forecasts ORDER BY id DESC LIMIT 1000")),
                 key=lambda x: -x[0])
    fcs = [f for s, f in fcs if s >= 0.15][:8]
    if fcs:
        st = {"open": "ждёт срока", "hit": "сбылся", "miss": "не сбылся"}
        parts.append("ПРОГНОЗЫ РЕДАКЦИИ:\n" + "\n".join(f"- [F{f['id']}] {f['question']} → {f['answer']}" + (f" ({round(f['probability'] * 100)}%)" if f["probability"] is not None else "")
                                                       + f", срок {f['horizon'] or '?'}, {st.get(f['status'], f['status'])}" + (f": {f['note'][:200]}" if f["note"] else "") for f in fcs))
        for f in fcs:
            refs[f"F{f['id']}"] = {"kind": "прогноз", "title": f["question"], "href": f"#/journal/case/{f['case_id']}"}
    paras = []
    for i in db.q("SELECT id, title, body FROM aj_issues ORDER BY id DESC LIMIT 50"):
        for ptxt in re.split(r"\n\s*\n", i["body"] or ""):
            if len(ptxt) > 120 and not ptxt.lstrip().startswith(("```", "|")):
                s = ajlib._score(question, ptxt)
                if s >= 0.15:
                    paras.append((s, i, ptxt))
    paras = sorted(paras, key=lambda x: -x[0])[:6]
    if paras:
        parts.append("ИЗ ВЫПУСКОВ:\n" + "\n".join(f"- [I{i['id']}] " + re.sub(r"\s+", " ", p)[:700] for _, i, p in paras))
        for _, i, _p in paras:
            refs[f"I{i['id']}"] = {"kind": "выпуск", "title": i["title"], "href": f"/journal/{i['id']}"}
    ls = [r for r in db.q("SELECT * FROM aj_lessons WHERE active=1") if r["kind"] == "rule" or ajlib._score(question, f"{r['subject']} {r['text']}") >= 0.12]
    if ls and parts:                       # уроки — поправки к базе; без самой базы отвечать не на чем
        parts.append("УРОКИ РЕДАКЦИИ (поправки главного редактора — важнее всего остального):\n" + "\n".join(f"- [L{r['id']}] {r['text']}" for r in ls))
        for r in ls:
            refs[f"L{r['id']}"] = {"kind": "урок", "title": r["text"][:200], "href": "#/journal/lessons"}
    return "\n\n".join(parts), refs


TASK = """Вопрос читателя: «{q}»

Отвечай ТОЛЬКО по базе редакции ниже. Своих знаний и догадок не добавляй; поиска нет.
Каждое утверждение — с меткой основания в квадратных скобках, как в базе: [E12], [N3], [G40], [F5], [I1], [L2]. Без метки утверждать нельзя.
Различай факт, расчёт, прогноз и версию. Помни правило участника: факт о соседнем проекте или материнской компании — не факт об участнике.
Если в базе ответа нет или он неполный — скажи прямо, чего не хватает, и предложи формулировку расследования.
Улика «устарело» — могла измениться: так и скажи.

БАЗА РЕДАКЦИИ:
{ctx}

JSON: {{"answer": "ответ, 1–3 абзаца, с метками", "confidence": "высокая|средняя|низкая", "gaps": "чего нет в базе (пусто, если всё есть)",
 "case_order": "формулировка расследования, если стоит его открыть, иначе пусто"}}"""


def ask(user_id, question, llm):
    ctx, refs = context(question)
    if not ctx:
        ans = {"answer": "В базе редакции об этом пока ничего нет.", "confidence": "низкая", "gaps": "нет ни улик, ни сущностей картотеки по вопросу",
               "case_order": question}
        used, dropped = {}, 0
    else:
        out, _ = llm(None, "eva", TASK.format(q=question[:600], ctx=ctx[:30000]), web=False, effort="medium", max_out=6000)
        text = str(out.get("answer") or "").strip()
        dropped = 0

        def keep(m):
            nonlocal dropped
            if m.group(1) in refs:
                return m.group(0)
            dropped += 1
            return ""
        text = re.sub(r"\[([EFGILMN]\d+)\]", keep, text)
        used = {k: refs[k] for k in dict.fromkeys(re.findall(r"\[([EFGILMN]\d+)\]", text))}
        conf = str(out.get("confidence") or "").strip().lower()
        if not used:
            conf = "низкая"
        ans = {"answer": text or "Ответа не получилось.", "confidence": conf if conf in ("высокая", "средняя", "низкая") else "средняя",
               "gaps": str(out.get("gaps") or "")[:600], "case_order": str(out.get("case_order") or "")[:600]}
    aid = db.run("INSERT INTO aj_asks(user_id,question,answer,refs,confidence,gaps,case_order,dropped,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                 (user_id, question[:1000], ans["answer"], json.dumps(used, ensure_ascii=False), ans["confidence"], ans["gaps"], ans["case_order"], dropped, time.time()))
    return {"id": aid, "question": question, **ans, "refs": used, "dropped": dropped}


def recent(user_id, n=20):
    rows = db.q("SELECT * FROM aj_asks WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, n))
    for r in rows:
        r["refs"] = json.loads(r["refs"] or "{}")
    return rows
