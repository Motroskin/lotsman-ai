"""Открытая редакция: сайт для читателей и публикация выпуска в Telegram."""
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import ajpub, db


def issue(title="А ты знал, что флот упирается в зиму?", short="Зимой флота не хватает на треть.", trust=0.82):
    return db.run("INSERT INTO aj_issues(case_id,title,short,lead,body,sources,trust,published_at) VALUES(?,?,?,?,?,?,?,?)",
                  (None, title, short, "Лид выпуска.", "## Что нашли\n\nТекст [факт].", "[]", trust, time.time()))


def test_public_site_pages(admin, monkeypatch):
    iid = issue()
    monkeypatch.setattr(ajpub, "PUBLIC", True)
    app = FastAPI()
    ajpub.mount(app, None, Path(__file__).resolve().parents[1] / "app" / "static")
    c = TestClient(app)
    front = c.get("/").text
    assert "А ты знал, что флот упирается в зиму?" in front and "надёжность 0,82" in front and f'href="/i/{iid}"' in front
    page = c.get(f"/i/{iid}")
    assert page.status_code == 200 and "← Все выпуски" in page.text and "/api/aj/issues" not in page.text   # без ссылок в рабочую часть
    assert c.get("/i/999999").status_code == 404 and c.get("/i/img/999999").status_code == 404
    assert c.get("/redaction").status_code == 200


def test_platform_mode_has_no_public_pages(admin):
    assert not ajpub.PUBLIC
    assert admin.get("/api/state").json()["mode"] == "platform"


def test_telegram_settings_and_post(admin, users, monkeypatch):
    assert users["sea"].put("/api/aj/telegram", json={"chat": "@x"}).status_code == 403
    assert admin.put("/api/aj/telegram", json={"token": "нетокен"}).status_code == 400
    assert admin.put("/api/aj/telegram", json={"chat": "канал"}).status_code == 400
    r = admin.put("/api/aj/telegram", json={"token": "123456789:AAH" + "x" * 32, "chat": "@lotsman_test", "auto": True}).json()
    assert r["token"] and r["chat"] == "@lotsman_test" and r["auto"]
    assert "AAH" not in admin.get("/api/aj/telegram").text                         # токен наружу не отдаётся
    sent = []

    def fake(method, fields=None, files=None, token=None, timeout=30):
        sent.append((method, fields, files, token))
        return {"message_id": 77}
    monkeypatch.setattr(ajpub, "tg_call", fake)
    iid = issue(short="x" * 2000)
    assert admin.post(f"/api/aj/issues/{iid}/telegram").json()["message_id"] == 77
    method, fields, files, _ = sent[-1]
    assert method == "sendMessage" and fields["chat_id"] == "@lotsman_test" and fields["parse_mode"] == "HTML"
    assert len(fields["text"]) <= 1024 and "Читать выпуск" in fields["text"] and "Надёжность фактов: 0,82" in fields["text"]
    assert admin.post(f"/api/aj/issues/{iid}/telegram").json()["message_id"] == 77 and len(sent) == 1    # повтор не публикуется
    ajpub.on_done(issue(title="Второй"))                                           # автопубликация
    assert len(sent) == 2
    assert ajpub.tg_token().startswith("123456789:")
    db.set_setting("aj_tg_auto", False)
