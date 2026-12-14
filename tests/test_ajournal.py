"""«А ты знал?»: порядок метода, проверка ссылок, отдельная память и бюджет, права."""
import json

import pytest

from app import ajecon, ajournal, db

WIKI = "https://ru.wikipedia.org/wiki/Сжиженный_природный_газ"
STD = "https://www.iso.org/standard/12345.html"
NEWS = "https://example-news.org/company/report-2026"
LAW = "https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX%3A32026R0261"
PORT = "https://port.example.org/kamchatka-hub"
OFAC = "https://ofac.treasury.gov/recent-actions/20231102"


def fake_factory(calls):
    def fake(case_id, agent, task, web=False, effort="medium", max_out=8000, want_code=False, plain=False, domains=None):
        if "картотеку редакции" in task:
            calls.append({"agent": agent, "web": web, "phase": "graph", "has_model": True, "task": task})
            if "улики с поля" in task:
                return {"entities": [{"name": "ПАО «Компания Альфа»", "type": "company", "aliases": ["Альфа"]}, {"name": "СПГ", "type": "commodity"}],
                        "triples": [{"s": "Компания Альфа", "s_type": "company", "p": "produces", "o": "СПГ", "o_type": "commodity", "source_url": NEWS},
                                    {"s": "СПГ", "s_type": "commodity", "p": "owns", "o": "Компания Альфа", "o_type": "company", "source_url": NEWS},
                                    {"s": "Компания Альфа", "s_type": "company", "p": "sells_to", "o": "Рынок Азии", "o_type": "market", "source_url": "https://made-up.example/x"}],
                        "metrics": [{"entity": "Альфа", "entity_type": "company", "name": "вывоз", "value": 20, "unit": "млн т/год", "year": "2026", "source_url": NEWS}]}, {}
            if "заметку" in task:
                return {"entities": [{"name": "СПГ", "type": "commodity"}],
                        "triples": [{"s": "СПГ", "s_type": "commodity", "p": "produces", "o": "Завод Бета", "o_type": "facility", "source_url": WIKI},
                                    {"s": "СПГ", "s_type": "commodity", "p": "is_a", "o": "Природный газ", "o_type": "concept", "source_url": WIKI}],
                        "metrics": []}, {}
            return {"entities": [], "triples": [], "metrics": []}, {}
        if case_id is None:
            calls.append({"agent": agent, "web": web, "phase": "idle", "has_model": True, "task": task})
            return {"short": "Флота не хватает"}, {}
        phase = db.one("SELECT phase FROM aj_cases WHERE id=?", (case_id,))["phase"]
        has_model = bool(db.one("SELECT 1 FROM aj_tools WHERE case_id=? AND ok=1", (case_id,)))
        calls.append({"agent": agent, "web": web, "phase": phase, "has_model": has_model, "task": task})
        if "поставить расследование" in task:
            return {"say": "Начнём с азов.", "target": "Компания Альфа", "object": "Производитель СПГ.",
                    "question": "Сходится ли заявленный вывоз с флотом?", "concepts": [{"name": "СПГ", "why": "основа"}],
                    "models": [{"name": "Оборот флота", "question": "сколько рейсов в год"}],
                    "field": [{"query": "отчётность компании", "why": "заявленные объёмы"}], "hypotheses": ["вывоз завышен"]}, {WIKI: "СПГ"}
        if "Изучи с нуля" in task:
            return {"say": "Читаю.", "topic": "СПГ", "summary": "Газ, охлаждённый до жидкого состояния.",
                    "facts": [{"text": "Температура хранения около −162 °C", "value": "-162", "unit": "°C", "source_url": WIKI + "?utm_source=x"},
                              {"text": "Выдуманный факт", "value": "1", "unit": "", "source_url": "https://made-up.example/fact"}],
                    "formulas": [{"name": "оборот", "expr": "T = 2L/v + t", "meaning": "плечо, скорость, стоянки"}],
                    "new_concepts": [{"name": "Газовоз", "why": "чем возят"}]}, {ajournal._clean_url(WIKI): "СПГ", ajournal._clean_url(STD): "ISO"}
        if "Сейчас ты изучаешь ПРАВО" in task:
            assert not has_model, "право изучается до моделей"
            return {"say": "Читаю регламент.", "norms": [
                {"act": "Регламент ЕС 2026/261", "article": "ст. 3", "jurisdiction": "ЕС", "applies_to": "импорт российского СПГ", "rule": "запрет импорта по долгосрочным договорам",
                 "effective_from": "2027-01-01", "source_url": LAW},
                {"act": "Выдуманный закон", "rule": "что-то", "source_url": "https://made-up.example/law"}]}, {ajournal._clean_url(LAW): "EUR-Lex"}
        if "проверить РЕАЛЬНОСТЬ" in task:
            return {"say": "Проверяю.", "checks": [{"n": 1, "status": "уже есть", "found": "Перевалочный комплекс работает с 2023 года", "since": "2023", "source_url": PORT, "source_name": "Порт",
                                                    "object": "Хранилище Север", "operator": "Оператор Перевалки", "operator_sanctions": "SDN с 2023",
                                                    "used_by": ["Соседний проект"], "available_to_actor": "нет", "why": "оператор под санкциями, участник им не пользуется",
                                                    "quote": "хранилище обслуживает соседний проект"},
                                                    {"n": 2, "status": "уже есть", "found": "без ссылки", "source_url": "https://made-up.example/p"}]}, {ajournal._clean_url(PORT): "Порт"}
        if "Проверь санкционный статус" in task:
            return {"say": "Списки.", "entities": [{"entity": "Компания Альфа", "jurisdiction": "США", "listed": "да", "list": "SDN", "since": "2023-11-02",
                                                    "details": "блокировка", "source_url": OFAC}]}, {ajournal._clean_url(OFAC): "OFAC"}
        if "ты — генеральный директор" in task:
            assert "недоступно участнику" in task, "гендиректор видит, что хранилище закрыто"
            redo = "Ева вернула решение" in task
            return {"say": "На месте гендиректора.", "situation": "Европа закрывается с 2027 года.",
                    "options": [{"name": "Перевалка через хранилище Север", "feasible": True, "blocked_by": ["E… оператор под санкциями"], "effect": "+9 млн т"},
                                {"name": "Перегрузка с судна на судно", "feasible": True, "effect": "+6 млн т"},
                                {"name": "Ничего не менять", "feasible": True, "effect": "−14 млн т"}],
                    "decision": "Перегрузка с судна на судно" if redo else "Перевалка через хранилище Север", "why": "доступно",
                    "actions": [{"what": "Зафрахтовать обычные газовозы", "when": "2027", "signal": "фрахт"}]}, {}
        if "поставив себя на место генерального директора" in task:
            return {"say": "Смотрю.", "checks": [{"n": 1, "status": "уже делает", "found": "фрахтует суда", "source_url": NEWS, "source_name": "Новости"}]}, {ajournal._clean_url(NEWS): "Новости"}
        if "арт-редактор" in task:
            return {"say": "Подбираю фото.", "photos": [{"query": "LNG carrier", "section": "Наш прогноз", "caption": "Газовоз ледового класса"},
                                                        {"query": "Port", "section": "", "caption": "Порт"}]}, {}
        if "Пересмотри вопросы для прогноза" in task:
            return {"say": "Уточняю.", "questions": ["Сколько судов понадобится в 2027 году", "Будут ли перевалки в 2027 году"]}, {}
        if "критик прогнозной модели" in task:
            return ({"say": "Модель повторяет допущения.", "ok": False, "issues": ["учти запрет ЕС с 2027 года"]} if "учти запрет" not in json.dumps(calls[-6:], ensure_ascii=False)
                    else {"say": "Годится.", "ok": True}), {}
        if "Это ПЕРЕСЧЁТ" in task:
            assert "[E" in task and "Перевалочный комплекс" in task, "пересчёт видит улики и проверку реальности"
            return {"say": "Пересчитываю на данных.", "name": "Оборот флота — на данных", "purpose": "рейсы", "how": "по уликам",
                    "params": [{"name": "объём", "value": "20", "unit": "млн т", "basis": "[E1]"}],
                    "maps": [{"entity": "Компания Альфа", "entity_type": "company", "metric": "вывоз", "unit": "млн т/год", "result_key": "x"}],
                    "_code": "result={'x': 6}\nprint(json.dumps(result))"}, {}
        if "Детектив изучил понятие" in task:
            return {"say": "Годится.", "ok": True}, {}
        if "Построй расчётную модель" in task:
            assert "−162" in task, "модель строится по заметкам редакции"
            return {"say": "Считаю.", "name": "Оборот флота", "purpose": "рейсы", "how": "делим год на рейс",
                    "params": [{"name": "v", "value": "19", "unit": "уз", "basis": "допущение"}],
                    "maps": [{"entity": "Компания Альфа", "entity_type": "company", "metric": "вывоз", "unit": "млн т/год", "result_key": "x"}],
                    "claims": [{"claim": "нужна перевалка на Камчатке", "test": "есть ли перевалочный комплекс"}, {"claim": "нужно 9 судов", "test": "сколько судов есть"}],
                    "_code": "params={'a': 2}\nresult={'x': params['a'] * 3}\nprint(json.dumps(result))"}, {}
        if "Теперь твой выход: поле" in task:
            return {"say": "В поле.", "evidence": [
                {"claim": "Компания заявила вывоз 20 млн т", "source_url": NEWS, "source_name": "Новости", "date": "2026-11-01", "kind": "media", "reliability": "medium"},
                {"claim": "Слух без ссылки", "source_url": "https://rumor.example/x", "kind": "leak"}]}, {ajournal._clean_url(NEWS): "Новости"}
        if "Сверь улики" in task:
            assert "РАСХОЖДЕНИЯ ЧИСЕЛ" in task and "[факт" in task, "сверка видит расхождение расчёта и заявления в картотеке"
            m = db.one("SELECT id FROM aj_tools WHERE case_id=? ORDER BY id LIMIT 1", (case_id,))["id"]
            e = db.one("SELECT id FROM aj_evidence WHERE case_id=? ORDER BY id LIMIT 1", (case_id,))["id"]
            return {"say": "Не сходится.", "checks": [{"claim": "20 млн т", "evidence": f"E{e}", "model": f"M{m}", "model_says": "6", "verdict": "расходится", "comment": "флота мало"}],
                    "hypotheses": [{"id": "H1", "verdict": "подтверждена", "by": [f"M{m}"]}],
                    "findings": [{"text": "Флота не хватает", "label": "расчёт", "basis": "модель", "by": [f"M{m}"], "refutes": [f"E{e}"], "about": ["Альфа"]}]}, {}
        if "Построй прогнозную модель" in task:
            return {"say": "Монте-Карло.", "name": "Прогнозная модель", "purpose": "суда", "how": "5000 прогонов",
                    "_code": "print(json.dumps({'суда': {'p50': 9, 'p10': 8, 'p90': 11}}))"}, {}
        if "Прогноз ставишь ты сам" in task:
            assert "p50" in task, "прогноз опирается на расчёт Детектива"
            return {"say": "Ставлю на кон.", "forecasts": [
                {"question": "Сколько судов понадобится", "answer": "9 судов", "value": 9, "unit": "судов", "low": 8, "high": 11,
                 "probability": 80, "horizon": "2027", "basis": "прогнозная модель", "signals": "фрахт новых судов", "about": "Компания Альфа",
                 "drivers": [{"what": "оборот", "source": "M1"}, {"what": "запрет", "source": "N1"}]},
                {"question": "Будут ли перевалки", "answer": "да, в Мурманске", "probability": 0.7, "horizon": "зима 2027",
                 "drivers": [{"what": "вероятность", "source": "допущение"}]}]}, {}
        if "Пиши выпуск" in task:
            assert "9 судов" in task, "прогнозы — в центре выпуска"
            assert "Санкции" in task and "Перевалочный комплекс" in task, "выпуск видит санкции и проверку реальности"
            return {"_text": "```markdown\n# А ты знал, что флота не хватает?\nКоротко: Флота не хватает\n\n> Лид.\n\n" + "[прогноз] Нужно 9 судов. " * 20 + f"[факт] Заявлено 20 млн т ([источник]({NEWS})). [версия] См. также [чужое](https://fake.example/a) и https://fake.example/b\n```"}, {}
        if "Проверь выпуск" in task:
            return {"say": "Выпускаем.", "ok": True}, {}
        if "Какие биржевые инструменты" in task:
            return {"say": "Смотрю рынок.", "symbols": [{"symbol": "moex:ALFA", "name": "Альфа, акции", "why": "объект"}, {"symbol": "плохой", "name": "?"}],
                    "fin": [{"metric": "выручка", "value": "100", "unit": "млрд руб", "period": "2025", "entity": "Компания Альфа", "source_url": NEWS},
                            {"metric": "выдуманная прибыль", "value": "1", "source_url": "https://made-up.example/fin"}]}, {ajournal._clean_url(NEWS): "Новости"}
        if "Экономист нашёл странность рынка" in task:
            return {"say": "Смотрю, что было в тот день.", "evidence": [{"claim": "За день до падения вышел слух о санкциях", "about": "Компания Альфа", "when": "до",
                                                                          "date": "2026-10-01", "source_url": NEWS, "source_name": "Новости", "interest": "покупатели по дешёвке"}]}, {ajournal._clean_url(NEWS): "Новости"}
        if "Сопоставь новости и улики" in task:
            return {"say": "Свёл.", "matches": [{"kind": "различие", "what": "рынок упал раньше новости", "dates": "2026-10-01", "by": ["A1.1"], "to": "economist", "ask": "проверь, кто продавал"},
                                                 {"kind": "пробел", "what": "в модели нет запрета ЕС", "to": "detective", "ask": "добавь режим после 2027"},
                                                 {"kind": "сходство", "what": "тема сильнее про флот", "to": "eva", "ask": "сместить вектор"}]}, {}
        if "Журналист передал тебе" in task:
            return {"say": "Вектор держим.", "new_vector": "", "to_detective": "Сфокусируйся на флоте"}, {}
        if "кто и как мог заработать" in task:
            m = [r["id"] for r in db.q("SELECT id FROM aj_tools WHERE case_id=? ORDER BY id", (case_id,))]
            eco = db.one("SELECT id FROM aj_tools WHERE case_id=? AND name LIKE 'Экономическая модель%'", (case_id,))["id"]
            det = next(i for i in m if i != eco)
            return {"say": "Считаю.", "beneficiaries": [
                {"who": "Покупатели акций на падении", "how": "+12% за месяц", "strength": "сильно", "by": [f"M{det}", f"M{eco}", "A1.1"]},
                {"who": "Конкурент Бета", "how": "забрал рынок", "strength": "заметно", "by": [f"M{eco}"]}]}, {}
        if "не устарели ли знания" in task:
            return {"say": "Свежего нет.", "fresh": [], "stale_ok": True}, {}
        if "Ты утверждаешь модель для прогноза" in task:
            assert "рынок упал раньше новости" in task, "Ева видит сопоставление Журналиста"
            return {"say": "Утверждаю.", "ok": True, "fixes": []}, {}
        if "короткую версию выпуска для Telegram" in task:
            return {"say": "Коротко.", "text": "По нашему расчёту флота не хватает: нужно 9 судов, вероятность 80%."}, {}
        raise AssertionError("неожиданный шаг: " + task[:80])
    return fake


def run_all(max_ticks=90):
    for _ in range(max_ticks):
        if not ajournal.next_case():
            return
        ajournal.tick()


def test_full_case_follows_method(users, admin, monkeypatch):
    calls = []
    monkeypatch.setattr(ajournal, "llm", fake_factory(calls))
    monkeypatch.setattr(ajournal, "run_code", lambda code: ({"ok": True, "stdout": '{"суда": {"p50": 9}}' if "суда" in code else '{"x": 6}'}, []))
    import math
    days = [f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(300)]
    closes = [100 * math.exp(0.001 * i) * (0.85 if i >= 250 else 1) for i in range(300)]       # резкое падение на 250-й день
    monkeypatch.setattr(ajecon, "fetch_series", lambda sym, fetch=None, days_=None: ([[d, c, 1000.0] for d, c in zip(days, closes)]
                                                                                       if sym == "moex:ALFA" else (_ for _ in ()).throw(ValueError("нет такой бумаги"))))
    usage_before = db.one("SELECT COUNT(*) n FROM usage")["n"]
    cid = admin.post("/api/aj/cases", json={"text": "Расследуй компанию Альфа", "kind": "outside"}).json()["id"]
    run_all()
    c = db.one("SELECT * FROM aj_cases WHERE id=?", (cid,))
    assert c["status"] == "done" and c["phase"] == "done", c
    # порядок: в поле (новости) — только после посчитанной модели; учёба и модели — без новостей
    field = [x for x in calls if "Теперь твой выход: поле" in x["task"]]
    assert field and all(x["has_model"] and x["agent"] == "journalist" for x in field)
    first_field = calls.index(field[0])
    assert all("Изучи с нуля" not in x["task"] and ("Построй расчётную модель" not in x["task"] or "Это ПЕРЕСЧЁТ" in x["task"]) for x in calls[first_field:])
    # право — до моделей; проверка реальности и санкций — первыми в поле; пересчёт — после поля
    law = [i for i, x in enumerate(calls) if "Сейчас ты изучаешь ПРАВО" in x["task"]]
    model = [i for i, x in enumerate(calls) if "Построй расчётную модель" in x["task"] and "Это ПЕРЕСЧЁТ" not in x["task"]]
    reality = [i for i, x in enumerate(calls) if "проверить РЕАЛЬНОСТЬ" in x["task"]]
    recalc = [i for i, x in enumerate(calls) if "Это ПЕРЕСЧЁТ" in x["task"]]
    assert law and max(law) < min(model) and reality and min(reality) < first_field and recalc and min(recalc) > max(i for i, x in enumerate(calls) if x["phase"] == "field")
    assert db.one("SELECT COUNT(*) n FROM aj_norms WHERE case_id=?", (cid,))["n"] == len([x for x in json.loads(c["plan"])["law"]]) * 1
    assert any("критик прогнозной модели" in x["task"] for x in calls) and sum(1 for x in calls if "Построй прогнозную модель" in x["task"]) == 2
    assert all(not x["web"] for x in calls if "Построй расчётную модель" in x["task"])
    # выдуманный факт без найденной ссылки не попал в записную книжку
    note = db.one("SELECT * FROM aj_notes WHERE norm=?", (ajournal.norm_topic("СПГ"),))
    facts = json.loads(note["facts"])
    assert len(facts) == 1 and "162" in facts[0]["text"]
    # новое понятие, найденное по ходу, добавлено в учёбу
    plan = json.loads(c["plan"])
    assert any(x["name"] == "Газовоз" and x["status"] == "done" for x in plan["concepts"])
    # улика без ссылки отброшена; чужие ссылки вырезаны из текста
    assert not db.one("SELECT 1 FROM aj_evidence WHERE source_url LIKE '%rumor%'") and not db.one("SELECT 1 FROM aj_evidence WHERE source_url LIKE '%made-up%'")
    assert any(r["status"] == "есть, но недоступно участнику" and r["url"] == PORT for r in plan["reality"]) and any(r["status"] == "не удалось проверить" for r in plan["reality"])
    # гендиректор: закрытый вариант не принимается, решение — среди доступных, сверено с реальностью
    assert plan["ceo"]["decision"] == "Перегрузка с судна на судно" and plan["ceo_redo"]
    assert not next(o for o in plan["ceo"]["options"] if o["name"].startswith("Перевалка"))["feasible"], "вариант с blocked_by закрыт"
    assert plan["ceo_check"][0]["status"] == "уже делает"
    from app import ajgraph
    alpha = ajgraph.find("Компания Альфа")
    assert json.loads(db.one("SELECT props FROM aj_nodes WHERE id=?", (alpha["id"],))["props"])["sanctions"][0]["jurisdiction"] == "США"
    assert db.one("SELECT subject FROM aj_evidence WHERE kind='sanctions' AND case_id=?", (cid,))["subject"] == "Компания Альфа"
    assert plan["sanctions"][0]["listed"] == "да" and db.one("SELECT 1 FROM aj_evidence WHERE kind='sanctions'")
    # Экономист: котировки посчитаны кодом, резкое падение найдено, Журналист искал, что было в тот день
    assert plan["market"]["symbols"] == ["moex:ALFA"] and plan["market"]["failed"] and len(plan["market"]["fin"]) == 1
    ev = ajecon.rows(cid)[0]["stats"]["events"]
    assert ev and ev[0]["kind"] == "падение" and ev[0]["move"] < -0.1
    assert db.one("SELECT interest FROM aj_evidence WHERE case_id=? AND claim LIKE '[A%'", (cid,))["interest"] == "покупатели по дешёвке"
    mk = [i for i, x in enumerate(calls) if x["phase"] == "market"]
    assert mk and max(mk) < first_field
    assert all(x["agent"] == "economist" for x in calls if "Какие биржевые инструменты" in x["task"] or "Построй расчётную модель «Экономическая модель»" in x["task"])
    # «кто мог заработать»: в текст — только версия, на которую сильно указывают обе модели
    assert [b["publish"] for b in plan["beneficiaries"]] == [True, False]
    write = next(x["task"] for x in calls if "Пиши выпуск" in x["task"])
    assert "Покупатели акций на падении" in write and "Конкурент Бета" not in write
    # записки: Журналист передал находки Детективу и Экономисту, Ева — Детективу; прогноз ставит Детектив
    assert plan["memo"]["economist"] and len(plan["memo"]["detective"]) == 2
    assert any("Сфокусируйся на флоте" in x["task"] for x in calls if "Это ПЕРЕСЧЁТ" in x["task"])
    assert all(x["agent"] == "detective" for x in calls if "Прогноз ставишь ты сам" in x["task"])
    assert all(x["agent"] == "eva" for x in calls if "Пересмотри вопросы для прогноза" in x["task"])
    appr = [i for i, x in enumerate(calls) if "Ты утверждаешь модель для прогноза" in x["task"]]
    assert appr and appr[0] < min(i for i, x in enumerate(calls) if "Построй прогнозную модель" in x["task"])
    # фото подбирает Журналист до редактуры; короткую версию для Telegram пишет Ева
    art = [i for i, x in enumerate(calls) if "арт-редактор" in x["task"]]
    assert art and calls[art[0]]["agent"] == "journalist" and art[0] < max(i for i, x in enumerate(calls) if "Проверь выпуск" in x["task"])
    assert "9 судов" in db.one("SELECT tg_text FROM aj_issues WHERE id=?", (plan["issue_id"],))["tg_text"]
    issue = users["sea"].get(f"/api/aj/issues/{plan['issue_id']}").json()
    assert NEWS in issue["body"] and "fake.example" not in issue["body"]
    assert issue["title"] == "А ты знал, что флота не хватает?" and issue["lead"] == "Лид."
    # прогнозы: записаны, вероятность в долях, проверку ставит заказчик дела
    fcs = issue["forecasts"]
    assert len(fcs) == 2 and fcs[0]["probability"] == 0.8 and fcs[0]["low"] == 8
    assert fcs[0]["grade"] == "forecast" and fcs[1]["grade"] == "version", "прогноз только на допущениях — версия"
    assert db.one("SELECT short FROM aj_issues WHERE id=?", (plan["issue_id"],))["short"] == "Флота не хватает"
    assert users["rail"].post(f"/api/aj/forecasts/{fcs[0]['id']}", json={"status": "hit"}).status_code == 403
    assert admin.post(f"/api/aj/forecasts/{fcs[0]['id']}", json={"status": "hit", "note": "зафрахтовали"}).status_code == 200
    assert admin.get("/api/aj").json()["forecasts"]["hit"] >= 1
    # читатели видят выпуск и журнал работы
    home = users["rail"].get("/api/aj").json()
    assert any(i["id"] == plan["issue_id"] for i in home["issues"]) and home["admin"] is False
    log = users["sea"].get(f"/api/aj/cases/{cid}").json()["log"]
    assert {r["agent"] for r in log} >= {"eva", "detective", "journalist"}
    # отдельная память: в расходы и поиск платформы ничего не попало
    assert db.one("SELECT COUNT(*) n FROM usage")["n"] == usage_before
    assert not any("СПГ" == it.get("title") for it in users["sea"].get("/api/search?q=СПГ").json().get("items", []))
    # повторное дело переиспользует заметку, а не учит заново
    calls.clear()
    admin.post("/api/aj/cases", json={"text": "Ещё раз про Альфу"})
    run_all()
    assert sum(1 for x in calls if "Изучи с нуля" in x["task"]) == 0


def test_budget_and_pause_stop_the_engine(admin, monkeypatch):
    db.set_setting("aj_limit_usd", 0)
    with pytest.raises(ajournal.Stop):
        ajournal.llm(None, "eva", "x")
    db.set_setting("aj_limit_usd", 100)
    db.set_setting("aj_paused", True)
    with pytest.raises(ajournal.Stop):
        ajournal.llm(None, "eva", "x")
    db.set_setting("aj_paused", False)
    assert admin.put("/api/aj/settings", json={"limit_usd": 50, "paused": True}).status_code == 200
    assert admin.get("/api/aj").json()["budget"]["limit"] == 50
    admin.put("/api/aj/settings", json={"limit_usd": 100, "paused": False})


def test_failures_stop_case_and_resume(admin, monkeypatch):
    def boom(*a, **k):
        raise ValueError("сеть")
    monkeypatch.setattr(ajournal, "llm", boom)
    cid = admin.post("/api/aj/cases", json={"text": "Компания Бета"}).json()["id"]
    for _ in range(6):
        if ajournal.next_case() and ajournal.next_case()["id"] == cid:
            ajournal.tick()
    assert db.one("SELECT status FROM aj_cases WHERE id=?", (cid,))["status"] == "failed"
    assert admin.post(f"/api/aj/cases/{cid}/resume").status_code == 200
    assert admin.post(f"/api/aj/cases/{cid}/stop").status_code == 200
    assert admin.delete(f"/api/aj/cases/{cid}").status_code == 200


def test_everyone_can_order_with_queue_limit(users, admin, monkeypatch):
    u, other = users["rail"], users["sea"]
    ids = [u.post("/api/aj/cases", json={"text": f"Компания {i}"}).json()["id"] for i in range(2)]
    assert u.post("/api/aj/cases", json={"text": "Третья"}).status_code == 429
    assert other.post(f"/api/aj/cases/{ids[0]}/stop").status_code == 403
    assert other.delete(f"/api/aj/cases/{ids[0]}").status_code == 403
    assert u.get(f"/api/aj/cases/{ids[0]}").json()["can_manage"] is True
    assert other.get(f"/api/aj/cases/{ids[0]}").json()["can_manage"] is False
    assert u.post(f"/api/aj/cases/{ids[0]}/stop").status_code == 200
    assert u.post("/api/aj/cases", json={"text": "Теперь можно"}).status_code == 200
    assert u.put("/api/aj/settings", json={"limit_usd": 1000}).status_code == 403
    for cid in [*ids, *[c["id"] for c in u.get("/api/aj").json()["cases"]]]:
        admin.delete(f"/api/aj/cases/{cid}")


def test_parse_tolerates_real_model_output():
    raw = 'Вот описание:\n```json\n{"say": "Считаю", "how": "строка\nс переносом", "params": [1, 2,],}\n```\n```python\nimport json\nprint(json.dumps({"a": "b"}))\n```'
    out = ajournal.parse_json(raw)
    assert out["say"] == "Считаю" and out["params"] == [1, 2]
    assert ajournal.fence(raw).startswith("import json")
    assert ajournal.fence("```markdown\n# Заголовок\nтекст\n```", ("markdown", "md")) == "# Заголовок\nтекст"


def test_llm_retries_cut_off_answer(monkeypatch):
    from types import SimpleNamespace as NS
    from app import ai
    calls = []

    class R:
        def __init__(self, status, text):
            self.status, self.output_text, self.output = status, text, []
            self.incomplete_details = NS(reason="max_output_tokens") if status == "incomplete" else None
            self.usage = None

    class Client:
        class responses:
            @staticmethod
            def create(**kw):
                calls.append(kw)
                return R("incomplete", '```json\n{"say": "обре') if len(calls) == 1 else R("completed", '```json\n{"say": "готово"}\n```')
    monkeypatch.setattr(ai, "client", lambda: Client)
    monkeypatch.setattr(ai, "_cost", lambda *a: (0.01, {}))
    out, _ = ajournal.llm(None, "eva", "задача", max_out=1000, effort="high")
    assert out["say"] == "готово" and calls[1]["max_output_tokens"] == 3000 and calls[1]["reasoning"]["effort"] == "medium"


def test_graph_knowledge_and_reasoning(users, admin, monkeypatch):
    from app import ajgraph
    calls = []
    monkeypatch.setattr(ajournal, "llm", fake_factory(calls))
    monkeypatch.setattr(ajournal, "run_code", lambda code: ({"ok": True, "stdout": '{"суда": {"p50": 9}}' if "суда" in code else 'считаю\n{"x": 6}'}, []))
    cid = admin.post("/api/aj/cases", json={"text": "Расследуй компанию Альфа"}).json()["id"]
    run_all()
    assert db.one("SELECT status FROM aj_cases WHERE id=?", (cid,))["status"] == "done"
    alpha = ajgraph.find("Альфа")
    assert alpha and alpha["type"] == "company" and ajgraph.find("ПАО Компания Альфа")["id"] == alpha["id"], "одна сущность — один узел"
    rels = {(r["s"], r["rel"], r["d"]) for r in db.q("SELECT a.name s, e.rel, b.name d FROM aj_edges e JOIN aj_nodes a ON a.id=e.src JOIN aj_nodes b ON b.id=e.dst")}
    assert ("Компания Альфа", "produces", "СПГ") in rels
    assert ("Завод Бета", "produces", "СПГ") in rels, "связь, записанная наоборот, развёрнута по онтологии"
    assert not any(r[1] == "owns" and r[0] == "СПГ" for r in rels), "связь вне онтологии отброшена"
    assert not ajgraph.find("Рынок Азии"), "связь без подтверждённой ссылки не попала в картотеку"
    # провенанс: факт со ссылкой и номером улики
    e = db.one("SELECT prov FROM aj_edges e JOIN aj_nodes a ON a.id=e.src WHERE a.id=? AND e.rel='produces'", (alpha["id"],))
    pr = json.loads(e["prov"])
    assert pr[0]["l"] == "факт" and pr[0]["u"] == NEWS and pr[0].get("ev")
    # расчёт против заявления: 6 против 20 — расхождение
    cf = ajgraph.conflicts()
    assert cf and cf[0]["calc_vs_fact"] and cf[0]["ratio"] > 3
    # пробелы по компетентностным вопросам превратились в задания для поля
    plan = json.loads(db.one("SELECT plan FROM aj_cases WHERE id=?", (cid,))["plan"])
    assert any(f.get("gap") for f in plan["field"])
    # слой рассуждений: модель, улика, гипотеза, находка, прогноз и их связи
    types = {r["type"] for r in db.q("SELECT n.type FROM aj_nodes n JOIN aj_node_cases nc ON nc.node_id=n.id WHERE nc.case_id=?", (cid,))}
    assert {"model", "evidence", "hypothesis", "finding", "forecast", "note"} <= types
    rr = {r["rel"] for r in db.q("SELECT e.rel FROM aj_edges e JOIN aj_node_cases nc ON nc.node_id=e.src WHERE nc.case_id=?", (cid,))}
    assert {"refutes", "derives_from", "predicts", "supports", "computed_by"} <= rr
    # API: граф дела с вопросами и расхождениями, узел с происхождением, онтология
    g = users["rail"].get(f"/api/aj/graph?case={cid}").json()
    assert g["target"] == alpha["id"] and g["cq"] and g["conflicts"] and len(g["nodes"]) >= 8
    assert all({"s", "d"} <= set(x) or {"src", "dst"} <= set(x) for x in g["edges"])
    d = users["rail"].get(f"/api/aj/graph/node/{alpha['id']}").json()
    assert d["node"]["name"] == "Компания Альфа" and d["cq"] and any(x["rel"] == "produces" for x in d["edges"]) and d["refs"]["evidence"]
    o = users["rail"].get("/api/aj/ontology").json()
    assert any(c["key"] == "vessel" for c in o["classes"]) and any(r["key"] == "transships_at" for r in o["relations"])
    assert users["rail"].get("/api/aj/graph").json()["nodes"]
    assert admin.get("/api/aj").json()["graph"]["nodes"] > 0
    # удаление дела: рассуждения уходят, знания остаются
    admin.delete(f"/api/aj/cases/{cid}")
    assert ajgraph.find("Альфа")
    assert not db.one("SELECT 1 FROM aj_nodes WHERE ref LIKE ?", (f"find:{cid}:%",))


def test_graph_backfill_when_idle(admin, monkeypatch):
    calls = []
    monkeypatch.setattr(ajournal, "llm", fake_factory(calls))
    now = __import__("time").time()
    nid = db.run("INSERT INTO aj_notes(topic,norm,summary,facts,formulas,sources,case_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                 ("Старая заметка", "стар замет", "…", json.dumps([{"text": "СПГ производит завод", "source_url": WIKI}]), "[]", "[]", None, now, now))
    for _ in range(5):
        if not ajournal.tick():
            break
    assert db.one("SELECT graph_at FROM aj_notes WHERE id=?", (nid,))["graph_at"]
    assert any("заметку «Старая заметка»" in c["task"] for c in calls)


def test_issue_reader_page_and_downloads(users, admin, monkeypatch):
    from app import ajprint
    calls = []
    monkeypatch.setattr(ajournal, "llm", fake_factory(calls))
    monkeypatch.setattr(ajournal, "run_code", lambda code: ({"ok": True, "stdout": '{"суда": {"p50": 9}}' if "суда" in code else '{"x": 6}'}, []))
    cid = admin.post("/api/aj/cases", json={"text": "Расследуй компанию Альфа"}).json()["id"]
    run_all()
    iid = json.loads(db.one("SELECT plan FROM aj_cases WHERE id=?", (cid,))["plan"])["issue_id"]
    db.run("UPDATE aj_issues SET body=body || ? WHERE id=?", ("\n\n## Наш прогноз\n\n| A | B |\n|---|---:|\n| [факт] x | 1 |\n\n<script>alert(1)</script> [плохо](javascript:alert(1)) **жирно**", iid))
    r = users["rail"].get(f"/api/aj/issues/{iid}/read")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    page = r.text
    assert "<figure>" in page and "Рис. 1." in page and '<span class="lbl l-fact">факт</span>' in page
    assert "<script>alert" not in page and 'href="javascript' not in page and "<strong>жирно</strong>" in page
    assert '<td class="r">1</td>' in page and "/static/ajprint.js" in page
    d = users["rail"].get(f"/api/aj/issues/{iid}/read?download=1")
    assert "attachment" in d.headers["content-disposition"] and "/static/ajprint.js" not in d.text and "Скачать HTML" not in d.text
    w = users["rail"].get(f"/api/aj/issues/{iid}/docx")
    assert w.status_code == 200 and w.content[:2] == b"PK"
    assert users["rail"].get("/api/aj/issues/99999/read").status_code == 404
    assert "<h2>Раздел</h2>" in ajprint.md("## Раздел") and "<ol>" in ajprint.md("1. раз\n2. два")


def _jpeg(w=1600, h=900):
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (w, h), (200, 190, 170)).save(b, "JPEG")
    return b.getvalue()


def test_commons_license_filter():
    from app import ajmedia
    def page(i, lic, width=2000, restr="", mime="image/jpeg"):
        return {"index": i, "title": f"File:Ship_{i}.jpg", "imageinfo": [{"mime": mime, "width": width, "thumburl": f"https://upload.wikimedia.org/x/{i}.jpg",
                "descriptionurl": f"https://commons.wikimedia.org/wiki/File:Ship_{i}.jpg",
                "extmetadata": {"LicenseShortName": {"value": lic}, "Artist": {"value": "<a href='x'>Ivan</a>"}, "Restrictions": {"value": restr},
                                "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/4.0"}}}]}
    data = {"query": {"pages": {"1": page(1, "CC BY-SA 4.0"), "2": page(2, "CC BY-NC 2.0"), "3": page(3, "CC BY 4.0", restr="personality"),
                                "4": page(4, "CC0", width=500), "5": page(5, "Public domain"), "6": page(6, "All rights reserved")}}}
    out = ajmedia.search("ship", fetch=lambda url: json.dumps(data).encode())
    assert [c["title"] for c in out] == ["Ship 1", "Ship 5"] and out[0]["author"] == "Ivan"


def test_issue_has_photos_charts_and_schemes(users, admin, monkeypatch):
    from app import ajmedia
    calls = []
    monkeypatch.setattr(ajournal, "llm", fake_factory(calls))
    monkeypatch.setattr(ajournal, "run_code", lambda code: ({"ok": True, "stdout": '{"суда": {"p50": 9}}' if "суда" in code else '{"x": 6}'}, []))
    n = {"k": 0}
    def fake_search(q, n_=8, fetch=None):
        n["k"] += 1
        return [{"title": f"Photo {n['k']}", "thumb": f"https://upload.wikimedia.org/p{n['k']}.jpg", "page_url": f"https://commons.wikimedia.org/wiki/File:P{n['k']}.jpg",
                 "license": "CC BY-SA 4.0", "license_url": "https://creativecommons.org/licenses/by-sa/4.0", "author": "Автор", "description": ""}]
    real_save = ajmedia.save
    monkeypatch.setattr(ajmedia, "search", fake_search)
    monkeypatch.setattr(ajmedia, "save", lambda *a, **k: real_save(*a, fetch=lambda u: _jpeg(), **k))
    cid = admin.post("/api/aj/cases", json={"text": "Расследуй компанию Альфа"}).json()["id"]
    run_all()
    c = db.one("SELECT status, phase, plan FROM aj_cases WHERE id=?", (cid,))
    assert c["status"] == "done" and c["phase"] == "done"
    iid = json.loads(c["plan"])["issue_id"]
    assert len(ajmedia.issue_media(iid)) == 2
    chart = '```chart\n{"type": "column", "title": "Вывоз", "unit": "млн т", "labels": ["2025", "2026"], "series": [{"name": "Ямал", "values": [1.96, 2.63]}], "source": "[E1]"}\n```'
    scheme = '```scheme\n{"title": "Цепочка", "nodes": [{"id": "a", "label": "Сабетта", "kind": "main"}, {"id": "b", "label": "Хранилище", "kind": "closed"}], "edges": [{"from": "a", "to": "b", "label": "закрыто"}]}\n```'
    db.run("UPDATE aj_issues SET body=body || ? WHERE id=?", ("\n\n## Графики\n\n" + chart + "\n\n" + scheme + "\n\n```chart\nне json\n```", iid))
    page = users["rail"].get(f"/journal/{iid}").text
    assert 'figure class="photo hero"' in page and "Фото: Автор" in page and "CC BY-SA 4.0" in page
    assert page.count('figure class="data"') >= 2 and "закрыто для участника" in page and "@@FIG@@" not in page and "Рис. 1." in page
    assert "не json" not in page


def test_rewrite_updates_same_issue(users, admin, monkeypatch):
    calls = []
    monkeypatch.setattr(ajournal, "llm", fake_factory(calls))
    monkeypatch.setattr(ajournal, "run_code", lambda code: ({"ok": True, "stdout": '{"суда": {"p50": 9}}' if "суда" in code else '{"x": 6}'}, []))
    cid = admin.post("/api/aj/cases", json={"text": "Расследуй компанию Альфа"}).json()["id"]
    run_all()
    iid = json.loads(db.one("SELECT plan FROM aj_cases WHERE id=?", (cid,))["plan"])["issue_id"]
    n_before = db.one("SELECT COUNT(*) n FROM aj_issues")["n"]
    db.run("UPDATE aj_issues SET title='старый заголовок' WHERE id=?", (iid,))
    assert users["sea"].post(f"/api/aj/issues/{iid}/rewrite").status_code == 403
    assert admin.post(f"/api/aj/issues/{iid}/rewrite").json()["ok"]
    assert admin.post(f"/api/aj/issues/{iid}/rewrite").status_code == 400          # уже в работе
    n_write = sum(1 for x in calls if x.get("agent") == "journalist")
    run_all()
    assert db.one("SELECT COUNT(*) n FROM aj_issues")["n"] == n_before               # тот же выпуск, не новый
    assert db.one("SELECT title FROM aj_issues WHERE id=?", (iid,))["title"] != "старый заголовок"
    assert db.one("SELECT status FROM aj_cases WHERE id=?", (cid,))["status"] == "done"
    assert sum(1 for x in calls if x.get("agent") == "journalist") > n_write


def test_style_fixes_catch_robotic_text():
    fx = ajournal.style_fixes({"title": "А ты знал, что… [расчёт] X", "lead": "", "body": "[расчёт] Да. [факт] Нет. [прогноз] Может. Модель [M1] и \\(P=0\\)."})
    text = " ".join(fx)
    assert "Заголовок" in text and "внутренние номера" in text and "в начале предложений" in text and "Формулы" in text and "графика" in text
    ok = "Живой текст [расчёт].\n\n```chart\n{}\n```\n\n```chart\n{}\n```\n\n## Как мы считали\n\n\\(x\\)"
    assert ajournal.style_fixes({"title": "А ты знал, что X", "lead": "Лид", "body": ok}) == []
