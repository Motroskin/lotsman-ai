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
DEFAULT_FEEDS_RAIL = [
    ["Vgudok", "https://vgudok.com/rss.xml"],
    ["RailFreight.com", "https://www.railfreight.com/feed/"],
    ["Railway Gazette International", "https://www.railwaygazette.com/rss"],
]
NEWS_EVERY = 30 * 60
_lock_file = None


def feeds(dom="sea"):
    f = db.get_setting("news_feeds" if dom == "sea" else f"news_feeds_{dom}")
    return f if isinstance(f, list) and f else (DEFAULT_FEEDS if dom == "sea" else DEFAULT_FEEDS_RAIL)


def _clean(text, limit=320):
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return (text[:limit].rsplit(" ", 1)[0] + "…") if len(text) > limit else text


_IMG_RX = re.compile(r"""<img[^>]+src=["']([^"']+)["']""", re.I)
_OG_RX = re.compile(r"""<meta[^>]+(?:property|name)=["'](?:og:image(?::secure_url)?|twitter:image(?::src)?)["'][^>]*>""", re.I)
_CONTENT_RX = re.compile(r"""content=["']([^"']+)["']""", re.I)
UA = "Mozilla/5.0 (compatible; LotsmanBot/1.0; +https://lotsmanai.com)"


def _entry_image(e):
    """Картинка из RSS: media:content, media:thumbnail, enclosure, затем первая <img> в тексте."""
    for key in ("media_content", "media_thumbnail"):
        for m in e.get(key) or []:
            u = m.get("url")
            if u and (m.get("medium") in (None, "image") or re.search(r"\.(jpe?g|png|webp)(\?|$)", u, re.I)):
                return u
    for l in (e.get("enclosures") or []) + (e.get("links") or []):
        if (l.get("type") or "").startswith("image/") and l.get("href"):
            return l["href"]
    for txt in [c.get("value") for c in e.get("content") or []] + [e.get("summary")]:
        m = _IMG_RX.search(txt or "")
        if m and not re.search(r"(pixel|spacer|feedburner|gravatar|emoji|1x1)", m.group(1), re.I):
            return html.unescape(m.group(1))
    return None


def _public_url(u):
    """Только http(s) на публичные адреса — защита от обращений во внутреннюю сеть."""
    import ipaddress
    import socket
    import urllib.parse
    try:
        p = urllib.parse.urlsplit(u)
        if p.scheme not in ("http", "https") or not p.hostname:
            return False
        for info in socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80)):
            if not ipaddress.ip_address(info[4][0]).is_global:
                return False
        return True
    except Exception:
        return False


def _get(url, limit, timeout=10, accept="*/*"):
    import urllib.request

    class Safe(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, hdrs, newurl):
            if not _public_url(newurl):
                return None
            return super().redirect_request(req, fp, code, msg, hdrs, newurl)
    if not _public_url(url):
        raise ValueError("адрес не разрешён")
    op = urllib.request.build_opener(Safe)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with op.open(req, timeout=timeout) as r:
        data = r.read(limit + 1)
        if len(data) > limit:
            raise ValueError("слишком большой файл")
        return data, r.headers.get("Content-Type", ""), r.geturl()


def _og_image(link):
    import urllib.parse
    try:
        data, ct, final = _get(link, 1_500_000, accept="text/html")
    except Exception:
        return ""
    head = data[:600_000].decode("utf-8", "ignore")
    for tag in _OG_RX.findall(head):
        m = _CONTENT_RX.search(tag)
        if m:
            return urllib.parse.urljoin(final, html.unescape(m.group(1)))
    return ""


def news_img_dir():
    d = os.path.join(db.DATA_DIR, "newsimg")
    os.makedirs(d, exist_ok=True)
    return d


def news_image_file(nid):
    """Скачивает картинку новости, ужимает до 960 px в WebP и кэширует. None — картинки нет."""
    d = news_img_dir()
    path, miss = os.path.join(d, f"{nid}.webp"), os.path.join(d, f"{nid}.none")
    if os.path.exists(path):
        return path
    if os.path.exists(miss):
        return None
    row = db.q("SELECT image FROM news WHERE id=?", (nid,))
    url = row[0]["image"] if row else None
    if not url:
        return None
    try:
        import io
        from PIL import Image
        data, ct, _ = _get(url, 12_000_000, timeout=15, accept="image/*")
        im = Image.open(io.BytesIO(data))
        im.draft("RGB", (1920, 1920))
        im = im.convert("RGB")
        if im.width < 240 or im.height < 120:
            raise ValueError("слишком маленькая")
        im.thumbnail((960, 960))
        tmp = path + ".tmp"
        im.save(tmp, "WEBP", quality=78, method=4)
        os.replace(tmp, path)
        return path
    except Exception:
        open(miss, "w").close()
        return None


def news_images_once(limit=60):
    """Для свежих новостей без картинки в RSS берём og:image со страницы и прогреваем кэш."""
    for r in db.q("SELECT id,link FROM news WHERE image IS NULL AND published>? ORDER BY published DESC LIMIT ?",
                  (time.time() - 10 * 86400, limit)):
        db.run("UPDATE news SET image=? WHERE id=?", (_og_image(r["link"]), r["id"]))
    for r in db.q("SELECT id FROM news WHERE image<>'' ORDER BY published DESC LIMIT ?", (limit * 2,)):
        news_image_file(r["id"])
    keep = {f"{r['id']}" for r in db.q("SELECT id FROM news")}
    d = news_img_dir()
    for f in os.listdir(d):
        if f.split(".")[0] not in keep:
            try:
                os.remove(os.path.join(d, f))
            except OSError:
                pass


def fetch_news_once():
    import feedparser
    added = 0
    for dom, name, url in [("sea", n, u) for n, u in feeds("sea")] + [("rail", n, u) for n, u in feeds("rail")]:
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
                img = _entry_image(e)
                db.run("INSERT OR IGNORE INTO news(guid,source,title,link,summary,published,fetched,image,domain) VALUES(?,?,?,?,?,?,?,?,?)",
                       (guid[:500], name, title, link[:1000], _clean(e.get("summary")), pub, time.time(), img and img[:1000], dom))
                if img:
                    db.run("UPDATE news SET image=? WHERE guid=? AND (image IS NULL OR image='')", (img[:1000], guid[:500]))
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
        try:
            news_images_once()
        except Exception as e:
            print("news images error:", e, flush=True)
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


# --- Источник 2б: BarentsWatch (Норвегия) — бесплатно, нужен API-клиент (client_id + secret) ---
BW = {"tok": None, "exp": 0}


def bw_creds():
    cid, enc = db.get_setting("bw_client_id"), db.get_setting("bw_secret_enc")
    return (cid, security.decrypt(enc)) if cid and enc else None


def _http_json(url, data=None, headers=None, form=None, timeout=60):
    import urllib.parse
    import urllib.request
    h = {"Accept": "application/json", "User-Agent": "Lotsman/1.0 (+https://lotsmanai.com)"}
    h.update(headers or {})
    body = None
    if form is not None:
        body = urllib.parse.urlencode(form).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded"
    elif data is not None:
        body = json.dumps(data).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=h, method="POST" if body is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"null")


def _iso_ts(s):
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def _eta_short(s):
    from datetime import datetime
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d.strftime("%d.%m %H:%M") if d.year > 2000 else None
    except (TypeError, ValueError):
        return None


def _barentswatch_loop():
    import urllib.error
    while True:
        c = bw_creds()
        if not c:
            AIS_SRC.pop("barentswatch", None)
            time.sleep(60)
            continue
        try:
            if not BW["tok"] or time.time() > BW["exp"] - 120:
                t = _http_json("https://id.barentswatch.no/connect/token",
                               form={"client_id": c[0], "client_secret": c[1], "scope": "ais",
                                     "grant_type": "client_credentials"})
                BW.update(tok=t["access_token"], exp=time.time() + int(t.get("expires_in", 3600)))
            rows = _http_json("https://live.ais.barentswatch.no/live/v1/latest/combined",
                              data={"modelType": "Full", "modelFormat": "Json", "shipTypes": sorted(KEEP_TYPES)},
                              headers={"Authorization": "bearer " + BW["tok"]}, timeout=120) or []
            n = 0
            for m in rows:
                ts = _iso_ts(m.get("msgtime")) or time.time()
                if ts < time.time() - AIS_TTL or m.get("latitude") is None:
                    continue
                d = m.get("draught")
                d = (d / 10 if d and d > 25 else d) or None
                _upd(m.get("mmsi"), "barentswatch", lat=m.get("latitude"), lon=m.get("longitude"),
                     sog=m.get("speedOverGround"), cog=m.get("courseOverGround"), ts=ts,
                     type=m.get("shipType"), name=m.get("name"), dest=m.get("destination"),
                     draught=d, imo=m.get("imoNumber") or None, eta=_eta_short(m.get("eta")))
                n += 1
            _src("barentswatch", True, add=n)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                BW["tok"] = None
            _src("barentswatch", False, f"HTTP {e.code}")
        except Exception as e:  # noqa: BLE001
            _src("barentswatch", False, e)
        time.sleep(120)


# --- Платное отслеживание: VesselFinder API по ключу администратора, только суда из «Моего флота» ---
def vf_key():
    enc = db.get_setting("vf_key_enc")
    return security.decrypt(enc) if enc else None


def vf_used():
    u = db.get_setting("vf_used") or {}
    month = time.strftime("%Y-%m", time.gmtime())
    return u if u.get("month") == month else {"month": month, "credits": 0}


def _vf_parse_ts(s):
    try:
        return calendar.timegm(time.strptime(str(s).replace(" UTC", ""), "%Y-%m-%d %H:%M:%S"))
    except (TypeError, ValueError):
        return None


def vf_poll_once():
    """Запрашивает позиции судов из «Моих флотов», у которых нет свежих данных из бесплатных источников."""
    import urllib.parse
    key = vf_key()
    if not key:
        return 0
    used = vf_used()
    left = int(db.get_setting("vf_month_limit", 3000)) - used["credits"]
    if left <= 0:
        db.set_setting("vf_status", {"ok": True, "error": "месячный лимит кредитов исчерпан", "at": time.time()})
        return 0
    now = time.time()
    fetched = {r["k"]: r["fetched"] for r in db.q("SELECT k,fetched FROM vf_fetch")}
    free = {r["mmsi"]: r["ts"] for r in db.q("SELECT mmsi,ts FROM ais")}
    due_m, due_i = [], []
    for r in db.q("SELECT mmsi, imo, MIN(interval_h) ih FROM fleet GROUP BY COALESCE(mmsi, -imo)"):
        win = r["ih"] * 3600
        k = f"m{r['mmsi']}" if r["mmsi"] else f"i{r['imo']}"
        if r["mmsi"] and free.get(r["mmsi"]) and now - free[r["mmsi"]] < win:
            continue                                  # бесплатный источник свежий — не тратим кредиты
        if fetched.get(k) and now - fetched[k] < win:
            continue
        (due_m if r["mmsi"] else due_i).append((k, r["mmsi"] or r["imo"]))
    spent = 0
    for field, due in (("mmsi", due_m), ("imo", due_i)):
        due = due[:max(0, left - spent)]
        for i in range(0, len(due), 50):
            part = due[i:i + 50]
            url = "https://api.vesselfinder.com/vessels?" + urllib.parse.urlencode(
                {"userkey": key, field: ",".join(str(x[1]) for x in part), "format": "json"})
            res = _http_json(url, timeout=60)
            if isinstance(res, dict) and res.get("error"):
                raise RuntimeError(res["error"])
            items = res if isinstance(res, list) else []
            c = db.conn()
            c.execute("BEGIN")
            for it in items:
                a = it.get("AIS", it) if isinstance(it, dict) else {}
                if a.get("LATITUDE") is None or not a.get("MMSI"):
                    continue
                ts = _vf_parse_ts(a.get("TIMESTAMP")) or now
                c.execute("INSERT INTO vf_pos(mmsi,imo,name,shiptype,lat,lon,sog,cog,draught,dest,eta,ts) "
                          "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(mmsi) DO UPDATE SET imo=excluded.imo, "
                          "name=excluded.name, shiptype=excluded.shiptype, lat=excluded.lat, lon=excluded.lon, "
                          "sog=excluded.sog, cog=excluded.cog, draught=excluded.draught, dest=excluded.dest, "
                          "eta=excluded.eta, ts=excluded.ts",
                          (a["MMSI"], a.get("IMO") or None, (a.get("NAME") or "").strip(), a.get("TYPE"),
                           a["LATITUDE"], a["LONGITUDE"], a.get("SPEED"), a.get("COURSE"), a.get("DRAUGHT") or None,
                           (a.get("DESTINATION") or "").strip()[:40], (a.get("ETA") or "")[:16] or a.get("ETA_AIS"), ts))
                c.execute("INSERT INTO vf_track VALUES(?,?,?,?,?)", (a["MMSI"], ts, a["LATITUDE"], a["LONGITUDE"], a.get("SPEED")))
                if field == "imo" and a.get("IMO"):
                    c.execute("UPDATE fleet SET mmsi=? WHERE imo=? AND mmsi IS NULL", (a["MMSI"], a["IMO"]))
                    c.execute("INSERT INTO vf_fetch(k,fetched) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET fetched=excluded.fetched",
                              (f"m{a['MMSI']}", now))
                spent += 1
            for k, _ in part:
                c.execute("INSERT INTO vf_fetch(k,fetched) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET fetched=excluded.fetched", (k, now))
            c.execute("DELETE FROM vf_track WHERE ts < ?", (now - 30 * 86400,))
            c.execute("COMMIT")
    used["credits"] += spent
    db.set_setting("vf_used", used)
    db.set_setting("vf_status", {"ok": True, "error": None, "at": now, "last_credits": spent})
    return spent


def _vf_loop():
    time.sleep(60)
    while True:
        try:
            vf_poll_once()
        except Exception as e:  # noqa: BLE001
            try:
                db.conn().execute("ROLLBACK")
            except Exception:
                pass
            db.set_setting("vf_status", {"ok": False, "error": str(e)[:200], "at": time.time()})
        time.sleep(600)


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


KB_SEED_DIRS = {"sea": os.path.join(os.path.dirname(__file__), "kb_seed"),
                "rail": os.path.join(os.path.dirname(__file__), "kb_seed_rail")}


# Документы, которые заменены новыми: их убираем из базы методик (и из векторного хранилища)
KB_RETIRED = {"rail": ("03 Провозная плата — как устроен расчёт по 10-01.md",),
              "sea": ("06 Сценарное планирование и золотое сечение логистики.md",)}


def retire_kb_once():
    from . import ai
    n = 0
    for dom, names in KB_RETIRED.items():
        for name in names:
            for k in db.q("SELECT * FROM kb_files WHERE domain=? AND filename=?", (dom, name)):
                try:
                    vs = db.get_setting(ai.vs_key(dom))
                    if vs and k["openai_file_id"]:
                        cl = ai.client()
                        cl.vector_stores.files.delete(file_id=k["openai_file_id"], vector_store_id=vs)
                        cl.files.delete(k["openai_file_id"])
                except Exception:  # noqa: BLE001
                    pass
                if k["local_path"]:
                    try:
                        os.remove(k["local_path"])
                    except OSError:
                        pass
                db.run("DELETE FROM kb_files WHERE id=?", (k["id"],))
                n += 1
    return n


def seed_kb_once():
    """Загружает документы базы методик каждого кабинета из репозитория, если их ещё нет (нужен ключ OpenAI)."""
    import io
    import secrets as _s
    if not db.get_setting("openai_key_enc"):
        return 0
    from . import ai
    retire_kb_once()
    n = 0
    for dom, seed_dir in KB_SEED_DIRS.items():
        if not os.path.isdir(seed_dir):
            continue
        have = {r["filename"] for r in db.q("SELECT filename FROM kb_files WHERE domain=?", (dom,))}
        todo = sorted(f for f in os.listdir(seed_dir) if f.endswith(".md") and f not in have)
        if not todo:
            continue
        cl = ai.client()
        vs = ai.vector_store(dom, create=True)
        kb_dir = os.path.join(db.DATA_DIR, "kb")
        os.makedirs(kb_dir, exist_ok=True)
        for name in todo:
            data = open(os.path.join(seed_dir, name), "rb").read()
            f = cl.files.create(file=(name, io.BytesIO(data)), purpose="assistants")
            cl.vector_stores.files.create(vector_store_id=vs, file_id=f.id)
            path = os.path.join(kb_dir, f"{_s.token_hex(6)}_{re.sub(r'[^\w.\- ]', '_', name)}")
            open(path, "wb").write(data)
            db.run("INSERT INTO kb_files(filename,openai_file_id,local_path,size,created_at,domain) VALUES(?,?,?,?,?,?)",
                   (name, f.id, path, len(data), time.time(), dom))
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
    ("seed_rail_stack_v1", "rail_port_stack.html", "Стык «вагон — склад — судно»",
     "Имитация по суткам: подход вагонов с неравномерностью, выгрузка на склад, накопление партии и погрузка судов у одного причала. "
     "Показывает, где теряется время — в очереди вагонов или у судна: вагоно-сутки ожидания, простой судов, заполнение склада. "
     "Ключевые слова: перевалка ж/д–море, накопление, склад, очередь вагонов, простой, порт, терминал.",
     ("Стык «вагон — склад — судно»",), "rail"),
]

# Стартовые заметки «Опыта сообщества» (от имени администратора, по открытым источникам)
POST_SEED = [
    ("post_rail_tariff2026_v1", "rail", "Тарифы 2026: Прейскурант 10-01 заменило Тарифное руководство № 1",
     """Подготовлено редакцией Лоцмана по открытым источникам, данные на 05.12.2026.

**Что произошло**

- С 1 января 2026 года тарифы на грузовые перевозки РЖД и услуги инфраструктуры определяет Тарифное руководство № 1 — приказ ФАС России от 06.11.2025 № 894/25. Прейскурант № 10-01 (постановление ФЭК от 2003 года) утратил силу.
- Тарифы проиндексированы на 10 % с декабря 2025 года.
- Приказом ФАС от 24.04.2026 № 306/26 с 1 июня 2026 года введён повышающий коэффициент 2,0 к ряду перевозок к пограничным переходам.

**Что это значит для расчётов**

1. В моделях и записках указывайте документ и дату редакции: «по Тарифному руководству № 1 в редакции на …».
2. Для перевозок до 2026 года (претензии, сверки) считайте по Прейскуранту 10-01 в редакции на дату перевозки.
3. Проверяйте специальные коэффициенты для своего направления: они меняются несколько раз в год.

**Источники**

- [Обзор приказа ФАС № 894/25 — ppt.ru](https://ppt.ru/obzory/vstupaet-v-silu/prikaz-fas-rossii-06-11-2025-894-25-ob-utverzhdenii-tarifov-na-perevozki-gruzov-rzhd)
- [Обзор приказа ФАС № 306/26 — ppt.ru](https://ppt.ru/obzory/vstupaet-v-silu/prikaz-fas-rossii-24-04-2026-306-26)
- [«Деловой Петербург», 05.01.2026](https://www.dp.ru/a/2026/01/05/fas-prinjala-dokument--regulirujushhij)
- [«Эксперт» об индексации и экономике перевозок угля](https://expert.ru/promishlennost/perevozka-uglya-dvizhetsya-k-rentabelnosti/)""",
     "тариф, Тарифное руководство № 1, 10-01, ФАС, индексация"),
    ("post_rail_east_v1", "rail", "Восточный полигон в цифрах: декабрь 2026",
     """Подготовлено редакцией Лоцмана по открытым источникам, данные на 05.12.2026. Полный разбор — в разделе «Сценарии», пример «Восточный полигон: хватит ли мощности под уголь».

| Показатель | Значение | Источник |
|---|---|---|
| Провозная способность БАМа и Транссиба | 180 млн т, достигнута в 2024 году | ТАСС / РИА «Новости» |
| Цель | 210 млн т к концу 2030, 270 млн т к концу 2032 | TKS.ru, 05.11.2026 |
| Стоимость третьего этапа по паспорту | 3,74 трлн руб. | «Коммерсантъ» |
| Инвестпрограмма РЖД 2026 | 713,6 млрд руб., на магистральную инфраструктуру — 62,2 млрд | «Российская газета», 29.01.2026 |
| Погрузка сети в 2025 году | 1,116 млрд т (−5,6 %) | AK&M, 12.01.2026 |
| Погрузка на восток в 2025 году | 294,7 млн т, исторический максимум | EastRussia со ссылкой на РЖД |
| Экспорт угля по сети, январь–июль 2026 | 110,6 млн т (+7,2 %) | TKS.ru, 10.08.2026 |

**Как читать:** сеть в целом теряет погрузку, а восток растёт. Крупные объекты третьего этапа — второй Кодарский тоннель к концу 2030 года, вторые Северомуйский и Кузнецовский тоннели и мост через Амур к концу 2032 года. До этого прирост вывоза на восток идёт в основном за счёт перераспределения мощности и ускорения оборота вагонов.

**Ссылки**

- [Савельев о 180 млн т и третьем этапе](https://finance.mail.ru/article/savelev-zayavil-o-stabilnom-razvitii-vostochnogo-poligona-67776363/)
- [Транссиб и БАМ: 270 млн т к концу 2032 года — TKS.ru](https://www.tks.ru/logistics/2026/11/05/0001/transsib-i-bam-smogut-perevozit-do-270-mln-tonn-gruzov-k-kontsu-2032-goda/)
- [Сроки тоннелей и моста — Минтранс](https://www.mintrans.gov.ru/press-center/news/11187)
- [Инвестпрограмма РЖД 2026 — РГ](https://rg.ru/2026/01/29/reg-dfo/pora-nabirat-hod.html)
- [Погрузка 2025 — AK&M](https://www.akm.ru/news/pogruzka_na_seti_rzhd_v_2025_godu_upala_na_5_6/)""",
     "Восточный полигон, БАМ, Транссиб, уголь, провозная способность"),
    ("post_rail_howto_v1", "rail", "Как работать в кабинете «Ж/д»: от вопроса до расчёта",
     """Короткая инструкция от редакции Лоцмана.

1. **Ассистент.** Опишите задачу словами: «сколько полувагонов нужно под план», «как посчитать пени». Лоцман уточнит данные, посчитает кодом на сервере и при необходимости соберёт программу в «Проекты».
2. **Проекты.** Базовые инструменты: «ВагоноМетр — потребность в парке» и «Пени за просрочку доставки». В библиотеке сообщества — «Стык «вагон — склад — судно»»: имитация накопления партии у порта. Любой инструмент можно скопировать и доработать словами.
3. **Регламенты.** Устав ЖДТ, 17-ФЗ, правила перевозок и претензий, Тарифное руководство № 1, СМГС, ЦИМ, RID — со ссылками на первоисточники. Шаблоны: претензия о пени, требование коммерческого акта, чек-лист по заявке на перевозку, запрос ставки перевалки. Юрист кабинета проверяет редакции по официальным источникам.
4. **Сценарии.** Доска расследования: улики с источниками, версии, индикаторы. Пример — «Восточный полигон: хватит ли мощности под уголь».
5. **Карта.** Пути OpenRailwayMap и узлы перевалки ж/д–море в России и мире; у каждого узла — ссылка на открытый источник.

**Правила платформы:** только открытые данные, без коммерческой тайны; цифры без источника Лоцман не придумывает и попросит данные.""",
     "инструкция, ВагоноМетр, пени, регламенты, сценарии"),
]


def seed_posts_once(admin_id):
    for flag, dom, title, body, tags in POST_SEED:
        if db.get_setting(flag):
            continue
        db.run("INSERT INTO posts(user_id,title,body,tags,created_at,domain) VALUES(?,?,?,?,?,?)",
               (admin_id, title, body, tags, db.now(), dom))
        db.set_setting(flag, True)


# Убраны из системы по решению владельца (декабрь 2026): их стартовые публикации удаляются.
COMMUNITY_RETIRED = ("Ледокольный диспетчер", "ФлотоМетр", "Флотометр")


def retire_community_once(admin_id):
    if db.get_setting("retire_community_v1"):
        return
    marks = ",".join("?" * len(COMMUNITY_RETIRED))
    for p in db.q(f"SELECT id FROM programs WHERE user_id=? AND shared=1 AND title IN ({marks})", (admin_id, *COMMUNITY_RETIRED)):
        db.run("DELETE FROM program_versions WHERE program_id=?", (p["id"],))
        db.run("DELETE FROM programs WHERE id=?", (p["id"],))
    db.set_setting("retire_community_v1", True)


def seed_community_once():
    """Публикует в библиотеке сообщества стартовые проекты от имени администратора (один раз на версию)."""
    admin = db.one("SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1")
    if not admin:
        return False
    retire_community_once(admin["id"])
    for flag, fname, title, desc, old_titles, *rest in COMMUNITY_SEED:
        dom = rest[0] if rest else "sea"
        if db.get_setting(flag):
            continue
        with open(os.path.join(SEED_DIR, fname), encoding="utf-8") as f:
            page = f.read()
        now = db.now()
        marks = ",".join("?" * len(old_titles))
        prev = db.one(f"SELECT id FROM programs WHERE user_id=? AND domain=? AND title IN ({marks}) ORDER BY id LIMIT 1",
                      (admin["id"], dom, *old_titles))
        if prev:
            db.run("UPDATE programs SET title=?, description=?, html=?, shared=1, updated_at=? WHERE id=?",
                   (title, desc, page, now, prev["id"]))
        else:
            db.run("INSERT INTO programs(user_id,title,description,html,shared,created_at,updated_at,domain) "
                   "VALUES(?,?,?,?,1,?,?,?)", (admin["id"], title, desc, page, now, now, dom))
        db.set_setting(flag, True)
    seed_posts_once(admin["id"])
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
    from . import ajournal
    if os.environ.get("APP_MODE") == "journal":      # сервер редакции: только журнал, без новостей, AIS и базы знаний Лоцмана
        ajournal.start_thread()
        return True
    threading.Thread(target=_news_loop, daemon=True, name="news").start()
    threading.Thread(target=_ais_loop, daemon=True, name="ais").start()
    threading.Thread(target=_digitraffic_loop, daemon=True, name="ais-digitraffic").start()
    # Kystverket (TCP 5631) с сервера недоступен по таймауту; Норвегия идёт через BarentsWatch
    threading.Thread(target=_flush_loop, daemon=True, name="ais-flush").start()
    threading.Thread(target=_barentswatch_loop, daemon=True, name="ais-barentswatch").start()
    threading.Thread(target=_vf_loop, daemon=True, name="vf").start()
    threading.Thread(target=_seed_loop, daemon=True, name="seed").start()
    threading.Thread(target=_kb_loop, daemon=True, name="kb").start()
    ajournal.start_thread()
    return True
