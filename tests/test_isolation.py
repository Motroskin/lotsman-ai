"""Изоляция кабинетов «Море» и «Ж/д»: проверка в обе стороны на уровне API."""
import time
from pathlib import Path

import pytest
from fastapi.routing import APIRoute

from app import cabinets, db, main


def seed(user_id, dom, tag):
    """Создаёт в кабинете dom по записи каждого вида; возвращает их id."""
    t = time.time()
    ids = {}
    ids["program"] = db.run("INSERT INTO programs(user_id,title,description,html,shared,created_at,updated_at,domain) VALUES(?,?,?,?,1,?,?,?)",
                            (user_id, f"prog-{tag}", "d", f"<p>{tag}</p>", t, t, dom))
    ids["conv"] = db.run("INSERT INTO conversations(user_id,title,model,created_at,updated_at,domain) VALUES(?,?,?,?,?,?)",
                         (user_id, f"conv-{tag}", "sol", t, t, dom))
    ids["post"] = db.run("INSERT INTO posts(user_id,title,body,tags,created_at,domain) VALUES(?,?,?,?,?,?)",
                         (user_id, f"post-{tag}", f"body {tag} body body", "", t, dom))
    ids["news"] = db.run("INSERT INTO news(guid,source,title,link,summary,published,fetched,domain) VALUES(?,?,?,?,?,?,?,?)",
                         (f"g-{tag}", "src", f"news-{tag}", "https://example.org/" + tag, "", t, t, dom))
    p = Path(db.DATA_DIR) / "kb_t"
    p.mkdir(exist_ok=True)
    (p / f"{tag}.md").write_text(f"# kb {tag}", encoding="utf-8")
    ids["kb"] = db.run("INSERT INTO kb_files(filename,openai_file_id,local_path,size,created_at,domain) VALUES(?,?,?,?,?,?)",
                       (f"kb-{tag}.md", "", str(p / f"{tag}.md"), 8, t, dom))
    return ids


@pytest.fixture(scope="module")
def data(users):
    sea_id = users["sea"].get("/api/state").json()["user"]["id"]
    rail_id = users["rail"].get("/api/state").json()["user"]["id"]
    sea = seed(sea_id, "sea", "SEA")
    rail = seed(rail_id, "rail", "RAIL")
    # доски создаём через API — так же, как пользователь
    sea["board"] = users["sea"].post("/api/boards", json={"question": "board-SEA"}).json()["id"]
    rail["board"] = users["rail"].post("/api/boards", json={"question": "board-RAIL"}).json()["id"]
    return {"sea": sea, "rail": rail}


def titles(rows, key="title"):
    return " ".join(str(r.get(key, "")) for r in rows)


def test_every_route_is_classified():
    """Новый маршрут без класса в ROUTE_POLICY или без нужной зависимости — ошибка."""
    def deps(d):
        for x in d.dependencies:
            yield x.call
            yield from deps(x)
    need = {"cabinet": main.cab_user, "sea": main.sea_user, "admin": main.admin_user}
    for r in main.app.routes:
        if not isinstance(r, APIRoute):
            continue
        assert r.path in cabinets.ROUTE_POLICY, f"маршрут {r.path} не отнесён к кабинету"
        cls = cabinets.ROUTE_POLICY[r.path]
        if cls in need:
            assert need[cls] in set(deps(r.dependant)), f"{r.path} ({cls}) не использует нужную зависимость"


@pytest.mark.parametrize("me,other", [("sea", "rail"), ("rail", "sea")])
def test_lists_do_not_leak(users, data, me, other):
    c, theirs = users[me], other.upper()
    assert theirs not in titles(c.get("/api/conversations").json())
    progs = c.get("/api/programs").json()
    assert theirs not in titles(progs["mine"] + progs["shared"])
    assert theirs not in titles(c.get("/api/posts").json())
    assert theirs not in titles(c.get("/api/news").json()["items"])
    assert theirs not in titles(c.get("/api/kb").json(), "filename")
    assert theirs not in titles(c.get("/api/boards").json())
    # свои данные на месте
    assert me.upper() in titles(progs["mine"])
    assert me.upper() in titles(c.get("/api/boards").json())


@pytest.mark.parametrize("me,other", [("sea", "rail"), ("rail", "sea")])
def test_by_id_is_404(users, data, me, other, admin):
    c, ids = users[me], data[other]
    assert c.get(f"/api/programs/{ids['program']}").status_code == 404
    assert c.get(f"/run/program/{ids['program']}").status_code == 404
    assert c.post(f"/api/programs/{ids['program']}/copy").status_code == 404
    assert c.get(f"/api/conversations/{ids['conv']}").status_code == 404
    assert c.get(f"/api/posts/{ids['post']}").status_code == 404
    assert c.get(f"/api/news/img/{ids['news']}").status_code == 404
    assert c.get(f"/api/kb/{ids['kb']}").status_code == 404
    assert c.get(f"/api/boards/{ids['board']}").status_code == 404
    assert c.get(f"/api/boards/{ids['board']}/canvas").status_code == 404
    # даже администратор из чужого кабинета не видит запись по id
    assert admin.get(f"/api/programs/{data['rail']['program']}", headers={"X-Cabinet": "sea"}).status_code == 404


def test_foreign_cabinet_header_is_403(users):
    assert users["sea"].get("/api/programs", headers={"X-Cabinet": "rail"}).status_code == 403
    assert users["rail"].get("/api/programs", headers={"X-Cabinet": "sea"}).status_code == 403
    assert users["sea"].get("/api/programs?cab=rail").status_code == 403
    assert users["sea"].get("/api/programs", headers={"X-Cabinet": "space"}).status_code == 400


def test_sea_only_routes_closed_in_rail(users):
    assert users["rail"].get("/api/ais").status_code == 404
    assert users["rail"].get("/api/fleet").status_code == 404
    assert users["both"].get("/api/fleet", headers={"X-Cabinet": "rail"}).status_code == 404


def test_files_are_tagged_by_cabinet(users):
    sid = users["sea"].get("/api/state").json()["user"]["id"]
    rid = users["rail"].get("/api/state").json()["user"]["id"]
    files = Path(db.DATA_DIR) / "files"
    files.mkdir(exist_ok=True)
    (files / f"u{sid}_aaaaaaaaaaaa_x.txt").write_text("sea")
    (files / f"u{rid}r_bbbbbbbbbbbb_x.txt").write_text("rail")
    assert users["sea"].get(f"/api/file/u{sid}_aaaaaaaaaaaa_x.txt").status_code == 200
    assert users["rail"].get(f"/api/file/u{rid}r_bbbbbbbbbbbb_x.txt").status_code == 200
    assert users["sea"].get(f"/api/file/u{rid}r_bbbbbbbbbbbb_x.txt").status_code == 404
    assert users["rail"].get(f"/api/file/u{sid}_aaaaaaaaaaaa_x.txt").status_code == 404


def test_upload_goes_to_active_cabinet(users):
    c = users["both"]
    r = c.post("/api/upload", files={"file": ("plan.csv", b"a,b\n1,2\n", "text/csv")}, headers={"X-Cabinet": "rail"})
    assert r.status_code == 200, r.text
    row = db.one("SELECT domain, local_path FROM uploads WHERE id=?", (r.json()["id"],))
    assert row["domain"] == "rail" and Path(row["local_path"]).name.split("_")[0].endswith("r")


def test_both_cabinets_switch_and_stay_separate(users, data):
    c = users["both"]
    b1 = c.post("/api/boards", json={"question": "both-in-rail"}, headers={"X-Cabinet": "rail"}).json()["id"]
    assert "both-in-rail" in titles(c.get("/api/boards", headers={"X-Cabinet": "rail"}).json())
    assert "both-in-rail" not in titles(c.get("/api/boards", headers={"X-Cabinet": "sea"}).json())
    assert c.get(f"/api/boards/{b1}", headers={"X-Cabinet": "sea"}).status_code == 404
    assert c.put("/api/me/last-cabinet", json={"cab": "rail"}).status_code == 200
    assert c.get("/api/state").json()["user"]["last_cab"] == "rail"
    # без заголовка берётся последний выбранный кабинет
    assert "both-in-rail" in titles(c.get("/api/boards").json())


def test_primary_cabinet_cannot_be_disabled(users):
    assert users["rail"].put("/api/me/cabinets", json={"rail": False}).status_code == 400
    assert users["sea"].put("/api/me/last-cabinet", json={"cab": "rail"}).status_code == 403


def test_rail_content_is_separate(users):
    sea, rail = users["sea"].get("/api/regs").json(), users["rail"].get("/api/regs").json()
    assert {i["id"] for i in sea["items"]}.isdisjoint({i["id"] for i in rail["items"]})
    assert any(i["id"] == "ustav" for i in rail["items"]) and not any(i["id"] == "ustav" for i in sea["items"])
    assert users["rail"].get("/api/boards/examples").json() == [] or all("Dynagas" not in e["title"] for e in users["rail"].get("/api/boards/examples").json())
    nodes = users["rail"].get("/api/map/rail-sea-nodes").json()["nodes"]
    assert nodes and all(n["source_url"].startswith("https://") for n in nodes)


def test_rail_starter_content(users):
    rail, sea = users["rail"], users["sea"]
    slugs = {b["slug"] for b in rail.get("/api/programs").json()["builtin"]}
    assert {"wagons", "delay"} <= slugs
    assert rail.get("/run/builtin/wagons").status_code == 200
    assert sea.get("/run/builtin/wagons").status_code == 404   # ж/д инструмент закрыт в «Море»
    assert rail.get("/run/builtin/voyage").status_code == 404  # морской — закрыт в «Ж/д»
    ex = {e["slug"] for e in rail.get("/api/boards/examples").json()}
    assert "east-polygon" in ex and "dynagas" not in ex
    assert "east-polygon" not in {e["slug"] for e in sea.get("/api/boards/examples").json()}
    r = rail.post("/api/boards/examples/east-polygon")
    assert r.status_code == 200
    assert sea.get(f"/api/boards/{r.json()['id']}").status_code == 404


def test_example_cards_have_sources():
    import json
    from pathlib import Path
    d = json.loads((Path(__file__).parent.parent / "app" / "scen_seed" / "east_polygon.json").read_text(encoding="utf-8"))
    for c in d["data"]["cards"]:
        if c["kind"] == "evidence":
            assert c.get("source_url", "").startswith("https://"), c["id"]
