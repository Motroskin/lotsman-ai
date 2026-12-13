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
    posts = admin.get("/api/aj/telegram").json()["posts"]                         # журнал постов для админки
    assert any(p["id"] == iid and p["tg_message_id"] == 77 for p in posts)
    assert users["sea"].post("/api/aj/telegram/send", json={"text": "hi"}).status_code == 403
    assert admin.post("/api/aj/telegram/send", json={"text": "Анонс <b>выпуска</b>"}).json()["message_id"] == 77
    assert sent[-1][0] == "sendMessage" and "parse_mode" not in sent[-1][1]       # свой пост — простой текст
    assert admin.delete(f"/api/aj/issues/{iid}/telegram").json()["ok"]
    assert sent[-1][0] == "deleteMessage" and sent[-1][1]["message_id"] == 77
    assert admin.delete(f"/api/aj/issues/{iid}/telegram").status_code == 404
    db.set_setting("aj_tg_auto", False)


def test_redaction_keeps_own_admin_and_disables_lotsman_accounts(admin, monkeypatch):
    """На отдельной редакции разовая миграция Лоцмана не трогает администратора, а попавшие туда lotsman1–3 отключаются."""
    from app import main
    monkeypatch.setattr(ajpub, "MODE", "journal")
    adm = db.one("SELECT id, email, pw_hash FROM users WHERE role='admin' ORDER BY id LIMIT 1")
    db.run("DELETE FROM settings WHERE key IN ('migr_reset_access_v1','migr_redaction_accounts_v1')")
    main._migrate_reset_access()
    assert db.one("SELECT email, pw_hash FROM users WHERE id=?", (adm["id"],)) == {"email": adm["email"], "pw_hash": adm["pw_hash"]}
    made = []
    for login in ("lotsman1", "lotsman2", "lotsman3"):
        if not db.one("SELECT 1 FROM users WHERE email=?", (login,)):
            made.append(db.run("INSERT INTO users(email,name,pw_hash,created_at) VALUES(?,?,?,?)", (login, login, "x", db.now())))
        db.run("UPDATE users SET disabled=0 WHERE email=?", (login,))
    main._migrate_redaction_accounts()
    assert all(r["disabled"] for r in db.q("SELECT disabled FROM users WHERE email IN ('lotsman1','lotsman2','lotsman3')"))
    db.run("UPDATE users SET disabled=0 WHERE email IN ('lotsman1','lotsman2','lotsman3')")
    for uid in made:                          # тестовые учётки — убрать, чтобы не мешать другим тестам
        db.run("DELETE FROM users WHERE id=?", (uid,))
    db.set_setting("migr_reset_access_v1", True)
