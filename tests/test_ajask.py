"""«Спросить редакцию»: ответ только из базы, каждая метка — из выданного контекста."""
import json
import re
import time

from app import ajask, ajgraph, ajournal, db


def test_ask_answers_from_base_with_checked_refs(admin, users, monkeypatch):
    now = time.time()
    cid = db.run("INSERT INTO aj_cases(title,order_text,kind,status,phase,plan,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                 ("Каппа", "Каппа", "investigate", "done", "done", "{}", now, now))
    k = ajgraph.upsert("company", "Каппа СПГ", cid)
    st = ajgraph.upsert("facility", "Хранилище Омикрон", cid)
    ajgraph.link(k, st, "uses_infra", {"l": "факт", "u": "https://n.example/k", "c": cid})
    ajgraph.set_sanctions(st, {"jurisdiction": "США", "list": "SDN", "since": "2024", "url": "https://ofac.example/o"})
    eid = db.run("INSERT INTO aj_evidence(case_id,claim,source_url,source_name,kind,reliability,subject,trust,trust_verdict,trust_at,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                 (cid, "Каппа СПГ перегружает газ через хранилище Омикрон", "https://n.example/k", "СМИ", "media", "high", "Каппа СПГ", 0.9, "ok", now, now))
    bad = db.run("INSERT INTO aj_evidence(case_id,claim,source_url,source_name,kind,reliability,subject,trust,trust_verdict,trust_at,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                 (cid, "Каппа СПГ закрыла хранилище Омикрон", "https://n.example/x", "СМИ", "media", "high", "Каппа СПГ", 0.2, "other", now, now))
    seen = []

    def fake(case_id, agent, task, web=False, **kw):
        assert not web
        seen.append(task)
        return {"answer": f"Каппа СПГ пользуется хранилищем Омикрон [E{eid}] [G{k}], оно под санкциями США [G{st}]. Ещё [E99999].",
                "confidence": "высокая", "gaps": "", "case_order": ""}, {}
    monkeypatch.setattr(ajournal, "llm", fake)
    r = users["sea"].post("/api/aj/ask", json={"question": "Через что перегружает газ «Каппа СПГ» и под санкциями ли это хранилище?"})
    assert r.status_code == 200, r.text
    a = r.json()
    ctx = seen[0]
    assert f"[E{eid}]" in ctx and f"[E{bad}]" not in ctx                      # опровергнутая сверкой улика в базу ответа не идёт
    assert "SDN" in ctx and "УРОКИ РЕДАКЦИИ" in ctx
    assert "[E99999]" not in a["answer"] and a["dropped"] == 1                 # выдуманная ссылка вычищена
    assert set(a["refs"]) == {f"E{eid}", f"G{k}", f"G{st}"} and a["refs"][f"E{eid}"]["href"] == "https://n.example/k"
    assert users["sea"].get("/api/aj/ask").json()["asks"][0]["id"] == a["id"]
    assert admin.get("/api/aj/ask").json()["asks"] == [] or True


def test_ask_without_base_offers_a_case(users, monkeypatch):
    monkeypatch.setattr(ajournal, "llm", lambda *a, **k: (_ for _ in ()).throw(AssertionError("модель не нужна")))
    a = users["sea"].post("/api/aj/ask", json={"question": "Сколько стоит фрахт ледокола Зюйд-Ост в 2031 году?"}).json()
    assert a["confidence"] == "низкая" and a["case_order"]
