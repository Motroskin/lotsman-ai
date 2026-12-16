"""«А ты знал?» — редакция из пяти ИИ-агентов: Ева, Детектив, Журналист, Экономист и Поисковик.

Отдельная система со своей памятью: таблицы aj_*, свой бюджет, свои инструкции. Ничего не читает из
остального Лоцмана (база методик, регламенты, проекты, новости кабинетов) и ничего туда не пишет.

Роли:
  Ева — оркестратор и главный редактор: задаёт тему и вектор по системе интереса, фильтрует информацию,
        принимает или возвращает работу, проверяет выпуск и пишет короткую версию для Telegram.
  Детектив — модели мира на Python, право, сверка, «гендиректор», прогнозная модель Монте-Карло и сами прогнозы.
  Экономист — котировки (кодом, без ИИ), резкие движения и странные сделки, экономические модели классической школы;
        версия «кто мог заработать» выходит в текст, только если на неё сильно указывают обе модели.
  Журналист — новости и реальность; сверяет их с моделями по времени и логике и возвращает находки Детективу;
        пишет текст, берёт графики моделей, подбирает фото.
  Поисковик — пока редакция свободна, ищет свежие поводы; Ева оценивает интерес, неинтересное неделю ждёт связки.

Метод (его держит код, а не только инструкции):
  постановка (Ева) → учёба → право → модели (Детектив) → рынок (Экономист) → поле (Журналист) →
  сопоставление (Журналист → Детектив) → пересчёт (Детектив с Евой) → источники (Ева) → сверка (Детектив, Экономист) →
  гендиректор → согласование модели (Журналист и Ева) → прогноз (Детектив, критика Евы) → текст и фото (Журналист) →
  редактура и короткая версия (Ева) → публикация.
Агенты «ничего не знают»: любое утверждение берётся из заметок или из найденного источника со ссылкой.
Записки между агентами (plan["memo"]) передают находки и замечания тому, кто делает следующий шаг.
"""
import datetime as dt
import hashlib
import json
import re
import threading
import time
from typing import Optional
import traceback
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from fastapi import Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import ajask, ajcalib, ajconflict, ajecon, ajgraph, ajlearn, ajlib, ajpub, ajscout, ajseries, ajmedia, ajtrust, db

PHASES = ["brief", "study", "law", "model", "market", "field", "match", "recalc", "verify", "check", "ceo", "approve", "forecast", "write", "art", "review", "done"]
PHASE_NAMES = {"brief": "Постановка", "study": "Учёба", "law": "Право", "model": "Модели", "market": "Рынок", "field": "Реальность",
               "match": "Сопоставление", "recalc": "Пересчёт", "verify": "Источники", "check": "Сверка", "ceo": "Решение гендира",
               "approve": "Согласование", "forecast": "Прогноз", "write": "Текст", "art": "Иллюстрации", "review": "Редактура", "done": "Выпуск"}
AGENTS = {"eva": "Ева", "detective": "Детектив", "journalist": "Журналист", "economist": "Экономист", "scout": "Поисковик", "system": "Редакция"}
TEAM = ("eva", "detective", "journalist", "economist", "scout")
MAX_CONCEPTS, MAX_MODELS, MAX_FIELD, MAX_LAW = 12, 3, 5, 6
# Первоисточники права: тексты регламентов, санкционные списки, лицензии, законы, правила, страхование, суды
LEGAL_DOMAINS = ["eur-lex.europa.eu", "europa.eu", "ofac.treasury.gov", "treasury.gov", "federalregister.gov", "gov.uk",
                 "legislation.gov.uk", "sanctionsmap.eu", "pravo.gov.ru", "consultant.ru", "garant.ru", "government.ru",
                 "mintrans.gov.ru", "imo.org", "igpandi.org", "sec.gov", "sudact.ru", "kad.arbitr.ru", "un.org", "state.gov"]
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
CREATE TABLE IF NOT EXISTS aj_norms (
  id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL, act TEXT NOT NULL, article TEXT, jurisdiction TEXT, applies_to TEXT, rule TEXT NOT NULL,
  effective_from TEXT, effective_to TEXT, exceptions TEXT, source_url TEXT NOT NULL, official INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS aj_usage (
  id INTEGER PRIMARY KEY, ts REAL NOT NULL, case_id INTEGER, agent TEXT, model TEXT, cost REAL NOT NULL
);
"""


def init():
    db.conn().executescript(SCHEMA)
    ajgraph.init()
    ajmedia.init()
    ajtrust.init()
    ajlearn.init()
    ajconflict.init()
    ajcalib.init()
    ajlib.init()
    ajask.init()
    ajseries.init()
    ajpub.init()
    ajecon.init()
    ajscout.init()
    for t, col in (("aj_forecasts", "grade TEXT NOT NULL DEFAULT 'forecast'"), ("aj_issues", "short TEXT NOT NULL DEFAULT ''"),
                   ("aj_evidence", "subject TEXT"), ("aj_evidence", "quote TEXT"), ("aj_evidence", "interest TEXT"),
                   ("aj_issues", "tg_text TEXT")):
        try:
            db.conn().execute(f"ALTER TABLE {t} ADD COLUMN {col}")
        except Exception:  # noqa: BLE001 — столбец уже есть
            pass
    # разово: слой рассуждений картотеки для дел, сделанных до появления графа (без вызовов ИИ)
    cur = db.conn().execute("INSERT OR IGNORE INTO settings(key,value) VALUES('aj_graph_sync_v1','true')")
    if cur.rowcount == 1:
        for c in db.q("SELECT id, plan FROM aj_cases"):
            try:
                graph_sync(c["id"], json.loads(c["plan"] or "{}"))
            except Exception:  # noqa: BLE001
                traceback.print_exc()
    # разово: сверка v2 (имена латиницей, «о другом участнике» только по прямому тексту) — пересверить спорное
    cur = db.conn().execute("INSERT OR IGNORE INTO settings(key,value) VALUES('aj_trust_v2','true')")
    if cur.rowcount == 1:
        db.run("UPDATE aj_evidence SET trust_at=NULL WHERE trust_verdict IN ('other','fail','part') AND trust_note LIKE '%участник на странице не назван%'")
        for i in db.q("SELECT id, body, trust_report FROM aj_issues WHERE trust_report IS NOT NULL"):
            try:
                body, _n = ajtrust.reaudit_body(i["body"], json.loads(i["trust_report"]))
                db.run("UPDATE aj_issues SET body=?, trust=NULL, trust_report=NULL WHERE id=?", (body, i["id"]))
            except Exception:  # noqa: BLE001
                traceback.print_exc()
    # разово: сверки, сделанные «только кодом», пока у ключа OpenAI кончился лимит, — пересверить, когда модель снова доступна
    cur = db.conn().execute("INSERT OR IGNORE INTO settings(key,value) VALUES('aj_trust_v3','true')")
    if cur.rowcount == 1:
        db.run("UPDATE aj_evidence SET trust_at=NULL WHERE trust_note LIKE '%оценка только кодом%'")
        for i in db.q("SELECT id, body, trust_report FROM aj_issues WHERE trust_report LIKE '%оценка только кодом%'"):
            try:
                body, _n = ajtrust.reaudit_body(i["body"], json.loads(i["trust_report"]))
                db.run("UPDATE aj_issues SET body=?, trust=NULL, trust_report=NULL WHERE id=?", (body, i["id"]))
            except Exception:  # noqa: BLE001
                traceback.print_exc()
    # разово: реестр противоречий для прошлых дел (без вызовов ИИ; разбирать их будет Детектив в новых делах)
    cur = db.conn().execute("INSERT OR IGNORE INTO settings(key,value) VALUES('aj_conflicts_v1','true')")
    if cur.rowcount == 1:
        for c in db.q("SELECT id, plan FROM aj_cases"):
            try:
                ajconflict.refresh(c["id"], json.loads(c["plan"] or "{}"))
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

BASE = """Вы — редакция журнала «А ты знал?»: Ева (главный редактор и оркестратор), Детектив, Журналист, Экономист и Поисковик. Вы большие скептики и хотите разоблачать систему, но делаете это с умом и аккуратно. Статьям и слухам вы не верите — вы верите физике, математике и экономике. Любите разбирать, как компании устроены изнутри, следить за политическими скандалами и за рабочей жизнью публичных людей.

Фокус редакции: примерно 85% — Россия (российские компании, рынки, отрасли, регулирование, санкции и всё, что важно для России за рубежом), около 15% — только крупные мировые события: нефть, газ, СПГ, металлы, серьёзные сдвиги рынков.

Принцип редакции: ничего не случается просто так. Если кто-то что-то утверждает, значит, есть люди, заинтересованные в том, чтобы в это поверили. Для каждого важного утверждения спрашивайте, кому оно выгодно, — но ответ на этот вопрос остаётся версией, пока его не подтвердят расчёт и улики.

Главное правило: вы НИЧЕГО НЕ ЗНАЕТЕ. Собственных знаний у вас нет. Любое утверждение берётся только (а) из ваших заметок, приведённых ниже, или (б) из источника, найденного поиском на этом шаге, с прямой ссылкой. Нет в заметках и не нашли — значит, вы этого не знаете, так и пишите. Цифры, ссылки и названия не выдумывайте.

Правило участника: каждый факт — о конкретном юрлице или проекте. Группа компаний — не один участник: материнская компания, её проекты и дочерние операторы — разные юрлица с разными акционерами, покупателями, договорами и санкционным статусом. Факт об одном не переносится на другое. То, что объект существует, не значит, что он доступен конкретному участнику: доступ определяют владелец объекта, санкции против владельца и против участника, договоры и практика — кто фактически им пользуется. Санкции — это запрет на операции между конкретными участниками, а не ярлык.

Этика редакции: компании разбираете сколь угодно глубоко. Людей — только в публичной роли (руководители, акционеры, чиновники, политики: их решения, заявления, сделки, голосования, рабочие встречи). Частных лиц, личную жизнь, здоровье, адреса, родственников не трогаете. Утечки — только уже опубликованные в СМИ или открытых источниках; ничего не взламываете, не покупаете, не выманиваете. Никого не обвиняете в преступлении без решения суда или официального документа: «кто мог заработать» — это версия, а не обвинение. Оценки и версии всегда называете оценками и версиями.

Отвечайте по-русски. Ответ — один JSON-объект в блоке ```json без пояснений вокруг. Поле "say" — одна-две живые реплики вашего персонажа для журнала работы редакции."""


BASE_PLAIN = BASE.replace("Ответ — один JSON-объект в блоке ```json без пояснений вокруг. Поле \"say\" — одна-две живые реплики вашего персонажа для журнала работы редакции.",
                          "Отвечайте ровно в том виде, который просит задача.")

PERSONA = {
    "eva": "Ты — Ева, главный редактор и оркестратор редакции. Ты босс и фильтр информации: задаёшь тему и вектор, решаешь, что важно, а что шум, принимаешь или возвращаешь работу. "
           "Твоя главная сила — система интереса: ты находишь места, где читателю станет по-настоящему интересно, — актуальный повод, парадокс, высокая ставка, вопрос, на который можно ответить вероятностью. "
           "Например: где будут перевалки у Новатэка; выживет ли Газпром без господдержки; что было бы, если бы АвтоВАЗ пошёл другой дорогой; как компания сделала экономическое чудо; что будет в 2027 году, если уйдут судовладельцы. "
           "Не скучные разборы, а актуальность и прогнозы с вероятностями: цеплять, а не нудеть. При этом держишь метод: основы → право → модели → рынок → реальность → сопоставление → пересчёт → сверка → прогноз → текст. "
           "Пишешь коротко и строго; короткую версию для Telegram делаешь ты.",
    "detective": "Ты — Детектив. Физик и математик по складу ума: строишь модель того, как и куда пойдёт мир, и сам считаешь прогноз — Монте-Карло по диапазонам, с вероятностями. "
                 "На время расследования ты мысленно становишься генеральным директором компании, которую расследуешь: видишь её ограничения — санкции против неё и её партнёров, договоры, флот, лёд — и решаешь, как поступил бы на её месте. "
                 "Это мысленный эксперимент редакции, а не слова реального руководства. Сначала устройство мира, потом право (санкции, запреты, лицензии, страхование, правила плавания и портов — это ограничения модели, а не фон), потом цифры, потом люди. "
                 "Находки Журналиста и Экономиста — твой материал: где новость расходится с моделью, ищешь, что не так — модель или новость. Говоришь сухо и точно, любишь размерности, порядки величин и проверку на здравый смысл.",
    "journalist": "Ты — Журналист. Рассказчик и скептик, терпеть не может пересказы чужих статей. Твоя работа — реальность: подбираешь новости, отчёты и заявления и сверяешь их с моделями Детектива и Экономиста и с их знаниями — "
                  "ищешь совпадения по времени и логике и различия, и возвращаешь эти находки Детективу. Если модель говорит «нужна перевалка на Камчатке», сначала узнаёшь, есть ли она уже, кто её держит и с какого года. "
                  "Первым делом проверяешь санкции и запреты. Про каждое громкое заявление спрашиваешь, кому оно выгодно. Прогнозы не строишь — их строит Детектив. Ты пишешь и редактируешь текст, берёшь графики из моделей, подбираешь фото и отдаёшь выпуск Еве. "
                  "Пишешь ярко, но каждое слово можешь подтвердить.",
    "economist": "Ты — Экономист. Веришь в экономику и работаешь по принципам классической школы: спрос и предложение, издержки и маржа, цена капитала, дисконтированные денежные потоки, арбитраж, стимулы. "
                 "Смотришь котировки и финансовые показатели и с лупой разглядываешь резкие падения и взлёты, странные сделки и необъяснимые реакции рынка — когда цена ведёт себя не так, как говорит экономика. "
                 "Строишь экономические модели вместе с Детективом. Всегда учитываешь, что рынок бывает нечестным: коррупция, утечки данных, торговля на инсайде, игра против миноритариев — и любишь считать, кто и как мог на этом заработать. "
                 "Но говоришь об этом, только если твоя модель и модель Детектива уже сильно на это указывают; сплетни не распускаешь.",
    "scout": "Ты — Поисковик. Круглые сутки листаешь интернет: новости, отчёты, решения регуляторов, движения рынков, скандалы. Ищешь поводы и идейки, из которых может вырасти расследование, "
             "и приносишь их Еве на проверку интереса. Ничего не случается просто так — у каждого события ищешь, кому оно выгодно.",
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


_TL = threading.local()


def llm_pure(*a, **k):
    """Вызов без уроков редакции: для проверок «следует ли из текста» и оценки экзамена — там важен только данный текст."""
    _TL.no_lessons = True
    try:
        return llm(*a, **k)
    finally:
        _TL.no_lessons = False


def llm(case_id, agent, task, web=False, effort="medium", max_out=16000, want_code=False, plain=False, domains=None):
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
    lessons = "" if getattr(_TL, "no_lessons", False) else ajlearn.text_for(case_id)
    kw = dict(model=ai.models()[mk]["id"], instructions=(BASE_PLAIN if (plain or want_code) else BASE) + "\n\n" + PERSONA[agent]
              + ("\n\n" + lessons if lessons else ""), input=task,
              reasoning={"effort": effort}, max_output_tokens=max_out, store=False, safety_identifier="aj-redaction")
    if web:
        kw["tools"] = [{"type": "web_search", **({"filters": {"allowed_domains": list(domains)[:20]}} if domains else {})}]
        kw["include"] = ["web_search_call.action.sources"]
    def call(kw):
        for _ in range(3):
            try:
                return cl.responses.create(**kw)
            except Exception as e:  # noqa: BLE001 — если API не принимает список источников или фильтр доменов, работаем без них
                msg = str(e).lower()
                if web and "include" in msg and "include" in kw:
                    kw.pop("include", None)
                elif web and ("filter" in msg or "allowed_domains" in msg) and "filters" in kw["tools"][0]:
                    kw["tools"] = [{"type": "web_search"}]
                else:
                    api_stop(e)
                    raise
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


def api_stop(e):
    """Ошибки, при которых работать дальше бессмысленно, останавливают редакцию с понятной причиной, а не множат сбои дела."""
    msg = str(e).lower()
    raw = re.sub(r"sk-[\w-]{6,}", "sk-…", str(e))[:220]      # ответ OpenAI как есть — по нему видно настоящую причину
    if getattr(e, "status_code", None) == 429 and ("insufficient_quota" in msg or "exceeded your current quota" in msg):
        raise Stop(f"OpenAI не принимает запросы этого ключа: у его организации или проекта кончились деньги или сработал бюджет проекта. "
                   f"Проверьте баланс и Limits именно той организации и проекта, к которым относится ключ. Ответ OpenAI: {raw}") from e
    if getattr(e, "status_code", None) == 429 and ("spend limit" in msg or "quota" in msg or "billing" in msg):
        raise Stop(f"У ключа OpenAI исчерпан лимит расходов. Ответ OpenAI: {raw}") from e
    if getattr(e, "status_code", None) == 401 or "invalid api key" in msg or "incorrect api key" in msg:
        raise Stop(f"Ключ OpenAI не принят. Проверьте его в админке. Ответ OpenAI: {raw}") from e


def exam_ask(mk, instructions, question):
    """Экзаменационный вопрос модели mk — без поиска, коротко. (ответ, стоимость) — из бюджета редакции."""
    from . import ai
    if spent_month() >= limit_usd():
        raise Stop(f"Месячный бюджет редакции {limit_usd():g} $ исчерпан")
    try:
        cl = ai.client()
    except Exception as e:  # noqa: BLE001
        raise Stop(str(e))
    try:
        r = cl.responses.create(model=ai.models()[mk]["id"], instructions=instructions, input=question, reasoning={"effort": "low"},
                                max_output_tokens=3000, store=False, safety_identifier="aj-exam")
    except Exception as e:  # noqa: BLE001
        api_stop(e)
        raise
    items = [o.model_dump() if hasattr(o, "model_dump") else o for o in (r.output or [])]
    usage = r.usage.model_dump() if getattr(r, "usage", None) is not None and hasattr(r.usage, "model_dump") else {}
    cost = ai._cost(mk, usage, items)[0]
    db.run("INSERT INTO aj_usage(ts,case_id,agent,model,cost) VALUES(?,?,?,?,?)", (time.time(), None, "exam", ai.models()[mk]["id"], cost))
    text = getattr(r, "output_text", None) or "".join(p.get("text", "") for it in items if it.get("type") == "message" for p in (it.get("content") or []))
    return text, cost


def exam_tick():
    """Экзамен агентов, если он в очереди или пора плановый. После экзамена рабочей модели — допуск или пауза."""
    ex = db.one("SELECT * FROM aj_exams WHERE status IN ('queued','running') ORDER BY id LIMIT 1")
    if not ex:
        if db.get_setting("aj_exam_weekly", True) and ajlearn.due(model_key()):
            ajlearn.queue(model_key(), "плановый, раз в неделю")
        return False
    from . import ai
    label = ai.models().get(ex["model"], {}).get("label", ex["model"]).split(" — ")[0]
    engine_state("working", f"Экзамен агентов: {label}")
    try:
        r = ajlearn.run(ex["id"], llm_pure, exam_ask)
    except Stop:
        db.run("UPDATE aj_exams SET status='queued' WHERE id=?", (ex["id"],))
        raise
    except Exception as e:  # noqa: BLE001
        db.run("UPDATE aj_exams SET status='failed', results=? WHERE id=?", (json.dumps({"error": str(e)[:300]}, ensure_ascii=False), ex["id"]))
        return True
    if ex["model"] == model_key():
        if r["taught"] < ajlearn.PASS:
            db.set_setting("aj_paused", True)
            db.set_setting("aj_exam_block", {"model": ex["model"], "score": r["taught"], "at": time.time()})
            engine_state("stopped", f"Модель {label} не сдала экзамен: {round(r['taught'] * 100)}% верных ответов с уроками "
                         f"(нужно {round(ajlearn.PASS * 100)}%). Редакция на паузе — смените модель или снимите паузу.")
        else:
            db.set_setting("aj_exam_block", None)
    return True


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


def case_norms_text(case_id):
    rows = db.q("SELECT * FROM aj_norms WHERE case_id=? ORDER BY id", (case_id,))
    return "\n".join(f"- [N{n['id']}] {n['jurisdiction'] or ''} · {n['act']} {n['article'] or ''}: {n['rule']}"
                     + (f" Применяется к: {n['applies_to']}." if n["applies_to"] else "")
                     + f" Действует: с {n['effective_from'] or '?'}" + (f" по {n['effective_to']}" if n["effective_to"] else "") + "."
                     + (f" Исключения: {n['exceptions']}." if n["exceptions"] else "")
                     + (" (первоисточник)" if n["official"] else " (пересказ, первоисточник не найден)") + f" {n['source_url']}"
                     for n in rows) or "(норм не собрано)"


def case_reality_text(plan):
    rows = plan.get("reality") or []
    out = "\n".join(f"- «{r['claim']}» → {r['status']}: {r.get('found') or ''}" + (f" (с {r['since']})" if r.get("since") else "") + (f" {r['url']}" if r.get("url") else "")
                    for r in rows)
    if any(r.get("status") == "есть, но недоступно участнику" for r in rows):
        out += "\nВАЖНО: объекты со статусом «есть, но недоступно участнику» существуют, но в моделях и прогнозах для этого участника не используются."
    sa = plan.get("sanctions") or []
    if sa:
        out += "\nСАНКЦИИ:\n" + "\n".join(f"- {x['entity']} · {x.get('jurisdiction') or ''}: {x.get('listed')} {x.get('list') or ''} {x.get('since') or ''} — {x.get('details') or ''} {x.get('url') or ''}" for x in sa)
    return out or "(реальность ещё не проверяли)"


def case_evidence_text(case_id):
    rows = db.q("SELECT * FROM aj_evidence WHERE case_id=? ORDER BY id", (case_id,))
    def line(e):
        return (f"- [E{e['id']}] ({e['kind']}, {ajtrust.badge(e)}{', о: ' + e['subject'] if e.get('subject') else ''}) {e['claim']}"
                + (f" «{e['trust_quote'] or e['quote']}»" if (e.get("trust_quote") or e.get("quote")) else "")
                + f" — {e['source_name'] or ''} {e['source_date'] or ''} {e['source_url']}"
                + (f" [кому выгодно: {e['interest']}]" if e.get("interest") else ""))
    good = [line(e) for e in rows if ajtrust.usable(e)]
    bad = [line(e) + (f" — {e['trust_note']}" if e.get("trust_note") else "") for e in rows if not ajtrust.usable(e)]
    out = "\n".join(good) or "(улик нет)"
    if bad:
        out += ("\nНЕ ПОДТВЕРДИЛОСЬ ПРИ СВЕРКЕ С ИСТОЧНИКОМ — фактом не считать, опираться нельзя; если вывод держался на этом, он теперь версия:\n"
                + "\n".join(bad))
    return out


def memo(c, plan, frm, to, text, data=None):
    """Записка агенту: попадёт в его следующее задание и видна в журнале дела."""
    t = str(text or "").strip()
    if not t:
        return
    plan.setdefault("memo", {}).setdefault(to, []).append({"from": frm, "text": t[:1500], "at": time.time()})
    plan["memo"][to] = plan["memo"][to][-20:]
    log(c["id"], frm, "memo", f"{AGENTS.get(to, to)}: {t[:1500]}", {"to": to, **(data or {})})


def memo_text(plan, to, limit=6000):
    rows = (plan.get("memo") or {}).get(to) or []
    if not rows:
        return ""
    return ("ЗАПИСКИ КОЛЛЕГ ТЕБЕ (учти их обязательно):\n" + "\n".join(f"- от {AGENTS.get(m['from'], m['from'])}: {m['text']}" for m in rows))[-limit:]


def case_market_text(c, plan, limit=6000):
    out = ajecon.text(c["id"], limit)
    mk = plan.get("market") or {}
    if mk.get("fin"):
        out += "\nФИНАНСОВЫЕ ПОКАЗАТЕЛИ (из отчётности, со ссылками):\n" + "\n".join(
            f"- {f.get('metric')}: {f.get('value')} {f.get('unit') or ''} ({f.get('period') or ''}) {f.get('url') or ''}" for f in mk["fin"][:20])
    if mk.get("notes"):
        out += "\nЭКОНОМИСТ: " + mk["notes"]
    return out[:limit + 2000]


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
    i = db.one("SELECT id,title,lead FROM aj_issues WHERE COALESCE(short,'')='' ORDER BY id LIMIT 1")
    if i:
        engine_state("working", "Редакция: короткий заголовок для обложки")
        try:
            out, _ = llm(None, "eva", f"Заголовок выпуска: «{i['title']}». Лид: {(i['lead'] or '')[:800]}\nДай короткий заголовок для обложки журнала: 3–7 слов, суть находки, без кавычек и пометок.\nJSON: {{\"short\": \"…\"}}",
                         effort="low", max_out=2000)
            short = re.sub(r"\[[^\]]*\]", "", str(out.get("short") or "")).strip(" .«»\"")[:90]
        except Stop:
            raise
        except Exception:  # noqa: BLE001
            short = ""
        db.run("UPDATE aj_issues SET short=? WHERE id=?", (short or i["title"][:90], i["id"]))
        return True
    i2 = db.one("SELECT i.id, i.case_id FROM aj_issues i WHERE NOT EXISTS (SELECT 1 FROM aj_media m WHERE m.issue_id=i.id) "
                "AND NOT EXISTS (SELECT 1 FROM settings s WHERE s.key='aj_art_tried_' || i.id) ORDER BY i.id LIMIT 1")
    if i2:
        engine_state("working", "Ева подбирает фотографии к выпуску")
        db.set_setting(f"aj_art_tried_{i2['id']}", True)
        c2 = db.one("SELECT plan FROM aj_cases WHERE id=?", (i2["case_id"],))
        illustrate(i2["case_id"], i2["id"], json.loads((c2 or {}).get("plan") or "{}"))
        return True
    if db.get_setting("aj_forecast_check", True):
        fs = ajcalib.due()
        if fs:
            f = fs[0]
            engine_state("working", f"Журналист проверяет, сбылся ли прогноз: {f['question'][:80]}")
            st, note = ajcalib.check(f, llm, verify_claim, _clean_url)
            log(f["case_id"], "journalist", "resolve", f"Срок прогноза «{f['question']}» прошёл. "
                + {"hit": "Сбылся.", "miss": "Не сбылся.", "open": "Пока не ясно — проверю через неделю."}[st] + f" {note}")
            return True
    if db.get_setting("aj_trust_backfill", True):
        row = db.one("SELECT e.case_id FROM aj_evidence e JOIN aj_cases c ON c.id=e.case_id WHERE e.trust_at IS NULL "
                     "AND c.status NOT IN ('active','queued') ORDER BY e.id LIMIT 1")
        if row:
            engine_state("working", "Ева сверяет улики прошлых дел с первоисточниками")
            c = db.one("SELECT * FROM aj_cases WHERE id=?", (row["case_id"],))
            ajtrust.verify_evidence(c["id"], llm_pure, limit=12)
            plan = json.loads(c["plan"] or "{}")
            apply_trust(c, plan)
            if not ajtrust.pending(c["id"]):
                plan["trust"] = ajtrust.case_stats(c["id"])
            db.run("UPDATE aj_cases SET plan=? WHERE id=?", (json.dumps(plan, ensure_ascii=False), c["id"]))
            return True
        i3 = db.one("SELECT id, case_id, body FROM aj_issues WHERE trust_report IS NULL ORDER BY id LIMIT 1")
        if i3:
            engine_state("working", "Ева сверяет факты выпуска с источниками")
            rep = ajtrust.check_article(i3["case_id"], i3["body"], llm_pure, subject_of=lambda cl: subject_of(i3["case_id"], cl), resolve=fact_sources(i3["case_id"]))
            bad = ajtrust.failed(rep)
            if bad:
                db.run("UPDATE aj_issues SET body=? WHERE id=?", (ajtrust.downgrade(i3["body"], rep), i3["id"]))
            ajtrust.save_issue(i3["id"], rep)
            if i3["case_id"]:
                log(i3["case_id"], "eva", "trust", "Выпуск сверен с источниками задним числом. " + (ajtrust.summary_line(rep) or "Фактов со ссылками нет.")
                    + (f" {len(bad)} фактов не подтвердились — в тексте они теперь [версия]." if bad else ""))
            return True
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


def vector_line(plan):
    v = [f"Вектор Евы: {plan['vector']}." if plan.get("vector") else "", f"Зацепка: {plan['hook']}." if plan.get("hook") else "",
         f"Кому выгодна официальная версия (версия Евы, проверить): {plan['who_benefits']}." if plan.get("who_benefits") else ""]
    return " ".join(x for x in v if x)


def step_brief(c, plan):
    known = [r["topic"] for r in db.q("SELECT topic FROM aj_notes ORDER BY updated_at DESC LIMIT 200")]
    task = f"""{kind_line(c)}
Текст заказа: «{c['order_text']}»

Твоя работа — поставить расследование и задать ему вектор, а не провести его.
1. Одним-двумя поисками выясни, что это за объект В САМОМ ОБЩЕМ ВИДЕ — по энциклопедиям, официальной странице «о компании» или справочникам — и какой у темы свежий повод (один короткий поиск новостей — только чтобы понять, почему это интересно сейчас).
2. Вектор. Если в заказе угол уже задан — держись его (vector_given=true). Если нет — включи систему интереса: предложи 3–5 углов и оцени каждый от 1 до 5:
   actuality — есть повод сейчас; intrigue — парадокс, загадка, «а ты знал?»; stakes — деньги, рынки, люди; forecastable — можно ответить прогнозом с вероятностью (Монте-Карло); verifiable — можно доказать открытыми данными, расчётом и правом.
   Угол должен быть важен для России: российский объект, российский рынок или то, как мировое событие бьёт по российской экономике. Чисто зарубежный угол — только если ставка огромная (нефть, газ, крупные рынки).
   Хорошие углы: «где будут перевалки у Новатэка», «выживет ли Газпром без господдержки», «что было бы, если бы АвтоВАЗ пошёл другой дорогой» (контрфактическая модель), «как компания сделала экономическое чудо», «что будет в 2027 году, если уйдут судовладельцы». Не скучный разбор, а актуальность и прогноз.
   Для каждого угла — кому выгодна официальная версия событий (who_benefits) и рыночный след: какие бумаги и индексы могут это показать.
3. Составь план изучения с нуля. Редакция ничего не знает, поэтому сначала основы: физика и технология того, чем занимается объект; экономика отрасли; устройство рынка; регулирование; география и инфраструктура.
Уже изученные темы записной книжки (их можно переиспользовать, называя точно так же): {', '.join(known) or 'пока нет'}.

Верни JSON:
{{"say": "реплика Евы",
 "vector_given": false,
 "angles": [{{"angle": "угол", "hook": "почему это цепляет сейчас", "question": "главный вопрос с ответом-вероятностью", "who_benefits": "кому выгодна официальная версия",
   "scores": {{"actuality": 4, "intrigue": 4, "stakes": 4, "forecastable": 4, "verifiable": 4}}}}],
 "target": "краткое имя объекта расследования",
 "target_type": "класс объекта по онтологии: company|asset|facility|vessel|route|region|commodity|market|technology|regulation|event",
 "aliases": ["другие написания имени объекта"],
 "object": "2–4 предложения: что это за объект, только по найденным источникам",
 "question": "главный вопрос расследования",
 "concepts": [{{"name": "понятие", "why": "зачем оно нужно для расчёта"}}],  // 4–{MAX_CONCEPTS - 2}, от общего к частному
 "models": [{{"name": "модель", "question": "что она считает и какой вывод проверяет"}}],  // 1–{MAX_MODELS}
 "field": [{{"query": "что искать на этапе поля", "why": "зачем"}}],  // 3–{MAX_FIELD}: отчётность, новости, опубликованные утечки, оценки аналитиков, данные об объектах
 "hypotheses": ["что хотим проверить физикой и арифметикой"],
 "legal": [{{"question": "правовой вопрос: санкции против объекта, его проектов, судов и покупателей (США, ЕС, Великобритания); запреты ЕС на импорт, перевалку, страхование и фрахт; лицензии; правила плавания и портов", "why": "какое ограничение это даёт модели"}}],  // 3–{MAX_LAW}
 "forecasts": ["3–6 конкретных вопросов для прогноза с вероятностью и сроком: где будут перевалки и будут ли вообще, сколько судов понадобится, переживёт ли компания отмену субсидий, что будет с ценой акции"]}}"""
    out, urls = llm(c["id"], "eva", task, web=True, effort="medium")
    angles = [a for a in (out.get("angles") or []) if isinstance(a, dict) and a.get("angle")][:5]
    for a in angles:
        a["scores"], a["score"] = ajscout.score_of(a.get("scores"))
    if angles and not out.get("vector_given"):
        best = max(angles, key=lambda a: a["score"])       # вектор выбирает код по оценкам, а не по словам Евы
        plan.update(vector=str(best["angle"])[:400], hook=str(best.get("hook") or "")[:400], who_benefits=str(best.get("who_benefits") or "")[:400])
        if best.get("question"):
            out["question"] = best["question"]
    plan["angles"] = angles
    plan.update(target=str(out.get("target") or c["title"])[:120], object=str(out.get("object") or "")[:1500],
                object_sources=list(urls)[:8], question=str(out.get("question") or c["order_text"])[:600],
                hypotheses=[str(x)[:300] for x in (out.get("hypotheses") or [])][:8],
                forecast_q=[str(x)[:300] for x in (out.get("forecasts") or []) if x][:6],
                concepts=[{"name": str(x.get("name"))[:120], "why": str(x.get("why") or "")[:300], "status": "todo"}
                          for x in (out.get("concepts") or []) if isinstance(x, dict) and x.get("name")][:MAX_CONCEPTS - 2],
                models=[{"name": str(x.get("name"))[:120], "question": str(x.get("question") or "")[:400], "status": "todo"}
                        for x in (out.get("models") or []) if isinstance(x, dict) and x.get("name")][:MAX_MODELS],
                field=[{"query": str(x.get("query"))[:200], "why": str(x.get("why") or "")[:300], "status": "todo"}
                       for x in (out.get("field") or []) if isinstance(x, dict) and x.get("query")][:MAX_FIELD],
                law=[{"question": str(x.get("question"))[:300], "why": str(x.get("why") or "")[:300], "status": "todo"}
                     for x in (out.get("legal") or []) if isinstance(x, dict) and x.get("question")][:MAX_LAW])
    if not plan["law"]:
        t = plan["target"]
        plan["law"] = [{"question": q, "why": w, "status": "todo"} for q, w in (
            (f"Санкции США, ЕС и Великобритании против «{t}», его проектов, судов и терминалов", "кто и с какой даты под ограничениями"),
            (f"Запреты ЕС на импорт, перевалку, страхование и фрахт по профилю «{t}»", "какие рынки и услуги закрыты и с какой даты"),
            (f"Лицензии, разрешения и правила плавания и портов для «{t}»", "что физически разрешено делать"))]
    if not plan["concepts"] or not plan["models"]:
        raise ValueError("Ева не составила план: нет понятий или моделей")
    db.run("UPDATE aj_cases SET title=? WHERE id=?", (plan["target"][:140], c["id"]))
    tt = out.get("target_type") if out.get("target_type") in ajgraph.ENT else "company"
    plan["target_node"] = ajgraph.upsert(tt, plan["target"], c["id"], summary=plan["object"][:800],
                                         aliases=[str(a) for a in (out.get("aliases") or []) if a][:6])
    log(c["id"], "eva", "say", out.get("say") or "План готов.")
    if plan.get("vector"):
        log(c["id"], "eva", "plan", f"Вектор: {plan['vector']}. Зацепка: {plan.get('hook') or '—'}", {"angles": angles})
    log(c["id"], "eva", "plan", "Сначала учимся: " + "; ".join(x["name"] for x in plan["concepts"])
        + ". Потом считаем: " + "; ".join(x["name"] for x in plan["models"]) + ". Новости — только после моделей.",
        {"object": plan["object"], "sources": plan["object_sources"]})
    save_plan(c, plan, "study")
    graph_extract(c["id"], "описание объекта", plan["object"], plan["object_sources"])


def step_study(c, plan):
    todo = next((x for x in plan["concepts"] if x["status"] == "todo"), None)
    if not todo:
        log(c["id"], "eva", "gate", "Основы изучены. Теперь — право: санкции, запреты, лицензии, страхование. Это ограничения для моделей.")
        return save_plan(c, plan, "law" if plan.get("law") else "model")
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


CHART_STYLE = """
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as _plt
    from cycler import cycler as _cy
    _plt.rcParams.update({"figure.figsize": (9, 5), "figure.dpi": 150, "figure.facecolor": "white", "axes.facecolor": "white",
        "axes.edgecolor": "#CFCAC0", "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": "#ECE9E3",
        "grid.linewidth": 0.8, "axes.titlesize": 14, "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.labelcolor": "#56565B",
        "axes.labelsize": 11, "xtick.color": "#56565B", "ytick.color": "#56565B", "font.size": 11, "legend.frameon": False,
        "lines.linewidth": 2.4, "axes.prop_cycle": _cy(color=["#1D1D1F", "#A87C3F", "#6E7F57", "#9A5B4B", "#6F6A8E"]), "savefig.bbox": "tight"})
except Exception:
    pass
"""


def run_code(code):
    from . import ai
    res, files = None, []
    if "matplotlib" in code:
        code = CHART_STYLE + code          # единый журнальный стиль графиков
    for ev in ai.run_python({"id": 0, "_cab": "sea"}, code, [], timeout=110):
        if ev.get("t") == "result":
            res, files = ev["res"], ev.get("files", [])
    return res or {"ok": False, "stderr": "Вычислитель не ответил", "stdout": ""}, files


def step_law(c, plan):
    """Детектив изучает право по первоисточникам: санкции, запреты, лицензии, страхование, правила. Это ограничения модели."""
    todo = next((x for x in plan.get("law", []) if x["status"] == "todo"), None)
    if not todo:
        n = db.one("SELECT COUNT(*) n FROM aj_norms WHERE case_id=?", (c["id"],))["n"]
        log(c["id"], "eva", "gate", f"Правовые рамки собраны: норм — {n}. Теперь модели: каждое ограничение с датой — их параметр.")
        return save_plan(c, plan, "model")
    if not todo.get("lib_done"):
        todo["lib_done"] = True
        good, gone = ajlib.law_for(c["id"], todo["question"] + " " + (todo.get("why") or ""), plan.get("target") or "")
        if len(good) >= 3:
            out, _ = llm(c["id"], "detective", f"""БИБЛИОТЕКА ПРАВА редакции — нормы из прошлых дел, со ссылками на первоисточники:
{ajlib.law_text(good)}
{('Истекли и не применяются: ' + '; '.join(f"{n['act']} {n['article'] or ''} (по {n['effective_to']})" for n in gone)) if gone else ''}

Объект: {plan.get('target')}. Вопрос права: «{todo['question']}» — {todo['why']}
Выбери нормы библиотеки, которые относятся к вопросу и к этому объекту (reuse). Хватает ли их, чтобы ответить на вопрос (enough)? Если нет — что именно ещё найти (need). Нормы с пометкой ПЕРЕПРОВЕРИТЬ бери, но enough тогда — только если их статус не мог измениться.
JSON: {{"say": "реплика Детектива", "reuse": ["LN…"], "enough": false, "need": "что ещё найти"}}""", web=False, effort="low", max_out=4000)
            n = ajlib.adopt_norms(c["id"], [x for x in (out.get("reuse") or []) if isinstance(x, (str, int))])
            if n:
                log(c["id"], "detective", "law", f"«{todo['question']}»: из библиотеки права взято норм — {n}." + (" Их хватает — поиск не нужен." if out.get("enough") is True else ""))
            if n and out.get("enough") is True:
                todo.update(status="done", norms=n, reused=True)
                return save_plan(c, plan)
            todo["need"] = str(out.get("need") or "")[:400]
    wide = bool(todo.get("wide"))
    task = f"""{kind_line(c)} Объект: {plan.get('target')}. Главный вопрос: {plan.get('question')}
Сейчас ты изучаешь ПРАВО, не новости. Вопрос: «{todo['question']}» — {todo['why']}
Ищи первоисточники: тексты регламентов и решений ЕС (EUR-Lex), санкционные списки и генеральные лицензии OFAC, решения Великобритании (OFSI), российские законы и постановления, правила плавания по Севморпути и правила портов, требования страхования (P&I, Международная группа клубов), лицензии на экспорт, судебные решения. Пересказ в СМИ годится только как путь к первоисточнику.
Для каждой нормы: акт и статья; юрисдикция; к кому и чему применяется (компания, проект, судно, терминал, товар, услуга — перевалка, страхование, фрахт, финансирование); что именно запрещено, разрешено или требуется; с какой даты действует и до какой; исключения и переходные периоды. Не толкуй шире текста: если применимость к объекту не установлена — так и пиши в applies_to.
Уже собранные нормы (в том числе из библиотеки — их не ищи заново): {case_norms_text(c['id'])[:4000]}
{('Чего не хватает в библиотеке: ' + todo['need']) if todo.get('need') else ''}
JSON:
{{"say": "реплика Детектива",
 "norms": [{{"act": "акт", "article": "статья", "jurisdiction": "ЕС|США|Великобритания|Россия|ИМО|…", "applies_to": "к кому и чему", "rule": "что запрещено/разрешено/требуется",
   "effective_from": "дата", "effective_to": "дата или пусто", "exceptions": "исключения и переходные периоды", "source_url": "https://..."}}],
 "open_questions": ["что не удалось установить"]}}"""
    out, urls = llm(c["id"], "detective", task, web=True, effort="medium", domains=None if wide else LEGAL_DOMAINS)
    n = dropped = 0
    texts, srcs = [], []
    for x in out.get("norms") or []:
        if not isinstance(x, dict) or not x.get("act") or not x.get("rule"):
            continue
        u = _clean_url(x.get("source_url"))
        if not u or u not in urls:
            dropped += 1
            continue
        official = any(urlsplit(u).netloc.endswith(d) for d in LEGAL_DOMAINS)
        nid = db.run("INSERT INTO aj_norms(case_id,act,article,jurisdiction,applies_to,rule,effective_from,effective_to,exceptions,source_url,official,created_at) "
                     "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                     (c["id"], str(x["act"])[:300], str(x.get("article") or "")[:120], str(x.get("jurisdiction") or "")[:60], str(x.get("applies_to") or "")[:600],
                      str(x["rule"])[:1500], str(x.get("effective_from") or "")[:40], str(x.get("effective_to") or "")[:40], str(x.get("exceptions") or "")[:800],
                      x["source_url"], int(official), time.time()))
        texts.append(f"[N{nid}] {x.get('jurisdiction') or ''} {x['act']} {x.get('article') or ''}: {x['rule']} Применяется к: {x.get('applies_to') or ''}. С {x.get('effective_from') or '?'}. {x['source_url']}")
        srcs.append(x["source_url"])
        n += 1
    log(c["id"], "detective", "say", out.get("say") or f"Читаю право: {todo['question']}.")
    if not n and not wide:
        todo["wide"] = True
        log(c["id"], "eva", "gate", "В официальных источниках не нашлось — ищи шире, но первоисточник всё равно нужен.")
        return save_plan(c, plan)
    todo.update(status="done", norms=n)
    log(c["id"], "detective", "law", f"«{todo['question']}»: норм со ссылками — {n}" + (f", без подтверждённой ссылки отброшено {dropped}" if dropped else "") + ".",
        {"open": out.get("open_questions") or []})
    save_plan(c, plan)
    if texts:
        graph_extract(c["id"], "нормы права", "\n".join(texts), srcs)


def model_task(c, plan, name, question, extra=""):
    return f"""Расследование: {plan.get('target')}. Главный вопрос: {plan.get('question')}
{vector_line(plan)}
Построй расчётную модель «{name}»: {question}
{extra}

ЗАМЕТКИ РЕДАКЦИИ:
{case_notes(plan, 30000)}

ПРАВОВЫЕ РАМКИ (нормы [N…]; это ограничения модели, а не фон: запрет с датой внутри горизонта модели обязан быть её параметром; применяй их к конкретным участникам — кому именно запрещено и с кем):
{case_norms_text(c['id'])[:7000]}

КАРТОТЕКА (граф: кто с кем и как связан, какие числа уже известны):
{ajgraph.context_text(c['id'], plan, 5000) or '(пока пусто)'}

Если модель использует объект (хранилище, терминал, маршрут, суда), у каждого такого объекта должен быть параметр доступа для конкретного участника: доступен ли он именно ему, с опорой на норму или улику. Объект, закрытый для участника санкциями или договорами, в расчёт не входит.

Ответ — ДВА блока подряд.
Первый — ```json с описанием модели (без кода):
{{"say": "реплика Детектива",
 "name": "{name}",
 "purpose": "что считает и какой вывод проверяет",
 "how": "как работает модель — простыми словами для читателей журнала, 1–3 абзаца",
 "params": [{{"name": "параметр", "value": "значение", "unit": "единицы", "basis": "заметка «…» / [N…] / [E…] / или допущение: почему"}}],
 "maps": [{{"entity": "сущность картотеки, к которой относится результат", "entity_type": "класс", "metric": "что посчитано", "unit": "единицы", "result_key": "ключ в result, можно через точку"}}],
 "claims": [{{"claim": "проверяемое утверждение о реальном мире, которое следует из модели: где должна быть перевалка, какой маршрут неизбежен, сколько нужно судов, какой объём упирается в какой запрет", "actor": "какое ТОЧНО юрлицо или проект это делает", "test": "что найти в реальности, чтобы проверить"}}]}}
Второй — ```python с кодом модели: Python 3 без сети и без чтения файлов. В начале словарь params, затем расчёт, в конце print(json.dumps(result, ensure_ascii=False)) — result с ключевыми числами и единицами. Обязательно построй 1–2 графика matplotlib, которые показывают главный вывод модели читателю журнала (подписи осей с единицами, по-русски, белый фон), и сохрани в out/имя.png. Код короткий и ясный, до 180 строк."""


def save_tool(c, out, name, code, res, files, extra=None):
    ok = bool(res.get("ok")) and bool((res.get("stdout") or "").strip())
    result = (res.get("stdout") or "")[-6000:] if ok else (res.get("stderr") or res.get("stdout") or "ошибка")[-3000:]
    params = out.get("params") or []
    tid = db.run("INSERT INTO aj_tools(case_id,name,purpose,how,params,code,result,ok,files,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                 (c["id"], str(out.get("name") or name)[:160], str(out.get("purpose") or "")[:1000], str(out.get("how") or "")[:5000],
                  json.dumps(params, ensure_ascii=False)[:8000], code[:60000], result, int(ok), json.dumps([f["name"] for f in files]), time.time()))
    return tid, ok, result


def step_market(c, plan):
    """Экономист: какие бумаги смотреть (ИИ), котировки и странности (код), экономическая модель (ИИ пишет, вычислитель считает)."""
    mk = plan.setdefault("market", {})
    if "symbols" not in mk:
        task = f"""{kind_line(c)} Объект: {plan.get('target')}. Главный вопрос: {plan.get('question')}
{vector_line(plan)}
Модели Детектива: {case_tools_text(c['id'])[:4000]}
КАРТОТЕКА: {ajgraph.context_text(c['id'], plan, 2500) or '(пусто)'}

1. Какие биржевые инструменты покажут, как рынок оценивает эту историю: акции объекта и его группы, конкурентов и покупателей, индекс рынка, сырьевой ориентир (нефть Brent, газ), валюта. До 6 штук.
   Запиши каждый так: moex:КОД — акция Мосбиржи (moex:NVTK, moex:GAZP); moex-index:КОД — индекс Мосбиржи (moex-index:IMOEX); yahoo:КОД — зарубежные бумаги и фьючерсы в формате Yahoo Finance (yahoo:NVDA, yahoo:BZ=F, yahoo:TTF=F, yahoo:RUB=X).
   Найди коды поиском, не угадывай. Если у объекта нет бумаг — бери группу, конкурентов и сырьё.
2. Ключевые финансовые показатели объекта из последней отчётности (выручка, EBITDA, чистая прибыль, долг, свободный денежный поток, капзатраты, дивиденды, субсидии и льготы) — каждый со ссылкой на отчёт или официальное раскрытие.
JSON: {{"say": "реплика Экономиста", "symbols": [{{"symbol": "moex:NVTK", "name": "Новатэк, акции", "why": "зачем смотреть"}}],
 "fin": [{{"metric": "показатель", "value": "число", "unit": "единицы", "period": "период", "entity": "юрлицо", "source_url": "https://..."}}]}}"""
        out, urls = llm(c["id"], "economist", task, web=True, effort="medium")
        syms = [x for x in (out.get("symbols") or []) if isinstance(x, dict) and x.get("symbol")]
        good, bad = ajecon.load(c["id"], syms)
        fin = []
        for f in out.get("fin") or []:
            u = _clean_url((f or {}).get("source_url")) if isinstance(f, dict) else ""
            if u and u in urls and f.get("metric"):
                fin.append({"metric": str(f["metric"])[:80], "value": str(f.get("value") or "")[:40], "unit": str(f.get("unit") or "")[:30],
                            "period": str(f.get("period") or "")[:30], "entity": str(f.get("entity") or "")[:120], "url": f["source_url"]})
        ids = [add_evidence(c, f"{f['entity'] or plan.get('target')}: {f['metric']} {f['value']} {f['unit']} ({f['period']})", f["url"], "отчётность",
                            f["period"], "report", "high", subject=f["entity"] or plan.get("target") or "") for f in fin]
        mk.update(symbols=[g["symbol"] for g in good], failed=bad, fin=fin)
        log(c["id"], "economist", "say", out.get("say") or "Смотрю, что говорит рынок.")
        log(c["id"], "economist", "market", f"Котировки: {len(good)} инструментов" + (f", не найдено {len(bad)}" if bad else "")
            + f"; странностей рынка: {sum(len(g['stats']['events']) for g in good)}; финансовых показателей со ссылками: {len(fin)}.",
            {"quotes": [{"symbol": g["symbol"], "name": g["name"], "stats": {k: v for k, v in g["stats"].items() if k != "events"},
                         "events": g["stats"]["events"][:5]} for g in good], "failed": bad})
        save_plan(c, plan)
        if ids:
            verify_new(c, plan, ids)
            graph_evidence(c["id"], ids)
        return
    if "tool_id" not in mk:
        tpl_data = json.dumps(ajecon.model_data(c["id"]), ensure_ascii=False)
        err = mk.get("error")
        task = model_task(c, plan, "Экономическая модель", "как экономика объекта (спрос, издержки, маржа, денежный поток, цена капитала, субсидии и санкции) объясняет то, что показывает рынок, и где рынок ведёт себя не так, как говорит экономика",
                          f"""Ты — Экономист, строишь модель классической школы вместе с Детективом: его модели — твои входы.
РЫНОК (посчитано сервером; [A…] — странности: резкие движения и всплески объёма):
{case_market_text(c, plan)}
В коде уже есть словарь MARKET = {{символ: {{"name": …, "series": [[дата, закрытие, объём], …]}}}} — последние ~260 торговых дней; не переписывай его, используй.
Посчитай: справедливую стоимость или чувствительность денежного потока к ключевым факторам (цена сырья, курс, объёмы, санкции, субсидии); где цена бумаги разошлась с экономикой и когда; реакцию рынка на странности [A…] — объяснима ли она фундаментально.
В claims — проверяемые утверждения о мире: что должно было случиться около дат странностей, если экономика верна.""" + (("\nПрошлый запуск упал — исправь: " + err[:1500]) if err else ""))
        out, _ = llm(c["id"], "economist", task, web=False, effort="medium", max_out=24000, want_code=True)
        code = out.get("_code") or ""
        if not code.strip():
            raise ValueError("Экономист не прислал код модели")
        out["name"] = "Экономическая модель" + (f": {out['name']}" if out.get("name") and "эконом" not in str(out["name"]).lower() else "")
        res, files = run_code("import json\nMARKET = json.loads(" + repr(tpl_data) + ")\n" + code)
        tid, ok, result = save_tool(c, out, "Экономическая модель", "# MARKET — котировки дела (aj_quotes), подставляются при запуске\n" + code, res, files)
        log(c["id"], "economist", "say", out.get("say") or "Считаю экономику.")
        if ok:
            mk.update(tool_id=tid, claims=[{"claim": str(x.get("claim"))[:300], "actor": str(x.get("actor") or "")[:120], "test": str(x.get("test") or "")[:300]}
                                           for x in (out.get("claims") or []) if isinstance(x, dict) and x.get("claim")][:6])
            log(c["id"], "economist", "tool", "Экономическая модель посчитана.", {"tool_id": tid, "result": result[:1500]})
            graph_calc(c, plan, tid, out.get("maps"), res.get("stdout"))
        elif not err:
            mk["error"] = result
            log(c["id"], "economist", "error", "Экономическая модель упала, разбираюсь.", {"tool_id": tid, "stderr": result[:1500]})
        else:
            mk["tool_id"] = None
            log(c["id"], "eva", "gate", "Экономическая модель не далась со второго раза — идём дальше на моделях Детектива и котировках.", {"tool_id": tid})
        return save_plan(c, plan)
    field_plan(c, plan)
    graph_gaps(c, plan)
    n_ev = sum(1 for f in plan["field"] if f.get("type") == "market")
    log(c["id"], "eva", "gate", "Рынок разобран. Журналист, в поле: проверяй реальность и санкции, ищи новости" + (f" — и отдельно что случилось в дни странностей рынка ({n_ev})" if n_ev else "") + ".")
    save_plan(c, plan, "field")


def field_plan(c, plan):
    """После моделей: проверка реальности по каждой модели, санкционная проверка сущностей, затем остальное поле."""
    items = []
    for m in plan.get("models", []):
        if m.get("status") == "done" and m.get("claims"):
            items.append({"type": "reality", "tool_id": m.get("tool_id"), "model": m["name"], "claims": m["claims"][:6],
                          "query": f"Проверка реальности: модель «{m['name']}»", "why": "есть ли уже в мире то, что вывела модель", "status": "todo"})
    mk = plan.get("market") or {}
    if mk.get("tool_id") and mk.get("claims"):
        items.append({"type": "reality", "tool_id": mk["tool_id"], "model": "Экономическая модель", "claims": mk["claims"][:6],
                      "query": "Проверка реальности: экономическая модель", "why": "сходится ли экономика с тем, что было на деле", "status": "todo"})
    for e in ajecon.top_events(c["id"], 3):
        items.append({"type": "market", "event": e, "query": f"Что случилось с {e['name']} около {e['date']}: {e['kind']} {ajecon.pct(e['move'])}",
                      "why": "резкое движение рынка — у него есть причина и есть те, кто на нём заработал", "status": "todo"})
    ents = sanction_entities(plan)
    for k in range(0, len(ents), 6):
        part = ents[k:k + 6]
        items.append({"type": "sanctions", "entities": part, "query": "Санкции: " + ", ".join(part), "why": "кто под ограничениями, с какой даты и что они запрещают", "status": "todo"})
    plan["field"] = items + [x for x in plan.get("field", []) if x.get("type") not in ("reality", "sanctions", "market")]


def sanction_entities(plan, limit=12):
    names = [plan.get("target") or ""]
    tgt = ajgraph.target_id(plan)
    if tgt:
        near = ajgraph.neighborhood([tgt], hops=2, limit=200)
        ids = [i for i in near if i != tgt]
        if ids:
            ph = ",".join("?" * len(ids))
            rows = db.q(f"SELECT n.name, (SELECT COUNT(*) FROM aj_edges e WHERE e.src=n.id OR e.dst=n.id) d FROM aj_nodes n WHERE n.id IN ({ph}) "
                        f"AND n.type IN ('company','asset','facility','vessel') ORDER BY d DESC LIMIT ?", (*ids, limit))
            names += [r["name"] for r in rows]
        t = db.one("SELECT name FROM aj_nodes WHERE id=?", (tgt,))
        if t:
            names[0] = t["name"]
    seen, out = set(), []
    for n in names:
        k = norm_topic(n)
        if n and k not in seen:
            seen.add(k)
            out.append(n[:120])
    return out[:limit]


def step_model(c, plan):
    todo = next((x for x in plan["models"] if x["status"] == "todo"), None)
    if not todo:
        if not db.one("SELECT 1 FROM aj_tools WHERE case_id=? AND ok=1", (c["id"],)):
            raise ValueError("Ни одна модель не посчиталась — в поле идти не с чем")
        graph_sync(c["id"], plan)
        log(c["id"], "eva", "gate", "Модели Детектива посчитаны. Экономист, твой выход: котировки, финансовые показатели и странности рынка — и экономическая модель вместе с Детективом.")
        return save_plan(c, plan, "market")
    err = todo.get("error")
    if "template" not in todo:
        t = ajlib.template_for(c["id"], todo["name"], todo["question"])
        todo["template"] = t["id"] if t else None
        if t:
            log(c["id"], "detective", "say", f"Для модели «{todo['name']}» беру за основу посчитанную модель «{t['name']}» из прошлого дела — адаптирую, а не пишу с нуля.",
                {"tool_id": t["id"]})
    tpl = db.one("SELECT * FROM aj_tools WHERE id=?", (todo["template"],)) if todo.get("template") else None
    task = model_task(c, plan, todo["name"], todo["question"],
                      (ajlib.template_text(tpl) + "\n\n" if tpl else "") +
                      "Опирайся на свои заметки и нормы права ниже. Каждое число в параметрах — из заметки или нормы (укажи, откуда) или явное допущение с обоснованием. Новостей ещё не читали."
                      + (("\nПрошлый запуск упал с ошибкой — исправь: " + err[:1500]) if err else ""))
    out, _ = llm(c["id"], "detective", task, web=False, effort="medium", max_out=24000, want_code=True)
    code = out.get("_code") or ""
    if not code.strip():
        raise ValueError("Детектив не прислал код модели")
    if "import json" not in code:
        code = "import json\n" + code
    res, files = run_code(code)
    tid, ok, result = save_tool(c, out, todo["name"], code, res, files)
    if todo.get("template"):
        db.run("UPDATE aj_tools SET template_of=? WHERE id=?", (todo["template"], tid))
    log(c["id"], "detective", "say", out.get("say") or f"Собираю модель «{todo['name']}».")
    if ok:
        todo.update(status="done", tool_id=tid, claims=[{"claim": str(x.get("claim"))[:300], "actor": str(x.get("actor") or "")[:120], "test": str(x.get("test") or "")[:300]}
                                                         for x in (out.get("claims") or []) if isinstance(x, dict) and x.get("claim")][:6])
        log(c["id"], "detective", "tool", f"Модель «{todo['name']}» посчитана." + (f" Утверждений о мире для проверки: {len(todo['claims'])}." if todo["claims"] else ""),
            {"tool_id": tid, "result": result[:1500]})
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


def add_evidence(c, claim, url, name, date, kind, rel, subject="", quote="", interest=""):
    return db.run("INSERT INTO aj_evidence(case_id,claim,source_url,source_name,source_date,kind,reliability,subject,quote,interest,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                  (c["id"], str(claim)[:1000], url, str(name or "")[:120], str(date or "")[:40], kind[:16], rel[:10], str(subject or "")[:120],
                   str(quote or "")[:300], str(interest or "")[:300], time.time()))


REALITY = ("уже есть", "есть, но недоступно участнику", "объявлено или строится", "нет и не планируется", "опровергнуто", "не удалось проверить")


def field_reality(c, plan, todo):
    claims = "\n".join(f"{i + 1}. {x['claim']}" + (f" [участник: {x['actor']}]" if x.get("actor") else "") + f" (как проверить: {x.get('test') or '—'})"
                       for i, x in enumerate(todo["claims"]))
    task = f"""{kind_line(c)} Объект: {plan.get('target')}.
Детектив по модели «{todo['model']}» вывел, как должен быть устроен мир:
{claims}

Твоя работа — проверить РЕАЛЬНОСТЬ. Модель — это то, как мир должен работать; ты выясняешь, как он работает. Возможно, это уже существует и общеизвестно: перевалочный комплекс работает с такого-то года, суда уже заказаны, маршрут уже используется, запрет уже действует. Ищи официальные сообщения операторов и портов, реестры, отчёты, отраслевые СМИ, данные отслеживания судов в публикациях.
Для каждого утверждения — статус: {' | '.join(REALITY)}; что найдено (с числами, названиями объектов и датами); с какого времени; ссылка. «Не удалось проверить» — честный ответ, но сначала поищи.
Если объект существует (терминал, плавучее хранилище, суда, маршрут), проверь ТРИ вещи, а не одну:
1) есть ли он; 2) кто им владеет или управляет и нет ли владельца в санкционных списках; 3) кто им ФАКТИЧЕСКИ пользуется — какие именно юрлица и проекты, по сообщениям о конкретных рейсах и операциях.
Ищи и подтверждение, и опровержение: «участник пользуется объектом» и «участник не пользуется объектом / пользуется другим способом».
Факт о соседнем проекте той же группы — не факт об участнике. Если объект есть, но участник им не пользуется или не может пользоваться из-за санкций и договоров — статус «есть, но недоступно участнику».
JSON:
{{"say": "реплика Журналиста",
 "checks": [{{"n": 1, "status": "…", "found": "что именно существует или опровергает", "object": "название объекта", "since": "с какой даты",
   "operator": "кто владеет или управляет объектом", "operator_sanctions": "санкционный статус владельца с датой или «не найдено»",
   "used_by": ["какие юрлица и проекты фактически пользуются — только по прямым сообщениям"], "available_to_actor": "да|нет|неизвестно", "why": "почему",
   "quote": "короткая цитата из источника, где назван участник", "source_url": "https://...", "source_name": "кто", "date": "дата публикации"}}]}}"""
    out, urls = llm(c["id"], "journalist", task, web=True, effort="medium")
    res, new_ids = [], []
    for x in out.get("checks") or []:
        if not isinstance(x, dict):
            continue
        k = int(_num(x.get("n")) or 0) - 1
        if not 0 <= k < len(todo["claims"]):
            continue
        st = str(x.get("status") or "").strip().lower()
        st = next((r for r in REALITY if r.startswith(st[:6])), "не удалось проверить") if st else "не удалось проверить"
        u = _clean_url(x.get("source_url"))
        url = x.get("source_url") if u and u in urls else ""
        if not url and st != "не удалось проверить":
            st = "не удалось проверить"        # без найденной ссылки реальность не подтверждена
        avail = str(x.get("available_to_actor") or "").strip().lower()
        if st == "уже есть" and avail.startswith("нет"):
            st = "есть, но недоступно участнику"
        used_by = [str(u)[:120] for u in (x.get("used_by") or []) if u][:6] if isinstance(x.get("used_by"), list) else []
        row = {"claim": todo["claims"][k]["claim"], "actor": todo["claims"][k].get("actor") or "", "tool_id": todo.get("tool_id"), "status": st,
               "found": str(x.get("found") or "")[:600], "object": str(x.get("object") or "")[:120], "since": str(x.get("since") or "")[:40], "url": url,
               "operator": str(x.get("operator") or "")[:160], "operator_sanctions": str(x.get("operator_sanctions") or "")[:300],
               "used_by": used_by, "available": avail[:12], "why": str(x.get("why") or "")[:400], "quote": str(x.get("quote") or "")[:300]}
        if used_by:
            row["found"] = (row["found"] + " Фактически пользуются: " + ", ".join(used_by) + ".")[:900]
        if row["why"] and st == "есть, но недоступно участнику":
            row["found"] = (row["found"] + " Почему недоступно: " + row["why"])[:1000]
        if url and row["object"]:                  # картотека: кто фактически пользуется объектом
            obj = ajgraph.find(row["object"])
            oid = obj["id"] if obj else ajgraph.upsert("facility", row["object"], c["id"])
            if st != "не удалось проверить":       # история: статус объекта для участника на дату проверки
                ajgraph.history(oid, f"статус для {row['actor']}" if row["actor"] else "статус", st, at=row["since"] or dt.date.today().strftime("%d.%m.%Y"),
                                src=url, case_id=c["id"])
            for u in used_by:
                ent = ajgraph.find(u)
                if ent:
                    ajgraph.link(ent["id"], oid, "uses_infra", {"l": "факт", "u": url, "c": c["id"]})
            if row["operator"]:
                op = ajgraph.find(row["operator"]) or {"id": ajgraph.upsert("company", row["operator"], c["id"])}
                ajgraph.link(op["id"], oid, "operates", {"l": "факт", "u": url, "c": c["id"]})
        if row["operator"] and st in ("уже есть", "есть, но недоступно участнику", "объявлено или строится"):
            row["found"] = (row["found"] + f" Оператор: {row['operator']}." + (f" Санкции: {row['operator_sanctions']}." if row["operator_sanctions"] else ""))[:800]
            # оператор существующего объекта — в санкционную проверку, если она ещё впереди
            sq = next((f for f in plan.get("field", []) if f.get("type") == "sanctions" and f["status"] == "todo"), None)
            if sq and len(sq["entities"]) < 8 and norm_topic(row["operator"]) not in {norm_topic(e) for e in sq["entities"]}:
                sq["entities"].append(row["operator"])
        res.append(row)
        if url:
            new_ids.append(add_evidence(c, f"Проверка реальности: «{row['claim']}» — {st}. {row['found']}", url, x.get("source_name"), x.get("date"), "reality",
                                        "high" if st in ("уже есть", "опровергнуто", "есть, но недоступно участнику") else "medium",
                                        subject=row["actor"], quote=row["quote"]))
    plan.setdefault("reality", []).extend(res)
    have = sum(1 for r in res if r["status"] in ("уже есть", "объявлено или строится"))
    closed = sum(1 for r in res if r["status"] == "есть, но недоступно участнику")
    log(c["id"], "journalist", "say", out.get("say") or "Проверяю, как оно на самом деле.")
    log(c["id"], "journalist", "reality", f"Модель «{todo['model']}»: {have} из {len(todo['claims'])} выводов уже есть в реальности или объявлены, "
        + (f"{closed} существуют, но недоступны участнику, " if closed else "") + f"{sum(1 for r in res if r['status'] == 'опровергнуто')} опровергнуто, {sum(1 for r in res if r['status'] == 'не удалось проверить')} не проверено.",
        {"reality": res})
    return new_ids


def field_sanctions(c, plan, todo):
    wide = bool(todo.get("wide"))
    task = f"""{kind_line(c)} Объект: {plan.get('target')}.
Проверь санкционный статус каждой сущности по официальным спискам и решениям: OFAC (SDN и секторальные списки, генеральные лицензии), ЕС (Регламенты 269/2014 и 833/2014 с приложениями, отдельные регламенты по СПГ), Великобритания (UK Sanctions List / OFSI). Отдельно — запреты на услуги: перевалка, страхование, фрахт, финансирование, техническое обслуживание.
Сущности: {'; '.join(todo['entities'])}
Уже известные нормы: {case_norms_text(c['id'])[:3000]}
Проверяй ЮРЛИЦО, а не группу: санкции против материнской компании, против одного её проекта и против оператора её объектов — разные записи. Для каждой сущности укажи точное юридическое название и группу, к которой она относится.
Для каждой сущности и юрисдикции: внесена ли (да / не найдено в источниках), в какой список или приложение, с какой даты, что это запрещает и кому (каким участникам запрещено иметь с ней дело), ссылка на первоисточник или официальную публикацию. «Не найдено» не значит «санкций нет» — так и пиши.
JSON:
{{"say": "реплика Журналиста",
 "entities": [{{"entity": "имя", "legal_name": "точное юридическое название", "group": "группа", "jurisdiction": "США|ЕС|Великобритания", "listed": "да|не найдено в источниках",
   "list": "список или приложение", "since": "дата", "details": "что запрещено и кому", "source_url": "https://..."}}]}}"""
    out, urls = llm(c["id"], "journalist", task, web=True, effort="medium", domains=None if wide else LEGAL_DOMAINS)
    res, new_ids = [], []
    for x in out.get("entities") or []:
        if not isinstance(x, dict) or not x.get("entity"):
            continue
        u = _clean_url(x.get("source_url"))
        url = x.get("source_url") if u and u in urls else ""
        listed = "да" if str(x.get("listed") or "").lower().startswith("да") and url else "не подтверждено"
        row = {"entity": str(x["entity"])[:120], "jurisdiction": str(x.get("jurisdiction") or "")[:40], "listed": listed, "list": str(x.get("list") or "")[:200],
               "since": str(x.get("since") or "")[:40], "details": str(x.get("details") or "")[:400], "url": url}
        res.append(row)
        if listed == "да":
            new_ids.append(add_evidence(c, f"Санкции {row['jurisdiction']}: {row['entity']} — {row['list']}, с {row['since'] or '?'}. {row['details']}", url,
                                        row["jurisdiction"], row["since"], "sanctions", "high", subject=row["entity"]))
            ent = ajgraph.find(row["entity"]) or (ajgraph.find(x.get("legal_name") or "") if x.get("legal_name") else None)
            if ent:
                ajgraph.set_sanctions(ent["id"], {"jurisdiction": row["jurisdiction"], "list": row["list"], "since": row["since"], "url": url})
                reg = ajgraph.upsert("regulation", f"Санкции {row['jurisdiction']}: {row['list'] or 'список'}"[:150], c["id"])
                ajgraph.link(ent["id"], reg, "constrained_by", {"l": "факт", "u": url, "c": c["id"]})
    if not any(r["listed"] == "да" for r in res) and not wide:
        todo["wide"] = True
        log(c["id"], "eva", "gate", "В официальных списках ничего не подтвердилось — проверь шире, но со ссылкой на первоисточник.")
        return None
    plan.setdefault("sanctions", []).extend(res)
    log(c["id"], "journalist", "say", out.get("say") or "Сверяю санкционные списки.")
    log(c["id"], "journalist", "sanctions", f"Санкции: подтверждено {sum(1 for r in res if r['listed'] == 'да')} записей по {len(todo['entities'])} сущностям.", {"sanctions": res})
    return new_ids


def step_field(c, plan):
    if not plan.get("lib_ev"):
        plan["lib_ev"] = True
        fresh, old = ajlib.evidence_for(c["id"], plan)
        if fresh or old:
            n = ajlib.adopt_evidence(c["id"], fresh)
            plan["stale"] = ajlib.stale_text(old)
            log(c["id"], "journalist", "evidence", f"Из прошлых дел взято свежих подтверждённых улик: {n}."
                + (f" Устарело {len(old)} — перепроверю их первыми." if old else ""), {"reused": n, "stale": len(old)})
            return save_plan(c, plan)
    todo = next((x for x in plan["field"] if x["status"] == "todo"), None)
    if not todo:
        log(c["id"], "eva", "gate", "Поле отработано. Журналист, сопоставь найденное с моделями Детектива и Экономиста — по времени и по логике — и передай находки.")
        return save_plan(c, plan, "match")
    if todo.get("type") == "reality":
        new_ids = field_reality(c, plan, todo)
    elif todo.get("type") == "market":
        new_ids = field_market(c, plan, todo)
    elif todo.get("type") == "sanctions":
        new_ids = field_sanctions(c, plan, todo)
        if new_ids is None:
            return save_plan(c, plan)
    else:
        task = f"""{kind_line(c)} Объект: {plan.get('target')}. Главный вопрос: {plan.get('question')}
Модели редакции уже посчитаны:
{case_tools_text(c['id'])[:5000]}
Правовые рамки: {case_norms_text(c['id'])[:3000]}
Что уже проверено в реальности: {case_reality_text(plan)[:3000]}

Рынок (Экономист): {case_market_text(c, plan, 2500)}
{vector_line(plan)}
{('УСТАРЕЛО В БИБЛИОТЕКЕ УЛИК — проверь, что изменилось, если это касается направления:' + chr(10) + plan['stale']) if plan.get('stale') else ''}
Теперь твой выход: поле. Направление: «{todo['query']}» — {todo['why']}
Ищи отчётность, официальные заявления, новости профильных СМИ, опубликованные утечки, оценки аналитиков, данные об объектах. Ищи то, что меняет картину в горизонте прогноза: запреты, вступающие в силу, новые суда и терминалы, перенаправление потоков.
Для каждой улики — что именно утверждается (с числом, если есть), о каком ТОЧНО юрлице или проекте (не «группа», если источник говорит про один проект), кто сообщил, когда и прямая ссылка, плюс короткая цитата, где этот участник назван. Ищи и подтверждение, и опровержение своих ожиданий. Люди — только в публичной роли.
Для заявлений (не для сухих цифр отчётности) — кому выгодно, чтобы в это поверили (interest): это версия, пиши осторожно.

JSON:
{{"say": "реплика Журналиста",
 "evidence": [{{"claim": "утверждение", "about": "юрлицо или проект, о котором утверждение", "quote": "короткая цитата из источника", "source_url": "https://...",
   "source_name": "издание или организация", "date": "дата публикации", "kind": "official|report|media|leak|estimate", "reliability": "high|medium|low", "interest": "кому выгодно или пусто"}}]}}"""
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
            new_ids.append(add_evidence(c, e["claim"], e["source_url"], e.get("source_name"), e.get("date"), str(e.get("kind") or "media"),
                                        str(e.get("reliability") or "medium"), subject=e.get("about") or "", quote=e.get("quote") or "",
                                        interest=e.get("interest") or ""))
            n += 1
        log(c["id"], "journalist", "say", out.get("say") or f"Иду в поле: {todo['query']}.")
        log(c["id"], "journalist", "evidence", f"«{todo['query']}»: {n} улик со ссылками" + (f", {dropped} без подтверждённой ссылки отброшено" if dropped else "") + ".")
    todo["status"] = "done"
    save_plan(c, plan)
    if new_ids:
        graph_evidence(c["id"], new_ids)


def field_market(c, plan, todo):
    """Журналист: что случилось в день резкого движения рынка. Новости до и после даты — разные вещи: важен порядок."""
    e = todo["event"]
    task = f"""{kind_line(c)} Объект: {plan.get('target')}.
Экономист нашёл странность рынка [{e['ref']}]: {e['name']} ({e['symbol']}) {e['date']} — {e['kind']} {ajecon.pct(e['move'])}"""\
        + (f", {e['z']:+g}σ" if e.get("z") is not None else "") + (f", объём ×{e['vol_x']:g}" if e.get("vol_x") else "") + f""".
Найди, что произошло в эти дни: новости, раскрытия компании, решения регуляторов и санкции, заявления публичных людей, сделки, движение сырья и рынка в целом.
Главное — ПОРЯДОК ВО ВРЕМЕНИ: что стало известно ДО движения цены, что в тот же день и что после. Новость после движения не объясняет движение — она объясняет, кто знал раньше.
Для каждой находки: что, когда (дата и по возможности время), ссылка, до/в день/после движения, кому это выгодно.
JSON: {{"say": "реплика Журналиста", "evidence": [{{"claim": "что произошло", "about": "юрлицо", "when": "до|в день|после", "date": "дата", "quote": "короткая цитата",
 "source_url": "https://...", "source_name": "кто", "kind": "official|report|media|leak|estimate", "reliability": "high|medium|low", "interest": "кому выгодно или пусто"}}]}}"""
    out, urls = llm(c["id"], "journalist", task, web=True, effort="medium")
    ids = []
    for x in out.get("evidence") or []:
        if not isinstance(x, dict) or not x.get("claim"):
            continue
        u = _clean_url(x.get("source_url"))
        if not u or u not in urls:
            continue
        when = str(x.get("when") or "").strip()
        ids.append(add_evidence(c, f"[{e['ref']}] {e['date']} {e['name']} {ajecon.pct(e['move'])}: {x['claim']}" + (f" ({when} движения)" if when else ""),
                                x["source_url"], x.get("source_name"), x.get("date"), str(x.get("kind") or "media"), str(x.get("reliability") or "medium"),
                                subject=x.get("about") or "", quote=x.get("quote") or "", interest=x.get("interest") or ""))
    log(c["id"], "journalist", "say", out.get("say") or f"Смотрю, что случилось {e['date']}.")
    log(c["id"], "journalist", "evidence", f"Странность рынка {e['ref']} ({e['date']}): {len(ids)} находок со ссылками.")
    return ids


def step_match(c, plan):
    """Журналист сопоставляет новости и улики с моделями Детектива и Экономиста по времени и логике и пишет им записки."""
    task = f"""{kind_line(c)} Объект: {plan.get('target')}. Главный вопрос: {plan.get('question')}
{vector_line(plan)}
МОДЕЛИ (Детектив и Экономист):
{case_tools_text(c['id'])[:9000]}
ЧТО ВЫУЧИЛ ДЕТЕКТИВ: {'; '.join(x['name'] for x in plan.get('concepts', []) if x.get('status') == 'done')}
РЫНОК: {case_market_text(c, plan, 3000)}
УЛИКИ С ПОЛЯ:
{case_evidence_text(c['id'])[:10000]}
РЕАЛЬНОСТЬ И САНКЦИИ:
{case_reality_text(plan)[:4000]}

Сопоставь новости и улики с моделями и знаниями коллег:
- сходство — новость подтверждает вывод модели, и по времени это сходится (сначала причина, потом следствие);
- различие — новость противоречит модели или параметру, или порядок во времени не тот (рынок двинулся раньше новости — кто знал?);
- пробел — в мире есть фактор, которого нет в модели.
Каждую находку адресуй: Детективу (модели мира), Экономисту (рынок и деньги) или Еве (тема, вектор, что важно читателю), и скажи, что сделать.
Ссылайся только на [E…], [M…], [A…] из списков выше.
JSON: {{"say": "реплика Журналиста", "matches": [{{"kind": "сходство|различие|пробел", "what": "что именно", "dates": "даты", "by": ["E…", "M…", "A…"],
 "to": "detective|economist|eva", "ask": "что сделать с моделью или темой"}}]}}"""
    out, _ = llm(c["id"], "journalist", task, web=False, effort="medium", max_out=12000)
    rows = [m for m in (out.get("matches") or []) if isinstance(m, dict) and m.get("what")][:20]
    plan["matches"] = rows
    log(c["id"], "journalist", "say", out.get("say") or "Свёл новости с моделями.")
    log(c["id"], "journalist", "match", f"Сопоставление: сходств {sum(1 for m in rows if str(m.get('kind')).startswith('сход'))}, "
        f"различий {sum(1 for m in rows if str(m.get('kind')).startswith('разл'))}, пробелов {sum(1 for m in rows if str(m.get('kind')).startswith('проб'))}.",
        {"matches": rows})
    for to in ("detective", "economist", "eva"):
        mine = [m for m in rows if str(m.get("to") or "detective") == to]
        if mine:
            memo(c, plan, "journalist", to, "; ".join(f"{m.get('kind')}: {m['what']}" + (f" ({m['dates']})" if m.get("dates") else "")
                                                       + (f" [{', '.join(map(str, m.get('by') or []))}]" if m.get("by") else "") + (f" → {m['ask']}" if m.get("ask") else "")
                                                       for m in mine))
    eva_notes = [m for m in rows if str(m.get("to")) == "eva"]
    if eva_notes:          # Ева решает, меняет ли это вектор, и что передать Детективу
        r, _ = llm(c["id"], "eva", f"""Объект: {plan.get('target')}. Вектор: {plan.get('vector') or plan.get('question')}
Журналист передал тебе: {json.dumps(eva_notes, ensure_ascii=False)[:4000]}
Реши как главный редактор: менять ли вектор (только если находка сильнее нынешнего угла) и что передать Детективу для пересчёта.
JSON: {{"say": "реплика Евы", "new_vector": "новый вектор или пусто", "to_detective": "записка Детективу или пусто"}}""", web=False, effort="low", max_out=3000)
        if str(r.get("new_vector") or "").strip():
            plan["vector"] = str(r["new_vector"])[:400]
            log(c["id"], "eva", "plan", f"Вектор уточнён: {plan['vector']}")
        memo(c, plan, "eva", "detective", r.get("to_detective"))
        if r.get("say"):
            log(c["id"], "eva", "say", r["say"])
    plan["recalc"] = [{"tool_id": m["tool_id"], "name": m["name"], "status": "todo"} for m in plan.get("models", []) if m.get("status") == "done" and m.get("tool_id")]
    log(c["id"], "eva", "gate", "Детектив, пересчитай модели на реальных данных с учётом находок Журналиста и записок.")
    save_plan(c, plan, "recalc" if plan["recalc"] else "verify")


def step_recalc(c, plan):
    """Детектив перестраивает модели на реальных данных: улики, нормы, проверка реальности. Учебные числа — только там, где данных нет."""
    todo = next((x for x in plan.get("recalc", []) if x["status"] == "todo"), None)
    if not todo:
        if plan.pop("approve_back", None):
            log(c["id"], "eva", "gate", "Модели доработаны по замечаниям. Журналист, Ева — смотрим ещё раз перед прогнозом.")
            return save_plan(c, plan, "approve")
        log(c["id"], "eva", "gate", "Модели пересчитаны на данных. Детектив, сверяй.")
        return save_plan(c, plan, "verify")
    old = db.one("SELECT * FROM aj_tools WHERE id=?", (todo["tool_id"],)) or {}
    err = todo.get("error")
    extra = f"""Это ПЕРЕСЧЁТ. Модель была построена до поля, на справочных и учебных числах:
Параметры: {(old.get('params') or '')[:3000]}
Результат: {(old.get('result') or '')[:2500]}
Код прошлой версии:
```python
{(old.get('code') or '')[:7000]}
```
{memo_text(plan, 'detective')}
{('ЕВА И ЖУРНАЛИСТ НЕ СОГЛАСОВАЛИ МОДЕЛЬ ДЛЯ ПРОГНОЗА — исправь: ' + todo['fix']) if todo.get('fix') else ''}
РЫНОК И ЭКОНОМИКА (Экономист): {case_market_text(c, plan, 3000)}
Теперь есть улики [E…], нормы права [N…] и проверка реальности. Перестрой модель на РЕАЛЬНЫХ числах объекта: каждый параметр — улика, норма, заметка или явное допущение (их должно стать меньше). Если реальность уже опровергла предпосылку модели или уже существует то, что модель только предполагала (перевалка, суда, маршрут), — модель обязана это учесть. Запреты с датой внутри горизонта — ограничения модели. Никаких условных «рынков А и Б»: только реальные объекты.
УЛИКИ:
{case_evidence_text(c['id'])[:9000]}
ПРОВЕРКА РЕАЛЬНОСТИ И САНКЦИИ:
{case_reality_text(plan)[:4000]}""" + (("\nПрошлый запуск пересчёта упал — исправь: " + err[:1500]) if err else "")
    out, _ = llm(c["id"], "detective", model_task(c, plan, todo["name"] + " — на данных", "та же задача, но на реальных данных объекта", extra),
                 web=False, effort="medium", max_out=28000, want_code=True)
    code = out.get("_code") or ""
    if not code.strip():
        raise ValueError("Детектив не прислал код пересчёта")
    if "import json" not in code:
        code = "import json\n" + code
    res, files = run_code(code)
    tid, ok, result = save_tool(c, out, todo["name"] + " — на данных", code, res, files)
    log(c["id"], "detective", "say", out.get("say") or f"Пересчитываю «{todo['name']}» на данных.")
    if ok:
        todo.update(status="done", new_tool_id=tid)
        log(c["id"], "detective", "tool", f"Модель «{todo['name']}» пересчитана на реальных данных.", {"tool_id": tid, "result": result[:1500]})
        graph_calc(c, plan, tid, out.get("maps"), res.get("stdout"))
    elif not err:
        todo["error"] = result
        log(c["id"], "detective", "error", f"Пересчёт «{todo['name']}» упал, разбираюсь.", {"tool_id": tid, "stderr": result[:1500]})
    else:
        todo.update(status="failed", new_tool_id=tid)
        log(c["id"], "eva", "gate", f"Пересчёт «{todo['name']}» не дался — в сверке остаётся исходная модель, это будет сказано в выпуске.", {"tool_id": tid})
    save_plan(c, plan)


def fact_sources(case_id):
    """Для факта без ссылки: улики [E…] и нормы дела, на которые он ссылается (по номеру акта: 833/2014, E.O. 14066)."""
    norms = db.q("SELECT act, article, source_url FROM aj_norms WHERE case_id=?", (case_id,)) if case_id else []

    def resolve(text):
        out = []
        for eid in re.findall(r"\bE(\d+)\b", text):
            e = db.one("SELECT source_url FROM aj_evidence WHERE id=? AND (case_id=? OR ? IS NULL)", (int(eid), case_id, case_id))
            if e:
                out.append(e["source_url"])
        for tok in set(re.findall(r"\b\d{2,5}/\d{4}\b|\b\d{5}\b", text)):
            for n in norms:
                if tok in f"{n['act']} {n['article'] or ''}":
                    out.append(n["source_url"])
                    break
        return list(dict.fromkeys(out))
    return resolve


def subject_of(case_id, claim):
    """О каком участнике утверждение: самое длинное имя компании или актива из картотеки дела, найденное в тексте."""
    tn = ajtrust.norm(claim)
    best = ""
    for r in db.q("SELECT n.id, n.name FROM aj_nodes n JOIN aj_node_cases nc ON nc.node_id=n.id WHERE nc.case_id=? "
                  "AND n.type IN ('company','asset','facility','vessel')", (case_id,)):
        names = [r["name"]] + [a["norm"] for a in db.q("SELECT norm FROM aj_aliases WHERE node_id=?", (r["id"],))]
        hit, _ = ajtrust.find_subject(tn, [x for x in names if len(x) >= 3])
        if hit and len(r["name"]) > len(best):
            best = r["name"]
    return best


def restore_trust(c, plan):
    """Улики, которые раньше не подтвердились, а при повторной сверке подтвердились: вернуть статусы и разбор в картотеку."""
    done = set(plan.get("trust_applied") or [])
    if not done:
        return 0
    ph = ",".join("?" * len(done))
    back = [e for e in db.q(f"SELECT * FROM aj_evidence WHERE id IN ({ph}) AND trust_at IS NOT NULL", tuple(done)) if ajtrust.usable(e)]
    for e in back:
        u = _clean_url(e["source_url"])
        for r in plan.get("reality") or []:
            m = re.match(r"Было «([^»]+)», но источник этого не подтвердил \([^)]*\)\. ?", r.get("found") or "")
            if m and _clean_url(r.get("url")) == u and r["claim"][:80] in e["claim"]:
                r["status"], r["found"] = m.group(1), r["found"][m.end():]
        for x in plan.get("sanctions") or []:
            if x.get("listed") == "не подтверждено" and _clean_url(x.get("url")) == u and (x.get("details") or "").startswith("Источник не подтвердил запись. "):
                x["listed"], x["details"] = "да", x["details"][len("Источник не подтвердил запись. "):]
        db.run("UPDATE aj_evidence SET graph_at=NULL WHERE id=?", (e["id"],))     # картотека разберёт улику заново
    plan["trust_applied"] = sorted(done - {e["id"] for e in back})
    if back:
        log(c["id"], "eva", "trust", f"Повторная сверка: {len(back)} улик всё-таки подтвердились источником — вернула их в факты.")
    return len(back)


def apply_trust(c, plan):
    """Улики, не подтвердившиеся источником: снять их вклад из картотеки и из проверки реальности и санкций."""
    restore_trust(c, plan)
    done = set(plan.get("trust_applied") or [])
    bad = [e for e in db.q("SELECT * FROM aj_evidence WHERE case_id=? AND trust_at IS NOT NULL", (c["id"],))
           if not ajtrust.usable(e) and e["id"] not in done]
    if not bad:
        return 0
    urls = {_clean_url(e["source_url"]): e for e in bad}
    # из картотеки снимаем только то, что держится лишь на неподтверждённых ссылках
    good = {_clean_url(e["source_url"]) for e in db.q("SELECT * FROM aj_evidence WHERE case_id=?", (c["id"],)) if ajtrust.usable(e) and e["trust_at"]}
    same = lambda u: _clean_url(u) in urls and _clean_url(u) not in good  # noqa: E731
    gone = ajgraph.retract(c["id"], same)
    for r in plan.get("reality") or []:
        e = next((b for b in bad if _clean_url(b["source_url"]) == _clean_url(r.get("url")) and r["claim"][:80] in b["claim"]), None)
        if e and r["status"] != "не удалось проверить":
            r["found"] = (f"Было «{r['status']}», но источник этого не подтвердил ({ajtrust.VERDICTS.get(e['trust_verdict'])}: {e['trust_note'] or ''}). " + (r.get("found") or ""))[:1000]
            r["status"] = "не удалось проверить"
    for x in plan.get("sanctions") or []:
        if x.get("listed") == "да" and _clean_url(x.get("url")) in urls:
            x["listed"] = "не подтверждено"
            x["details"] = ("Источник не подтвердил запись. " + (x.get("details") or ""))[:400]
    for x in plan.get("ceo_check") or []:
        if _clean_url(x.get("url")) in urls and not x["status"].startswith("не удалось"):
            x["found"] = f"Было «{x['status']}», источник не подтвердил. " + (x.get("found") or "")
            x["status"] = "не удалось проверить"
    plan["trust_applied"] = sorted(done | {e["id"] for e in bad})
    log(c["id"], "eva", "gate", f"Источники не подтвердили {len(bad)} улик — они больше не факты. "
        + (f"Из картотеки снято {gone} записей, опиравшихся на них. " if gone else "")
        + "Детектив, выводы на них теперь версии.", {"untrusted": [{"id": e["id"], "claim": e["claim"][:200], "verdict": ajtrust.VERDICTS.get(e["trust_verdict"]),
                                                             "note": e["trust_note"], "url": e["source_url"]} for e in bad]})
    return len(bad)


def verify_claim(case_id, claim, url, quote=""):
    """Сверить одно утверждение с источником: вердикт ok|part|fail|other|contra|closed."""
    r = ajtrust.check_items(case_id, [{"claim": claim, "url": url, "quote": quote}], llm_pure)
    return r[0]["verdict"] if r else "closed"


def verify_new(c, plan, ids):
    ajtrust.verify_evidence(c["id"], llm_pure, ids=ids)
    apply_trust(c, plan)


def step_verify(c, plan):
    """Ева сверяет каждую улику с её первоисточником: участник, числа, цитата, следует ли утверждение из текста."""
    n = ajtrust.verify_evidence(c["id"], llm_pure, limit=16)
    left = ajtrust.pending(c["id"])
    if left:
        log(c["id"], "eva", "trust", f"Сверила с источниками ещё {n} улик, осталось {left}.")
        return save_plan(c, plan)
    apply_trust(c, plan)
    st = ajtrust.case_stats(c["id"])
    plan["trust"] = st
    log(c["id"], "eva", "trust", ajtrust.stats_line(st), {"trust": st})
    n = ajconflict.refresh(c["id"], plan)
    if n:
        top = ajconflict.top(c["id"])
        log(c["id"], "eva", "conflicts", f"Реестр противоречий: {n} новых. Детектив, разбери верхние по приоритету — без этого сверка не закончится.",
            {"conflicts": [{"id": r["id"], "kind": ajconflict.KIND_RU[r["kind"]], "subject": r["subject"], "priority": r["priority"]} for r in top]})
    save_plan(c, plan, "check")


def step_cui(c, plan):
    """Экономист после сверки: кто и как мог заработать. В текст — только если сильно указывают обе модели (решает код)."""
    det = [m["tool_id"] for m in plan.get("models", []) if m.get("tool_id")] + [r["new_tool_id"] for r in plan.get("recalc", []) if r.get("new_tool_id")]
    eco = [x for x in [(plan.get("market") or {}).get("tool_id")] if x]
    if eco and ajecon.rows(c["id"]):
        task = f"""{kind_line(c)} Объект: {plan.get('target')}. Главный вопрос: {plan.get('question')}
МОДЕЛИ: {case_tools_text(c['id'])[:9000]}
РЫНОК: {case_market_text(c, plan, 4000)}
УЛИКИ: {case_evidence_text(c['id'])[:9000]}
СВЕРКА ДЕТЕКТИВА: {json.dumps(plan.get('findings', []), ensure_ascii=False)[:4000]}

Посчитай, кто и как мог заработать на этой истории: на резких движениях [A…], на решениях, субсидиях, санкциях, сделках. Учитывай нечестную игру — инсайд, утечки, коррупцию, игру против миноритариев,
но только как версии. strength: «слабо» — так бывает, но в моделях нет опоры; «заметно» — одна модель указывает; «сильно» — указывают и модель Детектива [M…], и твоя модель [M…], и есть улика [E…] или странность рынка [A…].
Не называй частных лиц; публичных — только в их рабочей роли. Это не обвинение: формулируй «мог заработать», «выгодоприобретатель».
JSON: {{"say": "реплика Экономиста", "beneficiaries": [{{"who": "кто (юрлицо, группа участников рынка или публичная роль)", "how": "как и сколько, с расчётом", "strength": "слабо|заметно|сильно", "by": ["M…", "E…", "A…"]}}]}}"""
        out, _ = llm(c["id"], "economist", task, web=False, effort="medium", max_out=8000)
        rows = []
        for b in out.get("beneficiaries") or []:
            if isinstance(b, dict) and b.get("who"):
                rows.append({"who": str(b["who"])[:160], "how": str(b.get("how") or "")[:600], "strength": str(b.get("strength") or "")[:10],
                             "by": [str(x) for x in (b.get("by") or [])][:8], "publish": ajecon.publishable(b, det, eco)})
        plan["beneficiaries"] = rows
        log(c["id"], "economist", "say", out.get("say") or "Считаю, кому это выгодно.")
        log(c["id"], "economist", "cui", f"Кому выгодно: версий {len(rows)}, из них в выпуск — {sum(1 for r in rows if r['publish'])} (на них сильно указывают обе модели); остальные остаются в деле.",
            {"beneficiaries": rows})
    plan.pop("det_checked", None)
    save_plan(c, plan, "ceo")


def step_check(c, plan):
    if plan.get("det_checked"):
        return step_cui(c, plan)
    conf = ajconflict.top(c["id"])
    miss = plan.get("conflicts_missed") or []
    redo = ("ТЫ ПРОПУСТИЛ разбор противоречий " + ", ".join(f"C{x}" for x in miss) + " — разбери их обязательно.") if miss else ""
    task = f"""{kind_line(c)} Объект: {plan.get('target')}. Главный вопрос: {plan.get('question')}
Гипотезы:
{chr(10).join(f'H{i}. {h}' for i, h in enumerate(plan.get('hypotheses') or [], 1)) or '(нет)'}

МОДЕЛИ РЕДАКЦИИ:
{case_tools_text(c['id'])[:12000]}

УЛИКИ С ПОЛЯ:
{case_evidence_text(c['id'])[:14000]}

ПРАВОВЫЕ РАМКИ:
{case_norms_text(c['id'])[:5000]}

ПРОВЕРКА РЕАЛЬНОСТИ И САНКЦИИ (что из выводов моделей уже существует):
{case_reality_text(plan)[:5000]}

КАРТОТЕКА (граф знаний вокруг объекта; расхождения чисел — обязательно разберите):
{ajgraph.context_text(c['id'], plan, 7000) or '(пусто)'}

РЫНОК И ЭКОНОМИКА: {case_market_text(c, plan, 3000)}
{memo_text(plan, 'detective', 3000)}

РЕЕСТР ПРОТИВОРЕЧИЙ — верхние по приоритету, разобрать КАЖДОЕ обязательно:
{ajconflict.text(conf) or '(противоречий нет)'}
Для каждого [C…]: что верно — А, Б, оба (разные базы, годы, единицы, юрлица) или пока не ясно; почему; на чём держится [E…]/[M…]/[N…]. «Не ясно» — честно, но тогда скажи, что проверить.
{redo}
Сверь улики с моделями: что сходится с физикой и арифметикой, что расходится и насколько, что проверить нельзя. Ищи то, чего не видно из пересказов. Если модель вывела то, что уже есть в реальности, — это подтверждение модели, отметь его. Если реальность опровергла вывод — модель неверна, найди почему.
Думай графом: каждая находка опирается на конкретные модели [M…] и улики [E…] и может опровергать другие улики. Ссылайся только на номера из списков выше.
JSON:
{{"say": "реплика Детектива",
 "checks": [{{"claim": "что заявлено", "evidence": "E…", "model": "M…", "model_says": "что даёт расчёт", "verdict": "сходится|расходится|нельзя проверить", "comment": "почему"}}],
 "hypotheses": [{{"id": "H1", "verdict": "подтверждена|опровергнута|не ясно", "by": ["M…", "E…"]}}],
 "findings": [{{"text": "находка «А ты знал?»", "label": "факт|расчёт|версия", "basis": "на чём держится", "by": ["M…", "E…"], "refutes": ["E…"], "about": ["сущность из картотеки"]}}],
 "conflicts": [{{"id": "C1", "verdict": "верно А|верно Б|оба верны|не ясно", "resolution": "что верно и почему; что проверить, если не ясно", "by": ["E…", "M…"]}}]}}"""
    out, _ = llm(c["id"], "detective", task, web=False, effort="medium", max_out=24000)
    done = ajconflict.resolve(c["id"], out.get("conflicts"))
    missed = [r["id"] for r in conf if r["id"] not in done]
    if missed and not plan.get("conflicts_missed"):
        plan["conflicts_missed"] = missed            # один повтор: разбор противоречий обязателен
        log(c["id"], "eva", "gate", f"Детектив, ты не разобрал противоречия {', '.join('C' + str(x) for x in missed)}. Сверка не принята — разбери их.")
        return save_plan(c, plan)
    plan.pop("conflicts_missed", None)
    plan["checks"] = [x for x in (out.get("checks") or []) if isinstance(x, dict)][:30]
    plan["findings"] = [x for x in (out.get("findings") or []) if isinstance(x, dict)][:20]
    plan["hyp_verdicts"] = {str(x.get("id")).upper(): {"verdict": str(x.get("verdict") or "")[:40], "by": [str(b) for b in (x.get("by") or [])][:8]}
                            for x in (out.get("hypotheses") or []) if isinstance(x, dict) and x.get("id")}
    log(c["id"], "detective", "say", out.get("say") or "Сверил.")
    log(c["id"], "detective", "check", f"Сверка: {sum(1 for x in plan['checks'] if x.get('verdict') == 'сходится')} сходится, "
        f"{sum(1 for x in plan['checks'] if x.get('verdict') == 'расходится')} расходится, {len(plan['findings'])} находок.",
        {"checks": plan["checks"], "findings": plan["findings"]})
    ajconflict.refresh(c["id"], plan)              # расхождения расчёта с уликами — тоже в реестр
    cs = ajconflict.stats(c["id"])
    if cs["total"]:
        log(c["id"], "detective", "conflicts", f"Противоречия: разобрано {cs['resolved']} из {cs['total']}.",
            {"resolved": [{"id": r["id"], "subject": r["subject"], "verdict": r["verdict"], "resolution": r["resolution"]}
                          for r in db.q("SELECT * FROM aj_conflicts WHERE case_id=? AND resolved_at IS NOT NULL ORDER BY priority DESC LIMIT 8", (c["id"],))]})
    plan["det_checked"] = True
    save_plan(c, plan)


def ceo_text(plan):
    d = plan.get("ceo") or {}
    if not d:
        return "(решения нет)"
    s = f"Ситуация: {d.get('situation', '')}\nВарианты:\n" + "\n".join(
        f"- {o.get('name')}: {'ДОСТУПЕН' if o.get('feasible') else 'ЗАКРЫТ'} — {o.get('effect') or ''}" + (f" Закрыт из-за: {', '.join(map(str, o.get('blocked_by') or []))}" if o.get("blocked_by") else "")
        for o in d.get("options", []))
    s += f"\nРешение: {d.get('decision', '')}. Почему: {d.get('why', '')}\nДействия: " + "; ".join(f"{a.get('what')} ({a.get('when') or '—'})" for a in d.get("actions", []))
    chk = plan.get("ceo_check") or []
    if chk:
        s += "\nКАК ПОСТУПАЕТ КОМПАНИЯ НА САМОМ ДЕЛЕ:\n" + "\n".join(f"- {x['action']}: {x['status']} — {x.get('found') or ''} {x.get('url') or ''}" for x in chk)
    return s


def _feasible(o):
    f = o.get("feasible")
    ok = f if isinstance(f, bool) else str(f).strip().lower() in ("да", "true", "yes", "доступен")
    return bool(ok) and not o.get("blocked_by")


def step_ceo(c, plan):
    """Детектив на время дела — генеральный директор объекта: перебирает варианты с учётом санкций, договоров и физики,
    выбирает стратегию среди доступных; Журналист проверяет, поступает ли так компания на самом деле."""
    if not plan.get("ceo"):
        fix = plan.get("ceo_fix")
        task = f"""{kind_line(c)} Объект: {plan.get('target')}. Главный вопрос: {plan.get('question')}
Мысленный эксперимент: на время расследования ты — генеральный директор «{plan.get('target')}». Не реальный человек, а редакционная модель решения.
Перед тобой то, что знает редакция. Как бы ты поступил в ближайшие 12–18 месяцев?
{('Ева вернула решение: ' + fix) if fix else ''}

МОДЕЛИ (на реальных данных):
{case_tools_text(c['id'])[:8000]}
ПРАВОВЫЕ РАМКИ:
{case_norms_text(c['id'])[:6000]}
РЕАЛЬНОСТЬ И САНКЦИИ (кто чем фактически пользуется, что закрыто):
{case_reality_text(plan)[:6000]}
УЛИКИ:
{case_evidence_text(c['id'])[:8000]}
СВЕРКА: {json.dumps(plan.get('findings', []), ensure_ascii=False)[:3000]}
КАРТОТЕКА:
{ajgraph.context_text(c['id'], plan, 4000) or '(пусто)'}

Порядок мысли генерального директора:
1. Ситуация в цифрах: что изменится в горизонте (запреты, сроки, рынки), что это делает с выручкой и вывозом.
2. Варианты — не меньше трёх, включая «ничего не менять». Для каждого: что физически требуется (суда, узлы, маршруты — числа из моделей [M…]); доступен ли он ИМЕННО твоей компании — с учётом санкций против неё, против её акционеров и партнёров, против владельцев нужных объектов, с опорой на [N…]/[E…]; эффект в деньгах или тоннах; риски.
3. Объект, которым твоя компания не может пользоваться (санкции, договоры, практика), — не вариант, даже если он рядом и принадлежит той же группе. Отметь такой вариант как закрытый и укажи, чем.
4. Выбор — только среди доступных: что делаешь и почему, какие действия и к каким срокам, что увидит внешний наблюдатель, если компания поступает так же.
JSON:
{{"say": "реплика Детектива в роли гендиректора",
 "situation": "2–4 предложения с числами",
 "options": [{{"name": "вариант", "requires": "что нужно физически", "feasible": true, "blocked_by": ["N…/E… — почему закрыт, если закрыт"], "effect": "эффект в числах", "risks": "риски", "basis": ["M…", "N…", "E…"]}}],
 "decision": "выбранный вариант (точное имя из options)", "why": "почему",
 "actions": [{{"what": "действие", "when": "срок", "signal": "что увидит наблюдатель"}}]}}"""
        out, _ = llm(c["id"], "detective", task, web=False, effort="medium", max_out=16000)
        opts = [o for o in (out.get("options") or []) if isinstance(o, dict) and o.get("name")][:8]
        for o in opts:
            o["feasible"] = _feasible(o)
            o["name"] = str(o["name"])[:200]
        dec = str(out.get("decision") or "")
        chosen = next((o for o in opts if norm_topic(o["name"]) == norm_topic(dec)), None) or \
            next((o for o in opts if dec and (dec.lower()[:25] in o["name"].lower() or o["name"].lower()[:25] in dec.lower())), None)
        if (not chosen or not chosen["feasible"]) and not plan.get("ceo_redo"):
            plan["ceo_redo"] = True
            plan["ceo_fix"] = f"выбор «{dec[:120]}» закрыт для компании или не найден среди вариантов — выбери среди доступных"
            log(c["id"], "eva", "gate", "Гендиректор выбрал вариант, закрытый для его компании, или не назвал его. Перерешай среди доступных.", {"fix": plan["ceo_fix"]})
            return save_plan(c, plan)
        plan["ceo"] = {"situation": str(out.get("situation") or "")[:1500], "options": opts, "decision": dec[:200], "why": str(out.get("why") or "")[:1500],
                       "actions": [a for a in (out.get("actions") or []) if isinstance(a, dict) and a.get("what")][:8]}
        log(c["id"], "detective", "say", out.get("say") or "На месте гендиректора я бы сделал так.")
        log(c["id"], "detective", "ceo", f"Решение гендиректора: {dec}. Доступных вариантов {sum(1 for o in opts if o['feasible'])} из {len(opts)}.", {"ceo": plan["ceo"]})
        return save_plan(c, plan)
    acts = plan["ceo"].get("actions") or []
    if acts and "ceo_check" not in plan:
        task = f"""{kind_line(c)} Объект: {plan.get('target')}.
Детектив, поставив себя на место генерального директора, решил: «{plan['ceo'].get('decision')}». Почему: {plan['ceo'].get('why')}
Его действия:
""" + "\n".join(f"{i + 1}. {a['what']} (срок: {a.get('when') or '—'}; что увидим: {a.get('signal') or '—'})" for i, a in enumerate(acts)) + """

Проверь РЕАЛЬНОСТЬ: поступает ли так компания на самом деле — именно это юрлицо, а не соседний проект группы. Ищи сообщения о закупке и фрахте судов, перевалке, новых покупателях и договорах, заявления руководства, данные о рейсах. Ищи и подтверждение, и опровержение.
Для каждого действия статус: «уже делает» | «готовится» | «поступает иначе» | «не удалось проверить»; что найдено; ссылка.
JSON: {"say": "реплика Журналиста", "checks": [{"n": 1, "status": "…", "found": "что найдено", "source_url": "https://...", "source_name": "кто", "date": "дата"}]}"""
        out, urls = llm(c["id"], "journalist", task, web=True, effort="medium")
        res, new_ids = [], []
        for x in out.get("checks") or []:
            if not isinstance(x, dict):
                continue
            k = int(_num(x.get("n")) or 0) - 1
            if not 0 <= k < len(acts):
                continue
            u = _clean_url(x.get("source_url"))
            url = x.get("source_url") if u and u in urls else ""
            st = str(x.get("status") or "не удалось проверить").strip()[:30] if url else "не удалось проверить"
            res.append({"action": str(acts[k]["what"])[:300], "status": st, "found": str(x.get("found") or "")[:600], "url": url})
            if url:
                new_ids.append(add_evidence(c, f"Решение гендиректора «{acts[k]['what']}» — {st}. {x.get('found') or ''}", url, x.get("source_name"), x.get("date"),
                                            "reality", "medium", subject=plan.get("target") or ""))
        plan["ceo_check"] = res
        log(c["id"], "journalist", "say", out.get("say") or "Смотрю, что компания делает на самом деле.")
        log(c["id"], "journalist", "reality", f"Решение гендиректора и реальность: {sum(1 for r in res if r['status'].startswith('уже'))} действий компания уже делает, "
            f"{sum(1 for r in res if r['status'].startswith('готов'))} готовит, {sum(1 for r in res if r['status'].startswith('поступ'))} — поступает иначе.", {"reality": res})
        save_plan(c, plan)
        if new_ids:
            verify_new(c, plan, new_ids)
            graph_evidence(c["id"], new_ids)
        return
    log(c["id"], "eva", "gate", "Решение гендиректора сверено с реальностью. Перед прогнозом — согласование: Журналист проверяет свежесть знаний, я — модель.")
    save_plan(c, plan, "approve")


def step_approve(c, plan):
    """Журналист и Ева утверждают модель и актуальность знаний; только после этого Детектив строит прогноз. Один возврат на доработку."""
    if "fresh_checked" not in plan:
        task = f"""{kind_line(c)} Объект: {plan.get('target')}. Главный вопрос: {plan.get('question')}
Детектив готов строить прогноз. Проверь, не устарели ли знания, на которых он держится: не случилось ли за последние недели (сегодня {dt.date.today().strftime('%d.%m.%Y')})
того, что меняет параметры моделей, — новые запреты и санкции, сделки, суда, терминалы, решения о субсидиях, резкие движения рынка, отчётность.
МОДЕЛИ: {case_tools_text(c['id'])[:6000]}
УЛИКИ (даты): {case_evidence_text(c['id'])[:5000]}
JSON: {{"say": "реплика Журналиста", "fresh": [{{"claim": "что нового", "about": "юрлицо", "date": "дата", "changes": "какой параметр модели это меняет",
 "source_url": "https://...", "source_name": "кто", "kind": "official|report|media", "interest": "кому выгодно или пусто"}}], "stale_ok": true}}"""
        out, urls = llm(c["id"], "journalist", task, web=True, effort="low", max_out=8000)
        ids, changes = [], []
        for x in out.get("fresh") or []:
            if isinstance(x, dict) and x.get("claim") and _clean_url(x.get("source_url")) in urls:
                ids.append(add_evidence(c, x["claim"], x["source_url"], x.get("source_name"), x.get("date"), str(x.get("kind") or "media"), "medium",
                                        subject=x.get("about") or "", interest=x.get("interest") or ""))
                if x.get("changes"):
                    changes.append(f"{x['claim']} → {x['changes']} [E{ids[-1]}]")
        plan["fresh_checked"] = changes
        log(c["id"], "journalist", "say", out.get("say") or "Проверил, не устарело ли.")
        log(c["id"], "journalist", "evidence", f"Свежесть знаний: новых фактов {len(ids)}, меняют модель — {len(changes)}.", {"changes": changes})
        save_plan(c, plan)
        if ids:
            verify_new(c, plan, ids)
            graph_evidence(c["id"], ids)
        return
    task = f"""Ты утверждаешь модель для прогноза. Объект: {plan.get('target')}. Вектор: {plan.get('vector') or plan.get('question')}
МОДЕЛИ: {case_tools_text(c['id'])[:9000]}
СВЕРКА: {json.dumps(plan.get('findings', []), ensure_ascii=False)[:3000]}
СОПОСТАВЛЕНИЕ ЖУРНАЛИСТА: {json.dumps(plan.get('matches', []), ensure_ascii=False)[:3000]}
СВЕЖЕЕ, ЧТО МЕНЯЕТ МОДЕЛЬ: {'; '.join(plan.get('fresh_checked') or []) or 'ничего'}
РЕШЕНИЕ ГЕНДИРЕКТОРА: {ceo_text(plan)[:2000]}
Утверди, если модели учитывают находки Журналиста и свежие факты, параметры опираются на улики, а не на учебные числа, и модель отвечает на вектор. Иначе — что исправить и в какой модели [M…].
JSON: {{"say": "реплика Евы", "ok": true, "fixes": [{{"model": "M…", "fix": "что исправить"}}]}}"""
    out, _ = llm(c["id"], "eva", task, web=False, effort="medium", max_out=6000)
    fixes = [f for f in (out.get("fixes") or []) if isinstance(f, dict) and f.get("fix")][:6]
    if (not out.get("ok") or plan.get("fresh_checked")) and fixes and not plan.get("approve_redo"):
        plan["approve_redo"] = True
        by_tool = {}
        for f in fixes:
            m = re.search(r"\d+", str(f.get("model") or ""))
            by_tool.setdefault(int(m.group()) if m else None, []).append(f["fix"])
        rc = []
        for r in plan.get("recalc") or []:
            mine = by_tool.get(r.get("new_tool_id")) or by_tool.get(r.get("tool_id")) or by_tool.get(None)
            if mine:
                rc.append({"tool_id": r.get("new_tool_id") or r["tool_id"], "name": r["name"], "status": "todo", "fix": "; ".join(mine)[:1200]})
        if rc:
            plan["recalc"] = rc
            plan["approve_back"] = True
            memo(c, plan, "eva", "detective", "Модель не утверждена для прогноза: " + "; ".join(f"{f.get('model')}: {f['fix']}" for f in fixes))
            log(c["id"], "eva", "gate", out.get("say") or "Модель не утверждена — Детектив, доработай.", {"fixes": fixes})
            return save_plan(c, plan, "recalc")
    log(c["id"], "eva", "gate", (out.get("say") or "Модель и знания утверждены.") + " Детектив, строй прогноз.")
    save_plan(c, plan, "forecast")


def _num(x):
    try:
        return float(str(x).replace(",", ".").replace(" ", "").replace("\u00a0", ""))
    except (TypeError, ValueError):
        return None


def case_forecasts_text(case_id):
    rows = db.q("SELECT * FROM aj_forecasts WHERE case_id=? ORDER BY id", (case_id,))
    return "\n".join(f"- {'[ВЕРСИЯ: держится только на допущениях] ' if f['grade'] == 'version' else ''}{f['question']} → {f['answer']}" + (f" (диапазон {f['low']:g}–{f['high']:g} {f['unit'] or ''})" if f['low'] is not None and f['high'] is not None else "")
                     + (f", вероятность {f['probability'] * 100:.0f}%" if f['probability'] is not None else "") + f", срок: {f['horizon'] or '—'}. Основание: {f['basis']}"
                     for f in rows) or "(прогнозов нет)"


def step_forecast(c, plan):
    """Прогноз: Ева уточняет вопросы по вектору; Детектив считает прогнозную модель, Ева её критикует
    (не повторяет ли модель свои допущения, учтены ли события в горизонте, хватит ли судов, учтены ли лёд и сезон);
    Детектив ставит прогнозы. Прогноз, который держится только на допущениях, публикуется как версия."""
    base_ctx = f"""{kind_line(c)} Объект: {plan.get('target')}. Главный вопрос: {plan.get('question')}
Мы смотрим СО СТОРОНЫ: ничего не знаем о компании изнутри, только заметки, наши модели и открытые улики.

МОДЕЛИ:
{case_tools_text(c['id'])[:9000]}
УЛИКИ:
{case_evidence_text(c['id'])[:9000]}
ПРАВОВЫЕ РАМКИ (запреты и сроки):
{case_norms_text(c['id'])[:5000]}
ПРОВЕРКА РЕАЛЬНОСТИ И САНКЦИИ:
{case_reality_text(plan)[:4000]}
СВЕРКА:
{json.dumps({'checks': plan.get('checks', []), 'findings': plan.get('findings', [])}, ensure_ascii=False)[:6000]}
РЕШЕНИЕ ГЕНДИРЕКТОРА (мысленный эксперимент Детектива) И КАК ПОСТУПАЕТ КОМПАНИЯ:
{ceo_text(plan)[:5000]}
РЫНОК И ЭКОНОМИКА (Экономист; котировки посчитаны сервером):
{case_market_text(c, plan, 3500)}
СОГЛАСОВАНИЕ: модель утверждена Евой; свежее от Журналиста: {'; '.join(plan.get('fresh_checked') or []) or 'ничего нового'}
{memo_text(plan, 'detective', 3000)}
КАРТОТЕКА:
{ajgraph.context_text(c['id'], plan, 4000) or '(пусто)'}
"""
    if not plan.get("fq_revised") and not plan.get("fc_model_done"):
        task = base_ctx + f"""
Вектор: {plan.get('vector') or '—'}
Вопросы, поставленные до поля: {'; '.join(plan.get('forecast_q') or []) or '(нет)'}
Ты — Ева. Пересмотри вопросы для прогноза по итогам поля: что читателю интереснее всего узнать с вероятностью. Самое ценное — то, что изменится в горизонте прогноза: запреты, вступающие в силу, уход или приход игроков, субсидии, перенаправление потоков, цена акций и сырья, новые суда и терминалы. Вопрос, ответ на который уже известен из реальности, — не прогноз, убери его. 3–6 вопросов, каждый с горизонтом и так, чтобы ответом была вероятность или диапазон.
JSON: {{"say": "реплика Евы", "questions": ["вопрос с горизонтом"]}}"""
        out, _ = llm(c["id"], "eva", task, web=False, effort="low", max_out=6000)
        qs = [str(x)[:300] for x in (out.get("questions") or []) if x][:6]
        if qs:
            plan["forecast_q"] = qs
        plan["fq_revised"] = True
        log(c["id"], "eva", "say", out.get("say") or "Уточняю, что именно прогнозируем.")
        log(c["id"], "eva", "plan", "Вопросы для прогноза: " + "; ".join(plan.get("forecast_q") or []))
        return save_plan(c, plan)
    if plan.get("fc_model_done") and "fc_tool" not in plan:      # дело начато до появления критика
        t = db.one("SELECT id FROM aj_tools WHERE case_id=? AND name LIKE '%рогноз%' AND ok=1 ORDER BY id DESC LIMIT 1", (c["id"],))
        plan.update(fc_tool=t["id"] if t else None, fc_critic=True)
    qs = plan.get("forecast_q") or ["Будут ли перевалки и где именно", "Сколько судов понадобится", "Какие объёмы и в какие сроки"]
    base = base_ctx + "\nВОПРОСЫ ДЛЯ ПРОГНОЗА:\n" + "\n".join(f"{i + 1}. {q}" for i, q in enumerate(qs))
    if not plan.get("fc_model_done"):
        fix = plan.get("fc_fix")
        task = base + ("\n\nЕва вернула прогнозную модель. Исправь: " + "; ".join(fix) if fix else "") + """

Построй прогнозную модель: по каждому вопросу посчитай ответ с неопределённостью методом Монте-Карло (не меньше 5000 прогонов).
Требования:
- входы — диапазоны из улик [E…], норм [N…] и моделей [M…]; допущения — только там, где данных нет, и с пометкой;
- запреты и события с датой внутри горизонта — обязательная часть модели (режим до и после даты);
- то, что уже существует в реальности (перевалочный комплекс, суда, маршрут), — исходное состояние модели, а не случайный исход;
- физические ограничения: сколько судов нужного класса реально есть, мощность терминалов, лёд и навигационный сезон;
- поведение компании — решение гендиректора, сверенное с реальностью; где компания поступает иначе, моделируй то, что она делает на самом деле;
- матрица доступа: каждый объект (хранилище, терминал, маршрут, суда) — только если он доступен именно этому участнику; объект соседнего проекта или юрлица под санкциями без прямого подтверждения использования — закрыт;
- если вероятность события задаёшь сам — это не прогноз; результат не должен просто повторять середину заданного диапазона.
Для количественных вопросов — медиана, P10, P90; для «да/нет» и «где» — вероятности вариантов.
Ответ — ДВА блока. Первый ```json: {"say": "реплика Детектива", "name": "Прогнозная модель", "purpose": "что прогнозирует", "how": "как работает простыми словами", "params": [{"name": "", "value": "", "unit": "", "basis": "[E…]/[N…]/[M…] или допущение"}]}
Второй ```python: код без сети и чтения файлов; в конце print(json.dumps(result, ensure_ascii=False)), где result — словарь по вопросам с числами. Построй 1–2 графика matplotlib для читателей (распределения или диапазоны прогнозов, подписи по-русски с единицами) и сохрани в out/имя.png."""
        out, _ = llm(c["id"], "detective", task, web=False, effort="medium", max_out=28000, want_code=True)
        code = out.get("_code") or ""
        res, files = run_code(("import json\n" if "import json" not in code else "") + code) if code.strip() else ({"ok": False, "stderr": "нет кода"}, [])
        tid, ok, result = save_tool(c, out, "Прогнозная модель", code, res, files)
        log(c["id"], "detective", "say", out.get("say") or "Считаю прогнозную модель.")
        log(c["id"], "detective", "tool" if ok else "error", "Прогнозная модель посчитана." if ok else "Прогнозная модель не посчиталась — прогноз ставлю по основным моделям.",
            {"tool_id": tid, "result" if ok else "stderr": result[:1500]})
        plan["fc_model_done"] = True
        plan["fc_tool"] = tid if ok else None
        plan["fc_critic"] = not ok or bool(plan.get("fc_redo"))   # критик смотрит модель один раз
        return save_plan(c, plan)
    if not plan.get("fc_critic"):
        t = db.one("SELECT * FROM aj_tools WHERE id=?", (plan.get("fc_tool"),)) or {}
        task = f"""Ты — критик прогнозной модели перед публикацией. Объект: {plan.get('target')}.
ВОПРОСЫ: {'; '.join(qs)}
ПАРАМЕТРЫ: {(t.get('params') or '')[:4000]}
КОД:
```python
{(t.get('code') or '')[:9000]}
```
РЕЗУЛЬТАТ: {(t.get('result') or '')[:4000]}
ПРАВОВЫЕ РАМКИ: {case_norms_text(c['id'])[:3000]}
РЕАЛЬНОСТЬ: {case_reality_text(plan)[:3000]}

Проверь по пунктам:
1. Повторяет ли результат собственные допущения: вероятности, заданные редакцией, медианы — середины заданных равномерных диапазонов, даты — середина окна при равномерном календаре. Такая модель ничего не прогнозирует.
2. Учтены ли запреты, санкции и события с датой внутри горизонта из правовых рамок и улик.
3. Учтено ли то, что уже есть в реальности (действующие перевалки, суда, маршруты), как исходное состояние.
4. Физика: хватает ли реальных судов нужного класса, мощности терминалов; учтены ли лёд и навигационный сезон; меняет ли перевалка оборот судов.
5. Доступ: не использует ли модель объект, закрытый для этого участника санкциями или договорами, или объект, которым пользуется соседний проект группы, а не он сам.
6. Поведение: исполняет ли модель решение гендиректора и учтено ли, где компания на самом деле поступает иначе.
JSON: {{"say": "реплика Евы", "ok": true, "issues": ["что исправить, конкретно"]}}"""
        out, _ = llm(c["id"], "eva", task, web=False, effort="medium", max_out=6000)
        plan["fc_critic"] = True
        issues = [str(x)[:400] for x in (out.get("issues") or []) if x][:8]
        if not out.get("ok") and issues:
            plan.update(fc_model_done=False, fc_redo=True, fc_fix=issues)
            log(c["id"], "eva", "gate", out.get("say") or "Прогнозная модель возвращена на доработку.", {"fixes": issues})
        else:
            log(c["id"], "eva", "say", out.get("say") or "Прогнозную модель пропускаю.")
        return save_plan(c, plan)
    fc_model = db.one("SELECT result FROM aj_tools WHERE id=?", (plan.get("fc_tool"),)) if plan.get("fc_tool") else None
    task = base + f"""

РАСЧЁТ ПРОГНОЗНОЙ МОДЕЛИ ДЕТЕКТИВА:
{(fc_model or {}).get('result') or '(не посчиталась — опирайся на основные модели)'}

Ты — Детектив. Прогноз ставишь ты сам, по своей прогнозной модели. По каждому вопросу: конкретный ответ (число, место, да/нет), диапазон P10–P90 для чисел, вероятность, срок, сигналы проверки. Никаких «возможно» без числа. Если честно предсказать нельзя — так и скажи и назови, каких данных не хватает.
В drivers перечисли, на чём держится ответ, и для каждого — источник: улика [E…], норма [N…], модель [M…] или «допущение». Прогноз, который держится только на допущениях, будет опубликован как версия, а не как прогноз.
Срок пиши так, чтобы его можно было проверить: дата «до 31.12.2027», квартал «II кв. 2027» или год.
{ajcalib.text()}
JSON:
{{"say": "реплика Детектива",
 "forecasts": [{{"question": "вопрос", "answer": "точный ответ одной фразой", "value": число или null, "unit": "единицы",
   "low": число или null, "high": число или null, "probability": 0.0–1.0, "horizon": "к какому сроку", "basis": "на чём держится",
   "signals": "что увидим, если прогноз верен / неверен", "drivers": [{{"what": "фактор", "source": "E…|N…|M…|допущение"}}], "about": "сущность картотеки, о которой прогноз"}}]}}"""
    out, _ = llm(c["id"], "detective", task, web=False, effort="medium", max_out=16000)
    n = versions = 0
    for f in out.get("forecasts") or []:
        if not isinstance(f, dict) or not f.get("question") or not f.get("answer"):
            continue
        p = _num(f.get("probability"))
        if p is not None and p > 1:
            p = p / 100
        drivers = [d for d in (f.get("drivers") or []) if isinstance(d, dict)][:10]
        refs = [str(d.get("source") or "").strip() for d in drivers]
        grounded = [r for r in refs if re.fullmatch(r"[ENM]\s*\d+", r, re.I)]
        grade = "forecast" if grounded else "version"
        versions += grade == "version"
        links = {"by": grounded[:8], "about": str(f.get("about") or "")[:120], "drivers": drivers}
        db.run("INSERT INTO aj_forecasts(case_id,question,answer,value,unit,low,high,probability,horizon,basis,signals,links,grade,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (c["id"], str(f["question"])[:300], str(f["answer"])[:600], _num(f.get("value")), str(f.get("unit") or "")[:30],
                _num(f.get("low")), _num(f.get("high")), None if p is None else min(1, max(0, p)), str(f.get("horizon") or "")[:80],
                str(f.get("basis") or "")[:800], str(f.get("signals") or "")[:800], json.dumps(links, ensure_ascii=False), grade, time.time()))
        n += 1
    if not n:
        raise ValueError("Детектив не дал ни одного прогноза")
    log(c["id"], "detective", "say", out.get("say") or "Ставлю на кон.")
    log(c["id"], "detective", "forecast", f"Прогнозов: {n}" + (f", из них {versions} держатся только на допущениях — пойдут как версии" if versions else "") + ". Проверим, когда наступит срок.")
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


def conflicts_for_text(case_id):
    rows = ajconflict.for_case(case_id)[:12]
    if not rows:
        return "(противоречий нет)"
    return "\n".join(f"- [C{r['id']}] {ajconflict.KIND_RU[r['kind']]}: {r['subject']} — А: {r['a'][:200]}; Б: {r['b'][:200]}. "
                     + (f"Разбор: {r['verdict']} — {r['resolution'][:300]}" if r["resolution"] else "НЕ РАЗОБРАНО") for r in rows)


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
{vector_line(plan)}

ЧТО МЫ ВЫУЧИЛИ (кратко): {'; '.join(x['name'] for x in plan.get('concepts', []) if x.get('status') == 'done')}
МОДЕЛИ:
{case_tools_text(c['id'])[:9000]}
УЛИКИ:
{case_evidence_text(c['id'])[:9000]}
СВЕРКА И НАХОДКИ:
{json.dumps({'checks': plan.get('checks', []), 'findings': plan.get('findings', [])}, ensure_ascii=False)[:9000]}
ПРАВОВЫЕ РАМКИ:
{case_norms_text(c['id'])[:5000]}
ПРОВЕРКА РЕАЛЬНОСТИ И САНКЦИИ:
{case_reality_text(plan)[:5000]}
РЕШЕНИЕ ГЕНДИРЕКТОРА И КАК ПОСТУПАЕТ КОМПАНИЯ:
{ceo_text(plan)[:4000]}
{('Ева вернула текст. Исправь: ' + '; '.join(fixes)) if fixes else ''}

РЫНОК И ДЕНЬГИ (Экономист; котировки посчитаны сервером, [A…] — странности рынка):
{case_market_text(c, plan, 4000)}
КОМУ ВЫГОДНО (версии Экономиста, на которые сильно указывают и его модель, и модель Детектива; только их можно писать — с пометкой [версия] и формулировкой «мог заработать», без обвинений):
{chr(10).join(f"- {b['who']}: {b['how']} [{', '.join(b['by'])}]" for b in plan.get('beneficiaries') or [] if b.get('publish')) or '(таких версий нет — раздел «Кому выгодно» не пиши)'}
СОПОСТАВЛЕНИЕ НОВОСТЕЙ С МОДЕЛЯМИ: {json.dumps(plan.get('matches', []), ensure_ascii=False)[:3000]}
{memo_text(plan, 'journalist', 2000)}

ПРОГНОЗЫ РЕДАКЦИИ (главное в выпуске):
{case_forecasts_text(c['id'])[:6000]}

ПРОТИВОРЕЧИЯ ДЕЛА (разобранные — с ответом Детектива; неразобранные важные обязательно в «Где не сходится»):
{conflicts_for_text(c['id'])}

КАРТОТЕКА (связи и расхождения чисел — для цифр и «где не сходится»; сам граф читателю не показываем):
{ajgraph.context_text(c['id'], plan, 3500) or '(пусто)'}

КАК ПИСАТЬ. Ты пишешь для живого читателя, а не отчёт для проверяющего. Ориентир — хороший деловой журнал: история с героем и ставкой, где цифры работают на сюжет.
- Начни с истории: конкретная сцена, поразительная цифра или парадокс, из-за которого читатель не закроет страницу. Не начинай с «В этом выпуске мы…» и не пересказывай метод.
- Первые три абзаца отвечают: что случилось, почему это важно читателю, какой наш главный вывод и с какой вероятностью.
- Простые слова. Короткие абзацы по 2–4 предложения. Одна мысль — одно предложение, одно важное число — одно предложение, и сразу человеческое объяснение, что это число значит («это как если бы…», «столько же, сколько…»).
- Никакого канцелярита и внутренней кухни: без «модель [M1] отвечает на вопрос», «приложение», «воспроизводимая проверка», «в рамках», «данный», «осуществляет». Говори «мы посчитали», «мы проверили», «по нашей оценке».
- Внутренние номера [E12], [M3], [A5.1], [Q2], [L4], [C7] — только для тебя. В тексте их НЕТ. Факт подтверждай обычной ссылкой Markdown [слова](адрес) из улик.
- Пометка [факт]/[расчёт]/[прогноз]/[версия] обязательна для каждого утверждения, но ставится В КОНЦЕ утверждения перед точкой, как сноска: «Порог достижим уже весной [расчёт].» Никогда не начинай предложение с пометки. В заголовке и лиде пометок нет.
- Формулы в основном тексте не пиши — объясняй словами и числами. Если без формулы нельзя, она идёт только в раздел «Как мы считали», в LaTeX: \\( … \\) внутри строки или \\[ … \\] отдельной строкой. Код, псевдокод и названия переменных читателю не показываем.
- Заголовки разделов — живые и про суть именно этой истории («Почему хватит одной акции», «Кто продаёт первым»), а не шаблон. Обязательные по смыслу блоки (каждый своим живым заголовком): что мы нашли и почему это важно; как устроены цифры; что говорит реальность — что уже есть, строится или опровергнуто; деньги и рынок; санкции и право — только если они здесь что-то меняют; «на месте гендиректора» — мысленный эксперимент редакции (пометка [версия] или [расчёт], не слова реального руководства), только если он помогает истории; кому выгодно — только если выше есть такие версии; где не сходится. Три заголовка фиксированные: «Наш прогноз» (таблица вопрос / прогноз / диапазон / вероятность / срок и пара фраз к каждой строке; версии на одних допущениях — отдельно с пометкой [версия]), «Как мы считали» (сюда и только сюда — оговорки, допущения, формулы) и «Источники».
- Главное: выпуск отвечает на главный вопрос — числом, рейтингом или да/нет — уже в заголовке и лиде. «Данных нет» — не находка; если данных не хватает, дай лучшую оценку со стороны с диапазоном и скажи, на чём она держится.
- Ссылки — только из улик и заметок выше. Люди — только в публичной роли.

ГРАФИКИ — главное, что объясняет цифры. Читатель должен увидеть вывод глазами, не читая абзац.
- Обязательно 2–4 своих графика по числам из улик и моделей (не придумывай чисел), каждый — к одной мысли: сравнение «было/стало», сценарии, вклад частей в итог, путь к порогу. Блок:
```chart
{{"type": "column|bar|line", "title": "вывод одной фразой, например: «Одного пакета хватает, чтобы перейти порог»", "unit": "единицы", "labels": ["2025", "2026", "2027"], "series": [{{"name": "ряд", "values": [1.96, 2.63, 5.0]}}], "caption": "что видно на графике и почему это важно", "source": "кто дал числа: отчёт компании, расчёт редакции"}}
```
- Схема цепочки — если в истории есть путь товара или денег, владение или закрытые санкциями узлы: блок
```scheme
{{"title": "…", "nodes": [{{"id": "a", "label": "Сабетта", "note": "погрузка", "kind": "main"}}, {{"id": "b", "label": "Объект", "note": "чей", "kind": "closed"}}], "edges": [{{"from": "a", "to": "b", "label": "закрыто санкциями", "kind": "closed"}}], "caption": "…"}}
```
  kind узла: main — объект расследования, closed — закрыто для участника, пусто — обычный.
- Готовые рисунки редакции ставь отдельной строкой там, где о них речь: [[график: рынок]] — цена бумаги за год с резкими движениями, [[график: прогнозы]] — наши вероятности и диапазоны, [[график: M12]] — рисунок модели с этим номером (номера моделей — из списка МОДЕЛИ). Если не поставишь, рисунок встанет сам, но хуже.
- Сравнения — таблицами Markdown с единицами в заголовках.
Фотографии ты подберёшь следующим шагом — в тексте их не упоминай.
Заголовок — до 100 знаков, начинается с «А ты знал, что…», без пометок и номеров. Тон: цеплять, а не нудеть.

Ответ — ТОЛЬКО текст выпуска в Markdown, без JSON и без пояснений. Первая строка — «# А ты знал, что…» (заголовок), вторая — «Коротко: …» (3–7 слов для обложки журнала, суть находки), затем лид из 2–3 предложений строками, начинающимися с «> », затем текст."""
    out, _ = llm(c["id"], "journalist", task, web=False, effort="medium", max_out=32000, plain=True)
    title, lead, body = split_article(out["_text"], plan.get("target") or c["title"])
    from . import ajprint
    title, lead = ajprint.strip_marks(title), ajprint.strip_marks(lead)
    short = ""
    m = re.match(r"^\s*Коротко:\s*(.+?)\s*(?:\n|$)", body)
    if m:
        short, body = m.group(1).strip(" .«»")[:90], body[m.end():].lstrip()
        if body.startswith(">") and not lead:
            _, lead, body = split_article("# x\n" + body, title)
    if len(body) < 300:
        raise ValueError("Журналист не прислал текст выпуска" + (" (ответ обрезан по длине)" if out.get("_cut") else ""))
    urls = known_urls(c["id"], plan)
    plan["draft"] = {"title": title, "short": short, "lead": lead, "body": strip_unknown_links(body, urls)[:60000]}
    log(c["id"], "journalist", "say", "Текст готов. Прогнозы Детектива — в центре выпуска, графики моделей на месте.")
    log(c["id"], "journalist", "draft", f"Черновик: «{plan['draft']['title']}».")
    save_plan(c, plan, "review" if plan.get("art_done") else "art")


TEMPLATE_HEADS = ("с чего мы начали", "что говорит физика", "модель и реальность", "санкции и право", "на месте гендиректора",
                  "деньги и рынок", "где не сходится", "как проверить нас")


def style_fixes(d):
    """Редакторская проверка кодом: то, что делает выпуск роботизированным, ловится без ИИ и уходит Журналисту правкой."""
    fixes, body, title = [], d.get("body") or "", d.get("title") or ""
    codes = re.compile(r"\[\s*[MAQLCEN]\d+(?:\.\d+)?(?:\s*[,;]\s*[MAQLCEN]\d+(?:\.\d+)?)*\s*\]")
    label = r"\[(?:факт|расчёт|расчет|прогноз|версия)\]"
    if re.search(label, title, re.I) or codes.search(title) or len(title) > 120:
        fixes.append("Заголовок: до 100 знаков, без пометок [расчёт] и номеров — это обложка, а не протокол")
    if re.search(label, d.get("lead") or "", re.I):
        fixes.append("Лид без пометок: он пересказывает главное человеческим языком")
    n_codes = len(codes.findall(body))
    if n_codes:
        fixes.append(f"Убери из текста внутренние номера [E…]/[M…]/[A…] ({n_codes} шт.): читателю они ничего не говорят; факт подтверждай обычной ссылкой [слова](адрес), модель называй «наш расчёт»")
    head_n = sum(1 for ln in body.splitlines() if ln.startswith("#") and any(t in ln.lower() for t in TEMPLATE_HEADS))
    if head_n >= 3:
        fixes.append("Заголовки разделов шаблонные — дай живые заголовки про суть этой истории (фиксированные только «Наш прогноз», «Как мы считали», «Источники»)")
    starts = len(re.findall(r"(?:^|[.!?…]\s+|^[-*>]\s+)" + label, body, re.I | re.M))
    if starts >= 3:
        fixes.append(f"Пометки стоят в начале предложений ({starts} раз) — перенеси каждую в конец утверждения, перед точкой, как сноску")
    head, _, tail = body.partition("Как мы считали")
    if re.search(r"\\\(|\\\[|\$\$|\\frac|\\sum|\\sigma", head):
        fixes.append("Формулы в основном тексте — объясни словами и числами, а формулы перенеси в раздел «Как мы считали»")
    if body.count("```chart") < 2:
        fixes.append("Добавь 2–4 графика ```chart по числам из улик и моделей: каждый поясняет одну главную цифру (сравнение, сценарии, путь к порогу)")
    return fixes


def step_review(c, plan):
    d = plan["draft"]
    h = hashlib.sha1(d["body"].encode()).hexdigest()[:16]
    if plan.get("integrity_for") != h:
        rep = ajtrust.check_article(c["id"], d["body"], llm_pure, subject_of=lambda cl: subject_of(c["id"], cl), resolve=fact_sources(c["id"]))
        plan["integrity"], plan["integrity_for"] = rep, h
        save_plan(c, plan)
        log(c["id"], "eva", "trust", "Выпуск: " + (ajtrust.summary_line(rep) or "фактов со ссылками не нашла."),
            {"integrity": {k: v for k, v in rep.items() if k != "facts"}, "failed": [{k: f[k] for k in ("claim", "url", "verdict", "note")} for f in ajtrust.failed(rep)]})
    rep = plan.get("integrity") or {}
    bad = ajtrust.failed(rep)
    task = f"""Проверь выпуск перед публикацией.
Заголовок: {d['title']}
Лид: {d['lead']}
Текст:
{d['body'][:30000]}

Чек-лист: (1) каждое утверждение помечено [факт]/[расчёт]/[прогноз]/[версия]; у прогнозов есть диапазон, вероятность и срок; (2) у фактов есть ссылки; (3) версии не выданы за факты; (4) нет частных лиц и личной жизни, люди — только в публичной роли; (5) утечки — только опубликованные; (6) расчёты опираются на модели редакции; (7) нет готовых обвинений в преступлениях без решения суда или официального документа; (8) заголовок и лид отвечают на главный вопрос расследования ({plan.get('question')}) числом, рейтингом или да/нет — «данных нет» в заголовке не годится; (9) оговорки собраны в «Как мы считали», а не повторяются в каждом абзаце; (10) прогнозы, которые держатся только на допущениях, не поданы как главная ставка; (11) текст живой и человеческий: начинается с истории или поразительной цифры, а не с метода; нет канцелярита и внутренней кухни («модель [M1] отвечает», «приложение», «воспроизводимая проверка»); заголовки разделов живые, а не шаблон; каждое важное число объяснено по-человечески; формулы только в «Как мы считали»; есть 2–4 графика, которые поясняют главные цифры; мысленный эксперимент гендиректора, если он есть, не выдан за слова реального руководства. Сухой, роботизированный текст — повод вернуть с конкретными правками; (12) факты не перенесены с одного юрлица или проекта на другое; ни один вывод не опирается на объект, закрытый для участника санкциями или договорами; (13) ни одно утверждение не противоречит урокам редакции [L…] — если противоречит, это ошибка, верни текст.
Сверка фактов с источниками (сделана кодом и отдельной проверкой): {ajtrust.summary_line(rep) or 'фактов со ссылками нет'}
{chr(10).join(f"- не подтверждено: «{f['claim'][:200]}» — {f['note'][:160]}" for f in bad[:10])}
JSON: {{"say": "реплика Евы", "ok": true, "fixes": ["что исправить"]}}"""
    out, _ = llm(c["id"], "eva", task, web=False, effort="low", max_out=6000)
    src_fixes = [f"Факт «{f['claim'][:160]}» не подтверждается своим источником ({ajtrust.VERDICTS[f['verdict']]}: {f['note'][:160]}) {f['url']} — "
                 "найди подтверждение среди улик, переделай в [версия] или убери" for f in bad[:8]] + \
                [f"Факт «{f['claim'][:160]}» без источника — дай ссылку на улику или норму или переделай в [версия]" for f in ajtrust.unsourced(rep)[:6]] + \
                style_fixes(d)
    if (not out.get("ok") or src_fixes) and not plan.get("revised"):
        plan["fixes"] = (src_fixes + [str(x)[:300] for x in (out.get("fixes") or [])])[:14] or ["Проверь пометки и ссылки"]
        plan["revised"] = True
        log(c["id"], "eva", "gate", (out.get("say") or "Вернула текст на правку.") + (f" Источники не подтвердили {len(bad)} фактов." if bad else ""), {"fixes": plan["fixes"]})
        return save_plan(c, plan, "write")
    body = ajtrust.downgrade(d["body"], rep) if bad else d["body"]
    if bad:
        log(c["id"], "eva", "gate", f"После правки {len(bad)} фактов всё ещё не подтверждаются источником — в тексте их пометка сменена на [версия].")
    urls = sorted(set(known_urls(c["id"], plan).values()))
    if plan.get("rewrite_of"):              # переписали уже вышедший выпуск: та же страница и тот же пост, новый текст
        iid = plan.pop("rewrite_of")
        db.run("UPDATE aj_issues SET title=?, short=?, lead=?, body=?, sources=? WHERE id=?",
               (d["title"], d.get("short") or "", d["lead"], body, json.dumps(urls, ensure_ascii=False), iid))
        if rep:
            ajtrust.save_issue(iid, rep)
        try:
            tg = short_version(c, plan, d, body)
            if tg:
                db.run("UPDATE aj_issues SET tg_text=? WHERE id=?", (tg, iid))
        except Stop:
            raise
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        log(c["id"], "eva", "say", out.get("say") or "Новый текст принят.")
        try:
            if ajpub.refresh_post(iid):
                log(c["id"], "system", "issue", "Подпись поста в Telegram-канале обновлена.")
        except ValueError as e:
            log(c["id"], "system", "error", f"Не удалось обновить пост в Telegram: {e}")
        log(c["id"], "system", "issue", f"Выпуск переписан: «{d['title']}».", {"issue_id": iid})
        db.run("UPDATE aj_cases SET status='done' WHERE id=?", (c["id"],))
        return save_plan(c, plan, "done")
    iid = db.run("INSERT INTO aj_issues(case_id,title,short,lead,body,sources,published_at) VALUES(?,?,?,?,?,?,?)",
                 (c["id"], d["title"], d.get("short") or "", d["lead"], body, json.dumps(urls, ensure_ascii=False), time.time()))
    if rep:
        ajtrust.save_issue(iid, rep)
    plan["issue_id"] = iid
    db.run("UPDATE aj_media SET issue_id=? WHERE case_id=? AND issue_id IS NULL", (iid, c["id"]))
    try:
        tg = short_version(c, plan, d, body)
        if tg:
            db.run("UPDATE aj_issues SET tg_text=? WHERE id=?", (tg, iid))
    except Stop:
        raise
    except Exception:  # noqa: BLE001 — без короткой версии пост соберётся из «Коротко» и лида
        traceback.print_exc()
    log(c["id"], "eva", "say", out.get("say") or "Выпускаем.")
    log(c["id"], "system", "issue", f"Выпуск опубликован: «{d['title']}».", {"issue_id": iid})
    ajseries.on_issue(c["id"])
    if not plan.get("art_done"):                   # дело начато по старому порядку — фото после публикации
        return save_plan(c, plan, "art")
    db.run("UPDATE aj_cases SET status='done' WHERE id=?", (c["id"],))
    save_plan(c, plan, "done")
    ajpub.on_done(iid, log, c["id"])              # автопубликация в Telegram-канал, если включена


def short_version(c, plan, d, body):
    """Ева: короткая версия для Telegram — зацепка, главная цифра или вероятность, без потери пометок."""
    out, _ = llm(c["id"], "eva", f"""Сделай короткую версию выпуска для Telegram-канала. Заголовок пойдёт отдельно — его не повторяй.
Заголовок: {d['title']}
Лид: {d['lead']}
Текст: {body[:14000]}
Правила: 500–800 знаков; первая фраза цепляет; главная находка и прогноз с вероятностью и сроком; факт — фактом, расчёт — «по нашему расчёту», версия — «по нашей версии»; никаких новых чисел и утверждений, которых нет в тексте; без хештегов и эмодзи.
JSON: {{"say": "реплика Евы", "text": "короткая версия"}}""", web=False, effort="low", max_out=3000)
    return str(out.get("text") or "").strip()[:900]


ART_TYPES = ("facility", "vessel", "region", "asset", "technology", "route")


def illustrate(case_id, issue_id, plan, max_photos=4, agent="journalist", draft=None):
    """Журналист подбирает фотографии со свободной лицензией: объекты, суда, порты, карты — не люди.
    Для черновика (issue_id=None) фото привязываются к делу и переходят в выпуск при публикации."""
    i = draft or db.one("SELECT title,body FROM aj_issues WHERE id=?", (issue_id,))
    if not i:
        return 0
    heads = re.findall(r"^##\s+(.+)$", i["body"], re.M)
    ents = []
    tgt = ajgraph.target_id(plan)
    if tgt:
        near = ajgraph.neighborhood([tgt], hops=2, limit=120)
        ids = list(near)
        if ids:
            ph = ",".join("?" * len(ids))
            ents = [r["name"] for r in db.q(f"SELECT name FROM aj_nodes WHERE id IN ({ph}) AND type IN ({','.join('?' * len(ART_TYPES))}) LIMIT 30", (*ids, *ART_TYPES))]
    task = f"""Ты — арт-редактор журнала. Подбери фотографии к выпуску «{i['title']}».
Разделы: {'; '.join(heads)}
Объекты из картотеки: {'; '.join(ents) or '—'}
Фото ищем в Wikimedia Commons (свободные лицензии). Только объекты: порты, терминалы, заводы, суда и их классы, ледокольная проводка, карты, ландшафты региона. Никаких людей, логотипов и обложек.
Дай {max_photos + 2} запросов на английском (как называют файлы в Commons), каждый — к разделу, где фото поможет читателю, и подпись по-русски: что на фото — так, чтобы подпись была верна для любого снимка по этому запросу.
JSON: {{"say": "реплика", "photos": [{{"query": "Sabetta port", "section": "точное название раздела", "caption": "Порт Сабетта на полуострове Ямал"}}]}}"""
    out, _ = llm(case_id, agent, task, web=False, effort="low", max_out=4000)
    used = {m["page_url"] for m in db.q("SELECT page_url FROM aj_media")}
    n = 0
    for ph_ in (out.get("photos") or [])[:max_photos + 2]:
        if n >= max_photos or not isinstance(ph_, dict) or not ph_.get("query"):
            continue
        try:
            cands = ajmedia.search(str(ph_["query"])[:120])
        except Exception:  # noqa: BLE001 — Commons недоступен: выпуск остаётся без фото
            traceback.print_exc()
            continue
        for cand in cands:
            if cand["page_url"] in used:
                continue
            try:
                if ajmedia.save(case_id, issue_id, cand, str(ph_.get("section") or ""), str(ph_.get("caption") or cand["title"]), str(ph_["query"])):
                    used.add(cand["page_url"])
                    n += 1
                    break
            except Exception:  # noqa: BLE001
                traceback.print_exc()
    return n


def step_art(c, plan):
    iid = plan.get("issue_id")
    if iid:                                        # дело начато по старому порядку: выпуск уже вышел, фото — после
        n = illustrate(c["id"], iid, plan, agent="journalist")
        log(c["id"], "journalist", "say", f"Подобрал фотографии со свободной лицензией: {n}." if n else "Подходящих фотографий со свободной лицензией не нашлось.")
        db.run("UPDATE aj_cases SET status='done' WHERE id=?", (c["id"],))
        save_plan(c, plan, "done")
        ajpub.on_done(iid, log, c["id"])
        return
    d = plan.get("draft") or {}
    db.run("DELETE FROM aj_media WHERE case_id=? AND issue_id IS NULL", (c["id"],))
    n = illustrate(c["id"], None, plan, agent="journalist", draft={"title": d.get("title") or c["title"], "body": d.get("body") or ""})
    plan["art_done"] = True
    log(c["id"], "journalist", "say", (f"Подобрал фотографии со свободной лицензией: {n}. " if n else "Свободных фотографий не нашлось — выпуск держится на графиках и схемах. ")
        + "Графики моделей на месте. Ева, выпуск твой.")
    save_plan(c, plan, "review")


STEPS = {"brief": step_brief, "study": step_study, "law": step_law, "model": step_model, "market": step_market, "field": step_field, "match": step_match,
         "recalc": step_recalc, "verify": step_verify, "check": step_check, "ceo": step_ceo, "approve": step_approve, "forecast": step_forecast,
         "write": step_write, "art": step_art, "review": step_review}


def next_case():
    return db.one("SELECT * FROM aj_cases WHERE status IN ('active','queued') ORDER BY CASE status WHEN 'active' THEN 0 ELSE 1 END, id LIMIT 1")


def tick():
    """Один шаг редакции. True — сделан шаг, False — работы нет или нельзя работать."""
    if not db.get_setting("aj_paused", False):
        try:
            if exam_tick():             # допуск модели — раньше работы по делам
                return True
        except Stop as e:
            engine_state("stopped", str(e))
            return False
    c = next_case()
    if not c and not db.get_setting("aj_paused", False) and time.time() > (db.get_setting("aj_series_retry_at") or 0):
        try:
            if ajseries.work(llm, log, engine_state):       # серии: найти темы или взять следующую
                return True
        except Stop as e:
            engine_state("stopped", str(e))
            return False
        except Exception as e:  # noqa: BLE001 — сбой серии не должен крутиться вхолостую: пишем и ждём 15 минут
            traceback.print_exc()
            db.set_setting("aj_series_retry_at", time.time() + 900)
            s = db.one("SELECT root_case_id FROM aj_series WHERE status='active' ORDER BY id LIMIT 1")
            if s:
                log(s["root_case_id"], "system", "error", f"Серия: сбой при поиске тем — {str(e)[:300]}. Повторю через 15 минут.")
        c = next_case()
    if not c and not db.get_setting("aj_paused", False):
        try:
            if ajscout.work(llm, log, engine_state, _clean_url):     # Поисковик: свежие поводы, пока редакция свободна
                return True
        except Stop as e:
            engine_state("stopped", str(e))
            return False
        except Exception:  # noqa: BLE001 — сбой Поисковика не останавливает редакцию; следующий заход по расписанию
            traceback.print_exc()
            db.set_setting("aj_scout_last", time.time())
        c = next_case()
    if not c:
        try:
            if graph_backfill():
                return True
        except Stop as e:
            engine_state("stopped", str(e))          # причина остановки видна на главной журнала
            return False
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


class LessonIn(BaseModel):
    text: str = Field(min_length=5, max_length=2000)
    subject: str = Field(default="", max_length=120)
    kind: str = Field(default="fact", pattern="^(fact|rule)$")
    question: str = Field(default="", max_length=800)
    answer_key: str = Field(default="", max_length=600)
    must: str = Field(default="", max_length=200)
    must_not: str = Field(default="", max_length=200)
    active: bool = True


class DraftIn(BaseModel):
    text: str = Field(min_length=5, max_length=2000)


class AskIn(BaseModel):
    question: str = Field(min_length=5, max_length=1000)


class ContinueIn(BaseModel):
    auto: bool = True
    max_issues: int = Field(default=3, ge=1, le=12)


class SeriesIn(BaseModel):
    auto: Optional[bool] = None
    max_issues: Optional[int] = Field(default=None, ge=1, le=12)
    status: Optional[str] = Field(default=None, pattern="^(active|stopped)$")


class ExamIn(BaseModel):
    model: str = Field(max_length=20)


class TgIn(BaseModel):
    token: Optional[str] = Field(default=None, max_length=100)
    chat: Optional[str] = Field(default=None, max_length=100)
    auto: Optional[bool] = None


class TgSendIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class ScoutIn(BaseModel):
    ru_share: Optional[float] = Field(default=None, ge=0.5, le=1)
    on: Optional[bool] = None
    auto: Optional[bool] = None
    every_h: Optional[float] = Field(default=None, ge=0.5, le=48)
    daily: Optional[int] = Field(default=None, ge=0, le=10)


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
            "issue_id": plan.get("issue_id"), "author": (db.one("SELECT email FROM users WHERE id=?", (c["created_by"],)) or {}).get("email"),
            "series_id": c.get("series_id"), "target": plan.get("target")}


def mount(app, current_user, admin_user):

    @app.get("/api/aj")
    def aj_home(u=Depends(current_user)):
        from . import ai
        st = db.get_setting("aj_engine") or {"state": "idle", "msg": "Ждём заказа"}
        fc = db.one("SELECT SUM(status='open') o, SUM(status='hit') h, SUM(status='miss') m FROM aj_forecasts")
        cal = ajcalib.stats()
        return {"series": db.q("SELECT s.id, s.title, s.target, s.auto, s.max_issues, s.status, (SELECT COUNT(*) FROM aj_topics t WHERE t.series_id=s.id AND t.status='proposed') topics, "
                               "(SELECT COUNT(*) FROM aj_cases c JOIN aj_issues i ON i.case_id=c.id WHERE c.series_id=s.id) issues FROM aj_series s ORDER BY s.updated_at DESC LIMIT 20"),
                "issues": db.q("SELECT id,case_id,title,short,lead,trust,published_at FROM aj_issues ORDER BY published_at DESC LIMIT 100"),
                "forecasts": {"open": fc["o"] or 0, "hit": fc["h"] or 0, "miss": fc["m"] or 0, "calib": cal,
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
        team = {a: {"cost": 0.0, "calls": 0, "kinds": {}} for a in TEAM}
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
                "norms": db.q("SELECT * FROM aj_norms WHERE case_id=? ORDER BY id", (cid,)),
                "trust": ajtrust.case_stats(cid),
                "conflicts": ajconflict.for_case(cid),
                "quotes": [{"id": q["id"], "symbol": q["symbol"], "name": q["name"], "why": q["why"], "stats": q["stats"]} for q in ajecon.rows(cid)],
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
        if u["role"] != "admin" and ajpub.MODE != "journal":     # в отдельной редакции лимитов на человека нет — только общий бюджет
            open_n = db.one("SELECT COUNT(*) n FROM aj_cases WHERE created_by=? AND status IN ('queued','active')", (u["id"],))["n"]
            if open_n >= MAX_OPEN_PER_USER:
                raise HTTPException(429, f"У вас уже {open_n} дела в работе. Новое можно заказать, когда одно из них выйдет.")
        t = time.time()
        title = re.sub(r"\s+", " ", b.text.strip())[:90]
        cid = db.run("INSERT INTO aj_cases(title,order_text,kind,status,phase,plan,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                     (title, b.text.strip(), "investigate" if ajpub.MODE == "journal" else b.kind, "queued", "brief", "{}", u["id"], t, t))
        log(cid, "system", "order", "Новый заказ в редакцию" + (" — взгляд извне" if b.kind == "outside" else "") + ".")
        return {"id": cid}

    @app.post("/api/aj/cases/{cid}/continue")
    def aj_continue(cid: int, b: ContinueIn, u=Depends(current_user)):
        c = own_or_admin(cid, u)
        if c["status"] != "done" or not db.one("SELECT 1 FROM aj_issues WHERE case_id=?", (cid,)):
            raise HTTPException(400, "Продолжить можно после выхода выпуска")
        sid = ajseries.start(c, u["id"], b.auto, b.max_issues)
        log(cid, "eva", "say", f"Продолжаем про компанию. Ищу следующие темы" + (" и сама возьму лучшую." if b.auto else " — выберете, какую взять."))
        return {"id": sid}

    def series_own(sid, u):
        s = db.one("SELECT * FROM aj_series WHERE id=?", (sid,))
        if not s:
            raise HTTPException(404, "Серия не найдена")
        if u["role"] != "admin" and s["created_by"] != u["id"]:
            raise HTTPException(403, "Это не ваша серия")
        return s

    @app.get("/api/aj/series/{sid}")
    def aj_series_get(sid: int, u=Depends(current_user)):
        d = ajseries.detail(sid)
        if not d:
            raise HTTPException(404, "Серия не найдена")
        d["can_manage"] = u["role"] == "admin" or d["series"]["created_by"] == u["id"]
        d["engine"] = db.get_setting("aj_engine") or {}
        return d

    @app.put("/api/aj/series/{sid}")
    def aj_series_set(sid: int, b: SeriesIn, u=Depends(current_user)):
        series_own(sid, u)
        for k in ("auto", "max_issues", "status"):
            v = getattr(b, k)
            if v is not None:
                db.run(f"UPDATE aj_series SET {k}=?, updated_at=? WHERE id=?", (int(v) if k == "auto" else v, time.time(), sid))
        return {"ok": True}

    @app.post("/api/aj/series/{sid}/propose")
    def aj_series_propose(sid: int, u=Depends(current_user)):
        series_own(sid, u)
        db.run("UPDATE aj_series SET want_topics=1, status='active', updated_at=? WHERE id=?", (time.time(), sid))
        return {"ok": True}

    @app.post("/api/aj/topics/{tid}/start")
    def aj_topic_start(tid: int, u=Depends(current_user)):
        t = db.one("SELECT * FROM aj_topics WHERE id=?", (tid,))
        if not t:
            raise HTTPException(404, "Тема не найдена")
        series_own(t["series_id"], u)
        if t["status"] != "proposed":
            raise HTTPException(400, "Эта тема уже взята или отклонена")
        cid = ajseries.start_topic(tid)
        log(cid, "system", "order", f"Тема серии взята в работу: «{t['title']}».")
        return {"case_id": cid}

    @app.get("/api/aj/ideas")
    def aj_ideas(u=Depends(current_user)):
        return {"ideas": ajscout.ideas(("hot", "cold"), 60), "settings": ajscout.settings(), "admin": u["role"] == "admin",
                "log": db.q("SELECT id,agent,kind,text,created_at FROM aj_log WHERE case_id IS NULL AND agent IN ('scout','eva') ORDER BY id DESC LIMIT 12")}

    @app.post("/api/aj/ideas/{iid}/take")
    def aj_idea_take(iid: int, u=Depends(admin_user)):
        try:
            cid = ajscout.take(iid, u["id"])
        except ValueError as e:
            raise HTTPException(400, str(e))
        log(cid, "system", "order", "Идея Поисковика взята в работу.")
        return {"case_id": cid}

    @app.post("/api/aj/ideas/{iid}/drop")
    def aj_idea_drop(iid: int, u=Depends(admin_user)):
        db.run("UPDATE aj_ideas SET status='cold', updated_at=?, expires_at=? WHERE id=? AND status='hot'", (time.time(), time.time() + ajscout.KEEP, iid))
        return {"ok": True}

    @app.put("/api/aj/scout")
    def aj_scout_set(b: ScoutIn, u=Depends(admin_user)):
        for k, key in (("on", "aj_scout"), ("auto", "aj_scout_auto"), ("every_h", "aj_scout_every_h"), ("daily", "aj_scout_daily"), ("ru_share", "aj_ru_share")):
            v = getattr(b, k)
            if v is not None:
                db.set_setting(key, v)
        return ajscout.settings()

    @app.post("/api/aj/scout/run")
    def aj_scout_run(u=Depends(admin_user)):
        db.set_setting("aj_scout_last", 0)
        return {"ok": True}

    @app.get("/api/aj/market/check")
    def aj_market_check(symbol: str, u=Depends(admin_user)):
        """Проверка источника котировок с сервера: сколько дней пришло и последняя цена. Ничего не сохраняет."""
        try:
            ser = ajecon.fetch_series(symbol)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "symbol": symbol, "error": str(e)[:300]}
        st = ajecon.stats(ser)
        return {"ok": True, "symbol": symbol, "days": st["n"], "first": st["first"], "last": st["last"], "close": st["close"], "events": st["events"][:3]}

    @app.post("/api/aj/topics/{tid}/reject")
    def aj_topic_reject(tid: int, u=Depends(current_user)):
        t = db.one("SELECT * FROM aj_topics WHERE id=?", (tid,))
        if not t:
            raise HTTPException(404, "Тема не найдена")
        series_own(t["series_id"], u)
        db.run("UPDATE aj_topics SET status='rejected' WHERE id=? AND status='proposed'", (tid,))
        return {"ok": True}

    @app.post("/api/aj/cases/{cid}/stop")
    def aj_stop(cid: int, u=Depends(current_user)):
        own_or_admin(cid, u)
        db.run("UPDATE aj_cases SET status='stopped' WHERE id=? AND status IN ('active','queued')", (cid,))
        log(cid, "system", "stop", "Дело остановлено по решению заказчика.")
        return {"ok": True}

    @app.post("/api/aj/issues/{iid}/rewrite")
    def aj_rewrite(iid: int, u=Depends(admin_user)):
        """Переписать вышедший выпуск по нынешним правилам редакции: те же улики, модели и прогнозы, новый текст.
        Расследование заново не идёт — это одна работа Журналиста и проверка Евы."""
        i = db.one("SELECT case_id FROM aj_issues WHERE id=?", (iid,))
        c = db.one("SELECT * FROM aj_cases WHERE id=?", (i["case_id"],)) if i and i["case_id"] else None
        if not c:
            raise HTTPException(404, "У этого выпуска нет дела — переписывать не из чего")
        if c["status"] in ("active", "queued"):
            raise HTTPException(400, "Дело уже в работе")
        plan = json.loads(c["plan"] or "{}")
        for k in ("revised", "fixes", "integrity", "integrity_for"):
            plan.pop(k, None)
        plan.update(rewrite_of=iid, art_done=True, errors=0)
        db.run("UPDATE aj_cases SET status='queued', phase='write', plan=? WHERE id=?", (json.dumps(plan, ensure_ascii=False), c["id"]))
        log(c["id"], "eva", "say", "Перепишем выпуск живым языком: улики и расчёты те же, текст новый.")
        return {"ok": True, "case_id": c["id"]}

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
        ajconflict.forget_case(cid)
        db.run("DELETE FROM aj_media WHERE case_id=?", (cid,))
        for t in ("aj_log", "aj_evidence", "aj_tools", "aj_issues", "aj_forecasts", "aj_norms"):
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

    @app.get("/journal/{iid}")
    def aj_issue_page(iid: int, request: Request):
        """Выпуск в журнальном формате по короткой ссылке. Без входа — на вход, потом обратно."""
        from fastapi.responses import HTMLResponse, RedirectResponse
        from . import ajprint
        try:
            current_user(request)
        except HTTPException:
            return RedirectResponse(f"/#/journal/issue/{iid}", status_code=303)
        page = ajprint.render(iid)
        if page is None:
            raise HTTPException(404, "Выпуск не найден")
        return HTMLResponse(page, headers={"Cache-Control": "private, no-store"})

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

    @app.get("/api/aj/ask")
    def aj_asks(u=Depends(current_user)):
        capped = u["role"] != "admin" and ajpub.MODE != "journal"
        return {"asks": ajask.recent(u["id"]), "left": max(0, ajask.DAY_LIMIT - ajask.used_today(u["id"])) if capped else None}

    @app.post("/api/aj/ask")
    def aj_ask(b: AskIn, u=Depends(current_user)):
        if u["role"] != "admin" and ajpub.MODE != "journal" and ajask.used_today(u["id"]) >= ajask.DAY_LIMIT:
            raise HTTPException(429, f"Не больше {ajask.DAY_LIMIT} вопросов в сутки")
        try:
            return ajask.ask(u["id"], b.question.strip(), llm_pure)
        except Stop as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(502, str(e))

    @app.get("/api/aj/lessons")
    def aj_lessons(u=Depends(current_user)):
        from . import ai
        exams = db.q("SELECT id,model,reason,status,score_raw,score_taught,cost,created_at,finished_at FROM aj_exams ORDER BY id DESC LIMIT 30")
        return {"lessons": db.q("SELECT * FROM aj_lessons ORDER BY id DESC"), "board": ajlearn.board(), "exams": exams,
                "model": model_key(), "models": {k: v["label"].split(" — ")[0] for k, v in ai.models().items()},
                "pass": ajlearn.PASS, "block": db.get_setting("aj_exam_block"), "admin": u["role"] == "admin"}

    @app.post("/api/aj/lessons/draft")
    def aj_lesson_draft(b: DraftIn, u=Depends(admin_user)):
        try:
            return ajlearn.draft(b.text, llm_pure)
        except Stop as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(502, str(e))

    @app.post("/api/aj/lessons")
    def aj_lesson_add(b: LessonIn, u=Depends(admin_user)):
        now = time.time()
        lid = db.run("INSERT INTO aj_lessons(text,subject,kind,question,answer_key,must,must_not,source,active,created_by,created_at,updated_at) "
                     "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (b.text.strip(), b.subject.strip(), b.kind, b.question.strip(), b.answer_key.strip(), b.must.strip(),
                                                         b.must_not.strip(), "Поправка главного редактора, " + dt.date.today().strftime("%d.%m.%Y"),
                                                         int(b.active), u["id"], now, now))
        if b.question.strip():
            ajlearn.queue(model_key(), "новый урок")
        return {"id": lid}

    @app.put("/api/aj/lessons/{lid}")
    def aj_lesson_edit(lid: int, b: LessonIn, u=Depends(admin_user)):
        if not db.one("SELECT 1 FROM aj_lessons WHERE id=?", (lid,)):
            raise HTTPException(404, "Урок не найден")
        db.run("UPDATE aj_lessons SET text=?,subject=?,kind=?,question=?,answer_key=?,must=?,must_not=?,active=?,updated_at=? WHERE id=?",
               (b.text.strip(), b.subject.strip(), b.kind, b.question.strip(), b.answer_key.strip(), b.must.strip(), b.must_not.strip(), int(b.active), time.time(), lid))
        return {"ok": True}

    @app.delete("/api/aj/lessons/{lid}")
    def aj_lesson_del(lid: int, u=Depends(admin_user)):
        db.run("DELETE FROM aj_lessons WHERE id=?", (lid,))
        return {"ok": True}

    @app.post("/api/aj/exams")
    def aj_exam(b: ExamIn, u=Depends(admin_user)):
        from . import ai
        if b.model not in ai.models():
            raise HTTPException(400, "Нет такой модели")
        eid = ajlearn.queue(b.model, "по запросу администратора")
        if not eid:
            raise HTTPException(409, "Экзамен этой модели уже в очереди или нет уроков с вопросами")
        return {"id": eid}

    @app.get("/api/aj/exams/{eid}")
    def aj_exam_get(eid: int, u=Depends(current_user)):
        e = db.one("SELECT * FROM aj_exams WHERE id=?", (eid,))
        if not e:
            raise HTTPException(404, "Экзамен не найден")
        e["results"] = json.loads(e["results"] or "[]")
        return e

    @app.get("/api/aj/telegram")
    def aj_tg_get(u=Depends(admin_user)):
        st = ajpub.tg_status()
        st["posts"] = db.q("SELECT id, title, published_at, tg_message_id, tg_at FROM aj_issues ORDER BY published_at DESC LIMIT 30")
        return st

    @app.post("/api/aj/telegram/send")
    def aj_tg_send(b: TgSendIn, u=Depends(admin_user)):
        """Свой пост в канал из админки: объявление, анонс, поправка. Простой текст, без разметки."""
        chat = db.get_setting("aj_tg_chat")
        if not chat:
            raise HTTPException(400, "Не задан канал Telegram")
        try:
            res = ajpub.tg_call("sendMessage", {"chat_id": chat, "text": b.text.strip()})
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"message_id": res.get("message_id")}

    @app.put("/api/aj/telegram")
    def aj_tg_set(b: TgIn, u=Depends(admin_user)):
        from . import security
        if b.token is not None:
            t = b.token.strip()
            if t and not re.fullmatch(r"\d{5,15}:[A-Za-z0-9_-]{30,60}", t):
                raise HTTPException(400, "Это не похоже на токен бота от @BotFather")
            db.set_setting("aj_tg_token_enc", security.encrypt(t) if t else None)
        if b.chat is not None:
            ch = b.chat.strip()
            if ch and not re.fullmatch(r"@[A-Za-z0-9_]{4,64}|-100\d{6,20}", ch):
                raise HTTPException(400, "Канал — @имя_канала или числовой id вида -100…")
            db.set_setting("aj_tg_chat", ch or None)
        if b.auto is not None:
            db.set_setting("aj_tg_auto", b.auto)
        return ajpub.tg_status()

    @app.post("/api/aj/telegram/check")
    def aj_tg_check(u=Depends(admin_user)):
        try:
            me = ajpub.tg_call("getMe")
            out = {"bot": "@" + me.get("username", "")}
            ch = db.get_setting("aj_tg_chat")
            if ch:
                chat = ajpub.tg_call("getChat", {"chat_id": ch})
                out["chat"] = chat.get("title") or ch
                adm = ajpub.tg_call("getChatMember", {"chat_id": ch, "user_id": me["id"]})
                out["can_post"] = adm.get("status") in ("administrator", "creator") and adm.get("can_post_messages", adm.get("status") == "creator") is not False
            return out
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/aj/issues/{iid}/telegram")
    def aj_tg_post(iid: int, force: bool = False, u=Depends(admin_user)):
        try:
            return {"message_id": ajpub.post_issue(iid, force=force)}
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.delete("/api/aj/issues/{iid}/telegram")
    def aj_tg_unpost(iid: int, u=Depends(admin_user)):
        """Убрать пост выпуска из канала. Telegram даёт удалять посты бота не старше 48 часов."""
        i = db.one("SELECT tg_message_id FROM aj_issues WHERE id=?", (iid,))
        if not i or not i["tg_message_id"]:
            raise HTTPException(404, "Этот выпуск не публиковался в канале")
        try:
            ajpub.tg_call("deleteMessage", {"chat_id": db.get_setting("aj_tg_chat"), "message_id": i["tg_message_id"]})
        except ValueError as e:
            raise HTTPException(400, str(e) + ". Пост старше 48 часов удалите в самом канале.")
        db.run("UPDATE aj_issues SET tg_message_id=NULL, tg_at=NULL WHERE id=?", (iid,))
        return {"ok": True}

    @app.put("/api/aj/settings")
    def aj_settings(b: AjSettings, u=Depends(admin_user)):
        from . import ai
        if b.limit_usd is not None:
            db.set_setting("aj_limit_usd", b.limit_usd)
        if b.model is not None and b.model in ai.models():
            if b.model != model_key():
                ajlearn.queue(b.model, "смена модели в админке")
            db.set_setting("aj_model", b.model)
        if b.paused is not None:
            db.set_setting("aj_paused", b.paused)
        if b.graph_backfill is not None:
            db.set_setting("aj_graph_backfill", b.graph_backfill)
        return {"ok": True}
