"""«А ты знал?»: порядок метода, проверка ссылок, отдельная память и бюджет, права."""
import json

import pytest

from app import ajournal, db

WIKI = "https://ru.wikipedia.org/wiki/Сжиженный_природный_газ"
STD = "https://www.iso.org/standard/12345.html"
NEWS = "https://example-news.org/company/report-2026"


def fake_factory(calls):
    def fake(case_id, agent, task, web=False, effort="medium", max_out=8000, want_code=False, plain=False):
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
        if "Детектив изучил понятие" in task:
            return {"say": "Годится.", "ok": True}, {}
        if "Построй расчётную модель" in task:
            assert "−162" in task, "модель строится по заметкам редакции"
            return {"say": "Считаю.", "name": "Оборот флота", "purpose": "рейсы", "how": "делим год на рейс",
                    "params": [{"name": "v", "value": "19", "unit": "уз", "basis": "допущение"}],
                    "_code": "params={'a': 2}\nresult={'x': params['a'] * 3}\nprint(json.dumps(result))"}, {}
        if "Теперь твой выход: поле" in task:
            return {"say": "В поле.", "evidence": [
                {"claim": "Компания заявила вывоз 20 млн т", "source_url": NEWS, "source_name": "Новости", "date": "2026-11-01", "kind": "media", "reliability": "medium"},
                {"claim": "Слух без ссылки", "source_url": "https://rumor.example/x", "kind": "leak"}]}, {ajournal._clean_url(NEWS): "Новости"}
        if "Сверь улики" in task:
            return {"say": "Не сходится.", "checks": [{"claim": "20 млн т", "model_says": "6", "verdict": "расходится", "comment": "флота мало"}],
                    "findings": [{"text": "Флота не хватает", "label": "расчёт", "basis": "модель"}]}, {}
        if "Построй прогнозную модель" in task:
            return {"say": "Монте-Карло.", "name": "Прогнозная модель", "purpose": "суда", "how": "5000 прогонов",
                    "_code": "print(json.dumps({'суда': {'p50': 9, 'p10': 8, 'p90': 11}}))"}, {}
        if "Твоя работа — точные прогнозы" in task:
            assert "p50" in task, "прогноз опирается на расчёт Детектива"
            return {"say": "Ставлю на кон.", "forecasts": [
                {"question": "Сколько судов понадобится", "answer": "9 судов", "value": 9, "unit": "судов", "low": 8, "high": 11,
                 "probability": 80, "horizon": "2027", "basis": "прогнозная модель", "signals": "фрахт новых судов"},
                {"question": "Будут ли перевалки", "answer": "да, в Мурманске", "probability": 0.7, "horizon": "зима 2027"}]}, {}
        if "Пиши выпуск" in task:
            assert "9 судов" in task, "прогнозы — в центре выпуска"
            return {"_text": "```markdown\n# А ты знал, что флота не хватает?\n\n> Лид.\n\n" + "[прогноз] Нужно 9 судов. " * 20 + f"[факт] Заявлено 20 млн т ([источник]({NEWS})). [версия] См. также [чужое](https://fake.example/a) и https://fake.example/b\n```"}, {}
        if "Проверь выпуск" in task:
            return {"say": "Выпускаем.", "ok": True}, {}
        raise AssertionError("неожиданный шаг: " + task[:80])
    return fake


def run_all(max_ticks=40):
    for _ in range(max_ticks):
        if not ajournal.next_case():
            return
        ajournal.tick()


def test_full_case_follows_method(users, admin, monkeypatch):
    calls = []
    monkeypatch.setattr(ajournal, "llm", fake_factory(calls))
    monkeypatch.setattr(ajournal, "run_code", lambda code: ({"ok": True, "stdout": '{"суда": {"p50": 9}}' if "суда" in code else '{"x": 6}'}, []))
    usage_before = db.one("SELECT COUNT(*) n FROM usage")["n"]
    cid = admin.post("/api/aj/cases", json={"text": "Расследуй компанию Альфа", "kind": "outside"}).json()["id"]
    run_all()
    c = db.one("SELECT * FROM aj_cases WHERE id=?", (cid,))
    assert c["status"] == "done" and c["phase"] == "done", c
    # порядок: в поле (новости) — только после посчитанной модели; учёба и модели — без новостей
    field = [x for x in calls if "Теперь твой выход: поле" in x["task"]]
    assert field and all(x["has_model"] and x["agent"] == "journalist" for x in field)
    first_field = calls.index(field[0])
    assert all("Изучи с нуля" not in x["task"] and "Построй расчётную модель" not in x["task"] for x in calls[first_field:])
    assert all(not x["web"] for x in calls if "Построй расчётную модель" in x["task"])
    # выдуманный факт без найденной ссылки не попал в записную книжку
    note = db.one("SELECT * FROM aj_notes WHERE norm=?", (ajournal.norm_topic("СПГ"),))
    facts = json.loads(note["facts"])
    assert len(facts) == 1 and "162" in facts[0]["text"]
    # новое понятие, найденное по ходу, добавлено в учёбу
    plan = json.loads(c["plan"])
    assert any(x["name"] == "Газовоз" and x["status"] == "done" for x in plan["concepts"])
    # улика без ссылки отброшена; чужие ссылки вырезаны из текста
    assert db.one("SELECT COUNT(*) n FROM aj_evidence WHERE case_id=?", (cid,))["n"] == 1
    issue = users["sea"].get(f"/api/aj/issues/{plan['issue_id']}").json()
    assert NEWS in issue["body"] and "fake.example" not in issue["body"]
    assert issue["title"] == "А ты знал, что флота не хватает?" and issue["lead"] == "Лид."
    # прогнозы: записаны, вероятность в долях, проверку ставит заказчик дела
    fcs = issue["forecasts"]
    assert len(fcs) == 2 and fcs[0]["probability"] == 0.8 and fcs[0]["low"] == 8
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
