"""Серии: «Продолжить про компанию» — Ева ищет темы, отсекает повторы, сама берёт лучшую и идёт до заданного числа выпусков."""
import json
import time

from app import ajournal, ajseries, db


def done_case(title, target, issue_title, short=""):
    now = time.time()
    cid = db.run("INSERT INTO aj_cases(title,order_text,kind,status,phase,plan,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                 (title, title, "investigate", "done", "done", json.dumps({"target": target, "findings": [{"text": "Флот Arc7 упирается в зимний цикл"}]},
                                                                           ensure_ascii=False), 1, now, now))
    db.run("INSERT INTO aj_issues(case_id,title,short,lead,body,sources,published_at) VALUES(?,?,?,?,?,?,?)",
           (cid, issue_title, short, "", "текст", "[]", now))
    return cid


def test_continue_company_series(admin, users, monkeypatch):
    db.run("UPDATE aj_cases SET status='done' WHERE status IN ('queued','active')")
    cid = done_case("Тета СПГ", "Тета СПГ", "А ты знал, что флот Тета СПГ упирается в зимний цикл?", "зимой флота не хватает")
    assert users["sea"].post(f"/api/aj/cases/{cid}/continue", json={}).status_code == 403          # чужое дело
    r = admin.post(f"/api/aj/cases/{cid}/continue", json={"auto": True, "max_issues": 2})
    assert r.status_code == 200
    sid = r.json()["id"]
    assert admin.post(f"/api/aj/cases/{cid}/continue", json={"auto": True, "max_issues": 2}).json()["id"] == sid   # одна серия на компанию
    seen = []

    def fake(case_id, agent, task, web=False, **k):
        seen.append(task)
        assert agent == "eva" and web and "УЖЕ ВЫШЛО В СЕРИИ" in task and "зимний цикл" in task
        return {"say": "Нашла.", "topics": [
            {"title": "А ты знал, что флот Тета СПГ упирается в зимний цикл?", "open_data": True, "scores": {"novelty": 5, "interest": 5, "verifiable": 5, "consequence": 5}},
            {"title": "А ты знал, кому на самом деле продаёт газ Тета СПГ?", "angle": "покупатели по контрактам", "find": "договоры", "open_data": True,
             "scores": {"novelty": 4, "interest": 5, "verifiable": 4, "consequence": 4}},
            {"title": "А ты знал, сколько стоит страховка танкеров Тета СПГ?", "open_data": True, "scores": {"novelty": 3, "interest": 3, "verifiable": 3, "consequence": 2}},
            {"title": "А ты знал, что пишут во внутренней переписке Тета СПГ?", "open_data": False, "scores": {"novelty": 5, "interest": 5, "verifiable": 1, "consequence": 5}}]}, {}
    monkeypatch.setattr(ajournal, "llm", fake)
    db.set_setting("aj_paused", False)
    assert ajournal.tick() is True                                    # Ева ищет темы
    d = admin.get(f"/api/aj/series/{sid}").json()
    titles = [t["title"] for t in d["topics"] if t["status"] == "proposed"]
    assert len(titles) == 2 and "продаёт газ" in titles[0]          # повтор и закрытая тема отсеяны, лучшая — первой
    assert not any("зимний цикл" in t for t in titles) and not any("переписке" in t for t in titles)
    assert ajournal.tick() is True                                    # сама берёт лучшую тему
    nc = db.one("SELECT * FROM aj_cases WHERE series_id=? AND status='queued'", (sid,))
    assert nc and "продаёт газ" in nc["title"] and "Продолжение серии про «Тета СПГ»" in nc["order_text"] and "не повторять" in nc["order_text"]
    # выпуск нового дела — Еве пора искать дальше; после второго нового выпуска серия завершается
    db.run("UPDATE aj_cases SET status='done' WHERE id=?", (nc["id"],))
    db.run("INSERT INTO aj_issues(case_id,title,short,lead,body,sources,published_at) VALUES(?,?,?,?,?,?,?)", (nc["id"], "Покупатели", "", "", "т", "[]", time.time()))
    ajseries.on_issue(nc["id"])
    assert db.one("SELECT want_topics FROM aj_series WHERE id=?", (sid,))["want_topics"] == 1
    t2 = db.one("SELECT id FROM aj_topics WHERE series_id=? AND status='proposed'", (sid,))
    c3 = admin.post(f"/api/aj/topics/{t2['id']}/start").json()["case_id"]
    db.run("UPDATE aj_cases SET status='done' WHERE id=?", (c3,))
    db.run("INSERT INTO aj_issues(case_id,title,short,lead,body,sources,published_at) VALUES(?,?,?,?,?,?,?)", (c3, "Страховка", "", "", "т", "[]", time.time()))
    ajseries.on_issue(c3)
    assert db.one("SELECT status FROM aj_series WHERE id=?", (sid,))["status"] == "done"
    assert admin.get("/api/aj").json()["series"][0]["issues"] == 3
    db.run("UPDATE aj_series SET status='stopped'")
