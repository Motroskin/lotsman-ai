"""Поисковик «А ты знал?»: пока редакция свободна, ищет в интернете свежие поводы и подкидывает идеи.

Один заход: Поисковик находит 6–10 свежих событий со ссылками. Ева оценивает интерес и ищет связки:
новое событие плюс то, что неделю назад казалось скучным, может дать сильную тему. Неинтересное не удаляется:
неделю оно лежит «в запасе» и участвует в поиске связок, потом уходит в архив. Так интересное находится сквозь время.

Горячие идеи редакция берёт сама (режим «авто», не больше заданного числа дел в сутки) или по кнопке.
Ссылки Поисковика принимаются, только если он реально открыл эти страницы в поиске на этом шаге.
"""
import json
import time

from . import db

KEEP = 7 * 86400
HOT = 3.6
W = {"actuality": 1.2, "intrigue": 1.2, "stakes": 1.0, "forecastable": 1.0, "verifiable": 1.1}

SCHEMA = """
CREATE TABLE IF NOT EXISTS aj_ideas (
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, hook TEXT, vector TEXT, question TEXT, sources TEXT NOT NULL DEFAULT '[]',
  scores TEXT NOT NULL DEFAULT '{}', score REAL NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'cold', links TEXT NOT NULL DEFAULT '[]',
  case_id INTEGER, created_at REAL NOT NULL, updated_at REAL NOT NULL, expires_at REAL, geo TEXT NOT NULL DEFAULT 'ru'
);
CREATE INDEX IF NOT EXISTS aj_ideas_s ON aj_ideas(status, score);
"""


FOCUS = ("ФОКУС РЕДАКЦИИ: примерно 85% тем — Россия: российские компании, рынки, отрасли, регулирование, санкции и решения, "
         "которые меняют российскую экономику, и всё важное для России за рубежом (покупатели, маршруты, цены на её экспорт). "
         "Около 15% — мировые события, и только по-настоящему важные: нефть, газ, СПГ, металлы, крупные сдвиги рынков, "
         "решения, которые двигают миллиарды. Мелкие зарубежные новости и светская хроника не берутся.")


def init():
    db.conn().executescript(SCHEMA)
    try:
        db.conn().execute("ALTER TABLE aj_ideas ADD COLUMN geo TEXT NOT NULL DEFAULT 'ru'")
    except Exception:  # noqa: BLE001 — столбец уже есть
        pass


def settings():
    from . import ajpub
    journal = ajpub.MODE == "journal"
    return {"on": bool(db.get_setting("aj_scout", journal)), "every_h": float(db.get_setting("aj_scout_every_h", 3)),
            "auto": bool(db.get_setting("aj_scout_auto", journal)), "daily": int(db.get_setting("aj_scout_daily", 1)),
            "last": db.get_setting("aj_scout_last") or 0, "ru_share": float(db.get_setting("aj_ru_share", 0.85))}


def score_of(sc):
    vals = {k: max(1, min(5, int(float((sc or {}).get(k) or 3)))) for k in W}
    return vals, round(sum(vals[k] * W[k] for k in W) / sum(W.values()), 2)


def expire(now=None):
    now = now or time.time()
    return db.run("UPDATE aj_ideas SET status='archived', updated_at=? WHERE status='cold' AND expires_at<?", (now, now))


def ideas(statuses=("hot", "cold"), limit=60):
    ph = ",".join("?" * len(statuses))
    out = db.q(f"SELECT * FROM aj_ideas WHERE status IN ({ph}) ORDER BY CASE status WHEN 'hot' THEN 0 ELSE 1 END, score DESC, id DESC LIMIT ?",
               (*statuses, limit))
    for r in out:
        for k in ("sources", "scores", "links"):
            r[k] = json.loads(r[k] or ("{}" if k == "scores" else "[]"))
    return out


FIND = """Ты — Поисковик редакции. Пролистай свежие новости (последние 7 дней, сегодня {today}) и найди 6–10 событий, из которых может вырасти
расследование «А ты знал?»: резкие движения котировок и странные сделки; решения регуляторов, санкции и суды; политические скандалы
вокруг компаний; заявления и решения публичных людей в их рабочей роли; цифры, которые не сходятся; судьбы отраслей и компаний
(субсидии, уход игроков, неожиданный рост). Особенно нефть, газ, СПГ, металлы, транспорт, финансы.
{focus}
Из 6–10 событий не меньше 5 — про Россию; зарубежное — только если оно крупное.
Ничего не случается просто так: для каждого события подумай, кому оно выгодно.
Уже есть в работе или в запасе (не повторяй): {known}
JSON: {{"say": "реплика Поисковика", "items": [{{"what": "что произошло, с числом и датой", "date": "дата", "geo": "ru|world", "who": ["компании и публичные лица"],
 "why": "чем цепляет", "cui_bono": "кому это выгодно — как версия", "source_url": "https://..."}}]}}"""

GRADE = """Ты — Ева. Поисковик принёс свежие события. Отбери из них темы для журнала «А ты знал?» и найди связки.
СВЕЖЕЕ:
{fresh}
В ЗАПАСЕ (не зацепило раньше; ищи, не складывается ли с новым в сильную тему):
{cold}
УЖЕ ВЫШЛО (не повторять): {issues}

Система интереса: тема цепляет, если она актуальна (повод сейчас), в ней есть интрига или парадокс, высокая ставка (деньги, рынки, люди),
на неё можно дать прогноз с вероятностью (Монте-Карло) и её можно доказать открытыми данными, расчётом и правом. Хорошие примеры:
«где будут перевалки у Новатэка», «выживет ли Газпром без господдержки», «что было бы, если бы АвтоВАЗ пошёл другой дорогой»,
«как компания X сделала экономическое чудо», «что будет в 2027 году, если уйдут судовладельцы». Не скучные разборы — актуальность и прогноз.
{focus}
geo — «ru», если тема про Россию или про то, что важно для России за рубежом; «world» — если про мир без прямой связи с Россией.
Мировая тема берётся, только если ставка действительно высокая (stakes не ниже 4).
Каждая тема: заголовок «А ты знал, что…?», зацепка, вектор (под каким углом копать), главный вопрос с вероятностным ответом,
from — номера событий [n…] и идей запаса [I…], на которые опирается тема (связка — это 2 и больше),
scores от 1 до 5: actuality, intrigue, stakes, forecastable, verifiable; open_data — можно ли доказать открытыми данными.
JSON: {{"say": "реплика Евы", "ideas": [{{"title": "А ты знал, что…?", "hook": "…", "vector": "…", "question": "…", "geo": "ru", "from": ["n1", "I12"],
 "scores": {{"actuality": 4, "intrigue": 5, "stakes": 4, "forecastable": 4, "verifiable": 3}}, "open_data": true}}]}}"""


def sweep(llm, log, clean_url, now=None):
    """Один заход Поисковика и оценка Евы. Возвращает (горячих, в запас, связок)."""
    now = now or time.time()
    expire(now)
    known = [r["title"] for r in db.q("SELECT title FROM aj_ideas WHERE status IN ('hot','cold','taken') AND created_at>? ORDER BY id DESC LIMIT 40",
                                      (now - KEEP,))]
    out, urls = llm(None, "scout", FIND.format(today=time.strftime("%d.%m.%Y", time.gmtime(now)), known="; ".join(known) or "—", focus=FOCUS),
                    web=True, effort="low", max_out=8000)
    fresh = []
    for x in out.get("items") or []:
        if not isinstance(x, dict) or not x.get("what"):
            continue
        u = clean_url(x.get("source_url"))
        if u and u in urls:
            fresh.append({"what": str(x["what"])[:400], "date": str(x.get("date") or "")[:30], "why": str(x.get("why") or "")[:300],
                          "who": [str(w)[:80] for w in (x.get("who") or [])][:6] if isinstance(x.get("who"), list) else [],
                          "cui_bono": str(x.get("cui_bono") or "")[:300], "url": x["source_url"]})
    log(None, "scout", "say", out.get("say") or f"Пролистал новости: {len(fresh)} событий со ссылками.")
    db.set_setting("aj_scout_last", now)
    if not fresh:
        return 0, 0, 0
    cold = ideas(("cold",), 30)
    issues = [r["title"] for r in db.q("SELECT title FROM aj_issues ORDER BY id DESC LIMIT 30")]
    g, _ = llm(None, "eva", GRADE.format(
        fresh="\n".join(f"[n{i + 1}] {f['date']} {f['what']} Чем цепляет: {f['why']} Кому выгодно: {f['cui_bono']}" for i, f in enumerate(fresh)),
        cold="\n".join(f"[I{c['id']}] {c['title']} — {c['hook'] or ''}" for c in cold) or "(пусто)",
        issues="; ".join(issues) or "—", focus=FOCUS), web=False, effort="low", max_out=8000)
    hot = cool = linked = 0
    cold_ids = {c["id"] for c in cold}
    for t in g.get("ideas") or []:
        if not isinstance(t, dict) or not str(t.get("title") or "").strip() or t.get("open_data") is False:
            continue
        refs = [str(r).strip() for r in (t.get("from") or [])]
        srcs, links = [], []
        for r in refs:
            if r.lower().startswith("n") and r[1:].isdigit() and 0 < int(r[1:]) <= len(fresh):
                f = fresh[int(r[1:]) - 1]
                srcs.append({"url": f["url"], "what": f["what"], "date": f["date"], "cui_bono": f["cui_bono"]})
            elif r.upper().startswith("I") and r[1:].isdigit() and int(r[1:]) in cold_ids:
                links.append(int(r[1:]))
        if not srcs:
            continue                    # тема без свежего события со ссылкой — не принимаем
        for lid in links:               # старая идея вошла в связку
            old = db.one("SELECT sources FROM aj_ideas WHERE id=?", (lid,))
            srcs += json.loads(old["sources"] or "[]")[:3]
            db.run("UPDATE aj_ideas SET status='merged', updated_at=? WHERE id=?", (now, lid))
        vals, sc = score_of(t.get("scores"))
        geo = "world" if str(t.get("geo") or "").strip().lower().startswith("w") else "ru"
        if geo == "world" and vals["stakes"] < 4:
            continue                    # мелкое зарубежное редакции не нужно
        if links:
            sc = round(min(5, sc + 0.3), 2)     # связка сквозь время — бонус к интересу
            linked += 1
        st = "hot" if sc >= HOT else "cold"
        if geo == "world":
            sc = round(sc - 0.2, 2)     # при равном интересе Россия впереди
        hot += st == "hot"
        cool += st == "cold"
        db.run("INSERT INTO aj_ideas(title,hook,vector,question,sources,scores,score,status,links,created_at,updated_at,expires_at,geo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (str(t["title"])[:240], str(t.get("hook") or "")[:600], str(t.get("vector") or "")[:600], str(t.get("question") or "")[:400],
                json.dumps(srcs[:8], ensure_ascii=False), json.dumps(vals), sc, st, json.dumps(links), now, now, now + KEEP, geo))
    log(None, "eva", "topics", (str(g.get("say") or "") + " ").strip() + f" Идей: горячих {hot}, в запас {cool}" + (f", из них связок со старым {linked}" if linked else "") + ".")
    return hot, cool, linked


def order_text(i):
    src = "\n".join(f"- {s.get('date') or ''} {s.get('what') or ''} {s.get('url') or ''}" for s in i["sources"][:6])
    return (f"{i['title']}\n\nЗацепка: {i['hook'] or '—'}\nВектор: {i['vector'] or '—'}\nГлавный вопрос: {i['question'] or '—'}\n"
            f"Поводы, найденные Поисковиком:\n{src}")


def take(iid, user_id=None, now=None):
    """Идея → дело в очереди редакции."""
    i = next((x for x in ideas(("hot", "cold"), 500) if x["id"] == iid), None)
    if not i:
        raise ValueError("Идея уже взята или в архиве")
    now = now or time.time()
    cid = db.run("INSERT INTO aj_cases(title,order_text,kind,status,phase,plan,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                 (i["title"][:90], order_text(i), "investigate", "queued", "brief", "{}", user_id, now, now))
    db.run("UPDATE aj_ideas SET status='taken', case_id=?, updated_at=? WHERE id=?", (cid, now, iid))
    return cid


def pick(ru_share=0.85, now=None):
    """Лучшая горячая идея с учётом доли России: если мировых тем за 30 дней уже больше (1 − ru_share), берём российскую."""
    now = now or time.time()
    taken = db.q("SELECT geo FROM aj_ideas WHERE status='taken' AND updated_at>?", (now - 30 * 86400,))
    world = sum(1 for r in taken if r["geo"] == "world")
    allow_world = (world + 1) / (len(taken) + 1) <= (1 - ru_share) + 1e-9
    q = "SELECT id, title, score, geo FROM aj_ideas WHERE status='hot'" + ("" if allow_world else " AND geo='ru'") + " ORDER BY score DESC, id DESC LIMIT 1"
    return db.one(q)


def work(llm, log, engine_state, clean_url, now=None):
    """Ход Поисковика, когда редакция свободна. True — что-то сделано."""
    now = now or time.time()
    s = settings()
    if not s["on"]:
        return False
    if s["auto"]:
        day = now - 86400
        started = db.one("SELECT COUNT(*) n FROM aj_ideas WHERE status='taken' AND case_id IS NOT NULL AND updated_at>?", (day,))["n"]
        best = pick(s["ru_share"], now)
        if best and started < s["daily"]:
            cid = take(best["id"], now=now)
            log(cid, "eva", "order", f"Поисковик принёс идею, Ева берёт её в работу: «{best['title']}» (интерес {best['score']:.1f} из 5).")
            return True
    if now - float(s["last"] or 0) >= s["every_h"] * 3600:
        engine_state("working", "Поисковик листает новости")
        sweep(llm, log, clean_url, now)
        return True
    return False
