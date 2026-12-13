"""Экономист и Поисковик: котировки считаются кодом, сплетни не выходят в текст, идеи ждут связки неделю."""
import json
import math

from app import ajecon, ajpub, ajscout, db


def series(n=300, crash_at=250, drop=0.85, spike_at=None):
    out = []
    for i in range(n):
        c = 100 * math.exp(0.0005 * i + 0.004 * math.sin(i)) * (drop if i >= crash_at else 1)
        out.append([f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}", c, 5000.0 if i == spike_at else 1000.0 + 50 * math.cos(i)])
    return out


def test_symbols_and_sources():
    assert ajecon.parse_symbol("moex:nvtk") == ("moex", "NVTK")
    assert ajecon.parse_symbol("yahoo:BZ=F") == ("yahoo", "BZ=F")
    for bad in ("NVTK", "ftp:NVTK", "moex:"):
        try:
            ajecon.parse_symbol(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    pages = {0: {"history": {"data": [["2026-01-%02d" % (d % 28 + 1), "SMAL", 1, 1, 1] for d in range(0)] +
                                      [[f"2026-{1 + d // 28:02d}-{1 + d % 28:02d}", b, 100 + d if b == "TQBR" else 1, 10, 99] for d in range(100) for b in ("SMAL", "TQBR")][:100]}},
             100: {"history": {"data": [[f"2026-{1 + d // 28:02d}-{1 + d % 28:02d}", "TQBR", 200 + d, 10, 99] for d in range(50, 60)]}}}

    def fetch(url):
        start = int(url.rsplit("start=", 1)[1])
        return json.dumps(pages.get(start, {"history": {"data": []}})).encode()
    s = ajecon._moex("NVTK", fetch=fetch)
    assert len(s) == 60 and s[0][1] == 100 and s[-1][1] == 259, "основной режим TQBR, повторы дат схлопнуты"
    y = json.dumps({"chart": {"result": [{"timestamp": [1700000000 + 86400 * i for i in range(30)],
                                          "indicators": {"quote": [{"close": [10 + i for i in range(29)] + [None], "volume": [1] * 30}]}}]}}).encode()
    assert len(ajecon.fetch_series("yahoo:NVDA", fetch=lambda u: y)) == 29


def test_stats_find_crash_and_volume_spike():
    st = ajecon.stats(series(spike_at=120))
    kinds = {e["kind"] for e in st["events"]}
    assert "падение" in kinds and "всплеск объёма" in kinds
    crash = next(e for e in st["events"] if e["kind"] == "падение")
    assert crash["move"] < -0.1 and crash["z"] < -3
    assert st["max_drawdown"] < -0.1 and st["chg_1y"] is not None


def test_cui_bono_needs_both_models_and_evidence():
    strong = {"strength": "сильно", "by": ["M1", "M9", "A9.1"]}
    assert ajecon.publishable(strong, det_models=[1], econ_models=[9])
    assert not ajecon.publishable({**strong, "strength": "заметно"}, [1], [9]), "заметно — только в журнал дела"
    assert not ajecon.publishable({**strong, "by": ["M9", "A9.1"]}, [1], [9]), "нет модели Детектива"
    assert not ajecon.publishable({**strong, "by": ["M1", "A9.1"]}, [1], [9]), "нет модели Экономиста"
    assert not ajecon.publishable({**strong, "by": ["M1", "M9"]}, [1], [9]), "нет улики и рыночной странности"


def test_scout_sweep_links_and_auto_start(monkeypatch):
    monkeypatch.setattr(ajpub, "MODE", "journal")
    db.run("DELETE FROM aj_ideas")
    db.set_setting("aj_scout_last", 0)
    db.set_setting("aj_paused", False)
    now = 1_900_000_000.0
    old = db.run("INSERT INTO aj_ideas(title,hook,sources,score,status,created_at,updated_at,expires_at) VALUES(?,?,?,?,?,?,?,?)",
                 ("А ты знал, что судовладельцы уходят?", "скучно", json.dumps([{"url": "https://a.example/1", "what": "уход"}]), 2.5, "cold", now - 3 * 86400, now, now + 4 * 86400))
    db.run("INSERT INTO aj_ideas(title,sources,score,status,created_at,updated_at,expires_at) VALUES(?,?,?,?,?,?,?)",
                  ("Старое", "[]", 2, "cold", now - 9 * 86400, now, now - 86400))
    URL = "https://news.example/x"
    calls = []

    def llm(case_id, agent, task, **k):
        calls.append((agent, k.get("web"), task))
        if agent == "scout":
            return {"say": "Листаю.", "items": [{"what": "Ставки фрахта газовозов выросли вдвое", "date": "12.12.2026", "why": "странно", "cui_bono": "судовладельцы", "source_url": URL},
                                                 {"what": "Слух", "source_url": "https://made-up.example/x"}]}, {URL: "Новости"}
        assert f"[I{old}]" in task and "[n1]" in task and "[n2]" not in task
        return {"say": "Есть связка.", "ideas": [
            {"title": "А ты знал, что уход судовладельцев удвоил фрахт?", "hook": "фрахт ×2", "vector": "кто зарабатывает", "question": "вероятность ×3 к 2027",
             "from": ["n1", f"I{old}"], "scores": {"actuality": 5, "intrigue": 4, "stakes": 4, "forecastable": 4, "verifiable": 4}, "open_data": True},
            {"title": "Скучная", "from": ["n1"], "scores": {"actuality": 2, "intrigue": 1, "stakes": 2, "forecastable": 2, "verifiable": 3}},
            {"title": "Без источника", "from": ["I999"], "scores": {"actuality": 5, "intrigue": 5, "stakes": 5, "forecastable": 5, "verifiable": 5}}]}, {}

    logs = []
    assert ajscout.work(llm, lambda *a, **k: logs.append(a), lambda *a: None, lambda u: u, now=now)
    rows = {r["title"]: r for r in db.q("SELECT * FROM aj_ideas")}
    hot = rows["А ты знал, что уход судовладельцев удвоил фрахт?"]
    assert hot["status"] == "hot" and json.loads(hot["links"]) == [old] and len(json.loads(hot["sources"])) == 2
    assert rows["Скучная"]["status"] == "cold" and rows["Скучная"]["expires_at"] == now + ajscout.KEEP
    assert "Без источника" not in rows
    assert rows["А ты знал, что судовладельцы уходят?"]["status"] == "merged" and rows["Старое"]["status"] == "archived"
    assert calls[0][:2] == ("scout", True) and calls[1][:2] == ("eva", False)
    # редакция свободна — Ева сама берёт горячую идею, но не больше заданного в сутки
    assert ajscout.work(llm, lambda *a, **k: logs.append(a), lambda *a: None, lambda u: u, now=now + 60)
    case = db.one("SELECT * FROM aj_cases WHERE id=(SELECT case_id FROM aj_ideas WHERE id=?)", (hot["id"],))
    assert case and case["status"] == "queued" and URL in case["order_text"] and "кто зарабатывает" in case["order_text"]
    db.run("INSERT INTO aj_ideas(title,sources,score,status,created_at,updated_at,expires_at) VALUES('Ещё горячая','[]',4.5,'hot',?,?,?)", (now, now, now + 1))
    db.run("UPDATE aj_cases SET status='done' WHERE id=?", (case["id"],))
    assert not ajscout.work(llm, lambda *a, **k: None, lambda *a: None, lambda u: u, now=now + 120), "лимит одного дела в сутки, следующий заход по расписанию"
    db.run("UPDATE aj_ideas SET status='archived' WHERE title='Ещё горячая'")


def test_scout_off_in_platform_mode(monkeypatch):
    monkeypatch.setattr(ajpub, "MODE", "platform")
    for k in ("aj_scout", "aj_scout_auto"):
        db.run("DELETE FROM settings WHERE key=?", (k,))
    assert not ajscout.settings()["on"] and not ajscout.work(lambda *a, **k: 1 / 0, lambda *a, **k: None, lambda *a: None, lambda u: u)


def test_ideas_api_admin_only(admin, users):
    assert users["sea"].post("/api/aj/scout/run").status_code == 403
    assert admin.put("/api/aj/scout", json={"on": True, "every_h": 2, "auto": False}).json()["every_h"] == 2
    d = admin.get("/api/aj/ideas").json()
    assert d["settings"]["on"] and not d["settings"]["auto"] and d["admin"]
    r = admin.get("/api/aj/market/check", params={"symbol": "moex:NVTK"}).json()
    assert r["ok"] is False and "сеть" in r["error"]
    db.run("DELETE FROM settings WHERE key IN ('aj_scout','aj_scout_auto','aj_scout_every_h')")


def test_ru_root_trusted_only_with_matching_fingerprint(monkeypatch, tmp_path):
    """Корень Минцифры принимается только при совпадении отпечатка, а доверие к нему — только в контексте для ISS."""
    import hashlib
    import ssl
    der = b"fake-certificate-bytes-for-test"
    pem = ssl.DER_cert_to_PEM_cert(der)
    try:
        ajecon._root_pem(pem.encode())
        raise AssertionError("чужой сертификат принят")
    except ValueError:
        pass
    monkeypatch.setattr(ajecon, "RU_ROOT_SHA256", hashlib.sha256(der).hexdigest())
    assert ajecon._root_pem(pem.encode()) == pem and ajecon._root_pem(der) == pem
    tried = []

    def download(url):
        tried.append(url)
        if url.startswith("https"):
            raise OSError("нет связи")
        return b"\xff" + der if len(tried) == 1 else pem.encode()
    monkeypatch.setattr(ajecon, "_ctx", {"moex": None})
    monkeypatch.setattr(ajecon.db, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(ajecon.ssl.SSLContext, "load_verify_locations", lambda self, **k: None)
    ctx = ajecon.moex_context(download=download)
    assert isinstance(ctx, ssl.SSLContext) and tried == list(ajecon.RU_ROOT_URLS)
    assert (tmp_path / "certs" / "russian_trusted_root_ca.pem").read_text() == pem
    assert ajecon.moex_context() is ctx, "контекст кэшируется"


def test_russia_share_in_auto_pick():
    """Доля России: если мировых тем за месяц уже больше 15%, Ева берёт лучшую российскую, даже если мировая интереснее."""
    db.run("DELETE FROM aj_ideas")
    now = 1_950_000_000.0
    add = lambda title, geo, score, status: db.run(  # noqa: E731
        "INSERT INTO aj_ideas(title,sources,score,status,geo,created_at,updated_at,expires_at) VALUES(?,?,?,?,?,?,?,?)",
        (title, "[]", score, status, geo, now, now, now + 1))
    for k in range(6):
        add(f"взято ru {k}", "ru", 4, "taken")
    add("мировая", "world", 4.9, "hot")
    add("российская", "ru", 4.1, "hot")
    assert ajscout.pick(0.85, now)["title"] == "мировая", "1 мировая из 7 — в пределах 15%"
    add("взято world", "world", 4, "taken")
    assert ajscout.pick(0.85, now)["title"] == "российская", "мировая квота на месяц выбрана"
    db.run("DELETE FROM aj_ideas")


def test_world_idea_needs_high_stakes(monkeypatch):
    monkeypatch.setattr(ajpub, "MODE", "journal")
    db.run("DELETE FROM aj_ideas")
    URL = "https://news.example/w"

    def llm(case_id, agent, task, **k):
        if agent == "scout":
            assert "85%" in task
            return {"items": [{"what": "событие", "source_url": URL}]}, {URL: "x"}
        return {"ideas": [
            {"title": "Мелочь за рубежом", "geo": "world", "from": ["n1"], "scores": {"actuality": 5, "intrigue": 5, "stakes": 2, "forecastable": 5, "verifiable": 5}},
            {"title": "Нефть рухнула", "geo": "world", "from": ["n1"], "scores": {"actuality": 5, "intrigue": 4, "stakes": 5, "forecastable": 4, "verifiable": 4}},
            {"title": "Газпром без субсидий", "geo": "ru", "from": ["n1"], "scores": {"actuality": 5, "intrigue": 4, "stakes": 5, "forecastable": 4, "verifiable": 4}}]}, {}
    ajscout.sweep(llm, lambda *a, **k: None, lambda u: u, now=1_960_000_000.0)
    rows = {r["title"]: r for r in db.q("SELECT title, geo, score FROM aj_ideas")}
    assert "Мелочь за рубежом" not in rows and rows["Нефть рухнула"]["geo"] == "world"
    assert rows["Газпром без субсидий"]["score"] > rows["Нефть рухнула"]["score"]
    db.run("DELETE FROM aj_ideas")
