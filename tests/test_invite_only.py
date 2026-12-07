"""Регистрация закрыта по умолчанию; аккаунты выдаёт администратор, пароль показывается один раз."""
import re

from app import db, main


def test_registration_closed_by_default_and_admin_creates_users(admin):
    # временно вернуть умолчание: настройка не задана
    saved = db.get_setting("registration_open")
    db.run("DELETE FROM settings WHERE key='registration_open'")
    try:
        anon = admin.__class__(admin.app)
        anon.headers["X-Lotsman"] = "1"
        assert anon.get("/api/state").json()["registration_open"] is False
        r = anon.post("/api/register", json={"login": "stranger", "password": "password-123456"})
        assert r.status_code == 403
    finally:
        if saved is not None:
            db.set_setting("registration_open", saved)
    r = admin.post("/api/admin/users", json={"login": "Colleague.One", "cabinets": ["sea", "rail"]})
    assert r.status_code == 200, r.text
    pw = r.json()["password"]
    assert r.json()["login"] == "colleague.one" and re.fullmatch(r"([A-Za-z2-9]{4}-){3}[A-Za-z2-9]{4}", pw)
    assert admin.post("/api/admin/users", json={"login": "colleague.one"}).status_code == 400
    c = admin.__class__(admin.app)
    c.headers["X-Lotsman"] = "1"
    assert c.post("/api/login", json={"login": "colleague.one", "password": pw}).status_code == 200
    assert c.get("/api/me").json()["user"]["cabinets"] == ["sea", "rail"]
    assert c.post("/api/admin/users", json={"login": "x-hacker"}).status_code == 403
    assert c.get("/api/admin/pending-credentials").status_code == 403


def test_migration_creates_three_accounts_once(admin):
    db.run("DELETE FROM settings WHERE key IN ('migr_invite_only_v1','pending_credentials')")
    main._migrate_invite_only()
    creds = admin.get("/api/admin/pending-credentials").json()
    assert [x["login"] for x in creds] == ["lotsman1", "lotsman2", "lotsman3"]
    assert db.get_setting("registration_open") is False
    main._migrate_invite_only()                                   # повторный запуск ничего не меняет
    assert len(admin.get("/api/admin/pending-credentials").json()) == 3
    c = admin.__class__(admin.app)
    c.headers["X-Lotsman"] = "1"
    assert c.post("/api/login", json={"login": "lotsman2", "password": creds[1]["password"]}).status_code == 200
    assert admin.delete("/api/admin/pending-credentials").status_code == 200
    assert admin.get("/api/admin/pending-credentials").json() == []
    db.set_setting("registration_open", True)
