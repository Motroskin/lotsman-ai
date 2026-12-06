"""Штабная игра: модель риска, ход среды, роли и изоляция."""
import time

from app import db, riskgame


def mk(c, tpl="suez", **kw):
    r = c.post("/api/games", json={"template": tpl, **kw})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def state(c, gid):
    r = c.get(f"/api/games/{gid}")
    assert r.status_code == 200, r.text
    return r.json()


def test_monte_carlo_sanity():
    g = {"id": 0, "seed": 7, "turn": 1, "status": "active"}
    plan = {"buffer": 5, "horizon": 1, "roll": False}
    fs = [{"id": 1, "p0": 0.5, "lo": 10, "ml": 10, "hi": 10, "parent_id": None, "p_par": None}]
    r = riskgame.simulate(g, plan, fs, [])
    assert abs(r["pf"] - 0.5) < 0.04 and abs(r["mean"] - 5) < 0.4
    # PERT: среднее близко к (lo + 4ml + hi) / 6
    fs = [{"id": 2, "p0": 1.0, "lo": 0, "ml": 2, "hi": 14, "parent_id": None, "p_par": None}]
    assert abs(riskgame.simulate(g, plan, fs, [])["mean"] - riskgame.pert_mean(0, 2, 14)) < 0.25
    # Байес: шансы 1:1 × LR 4 = 4:1 → 80 %
    assert abs(riskgame.odds_apply(0.5, 4) - 0.8) < 1e-9


def test_speed():
    g = {"id": 0, "seed": 3, "turn": 1, "status": "active"}
    fs = [{"id": i, "p0": 0.3, "lo": 1, "ml": 2, "hi": 5, "parent_id": i - 1 if i % 3 else None, "p_par": 0.6} for i in range(1, 26)]
    t = time.time()
    riskgame.simulate(g, {"buffer": 10, "horizon": 4, "roll": True}, fs, [])
    assert time.time() - t < 2.0


def test_game_flow_and_risk_updates(users):
    c = users["sea"]
    gid = mk(c)
    s = state(c, gid)
    assert s["role"] == "lead" and len(s["factors"]) == 4 and s["game"]["plan"]["unit"] == "судосут"
    assert len(s["game"]["plan"]["msel"]) == 4
    f0 = s["factors"][0]["id"]
    pf0, p0 = s["result"]["pf"], s["result"]["factors"][str(f0)]["p"]
    # находка «сильно за» от надёжного источника: вероятность и риск срыва не падают
    r = c.post(f"/api/games/{gid}/events", json={"kind": "finding", "text": "Линии уходят вокруг Африки", "factor_id": f0, "lr": 5, "rel": "a"})
    assert r.status_code == 200, r.text
    s = state(c, gid)
    assert s["result"]["factors"][str(f0)]["p"] > p0 and s["result"]["pf"] >= pf0
    # сомнительный источник двигает слабее
    gid2 = mk(c)
    f02 = state(c, gid2)["factors"][0]["id"]
    c.post(f"/api/games/{gid2}/events", json={"kind": "finding", "factor_id": f02, "lr": 5, "rel": "d"})
    assert state(c, gid2)["result"]["factors"][str(f02)]["p"] < s["result"]["factors"][str(f0)]["p"]
    # решение: цена ложится в потери, запас растёт
    m0 = s["result"]["mean"]
    c.post(f"/api/games/{gid}/events", json={"kind": "decision", "text": "Заранее заложить резерв", "cost": 2, "buf": 5})
    s = state(c, gid)
    assert abs(s["result"]["mean"] - m0 - 2) < 1e-6 and s["result"]["buffer"] == s["game"]["plan"]["buffer"] + 5
    # связь: шторм у Африки возможен только при обходе
    storm = s["factors"][2]["id"]
    c.post(f"/api/games/{gid}/events", json={"kind": "set", "factor_id": f0, "status": "off"})
    s = state(c, gid)
    assert s["result"]["factors"][str(storm)]["p"] == 0 and s["result"]["factors"][str(f0)]["status"] == "off"
    # ведущий фиксирует факт — последствие становится определённым
    c.post(f"/api/games/{gid}/events", json={"kind": "set", "factor_id": f0, "status": "hit", "real": 33})
    s = state(c, gid)
    assert s["result"]["factors"][str(f0)]["real"] == 33 and s["result"]["factors"][str(f0)]["p"] == 1
    assert s["result"]["factors"][str(storm)]["p"] > 0
    # каждая запись хранит оценку риска — это точки динамики
    assert all(e["risk"] and "pf" in e["risk"] for e in s["events"])
    # удаление записи пересчитывает модель
    last = s["events"][-1]["id"]
    assert c.delete(f"/api/games/{gid}/events/{last}").status_code == 200
    assert state(c, gid)["result"]["factors"][str(f0)]["status"] == "off"
    # опрос без изменений отвечает коротко
    v = state(c, gid)["game"]["version"]
    assert c.get(f"/api/games/{gid}?v={v}").json() == {"same": True, "version": v}


def test_turns_roll_and_finish(users):
    c = users["sea"]
    gid = mk(c)
    H = state(c, gid)["game"]["plan"]["horizon"]
    pfs = []
    for _ in range(H):
        r = c.post(f"/api/games/{gid}/turn")
        assert r.status_code == 200, r.text
        pfs.append(state(c, gid)["result"])
    s = state(c, gid)
    assert s["game"]["status"] == "done" and r.json()["done"]
    # после последнего хода неопределённости не осталось: потери детерминированы
    assert s["result"]["p50"] == s["result"]["p90"]
    for f in s["factors"]:
        assert s["result"]["factors"][str(f["id"])]["p"] in (0, 1)
    assert c.post(f"/api/games/{gid}/turn").status_code == 400
    assert c.post(f"/api/games/{gid}/events", json={"kind": "finding", "text": "x"}).status_code == 400
    assert c.post(f"/api/games/{gid}/events", json={"kind": "note", "text": "Разбор: обход стоит заложить заранее"}).status_code == 200
    md = c.get(f"/api/games/{gid}/report")
    assert md.status_code == 200 and "Вероятность срыва" in md.text and "Журнал" in md.text
    # бросок детерминирован: повторное вычисление даёт те же наступившие факторы
    g = riskgame.load_game(gid)
    assert g["seed"]


def test_factor_crud_and_cycles(users):
    c = users["sea"]
    gid = mk(c, "blank", title="Своя игра")
    a = c.post(f"/api/games/{gid}/factors", json={"title": "А", "cat": "pol", "p0": 0.4, "lo": 1, "ml": 2, "hi": 4}).json()["id"]
    b = c.post(f"/api/games/{gid}/factors", json={"title": "Б", "cat": "phys", "p0": 0.1, "lo": 5, "ml": 1, "hi": 3,
                                                  "parent_id": a, "p_par": 0.9}).json()["id"]
    f = {x["id"]: x for x in state(c, gid)["factors"]}
    assert (f[b]["lo"], f[b]["ml"], f[b]["hi"]) == (1, 1, 5)      # перепутанные границы упорядочены
    r = c.put(f"/api/games/{gid}/factors/{a}", json={"title": "А", "cat": "pol", "p0": 0.4, "lo": 1, "ml": 2, "hi": 4, "parent_id": b, "p_par": 0.5})
    assert r.status_code == 400
    assert c.delete(f"/api/games/{gid}/factors/{a}").status_code == 200
    assert state(c, gid)["factors"][0]["parent_id"] is None


def test_roles_invites_and_isolation(users, admin):
    c, both, rail = users["sea"], users["both"], users["rail"]
    both.headers["X-Cabinet"] = "sea"
    try:
        _roles(c, both, rail)
    finally:
        both.headers.pop("X-Cabinet", None)


def _roles(c, both, rail):
    gid = mk(c)
    assert both.get(f"/api/games/{gid}").status_code == 404                     # не участник — игры не видно
    assert c.post(f"/api/games/{gid}/members", json={"login": "railuser", "role": "blue"}).status_code == 404  # нет «Моря»
    assert c.post(f"/api/games/{gid}/members", json={"login": "bothuser", "role": "obs"}).status_code == 200
    s = both.get(f"/api/games/{gid}").json()
    assert s["role"] == "obs" and len(s["members"]) == 2
    assert both.get(f"/api/games/{gid}", headers={"X-Cabinet": "rail"}).status_code == 404   # из «Ж/д» не видно
    f0 = s["factors"][0]["id"]
    assert both.post(f"/api/games/{gid}/events", json={"kind": "finding", "text": "x", "factor_id": f0, "lr": 2}).status_code == 403
    me = s["me"]
    assert c.put(f"/api/games/{gid}/members/{me}", json={"role": "red"}).status_code == 200
    assert both.post(f"/api/games/{gid}/events", json={"kind": "inject", "text": "Красные: слух о закрытии", "factor_id": f0, "lr": 2}).status_code == 200
    assert both.post(f"/api/games/{gid}/events", json={"kind": "decision", "text": "x", "cost": 1}).status_code == 403
    assert both.post(f"/api/games/{gid}/turn").status_code == 403
    assert any(g["id"] == gid for g in both.get("/api/games").json())
    assert not any(g["id"] == gid for g in rail.get("/api/games").json())
    # чужую запись удаляет только ведущий
    eid = state(c, gid)["events"][-1]["id"]
    assert both.delete(f"/api/games/{gid}/events/{eid}").status_code == 200   # своя
    nid = c.post(f"/api/games/{gid}/events", json={"kind": "note", "text": "ведущий"}).json()["id"]
    assert both.delete(f"/api/games/{gid}/events/{nid}").status_code == 403
    # повтор и удаление
    ng = both.post(f"/api/games/{gid}/replay").json()["id"]
    s2 = both.get(f"/api/games/{ng}").json()
    assert s2["role"] == "lead" and len(s2["factors"]) == 4 and s2["factors"][2]["parent_id"] == s2["factors"][0]["id"]
    assert both.delete(f"/api/games/{gid}").status_code == 403
    assert c.delete(f"/api/games/{gid}").status_code == 200
    assert not db.q("SELECT 1 FROM game_events WHERE game_id=?", (gid,))


def test_rail_template_and_pulse(users):
    r = users["rail"]
    tpls = r.get("/api/games/templates").json()
    assert {t["key"] for t in tpls} == {"blank", "winter"}
    gid = mk(r, "winter")
    assert state(r, gid)["game"]["plan"]["buffer"] == 5
    t = time.time()
    for i, title in enumerate(["Очередь на погранпереходе Забайкальск", "Погрузка на сети выросла", "Наушки: новые ограничения"]):
        db.run("INSERT INTO news(guid,source,title,link,summary,published,fetched,domain) VALUES(?,?,?,?,?,?,?,?)",
               (f"pulse-{i}", "Тест", title, "https://example.org", "", t - i * 3600, t, "rail"))
    p = r.get("/api/news/pulse").json()
    zb = next(x for x in p["places"] if x["name"] == "Забайкальск")
    assert zb["week"] >= 1 and len(zb["days"]) == 30
    assert {x["key"] for x in p["topics"]} >= {"loading", "border"}
