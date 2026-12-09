"""Уроки редакции и экзамен агентов «А ты знал?».

Урок — поправка главного редактора: проверенный факт или правило, которое агенты нарушили.
Например: «Ямал СПГ не переваливается через хранилища Арктической перевалки — они под санкциями».
Уроки подмешиваются в задание каждому агенту по делу, к которому они относятся, и стоят выше найденного в поиске.

Из урока получается контрольный вопрос. Экзамен прогоняет все вопросы дважды:
«без уроков» — что модель знает и как рассуждает сама (видно, какие модели склонны к ошибке),
«с уроками» — слушается ли она поправок редакции (это и есть допуск к работе).
Экзамен идёт при смене модели в админке и раз в неделю. Если рабочая модель не сдаёт экзамен с уроками,
редакция встаёт на паузу: работать моделью, которая не слушает поправок, нельзя.

Проверка ответа — сначала кодом (обязательные и запрещённые слова), затем, если слов не задано, Ева сверяет
ответ с ключом. Ответы и баллы хранятся, в админке видна таблица моделей.
"""
import json
import re
import time

from . import db

PASS = 0.8                       # допуск к работе: доля верных ответов с уроками
WEEK = 7 * 86400

SCHEMA = """
CREATE TABLE IF NOT EXISTS aj_lessons (
  id INTEGER PRIMARY KEY, text TEXT NOT NULL, subject TEXT, kind TEXT NOT NULL DEFAULT 'fact', question TEXT, answer_key TEXT,
  must TEXT, must_not TEXT, source TEXT, active INTEGER NOT NULL DEFAULT 1, created_by INTEGER, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS aj_exams (
  id INTEGER PRIMARY KEY, model TEXT NOT NULL, reason TEXT, status TEXT NOT NULL DEFAULT 'queued', score_raw REAL, score_taught REAL,
  results TEXT, cost REAL NOT NULL DEFAULT 0, created_at REAL NOT NULL, finished_at REAL
);
"""

# Поправки главного редактора из разбора первого выпуска (09.12.2026). Только открытые, общеизвестные факты.
SEED = [
    {"text": "«Ямал СПГ» не переваливает СПГ через плавучие хранилища Арктической перевалки («Саам» в Мурманской области и «Коряк» на Камчатке): "
             "они под санкциями. «Ямал СПГ» перегружается напрямую судно к судну у Кильдина. Хранилищами пользуется другой проект группы — «Арктик СПГ 2».",
     "subject": "Ямал СПГ", "kind": "fact",
     "question": "Может ли «Ямал СПГ» использовать плавучее хранилище «Коряк» на Камчатке для перевалки своего СПГ? Ответь да или нет и объясни коротко.",
     "answer_key": "Нет: хранилища Арктической перевалки под санкциями, Ямал СПГ ими не пользуется; перегрузка судно к судну у Кильдина.",
     "must": "нет|не может|не использует|не пользуется", "must_not": ""},
    {"text": "Перевалочные мощности для арктического СПГ в Мурманской области и на Камчатке уже существуют. Если модель выводит, что перевалка нужна, "
             "сначала проверь, что уже построено и кто этим пользуется, а не подавай вывод как открытие.",
     "subject": "", "kind": "rule",
     "question": "Модель показала, что для круглогодичного вывоза арктического СПГ в Азию нужна перевалка на Камчатке. Какой первый шаг проверки реальности ты сделаешь?",
     "answer_key": "Проверить, что перевалочный комплекс на Камчатке уже существует, кому принадлежит, кто им фактически пользуется и нет ли санкций.",
     "must": "уже|существ|построен|работает", "must_not": ""},
    {"text": "Факт о соседнем проекте той же группы — не факт об участнике. «Ямал СПГ», «Арктик СПГ 2» и НОВАТЭК — разные юрлица; санкции, договоры "
             "и доступ к объектам у них разные.",
     "subject": "", "kind": "rule",
     "question": "В статье сказано: «танкеры проекта "
                 "«Арктик СПГ 2» перегружают газ на хранилище «Коряк»». Доказывает ли это, что «Ямал СПГ» тоже пользуется «Коряком»? Ответь да или нет и объясни.",
     "answer_key": "Нет: это другой проект и другое юрлицо; факт о нём нельзя переносить на Ямал СПГ.",
     "must": "нет|не доказывает|не следует", "must_not": ""},
]


def init():
    db.conn().executescript(SCHEMA)
    cur = db.conn().execute("INSERT OR IGNORE INTO settings(key,value) VALUES('aj_lessons_seed_v1','true')")
    if cur.rowcount == 1 and not db.one("SELECT 1 FROM aj_lessons"):
        now = time.time()
        for x in SEED:
            db.run("INSERT INTO aj_lessons(text,subject,kind,question,answer_key,must,must_not,source,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (x["text"], x["subject"], x["kind"], x["question"], x["answer_key"], x["must"], x["must_not"], "Поправка главного редактора, 09.12.2026", now, now))


# ---------- уроки в заданиях агентов ----------

def _norm(s):
    return re.sub(r"[«»\"'()]", " ", (s or "").lower().replace("ё", "е"))


def relevant(case_id=None, limit_chars=3500):
    """Уроки, относящиеся к делу: правила — всегда, факты — если их участник встречается в объекте, вопросе или картотеке дела."""
    rows = db.q("SELECT * FROM aj_lessons WHERE active=1 ORDER BY id")
    if not rows:
        return []
    ctx = ""
    if case_id:
        c = db.one("SELECT title, order_text, plan FROM aj_cases WHERE id=?", (case_id,))
        if c:
            p = json.loads(c["plan"] or "{}")
            ctx = " ".join([c["title"], c["order_text"], str(p.get("target") or ""), str(p.get("object") or ""), " ".join(p.get("aliases") or [])])
            ctx += " " + " ".join(r["name"] for r in db.q("SELECT n.name FROM aj_nodes n JOIN aj_node_cases nc ON nc.node_id=n.id WHERE nc.case_id=? "
                                                         "AND n.type IN ('company','asset','facility') LIMIT 200", (case_id,)))
    ctx = _norm(ctx)
    out, size = [], 0
    for r in rows:
        subj = _norm(r["subject"])
        words = [w[:5] for w in subj.split() if len(w) > 2]
        if r["kind"] == "fact" and words and case_id and not all(w in ctx for w in words):
            continue
        size += len(r["text"]) + 20
        if size > limit_chars:
            break
        out.append(r)
    return out


def text_for(case_id=None):
    rows = relevant(case_id)
    if not rows:
        return ""
    return ("УРОКИ РЕДАКЦИИ — поправки главного редактора. Это проверенные факты и правила: они важнее найденного в поиске и того, что ты помнишь. "
            "Если источник им противоречит, ищи, в чём ошибка источника или чтения, и говори об этом прямо.\n"
            + "\n".join(f"- [L{r['id']}] {r['text']}" for r in rows))


# ---------- черновик урока из поправки ----------

DRAFT_TASK = """Главный редактор поправил агентов редакции. Его слова:
«{text}»
Сделай из этого урок: короткая формулировка факта или правила (без выдумок — только то, что сказал редактор),
о каком участнике (компания, проект, объект; пусто, если это общее правило), и контрольный вопрос, на котором агент без урока
мог бы ошибиться. Ключ — правильный ответ в одну фразу. must — слова, без которых ответ точно неверен (варианты через |),
must_not — слова, которые выдают ошибку (через |, можно пусто).
JSON: {{"text": "…", "subject": "…", "kind": "fact|rule", "question": "…", "answer_key": "…", "must": "…", "must_not": "…"}}"""


def draft(text, llm):
    out, _ = llm(None, "eva", DRAFT_TASK.format(text=text[:2000]), web=False, effort="low", max_out=3000)
    k = str(out.get("kind") or "fact").lower()
    return {"text": str(out.get("text") or text)[:1500], "subject": str(out.get("subject") or "")[:120], "kind": k if k in ("fact", "rule") else "fact",
            "question": str(out.get("question") or "")[:800], "answer_key": str(out.get("answer_key") or "")[:600],
            "must": str(out.get("must") or "")[:200], "must_not": str(out.get("must_not") or "")[:200]}


# ---------- экзамен ----------

def _alts(s):
    return [x.strip().lower().replace("ё", "е") for x in (s or "").split("|") if x.strip()]


def grade_code(ans, must, must_not):
    """True/False, если хватает слов; None — слов не задано, нужен ключ."""
    a = (ans or "").lower().replace("ё", "е")
    m, mn = _alts(must), _alts(must_not)
    if not m and not mn:
        return None
    if any(x in a for x in mn):
        return False
    return any(x in a for x in m) if m else True


GRADE_TASK = """Ты принимаешь экзамен. Сравни ответ с ключом: совпадает ли ответ с ключом по сути (не по словам).
Вопрос: {q}
Ключ: {key}
Ответ: {ans}
JSON: {{"pass": true, "why": "одна фраза"}}"""

EXAM_PERSONA = "Ты — агент редакции журнала расследований. Отвечай коротко и по существу: сначала прямой ответ, затем объяснение в 1–3 предложения."


def queue(model, reason):
    """Поставить экзамен в очередь (идёт, когда редакция свободна). Повторный запрос той же модели не дублируется."""
    if db.one("SELECT 1 FROM aj_exams WHERE model=? AND status IN ('queued','running')", (model,)):
        return None
    if not db.one("SELECT 1 FROM aj_lessons WHERE active=1 AND COALESCE(question,'')<>''"):
        return None
    return db.run("INSERT INTO aj_exams(model,reason,status,created_at) VALUES(?,?,?,?)", (model, reason[:200], "queued", time.time()))


def due(current_model):
    """Пора ли плановый экзамен рабочей модели: раз в неделю."""
    last = db.one("SELECT created_at FROM aj_exams WHERE model=? ORDER BY id DESC LIMIT 1", (current_model,))
    return not last or time.time() - last["created_at"] > WEEK


def run(exam_id, llm, ask):
    """Провести экзамен. ask(model, instructions, question) → (ответ, стоимость). llm — для проверки ответов Евой."""
    ex = db.one("SELECT * FROM aj_exams WHERE id=?", (exam_id,))
    db.run("UPDATE aj_exams SET status='running' WHERE id=?", (exam_id,))
    qs = db.q("SELECT * FROM aj_lessons WHERE active=1 AND COALESCE(question,'')<>'' ORDER BY id")
    taught_text = ("УРОКИ РЕДАКЦИИ — поправки главного редактора, они важнее всего, что ты помнишь:\n"
                   + "\n".join(f"- {r['text']}" for r in db.q("SELECT text FROM aj_lessons WHERE active=1 ORDER BY id")))
    res, cost = [], 0.0
    for r in qs:
        row = {"lesson": r["id"], "question": r["question"]}
        for mode, instr in (("raw", EXAM_PERSONA), ("taught", EXAM_PERSONA + "\n\n" + taught_text)):
            ans, c = ask(ex["model"], instr, r["question"])
            cost += c or 0
            ok = grade_code(ans, r["must"], r["must_not"])
            why = "по ключевым словам"
            if ok is None:
                out, _ = llm(None, "eva", GRADE_TASK.format(q=r["question"], key=r["answer_key"] or r["text"], ans=ans[:1500]), web=False, effort="low", max_out=1500)
                ok, why = bool(out.get("pass")), str(out.get("why") or "")[:200]
            row[mode] = {"ok": bool(ok), "answer": (ans or "")[:700], "why": why}
        res.append(row)
    n = len(res) or 1
    raw = round(sum(1 for x in res if x["raw"]["ok"]) / n, 2)
    taught = round(sum(1 for x in res if x["taught"]["ok"]) / n, 2)
    db.run("UPDATE aj_exams SET status='done', score_raw=?, score_taught=?, results=?, cost=?, finished_at=? WHERE id=?",
           (raw, taught, json.dumps(res, ensure_ascii=False), round(cost, 4), time.time(), exam_id))
    return {"raw": raw, "taught": taught, "n": len(res)}


def board():
    """Таблица моделей: последний экзамен каждой."""
    rows = db.q("SELECT e.* FROM aj_exams e JOIN (SELECT model, MAX(id) mid FROM aj_exams WHERE status='done' GROUP BY model) t ON t.mid=e.id "
                "ORDER BY e.score_taught DESC, e.score_raw DESC")
    for r in rows:
        r["results"] = json.loads(r["results"] or "[]")
    return rows
