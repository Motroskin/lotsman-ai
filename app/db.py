"""SQLite: схема и мелкие помощники."""
import json
import os
import sqlite3
import threading
import time

DATA_DIR = os.environ.get("DATA_DIR", "/data")
DB_PATH = os.path.join(DATA_DIR, "lotsman.db")
_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  pw_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'user',
  disabled INTEGER NOT NULL DEFAULT 0,
  monthly_limit_usd REAL,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS conversations (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  last_response_id TEXT,
  model TEXT,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY,
  conv_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  meta TEXT,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS usage (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL,
  ts REAL NOT NULL,
  model TEXT,
  kind TEXT,
  input_tokens INTEGER, cached_tokens INTEGER, output_tokens INTEGER,
  tool_calls TEXT,
  cost_usd REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS usage_user_ts ON usage(user_id, ts);
CREATE TABLE IF NOT EXISTS uploads (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL,
  openai_file_id TEXT NOT NULL,
  filename TEXT NOT NULL,
  mime TEXT,
  size INTEGER,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS programs (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  description TEXT,
  html TEXT NOT NULL,
  shared INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS posts (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  tags TEXT,
  created_at REAL NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS posts_fts USING fts5(title, body, tags, content='posts', content_rowid='id', tokenize='unicode61');
CREATE TRIGGER IF NOT EXISTS posts_ai AFTER INSERT ON posts BEGIN
  INSERT INTO posts_fts(rowid, title, body, tags) VALUES (new.id, new.title, new.body, new.tags);
END;
CREATE TRIGGER IF NOT EXISTS posts_ad AFTER DELETE ON posts BEGIN
  INSERT INTO posts_fts(posts_fts, rowid, title, body, tags) VALUES('delete', old.id, old.title, old.body, old.tags);
END;
CREATE TABLE IF NOT EXISTS news (
  id INTEGER PRIMARY KEY,
  guid TEXT UNIQUE NOT NULL,
  source TEXT NOT NULL,
  title TEXT NOT NULL,
  link TEXT NOT NULL,
  summary TEXT,
  published REAL NOT NULL,
  fetched REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS news_pub ON news(published DESC);
CREATE TABLE IF NOT EXISTS ais (
  mmsi INTEGER PRIMARY KEY,
  name TEXT, shiptype INTEGER, dest TEXT,
  lat REAL, lon REAL, sog REAL, cog REAL, ts REAL
);
CREATE TABLE IF NOT EXISTS ais_track (
  mmsi INTEGER NOT NULL, ts REAL NOT NULL, lat REAL NOT NULL, lon REAL NOT NULL, sog REAL
);
CREATE INDEX IF NOT EXISTS ais_track_m ON ais_track(mmsi, ts);
CREATE TABLE IF NOT EXISTS fleet (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  mmsi INTEGER, imo INTEGER, name TEXT,
  interval_h INTEGER NOT NULL DEFAULT 6,
  created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS fleet_u ON fleet(user_id);
CREATE TABLE IF NOT EXISTS vf_pos (
  mmsi INTEGER PRIMARY KEY, imo INTEGER, name TEXT, shiptype INTEGER, lat REAL, lon REAL, sog REAL, cog REAL,
  draught REAL, dest TEXT, eta TEXT, ts REAL
);
CREATE TABLE IF NOT EXISTS vf_fetch (k TEXT PRIMARY KEY, fetched REAL NOT NULL);
CREATE TABLE IF NOT EXISTS vf_track (mmsi INTEGER NOT NULL, ts REAL NOT NULL, lat REAL, lon REAL, sog REAL);
CREATE INDEX IF NOT EXISTS vf_track_m ON vf_track(mmsi, ts);
CREATE TABLE IF NOT EXISTS boards (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, title TEXT NOT NULL, question TEXT, data TEXT,
  conv_id INTEGER, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS boards_u ON boards(user_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS regs (
  id INTEGER PRIMARY KEY, cat TEXT NOT NULL, title TEXT NOT NULL, issuer TEXT, ref TEXT, url TEXT,
  tags TEXT, summary TEXT, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS datasets (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, domain TEXT NOT NULL DEFAULT 'sea',
  name TEXT NOT NULL, filename TEXT, kind TEXT, sheet TEXT, rows INTEGER, cols INTEGER, columns TEXT,
  size INTEGER, path TEXT NOT NULL, note TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS datasets_u ON datasets(user_id, domain, updated_at DESC);
CREATE TABLE IF NOT EXISTS program_versions (
  id INTEGER PRIMARY KEY, program_id INTEGER NOT NULL, html TEXT NOT NULL, note TEXT, created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS program_versions_p ON program_versions(program_id, created_at DESC);
CREATE TABLE IF NOT EXISTS tool_state (
  user_id INTEGER NOT NULL, domain TEXT NOT NULL, tool TEXT NOT NULL, data TEXT NOT NULL, updated_at REAL NOT NULL,
  PRIMARY KEY (user_id, domain, tool)
);
CREATE TABLE IF NOT EXISTS kb_files (
  id INTEGER PRIMARY KEY,
  filename TEXT NOT NULL,
  openai_file_id TEXT,
  local_path TEXT,
  size INTEGER,
  created_at REAL NOT NULL
);
"""


def conn() -> sqlite3.Connection:
    c = getattr(_local, "c", None)
    if c is None:
        os.makedirs(DATA_DIR, exist_ok=True)
        c = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        _local.c = c
    return c


CABINET_TABLES = ("programs", "posts", "news", "conversations", "uploads", "boards", "kb_files", "regs")


def _cols(table):
    return {r["name"] for r in conn().execute(f"PRAGMA table_info({table})").fetchall()}


def _backup_before_migration():
    """Копия базы перед первой миграцией кабинетов (один раз)."""
    if "cabinets" in _cols("users") or not os.path.exists(DB_PATH):
        return None
    if not conn().execute("SELECT 1 FROM users LIMIT 1").fetchone():
        return None
    import shutil
    dst = DB_PATH + f".before-cabinets-{int(time.time())}.bak"
    conn().execute("PRAGMA wal_checkpoint(FULL)")
    shutil.copy2(DB_PATH, dst)
    return dst


def init():
    conn().executescript(SCHEMA)
    _backup_before_migration()
    # Кабинеты: всё, что было до них, относится к «Морю»
    for t in CABINET_TABLES:
        if "domain" not in _cols(t):
            conn().execute(f"ALTER TABLE {t} ADD COLUMN domain TEXT NOT NULL DEFAULT 'sea'")
    for sql in ("ALTER TABLE users ADD COLUMN cabinets TEXT NOT NULL DEFAULT 'sea'",
                "ALTER TABLE users ADD COLUMN primary_cab TEXT NOT NULL DEFAULT 'sea'",
                "ALTER TABLE users ADD COLUMN last_cab TEXT",
                "ALTER TABLE users ADD COLUMN gate_enabled INTEGER NOT NULL DEFAULT 0"):
        try:
            conn().execute(sql)
        except sqlite3.OperationalError:
            pass
    for t in ("programs", "posts", "news", "conversations", "boards"):
        conn().execute(f"CREATE INDEX IF NOT EXISTS {t}_domain ON {t}(domain)")
    for sql in ("ALTER TABLE uploads ADD COLUMN local_path TEXT",
                "ALTER TABLE ais ADD COLUMN draught REAL", "ALTER TABLE ais ADD COLUMN eta TEXT",
                "ALTER TABLE ais ADD COLUMN imo INTEGER", "ALTER TABLE ais ADD COLUMN src TEXT",
                "ALTER TABLE users ADD COLUMN fleet_quota INTEGER",
                "ALTER TABLE conversations ADD COLUMN mode TEXT NOT NULL DEFAULT 'main'",
                "ALTER TABLE news ADD COLUMN image TEXT"):
        try:
            conn().execute(sql)
        except sqlite3.OperationalError:
            pass


def q(sql, args=()):
    return [dict(r) for r in conn().execute(sql, args).fetchall()]


def one(sql, args=()):
    r = conn().execute(sql, args).fetchone()
    return dict(r) if r else None


def run(sql, args=()):
    cur = conn().execute(sql, args)
    return cur.lastrowid


def now():
    return time.time()


def get_setting(key, default=None):
    r = one("SELECT value FROM settings WHERE key=?", (key,))
    if r is None:
        return default
    try:
        return json.loads(r["value"])
    except Exception:
        return r["value"]


def set_setting(key, value):
    run("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value)))
