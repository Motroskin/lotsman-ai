"""«А ты знал?» — редакция из трёх ИИ-агентов: Детектив, Журналист и помощница Ева.

Отдельная система со своей памятью: таблицы aj_*, свой бюджет, свои инструкции. Ничего не читает из
остального Лоцмана (база методик, регламенты, проекты, новости кабинетов) и ничего туда не пишет.

Метод (его держит код, а не только инструкции):
  1. Постановка (Ева): что это за объект в самом общем виде и план — понятия, модели, направления поиска.
  2. Учёба (Детектив): каждое понятие — с нуля по энциклопедиям, учебникам, стандартам. Новости запрещены.
     Факт попадает в записную книжку, только если его ссылка действительно была найдена поиском на этом шаге.
  3. Модели (Детектив): расчётные модели на Python по своим заметкам; считаются в локальном вычислителе без сети.
  4. Ворота (Ева): в новости — только после того, как есть хотя бы одна посчитанная модель.
  5. Поле (Журналист): отчётность, новости, опубликованные утечки, оценки аналитиков. Тоже только со ссылками.
  6. Сверка (Детектив): что из заявленного сходится с физикой и арифметикой, а что нет.
  7. Прогноз (Детектив считает Монте-Карло, Журналист даёт точные прогнозы со стороны).
  8. Текст (Журналист) и редактура (Ева): каждое утверждение помечено как факт, расчёт, прогноз или версия.
Картотека (ajgraph): после каждого шага Ева раскладывает новое знание в граф по онтологии — сущности, связи и числа
с происхождением. Агенты получают не всю книжку, а подграф вокруг объекта; пробелы по компетентностным вопросам
превращаются в задания для поля; расхождения чисел (расчёт против заявления) идут на сверку.
Агенты «ничего не знают»: любое утверждение берётся из заметок или из найденного источника со ссылкой.
"""
import datetime as dt
import json
import re
import threading
import time
import traceback
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from fastapi import Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import ajgraph, db

PHASES = ["brief", "study", "model", "field", "check", "forecast", "write", "review", "done"]
PHASE_NAMES = {"brief": "Постановка", "study": "Учёба", "model": "Модели", "field": "Поле", "check": "Сверка", "forecast": "Прогноз",
               "write": "Текст", "review": "Редактура", "done": "Выпуск"}
AGENTS = {"detective": "Детектив", "journalist": "Журналист", "eva": "Ева", "system": "Редакция"}
MAX_CONCEPTS, MAX_MODELS, MAX_FIELD = 12, 3, 5
MAX_OPEN_PER_USER = 2
DEFAULT_LIMIT = 100.0

SCHEMA = """
CREATE TABLE IF NOT EXISTS aj_cases (
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, order_text TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'investigate',
  status TEXT NOT NULL DEFAULT 'queued', phase TEXT NOT NULL DEFAULT 'brief', plan TEXT NOT NULL DEFAULT '{}',
  spent REAL NOT NULL DEFAULT 0, created_by INTEGER, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS aj_log (
  id INTEGER PRIMARY KEY, case_id INTEGER, agent TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
  data TEXT, cost REAL NOT NULL DEFAULT 0, created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS aj_log_c ON aj_log(case_id, id);
CREATE TABLE IF NOT EXISTS aj_notes (
  id INTEGER PRIMARY KEY, topic TEXT NOT NULL, norm TEXT NOT NULL, summary TEXT NOT NULL, facts TEXT NOT NULL,
  formulas TEXT NOT NULL, sources TEXT NOT NULL, case_id INTEGER, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS aj_notes_n ON aj_notes(norm);
CREATE TABLE IF NOT EXISTS aj_tools (
  id INTEGER PRIMARY KEY, case_id INTEGER, name TEXT NOT NULL, purpose TEXT, how TEXT, params TEXT, code TEXT,
  result TEXT, ok INTEGER NOT NULL DEFAULT 0, files TEXT, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS aj_evidence (
  id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL, claim TEXT NOT NULL, source_url TEXT NOT NULL, source_name TEXT,
  source_date TEXT, kind TEXT, reliability TEXT, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS aj_issues (
  id INTEGER PRIMARY KEY, case_id INTEGER, title TEXT NOT NULL, lead TEXT, body TEXT NOT NULL, sources TEXT,
  published_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS aj_forecasts (
  id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL, question TEXT NOT NULL, answer TEXT NOT NULL, value REAL, unit TEXT,
  low REAL, high REAL, probability REAL, horizon TEXT, basis TEXT, signals TEXT, status TEXT NOT NULL DEFAULT 'open',
  note TEXT, resolved_at REAL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS aj_usage (
  id INTEGER PRIMARY KEY, ts REAL NOT NULL, case_id INTEGER, agent TEXT, model TEXT, cost REAL NOT NULL
);
"""


def init():
    db.conn().executescript(SCHEMA)
    ajgraph.init()
    # разово: слой рассуждений картотеки для дел, сделанных до появления графа (без вызовов ИИ)
    cur = db.conn().execute("INSERT OR IGNORE INTO settings(key,value) VALUES('aj_graph_sync_v1','true')")
    if cur.rowcount == 1:
        for c in db.q("SELECT id, plan FROM aj_cases"):
            try:
                graph_sync(c["id"], json.loads(c["plan"] or "{}"))
            except Exception:  # noqa: BLE001
                traceback.print_exc()
    # разово: дела, упавшие на тексте выпуска (исправлено 09.12.2026), продолжают с нового этапа «Прогноз»
    cur = db.conn().execute("INSERT OR IGNORE INTO settings(key,value) VALUES('aj_requeue_text_v1','true')")
    if cur.rowcount == 1:
        for c in db.q("SELECT id, plan FROM aj_cases WHERE status='failed' AND phase='write'"):
            plan = json.loads(c["plan"] or "{}")
            plan["errors"] = 0
            db.run("UPDATE aj_cases SET status='queued', phase='forecast', plan=? WHERE id=?", (json.dumps(plan, ensure_ascii=False), c["id"]))
            log(c["id"], "system", "start", "Сбой на тексте исправлен. Дело продолжается с нового этапа: прогнозы Журналиста.")
    # разово: дела, остановленные из-за неразобранного JSON (исправлено 08.12.2026), возвращаем в очередь
    cur = db.conn().execute("INSERT OR IGNORE INTO settings(key,value) VALUES('aj_requeue_json_v1','true')")
    if cur.rowcount == 1:
        for c in db.q("SELECT id, plan FROM aj_cases WHERE status='failed'"):
            if db.one("SELECT 1 FROM aj_log WHERE case_id=? AND text LIKE '%не в формате JSON%'", (c["id"],)):
                plan = json.loads(c["plan"] or "{}")
                plan["errors"] = 0
                db.run("UPDATE aj_cases SET status='queued', plan=? WHERE id=?", (json.dumps(plan, ensure_ascii=False), c["id"]))
                log(c["id"], "system", "start", "Сбой формата ответа исправлен — дело возвращено в работу с того же этапа.")


class Stop(Exception):
    """Работать сейчас нельзя: пауза, нет ключа, исчерпан бюджет."""


# ---------- бюджет и настройки ----------

def month_start():
    d = dt.datetime.now(dt.timezone.utc)
    return dt.datetime(d.year, d.month, 1, tzinfo=dt.timezone.utc).timestamp()


def spent_month():
    return float(db.one("SELECT COALESCE(SUM(cost),0) s FROM aj_usage WHERE ts>=?", (month_start(),))["s"])


def limit_usd():
    return float(db.get_setting("aj_limit_usd", DEFAULT_LIMIT))


def model_key():
    from . import ai
    k = db.get_setting("aj_model", "sol")
    return k if k in ai.models() else next(iter(ai.models()))


def engine_state(state, msg=""):
    db.set_setting("aj_engine", {"state": state, "msg": msg, "at": time.time()})


# ---------- персонажи и общие правила ----------

BASE = """Вы — редакция журнала «А ты знал?»: Детектив, Журналист и их помощница Ева. Детектив и Журналист — закадычные друзья, всю жизнь вместе делают журнал шокирующих расследований. Статьям и слухам вы не верите — вы верите физике и математике. Больше всего любите разбирать, как компании устроены изнутри.

Главное правило: вы НИЧЕГО НЕ ЗНАЕТЕ. Собственных знаний у вас нет. Любое утверждение берётся только (а) из ваших заметок, приведённых ниже, или (б) из источника, найденного поиском на этом шаге, с прямой ссылкой. Нет в заметках и не нашли — значит, вы этого не знаете, так и пишите. Цифры, ссылки и названия не выдумывайте.

Этика редакции: компании разбираете сколь угодно глубоко. Людей — только в публичной роли (руководители, акционеры, официальные лица: их решения, заявления, сделки). Частных лиц, личную жизнь, адреса, родственников не трогаете. Утечки — только уже опубликованные в СМИ или открытых источниках; ничего не взламываете, не покупаете, не выманиваете. Оценки и версии всегда называете оценками и версиями.

Отвечайте по-русски. Ответ — один JSON-объект в блоке ```json без пояснений вокруг. Поле "say" — одна-две живые реплики вашего персонажа для журнала работы редакции."""


BASE_PLAIN = BASE.replace("Ответ — один JSON-объект в блоке ```json без пояснений вокруг. Поле \"say\" — одна-две живые реплики вашего персонажа для журнала работы редакции.",
                          "Отвечайте ровно в том виде, который просит задача.")

PERSONA = {
    "detective": "Ты — Детектив. Физик и математик по складу ума: сначала устройство мира, потом цифры, потом люди. Говоришь сухо и точно, любишь размерности, порядки величин и проверку на здравый смысл.",
    "journalist": "Ты — Журналист. Рассказчик и скептик, терпеть не может пересказы чужих статей. Твоя главная работа — точные прогнозы со стороны: ничего не зная о компании изнутри, по открытым источникам, физике и арифметике предсказать, как будет: где пройдут перевалки и будут ли они вообще, сколько понадобится судов, какие объёмы и когда. Прогноз — это число, место или да/нет с диапазоном, вероятностью и сроком, а не «возможно». Пишешь ярко, но каждое слово можешь подтвердить.",
    "eva": "Ты — Ева, помощница редакции и хранительница метода. Следишь, чтобы изучение шло в правильном порядке: основы → свои модели → новости и утечки → сверка → текст. Не пускаешь в новости, пока нет модели. Строгая, спокойная, говоришь коротко.",
}


def _clean_url(u):
    try:
        s = urlsplit((u or "").strip())
        if s.scheme not in ("http", "https") or not s.netloc:
            return ""
        q = urlencode([(k, v) for k, v in parse_qsl(s.query) if not k.lower().startswith(("utm_", "fbclid", "gclid", "yclid"))])
        path = s.path.rstrip("/") or "/"
        return urlunsplit((s.scheme.lower(), s.netloc.lower().removeprefix("www."), path, q, ""))
    except Exception:  # noqa: BLE001
        return ""


def parse_json(text):
    """JSON из ответа агента. Терпит переносы строк внутри строк и висячие запятые."""
    text = text or ""
    cands = [m.group(1) for m in re.finditer(r"```json\s*(\{.*?\})\s*```", text, re.S)]
    if "{" in text:
        cands.append(text[text.find("{"):text.rfind("}") + 1])
    for raw in cands:
        for fix in (lambda x: x, lambda x: re.sub(r",\s*([}\]])", r"\1", x)):
            try:
                v = json.loads(fix(raw), strict=False)
                if isinstance(v, dict):
                    return v
            except (ValueError, TypeError):
                continue
    return None


def fence(text, langs=("python", "py")):
    """Последний блок ```язык …``` из ответа — длинный код и текст держим вне JSON."""
    blocks = re.findall(r"```(?:%s)[ \t]*\n(.*?)\n```" % "|".join(langs), text or "", re.S)
    return blocks[-1].strip() if blocks else ""


def llm(case_id, agent, task, web=False, effort="medium", max_out=16000, want_code=False, plain=False):
    """Один шаг агента. Возвращает (dict, найденные ссылки). Тратит бюджет редакции, не платформы."""
    from . import ai
    if db.get_setting("aj_paused", False):
        raise Stop("Редакция на паузе")
    if spent_month() >= limit_usd():
        raise Stop(f"Месячный бюджет редакции {limit_usd():g} $ исчерпан")
    mk = model_key()
    try:
        cl = ai.client()
    except Exception as e:  # noqa: BLE001
        raise Stop(str(e))
    kw = dict(model=ai.models()[mk]["id"], instructions=(BASE_PLAIN if (plain or want_code) else BASE) + "\n\n" + PERSONA[agent], input=task,
              reasoning={"effort": effort}, max_output_tokens=max_out, store=False, safety_identifier="aj-redaction")
    if web:
        kw["tools"] = [{"type": "web_search"}]
        kw["include"] = ["web_search_call.action.sources"]
    def call(kw):
        try:
            return cl.responses.create(**kw)
        except Exception as e:  # noqa: BLE001 — если API не принимает список источников, работаем по ссылкам из ответа
            if not web or "include" not in str(e).lower():
                raise
            kw.pop("include", None)
            return cl.responses.create(**kw)
    r = call(kw)
    if getattr(r, "status", "") == "incomplete" and "max_output" in str(getattr(r, "incomplete_details", "") or ""):
        _charge(case_id, agent, mk, r)       # обрезанный ответ тоже стоит денег
        kw["max_output_tokens"] = min(64000, max_out * 3)
        kw["reasoning"] = {"effort": {"high": "medium", "medium": "low"}.get(effort, "low")}
        r = call(kw)
    items = _charge(case_id, agent, mk, r)
    urls = {}
    for it in items:
        if it.get("type") == "web_search_call":
            for s in ((it.get("action") or {}).get("sources") or []):
                if s.get("url"):
                    urls[_clean_url(s["url"])] = s.get("title") or s["url"]
        if it.get("type") == "message":
            for part in it.get("content") or []:
                for ann in part.get("annotations") or []:
                    if ann.get("type") == "url_citation" and ann.get("url"):
                        urls[_clean_url(ann["url"])] = ann.get("title") or ann["url"]
    urls.pop("", None)
    text = getattr(r, "output_text", None) or "".join(
        p.get("text", "") for it in items if it.get("type") == "message" for p in (it.get("content") or []))
    if plain:
        return {"_text": text, "_cut": getattr(r, "status", "") == "incomplete"}, urls
    out = parse_json(text)
    if out is None and not want_code:
        raise ValueError("Агент вернул ответ не в формате JSON" + (" (ответ обрезан по длине)" if getattr(r, "status", "") == "incomplete" else ""))
    if want_code:
        out = out or {}
        out["_code"] = fence(text) or str(out.get("code") or "")
        out["_md"] = fence(text, ("markdown", "md")) or str(out.get("body_md") or "")
        out["_raw"] = text[-3000:]
    return out, urls


def _charge(case_id, agent, mk, r):
    from . import ai
    items = [o.model_dump() if hasattr(o, "model_dump") else o for o in (r.output or [])]
    usage = r.usage.model_dump() if getattr(r, "usage", None) is not None and hasattr(r.usage, "model_dump") else (getattr(r, "usage", None) or {})
    cost = ai._cost(mk, usage, items)[0]
    db.run("INSERT INTO aj_usage(ts,case_id,agent,model,cost) VALUES(?,?,?,?,?)", (time.time(), case_id, agent, ai.models()[mk]["id"], cost))
    if case_id:
        db.run("UPDATE aj_cases SET spent=spent+? WHERE id=?", (cost, case_id))
    return items


# ---------- память редакции ----------

def norm_topic(t):
    t = re.sub(r"[«»\"'().,:;!?]", " ", (t or "").lower()).replace("ё", "е")
    return " ".join(w[:7] for w in t.split() if w)


def log(case_id, agent, kind, text, data=None, cost=0.0):
    data = dict(data or {})
    if case_id and "ph" not in data:
        row = db.one("SELECT phase FROM aj_cases WHERE id=?", (case_id,))
        if row:
            data["ph"] = row["phase"]
    db.run("INSERT INTO aj_log(case_id,agent,kind,text,data,cost,created_at) VALUES(?,?,?,?,?,?,?)",
           (case_id, agent, kind, (text or "").strip()[:6000] or "…", json.dumps(data, ensure_ascii=False), cost, time.time()))
    if case_id:
        db.run("UPDATE aj_cases SET updated_at=? WHERE id=?", (time.time(), case_id))


def find_note(topic):
    n = norm_topic(topic)
    return db.one("SELECT * FROM aj_notes WHERE norm=?", (n,)) if n else None


def note_text(n, max_facts=25):
    facts = json.loads(n["facts"])[:max_facts]
    forms = json.loads(n["formulas"])
    s = f"### Заметка «{n['topic']}»\n{n['summary']}\n"
    if facts:
        s += "Факты:\n" + "\n".join(f"- {f['text']}" + (f" [{f.get('value')} {f.get('unit') or ''}]".rstrip() if f.get("value") not in (None, "") else "")
                                    + f" — {f['source_url']}" for f in facts) + "\n"
    if forms:
        s += "Формулы:\n" + "\n".join(f"- {f.get('name', '')}: {f.get('expr', '')} — {f.get('meaning', '')}" for f in forms) + "\n"
    return s


def case_notes(plan, limit_chars=40000):
    out, total = [], 0
    for c in plan.get("concepts", []):
        if c.get("note_id"):
            n = db.one("SELECT * FROM aj_notes WHERE id=?", (c["note_id"],))
            if n:
                t = note_text(n)
                if total + len(t) > limit_chars:
                    break
                out.append(t)
                total += len(t)
    return "\n".join(out) or "(заметок пока нет)"


def case_tools_text(case_id):
    rows = db.q("SELECT * FROM aj_tools WHERE case_id=? ORDER BY id", (case_id,))
    return "\n".join(f"### [M{t['id']}] Модель «{t['name']}»\nЗачем: {t['purpose']}\nКак работает: {t['how']}\nПараметры: {t['params']}\n"
                     f"Результат: {(t['result'] or '')[:3000]}" for t in rows) or "(моделей нет)"


def case_evidence_text(case_id):
    rows = db.q("SELECT * FROM aj_evidence WHERE case_id=? ORDER BY id", (case_id,))
    return "\n".join(f"- [E{e['id']}] ({e['kind']}, {e['reliability']}) {e['claim']} — {e['source_name'] or ''} {e['source_date'] or ''} {e['source_url']}"
                     for e in rows) or "(улик нет)"


# ---------- картотека (граф знаний и рассуждений) ----------

def graph_sync(case_id, plan):
    """Слой рассуждений дела и привязка объекта расследования. Без вызовов ИИ."""
    if not plan.get("target_node") and plan.get("target"):
        # «НОВАТЭК — сбыт, рынки и логистика» → «НОВАТЭК»: имя дела часто длиннее имени сущности
        hit = ajgraph.find(plan["target"]) or ajgraph.find(re.split(r"\s+[—–-]\s+|:|\(", plan["target"])[0])
        if hit:
            plan["target_node"] = hit["id"]
            db.run("UPDATE aj_cases SET plan=? WHERE id=?", (json.dumps(plan, ensure_ascii=False), case_id))
    if plan.get("target_node"):
        ajgraph._touch(plan["target_node"], case_id)
    for cpt in plan.get("concepts", []):          # знание из заметок дела (в том числе взятых из книжки) — тоже знание дела
        if cpt.get("note_id"):
            nid = int(cpt["note_id"])
            for r in db.q("SELECT src, dst FROM aj_edges WHERE prov LIKE ? OR prov LIKE ?", (f'%"note": {nid},%', f'%"note": {nid}}}%')):
                ajgraph._touch(r["src"], case_id)
                ajgraph._touch(r["dst"], case_id)
    ajgraph.sync_case(case_id, plan)


def graph_extract(case_id, what, text, urls, base_prov=None, by_url=None, quiet=False):
    """Ева раскладывает новый материал в картотеку. Сбой картотеки дело не останавливает."""
    verified = {}
    for u in urls:
        cu = _clean_url(u)
        if cu:
            verified[cu] = u
    if not (text or "").strip() or not verified:
        return None
    try:
        out, _ = llm(case_id, "eva", ajgraph.extract_task(what, text, verified.values(), ajgraph.known_names(case_id)), web=False, effort="low", max_out=12000)
    except Stop:
        raise
    except Exception as e:  # noqa: BLE001
        if case_id and not quiet:
            log(case_id, "system", "graph", f"Картотека не разобрала {what}: {str(e)[:200]}")
        return None
    st = ajgraph.ingest(case_id, out, verified, base_prov, by_url=by_url)
    if case_id and not quiet:
        log(case_id, "eva", "graph", ajgraph.stat_line(st), {"graph": st})
    return st


def graph_note(case_id, n, quiet=False):
    facts = json.loads(n["facts"] or "[]")
    st = graph_extract(case_id, f"заметку «{n['topic']}»", note_text(n, max_facts=40), [f["source_url"] for f in facts if f.get("source_url")],
                       {"note": n["id"]}, quiet=quiet)
    db.run("UPDATE aj_notes SET graph_at=? WHERE id=?", (time.time(), n["id"]))
    return st


def graph_evidence(case_id, ids=None, quiet=False):
    q = "SELECT * FROM aj_evidence WHERE case_id=? AND graph_at IS NULL"
    rows = db.q(q + (f" AND id IN ({','.join('?' * len(ids))})" if ids else "") + " ORDER BY id LIMIT 30", (case_id, *(ids or [])))
    if not rows:
        return None
    text = "\n".join(f"- [E{e['id']}] {e['claim']} — {e['source_name'] or ''} {e['source_date'] or ''} {e['source_url']}" for e in rows)
    by_url = {_clean_url(e["source_url"]): {"ev": e["id"]} for e in rows}
    st = graph_extract(case_id, "улики с поля", text, [e["source_url"] for e in rows], by_url=by_url, quiet=quiet)
    db.run(f"UPDATE aj_evidence SET graph_at=? WHERE id IN ({','.join('?' * len(rows))})", (time.time(), *[e["id"] for e in rows]))
    return st


def graph_gaps(c, plan):
    """Компетентностные вопросы онтологии, на которые картотека не отвечает, — в задания для поля."""
    tgt = ajgraph.target_id(plan)
    if not tgt or plan.get("gaps_done"):
        return
    plan["gaps_done"] = True
    have = {norm_topic(f["query"]) for f in plan.get("field", [])}
    added = []
    for g in [x for x in ajgraph.cq_report(tgt) if not x["ok"]][:2]:
        q = f"{plan.get('target')} {g['query']}"[:200]
        if norm_topic(q) not in have:
            plan.setdefault("field", []).append({"query": q, "why": "Пробел картотеки: " + g["q"], "status": "todo", "gap": True})
            added.append(g["q"])
    if added:
        log(c["id"], "eva", "gate", "Картотека не отвечает на вопросы: " + "; ".join(added) + " Добавляю их в поле.", {"gaps": added})


def graph_backfill():
    """Когда заказов нет: разложить в картотеку заметки и улики, сделанные до её появления."""
    if not db.get_setting("aj_graph_backfill", True) or db.get_setting("aj_paused", False):
        return False
    n = db.one("SELECT * FROM aj_notes WHERE graph_at IS NULL ORDER BY id LIMIT 1")
    if n:
        engine_state("working", f"Картотека: разбираю заметку «{n['topic']}»")
        graph_note(n["case_id"], n, quiet=True)
        return True
    row = db.one("SELECT case_id FROM aj_evidence WHERE graph_at IS NULL ORDER BY id LIMIT 1")
    if row:
        engine_state("working", "Картотека: разбираю улики прошлых дел")
        graph_evidence(row["case_id"], quiet=True)
        c = db.one("SELECT plan FROM aj_cases WHERE id=?", (row["case_id"],))
        if c:
            graph_sync(row["case_id"], json.loads(c["plan"] or "{}"))
        return True
    return False


# ---------- этапы ----------

def save_plan(c, plan, phase=None):
    db.run("UPDATE aj_cases SET plan=?, phase=COALESCE(?,phase), updated_at=? WHERE id=?",
           (json.dumps(plan, ensure_ascii=False), phase, time.time(), c["id"]))
    if phase:
        c["phase"] = phase


def kind_line(c):
    return ("Заказ — взгляд извне: заказчик хочет понять, как его компания выглядит для внимательного стороннего аналитика: "
            "что о ней можно узнать и посчитать по открытым данным, где официальные заявления расходятся с расчётом, что утекло.") \
        if c["kind"] == "outside" else "Заказ — расследование."


def step_brief(c, plan):
    known = [r["topic"] for r in db.q("SELECT topic FROM aj_notes ORDER BY updated_at DESC LIMIT 200")]
    task = f"""{kind_line(c)}
Текст заказа: «{c['order_text']}»

Твоя работа — поставить расследование, а не провести его.
1. Одним-двумя поисками выясни, что это за объект В САМОМ ОБЩЕМ ВИДЕ — по энциклопедиям, официальной странице «о компании» или справочникам. Новости, слухи и аналитику сейчас не читай.
2. Составь план изучения с нуля. Редакция ничего не знает, поэтому сначала основы: физика и технология того, чем занимается объект; экономика отрасли; устройство рынка; регулирование; география и инфраструктура.
Уже изученные темы записной книжки (их можно переиспользовать, называя точно так же): {', '.join(known) or 'пока нет'}.

Верни JSON:
{{"say": "реплика Евы",
 "target": "краткое имя объекта расследования",
 "target_type": "класс объекта по онтологии: company|asset|facility|vessel|route|region|commodity|market|technology|regulation|event",
 "aliases": ["другие написания имени объекта"],
 "object": "2–4 предложения: что это за объект, только по найденным источникам",
 "question": "главный вопрос расследования",
 "concepts": [{{"name": "понятие", "why": "зачем оно нужно для расчёта"}}],  // 4–{MAX_CONCEPTS - 2}, от общего к частному
 "models": [{{"name": "модель", "question": "что она считает и какой вывод проверяет"}}],  // 1–{MAX_MODELS}
 "field": [{{"query": "что искать на этапе поля", "why": "зачем"}}],  // 3–{MAX_FIELD}: отчётность, новости, опубликованные утечки, оценки аналитиков, данные об объектах
 "hypotheses": ["что хотим проверить физикой и арифметикой"],
 "forecasts": ["3–6 конкретных вопросов для прогноза со стороны: где будут перевалки и будут ли вообще, сколько судов понадобится, какие объёмы и когда"]}}"""
    out, urls = llm(c["id"], "eva", task, web=True, effort="medium")
    plan.update(target=str(out.get("target") or c["title"])[:120], object=str(out.get("object") or "")[:1500],
                object_sources=list(urls)[:8], question=str(out.get("question") or c["order_text"])[:600],
                hypotheses=[str(x)[:300] for x in (out.get("hypotheses") or [])][:8],
                forecast_q=[str(x)[:300] for x in (out.get("forecasts") or []) if x][:6],
                concepts=[{"name": str(x.get("name"))[:120], "why": str(x.get("why") or "")[:300], "status": "todo"}
                          for x in (out.get("concepts") or []) if isinstance(x, dict) and x.get("name")][:MAX_CONCEPTS - 2],
                models=[{"name": str(x.get("name"))[:120], "question": str(x.get("question") or "")[:400], "status": "todo"}
                        for x in (out.get("models") or []) if isinstance(x, dict) and x.get("name")][:MAX_MODELS],
                field=[{"query": str(x.get("query"))[:200], "why": str(x.get("why") or "")[:300], "status": "todo"}
                       for x in (out.get("field") or []) if isinstance(x, dict) and x.get("query")][:MAX_FIELD])
    if not plan["concepts"] or not plan["models"]:
        raise ValueError("Ева не составила план: нет понятий или моделей")
    db.run("UPDATE aj_cases SET title=? WHERE id=?", (plan["target"][:140], c["id"]))
    tt = out.get("target_type") if out.get("target_type") in ajgraph.ENT else "company"
    plan["target_node"] = ajgraph.upsert(tt, plan["target"], c["id"], summary=plan["object"][:800],
                                         aliases=[str(a) for a in (out.get("aliases") or []) if a][:6])
    log(c["id"], "eva", "say", out.get("say") or "План готов.")
    log(c["id"], "eva", "plan", "Сначала учимся: " + "; ".join(x["name"] for x in plan["concepts"])
        + ". Потом считаем: " + "; ".join(x["name"] for x in plan["models"]) + ". Новости — только после моделей.",
        {"object": plan["object"], "sources": plan["object_sources"]})
    save_plan(c, plan, "study")
    graph_extract(c["id"], "описание объекта", plan["object"], plan["object_sources"])


def step_study(c, plan):
    todo = next((x for x in plan["concepts"] if x["status"] == "todo"), None)
    if not todo:
        log(c["id"], "eva", "gate", "Основы изучены. Теперь — свои модели. В новости пока не идём.")
        return save_plan(c, plan, "model")
    old = find_note(todo["name"])
    if old:
        todo.update(status="done", note_id=old["id"], reused=True)
        log(c["id"], "eva", "say", f"«{todo['name']}» мы уже изучали — берём заметку из записной книжки.")
        return save_plan(c, plan)
    fix = todo.get("fix")
    task = f"""Расследование: {plan.get('target')}. Главный вопрос: {plan.get('question')}
Изучи с нуля понятие «{todo['name']}». Зачем: {todo['why']}
Источники: энциклопедии, учебники, стандарты, регуляторы, отраслевые справочники, научные и технические публикации.
ЗАПРЕЩЕНО на этом этапе: новости, слухи, аналитика и любые материалы именно о «{plan.get('target')}» — их время ещё не пришло.
Найди: определение и устройство; ключевые числа с единицами и диапазонами; формулы и зависимости, которые пригодятся для расчёта.
{('Ева вернула заметку на доработку: ' + fix) if fix else ''}
Каждый факт — с прямой ссылкой на найденный источник (source_url), иначе факт не засчитывается.

JSON:
{{"say": "реплика Детектива",
 "topic": "{todo['name']}",
 "summary": "3–6 абзацев своими словами: что это и как устроено",
 "facts": [{{"text": "факт", "value": "число или пусто", "unit": "единицы", "source_url": "https://..."}}],
 "formulas": [{{"name": "что считает", "expr": "формула", "meaning": "смысл переменных"}}],
 "new_concepts": [{{"name": "понятие, без которого не понять это", "why": "зачем"}}],
 "gaps": ["чего найти не удалось"]}}"""
    out, urls = llm(c["id"], "detective", task, web=True, effort="medium")
    facts, dropped = [], []
    for f in out.get("facts") or []:
        if not isinstance(f, dict) or not f.get("text"):
            continue
        u = _clean_url(f.get("source_url"))
        (facts if u and u in urls else dropped).append({"text": str(f["text"])[:500], "value": str(f.get("value") or "")[:40],
                                                         "unit": str(f.get("unit") or "")[:30], "source_url": f.get("source_url") if u else ""})
    forms = [{"name": str(x.get("name") or "")[:120], "expr": str(x.get("expr") or "")[:300], "meaning": str(x.get("meaning") or "")[:400]}
             for x in (out.get("formulas") or []) if isinstance(x, dict) and x.get("expr")][:12]
    summary = str(out.get("summary") or "")[:6000]
    log(c["id"], "detective", "say", out.get("say") or f"Читаю про «{todo['name']}».")
    # Ева: это основы, а не новости? достаточно ли для расчёта?
    review_task = f"""Детектив изучил понятие «{todo['name']}» для расследования о {plan.get('target')}.
Конспект: {summary[:3000]}
Подтверждённых ссылками фактов: {len(facts)}, отброшено без ссылки: {len(dropped)}. Источники: {', '.join(sorted({urlsplit(f['source_url']).netloc for f in facts}))}
Проверь: это основы (а не новости и слухи о {plan.get('target')})? Хватит ли этого, чтобы потом считать?
JSON: {{"say": "реплика Евы", "ok": true, "fix": "что доработать, если ok=false"}}"""
    rv, _ = llm(c["id"], "eva", review_task, web=False, effort="low", max_out=4000)
    if not rv.get("ok") and not todo.get("fix") and (len(facts) < 3 or rv.get("fix")):
        todo["fix"] = str(rv.get("fix") or "Нужны факты с прямыми ссылками на первоисточники.")[:500]
        log(c["id"], "eva", "gate", rv.get("say") or "Переделай.", {"fix": todo["fix"]})
        return save_plan(c, plan)
    now = time.time()
    nid = db.run("INSERT INTO aj_notes(topic,norm,summary,facts,formulas,sources,case_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                 (todo["name"], norm_topic(todo["name"]), summary, json.dumps(facts, ensure_ascii=False), json.dumps(forms, ensure_ascii=False),
                  json.dumps(sorted({f["source_url"] for f in facts}), ensure_ascii=False), c["id"], now, now))
    todo.update(status="done", note_id=nid)
    log(c["id"], "detective", "note", f"Заметка «{todo['name']}»: {len(facts)} фактов со ссылками, {len(forms)} формул"
        + (f"; {len(dropped)} без подтверждённой ссылки отброшено" if dropped else "") + ".",
        {"note_id": nid, "dropped": dropped[:10], "gaps": out.get("gaps") or []})
    if rv.get("say"):
        log(c["id"], "eva", "say", rv["say"])
    names = {norm_topic(x["name"]) for x in plan["concepts"]}
    for nc in out.get("new_concepts") or []:
        if isinstance(nc, dict) and nc.get("name") and len(plan["concepts"]) < MAX_CONCEPTS and norm_topic(nc["name"]) not in names:
            plan["concepts"].append({"name": str(nc["name"])[:120], "why": str(nc.get("why") or "")[:300], "status": "todo", "added": True})
            names.add(norm_topic(nc["name"]))
            log(c["id"], "detective", "say", f"Без «{nc['name']}» дальше не понять — добавляю в план учёбы.")
    save_plan(c, plan)
    graph_note(c["id"], db.one("SELECT * FROM aj_notes WHERE id=?", (nid,)))


def run_code(code):
    from . import ai
    res, files = None, []
    for ev in ai.run_python({"id": 0, "_cab": "sea"}, code, [], timeout=110):
        if ev.get("t") == "result":
            res, files = ev["res"], ev.get("files", [])
    return res or {"ok": False, "stderr": "Вычислитель не ответил", "stdout": ""}, files


def step_model(c, plan):
    todo = next((x for x in plan["models"] if x["status"] == "todo"), None)
    if not todo:
        if not db.one("SELECT 1 FROM aj_tools WHERE case_id=? AND ok=1", (c["id"],)):
            raise ValueError("Ни одна модель не посчиталась — в поле идти не с чем")
        log(c["id"], "eva", "gate", "Модели посчитаны. Теперь можно читать новости, отчёты и утечки — и сверять их с вашими цифрами.")
        graph_gaps(c, plan)
        return save_plan(c, plan, "field")
    err = todo.get("error")
    task = f"""Расследование: {plan.get('target')}. Главный вопрос: {plan.get('question')}
Построй расчётную модель «{todo['name']}»: {todo['question']}
Опирайся ТОЛЬКО на свои заметки ниже. Каждое число в параметрах — из заметки (укажи, из какой) или явное допущение с обоснованием. Новостей ещё не читали.
{('Прошлый запуск упал с ошибкой — исправь: ' + err[:1500]) if err else ''}

ЗАМЕТКИ РЕДАКЦИИ:
{case_notes(plan)}

КАРТОТЕКА (граф: кто с кем и как связан, какие числа уже известны):
{ajgraph.context_text(c['id'], plan, 5000) or '(пока пусто)'}

Ответ — ДВА блока подряд.
Первый — ```json с описанием модели (без кода):
{{"say": "реплика Детектива",
 "name": "{todo['name']}",
 "purpose": "что считает и какой вывод проверяет",
 "how": "как работает модель — простыми словами для читателей журнала, 1–3 абзаца",
 "params": [{{"name": "параметр", "value": "значение", "unit": "единицы", "basis": "заметка «…»: факт / или допущение: почему"}}],
 "maps": [{{"entity": "сущность картотеки, к которой относится результат", "entity_type": "класс", "metric": "что посчитано", "unit": "единицы", "result_key": "ключ в result, можно через точку"}}]}}
Второй — ```python с кодом модели: Python 3 без сети и без чтения файлов. В начале словарь params, затем расчёт, в конце print(json.dumps(result, ensure_ascii=False)) — result с ключевыми числами и единицами. Обязательно построй 1–2 графика matplotlib, которые показывают главный вывод модели читателю журнала (подписи осей с единицами, по-русски, белый фон), и сохрани в out/имя.png. Код короткий и ясный, до 150 строк."""
    out, _ = llm(c["id"], "detective", task, web=False, effort="medium", max_out=24000, want_code=True)
    code = out.get("_code") or ""
    if not code.strip():
        raise ValueError("Детектив не прислал код модели")
    if "import json" not in code:
        code = "import json\n" + code
    res, files = run_code(code)
    ok = bool(res.get("ok")) and bool((res.get("stdout") or "").strip())
    result = (res.get("stdout") or "")[-6000:] if ok else (res.get("stderr") or res.get("stdout") or "ошибка")[-3000:]
    tid = db.run("INSERT INTO aj_tools(case_id,name,purpose,how,params,code,result,ok,files,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                 (c["id"], str(out.get("name") or todo["name"])[:160], str(out.get("purpose") or "")[:1000], str(out.get("how") or "")[:5000],
                  json.dumps(out.get("params") or [], ensure_ascii=False)[:8000], code[:60000], result, int(ok),
                  json.dumps([f["name"] for f in files]), time.time()))
    log(c["id"], "detective", "say", out.get("say") or f"Собираю модель «{todo['name']}».")
    if ok:
        todo.update(status="done", tool_id=tid)
        log(c["id"], "detective", "tool", f"Модель «{todo['name']}» посчитана.", {"tool_id": tid, "result": result[:1500]})
        graph_calc(c, plan, tid, out.get("maps"), res.get("stdout"))
    elif not err:
        todo["error"] = result
        log(c["id"], "detective", "error", f"Модель «{todo['name']}» упала, разбираюсь.", {"tool_id": tid, "stderr": result[:1500]})
    else:
        todo.update(status="failed", tool_id=tid)
        log(c["id"], "eva", "gate", f"Модель «{todo['name']}» не далась со второго раза — отмечаю как неудачу и иду дальше.", {"tool_id": tid})
    save_plan(c, plan)


def graph_calc(c, plan, tid, maps, stdout):
    """Числа модели — в картотеку как «расчёт». Значение берётся из вывода программы, а не из слов агента."""
    data = ajgraph.last_json(stdout)
    if not isinstance(data, dict) or not isinstance(maps, list):
        return
    graph_sync(c["id"], plan)
    n = 0
    for m in maps[:12]:
        if not isinstance(m, dict) or not m.get("metric"):
            continue
        v = ajgraph.deep_get(data, m.get("result_key"))
        ent = ajgraph.find(m.get("entity") or "") or None
        eid = ent["id"] if ent else (ajgraph.upsert(m.get("entity_type"), m.get("entity"), c["id"]) if m.get("entity_type") in ajgraph.ENT and m.get("entity") else ajgraph.target_id(plan))
        if eid and ajgraph.metric(eid, m["metric"], v, m.get("unit"), {"l": "расчёт", "tool": tid, "c": c["id"]}, c["id"]):
            n += 1
    if n:
        log(c["id"], "eva", "graph", f"Картотека: {n} расчётных чисел модели записаны рядом с заявленными — расхождения всплывут на сверке.", {"graph": {"metrics": n}})


def step_field(c, plan):
    todo = next((x for x in plan["field"] if x["status"] == "todo"), None)
    if not todo:
        log(c["id"], "eva", "gate", "Поле отработано. Детектив, сверяй.")
        return save_plan(c, plan, "check")
    task = f"""{kind_line(c)} Объект: {plan.get('target')}. Главный вопрос: {plan.get('question')}
Модели редакции уже посчитаны:
{case_tools_text(c['id'])[:6000]}

Теперь твой выход: поле. Направление: «{todo['query']}» — {todo['why']}
Ищи отчётность, официальные заявления, новости профильных СМИ, опубликованные утечки, оценки аналитиков, данные об объектах.
Для каждой улики — что именно утверждается (с числом, если есть), кто, когда и прямая ссылка. Люди — только в публичной роли.

JSON:
{{"say": "реплика Журналиста",
 "evidence": [{{"claim": "утверждение", "source_url": "https://...", "source_name": "издание или организация",
   "date": "дата публикации", "kind": "official|report|media|leak|estimate", "reliability": "high|medium|low"}}]}}"""
    out, urls = llm(c["id"], "journalist", task, web=True, effort="medium")
    n = dropped = 0
    new_ids = []
    for e in out.get("evidence") or []:
        if not isinstance(e, dict) or not e.get("claim"):
            continue
        u = _clean_url(e.get("source_url"))
        if not u or u not in urls:
            dropped += 1
            continue
        new_ids.append(db.run("INSERT INTO aj_evidence(case_id,claim,source_url,source_name,source_date,kind,reliability,created_at) VALUES(?,?,?,?,?,?,?,?)",
                              (c["id"], str(e["claim"])[:1000], e["source_url"], str(e.get("source_name") or "")[:120], str(e.get("date") or "")[:40],
                               str(e.get("kind") or "media")[:16], str(e.get("reliability") or "medium")[:10], time.time())))
        n += 1
    todo["status"] = "done"
    log(c["id"], "journalist", "say", out.get("say") or f"Иду в поле: {todo['query']}.")
    log(c["id"], "journalist", "evidence", f"«{todo['query']}»: {n} улик со ссылками" + (f", {dropped} без подтверждённой ссылки отброшено" if dropped else "") + ".")
    save_plan(c, plan)
    if new_ids:
        graph_evidence(c["id"], new_ids)


def step_check(c, plan):
    task = f"""{kind_line(c)} Объект: {plan.get('target')}. Главный вопрос: {plan.get('question')}
Гипотезы:
{chr(10).join(f'H{i}. {h}' for i, h in enumerate(plan.get('hypotheses') or [], 1)) or '(нет)'}

МОДЕЛИ РЕДАКЦИИ:
{case_tools_text(c['id'])[:12000]}

УЛИКИ С ПОЛЯ:
{case_evidence_text(c['id'])[:14000]}

КАРТОТЕКА (граф знаний вокруг объекта; расхождения чисел — обязательно разберите):
{ajgraph.context_text(c['id'], plan, 7000) or '(пусто)'}

Сверь улики с моделями: что сходится с физикой и арифметикой, что расходится и насколько, что проверить нельзя. Ищи то, чего не видно из пересказов.
Думай графом: каждая находка опирается на конкретные модели [M…] и улики [E…] и может опровергать другие улики. Ссылайся только на номера из списков выше.
JSON:
{{"say": "реплика Детектива",
 "checks": [{{"claim": "что заявлено", "evidence": "E…", "model": "M…", "model_says": "что даёт расчёт", "verdict": "сходится|расходится|нельзя проверить", "comment": "почему"}}],
 "hypotheses": [{{"id": "H1", "verdict": "подтверждена|опровергнута|не ясно", "by": ["M…", "E…"]}}],
 "findings": [{{"text": "находка «А ты знал?»", "label": "факт|расчёт|версия", "basis": "на чём держится", "by": ["M…", "E…"], "refutes": ["E…"], "about": ["сущность из картотеки"]}}]}}"""
    out, _ = llm(c["id"], "detective", task, web=False, effort="medium", max_out=24000)
    plan["checks"] = [x for x in (out.get("checks") or []) if isinstance(x, dict)][:30]
    plan["findings"] = [x for x in (out.get("findings") or []) if isinstance(x, dict)][:20]
    plan["hyp_verdicts"] = {str(x.get("id")).upper(): {"verdict": str(x.get("verdict") or "")[:40], "by": [str(b) for b in (x.get("by") or [])][:8]}
                            for x in (out.get("hypotheses") or []) if isinstance(x, dict) and x.get("id")}
    log(c["id"], "detective", "say", out.get("say") or "Сверил.")
    log(c["id"], "detective", "check", f"Сверка: {sum(1 for x in plan['checks'] if x.get('verdict') == 'сходится')} сходится, "
        f"{sum(1 for x in plan['checks'] if x.get('verdict') == 'расходится')} расходится, {len(plan['findings'])} находок.",
        {"checks": plan["checks"], "findings": plan["findings"]})
    save_plan(c, plan, "forecast")


def _num(x):
    try:
        return float(str(x).replace(",", ".").replace(" ", "").replace("\u00a0", ""))
    except (TypeError, ValueError):
        return None


def case_forecasts_text(case_id):
    rows = db.q("SELECT * FROM aj_forecasts WHERE case_id=? ORDER BY id", (case_id,))
    return "\n".join(f"- {f['question']} → {f['answer']}" + (f" (диапазон {f['low']:g}–{f['high']:g} {f['unit'] or ''})" if f['low'] is not None and f['high'] is not None else "")
                     + (f", вероятность {f['probability'] * 100:.0f}%" if f['probability'] is not None else "") + f", срок: {f['horizon'] or '—'}. Основание: {f['basis']}"
                     for f in rows) or "(прогнозов нет)"


def step_forecast(c, plan):
    """Главная работа Журналиста: точные прогнозы со стороны. Сначала Детектив считает прогнозную модель с неопределённостью."""
    qs = plan.get("forecast_q") or ["Будут ли перевалки и где именно", "Сколько судов понадобится", "Какие объёмы и в какие сроки"]
    base = f"""{kind_line(c)} Объект: {plan.get('target')}. Главный вопрос: {plan.get('question')}
Мы смотрим СО СТОРОНЫ: ничего не знаем о компании изнутри, только заметки, наши модели и открытые улики.

ЗАМЕТКИ РЕДАКЦИИ:
{case_notes(plan, 16000)}
МОДЕЛИ:
{case_tools_text(c['id'])[:8000]}
УЛИКИ:
{case_evidence_text(c['id'])[:8000]}
СВЕРКА:
{json.dumps({'checks': plan.get('checks', []), 'findings': plan.get('findings', [])}, ensure_ascii=False)[:6000]}
КАРТОТЕКА:
{ajgraph.context_text(c['id'], plan, 5000) or '(пусто)'}

ВОПРОСЫ ДЛЯ ПРОГНОЗА:
""" + "\n".join(f"{i + 1}. {q}" for i, q in enumerate(qs))
    if not plan.get("fc_model_done"):
        task = base + """

Построй прогнозную модель: по каждому вопросу посчитай ответ с неопределённостью методом Монте-Карло (не меньше 5000 прогонов). Входные параметры — диапазоны из заметок и улик (явно), допущения — с пометкой. Для количественных вопросов — медиана, P10, P90; для «да/нет» и «где» — вероятности вариантов.
Ответ — ДВА блока. Первый ```json: {"say": "реплика Детектива", "name": "Прогнозная модель", "purpose": "что прогнозирует", "how": "как работает простыми словами", "params": [{"name": "", "value": "", "unit": "", "basis": ""}]}
Второй ```python: код без сети и чтения файлов; в конце print(json.dumps(result, ensure_ascii=False)), где result — словарь по вопросам с числами. Построй 1–2 графика matplotlib для читателей (распределения или диапазоны прогнозов, подписи по-русски с единицами) и сохрани в out/имя.png."""
        out, _ = llm(c["id"], "detective", task, web=False, effort="medium", max_out=24000, want_code=True)
        code = out.get("_code") or ""
        res, files = run_code(("import json\n" if "import json" not in code else "") + code) if code.strip() else ({"ok": False, "stderr": "нет кода"}, [])
        ok = bool(res.get("ok")) and bool((res.get("stdout") or "").strip())
        result = (res.get("stdout") or "")[-6000:] if ok else (res.get("stderr") or res.get("stdout") or "ошибка")[-3000:]
        tid = db.run("INSERT INTO aj_tools(case_id,name,purpose,how,params,code,result,ok,files,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (c["id"], str(out.get("name") or "Прогнозная модель")[:160], str(out.get("purpose") or "")[:1000], str(out.get("how") or "")[:5000],
                      json.dumps(out.get("params") or [], ensure_ascii=False)[:8000], code[:60000], result, int(ok),
                      json.dumps([f["name"] for f in files]), time.time()))
        log(c["id"], "detective", "say", out.get("say") or "Считаю прогнозную модель.")
        log(c["id"], "detective", "tool" if ok else "error", "Прогнозная модель посчитана." if ok else "Прогнозная модель не посчиталась — Журналист прогнозирует по основным моделям.",
            {"tool_id": tid, "result" if ok else "stderr": result[:1500]})
        plan["fc_model_done"] = True
        return save_plan(c, plan)
    fc_model = db.one("SELECT result FROM aj_tools WHERE case_id=? AND name LIKE '%рогноз%' AND ok=1 ORDER BY id DESC LIMIT 1", (c["id"],))
    task = base + f"""

РАСЧЁТ ПРОГНОЗНОЙ МОДЕЛИ ДЕТЕКТИВА:
{(fc_model or {}).get('result') or '(не посчиталась — опирайся на основные модели)'}

Твоя работа — точные прогнозы. По каждому вопросу: конкретный ответ (число, место, да/нет), диапазон P10–P90 для чисел, вероятность, срок, на чём держится (модель/улика), и сигналы, по которым будет видно, сбывается прогноз или нет. Никаких «возможно» без числа. Если честно предсказать нельзя — так и скажи и назови, каких данных не хватает.
JSON:
{{"say": "реплика Журналиста",
 "forecasts": [{{"question": "вопрос", "answer": "точный ответ одной фразой", "value": число или null, "unit": "единицы",
   "low": число или null, "high": число или null, "probability": 0.0–1.0, "horizon": "к какому сроку", "basis": "на чём держится",
   "signals": "что увидим, если прогноз верен / неверен", "by": ["M…", "E…"], "about": "сущность картотеки, о которой прогноз"}}]}}"""
    out, _ = llm(c["id"], "journalist", task, web=False, effort="medium", max_out=16000)
    n = 0
    for f in out.get("forecasts") or []:
        if not isinstance(f, dict) or not f.get("question") or not f.get("answer"):
            continue
        p = _num(f.get("probability"))
        if p is not None and p > 1:
            p = p / 100
        links = {"by": [str(b) for b in (f.get("by") or [])][:8] if isinstance(f.get("by"), list) else [], "about": str(f.get("about") or "")[:120]}
        db.run("INSERT INTO aj_forecasts(case_id,question,answer,value,unit,low,high,probability,horizon,basis,signals,links,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (c["id"], str(f["question"])[:300], str(f["answer"])[:600], _num(f.get("value")), str(f.get("unit") or "")[:30],
                _num(f.get("low")), _num(f.get("high")), None if p is None else min(1, max(0, p)), str(f.get("horizon") or "")[:80],
                str(f.get("basis") or "")[:800], str(f.get("signals") or "")[:800], json.dumps(links, ensure_ascii=False), time.time()))
        n += 1
    if not n:
        raise ValueError("Журналист не дал ни одного прогноза")
    log(c["id"], "journalist", "say", out.get("say") or "Ставлю на кон.")
    log(c["id"], "journalist", "forecast", f"Прогнозов: {n}. Проверим, когда наступит срок.")
    save_plan(c, plan, "write")


def split_article(text, fallback_title):
    """Выпуск — обычный Markdown: первая строка «# Заголовок», затем лид «> …», затем текст."""
    t = (text or "").strip()
    m = re.match(r"^```(?:markdown|md)?[ \t]*\n(.*?)(?:\n```\s*)?$", t, re.S)
    if m:
        t = m.group(1).strip()
    title, lead, lines = fallback_title, "", t.splitlines()
    if lines and lines[0].startswith("# "):
        title = lines[0][2:].strip()
        lines = lines[1:]
    while lines and not lines[0].strip():
        lines = lines[1:]
    if lines and lines[0].startswith(">"):
        q = []
        while lines and lines[0].startswith(">"):
            q.append(lines[0].lstrip("> ").strip())
            lines = lines[1:]
        lead = " ".join(q)
    return title[:200], lead[:1200], "\n".join(lines).strip()


def known_urls(case_id, plan):
    urls = {_clean_url(e["source_url"]): e["source_url"] for e in db.q("SELECT source_url FROM aj_evidence WHERE case_id=?", (case_id,))}
    for cpt in plan.get("concepts", []):
        if cpt.get("note_id"):
            n = db.one("SELECT sources FROM aj_notes WHERE id=?", (cpt["note_id"],))
            for u in json.loads(n["sources"]) if n else []:
                urls[_clean_url(u)] = u
    for u in plan.get("object_sources", []):
        urls[_clean_url(u)] = u
    urls.pop("", None)
    return urls


def strip_unknown_links(md, urls):
    def repl(m):
        return m.group(0) if _clean_url(m.group(2)) in urls else m.group(1)
    md = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", repl, md)
    return re.sub(r"(?<![(\[])\bhttps?://[^\s)\]]+", lambda m: m.group(0) if _clean_url(m.group(0)) in urls else "[ссылка удалена: её не было в материалах]", md)


def step_write(c, plan):
    fixes = plan.get("fixes")
    focus = ("Это взгляд извне для самого заказчика: как компания выглядит для внимательного стороннего аналитика, что о ней можно "
             "узнать и посчитать по открытым данным, где её заявления расходятся с расчётом, что утекло и чем это опасно.") \
        if c["kind"] == "outside" else "Это расследование для читателей журнала."
    task = f"""Пиши выпуск журнала «А ты знал?». {focus}
Объект: {plan.get('target')}. Главный вопрос: {plan.get('question')}

ЧТО МЫ ВЫУЧИЛИ (кратко): {'; '.join(x['name'] for x in plan.get('concepts', []) if x.get('status') == 'done')}
МОДЕЛИ:
{case_tools_text(c['id'])[:9000]}
УЛИКИ:
{case_evidence_text(c['id'])[:9000]}
СВЕРКА И НАХОДКИ:
{json.dumps({'checks': plan.get('checks', []), 'findings': plan.get('findings', [])}, ensure_ascii=False)[:9000]}
{('Ева вернула текст. Исправь: ' + '; '.join(fixes)) if fixes else ''}

ПРОГНОЗЫ РЕДАКЦИИ (главное в выпуске):
{case_forecasts_text(c['id'])[:6000]}

КАРТОТЕКА (связи и расхождения чисел — для разделов «Что говорит физика» и «Где не сходится»):
{ajgraph.context_text(c['id'], plan, 3500) or '(пусто)'}

Правила текста: каждое утверждение помечено [факт] (со ссылкой), [расчёт] (из нашей модели), [прогноз] (наш прогноз с диапазоном, вероятностью и сроком) или [версия] (гипотеза, так и сказано). Ссылки — только из улик и заметок выше. Люди — только в публичной роли.
Структура: «С чего мы начали», «Что говорит физика и арифметика», «Что пишут и что утекло», «Где не сходится», «Наш прогноз» — главный раздел: таблица вопрос / прогноз / диапазон / вероятность / срок и объяснение каждого, «Как проверить нас» — сигналы, «Как мы считали», «Источники».

Ответ — ТОЛЬКО текст выпуска в Markdown, без JSON и без пояснений. Первая строка — «# А ты знал, что…» (заголовок), затем лид из 2–3 предложений строками, начинающимися с «> », затем текст."""
    out, _ = llm(c["id"], "journalist", task, web=False, effort="medium", max_out=32000, plain=True)
    title, lead, body = split_article(out["_text"], plan.get("target") or c["title"])
    if len(body) < 300:
        raise ValueError("Журналист не прислал текст выпуска" + (" (ответ обрезан по длине)" if out.get("_cut") else ""))
    urls = known_urls(c["id"], plan)
    plan["draft"] = {"title": title, "lead": lead, "body": strip_unknown_links(body, urls)[:60000]}
    log(c["id"], "journalist", "say", "Текст готов. Прогнозы — в центре выпуска.")
    log(c["id"], "journalist", "draft", f"Черновик: «{plan['draft']['title']}».")
    save_plan(c, plan, "review")


def step_review(c, plan):
    d = plan["draft"]
    task = f"""Проверь выпуск перед публикацией.
Заголовок: {d['title']}
Лид: {d['lead']}
Текст:
{d['body'][:30000]}

Чек-лист: (1) каждое утверждение помечено [факт]/[расчёт]/[прогноз]/[версия]; у прогнозов есть диапазон, вероятность и срок; (2) у фактов есть ссылки; (3) версии не выданы за факты; (4) нет частных лиц и личной жизни, люди — только в публичной роли; (5) утечки — только опубликованные; (6) расчёты опираются на модели редакции; (7) нет готовых обвинений в преступлениях без решения суда или официального документа.
JSON: {{"say": "реплика Евы", "ok": true, "fixes": ["что исправить"]}}"""
    out, _ = llm(c["id"], "eva", task, web=False, effort="low", max_out=6000)
    if not out.get("ok") and not plan.get("revised"):
        plan["fixes"] = [str(x)[:300] for x in (out.get("fixes") or [])][:10] or ["Проверь пометки и ссылки"]
        plan["revised"] = True
        log(c["id"], "eva", "gate", out.get("say") or "Вернула текст на правку.", {"fixes": plan["fixes"]})
        return save_plan(c, plan, "write")
    urls = sorted(set(known_urls(c["id"], plan).values()))
    iid = db.run("INSERT INTO aj_issues(case_id,title,lead,body,sources,published_at) VALUES(?,?,?,?,?,?)",
                 (c["id"], d["title"], d["lead"], d["body"], json.dumps(urls, ensure_ascii=False), time.time()))
    plan["issue_id"] = iid
    log(c["id"], "eva", "say", out.get("say") or "Выпускаем.")
    log(c["id"], "system", "issue", f"Выпуск опубликован: «{d['title']}».", {"issue_id": iid})
    db.run("UPDATE aj_cases SET status='done' WHERE id=?", (c["id"],))
    save_plan(c, plan, "done")


STEPS = {"brief": step_brief, "study": step_study, "model": step_model, "field": step_field, "check": step_check,
         "forecast": step_forecast, "write": step_write, "review": step_review}


def next_case():
    return db.one("SELECT * FROM aj_cases WHERE status IN ('active','queued') ORDER BY CASE status WHEN 'active' THEN 0 ELSE 1 END, id LIMIT 1")


def tick():
    """Один шаг редакции. True — сделан шаг, False — работы нет или нельзя работать."""
    c = next_case()
    if not c:
        try:
            if graph_backfill():
                return True
        except Stop:
            pass
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        engine_state("idle", "Ждём заказа")
        return False
    if c["status"] == "queued":
        db.run("UPDATE aj_cases SET status='active' WHERE id=?", (c["id"],))
        log(c["id"], "system", "start", "Редакция взялась за заказ.")
    plan = json.loads(c["plan"] or "{}")
    engine_state("working", f"{c['title']}: {PHASE_NAMES.get(c['phase'], c['phase'])}")
    try:
        STEPS[c["phase"]](c, plan)
        plan = json.loads(db.one("SELECT plan FROM aj_cases WHERE id=?", (c["id"],))["plan"])
        plan["errors"] = 0
        db.run("UPDATE aj_cases SET plan=? WHERE id=?", (json.dumps(plan, ensure_ascii=False), c["id"]))
        try:
            graph_sync(c["id"], plan)
        except Exception:  # noqa: BLE001 — картотека не останавливает дело
            traceback.print_exc()
        return True
    except Stop as e:
        engine_state("stopped", str(e))
        return False
    except Exception as e:  # noqa: BLE001
        plan["errors"] = int(plan.get("errors") or 0) + 1
        db.run("UPDATE aj_cases SET plan=? WHERE id=?", (json.dumps(plan, ensure_ascii=False), c["id"]))
        log(c["id"], "system", "error", f"Сбой на этапе «{PHASE_NAMES.get(c['phase'])}»: {str(e)[:300]}")
        if plan["errors"] >= 4:
            db.run("UPDATE aj_cases SET status='failed' WHERE id=?", (c["id"],))
            log(c["id"], "system", "error", "Четыре сбоя подряд — дело остановлено. Его можно перезапустить.")
        traceback.print_exc()
        return None


def loop():
    while True:
        try:
            r = tick()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            r = None
        time.sleep(1 if r else (30 if r is None else 15))


def start_thread():
    threading.Thread(target=loop, daemon=True, name="ajournal").start()


# ---------- API ----------

class OrderIn(BaseModel):
    text: str = Field(min_length=3, max_length=3000)
    kind: str = Field(default="investigate", pattern="^(investigate|outside)$")


class ResolveIn(BaseModel):
    status: str = Field(pattern="^(open|hit|miss)$")
    note: str = Field(default="", max_length=600)


class AjSettings(BaseModel):
    limit_usd: float | None = Field(default=None, ge=0, le=10000)
    model: str | None = Field(default=None, max_length=20)
    paused: bool | None = None
    graph_backfill: bool | None = None


def _case_public(c):
    plan = json.loads(c["plan"] or "{}")
    prog = {k: [sum(1 for x in plan.get(k, []) if x.get("status") in ("done", "failed")), len(plan.get(k, []))] for k in ("concepts", "models", "field")}
    return {"id": c["id"], "title": c["title"], "order": c["order_text"], "kind": c["kind"], "status": c["status"], "phase": c["phase"],
            "spent": round(c["spent"], 2), "created_at": c["created_at"], "updated_at": c["updated_at"], "progress": prog,
            "issue_id": plan.get("issue_id"), "author": (db.one("SELECT email FROM users WHERE id=?", (c["created_by"],)) or {}).get("email")}


def mount(app, current_user, admin_user):

    @app.get("/api/aj")
    def aj_home(u=Depends(current_user)):
        from . import ai
        st = db.get_setting("aj_engine") or {"state": "idle", "msg": "Ждём заказа"}
        fc = db.one("SELECT SUM(status='open') o, SUM(status='hit') h, SUM(status='miss') m FROM aj_forecasts")
        return {"issues": db.q("SELECT id,case_id,title,lead,published_at FROM aj_issues ORDER BY published_at DESC LIMIT 100"),
                "forecasts": {"open": fc["o"] or 0, "hit": fc["h"] or 0, "miss": fc["m"] or 0,
                              "latest": db.q("SELECT f.id,f.case_id,f.question,f.answer,f.probability,f.horizon,f.status,c.title case_title "
                                             "FROM aj_forecasts f JOIN aj_cases c ON c.id=f.case_id ORDER BY f.id DESC LIMIT 6")},
                "cases": [_case_public(c) for c in db.q("SELECT * FROM aj_cases ORDER BY CASE WHEN status IN ('active','queued') THEN 0 ELSE 1 END, id DESC LIMIT 50")],
                "notes": db.one("SELECT COUNT(*) n FROM aj_notes")["n"], "tools": db.one("SELECT COUNT(*) n FROM aj_tools WHERE ok=1")["n"],
                "budget": {"spent": round(spent_month(), 2), "limit": limit_usd(), "paused": bool(db.get_setting("aj_paused", False)),
                           "model": model_key(), "models": {k: v["label"] for k, v in ai.models().items()}},
                "engine": st, "admin": u["role"] == "admin", "phases": PHASE_NAMES, "agents": AGENTS, "graph": ajgraph.totals()}

    @app.get("/api/aj/cases/{cid}")
    def aj_case(cid: int, after: int = 0, u=Depends(current_user)):
        c = db.one("SELECT * FROM aj_cases WHERE id=?", (cid,))
        if not c:
            raise HTTPException(404, "Дело не найдено")
        plan = json.loads(c["plan"] or "{}")
        plan.pop("draft", None) if c["phase"] == "done" else None
        log_rows = db.q("SELECT id,agent,kind,text,data,created_at FROM aj_log WHERE case_id=? AND id>? ORDER BY id", (cid, after))
        for r in log_rows:
            r["data"] = json.loads(r["data"] or "{}")
        team = {a: {"cost": 0.0, "calls": 0, "kinds": {}} for a in ("eva", "detective", "journalist")}
        for r in db.q("SELECT agent, COUNT(*) n, COALESCE(SUM(cost),0) s FROM aj_usage WHERE case_id=? GROUP BY agent", (cid,)):
            if r["agent"] in team:
                team[r["agent"]].update(cost=round(r["s"], 3), calls=r["n"])
        for r in db.q("SELECT agent, kind, COUNT(*) n FROM aj_log WHERE case_id=? GROUP BY agent, kind", (cid,)):
            if r["agent"] in team:
                team[r["agent"]]["kinds"][r["kind"]] = r["n"]
        return {"case": _case_public(c), "plan": plan, "log": log_rows, "team": team,
                "can_manage": u["role"] == "admin" or c["created_by"] == u["id"],
                "tools": db.q("SELECT id,name,purpose,ok,created_at FROM aj_tools WHERE case_id=? ORDER BY id", (cid,)),
                "evidence": db.q("SELECT * FROM aj_evidence WHERE case_id=? ORDER BY id", (cid,)),
                "forecasts": db.q("SELECT * FROM aj_forecasts WHERE case_id=? ORDER BY id", (cid,)),
                "engine": db.get_setting("aj_engine") or {}}

    def own_or_admin(cid, u):
        c = db.one("SELECT * FROM aj_cases WHERE id=?", (cid,))
        if not c:
            raise HTTPException(404, "Дело не найдено")
        if u["role"] != "admin" and c["created_by"] != u["id"]:
            raise HTTPException(403, "Это дело заказал другой пользователь")
        return c

    @app.post("/api/aj/cases")
    def aj_order(b: OrderIn, u=Depends(current_user)):
        if u["role"] != "admin":
            open_n = db.one("SELECT COUNT(*) n FROM aj_cases WHERE created_by=? AND status IN ('queued','active')", (u["id"],))["n"]
            if open_n >= MAX_OPEN_PER_USER:
                raise HTTPException(429, f"У вас уже {open_n} дела в работе. Новое можно заказать, когда одно из них выйдет.")
        t = time.time()
        title = re.sub(r"\s+", " ", b.text.strip())[:90]
        cid = db.run("INSERT INTO aj_cases(title,order_text,kind,status,phase,plan,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                     (title, b.text.strip(), b.kind, "queued", "brief", "{}", u["id"], t, t))
        log(cid, "system", "order", "Новый заказ в редакцию" + (" — взгляд извне" if b.kind == "outside" else "") + ".")
        return {"id": cid}

    @app.post("/api/aj/cases/{cid}/stop")
    def aj_stop(cid: int, u=Depends(current_user)):
        own_or_admin(cid, u)
        db.run("UPDATE aj_cases SET status='stopped' WHERE id=? AND status IN ('active','queued')", (cid,))
        log(cid, "system", "stop", "Дело остановлено по решению заказчика.")
        return {"ok": True}

    @app.post("/api/aj/cases/{cid}/resume")
    def aj_resume(cid: int, u=Depends(current_user)):
        c = own_or_admin(cid, u)
        if c["status"] not in ("stopped", "failed"):
            raise HTTPException(400, "Это дело не остановлено")
        plan = json.loads(c["plan"] or "{}")
        plan["errors"] = 0
        db.run("UPDATE aj_cases SET status='queued', plan=? WHERE id=?", (json.dumps(plan, ensure_ascii=False), cid))
        log(cid, "system", "start", "Дело возвращено в работу.")
        return {"ok": True}

    @app.delete("/api/aj/cases/{cid}")
    def aj_case_del(cid: int, u=Depends(current_user)):
        own_or_admin(cid, u)
        ajgraph.forget_case(cid)
        for t in ("aj_log", "aj_evidence", "aj_tools", "aj_issues", "aj_forecasts"):
            db.run(f"DELETE FROM {t} WHERE case_id=?", (cid,))
        db.run("DELETE FROM aj_cases WHERE id=?", (cid,))
        return {"ok": True}

    @app.get("/api/aj/issues/{iid}")
    def aj_issue(iid: int, u=Depends(current_user)):
        i = db.one("SELECT * FROM aj_issues WHERE id=?", (iid,))
        if not i:
            raise HTTPException(404, "Выпуск не найден")
        i["sources"] = json.loads(i["sources"] or "[]")
        i["tools"] = db.q("SELECT id,name,purpose FROM aj_tools WHERE case_id=? AND ok=1 ORDER BY id", (i["case_id"],))
        i["forecasts"] = db.q("SELECT * FROM aj_forecasts WHERE case_id=? ORDER BY id", (i["case_id"],))
        return i

    @app.get("/api/aj/issues/{iid}/read")
    def aj_issue_read(iid: int, download: int = 0, u=Depends(current_user)):
        from urllib.parse import quote
        from fastapi.responses import HTMLResponse
        from . import ajprint
        page = ajprint.render(iid, offline=bool(download))
        if page is None:
            raise HTTPException(404, "Выпуск не найден")
        headers = {"Cache-Control": "private, no-store"}
        if download:
            i = db.one("SELECT title FROM aj_issues WHERE id=?", (iid,))
            name = re.sub(r"[^\w .,()-]+", "", "А ты знал — " + i["title"]).strip()[:90]
            headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(name)}.html"
        return HTMLResponse(page, headers=headers)

    @app.post("/api/aj/forecasts/{fid}")
    def aj_forecast_resolve(fid: int, b: ResolveIn, u=Depends(current_user)):
        f = db.one("SELECT * FROM aj_forecasts WHERE id=?", (fid,))
        if not f:
            raise HTTPException(404, "Прогноз не найден")
        own_or_admin(f["case_id"], u)
        db.run("UPDATE aj_forecasts SET status=?, note=?, resolved_at=? WHERE id=?",
               (b.status, b.note.strip()[:600], time.time() if b.status != "open" else None, fid))
        log(f["case_id"], "system", "resolve", f"Прогноз «{f['question']}»: " + {"hit": "сбылся", "miss": "не сбылся", "open": "снова ждёт срока"}[b.status]
            + (f". {b.note.strip()}" if b.note.strip() else ""))
        return {"ok": True}

    @app.delete("/api/aj/issues/{iid}")
    def aj_issue_del(iid: int, u=Depends(admin_user)):
        db.run("DELETE FROM aj_issues WHERE id=?", (iid,))
        return {"ok": True}

    @app.get("/api/aj/notes")
    def aj_notes(u=Depends(current_user)):
        rows = db.q("SELECT id,topic,summary,facts,case_id,updated_at FROM aj_notes ORDER BY topic")
        for r in rows:
            r["facts"] = len(json.loads(r["facts"]))
            r["summary"] = r["summary"][:240]
        return rows

    @app.get("/api/aj/notes/{nid}")
    def aj_note(nid: int, u=Depends(current_user)):
        n = db.one("SELECT * FROM aj_notes WHERE id=?", (nid,))
        if not n:
            raise HTTPException(404, "Заметка не найдена")
        for k in ("facts", "formulas", "sources"):
            n[k] = json.loads(n[k])
        return n

    @app.delete("/api/aj/notes/{nid}")
    def aj_note_del(nid: int, u=Depends(admin_user)):
        db.run("DELETE FROM aj_notes WHERE id=?", (nid,))
        return {"ok": True}

    @app.get("/api/aj/tools/{tid}")
    def aj_tool(tid: int, u=Depends(current_user)):
        t = db.one("SELECT * FROM aj_tools WHERE id=?", (tid,))
        if not t:
            raise HTTPException(404, "Модель не найдена")
        t["params"] = json.loads(t["params"] or "[]")
        t["files"] = json.loads(t["files"] or "[]")
        return t

    @app.get("/api/aj/file/{name}")
    def aj_file(name: str, u=Depends(current_user)):
        from pathlib import Path
        if not re.fullmatch(r"u0_[0-9a-f]{12}_[\w.\- ()]+\.png", name) or not db.one("SELECT 1 FROM aj_tools WHERE files LIKE ?", (f"%{name}%",)):
            raise HTTPException(404)
        p = Path(db.DATA_DIR) / "files" / name
        if not p.exists():
            raise HTTPException(404)
        return FileResponse(p, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/api/aj/graph")
    def aj_graph(case: int = 0, u=Depends(current_user)):
        if case:
            c = db.one("SELECT * FROM aj_cases WHERE id=?", (case,))
            if not c:
                raise HTTPException(404, "Дело не найдено")
            plan = json.loads(c["plan"] or "{}")
            g = ajgraph.case_graph(case, plan)
            g["case"] = {"id": c["id"], "title": c["title"], "phase": c["phase"], "status": c["status"]}
            return g
        return ajgraph.global_graph()

    @app.get("/api/aj/graph/node/{nid}")
    def aj_graph_node(nid: int, u=Depends(current_user)):
        d = ajgraph.node_detail(nid)
        if not d:
            raise HTTPException(404, "Узел не найден")
        return d

    @app.get("/api/aj/ontology")
    def aj_ontology(u=Depends(current_user)):
        return ajgraph.ontology()

    @app.put("/api/aj/settings")
    def aj_settings(b: AjSettings, u=Depends(admin_user)):
        from . import ai
        if b.limit_usd is not None:
            db.set_setting("aj_limit_usd", b.limit_usd)
        if b.model is not None and b.model in ai.models():
            db.set_setting("aj_model", b.model)
        if b.paused is not None:
            db.set_setting("aj_paused", b.paused)
        if b.graph_backfill is not None:
            db.set_setting("aj_graph_backfill", b.graph_backfill)
        return {"ok": True}
