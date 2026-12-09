"""Общие библиотеки: право со сроком действия, улики со сроком годности, модели-шаблоны."""
import json
import time

from app import ajlib, ajournal, db


def mk_case(target, phase="law", plan=None):
    now = time.time()
    p = {"target": target, **(plan or {})}
    return db.run("INSERT INTO aj_cases(title,order_text,kind,status,phase,plan,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                  (target, target, "investigate", "done", phase, json.dumps(p, ensure_ascii=False), now, now))


def norm(cid, act, rule, to="", age=0):
    return db.run("INSERT INTO aj_norms(case_id,act,article,jurisdiction,applies_to,rule,effective_from,effective_to,exceptions,source_url,official,created_at) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (cid, act, "ст. 3", "ЕС", "перевалка российского СПГ в портах ЕС", rule, "2024", to, "",
                                                       "https://eur-lex.europa.eu/x" + act, 1, time.time() - age))


def test_law_library_saves_search(admin, monkeypatch):
    old = mk_case("Старое дело", "done")
    a = norm(old, "Регламент 833/2014", "запрет перевалки российского СПГ в портах ЕС для третьих стран")
    b = norm(old, "Регламент 2024/1745", "запрет перевалки СПГ из России через порты ЕС", age=400 * 86400)
    norm(old, "Регламент 2022/879", "временный запрет перевалки СПГ", to="31.12.2023")
    norm(old, "Решение 2023/1", "перевалка российского СПГ: запрет услуг портов ЕС")
    good, gone = ajlib.law_for(0, "Запрещена ли перевалка российского СПГ в портах ЕС?")
    assert {n["id"] for n in good} >= {a, b} and any(n["effective_to"] == "31.12.2023" for n in gone)
    assert "ПЕРЕПРОВЕРИТЬ" in ajlib.law_text([db.one("SELECT * FROM aj_norms WHERE id=?", (b,))])
    cid = mk_case("Ямал СПГ", plan={"question": "?", "law": [{"question": "Запрещена ли перевалка российского СПГ в портах ЕС?", "why": "маршрут", "status": "todo"}]})
    calls = []

    def fake(case_id, agent, task, web=False, **k):
        calls.append(web)
        assert not web and "БИБЛИОТЕКА ПРАВА" in task
        return {"say": "есть в библиотеке", "reuse": [f"LN{a}", f"LN{b}"], "enough": True}, {}
    monkeypatch.setattr(ajournal, "llm", fake)
    c = db.one("SELECT * FROM aj_cases WHERE id=?", (cid,))
    ajournal.step_law(c, json.loads(c["plan"]))
    p = json.loads(db.one("SELECT plan FROM aj_cases WHERE id=?", (cid,))["plan"])
    assert p["law"][0]["status"] == "done" and p["law"][0]["reused"] and calls == [False]      # поиск не понадобился
    rows = db.q("SELECT * FROM aj_norms WHERE case_id=?", (cid,))
    assert {r["reused_from"] for r in rows} == {a, b}
    assert ajlib.adopt_norms(cid, [f"LN{a}"]) == 0                                             # без повторов


def test_evidence_library_with_expiry(admin, monkeypatch):
    old = mk_case("Прошлое дело", "done")
    now = time.time()
    ins = ("INSERT INTO aj_evidence(case_id,claim,source_url,source_name,kind,reliability,subject,trust,trust_verdict,trust_at,created_at) "
           "VALUES(?,?,?,?,?,?,?,?,?,?,?)")
    e1 = db.run(ins, (old, "Завод Омега вывез 5 млн т", "https://n.example/1", "СМИ", "media", "high", "Завод Омега", 0.9, "ok", now, now - 30 * 86400))
    e2 = db.run(ins, (old, "Завод Омега под санкциями США", "https://n.example/2", "OFAC", "sanctions", "high", "Завод Омега", 0.9, "ok", now, now - 200 * 86400))
    db.run(ins, (old, "Завод Омега пользуется хранилищем", "https://n.example/3", "СМИ", "media", "high", "Завод Омега", 0.2, "other", now, now))
    db.run(ins, (old, "Другая компания растёт", "https://n.example/4", "СМИ", "media", "high", "Сигма", 0.9, "ok", now, now))
    cid = mk_case("Завод Омега", "field", {"field": [{"type": "query", "query": "вывоз", "why": "?", "status": "todo"}]})
    c = db.one("SELECT * FROM aj_cases WHERE id=?", (cid,))
    ajournal.step_field(c, json.loads(c["plan"]))
    rows = db.q("SELECT * FROM aj_evidence WHERE case_id=?", (cid,))
    assert [r["reused_from"] for r in rows] == [e1] and rows[0]["trust_at"]                    # свежая и подтверждённая; опровергнутая не берётся
    p = json.loads(db.one("SELECT plan FROM aj_cases WHERE id=?", (cid,))["plan"])
    assert "санкциями" in p["stale"] and p["field"][0]["status"] == "todo"                    # санкции старше 90 дней — перепроверить
    seen = []
    monkeypatch.setattr(ajournal, "llm", lambda case_id, agent, task, **k: (seen.append(task) or {"say": "в поле", "evidence": []}, {}))
    c = db.one("SELECT * FROM aj_cases WHERE id=?", (cid,))
    ajournal.step_field(c, json.loads(c["plan"]))
    assert "УСТАРЕЛО В БИБЛИОТЕКЕ" in seen[0] and "под санкциями США" in seen[0]


def test_model_template_from_past_case(admin):
    old = mk_case("Старое", "done")
    tid = db.run("INSERT INTO aj_tools(case_id,name,purpose,params,code,result,ok,created_at) VALUES(?,?,?,?,?,?,?,?)",
                 (old, "Потребность в ледокольном флоте", "сколько танкеров Arc7 нужно для вывоза по Севморпути", "[]", "print(1)", "1", 1, time.time()))
    t = ajlib.template_for(0, "Потребность во флоте Arc7", "Сколько танкеров ледового класса нужно для вывоза")
    assert t and t["id"] == tid and "ШАБЛОН ИЗ ПРОШЛОГО ДЕЛА" in ajlib.template_text(t)
    assert ajlib.template_for(0, "Нетбэк по рынкам", "Цена газа в Азии за вычетом доставки") is None
