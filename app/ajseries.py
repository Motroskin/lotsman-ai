"""Серии «А ты знал?»: редакция продолжает писать про одну компанию.

После выпуска можно нажать «Продолжить про компанию». Ева сама ищет следующие темы: что картотека
про компанию ещё не знает, какие противоречия не разобраны, какие прогнозы скоро наступят, что изменилось
во времени, какие версии ждут проверки, что нового в открытых источниках. Темы, повторяющие уже вышедшие выпуски,
отсекаются кодом. Каждая тема — с оценкой новизны, интереса, проверяемости и значимости.

Режим «сама» (по умолчанию): когда редакция свободна, Ева запускает лучшую тему как новое дело — до заданного
числа выпусков; после каждого выпуска темы обновляются с учётом нового знания. Режим «по выбору»: Ева предлагает,
человек выбирает. Новые дела серии получают базу прошлых: заметки, улики, нормы и модели (общие библиотеки).
"""
import json
import re
import time

from . import ajconflict, ajgraph, ajlib, db

SCHEMA = """
CREATE TABLE IF NOT EXISTS aj_series (
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, target TEXT NOT NULL, root_case_id INTEGER, auto INTEGER NOT NULL DEFAULT 1,
  max_issues INTEGER NOT NULL DEFAULT 3, status TEXT NOT NULL DEFAULT 'active', want_topics INTEGER NOT NULL DEFAULT 1,
  created_by INTEGER, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS aj_topics (
  id INTEGER PRIMARY KEY, series_id INTEGER NOT NULL, title TEXT NOT NULL, hook TEXT, angle TEXT, find TEXT, known TEXT, scores TEXT,
  score REAL NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'proposed', case_id INTEGER, created_at REAL NOT NULL
);
"""
W = {"novelty": 1.2, "interest": 1.0, "verifiable": 1.1, "consequence": 1.0}
REPEAT = 0.42


def init():
    db.conn().executescript(SCHEMA)
    try:
        db.conn().execute("ALTER TABLE aj_cases ADD COLUMN series_id INTEGER")
    except Exception:  # noqa: BLE001
        pass


def _n(s):
    return re.sub(r"\s+", " ", re.sub(r"[«»\"'()]", " ", (s or "").lower().replace("ё", "е"))).strip()


def start(case, user_id, auto=True, max_issues=3):
    """Серия от дела: про ту же компанию — одна серия; дело к ней прикрепляется."""
    plan = json.loads(case["plan"] or "{}")
    target = str(plan.get("target") or case["title"])[:120]
    s = db.one("SELECT * FROM aj_series WHERE id=?", (case["series_id"],)) if case.get("series_id") else None
    if not s:
        s = next((x for x in db.q("SELECT * FROM aj_series WHERE status<>'stopped' ORDER BY id DESC") if _n(x["target"]) == _n(target)), None)
    now = time.time()
    if s:
        db.run("UPDATE aj_series SET auto=?, max_issues=?, status='active', want_topics=1, updated_at=? WHERE id=?", (int(auto), max_issues, now, s["id"]))
        sid = s["id"]
    else:
        sid = db.run("INSERT INTO aj_series(title,target,root_case_id,auto,max_issues,status,want_topics,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (f"Серия про {target}", target, case["id"], int(auto), max_issues, "active", 1, user_id, now, now))
    db.run("UPDATE aj_cases SET series_id=? WHERE id=?", (sid, case["id"]))
    return sid


def cases(sid):
    return db.q("SELECT c.id, c.title, c.status, c.phase, c.spent, c.plan, i.id issue_id, i.title issue_title, i.short, i.trust FROM aj_cases c "
                "LEFT JOIN aj_issues i ON i.case_id=c.id WHERE c.series_id=? ORDER BY c.id", (sid,))


def issues_done(sid):
    return sum(1 for c in cases(sid) if c["issue_id"])


def target_node(sid):
    s = db.one("SELECT target FROM aj_series WHERE id=?", (sid,))
    return ajgraph.find(s["target"]) if s else None


def material(sid):
    """Что Ева видит, когда ищет темы: вышедшие выпуски, пробелы картотеки, противоречия, прогнозы, история, версии."""
    s = db.one("SELECT * FROM aj_series WHERE id=?", (sid,))
    cs = cases(sid)
    parts = []
    done = [c for c in cs if c["issue_id"]]
    if done:
        parts.append("УЖЕ ВЫШЛО В СЕРИИ (не повторять, идти дальше):\n" + "\n".join(
            f"- «{c['issue_title']}»" + (f" — коротко: {c['short']}" if c["short"] else "") for c in done))
        for c in done[-2:]:
            p = json.loads(c["plan"] or "{}")
            fs = [f.get("text") for f in p.get("findings") or [] if isinstance(f, dict)][:6]
            if fs:
                parts.append(f"Находки выпуска «{c['issue_title']}»:\n" + "\n".join(f"- {x[:240]}" for x in fs))
    n = target_node(sid)
    if n:
        gaps = [x["q"] for x in ajgraph.cq_report(n["id"]) if not x["ok"]]
        if gaps:
            parts.append("ЧЕГО КАРТОТЕКА ПРО КОМПАНИЮ НЕ ЗНАЕТ: " + "; ".join(gaps))
        nb = list(ajgraph.neighborhood([n["id"]], hops=1, limit=60))
        tl = ajgraph.timeline_text(nb, limit=15)
        if tl:
            parts.append(tl)
    ids = [c["id"] for c in cs]
    if ids:
        ph = ",".join("?" * len(ids))
        conf = db.q(f"SELECT * FROM aj_conflicts WHERE case_id IN ({ph}) AND status='open' ORDER BY priority DESC LIMIT 8", tuple(ids))
        if conf:
            parts.append("НЕРАЗОБРАННЫЕ ПРОТИВОРЕЧИЯ:\n" + ajconflict.text(conf))
        fc = db.q(f"SELECT question, answer, horizon, grade, status FROM aj_forecasts WHERE case_id IN ({ph}) ORDER BY id DESC LIMIT 12", tuple(ids))
        if fc:
            parts.append("ПРОГНОЗЫ СЕРИИ:\n" + "\n".join(f"- {f['question']} → {f['answer']} (срок {f['horizon'] or '?'}; "
                                                       + ("версия" if f["grade"] == "version" else "прогноз") + f", {f['status']})" for f in fc))
        bad = db.q(f"SELECT claim FROM aj_evidence WHERE case_id IN ({ph}) AND trust_verdict IN ('fail','other','contra') ORDER BY id DESC LIMIT 6", tuple(ids))
        if bad:
            parts.append("НЕ ПОДТВЕРДИЛОСЬ ИСТОЧНИКАМИ (может быть темой — что на самом деле):\n" + "\n".join(f"- {b['claim'][:200]}" for b in bad))
    old = db.q("SELECT title, status FROM aj_topics WHERE series_id=? AND status IN ('rejected','started','done')", (sid,))
    if old:
        parts.append("ТЕМЫ, КОТОРЫЕ УЖЕ БРАЛИ ИЛИ ОТКЛОНИЛИ:\n" + "\n".join(f"- {t['title']} ({t['status']})" for t in old))
    return s, "\n\n".join(parts)


TASK = """Ты — Ева, главный редактор журнала расследований «А ты знал?». Серия про «{target}». Найди СЛЕДУЮЩИЕ темы — такие, чтобы читатель
узнал о компании то, чего не знал, а редакция могла это доказать открытыми данными, расчётом и правом.

Где искать темы: пробелы картотеки, неразобранные противоречия, прогнозы с близким сроком, изменения во времени, версии, которые
можно превратить в факты, улики, не подтвердившиеся источником, и свежие события в открытых источниках (ищи новости и отчёты
последних месяцев — коротко, это поводы, а не расследование). Компании — в любой глубине; люди — только в публичной роли.
Никакой закрытой информации и утечек, кроме уже опубликованных.
Темы — с прицелом на Россию: российский рынок, регулирование, покупатели, маршруты, цены её экспорта; мировое — только если оно серьёзно меняет картину.

{material}

Предложи 5–7 тем. Каждая — новая по сравнению с уже вышедшими, не пересказ. Для каждой:
- title — заголовок «А ты знал, что…?» (одна фраза, конкретно);
- hook — почему это интересно читателю сейчас (повод, новость, срок);
- angle — что нового по сравнению с прошлыми выпусками;
- find — что найти, посчитать и проверить по праву;
- known — на что из базы можно опереться;
- open_data — true, если тему можно доказать открытыми данными;
- scores — от 1 до 5: novelty (новизна для читателя), interest (интерес), verifiable (насколько проверяемо), consequence (значимость для рынка).
JSON: {{"say": "реплика Евы", "topics": [{{"title": "…", "hook": "…", "angle": "…", "find": "…", "known": "…", "open_data": true,
 "scores": {{"novelty": 4, "interest": 4, "verifiable": 4, "consequence": 3}}}}]}}"""


def propose(sid, llm):
    """Ева ищет темы. Повторы вышедших выпусков и закрытые для открытых данных темы отсекаются кодом."""
    s, mat = material(sid)
    out, _ = llm(s["root_case_id"], "eva", TASK.format(target=s["target"], material=mat or "(база по компании пока небольшая)"), web=True, effort="medium", max_out=12000)
    prior = [f"{c['issue_title']} {c['short'] or ''}" for c in cases(sid) if c["issue_id"]] + \
            [t["title"] for t in db.q("SELECT title FROM aj_topics WHERE series_id=? AND status IN ('started','done','rejected','proposed')", (sid,))]
    db.run("UPDATE aj_topics SET status='old' WHERE series_id=? AND status='proposed'", (sid,))
    n = skipped = 0
    for t in out.get("topics") or []:
        if not isinstance(t, dict) or not str(t.get("title") or "").strip():
            continue
        title = str(t["title"]).strip()[:240]
        if t.get("open_data") is False or any(ajlib._score(f"{title} {t.get('angle') or ''}", p) >= REPEAT for p in prior):
            skipped += 1
            continue
        sc = t.get("scores") if isinstance(t.get("scores"), dict) else {}
        vals = {k: max(1, min(5, int(float(sc.get(k) or 3)))) for k in W}
        score = round(sum(vals[k] * W[k] for k in W) / sum(W.values()), 2)
        db.run("INSERT INTO aj_topics(series_id,title,hook,angle,find,known,scores,score,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
               (sid, title, str(t.get("hook") or "")[:600], str(t.get("angle") or "")[:600], str(t.get("find") or "")[:800],
                str(t.get("known") or "")[:600], json.dumps(vals), score, "proposed", time.time()))
        prior.append(title)
        n += 1
    db.run("UPDATE aj_series SET want_topics=0, updated_at=? WHERE id=?", (time.time(), sid))
    return n, skipped, str(out.get("say") or "")


def start_topic(tid):
    """Тема → новое дело серии в очереди редакции."""
    t = db.one("SELECT * FROM aj_topics WHERE id=?", (tid,))
    s = db.one("SELECT * FROM aj_series WHERE id=?", (t["series_id"],))
    done = [c for c in cases(s["id"]) if c["issue_id"]]
    order = (f"{t['title']}\n\nПродолжение серии про «{s['target']}». Объект расследования — {s['target']}.\n"
             f"Угол: {t['angle'] or '—'}\nЧто найти и посчитать: {t['find'] or '—'}\nНа что опереться из базы редакции: {t['known'] or '—'}\n"
             + ("Уже вышли выпуски серии (не повторять их): " + "; ".join(f"«{c['issue_title']}»" for c in done) if done else ""))
    now = time.time()
    cid = db.run("INSERT INTO aj_cases(title,order_text,kind,status,phase,plan,created_by,series_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                 (t["title"][:90], order, "investigate", "queued", "brief", "{}", s["created_by"], s["id"], now, now))
    db.run("UPDATE aj_topics SET status='started', case_id=? WHERE id=?", (cid, tid))
    return cid


def on_issue(case_id):
    """Выпуск серии вышел: тема закрыта, Еве пора искать следующие с учётом нового знания."""
    c = db.one("SELECT series_id FROM aj_cases WHERE id=?", (case_id,))
    if c and c["series_id"]:
        db.run("UPDATE aj_topics SET status='done' WHERE case_id=?", (case_id,))
        s = db.one("SELECT * FROM aj_series WHERE id=?", (c["series_id"],))
        if s["status"] == "active":
            if issues_done(s["id"]) >= s["max_issues"] + 1:          # первый выпуск — исходное дело, дальше — max_issues новых
                db.run("UPDATE aj_series SET status='done', updated_at=? WHERE id=?", (time.time(), s["id"]))
            else:
                db.run("UPDATE aj_series SET want_topics=1, updated_at=? WHERE id=?", (time.time(), s["id"]))


def work(llm, log, engine_state):
    """Ход серий, когда редакция свободна: найти темы или запустить лучшую. True — что-то сделано."""
    for s in db.q("SELECT * FROM aj_series WHERE status='active' ORDER BY id"):
        if db.one("SELECT 1 FROM aj_cases WHERE series_id=? AND status IN ('queued','active')", (s["id"],)):
            continue
        if s["want_topics"] or (s["auto"] and not db.one("SELECT 1 FROM aj_topics WHERE series_id=? AND status='proposed'", (s["id"],))):
            engine_state("working", f"Ева ищет новые темы про «{s['target']}»")
            n, skipped, say = propose(s["id"], llm)
            log(s["root_case_id"], "eva", "topics", (say + " " if say else "") + f"Новых тем для серии про «{s['target']}»: {n}"
                + (f", отсеяно {skipped} — повторы или не доказать открытыми данными" if skipped else "") + ".",
                {"topics": [dict(r) for r in db.q("SELECT id, title, score FROM aj_topics WHERE series_id=? AND status='proposed' ORDER BY score DESC", (s["id"],))]})
            if not n and s["auto"]:
                db.run("UPDATE aj_series SET status='done', updated_at=? WHERE id=?", (time.time(), s["id"]))
            return True
        if s["auto"]:
            t = db.one("SELECT * FROM aj_topics WHERE series_id=? AND status='proposed' ORDER BY score DESC, id LIMIT 1", (s["id"],))
            if t:
                cid = start_topic(t["id"])
                log(cid, "eva", "order", f"Серия про «{s['target']}»: Ева сама взяла следующую тему — «{t['title']}» (оценка {t['score']:.1f} из 5).")
                return True
    return False


def detail(sid):
    s = db.one("SELECT * FROM aj_series WHERE id=?", (sid,))
    if not s:
        return None
    topics = db.q("SELECT * FROM aj_topics WHERE series_id=? AND status<>'old' ORDER BY CASE status WHEN 'proposed' THEN 0 WHEN 'started' THEN 1 WHEN 'done' THEN 2 ELSE 3 END, score DESC, id", (sid,))
    for t in topics:
        t["scores"] = json.loads(t["scores"] or "{}")
    cs = [{k: c[k] for k in ("id", "title", "status", "phase", "spent", "issue_id", "issue_title", "short", "trust")} for c in cases(sid)]
    return {"series": s, "topics": topics, "cases": cs, "issues": sum(1 for c in cs if c["issue_id"])}
