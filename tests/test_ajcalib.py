"""Учёт попаданий прогнозов: сроки, проверка со ссылкой, калибровка."""
import datetime as dt
import json
import time

from app import ajcalib, ajournal, ajtrust, db


def test_due_dates():
    d = ajcalib.due_date
    assert d("до 31.12.2026") == dt.date(2026, 12, 31)
    assert d("II кв. 2027") == dt.date(2027, 6, 30) and d("Q3 2027") == dt.date(2027, 9, 30) and d("4 квартал 2026") == dt.date(2026, 12, 31)
    assert d("к лету 2027") == dt.date(2027, 8, 31) and d("декабрь 2026") == dt.date(2026, 12, 31) and d("в мае 2027") == dt.date(2027, 5, 31)
    assert d("2028") == dt.date(2028, 12, 31) and d("скоро") is None


def test_due_forecast_checked_with_source_and_calibration(admin, monkeypatch):
    now = time.time()
    cid = db.run("INSERT INTO aj_cases(title,order_text,kind,status,phase,plan,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                 ("Прогнозы", "x", "investigate", "done", "done", "{}", now, now))
    db.run("DELETE FROM aj_forecasts")
    ins = "INSERT INTO aj_forecasts(case_id,question,answer,low,high,probability,horizon,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)"
    f1 = db.run(ins, (cid, "Сколько вывезет завод?", "около 20 млн т", 18, 22, None, "до 31.12.2025", "open", now))
    f2 = db.run(ins, (cid, "Запустят ли вторую линию?", "да", None, None, 0.8, "2025", "open", now))
    db.run(ins, (cid, "Будущий вопрос", "да", None, None, 0.6, "2099", "open", now))
    assert {f["id"] for f in ajcalib.due()} == {f1, f2}
    url = "https://news.example.org/result"

    def fake(case_id, agent, task, web=False, **k):
        assert agent == "journalist" and web
        if "вывезет" in task:     # агент говорит «hit», но число вне диапазона — решает арифметика
            return {"outcome": "hit", "actual": "вывезли 25 млн т", "value": 25, "quote": "25 млн т", "source_url": url}, {url: "Новости"}
        return {"outcome": "hit", "actual": "линию запустили", "source_url": "https://made-up.example/x"}, {url: "Новости"}
    monkeypatch.setattr(ajournal, "llm", fake)
    monkeypatch.setattr(ajournal, "verify_claim", lambda *a, **k: "ok")
    db.set_setting("aj_paused", False)
    assert ajournal.tick() is True and ajournal.tick() is True
    r1 = db.one("SELECT * FROM aj_forecasts WHERE id=?", (f1,))
    r2 = db.one("SELECT * FROM aj_forecasts WHERE id=?", (f2,))
    assert r1["status"] == "miss" and r1["source_url"] == url and r1["resolved_by"] == "редакция"
    assert r2["status"] == "open" and r2["checked_at"]                  # ссылки не было в поиске — не засчитано, проверим через неделю
    assert f2 not in {f["id"] for f in ajcalib.due()}
    # калибровка: самоуверенная редакция
    for k in range(6):
        db.run(ins.replace("status,", "status,") , (cid, f"Событие {k}", "да", None, None, 0.85, "2020", "hit" if k < 2 else "miss", now))
    st = ajcalib.stats()
    assert st["brier"] is not None and st["bins"][-1]["came"] < st["bins"][-1]["said"]
    assert "самоуверенна" in ajcalib.text()
    assert admin.get("/api/aj").json()["forecasts"]["calib"]["resolved"] >= 7
    db.run("DELETE FROM aj_forecasts")
