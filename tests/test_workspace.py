"""Рабочее пространство: данные без ИИ, шаблоны и версии проектов, состояние, поиск, код системы."""
import io
import json

import openpyxl

from app import ai


CSV = "Судно;Груз, т;Дата;Порт\nАрктика;70 000;01.03.2026;Мурманск\nСевер;65 500,5;02.03.2026;Сабетта\nЮг;;03.03.2026;Мурманск\n"


def up(c, name, raw, cab=None):
    h = {"X-Cabinet": cab} if cab else {}
    return c.post("/api/data", files={"file": (name, raw, "application/octet-stream")}, headers=h)


def test_csv_upload_types_and_query(users):
    c = users["sea"]
    r = up(c, "рейсы.csv", CSV.encode("cp1251"))
    assert r.status_code == 200, r.text
    did = r.json()["ids"][0]
    d = c.get(f"/api/data/{did}").json()
    assert [x["type"] for x in d["columns"]] == ["text", "number", "date", "text"]
    assert d["rows"][1][1] == 65500.5 and d["rows"][0][2] == "2026-03-01" and d["rows"][2][1] is None
    s = c.get(f"/api/data/{did}?sort=1&desc=true").json()
    assert s["rows"][0][0] == "Арктика" and s["rows"][-1][0] == "Юг"   # пустые — в конце
    f = json.dumps([{"col": 3, "text": "мурм"}])
    assert c.get(f"/api/data/{did}", params={"f": f}).json()["total"] == 2
    assert c.get(f"/api/data/{did}?q=север").json()["total"] == 1
    st = c.get(f"/api/data/{did}/stats").json()["columns"][1]
    assert st["min"] == 65500.5 and st["max"] == 70000 and st["empty"] == 1
    csv = c.get(f"/api/data/{did}/download?fmt=csv")
    assert csv.status_code == 200 and "Арктика" in csv.content.decode("utf-8-sig")
    x = c.get(f"/api/data/{did}/download?fmt=xlsx")
    assert openpyxl.load_workbook(io.BytesIO(x.content)).active.max_row == 4


def test_xlsx_sheets_and_json(users):
    c = users["sea"]
    wb = openpyxl.Workbook()
    wb.active.title = "План"
    wb.active.append(["Месяц", "Тонн"])
    wb.active.append(["Январь", 100])
    ws = wb.create_sheet("Факт")
    ws.append(["Месяц", "Тонн"])
    ws.append(["Январь", 95])
    buf = io.BytesIO()
    wb.save(buf)
    ids = up(c, "план.xlsx", buf.getvalue()).json()["ids"]
    assert len(ids) == 2
    names = {d["name"] for d in c.get("/api/data").json()}
    assert {"план — План", "план — Факт"} <= names
    j = up(c, "a.json", json.dumps([{"a": 1, "b": "x"}, {"a": 2}]).encode()).json()["ids"][0]
    assert c.get(f"/api/data/{j}").json()["rows"] == [[1, "x"], [2, None]]
    assert up(c, "bad.exe", b"MZ").status_code == 400


def test_data_isolated_between_cabinets_and_users(users):
    c = users["both"]
    did = up(c, "rail.csv", b"a,b\n1,2\n", cab="rail").json()["ids"][0]
    assert c.get(f"/api/data/{did}", headers={"X-Cabinet": "rail"}).status_code == 200
    assert c.get(f"/api/data/{did}", headers={"X-Cabinet": "sea"}).status_code == 404
    assert users["sea"].get(f"/api/data/{did}").status_code == 404
    assert users["sea"].delete(f"/api/data/{did}").status_code == 404
    assert c.delete(f"/api/data/{did}", headers={"X-Cabinet": "rail"}).status_code == 200


def test_data_never_touches_ai(users, monkeypatch):
    """Загрузка, чтение и сохранение таблиц не вызывают клиент OpenAI."""
    def boom(*a, **k):
        raise AssertionError("таблица ушла в ИИ")
    monkeypatch.setattr(ai, "client", boom)
    c = users["sea"]
    did = up(c, "t.csv", b"x\n1\n").json()["ids"][0]
    c.get(f"/api/data/{did}"), c.get(f"/api/data/{did}/stats"), c.get(f"/api/data/{did}/all")
    assert c.post("/api/data/table", json={"name": "итог", "columns": ["a"], "rows": [[1], [2]]}).status_code == 200


def test_run_python_uses_local_runner(users, monkeypatch):
    seen = {}

    def fake(user, code, att, timeout=110):
        seen["code"], seen["att"] = code, att
        yield {"t": "result", "res": {"ok": True, "stdout": "42\n", "stderr": "", "seconds": 0.1}, "files": []}
    monkeypatch.setattr(ai, "run_python", fake)
    c = users["sea"]
    did = up(c, "рейсы2.csv", CSV.encode()).json()["ids"][0]
    r = c.post("/api/data/run", json={"code": "print(42)", "datasets": [did]}).json()
    assert r["ok"] and r["stdout"] == "42\n"
    assert "def table(name)" in seen["code"] and seen["att"][0]["filename"].endswith(".csv")
    assert users["rail"].post("/api/data/run", json={"code": "1", "datasets": [did]}).status_code == 404


def test_templates_versions_restore(users):
    c = users["sea"]
    tpl = {t["slug"] for t in c.get("/api/programs-templates").json()}
    assert {"blank", "calc", "data-dashboard", "scenarios"} <= tpl
    pid = c.post("/api/programs", json={"title": "Мой расчёт", "template": "calc"}).json()["id"]
    html0 = c.get(f"/api/programs/{pid}").json()["html"]
    assert "<title>Мой расчёт</title>" in html0
    run = c.get(f"/run/program/{pid}").text
    assert "window.Lotsman" in run
    assert c.put(f"/api/programs/{pid}", json={"html": "<p>v2</p>"}).status_code == 200
    vers = c.get(f"/api/programs/{pid}/versions").json()
    assert len(vers) == 1
    assert c.post(f"/api/programs/{pid}/versions/{vers[0]['id']}/restore").status_code == 200
    assert c.get(f"/api/programs/{pid}").json()["html"] == html0
    assert users["rail"].get(f"/api/programs/{pid}/versions").status_code == 404
    assert c.post("/api/programs", json={"template": "../etc"}).status_code == 404


def test_tool_state_per_cabinet(users):
    c = users["both"]
    assert c.put("/api/tool-state/bfleet", json={"data": {"a": 1}}, headers={"X-Cabinet": "sea"}).status_code == 200
    assert c.get("/api/tool-state/bfleet", headers={"X-Cabinet": "sea"}).json()["data"] == {"a": 1}
    assert c.get("/api/tool-state/bfleet", headers={"X-Cabinet": "rail"}).json()["data"] is None
    assert c.get("/api/tool-state/x/../y").status_code in (400, 404)


def test_search(users):
    c = users["sea"]
    c.post("/api/programs", json={"title": "Уникальный прибор Ромашка", "template": "blank"})
    items = c.get("/api/search?q=Ромашка").json()["items"]
    assert any(i["kind"] == "project" for i in items)
    assert not users["rail"].get("/api/search?q=Ромашка").json()["items"]


def test_system_code_admin_only(admin, users):
    assert users["sea"].get("/api/admin/source").status_code == 403
    files = {f["path"] for f in admin.get("/api/admin/source").json()}
    assert "app/main.py" in files and not any(".env" in f for f in files)
    assert admin.get("/api/admin/source/file", params={"path": "app/main.py"}).json()["text"].startswith('"""')
    assert admin.get("/api/admin/source/file", params={"path": "../../etc/passwd"}).status_code == 404
    pr = admin.get("/api/admin/prompts").json()
    assert any(p["key"] == "sea:main" and p["default"] for p in pr)
    assert admin.put("/api/admin/prompts/sea:main", json={"text": "Тест"}).status_code == 200
    assert ai.get_prompt("sea", "main") == "Тест"
    admin.put("/api/admin/prompts/sea:main", json={"text": ""})
    assert ai.get_prompt("sea", "main") == ai.SYSTEM_PROMPT


def test_preview_and_builtin_copy(users):
    c, r_ = users["sea"], users["rail"]
    u = c.post("/api/programs-preview", json={"html": "<p>черновик</p>"}).json()["url"]
    p = c.get(u)
    assert p.status_code == 200 and "черновик" in p.text and "Lotsman" in p.text
    assert "connect-src 'none'" in p.headers["content-security-policy"]
    assert r_.get(u).status_code == 404                     # чужой черновик не открыть
    slug = "voyage"
    pid = c.post(f"/api/builtin/{slug}/copy").json()["id"]
    pr = c.get(f"/api/programs/{pid}").json()
    assert "(моя версия)" in pr["title"] and len(pr["html"]) > 1000
    assert c.get(f"/api/builtin/{slug}/source").json()["html"] == (
        __import__("pathlib").Path("app/builtin/voyage.html").read_text(encoding="utf-8"))
