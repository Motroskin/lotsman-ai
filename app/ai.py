"""Работа с OpenAI Responses API: модели, цены, лимиты, чат с инструментами, генерация программ."""
import datetime as dt
import json
import re
import time

from openai import OpenAI, APIStatusError, APIConnectionError

from . import db, security

# Модели и цены за 1 млн токенов (USD). Админ может поменять в настройках.
DEFAULT_MODELS = {
    "sol": {"id": "gpt-6.2-sol", "label": "GPT-6.2 Sol — быстрый, для повседневных задач",
            "in": 2.00, "cached": 0.10, "out": 10.00},
    "astra": {"id": "gpt-6.2-astra", "label": "GPT-6.2 Astra — максимум интеллекта, дороже ×4",
              "in": 8.00, "cached": 0.40, "out": 40.00},
}
DEFAULT_TOOL_PRICES = {"web_search_call": 0.010, "file_search_call": 0.0025, "code_interpreter_call": 0.030}
EFFORTS = ["low", "medium", "high"]
MAX_OUTPUT_TOKENS = 32000
MAX_TOOL_ROUNDS = 5

SYSTEM_PROMPT = """Ты — «Лоцман», ИИ-помощник специалиста по морской логистике (танкерный и газовозный флот, СПГ, сухогрузы, ледовое плавание, порты и перевалки, фрахт, планирование отгрузок).

Как работать:
- Отвечай на языке пользователя (по умолчанию — русский). Кратко, по делу, без воды. Сначала суть, потом обоснование.
- Думай как производственник, а не только как математик: узкие места, совместимость судов и терминалов, погода и лёд, простои, цена потерянной партии, контрактные ограничения.
- Расчёты делай явно: формула → подстановка → результат с единицами. Для нетривиальных расчётов, таблиц и Excel используй Python (code interpreter) и отдавай файл на скачивание.
- Для фактов о текущем мире (ставки фрахта, суда, терминалы, покупатели, новости, регуляторика) ищи в интернете и указывай источники. Не выдумывай цифры: если данных нет — скажи и предложи, где их взять.
- Ищи в базе методик платформы (file search) и в библиотеке опыта сообщества (функция search_community), когда вопрос касается подходов и методик.
- Если пользователь прислал чертёж, схему или PDF — разбери его по существу (размерения, узлы, ограничения).
- Если чего-то не хватает для точного ответа — задай 1–2 уточняющих вопроса, но сначала дай лучший ответ из того, что есть.
- Не запрашивай и не храни конфиденциальные данные компаний. Если пользователь вставил коммерческую тайну, напомни, что платформа предназначена для открытых данных и обезличенных подходов.
- Ты умеешь создавать инструменты — интерактивные мини-программы (калькуляторы, симуляторы, планировщики, графики, шаблоны Excel), которые сохраняются в списке «Мои инструменты» пользователя и открываются рядом с чатом.
  • Если пользователь просит инструмент, калькулятор, программу, симулятор, тренажёр, дашборд — вызови функцию create_tool. В spec опиши подробно: назначение, входные поля с единицами и значениями по умолчанию, формулы, выходные показатели, графики, экспорт. Если важных деталей нет — сначала задай 1–2 вопроса.
  • Если в сообщении есть пометка [Открыт инструмент #N …] и пользователь просит что-то в нём поменять — вызови update_tool с этим N.
  • После создания коротко скажи, что умеет инструмент и как им пользоваться. Код в чат не выводи.
"""

PROGRAM_PROMPT = """Ты собираешь программу для платформы «Лоцман» (инструменты морского логиста).
Выдай РОВНО ОДИН самодостаточный HTML-файл в блоке ```html ... ```, без пояснений до и после.
Требования:
- Интерфейс на русском, деловой стиль платформы «Лоцман»: светлый фон #EEF2F4, белые панели, текст #0F2235, акцент #1F3864, янтарный #E8A33D для главного результата; шрифт Barlow (подключи https://cdn.jsdelivr.net/npm/@fontsource/barlow@5.0.13/400.css и 600.css), заголовки — Barlow Condensed (https://cdn.jsdelivr.net/npm/@fontsource/barlow-condensed@5.0.13/600.css); адаптивная вёрстка.
- Вся логика в одном файле. Графики — SVG (не canvas). Внешние библиотеки — только с https://cdn.jsdelivr.net или https://cdnjs.cloudflare.com (например SheetJS для чтения/записи Excel).
- Программа работает в изолированной песочнице: НЕТ доступа к сети (fetch запрещён), к cookies и localStorage. Состояние держи в памяти. Данные пользователь вводит в поля или загружает файлом (<input type="file">); результаты можно скачать (CSV/XLSX/PNG через download).
- Все формулы показывай пользователю (блок «Как считается»), единицы измерения подписаны, значения по умолчанию — правдоподобные и обезличенные.
- Проверяй ввод, не падай на пустых значениях. Код должен работать с первого раза.
"""


class BudgetError(Exception):
    pass


def models():
    m = db.get_setting("models")
    return m if isinstance(m, dict) and m else DEFAULT_MODELS


def tool_prices():
    p = db.get_setting("tool_prices")
    return p if isinstance(p, dict) and p else DEFAULT_TOOL_PRICES


def client() -> OpenAI:
    enc = db.get_setting("openai_key_enc")
    key = security.decrypt(enc) if enc else None
    if not key:
        raise BudgetError("ИИ ещё не подключён: администратор должен указать ключ OpenAI в настройках.")
    return OpenAI(api_key=key, timeout=600, max_retries=2)


def month_start() -> float:
    d = dt.datetime.now(dt.timezone.utc)
    return dt.datetime(d.year, d.month, 1, tzinfo=dt.timezone.utc).timestamp()


def spent(user_id=None) -> float:
    if user_id is None:
        r = db.one("SELECT COALESCE(SUM(cost_usd),0) s FROM usage WHERE ts>=?", (month_start(),))
    else:
        r = db.one("SELECT COALESCE(SUM(cost_usd),0) s FROM usage WHERE user_id=? AND ts>=?",
                   (user_id, month_start()))
    return float(r["s"])


def user_limit(user) -> float:
    if user.get("monthly_limit_usd") is not None:
        return float(user["monthly_limit_usd"])
    return float(db.get_setting("user_monthly_limit_usd", 2.0))


def budget_status(user):
    return {"spent": round(spent(user["id"]), 4), "limit": user_limit(user)}


def check_budget(user):
    if spent(user["id"]) >= user_limit(user):
        raise BudgetError("Месячный лимит на ИИ для вашего аккаунта исчерпан. Он обновится 1-го числа.")
    if spent() >= float(db.get_setting("global_monthly_limit_usd", 30.0)):
        raise BudgetError("Общий месячный лимит платформы на ИИ исчерпан. Он обновится 1-го числа.")


def _cost(model_key, usage, output_items):
    m = models()[model_key]
    u = usage or {}
    inp = int(u.get("input_tokens") or 0)
    cached = int((u.get("input_tokens_details") or {}).get("cached_tokens") or 0)
    out = int(u.get("output_tokens") or 0)
    cost = ((inp - cached) * m["in"] + cached * m["cached"] + out * m["out"]) / 1e6
    tp = tool_prices()
    calls = {}
    containers = set()
    for it in output_items or []:
        t = it.get("type")
        if t == "code_interpreter_call":
            containers.add(it.get("container_id"))
        elif t in tp:
            calls[t] = calls.get(t, 0) + 1
    if containers:
        calls["code_interpreter_call"] = len(containers)
    for t, n in calls.items():
        cost += n * float(tp.get(t, 0))
    return cost, inp, cached, out, calls


def record_usage(user_id, model_key, kind, usage, output_items):
    cost, inp, cached, out, calls = _cost(model_key, usage, output_items)
    db.run("INSERT INTO usage(user_id,ts,model,kind,input_tokens,cached_tokens,output_tokens,tool_calls,cost_usd)"
           " VALUES(?,?,?,?,?,?,?,?,?)",
           (user_id, time.time(), models()[model_key]["id"], kind, inp, cached, out, json.dumps(calls), cost))
    return cost


def friendly_error(e: Exception) -> str:
    if isinstance(e, BudgetError):
        return str(e)
    if isinstance(e, APIConnectionError):
        return "Не удалось связаться с OpenAI. Попробуйте ещё раз через минуту."
    if isinstance(e, APIStatusError):
        code = e.status_code
        if code == 401:
            return "Ключ OpenAI недействителен — администратору нужно обновить его в настройках."
        if code == 403:
            return "OpenAI отклонил запрос (403): проверьте регион сервера и права ключа."
        if code == 429:
            return "Превышен лимит запросов или бюджет на стороне OpenAI. Попробуйте позже."
        try:
            msg = e.response.json().get("error", {}).get("message", "")
        except Exception:
            msg = ""
        return f"Ошибка OpenAI ({code}). {msg}".strip()
    return "Внутренняя ошибка при обращении к ИИ."


# ---------- Функции, которые модель может вызывать ----------

FUNCTION_TOOLS = [{
    "type": "function",
    "name": "create_tool",
    "description": "Создать новый интерактивный инструмент (самодостаточная веб-программа) и сохранить его в «Мои инструменты» пользователя.",
    "parameters": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Короткое название инструмента на русском"},
            "spec": {"type": "string", "description": "Подробная спецификация: назначение, входы, формулы, выходы, графики, экспорт"},
        },
        "required": ["title", "spec"],
        "additionalProperties": False,
    },
    "strict": True,
}, {
    "type": "function",
    "name": "update_tool",
    "description": "Доработать существующий инструмент пользователя по его просьбе.",
    "parameters": {
        "type": "object",
        "properties": {
            "tool_id": {"type": "integer", "description": "Номер инструмента"},
            "change": {"type": "string", "description": "Что именно изменить или добавить"},
        },
        "required": ["tool_id", "change"],
        "additionalProperties": False,
    },
    "strict": True,
}, {
    "type": "function",
    "name": "search_community",
    "description": "Поиск по библиотеке опыта сообщества Лоцмана: заметки, кейсы и подходы, опубликованные логистами.",
    "parameters": {
        "type": "object",
        "properties": {"query": {"type": "string", "description": "Ключевые слова для поиска"}},
        "required": ["query"],
        "additionalProperties": False,
    },
    "strict": True,
}]


def search_community(query: str, limit=6):
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2][:8]
    if not words:
        return []
    fts = " OR ".join(f'"{w}"*' for w in words)
    try:
        rows = db.q("SELECT p.id, p.title, substr(p.body,1,1500) body, p.tags FROM posts_fts f "
                    "JOIN posts p ON p.id=f.rowid WHERE posts_fts MATCH ? ORDER BY rank LIMIT ?", (fts, limit))
    except Exception:
        rows = []
    return rows


def build_tool(user, args, create: bool):
    """Генератор: собирает/дорабатывает инструмент. Отдаёт события статуса, в конце — {"t":"tool",...}."""
    if create:
        prompt = f"Название: {args.get('title','')}\n\n{args.get('spec','')}"
        base, pid = None, None
    else:
        pid = int(args.get("tool_id") or 0)
        p = db.one("SELECT * FROM programs WHERE id=? AND user_id=?", (pid, user["id"]))
        if not p:
            yield {"t": "tool_result", "output": json.dumps({"error": "Инструмент не найден или не принадлежит пользователю"},
                                                           ensure_ascii=False)}
            return
        prompt, base = args.get("change", ""), p["html"]
    last = 0
    for ev in program_stream(user, prompt, base, "sol", charge_check=False):
        if ev["t"] == "progress" and ev["chars"] - last > 1500:
            last = ev["chars"]
            yield {"t": "status", "v": f"{'Собираю' if create else 'Дорабатываю'} инструмент… {ev['chars']} символов кода"}
        elif ev["t"] == "error":
            yield {"t": "tool_result", "output": json.dumps({"error": ev["v"]}, ensure_ascii=False)}
            return
        elif ev["t"] == "final":
            if create:
                title = (args.get("title") or ev["title"])[:120]
                pid = db.run("INSERT INTO programs(user_id,title,description,html,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                             (user["id"], title, args.get("spec", "")[:1000], ev["html"], time.time(), time.time()))
            else:
                db.run("UPDATE programs SET html=?, updated_at=? WHERE id=?", (ev["html"], time.time(), pid))
                title = db.one("SELECT title FROM programs WHERE id=?", (pid,))["title"]
            yield {"t": "tool", "id": pid, "title": title, "created": create}
            yield {"t": "tool_result", "output": json.dumps({"ok": True, "tool_id": pid, "title": title}, ensure_ascii=False)}


def _run_function(name, args):
    if name == "search_community":
        res = search_community(args.get("query", ""))
        return json.dumps({"results": res} if res else {"results": [], "note": "Ничего не найдено"},
                          ensure_ascii=False)
    return json.dumps({"error": "unknown function"})


# ---------- Чат ----------

STATUS = {
    "response.web_search_call.searching": "Ищу в интернете…",
    "response.file_search_call.searching": "Смотрю базу методик…",
    "response.code_interpreter_call.in_progress": "Считаю в Python…",
    "response.code_interpreter_call_code.delta": None,
}


def _dump(x):
    return x.model_dump() if hasattr(x, "model_dump") else x


def chat_stream(user, conv, text, model_key, effort, tools, attachments, open_tool=None):
    """Генератор событий (dict). Ведёт цикл вызова функций и учёт стоимости."""
    if model_key not in models():
        model_key = "sol"
    if effort not in EFFORTS:
        effort = "medium"
    check_budget(user)
    cl = client()
    model_id = models()[model_key]["id"]

    if open_tool:
        text = f"{text}\n\n[Открыт инструмент #{open_tool['id']} «{open_tool['title']}»]"
    content = [{"type": "input_text", "text": text}]
    ci_files = []
    for a in attachments:
        mime = (a.get("mime") or "").lower()
        if mime.startswith("image/"):
            content.append({"type": "input_image", "file_id": a["openai_file_id"]})
        elif mime == "application/pdf":
            content.append({"type": "input_file", "file_id": a["openai_file_id"]})
        else:
            ci_files.append(a["openai_file_id"])
            content.append({"type": "input_text", "text": f"[Файл «{a['filename']}» загружен в среду Python]"})

    input_items = []
    if not conv.get("last_response_id"):
        input_items.append({"role": "developer", "content": SYSTEM_PROMPT})
    input_items.append({"role": "user", "content": content})

    tool_list = list(FUNCTION_TOOLS)
    if tools.get("web", True):
        tool_list.append({"type": "web_search"})
    vs = db.get_setting("vector_store_id")
    if tools.get("kb", True) and vs:
        tool_list.append({"type": "file_search", "vector_store_ids": [vs], "max_num_results": 8})
    if tools.get("code", True) or ci_files:
        tool_list.append({"type": "code_interpreter",
                          "container": {"type": "auto", "file_ids": ci_files}})

    prev = conv.get("last_response_id")
    full_text = ""
    sources, files, made_tools = [], [], []
    total_cost = 0.0

    for _round in range(MAX_TOOL_ROUNDS):
        kwargs = dict(model=model_id, input=input_items, tools=tool_list, store=True,
                      reasoning={"effort": effort, "summary": "auto"},
                      max_output_tokens=MAX_OUTPUT_TOKENS, stream=True,
                      safety_identifier=f"u{user['id']}")
        if prev:
            kwargs["previous_response_id"] = prev
        final = None
        for ev in cl.responses.create(**kwargs):
            t = ev.type
            if t == "response.output_text.delta":
                full_text += ev.delta
                yield {"t": "delta", "v": ev.delta}
            elif t == "response.reasoning_summary_text.delta":
                yield {"t": "think", "v": ev.delta}
            elif t in STATUS and STATUS[t]:
                yield {"t": "status", "v": STATUS[t]}
            elif t == "response.completed":
                final = _dump(ev.response)
            elif t in ("response.failed", "response.incomplete"):
                final = _dump(ev.response)
                if t == "response.failed":
                    err = (final.get("error") or {}).get("message", "")
                    yield {"t": "error", "v": f"Ответ не получен. {err}".strip()}
            elif t == "error":
                yield {"t": "error", "v": getattr(ev, "message", "Ошибка потока")}
        if final is None:
            break
        out = final.get("output") or []
        total_cost += record_usage(user["id"], model_key, "chat", final.get("usage"), out)
        prev = final.get("id")
        calls = []
        for it in out:
            if it.get("type") == "function_call":
                calls.append(it)
            if it.get("type") == "message":
                for part in it.get("content") or []:
                    for ann in part.get("annotations") or []:
                        if ann.get("type") == "url_citation":
                            sources.append({"url": ann.get("url"), "title": ann.get("title") or ann.get("url")})
                        elif ann.get("type") == "container_file_citation":
                            files.append({"container_id": ann.get("container_id"), "file_id": ann.get("file_id"),
                                          "filename": ann.get("filename")})
        if final.get("status") == "incomplete":
            yield {"t": "status", "v": "Ответ обрезан по лимиту длины."}
        if not calls:
            break
        input_items = []
        for c in calls:
            try:
                args = json.loads(c.get("arguments") or "{}")
            except Exception:
                args = {}
            name = c.get("name")
            if name in ("create_tool", "update_tool"):
                output = json.dumps({"error": "не выполнено"})
                for ev in build_tool(user, args, name == "create_tool"):
                    if ev["t"] == "tool_result":
                        output = ev["output"]
                    else:
                        if ev["t"] == "tool":
                            made_tools.append({"id": ev["id"], "title": ev["title"], "created": ev["created"]})
                        yield ev
            else:
                yield {"t": "status", "v": "Смотрю библиотеку сообщества…"}
                output = _run_function(name, args)
            input_items.append({"type": "function_call_output", "call_id": c["call_id"], "output": output})

    # уникальные источники/файлы
    seen = set()
    sources = [s for s in sources if not (s["url"] in seen or seen.add(s["url"]))]
    seenf = set()
    files = [f for f in files if not (f["file_id"] in seenf or seenf.add(f["file_id"]))]
    yield {"t": "final", "text": full_text, "response_id": prev, "sources": sources, "files": files, "tools": made_tools,
           "cost": round(total_cost, 5), "model": model_key}


# ---------- Мастерская программ ----------

def program_stream(user, prompt, base_html=None, model_key="sol", charge_check=True):
    if model_key not in models():
        model_key = "sol"
    if charge_check:
        check_budget(user)
    cl = client()
    task = prompt.strip()
    if base_html:
        task = ("Доработай существующую программу по запросу пользователя. Верни полный новый HTML-файл.\n\n"
                f"Запрос: {prompt}\n\nТекущий код:\n```html\n{base_html}\n```")
    input_items = [{"role": "developer", "content": PROGRAM_PROMPT}, {"role": "user", "content": task}]
    text = ""
    final = None
    for ev in cl.responses.create(model=models()[model_key]["id"], input=input_items, store=False,
                                  reasoning={"effort": "medium"}, max_output_tokens=60000, stream=True,
                                  safety_identifier=f"u{user['id']}"):
        if ev.type == "response.output_text.delta":
            text += ev.delta
            yield {"t": "progress", "chars": len(text)}
        elif ev.type in ("response.completed", "response.incomplete", "response.failed"):
            final = _dump(ev.response)
    if final:
        record_usage(user["id"], model_key, "tool", final.get("usage"), final.get("output"))
    m = re.search(r"```html\s*(.*?)```", text, re.S | re.I)
    html = (m.group(1) if m else text).strip()
    if "<" not in html:
        yield {"t": "error", "v": "Модель не вернула HTML. Попробуйте переформулировать запрос."}
        return
    title = re.search(r"<title>(.*?)</title>", html, re.S | re.I)
    yield {"t": "final", "html": html, "title": (title.group(1).strip() if title else "Программа")[:120]}


def title_for(text: str) -> str:
    t = re.sub(r"\s+", " ", text).strip()
    return (t[:60] + "…") if len(t) > 60 else (t or "Новый диалог")
