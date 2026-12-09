"""Общие библиотеки редакции «А ты знал?»: право, улики и модели переходят из дела в дело.

- Право: нормы прошлых дел со сроком действия. Истёкшая норма в новое дело не попадает; норма, которую
  не перепроверяли больше полугода, подаётся с пометкой «перепроверить» (санкционные списки меняются).
  Если библиотеки хватает на вопрос, Детектив берёт нормы из неё и не тратит поиск.
- Улики: у каждой — срок годности по виду. Санкции — 90 дней, проверка реальности — 180, новости и оценки — год,
  отчётность — полтора года. Свежие и подтверждённые источником улики о том же участнике новое дело получает сразу;
  устаревшие Журналист перепроверяет первыми.
- Модели: посчитанная модель прошлого дела — шаблон. Детектив адаптирует её под новый объект, а не пишет с нуля.
Без вызовов ИИ, кроме одного короткого ответа «хватает ли библиотеки права» (решает вызывающий код).
"""
import datetime as dt
import json
import re
import time

from . import db

LAW_FRESH = 180 * 86400
TTL = {"sanctions": 90, "reality": 180, "media": 365, "estimate": 365, "leak": 365, "official": 540, "report": 540}
STOP = {"который", "которые", "компании", "компания", "проекта", "проект", "является", "против", "сколько", "можно", "через", "после", "между", "также"}


def init():
    for t, col in (("aj_norms", "reused_from INTEGER"), ("aj_evidence", "reused_from INTEGER"), ("aj_tools", "template_of INTEGER")):
        try:
            db.conn().execute(f"ALTER TABLE {t} ADD COLUMN {col}")
        except Exception:  # noqa: BLE001
            pass


def stems(text):
    return {w[:6] for w in re.findall(r"[a-zа-яё0-9]{5,}", (text or "").lower().replace("ё", "е")) if w not in STOP}


def _score(q, text):
    a, b = stems(q), stems(text)
    return len(a & b) / (len(a) ** 0.5 * max(1, len(b)) ** 0.5) if a and b else 0.0


def _date(s):
    s = str(s or "")
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s) or re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if not m:
        y = re.search(r"(19|20)\d{2}", s)
        return dt.date(int(y.group(0)), 12, 31) if y else None
    g = m.groups()
    try:
        return dt.date(int(g[2]), int(g[1]), int(g[0])) if len(g[0]) <= 2 else dt.date(int(g[0]), int(g[1]), int(g[2]))
    except ValueError:
        return None


# ---------- право ----------

def norm_valid(n, today=None):
    end = _date(n.get("effective_to"))
    return not end or end >= (today or dt.date.today())


def law_for(case_id, question, target="", limit=12):
    """Нормы из прошлых дел, относящиеся к вопросу: (действующие, истёкшие). Повторы одного акта и статьи схлопываются."""
    q = f"{question} {target}"
    seen, good, gone = set(), [], []
    rows = db.q("SELECT * FROM aj_norms WHERE case_id<>? AND reused_from IS NULL ORDER BY id DESC LIMIT 2000", (case_id,))
    scored = sorted(((_score(q, f"{n['act']} {n['article']} {n['applies_to']} {n['rule']}"), n) for n in rows), key=lambda x: -x[0])
    for s, n in scored:
        if s < 0.12:
            break
        k = (n["act"].lower()[:80], (n["article"] or "").lower(), n["jurisdiction"])
        if k in seen:
            continue
        seen.add(k)
        (good if norm_valid(n) else gone).append(n)
        if len(good) >= limit:
            break
    return good, gone[:5]


def law_text(rows):
    now = time.time()
    return "\n".join(f"- [LN{n['id']}] {n['jurisdiction'] or ''} · {n['act']} {n['article'] or ''}: {n['rule'][:400]}"
                     + (f" Применяется к: {n['applies_to'][:200]}." if n["applies_to"] else "")
                     + f" Действует: с {n['effective_from'] or '?'}" + (f" по {n['effective_to']}" if n["effective_to"] else "") + "."
                     + (" (первоисточник)" if n["official"] else "")
                     + (" ПЕРЕПРОВЕРИТЬ: в библиотеке больше полугода." if now - n["created_at"] > LAW_FRESH else "")
                     for n in rows)


def adopt_norms(case_id, ids):
    """Скопировать нормы библиотеки в дело. Возвращает число взятых."""
    n = 0
    for i in ids:
        m = re.match(r"(?:LN)?(\d+)", str(i))
        src = db.one("SELECT * FROM aj_norms WHERE id=?", (int(m.group(1)),)) if m else None
        if not src or not norm_valid(src) or db.one("SELECT 1 FROM aj_norms WHERE case_id=? AND (reused_from=? OR source_url=? AND act=?)",
                                                    (case_id, src["id"], src["source_url"], src["act"])):
            continue
        db.run("INSERT INTO aj_norms(case_id,act,article,jurisdiction,applies_to,rule,effective_from,effective_to,exceptions,source_url,official,reused_from,created_at) "
               "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (case_id, src["act"], src["article"], src["jurisdiction"], src["applies_to"], src["rule"], src["effective_from"],
                                                    src["effective_to"], src["exceptions"], src["source_url"], src["official"], src["id"], src["created_at"]))
        n += 1
    return n


# ---------- улики ----------

def expires_at(e):
    return (e["created_at"] or 0) + TTL.get(e.get("kind") or "media", 365) * 86400


def names_for(case_id, plan):
    """Имена объекта расследования и его ближайших соседей по картотеке — по ним ищем улики прошлых дел."""
    out = [plan.get("target") or ""] + list(plan.get("aliases") or [])
    tid = plan.get("target_node")
    if tid:
        out += [r["name"] for r in db.q("SELECT n.name FROM aj_edges e JOIN aj_nodes n ON n.id = CASE WHEN e.src=? THEN e.dst ELSE e.src END "
                                        "WHERE (e.src=? OR e.dst=?) AND n.type IN ('company','asset','facility') LIMIT 30", (tid, tid, tid))]
    return [x for x in dict.fromkeys(x.strip() for x in out) if len(x) >= 3]


def evidence_for(case_id, plan, limit=30):
    """Улики прошлых дел об объекте и соседях: (свежие и подтверждённые, устаревшие)."""
    names = names_for(case_id, plan)
    if not names:
        return [], []
    keys = [n.lower().replace("ё", "е")[:max(4, len(n) - 2)] for n in names]
    fresh, old, seen = [], [], set()
    now = time.time()
    for e in db.q("SELECT * FROM aj_evidence WHERE case_id<>? AND reused_from IS NULL ORDER BY id DESC LIMIT 3000", (case_id,)):
        txt = f"{e.get('subject') or ''} {e['claim']}".lower().replace("ё", "е")
        if not any(k in txt for k in keys):
            continue
        if e.get("trust_verdict") in ("fail", "other", "contra"):
            continue
        k = (e["source_url"], e["claim"][:120])
        if k in seen:
            continue
        seen.add(k)
        (fresh if expires_at(e) > now else old).append(e)
    return fresh[:limit], old[:10]


def adopt_evidence(case_id, rows):
    n = 0
    for e in rows:
        db.run("INSERT INTO aj_evidence(case_id,claim,source_url,source_name,source_date,kind,reliability,subject,quote,trust,trust_verdict,trust_note,trust_quote,trust_at,"
               "reused_from,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (case_id, e["claim"], e["source_url"], e["source_name"], e["source_date"], e["kind"], e["reliability"], e.get("subject"), e.get("quote"),
                e.get("trust"), e.get("trust_verdict"), e.get("trust_note"), e.get("trust_quote"), e.get("trust_at"), e["id"], e["created_at"]))
        n += 1
    return n


def stale_text(rows):
    return "\n".join(f"- {e['claim'][:240]} — {e['source_name'] or ''} {e['source_date'] or ''} (проверено {dt.date.fromtimestamp(e['created_at']).strftime('%d.%m.%Y')}, "
                     f"срок годности {TTL.get(e['kind'] or 'media', 365)} дн. истёк)" for e in rows)


# ---------- модели ----------

def template_for(case_id, name, question, min_score=0.3):
    """Лучшая посчитанная модель прошлых дел на ту же тему или None."""
    best, bs = None, 0.0
    q = f"{name} {question}"
    for t in db.q("SELECT id, case_id, name, purpose, params, code FROM aj_tools WHERE ok=1 AND case_id<>? AND COALESCE(code,'')<>'' ORDER BY id DESC LIMIT 500", (case_id,)):
        s = _score(q, f"{t['name']} {t['name']} {t['purpose']}")
        if s > bs:
            best, bs = t, s
    return best if best and bs >= min_score else None


def template_text(t):
    try:
        params = json.loads(t["params"] or "[]")
    except ValueError:
        params = []
    ps = "; ".join(f"{p.get('name')} = {p.get('value')} {p.get('unit') or ''}" for p in params[:20] if isinstance(p, dict))
    return (f"ШАБЛОН ИЗ ПРОШЛОГО ДЕЛА — модель [M{t['id']}] «{t['name']}»: {t['purpose'] or ''}\n"
            f"Её параметры были: {ps or '—'}\n"
            "Возьми её логику за основу и адаптируй под этот объект: замени параметры на данные этого дела (из заметок, норм, картотеки), "
            "добавь то, чего не хватает, исправь то, что к этому объекту не подходит. Проверенную логику не переписывай с нуля.\n"
            f"```python\n{(t['code'] or '')[:7000]}\n```")
