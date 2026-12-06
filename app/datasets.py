"""Хранилище данных пользователя.

Файлы (CSV, XLSX, JSON) разбираются на сервере в таблицы и хранятся только здесь.
Ни этот модуль, ни его маршруты не передают содержимое во внешние сервисы и в ИИ:
таблицы читают сам пользователь, его проекты (через мост SDK в браузере) и
изолированный вычислитель без сети.
"""
import csv
import io
import json
import math
import os
import re
import secrets
import threading
from collections import Counter, OrderedDict
from datetime import date, datetime

from . import db

DIR = os.path.join(db.DATA_DIR, "datasets")
MAX_FILE = 30 * 1024 * 1024
MAX_ROWS = 300_000
MAX_COLS = 300
EXT = {".csv": "csv", ".tsv": "csv", ".txt": "csv", ".xlsx": "xlsx", ".xlsm": "xlsx", ".json": "json"}

_NUM_RE = re.compile(r"^[+-]?(\d{1,3}([   ]\d{3})+|\d+)([.,]\d+)?([eE][+-]?\d+)?%?$")
_DATE_FMTS = ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M",
              "%d.%m.%Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%d/%m/%Y", "%Y/%m/%d")


class DataError(ValueError):
    pass


def _to_num(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return None if isinstance(v, float) and (math.isnan(v) or math.isinf(v)) else v
    s = str(v).strip()
    if not s or not _NUM_RE.match(s):
        return None
    pct = s.endswith("%")
    s = s.rstrip("%").replace(" ", "").replace(" ", "").replace(" ", "").replace(",", ".")
    try:
        x = float(s)
    except ValueError:
        return None
    if pct:
        x /= 100
    return int(x) if x.is_integer() and abs(x) < 2 ** 53 and "." not in s and "e" not in s.lower() else x


def _to_date(v):
    if isinstance(v, datetime):
        return v.isoformat(sep=" ", timespec="minutes") if (v.hour or v.minute) else v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).strip()
    if not s or len(s) > 25:
        return None
    for f in _DATE_FMTS:
        try:
            d = datetime.strptime(s, f)
            return d.isoformat(sep=" ", timespec="minutes") if (d.hour or d.minute) else d.date().isoformat()
        except ValueError:
            continue
    return None


def _clean_header(cols):
    out, seen = [], Counter()
    for i, c in enumerate(cols):
        name = str(c).strip() if c not in (None, "") else f"Столбец {i + 1}"
        name = name[:80]
        seen[name] += 1
        out.append(name if seen[name] == 1 else f"{name} ({seen[name]})")
    return out


def _typed(header, raw_rows):
    """Определяет тип столбцов (число, дата, текст) и приводит значения."""
    n = len(header)
    rows = [(list(r) + [None] * n)[:n] for r in raw_rows]
    cols = []
    for j, name in enumerate(header):
        vals = [r[j] for r in rows if r[j] not in (None, "")]
        kind = "text"
        if vals:
            sample = vals if len(vals) <= 5000 else vals[:: max(1, len(vals) // 5000)]
            nums = sum(_to_num(v) is not None for v in sample)
            if nums >= 0.9 * len(sample):
                kind = "number"
            else:
                dates = sum(_to_date(v) is not None for v in sample)
                if dates >= 0.9 * len(sample):
                    kind = "date"
        for r in rows:
            v = r[j]
            if v in (None, ""):
                r[j] = None
            elif kind == "number":
                r[j] = _to_num(v)
            elif kind == "date":
                r[j] = _to_date(v)
            else:
                r[j] = v.isoformat() if isinstance(v, (date, datetime)) else str(v)
        cols.append({"name": name, "type": kind})
    return cols, rows


def _decode(raw):
    for enc in ("utf-8-sig", "cp1251", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise DataError("Не удалось прочитать кодировку файла")


def parse(filename, raw):
    """Возвращает список таблиц [(имя, столбцы, строки)]."""
    ext = os.path.splitext(filename.lower())[1]
    kind = EXT.get(ext)
    if not kind:
        raise DataError("Поддерживаются CSV, TSV, TXT, XLSX и JSON")
    if len(raw) > MAX_FILE:
        raise DataError("Файл больше 30 МБ")
    base = os.path.splitext(os.path.basename(filename))[0][:80] or "Таблица"
    out = []
    if kind == "csv":
        text = _decode(raw)
        head = text[:20000]
        try:
            dialect = csv.Sniffer().sniff(head, delimiters=";,\t|")
            delim = dialect.delimiter
        except csv.Error:
            delim = max((";", ",", "\t", "|"), key=head.count)
        reader = csv.reader(io.StringIO(text), delimiter=delim)
        rows = [r for r in reader if any(str(c).strip() for c in r)]
        if not rows:
            raise DataError("Файл пустой")
        header, body = _clean_header(rows[0]), rows[1:MAX_ROWS + 1]
        out.append((base, header, body))
    elif kind == "xlsx":
        import openpyxl
        try:
            wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        except Exception as e:  # noqa: BLE001
            raise DataError("Не удалось открыть Excel-файл") from e
        for ws in wb.worksheets:
            rows = []
            for r in ws.iter_rows(values_only=True):
                if any(c not in (None, "") for c in r):
                    rows.append(list(r))
                if len(rows) > MAX_ROWS:
                    break
            if not rows:
                continue
            width = max(len(r) for r in rows[:200])
            while width and all(len(r) < width or r[width - 1] in (None, "") for r in rows[:200]):
                width -= 1
            rows = [r[:width] for r in rows]
            name = base if len(wb.worksheets) == 1 else f"{base} — {ws.title}"
            out.append((name, _clean_header(rows[0]), rows[1:]))
        wb.close()
        if not out:
            raise DataError("В книге нет данных")
    else:
        try:
            obj = json.loads(_decode(raw))
        except json.JSONDecodeError as e:
            raise DataError("JSON не читается: " + e.msg) from e
        if isinstance(obj, dict) and isinstance(obj.get("rows"), list) and isinstance(obj.get("columns"), list):
            header = _clean_header([c["name"] if isinstance(c, dict) else c for c in obj["columns"]])
            out.append((base, header, obj["rows"][:MAX_ROWS]))
        else:
            if isinstance(obj, dict):
                obj = next((v for v in obj.values() if isinstance(v, list)), [obj])
            if not isinstance(obj, list) or not obj or not all(isinstance(x, dict) for x in obj[:100]):
                raise DataError("Ожидается список объектов: [{\"столбец\": значение}, …]")
            keys = list(OrderedDict.fromkeys(k for x in obj[:5000] for k in x))
            header = _clean_header(keys)
            out.append((base, header, [[x.get(k) for k in keys] for x in obj[:MAX_ROWS]]))
    res = []
    for name, header, body in out:
        if len(header) > MAX_COLS:
            raise DataError(f"Больше {MAX_COLS} столбцов")
        cols, rows = _typed(header, body)
        res.append((name, cols, rows))
    return res, kind


def _path(uid, dom, ext):
    os.makedirs(DIR, exist_ok=True)
    tag = "r" if dom == "rail" else ""
    return os.path.join(DIR, f"u{uid}{tag}_{secrets.token_hex(8)}{ext}")


def save_upload(u, filename, raw):
    tables, kind = parse(filename, raw)
    ids = []
    for name, cols, rows in tables:
        p = _path(u["id"], u["_cab"], ".json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"columns": cols, "rows": rows}, f, ensure_ascii=False)
        t = db.now()
        ids.append(db.run(
            "INSERT INTO datasets(user_id,domain,name,filename,kind,rows,cols,columns,size,path,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (u["id"], u["_cab"], name, filename[:200], kind, len(rows), len(cols), json.dumps(cols, ensure_ascii=False),
             len(raw), p, t, t)))
    return ids


def save_table(u, name, cols, rows):
    """Новая таблица из готовых столбцов и строк (результат расчёта, правка, копия)."""
    cols2, rows2 = _typed([c["name"] if isinstance(c, dict) else str(c) for c in cols], rows[:MAX_ROWS])
    p = _path(u["id"], u["_cab"], ".json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"columns": cols2, "rows": rows2}, f, ensure_ascii=False)
    t = db.now()
    return db.run("INSERT INTO datasets(user_id,domain,name,filename,kind,rows,cols,columns,size,path,created_at,updated_at)"
                  " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                  (u["id"], u["_cab"], name[:120], None, "table", len(rows2), len(cols2),
                   json.dumps(cols2, ensure_ascii=False), os.path.getsize(p), p, t, t))


# ---------- чтение с кэшем ----------
_cache, _lock = OrderedDict(), threading.Lock()


def load(ds):
    key = (ds["path"], os.path.getmtime(ds["path"]))
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    with open(ds["path"], encoding="utf-8") as f:
        data = json.load(f)
    with _lock:
        _cache[key] = data
        while len(_cache) > 8:
            _cache.popitem(last=False)
    return data


def get(u, did):
    ds = db.one("SELECT * FROM datasets WHERE id=? AND user_id=? AND domain=?", (did, u["id"], u["_cab"]))
    if not ds or not os.path.exists(ds["path"]):
        return None
    return ds


def public(ds):
    return {k: ds[k] for k in ("id", "name", "filename", "kind", "rows", "cols", "size", "note", "created_at", "updated_at")} | {
        "columns": json.loads(ds["columns"] or "[]")}


def query(ds, offset=0, limit=100, q="", sort=None, desc=False, filters=None):
    data = load(ds)
    cols, rows = data["columns"], data["rows"]
    idx = list(range(len(rows)))
    if q:
        ql = q.lower()
        idx = [i for i in idx if any(v is not None and ql in str(v).lower() for v in rows[i])]
    for f in filters or []:
        try:
            j = int(f.get("col"))
        except (TypeError, ValueError):
            continue
        if not 0 <= j < len(cols):
            continue
        lo, hi, txt = f.get("min"), f.get("max"), (f.get("text") or "").lower()
        if cols[j]["type"] == "number":
            if lo not in (None, ""):
                idx = [i for i in idx if rows[i][j] is not None and rows[i][j] >= float(lo)]
            if hi not in (None, ""):
                idx = [i for i in idx if rows[i][j] is not None and rows[i][j] <= float(hi)]
        elif cols[j]["type"] == "date":
            if lo:
                idx = [i for i in idx if rows[i][j] and rows[i][j] >= str(lo)]
            if hi:
                idx = [i for i in idx if rows[i][j] and rows[i][j] <= str(hi) + "~"]
        if txt:
            idx = [i for i in idx if rows[i][j] is not None and txt in str(rows[i][j]).lower()]
    if sort is not None and 0 <= sort < len(cols):
        num = cols[sort]["type"] == "number"
        idx.sort(key=lambda i: (rows[i][sort] is None, rows[i][sort] if num else str(rows[i][sort] or "").lower()),
                 reverse=bool(desc))
        if desc:  # пустые значения — всегда в конце
            idx = [i for i in idx if rows[i][sort] is not None] + [i for i in idx if rows[i][sort] is None]
    total = len(idx)
    page = [rows[i] for i in idx[offset:offset + limit]]
    return {"columns": cols, "rows": page, "total": total, "offset": offset, "all": len(rows)}


def stats(ds):
    data = load(ds)
    cols, rows = data["columns"], data["rows"]
    out = []
    for j, c in enumerate(cols):
        vals = [r[j] for r in rows if r[j] is not None]
        s = {"name": c["name"], "type": c["type"], "filled": len(vals), "empty": len(rows) - len(vals)}
        if c["type"] == "number" and vals:
            vs = sorted(vals)
            n = len(vs)
            mean = sum(vs) / n
            s.update(min=vs[0], max=vs[-1], sum=sum(vs), mean=mean,
                     median=(vs[n // 2] if n % 2 else (vs[n // 2 - 1] + vs[n // 2]) / 2),
                     std=math.sqrt(sum((v - mean) ** 2 for v in vs) / (n - 1)) if n > 1 else 0)
            lo, hi = vs[0], vs[-1]
            bins = 16
            hist = [0] * bins
            for v in vs:
                k = int((v - lo) / (hi - lo) * bins) if hi > lo else 0
                hist[min(k, bins - 1)] += 1
            s["hist"] = hist
        elif c["type"] == "date" and vals:
            s.update(min=min(vals), max=max(vals))
        else:
            cnt = Counter(str(v) for v in vals)
            s.update(unique=len(cnt), top=cnt.most_common(6))
        out.append(s)
    return {"columns": out, "rows": len(rows)}


def to_csv(ds, delim=";"):
    data = load(ds)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=delim)
    w.writerow([c["name"] for c in data["columns"]])
    for r in data["rows"]:
        w.writerow(["" if v is None else (str(v).replace(".", ",") if isinstance(v, float) and delim == ";" else v) for v in r])
    return buf.getvalue()


def to_csv_plain(ds):
    """CSV для вычислителя: запятая-разделитель, точка в дробях."""
    data = load(ds)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([c["name"] for c in data["columns"]])
    for r in data["rows"]:
        w.writerow(["" if v is None else v for v in r])
    return buf.getvalue()


def to_xlsx(ds):
    import openpyxl
    data = load(ds)
    wb = openpyxl.Workbook(write_only=True)
    ws = wb.create_sheet((ds["name"] or "Данные")[:31].replace("/", "-").replace("\\", "-").replace("*", "").replace("?", "")
                         .replace(":", "").replace("[", "(").replace("]", ")") or "Данные")
    ws.append([c["name"] for c in data["columns"]])
    for r in data["rows"]:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def delete(ds):
    if os.path.exists(ds["path"]):
        try:
            os.remove(ds["path"])
        except OSError:
            pass
    db.run("DELETE FROM datasets WHERE id=?", (ds["id"],))


def safe_filename(name, ext):
    base = re.sub(r"[^\w\- .]+", "", name, flags=re.UNICODE).strip()[:60] or "data"
    return base + ext

