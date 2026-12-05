"""Фоновые задачи: сбор новостей из RSS и поток AIS (aisstream.io).

Запускаются в одном воркере uvicorn — тот, кто первым захватил файловую блокировку.
"""
import calendar
import fcntl
import html
import json
import os
import re
import threading
import time

from . import db, security

DEFAULT_FEEDS = [
    ["gCaptain", "https://feeds.feedburner.com/gcaptain"],
    ["Splash247", "https://splash247.com/feed/"],
    ["The Maritime Executive", "https://maritime-executive.com/articles.rss"],
    ["MarineLink", "https://www.marinelink.com/news/rss"],
    ["Hellenic Shipping News", "https://www.hellenicshippingnews.com/feed/"],
    ["Offshore Energy", "https://www.offshore-energy.biz/feed/"],
    ["Ship Technology", "https://www.ship-technology.com/feed/"],
    ["S&P Global — Shipping", "https://www.spglobal.com/energy/en/rss/shipping"],
    ["PortNews", "https://portnews.ru/rss/"],
]
NEWS_EVERY = 30 * 60
_lock_file = None


def feeds():
    f = db.get_setting("news_feeds")
    return f if isinstance(f, list) and f else DEFAULT_FEEDS


def _clean(text, limit=320):
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return (text[:limit].rsplit(" ", 1)[0] + "…") if len(text) > limit else text


def fetch_news_once():
    import feedparser
    added = 0
    for name, url in feeds():
        try:
            d = feedparser.parse(url, agent="LotsmanBot/1.0 (+https://lotsmanai.com)")
        except Exception:
            continue
        for e in d.entries[:40]:
            link = e.get("link")
            title = _clean(e.get("title"), 300)
            if not link or not title:
                continue
            guid = e.get("id") or link
            t = e.get("published_parsed") or e.get("updated_parsed")
            pub = calendar.timegm(t) if t else time.time()
            try:
                db.run("INSERT OR IGNORE INTO news(guid,source,title,link,summary,published,fetched) VALUES(?,?,?,?,?,?,?)",
                       (guid[:500], name, title, link[:1000], _clean(e.get("summary")), pub, time.time()))
                added += 1
            except Exception:
                pass
    db.run("DELETE FROM news WHERE published < ?", (time.time() - 45 * 86400,))
    db.set_setting("news_last_fetch", time.time())
    return added


def _news_loop():
    while True:
        try:
            fetch_news_once()
        except Exception as e:
            print("news error:", e, flush=True)
        time.sleep(NEWS_EVERY)


# ---------- AIS ----------

AIS = {"connected": False, "error": None, "msgs": 0}
# Типы судов по ITU: 70–79 грузовые, 80–89 танкеры (в т.ч. газовозы)
KEEP_TYPES = set(range(70, 90))


def ais_key():
    enc = db.get_setting("aisstream_key_enc")
    return security.decrypt(enc) if enc else None


def _ais_loop():
    from websockets.sync.client import connect
    cache, last_flush = {}, time.time()
    while True:
        key = ais_key()
        if not key:
            AIS.update(connected=False, error=None)
            time.sleep(30)
            continue
        try:
            with connect("wss://stream.aisstream.io/v0/stream", open_timeout=15, close_timeout=5,
                         max_size=2 ** 22) as ws:
                ws.send(json.dumps({"APIKey": key, "BoundingBoxes": [[[-90, -180], [90, 180]]],
                                    "FilterMessageTypes": ["PositionReport", "ShipStaticData"]}))
                AIS.update(connected=True, error=None)
                while True:
                    if ais_key() != key:
                        break
                    raw = ws.recv(timeout=60)
                    AIS["msgs"] += 1
                    m = json.loads(raw)
                    meta = m.get("MetaData") or {}
                    mmsi = meta.get("MMSI")
                    if not mmsi:
                        continue
                    v = cache.setdefault(mmsi, {})
                    msg = m.get("Message") or {}
                    if m.get("MessageType") == "ShipStaticData":
                        sd = msg.get("ShipStaticData") or {}
                        v["type"] = sd.get("Type")
                        v["dest"] = (sd.get("Destination") or "").strip()[:40]
                        v["name"] = (sd.get("Name") or meta.get("ShipName") or "").strip()
                    elif m.get("MessageType") == "PositionReport":
                        pr = msg.get("PositionReport") or {}
                        v.update(lat=meta.get("latitude"), lon=meta.get("longitude"),
                                 sog=pr.get("Sog"), cog=pr.get("Cog"), ts=time.time())
                        v.setdefault("name", (meta.get("ShipName") or "").strip())
                    if time.time() - last_flush > 20:
                        rows = [(k, x.get("name"), x.get("type"), x.get("dest"), x["lat"], x["lon"], x.get("sog"),
                                 x.get("cog"), x["ts"]) for k, x in cache.items()
                                if x.get("type") in KEEP_TYPES and x.get("lat") is not None]
                        c = db.conn()
                        c.execute("BEGIN")
                        c.executemany("INSERT INTO ais(mmsi,name,shiptype,dest,lat,lon,sog,cog,ts) VALUES(?,?,?,?,?,?,?,?,?) "
                                      "ON CONFLICT(mmsi) DO UPDATE SET name=excluded.name, shiptype=excluded.shiptype, "
                                      "dest=excluded.dest, lat=excluded.lat, lon=excluded.lon, sog=excluded.sog, "
                                      "cog=excluded.cog, ts=excluded.ts", rows)
                        c.execute("DELETE FROM ais WHERE ts < ?", (time.time() - 6 * 3600,))
                        c.execute("COMMIT")
                        # держим кэш компактным
                        old = time.time() - 6 * 3600
                        for k in [k for k, x in cache.items() if x.get("ts", time.time()) < old]:
                            cache.pop(k, None)
                        last_flush = time.time()
                        db.set_setting("ais_status", {"connected": True, "error": None, "msgs": AIS["msgs"],
                                                      "vessels": len(rows), "at": last_flush})
        except Exception as e:
            AIS.update(connected=False, error=str(e)[:200])
            db.set_setting("ais_status", {"connected": False, "error": AIS["error"], "at": time.time()})
            time.sleep(20)


KB_SEED_DIR = os.path.join(os.path.dirname(__file__), "kb_seed")


def seed_kb_once():
    """Загружает документы базы методик из репозитория, если их ещё нет (нужен ключ OpenAI)."""
    import io
    import secrets as _s
    if not db.get_setting("openai_key_enc"):
        return 0
    from . import ai
    have = {r["filename"] for r in db.q("SELECT filename FROM kb_files")}
    todo = sorted(f for f in os.listdir(KB_SEED_DIR) if f.endswith(".md") and f not in have)
    if not todo:
        return 0
    cl = ai.client()
    vs = db.get_setting("vector_store_id")
    if not vs:
        vs = cl.vector_stores.create(name="Lotsman knowledge base").id
        db.set_setting("vector_store_id", vs)
    kb_dir = os.path.join(db.DATA_DIR, "kb")
    os.makedirs(kb_dir, exist_ok=True)
    n = 0
    for name in todo:
        data = open(os.path.join(KB_SEED_DIR, name), "rb").read()
        f = cl.files.create(file=(name, io.BytesIO(data)), purpose="assistants")
        cl.vector_stores.files.create(vector_store_id=vs, file_id=f.id)
        path = os.path.join(kb_dir, f"{_s.token_hex(6)}_{re.sub(r'[^\w.\- ]', '_', name)}")
        open(path, "wb").write(data)
        db.run("INSERT INTO kb_files(filename,openai_file_id,local_path,size,created_at) VALUES(?,?,?,?,?)",
               (name, f.id, path, len(data), time.time()))
        n += 1
    return n


def _kb_loop():
    while True:
        try:
            if seed_kb_once():
                print("kb seeded", flush=True)
        except Exception as e:
            print("kb seed error:", e, flush=True)
        time.sleep(120)


def start():
    """Захватить блокировку и запустить фоновые потоки (только в одном процессе)."""
    global _lock_file
    os.makedirs(db.DATA_DIR, exist_ok=True)
    _lock_file = open(os.path.join(db.DATA_DIR, "background.lock"), "w")
    try:
        fcntl.flock(_lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    threading.Thread(target=_news_loop, daemon=True, name="news").start()
    threading.Thread(target=_ais_loop, daemon=True, name="ais").start()
    threading.Thread(target=_kb_loop, daemon=True, name="kb").start()
    return True
