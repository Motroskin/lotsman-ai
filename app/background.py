"""Фоновые задачи: сбор новостей из RSS и живые суда AIS (Digitraffic, Kystverket, aisstream.io).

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

KEEP_TYPES = set(range(70, 90))   # 7x — грузовые, 8x — танкеры и газовозы
AIS_LOCK = threading.Lock()
AIS_CACHE = {}    # mmsi -> {name, type, dest, lat, lon, sog, cog, ts, src}
AIS_SRC = {}      # источник -> {ok, error, at, msgs}
AIS_TTL = 6 * 3600


def ais_key():
    enc = db.get_setting("aisstream_key_enc")
    return security.decrypt(enc) if enc else None


def _src(name, ok, error=None, add=0):
    st = AIS_SRC.setdefault(name, {"ok": False, "error": None, "at": 0, "msgs": 0})
    st.update(ok=ok, error=(str(error)[:200] if error else None), at=time.time())
    st["msgs"] += add


def _upd(mmsi, src, **kw):
    """Обновить судно в общем кэше. Позиция (lat/lon) ставит отметку времени."""
    try:
        mmsi = int(mmsi)
    except (TypeError, ValueError):
        return
    if not (100000000 <= mmsi <= 999999999):
        return
    kw = {k: v for k, v in kw.items() if v is not None}
    with AIS_LOCK:
        v = AIS_CACHE.setdefault(mmsi, {})
        v.update(kw)
        if "lat" in kw:
            v["src"] = src
            v.setdefault("ts", time.time())


def _flush_loop():
    while True:
        time.sleep(30)
        _flush_once()


def _flush_once():
    if True:
        try:
            now = time.time()
            with AIS_LOCK:
                for k in [k for k, x in AIS_CACHE.items() if x.get("ts", now) < now - AIS_TTL]:
                    AIS_CACHE.pop(k, None)
                rows = [(k, (x.get("name") or "").strip()[:40], x.get("type"), (x.get("dest") or "").strip()[:40],
                         x["lat"], x["lon"], x.get("sog"), x.get("cog"), x["ts"], x.get("draught"), x.get("eta"),
                         x.get("imo"), x.get("src"))
                        for k, x in AIS_CACHE.items()
                        if x.get("type") in KEEP_TYPES and x.get("lat") is not None
                        and -90 <= x["lat"] <= 90 and -180 <= x["lon"] <= 180]
                track = []
                for r in rows:
                    x = AIS_CACHE[r[0]]
                    lt = x.get("_trk")
                    if not lt or (r[8] - lt[0] > 600 and (abs(r[4] - lt[1]) + abs(r[5] - lt[2]) > 0.005 or r[8] - lt[0] > 3 * 3600)):
                        if r[8] > now - 3 * 3600:
                            track.append((r[0], r[8], r[4], r[5], r[6]))
                            x["_trk"] = (r[8], r[4], r[5])
            c = db.conn()
            c.execute("BEGIN")
            c.executemany("INSERT INTO ais(mmsi,name,shiptype,dest,lat,lon,sog,cog,ts,draught,eta,imo,src) "
                          "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
                          "ON CONFLICT(mmsi) DO UPDATE SET name=excluded.name, shiptype=excluded.shiptype, "
                          "dest=excluded.dest, lat=excluded.lat, lon=excluded.lon, sog=excluded.sog, "
                          "cog=excluded.cog, ts=excluded.ts, draught=excluded.draught, eta=excluded.eta, "
                          "imo=excluded.imo, src=excluded.src", rows)
            c.executemany("INSERT INTO ais_track(mmsi,ts,lat,lon,sog) VALUES(?,?,?,?,?)", track)
            c.execute("DELETE FROM ais WHERE ts < ?", (now - AIS_TTL,))
            if int(now) % 3600 < 31:
                c.execute("DELETE FROM ais_track WHERE ts < ?", (now - 7 * 86400,))
            c.execute("COMMIT")
            db.set_setting("ais_status", {"connected": any(v.get("ok") for v in AIS_SRC.values()),
                                          "vessels": len(rows), "sources": AIS_SRC, "at": now})
        except Exception as e:  # noqa: BLE001
            try:
                db.conn().execute("ROLLBACK")
            except Exception:
                pass
            print("ais flush:", e, flush=True)


# --- Источник 1: Digitraffic (Финляндия) — открытые данные, без ключа, Балтика ---
DT = "https://meri.digitraffic.fi/api/ais/v1"


def _dt_get(path):
    import gzip
    import urllib.request
    req = urllib.request.Request(DT + path, headers={"Digitraffic-User": "Lotsman/lotsmanai.com",
                                                     "Accept-Encoding": "gzip", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip" or raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
    return json.loads(raw)


def _dt_eta(e):
    """ETA в AIS упакована битами: месяц, день, час, минута."""
    try:
        e = int(e)
        mo, d, h, mi = (e >> 16) & 15, (e >> 11) & 31, (e >> 6) & 31, e & 63
        return f"{d:02d}.{mo:02d} {h:02d}:{mi:02d}" if 1 <= mo <= 12 and 1 <= d <= 31 and h < 24 and mi < 60 else None
    except (TypeError, ValueError):
        return None


def _digitraffic_loop():
    last_meta = 0
    while True:
        try:
            if time.time() - last_meta > 30 * 60:
                for m in _dt_get("/vessels"):
                    _upd(m.get("mmsi"), "digitraffic", name=m.get("name"), type=m.get("shipType"),
                         dest=m.get("destination"), draught=(m.get("draught") or 0) / 10 or None,
                         imo=m.get("imo") or None, eta=_dt_eta(m.get("eta")))
                last_meta = time.time()
            data = _dt_get("/locations")
            n = 0
            for f in data.get("features") or []:
                pr = f.get("properties") or {}
                co = (f.get("geometry") or {}).get("coordinates") or [None, None]
                if co[0] is None:
                    continue
                ts = (pr.get("timestampExternal") or 0) / 1000 or time.time()
                if ts < time.time() - AIS_TTL:
                    continue
                _upd(pr.get("mmsi") or f.get("mmsi"), "digitraffic", lat=co[1], lon=co[0],
                     sog=pr.get("sog"), cog=pr.get("cog"), ts=ts)
                n += 1
            _src("digitraffic", True, add=n)
        except Exception as e:  # noqa: BLE001
            _src("digitraffic", False, e)
        time.sleep(90)


# --- Источник 2: Kystverket (Норвегия) — открытый поток NMEA без регистрации, побережье Норвегии и Шпицберген ---
KYST = ("153.44.253.27", 5631)


def _ais_decoded(d, src):
    t = d.get("msg_type")
    if t in (1, 2, 3, 18, 19, 27):
        lat, lon = d.get("lat"), d.get("lon")
        if lat is None or lon is None or abs(lat) > 90 or abs(lon) > 180:
            return
        sog = d.get("speed")
        _upd(d.get("mmsi"), src, lat=lat, lon=lon, sog=sog if sog is not None and sog < 102.2 else None,
             cog=d.get("course"), ts=time.time())
        if t == 19 and d.get("ship_type"):
            _upd(d.get("mmsi"), src, type=int(d["ship_type"]), name=d.get("shipname"))
    elif t == 5:
        eta = None
        if d.get("month") and d.get("day") and (d.get("hour") or 0) < 24 and (d.get("minute") or 0) < 60:
            eta = f"{d['day']:02d}.{d['month']:02d} {d.get('hour') or 0:02d}:{d.get('minute') or 0:02d}"
        _upd(d.get("mmsi"), src, type=int(d.get("ship_type") or 0), name=d.get("shipname"), dest=d.get("destination"),
             draught=d.get("draught") or None, imo=d.get("imo") or None, eta=eta)
    elif t == 24:
        if d.get("shipname"):
            _upd(d.get("mmsi"), src, name=d.get("shipname"))
        if d.get("ship_type"):
            _upd(d.get("mmsi"), src, type=int(d["ship_type"]))


def _nmea_stream(host, port, src):
    """Читает поток NMEA по TCP: срезает tag block, собирает многочастные сообщения, декодирует pyais."""
    import socket
    from pyais import decode
    st = AIS_SRC.setdefault(src, {"ok": True, "error": None, "at": time.time(), "msgs": 0})
    st.update(lines=0, decoded=0, bad=0)
    parts, buf = {}, b""
    with socket.create_connection((host, port), timeout=30) as sock:
        sock.settimeout(90)
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                return
            buf += chunk
            *lines, buf = buf.split(b"\n")
            for raw in lines:
                line = raw.decode("ascii", "ignore").strip()
                if "!" not in line:
                    continue
                line = line[line.index("!"):]           # без tag block \s:...,c:...*hh\
                st["lines"] += 1
                f = line.split(",")
                if len(f) < 7:
                    continue
                try:
                    total, num = int(f[1]), int(f[2])
                    if total == 1:
                        msg = decode(line)
                    else:
                        key = (f[3], f[4], total)
                        parts.setdefault(key, {})[num] = line
                        if len(parts[key]) < total:
                            if len(parts) > 2000:
                                parts.clear()
                            continue
                        group = parts.pop(key)
                        msg = decode(*[group[i] for i in sorted(group)])
                    _ais_decoded(msg.asdict(), src)
                    st["decoded"] += 1
                    st["msgs"] += 1
                except Exception as e:  # noqa: BLE001
                    st["bad"] += 1
                    if st["bad"] % 200 == 1:
                        st["last_bad"] = f"{type(e).__name__}: {str(e)[:80]}"
            st.update(ok=True, at=time.time())


def _kystverket_loop():
    while True:
        try:
            _nmea_stream(*KYST, "kystverket")
            _src("kystverket", False, "поток закрыт сервером")
        except Exception as e:  # noqa: BLE001
            _src("kystverket", False, e)
        time.sleep(30)


# --- Источник 3: aisstream.io — глобальный, нужен ключ (выдача новых ключей сейчас закрыта) ---
def _ais_loop():
    from websockets.sync.client import connect
    cache, last_flush = {}, time.time()
    while True:
        key = ais_key()
        if not key:
            AIS_SRC.pop("aisstream", None)
            time.sleep(60)
            continue
        try:
            with connect("wss://stream.aisstream.io/v0/stream", open_timeout=15, close_timeout=5,
                         max_size=2 ** 22) as ws:
                ws.send(json.dumps({"APIKey": key, "BoundingBoxes": [[[-90, -180], [90, 180]]],
                                    "FilterMessageTypes": ["PositionReport", "ShipStaticData"]}))
                _src("aisstream", True)
                while True:
                    if ais_key() != key:
                        break
                    raw = ws.recv(timeout=60)
                    m = json.loads(raw)
                    meta = m.get("MetaData") or {}
                    mmsi = meta.get("MMSI")
                    msg = m.get("Message") or {}
                    if m.get("MessageType") == "ShipStaticData":
                        sd = msg.get("ShipStaticData") or {}
                        e = sd.get("Eta") or {}
                        _upd(mmsi, "aisstream", type=sd.get("Type"), dest=sd.get("Destination"),
                             name=sd.get("Name") or meta.get("ShipName"), draught=sd.get("MaximumStaticDraught") or None,
                             imo=sd.get("ImoNumber") or None,
                             eta=(f"{e['Day']:02d}.{e['Month']:02d} {e.get('Hour', 0):02d}:{e.get('Minute', 0):02d}"
                                  if e.get("Month") and e.get("Day") else None))
                    elif m.get("MessageType") == "PositionReport":
                        pr = msg.get("PositionReport") or {}
                        _upd(mmsi, "aisstream", lat=meta.get("latitude"), lon=meta.get("longitude"),
                             sog=pr.get("Sog"), cog=pr.get("Cog"), ts=time.time())
                    AIS_SRC["aisstream"]["msgs"] += 1
        except Exception as e:
            _src("aisstream", False, e)
            time.sleep(30)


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


SEED_DIR = os.path.join(os.path.dirname(__file__), "community_seed")
COMMUNITY_SEED = [
    # (флаг, файл, название, описание, прежние названия — их запись заменяется)
    ("seed_flotometr_v2", "flotometr.html", "ФлотоМетр",
     "Обратная судоцентрическая задача: по имеющемуся флоту (конвенционалы + Arc7), доступности и мощностям "
     "перевалок, доле Китая и ледовой обстановке находит максимальный месячный вывоз Q и оптимальную раскладку "
     "партий по маршрутам. Поле покрытия Nconv × Arc7 → Q с изолиниями, загрузка перевалок, маршруты, "
     "предельный эффект +1 конвенционал / +1 Arc7, сценарии, экспорт SVG, партии/мес или MTPA. "
     "Ключевые слова: флотометр, флот, номограмма, судосутки, перевалка, хаб, Arc7, конвенционал, вывоз.",
     ("Флотометр", "ФлотоМетр")),
]


def seed_community_once():
    """Публикует в библиотеке сообщества стартовые проекты от имени администратора (один раз на версию)."""
    admin = db.one("SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1")
    if not admin:
        return False
    for flag, fname, title, desc, old_titles in COMMUNITY_SEED:
        if db.get_setting(flag):
            continue
        with open(os.path.join(SEED_DIR, fname), encoding="utf-8") as f:
            page = f.read()
        now = db.now()
        marks = ",".join("?" * len(old_titles))
        prev = db.one(f"SELECT id FROM programs WHERE user_id=? AND title IN ({marks}) ORDER BY id LIMIT 1",
                      (admin["id"], *old_titles))
        if prev:
            db.run("UPDATE programs SET title=?, description=?, html=?, shared=1, updated_at=? WHERE id=?",
                   (title, desc, page, now, prev["id"]))
        else:
            db.run("INSERT INTO programs(user_id,title,description,html,shared,created_at,updated_at) "
                   "VALUES(?,?,?,?,1,?,?)", (admin["id"], title, desc, page, now, now))
        db.set_setting(flag, True)
    return True


def _seed_loop():
    while True:
        try:
            if seed_community_once():
                return
        except Exception as e:  # noqa: BLE001
            print("seed:", e, flush=True)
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
    threading.Thread(target=_digitraffic_loop, daemon=True, name="ais-digitraffic").start()
    threading.Thread(target=_kystverket_loop, daemon=True, name="ais-kystverket").start()
    threading.Thread(target=_flush_loop, daemon=True, name="ais-flush").start()
    threading.Thread(target=_seed_loop, daemon=True, name="seed").start()
    threading.Thread(target=_kb_loop, daemon=True, name="kb").start()
    return True
