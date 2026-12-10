"""История «было → стало»: санкции, статусы объектов, ряды показателей по годам."""
from app import ajgraph, db


def test_history_and_series(admin):
    e = ajgraph.upsert("company", "Компания Дельта", None)
    ajgraph.set_sanctions(e, {"jurisdiction": "США", "list": "SDN", "since": "02.11.2023", "url": "https://ofac.example/1"})
    ajgraph.set_sanctions(e, {"jurisdiction": "США", "list": "SDN", "since": "02.11.2023", "url": "https://ofac.example/1"})   # повтор — не изменение
    ajgraph.set_sanctions(e, {"jurisdiction": "США", "list": "SDN", "since": "23.08.2024", "url": "https://ofac.example/2"})
    f = ajgraph.upsert("facility", "Терминал Дельта", None)
    assert ajgraph.history(f, "статус для Дельта", "уже есть", at="2024") and not ajgraph.history(f, "статус для Дельта", "уже есть")
    ajgraph.history(f, "статус для Дельта", "есть, но недоступно участнику", at="2025")
    for y, v in (("2023", 10.0), ("2024", 12.5), ("2025", 14.0)):
        ajgraph.metric(e, "вывоз", v, "млн т", {"l": "факт", "u": f"https://n.example/{y}"}, None, y)
    tl = ajgraph.timeline(e)
    assert any(t.get("old") == "не в списке" and t["new"] == "в списке SDN" for t in tl)
    assert any(t.get("old") == "02.11.2023" and t["new"] == "23.08.2024" for t in tl)
    ser = next(t for t in tl if t.get("series"))
    assert [p["y"] for p in ser["series"]] == ["2023", "2024", "2025"]
    ft = ajgraph.timeline(f)
    assert ft[0]["old"] == "уже есть" and ft[0]["new"] == "есть, но недоступно участнику"
    m = db.one("SELECT dst FROM aj_edges WHERE src=? AND rel='has_metric'", (e,))["dst"]
    txt = ajgraph.timeline_text([e, f, m])
    assert "2023: 10 → 2024: 12.5 → 2025: 14" in txt and "уже есть → есть, но недоступно участнику" in txt
    assert ajgraph.conflicts([m]) == []                                         # разные годы — ряд, а не противоречие
    assert admin.get(f"/api/aj/graph/node/{e}").json()["timeline"]
    assert ajgraph.retract(0, lambda u: u == "https://ofac.example/2") >= 1
    assert not any(t.get("new") == "23.08.2024" for t in ajgraph.timeline(e))
