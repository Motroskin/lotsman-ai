"""Миграция: база до кабинетов становится «Морем», старые проекты открываются как раньше."""
import os
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_old_database_becomes_sea():
    d = tempfile.mkdtemp(prefix="lotsman-mig-")
    sys.path.insert(0, str(ROOT))
    from app import db as dbmod  # схема без колонок кабинетов — так выглядела база до миграции
    con = sqlite3.connect(os.path.join(d, "lotsman.db"))
    con.executescript(dbmod.SCHEMA)
    con.execute("INSERT INTO users(id,email,name,pw_hash,role,created_at) VALUES(1,'old','old','x','user',0)")
    con.execute("INSERT INTO programs(id,user_id,title,description,html,shared,created_at,updated_at) VALUES(7,1,'Флотометр','',"
                "'<h1>old</h1>',0,0,0)")
    con.commit()
    con.close()
    script = textwrap.dedent("""
        from fastapi.testclient import TestClient
        from app import main, db, security
        u = db.one("SELECT cabinets, primary_cab FROM users WHERE id=1")
        assert u == {"cabinets": "sea", "primary_cab": "sea"}, u
        assert db.one("SELECT domain FROM programs WHERE id=7")["domain"] == "sea"
        c = TestClient(main.app); c.headers["X-Lotsman"] = "1"
        c.cookies.set(security.COOKIE, security.create_session(1))
        assert c.get("/api/programs").json()["mine"][0]["title"] == "Флотометр"
        r = c.get("/run/program/7"); assert r.status_code == 200 and "old" in r.text
        assert c.get("/api/programs", headers={"X-Cabinet": "rail"}).status_code == 403
        print("ok")
    """)
    env = {**os.environ, "DATA_DIR": d, "SECRET_KEY": "m" * 48, "INSECURE_COOKIES": "1"}
    r = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert any(f.name.startswith("lotsman.db.before-cabinets-") for f in Path(d).iterdir()), "нет резервной копии перед миграцией"


def test_rail_layer_off_by_default():
    """На морской карте слой «Ж/д пути и перевалки» по умолчанию выключен."""
    js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
    assert 'chk("rail", "Ж/д пути и перевалки ж/д–море", NODE_COL, false)' in js
    assert '["export", "import", "chokes", "ais"].forEach(k => layers[k].addTo(worldMap));' in js
