"""Общая настройка тестов: отдельная временная база, без фоновых потоков и без ключей внешних сервисов."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="lotsman-test-")
os.environ["DATA_DIR"] = TMP
os.environ["SECRET_KEY"] = "t" * 48
os.environ["SETUP_TOKEN"] = "test-setup-token"
os.environ["INSECURE_COOKIES"] = "1"
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402  (TestClient без «with» не запускает фоновые потоки)

PASSWORD = "password-123456"


def new_client():
    c = TestClient(main.app)
    c.headers["X-Lotsman"] = "1"
    return c


@pytest.fixture(scope="session")
def admin():
    c = new_client()
    r = c.post("/api/setup", json={"token": "test-setup-token", "login": "admin", "password": PASSWORD})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture(scope="session")
def users(admin):
    """sea — только «Море», rail — только «Ж/д», both — оба кабинета (основной «Море»)."""
    out = {}
    r = admin.put("/api/admin/settings", json={"registration_open": True})    # по умолчанию регистрация закрыта
    assert r.status_code == 200, r.text
    for login, cab in (("seauser", "sea"), ("railuser", "rail"), ("bothuser", "sea")):
        c = new_client()
        r = c.post("/api/register", json={"login": login, "password": PASSWORD, "cabinet": cab})
        assert r.status_code == 200, r.text
        out[login] = c
    r = out["bothuser"].put("/api/me/cabinets", json={"rail": True})
    assert r.status_code == 200 and r.json()["cabinets"] == ["sea", "rail"], r.text
    return {"sea": out["seauser"], "rail": out["railuser"], "both": out["bothuser"]}


@pytest.fixture(autouse=True)
def _no_commons(monkeypatch):
    """Тесты не ходят в Wikimedia Commons: поиск фотографий подменён (в отдельных тестах — своими данными)."""
    from app import ajmedia

    def offline(*a, **k):
        raise OSError("сеть в тестах отключена")
    monkeypatch.setattr(ajmedia, "_get", offline)
    from app import ajtrust
    monkeypatch.setattr(ajtrust, "_get", offline)      # и страницы источников: в тестах — только подставные
    from app import db
    db.set_setting("aj_exam_weekly", False)             # плановый экзамен агентов включают отдельные тесты


@pytest.fixture(autouse=True)
def _no_market_network(monkeypatch):
    """Котировки в тестах не ходят в сеть: источники подменяются там, где нужны."""
    from app import ajecon

    def closed(*a, **k):
        raise RuntimeError("сеть в тестах закрыта")
    monkeypatch.setattr(ajecon, "_get", closed)
