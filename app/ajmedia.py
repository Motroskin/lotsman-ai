"""Иллюстрации выпусков «А ты знал?»: фотографии и карты со свободными лицензиями из Wikimedia Commons.

Только то, что можно законно опубликовать: CC0, общественное достояние, CC BY и CC BY-SA (без NC и ND).
Изображения с пометкой о правах на изображение личности пропускаются — редакция иллюстрирует объекты
(порты, суда, заводы, карты), а не людей. Каждая картинка хранится с автором, лицензией и ссылкой на страницу файла;
в выпуске подпись обязательна. Файл скачивается на сервер и уменьшается — выпуск не тянет внешние ресурсы.
"""
import hashlib
import io
import json
import re
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from . import db

API = "https://commons.wikimedia.org/w/api.php"
UA = "LotsmanAI/1.0 (https://lotsmanai.com; journal illustrations)"
OK_LICENSE = re.compile(r"^(cc0|public domain|pd|cc[- ]by(-sa)?[- ]?[\d.]*|cc[- ]by(-sa)? [\d.]+.*)$", re.I)

SCHEMA = """
CREATE TABLE IF NOT EXISTS aj_media (
  id INTEGER PRIMARY KEY, case_id INTEGER, issue_id INTEGER, query TEXT, section TEXT, title TEXT, caption TEXT, author TEXT,
  license TEXT, license_url TEXT, page_url TEXT, file TEXT NOT NULL, width INTEGER, height INTEGER, created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS aj_media_i ON aj_media(issue_id);
"""


def init():
    db.conn().executescript(SCHEMA)


def _get(url, timeout=20, limit=6_000_000):
    with urlopen(Request(url, headers={"User-Agent": UA}), timeout=timeout) as r:  # noqa: S310 — только https Commons
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("слишком большой файл")
    return data


def _plain(html_text):
    t = re.sub(r"<[^>]+>", " ", html_text or "")
    return re.sub(r"\s+", " ", t).strip()


def search(query, n=8, fetch=None):
    """Кандидаты из Commons со свободной лицензией. fetch подменяется в тестах."""
    fetch = fetch or _get
    params = {"action": "query", "format": "json", "generator": "search", "gsrnamespace": "6", "gsrsearch": f"{query} filetype:bitmap",
              "gsrlimit": str(n), "prop": "imageinfo", "iiprop": "url|extmetadata|size|mime", "iiurlwidth": "1600"}
    data = json.loads(fetch(API + "?" + urlencode(params)))
    out = []
    for p in sorted((data.get("query") or {}).get("pages", {}).values(), key=lambda x: x.get("index", 99)):
        ii = (p.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata") or {}
        val = lambda k: (meta.get(k) or {}).get("value", "")  # noqa: E731
        lic = _plain(val("LicenseShortName"))
        if not OK_LICENSE.match(lic) or re.search(r"\b(nc|nd)\b", lic, re.I):
            continue
        if re.search(r"personality|personnalit|persönlichkeit", val("Restrictions"), re.I):
            continue
        if ii.get("mime") not in ("image/jpeg", "image/png") or (ii.get("width") or 0) < 900:
            continue
        thumb = ii.get("thumburl") or ii.get("url")
        if not thumb or not thumb.startswith("https://upload.wikimedia.org/"):
            continue
        out.append({"title": re.sub(r"^File:|\.(jpe?g|png)$", "", p.get("title", ""), flags=re.I).replace("_", " "),
                    "thumb": thumb, "page_url": ii.get("descriptionurl") or "", "license": lic, "license_url": _plain(val("LicenseUrl")),
                    "author": _plain(val("Artist"))[:160] or "автор не указан", "description": _plain(val("ImageDescription"))[:400]})
    return out


def save(case_id, issue_id, cand, section, caption, query, fetch=None):
    """Скачивает уменьшенную копию, хранит с атрибуцией. Возвращает id или None."""
    fetch = fetch or _get
    from PIL import Image
    raw = fetch(cand["thumb"])
    im = Image.open(io.BytesIO(raw))
    im = im.convert("RGB")
    if im.width > 1400:
        im = im.resize((1400, round(im.height * 1400 / im.width)))
    if im.width < 600 or im.height < 300:
        return None
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=82, optimize=True, progressive=True)
    name = "ajimg_" + hashlib.sha1(cand["thumb"].encode()).hexdigest()[:16] + ".jpg"
    d = Path(db.DATA_DIR) / "files"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(buf.getvalue())
    return db.run("INSERT INTO aj_media(case_id,issue_id,query,section,title,caption,author,license,license_url,page_url,file,width,height,created_at) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (case_id, issue_id, query[:200], section[:200], cand["title"][:200], caption[:500], cand["author"], cand["license"][:60],
                   cand["license_url"][:300], cand["page_url"][:400], name, im.width, im.height, time.time()))


def issue_media(issue_id):
    return db.q("SELECT * FROM aj_media WHERE issue_id=? ORDER BY id", (issue_id,))


def path(m):
    p = Path(db.DATA_DIR) / "files" / m["file"]
    return p if re.fullmatch(r"ajimg_[0-9a-f]{16}\.jpg", m["file"]) and p.exists() else None
