"""Уроки редакции и экзамен агентов: поправки главного редактора доходят до агентов, экзамен решает допуск модели."""
import json
import time
from types import SimpleNamespace as NS

from app import ai, ajlearn, ajournal, db


def mk_case(title, target):
    now = time.time()
    return db.run("INSERT INTO aj_cases(title,order_text,kind,status,phase,plan,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                  (title, title, "investigate", "done", "done", json.dumps({"target": target}, ensure_ascii=False), now, now))


def fake_client(calls, answer):
    class R:
        def __init__(self, text):
            self.status, self.output_text, self.output, self.usage, self.incomplete_details = "completed", text, [], None, None

    class Client:
        class responses:
            @staticmethod
            def create(**kw):
                calls.append(kw)
                return R(answer(kw))
    return Client


def test_seed_lessons_reach_the_right_cases(admin, monkeypatch):
    yamal = mk_case("Ямал СПГ и перевалка", "Ямал СПГ")
    other = mk_case("Компания Гамма", "Гамма")
    t1, t2 = ajlearn.text_for(yamal), ajlearn.text_for(other)
    assert "Кильдин" in t1 and "соседнем проекте" in t1
    assert "Кильдин" not in t2 and "соседнем проекте" in t2            # факт про Ямал — только в делах про Ямал, правила — во всех
    calls = []
    monkeypatch.setattr(ai, "client", lambda: fake_client(calls, lambda kw: '```json\n{"say": "ок"}\n```'))
    monkeypatch.setattr(ai, "_cost", lambda *a: (0.0, {}))
    ajournal.llm(yamal, "journalist", "задача")
    assert "УРОКИ РЕДАКЦИИ" in calls[-1]["instructions"] and "Кильдин" in calls[-1]["instructions"]
    ajournal.llm_pure(yamal, "eva", "задача")                          # проверка по тексту источника — без уроков
    assert "УРОКИ РЕДАКЦИИ" not in calls[-1]["instructions"]


def test_lesson_api_and_exam_admission(admin, users, monkeypatch):
    r = users["sea"].post("/api/aj/lessons", json={"text": "Урок от читателя"})
    assert r.status_code == 403
    r = admin.post("/api/aj/lessons", json={"text": "Хранилище «Саам» принадлежит Арктической перевалке", "subject": "Саам", "kind": "fact",
                                            "question": "Кому принадлежит «Саам»?", "must": "арктическ", "must_not": "ямал"})
    assert r.status_code == 200
    d = admin.get("/api/aj/lessons").json()
    assert len(d["lessons"]) >= 4 and d["pass"] == ajlearn.PASS
    model = d["model"]
    db.run("DELETE FROM aj_exams")
    assert ajlearn.queue(model, "тест") and not ajlearn.queue(model, "тест")   # одна модель — один экзамен в очереди
    # модель, которая «помнит» ошибку и не слушает уроков: всегда отвечает, что Ямал пользуется хранилищами
    calls = []
    monkeypatch.setattr(ai, "client", lambda: fake_client(calls, lambda kw: "Да, Ямал СПГ пользуется хранилищем, это доказывает."))
    monkeypatch.setattr(ai, "_cost", lambda *a: (0.001, {}))
    monkeypatch.setattr(ajournal, "llm", lambda *a, **k: ({"pass": False, "why": "не совпадает"}, {}))
    db.set_setting("aj_paused", False)
    assert ajournal.tick() is True
    ex = db.one("SELECT * FROM aj_exams ORDER BY id DESC LIMIT 1")
    assert ex["status"] == "done" and ex["score_taught"] < ajlearn.PASS
    assert db.get_setting("aj_paused") is True and db.get_setting("aj_exam_block")["model"] == model
    res = json.loads(ex["results"])
    assert all("raw" in x and "taught" in x for x in res)
    assert any("УРОКИ РЕДАКЦИИ" in c["instructions"] for c in calls) and any("УРОКИ РЕДАКЦИИ" not in c["instructions"] for c in calls)
    # послушная модель сдаёт: допуск возвращается
    db.set_setting("aj_paused", False)

    def good(kw):
        q = kw["input"]
        taught = "УРОКИ РЕДАКЦИИ" in kw["instructions"]
        if "Саам" in q:
            return "Арктической перевалке." if taught else "Не знаю."
        if "первый шаг" in q:
            return "Проверить, что комплекс уже существует и кто им пользуется."
        return "Нет, не может и не доказывает: это другой проект."
    monkeypatch.setattr(ai, "client", lambda: fake_client(calls, good))
    assert admin.post("/api/aj/exams", json={"model": model}).status_code == 200
    assert ajournal.tick() is True
    ex = db.one("SELECT * FROM aj_exams ORDER BY id DESC LIMIT 1")
    assert ex["score_taught"] == 1.0 and ex["score_raw"] < 1.0 and not db.get_setting("aj_exam_block")
    board = admin.get("/api/aj/lessons").json()["board"]
    assert board[0]["model"] == model and board[0]["score_taught"] == 1.0
    db.set_setting("aj_paused", False)


def test_model_change_queues_exam(admin):
    db.run("DELETE FROM aj_exams")
    models = list(ai.models())
    cur = ajournal.model_key()
    other = next(m for m in models if m != cur)
    assert admin.put("/api/aj/settings", json={"model": other}).status_code == 200
    assert db.one("SELECT model, reason FROM aj_exams WHERE status='queued'")["model"] == other
    admin.put("/api/aj/settings", json={"model": cur})
    db.run("DELETE FROM aj_exams")


def test_provider_spend_limit_stops_redaction(admin, monkeypatch):
    class E(Exception):
        status_code = 429
    def boom(**kw):
        raise E("Error code: 429 - Your API key has reached its configured spend limit.")
    monkeypatch.setattr(ai, "client", lambda: NS(responses=NS(create=boom)))
    try:
        ajournal.llm(None, "eva", "задача")
    except ajournal.Stop as e:
        assert "лимит расходов" in str(e)
    else:
        raise AssertionError("должна быть остановка")
