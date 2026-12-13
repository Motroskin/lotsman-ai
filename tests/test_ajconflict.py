"""Реестр противоречий: числа, даты, владельцы, статусы; Детектив обязан разобрать верхние по приоритету."""
import json
import time

from app import ajconflict, ajgraph, ajournal, db


def test_registry_finds_and_ranks_and_detective_must_resolve(admin, monkeypatch):
    now = time.time()
    plan = {"target": "Ямал СПГ",
            "reality": [{"claim": "перевалка у Кильдина", "object": "Рейд Кильдин", "actor": "Ямал СПГ", "status": "уже есть", "found": "перегрузки идут", "since": "2019", "url": "https://a.example/1"},
                        {"claim": "рейд закрыт", "object": "Рейд Кильдин", "actor": "Ямал СПГ", "status": "опровергнуто", "found": "запрет", "since": "2021", "url": "https://b.example/2"}],
            "sanctions": [{"entity": "Арктическая перевалка", "jurisdiction": "США", "listed": "да", "list": "SDN", "since": "2023", "url": "https://ofac.example/x"},
                          {"entity": "Арктическая перевалка", "jurisdiction": "США", "listed": "не подтверждено", "since": "", "url": ""}]}
    cid = db.run("INSERT INTO aj_cases(title,order_text,kind,status,phase,plan,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                 ("Ямал", "Ямал", "investigate", "done", "check", json.dumps(plan, ensure_ascii=False), now, now))
    y = ajgraph.upsert("company", "Ямал СПГ", cid)
    plan["target_node"] = y
    ajgraph.metric(y, "производство СПГ", 19.6, "млн т", {"l": "факт", "u": "https://a.example/1", "c": cid}, cid, "2025")
    ajgraph.metric(y, "производство СПГ", 27.0, "млн т", {"l": "факт", "u": "https://c.example/3", "c": cid}, cid, "2025")
    fac = ajgraph.upsert("facility", "Терминал Утренний", cid)
    for who, u in (("Компания Север", "https://a.example/1"), ("Компания Юг", "https://b.example/2")):
        ajgraph.link(ajgraph.upsert("company", who, cid), fac, "operates", {"l": "факт", "u": u, "c": cid})
    db.run("UPDATE aj_cases SET plan=? WHERE id=?", (json.dumps(plan, ensure_ascii=False), cid))
    assert ajconflict.refresh(cid, plan) >= 5
    kinds = {r["kind"] for r in ajconflict.for_case(cid)}
    assert {"number", "status", "date", "owner"} <= kinds
    top = ajconflict.top(cid, 10)
    assert top[0]["priority"] >= top[-1]["priority"]
    assert ajconflict.refresh(cid, plan) == 0                     # повторный проход не плодит записи
    seen = []

    def fake(case_id, agent, task, **k):
        seen.append(task)
        ids = [int(x) for x in __import__("re").findall(r"\[C(\d+)\]", task)]
        part = ids[:1] if len(seen) == 1 else ids                    # первый раз Детектив разбирает не всё
        return {"say": "сверил", "checks": [], "findings": [], "hypotheses": [],
                "conflicts": [{"id": f"C{i}", "verdict": "оба верны", "resolution": "разные годы и базы: проверено по отчётам", "by": ["E1"]} for i in part]}, {}
    monkeypatch.setattr(ajournal, "llm", fake)
    c = db.one("SELECT * FROM aj_cases WHERE id=?", (cid,))
    ajournal.step_check(c, json.loads(c["plan"]))
    c = db.one("SELECT * FROM aj_cases WHERE id=?", (cid,))
    assert c["phase"] == "check" and json.loads(c["plan"])["conflicts_missed"]   # сверка не принята
    ajournal.step_check(c, json.loads(c["plan"]))
    c = db.one("SELECT * FROM aj_cases WHERE id=?", (cid,))
    assert c["phase"] == "check" and json.loads(c["plan"])["det_checked"] and "ТЫ ПРОПУСТИЛ" in seen[1]
    ajournal.step_check(c, json.loads(c["plan"]))          # ход Экономиста: без его модели «кому выгодно» не считается
    c = db.one("SELECT * FROM aj_cases WHERE id=?", (cid,))
    assert c["phase"] == "ceo" and len(seen) == 2
    st = ajconflict.stats(cid)
    assert st["resolved"] >= min(ajconflict.TOP, st["total"])
    d = admin.get(f"/api/aj/cases/{cid}").json()
    assert d["conflicts"] and any(x["resolution"] for x in d["conflicts"])
    assert "Разбор: оба верны" in ajournal.conflicts_for_text(cid)
