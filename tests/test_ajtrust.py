"""Надёжность утверждений: сервер сверяет каждое утверждение с первоисточником.

Главный случай — ошибка первого выпуска: «Ямал СПГ переваливается через хранилище Коряк» со ссылкой на статью
про «Арктик СПГ 2». Ссылка настоящая, но про другого участника — такое утверждение не должно пройти как факт."""
import json
import re
import time

import pytest

from app import ajournal, ajtrust, db

REAL_GET = ajtrust._get        # до подмены в conftest: проверяем защиту от внутренних адресов

PAGES = {
    "https://news.example.org/arctic-lng-2": "<html><head><title>Арктик СПГ 2</title></head><body><p>Танкеры проекта «Арктик СПГ 2» "
    "перегружают газ на плавучее хранилище «Коряк» в Камчатском крае. Проект и хранилище находятся под санкциями США с 2023 года.</p>"
    + "<p>Подробности рейсов приводятся по данным отслеживания судов.</p>" * 5 + "</body></html>",
    "https://news.example.org/yamal": "<html><body><p>«Ямал СПГ» в 2025 году произвёл 19,6 млн тонн сжиженного газа. "
    "Зимой отгрузки в Европу идут с перевалкой у Кильдина, судно к судну.</p>" + "<p>Завод работает на полную мощность.</p>" * 6 + "</body></html>",
}


def fake_get(url, timeout=15):
    if url in PAGES:
        return 200, "text/html; charset=utf-8", PAGES[url].encode()
    return 403, "", b""


def fake_llm(calls):
    def llm(case_id, agent, task, web=False, effort="medium", max_out=16000, want_code=False, plain=False, domains=None):
        calls.append(task)
        assert agent == "eva" and not web
        checks = []
        for k, (claim, who, text) in enumerate(re.findall(r"\d+\. Утверждение: (.*?)\n\s+Участник: (.*?)\n\s+Текст источника: «(.*?)»(?=\n\n\d+\. |\nОтвет)", task, re.S), 1):
            about = who == "—" or who.lower()[:4] in text.lower()
            ok = about and any(w in text.lower() for w in re.findall(r"\w{6,}", claim.lower())[:3])
            checks.append({"n": k, "verdict": "ok" if ok else "fail", "about": about, "quote": text[:60] if ok else "", "why": "сказано прямо" if ok else "в тексте о другом проекте"})
        return {"checks": checks}, {}
    return llm


@pytest.fixture
def pages(monkeypatch):
    monkeypatch.setattr(ajtrust, "_get", fake_get)
    db.run("DELETE FROM aj_pages")


def make_case(plan):
    now = time.time()
    return db.run("INSERT INTO aj_cases(title,order_text,kind,status,phase,plan,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                  ("Ямал", "Проверь", "investigate", "done", "verify", json.dumps(plan, ensure_ascii=False), now, now))


def test_numbers_are_normalized():
    assert 1043.0 in ajtrust.numbers("Сабетта — Кильдин 1 043 мили")
    assert 19.6 in ajtrust.numbers("19,6 млн т") and 19.6 in ajtrust.numbers("19.6 mt")
    assert 1043.0 in ajtrust.numbers("1,043 nm")
    assert ajtrust._num_hit(20.0, [20_000_000.0]) and ajtrust._num_hit(19.6, [19.63]) and not ajtrust._num_hit(19.6, [21.0])
    assert ajtrust.key_numbers("[E12] Ямал: 19,6 млн т, 1 судно") == [19.6]


def test_fetch_refuses_internal_addresses():
    for u in ("http://127.0.0.1:1/", "http://localhost/", "http://10.0.0.5/", "file:///etc/passwd", "http://169.254.169.254/latest"):
        with pytest.raises(ValueError):
            REAL_GET(u)


def test_wrong_participant_does_not_pass_as_fact(admin, pages, monkeypatch):
    calls = []
    monkeypatch.setattr(ajournal, "llm", fake_llm(calls))
    a, b = list(PAGES)
    plan = {"target": "Ямал СПГ", "reality": [
        {"claim": "Ямал СПГ переваливает газ через хранилище Коряк", "actor": "Ямал СПГ", "status": "уже есть", "found": "Коряк работает", "url": a}],
        "sanctions": []}
    cid = make_case(plan)
    c = db.one("SELECT * FROM aj_cases WHERE id=?", (cid,))
    e1 = ajournal.add_evidence(c, "Проверка реальности: «Ямал СПГ переваливает газ через хранилище Коряк» — уже есть. Коряк работает", a, "СМИ", "2025",
                               "reality", "high", subject="Ямал СПГ", quote="перегружают газ на плавучее хранилище")
    e2 = ajournal.add_evidence(c, "Ямал СПГ произвёл 19,6 млн т СПГ в 2025 году", b, "СМИ", "2025", "media", "high", subject="Ямал СПГ")
    e3 = ajournal.add_evidence(c, "Ямал СПГ отгружает через Кильдин", "https://closed.example.org/x", "СМИ", "2025", "media", "medium", subject="Ямал СПГ")
    ajournal.step_verify(c, json.loads(c["plan"]))
    rows = {r["id"]: r for r in db.q("SELECT * FROM aj_evidence WHERE case_id=?", (cid,))}
    assert rows[e1]["trust_verdict"] == "other" and rows[e1]["trust"] < ajtrust.WEAK      # статья про «Арктик СПГ 2», не про Ямал
    assert rows[e2]["trust_verdict"] == "ok" and rows[e2]["trust"] >= ajtrust.PASS and rows[e2]["trust_quote"]
    assert rows[e3]["trust_verdict"] == "closed" and rows[e3]["trust"] is None            # сайт не открылся: не опровергнуто, но и не сверено
    assert len(calls) == 1                                                                # одна короткая проверка на пачку
    c = db.one("SELECT * FROM aj_cases WHERE id=?", (cid,))
    assert c["phase"] == "check"
    p = json.loads(c["plan"])
    assert p["reality"][0]["status"] == "не удалось проверить" and "не подтвердил" in p["reality"][0]["found"]
    txt = ajournal.case_evidence_text(cid)
    good, bad = txt.split("НЕ ПОДТВЕРДИЛОСЬ")
    assert f"[E{e2}]" in good and f"[E{e3}]" in good and f"[E{e1}]" in bad
    st = ajtrust.case_stats(cid)
    assert st["by"] == {"other": 1, "ok": 1, "closed": 1}


def test_article_facts_checked_and_downgraded(admin, pages, monkeypatch):
    calls = []
    monkeypatch.setattr(ajournal, "llm", fake_llm(calls))
    a, b = list(PAGES)
    cid = make_case({})
    body = (f"## Что нашли\n\n«Ямал СПГ» произвёл 19,6 млн т в 2025 году [факт] ([СМИ]({b})). "
            f"Ямал СПГ перегружает газ на хранилище «Коряк» [факт] ([СМИ]({a})). Флот растёт [версия].\n")
    rep = ajtrust.check_article(cid, body, ajournal.llm, subject_of=lambda cl: "Ямал СПГ")
    assert rep["total"] == 2 and rep["by"] == {"ok": 1, "other": 1}
    new = ajtrust.downgrade(body, rep)
    assert new.count("[факт]") == 1 and "«Коряк» [версия]" in new and "19,6 млн т в 2025 году [факт]" in new
    iid = db.run("INSERT INTO aj_issues(case_id,title,short,lead,body,sources,published_at) VALUES(?,?,?,?,?,?,?)",
                 (cid, "А ты знал?", "", "", new, "[]", time.time()))
    ajtrust.save_issue(iid, rep)
    page = admin.get(f"/journal/{iid}").text
    assert "Как мы проверяли факты" in page and "о другом участнике" in page and "переведены в версии" in page
    assert 'class="lbl l-fact ev v-ok" data-k="0"' in page and 'id="evmap"' in page and "19,6 млн тонн" in page   # карта доказательств
    assert any(i["id"] == iid and i["trust"] is not None for i in admin.get("/api/aj").json()["issues"])


def test_subject_aliases_from_graph(admin):
    from app import ajgraph
    ajgraph.upsert("company", "Ямал СПГ", None, aliases=["Yamal LNG", "ОАО «Ямал СПГ»"])
    names = [n.lower() for n in ajtrust.subject_names("Ямал СПГ")]
    assert any("yamal" in n for n in names)
    nm, at = ajtrust.find_subject(ajtrust.norm("Shipments by Yamal LNG resumed"), ajtrust.subject_names("Ямал СПГ"))
    assert nm and at >= 0


def test_latin_names_and_unlinked_facts(admin, pages, monkeypatch):
    calls = []
    monkeypatch.setattr(ajournal, "llm", fake_llm(calls))
    assert ajtrust.find_subject(ajtrust.norm("PJSC Novatek and Yamal LNG said"), ajtrust.subject_names("ПАО «НОВАТЭК»"))[0]
    a, b = list(PAGES)
    cid = make_case({})
    c = db.one("SELECT * FROM aj_cases WHERE id=?", (cid,))
    eid = ajournal.add_evidence(c, "Ямал СПГ произвёл 19,6 млн т", b, "СМИ", "2025", "media", "high", subject="Ямал СПГ")
    db.run("INSERT INTO aj_norms(case_id,act,article,jurisdiction,applies_to,rule,source_url,official,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
           (cid, "Регламент 833/2014", "ст. 3", "ЕС", "СПГ", "запрет перевалки", "https://closed.example/eur", 1, time.time()))
    body = (f"«Ямал СПГ» произвёл 19,6 млн т в 2025 году [факт] (E{eid}). Перевалка в ЕС запрещена Регламентом 833/2014 [факт]. "
            "Флот Ямала насчитывает пятнадцать судов ледового класса [факт].\n")
    rep = ajtrust.check_article(cid, body, ajournal.llm, subject_of=lambda cl: "Ямал СПГ", resolve=ajournal.fact_sources(cid))
    v = [f["verdict"] for f in rep["facts"]]
    assert v == ["ok", "closed", "nosrc"] and len(ajtrust.unsourced(rep)) == 1
    old = {"facts": [{"claim": rep["facts"][0]["claim"], "downgraded": True}]}
    back, n = ajtrust.reaudit_body(body.replace("2025 году [факт]", "2025 году [версия]"), old)
    assert n == 1 and back == body
