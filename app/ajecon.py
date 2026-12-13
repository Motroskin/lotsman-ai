"""Экономист «А ты знал?»: котировки, финансовые показатели и рыночные странности.

Котировки берутся кодом с открытых источников, без ИИ: Московская биржа (ISS), Yahoo Finance (дневные цены),
Stooq — запасной источник для бумаг США. Резкие движения, всплески объёма, просадки и волатильность считаются
здесь же, на сервере. ИИ получает уже посчитанные числа и сами ряды — придумать котировку он не может.

Символ записывается как «источник:код»: moex:NVTK (акция на Мосбирже), moex-index:IMOEX (индекс),
yahoo:NVDA, yahoo:BZ=F (фьючерс на Brent), stooq:NVDA (бумага США).
"""
import csv
import hashlib
import io
import json
import math
import re
import ssl
import statistics
import threading
import time
from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote
from urllib.request import Request, urlopen

from . import db

UA = "Mozilla/5.0 (compatible; LotsmanAI/1.0; +https://lotsmanai.com)"
DAYS = 420                      # примерно год и два месяца торговых дней с запасом на окна
MAX_SYMBOLS = 6
SYM = re.compile(r"^(moex|moex-index|yahoo|stooq):([A-Za-z0-9.=^\-]{1,20})$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS aj_quotes (
  id INTEGER PRIMARY KEY, case_id INTEGER, symbol TEXT NOT NULL, name TEXT, why TEXT, source TEXT, series TEXT NOT NULL,
  stats TEXT NOT NULL, fetched_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS aj_quotes_c ON aj_quotes(case_id);
"""


def init():
    db.conn().executescript(SCHEMA)


# Мосбиржа (iss.moex.com) работает на сертификате Национального УЦ Минцифры. Его корню доверяем ТОЛЬКО в запросах
# к ISS и только после сверки отпечатка; системное хранилище сервера не меняется.
RU_ROOT_SHA256 = "d26d2d0231b7c39f92cc738512ba54103519e4405d68b5bd703e9788ca8ecf31"   # Russian Trusted Root CA, до 27.02.2032
RU_ROOT_URLS = ("https://gu-st.ru/content/lending/russian_trusted_root_ca_pem.crt",
                "http://gu-st.ru/content/lending/russian_trusted_root_ca_pem.crt")   # файл проверяется по отпечатку, канал не важен
_ctx = {"moex": None}
_ctx_lock = threading.Lock()


def _root_pem(data):
    """PEM корня Минцифры, если отпечаток совпал; иначе ValueError."""
    text = data.decode("ascii", "ignore") if isinstance(data, bytes) else data
    if "BEGIN CERTIFICATE" in text:
        der = ssl.PEM_cert_to_DER_cert(text[text.index("-----BEGIN CERTIFICATE-----"):text.index("-----END CERTIFICATE-----") + 25])
    else:
        der = data
    if hashlib.sha256(der).hexdigest() != RU_ROOT_SHA256:
        raise ValueError("отпечаток сертификата Минцифры не совпал — не доверяем")
    return ssl.DER_cert_to_PEM_cert(der)


def moex_context(download=None):
    """SSL-контекст для ISS: стандартные корни + проверенный корень Минцифры. Файл кэшируется в данных сервера."""
    with _ctx_lock:
        if _ctx["moex"]:
            return _ctx["moex"]
        path = Path(db.DATA_DIR) / "certs" / "russian_trusted_root_ca.pem"
        pem = None
        if path.exists():
            try:
                pem = _root_pem(path.read_bytes())
            except ValueError:
                pem = None
        if not pem:
            last = None
            for url in RU_ROOT_URLS:
                try:
                    raw = (download or (lambda u: _get(u, limit=200_000)))(url)
                    pem = _root_pem(raw)
                    break
                except Exception as e:  # noqa: BLE001 — пробуем следующий адрес
                    last = e
            if not pem:
                raise ValueError(f"Не удалось получить проверенный сертификат Минцифры: {last}")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(pem)
        ctx = ssl.create_default_context()
        ctx.load_verify_locations(cadata=pem)
        _ctx["moex"] = ctx
        return ctx


def _get(url, timeout=20, limit=4_000_000, context=None):
    with urlopen(Request(url, headers={"User-Agent": UA, "Accept": "*/*"}), timeout=timeout, context=context) as r:  # noqa: S310 — только https бирж
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("слишком большой ответ")
    return data


def parse_symbol(s):
    m = SYM.match((s or "").strip())
    if not m:
        raise ValueError(f"Неверный символ «{s}»: нужен вид moex:NVTK, moex-index:IMOEX, yahoo:NVDA или stooq:NVDA")
    return m.group(1), m.group(2).upper() if m.group(1) != "yahoo" else m.group(2)


# ---------- источники ----------

def _moex(code, index=False, fetch=None, days=DAYS):
    fetch = fetch or (lambda u: _get(u, context=moex_context()))
    market, board = ("index", "SNDX") if index else ("shares", "TQBR")
    start_d = (date.today() - timedelta(days=int(days * 1.5))).isoformat()
    rows, start = {}, 0
    for _ in range(12):                      # по 100 строк за запрос
        url = (f"https://iss.moex.com/iss/history/engines/stock/markets/{market}/securities/{quote(code)}.json"
               f"?from={start_d}&iss.meta=off&history.columns=TRADEDATE,BOARDID,CLOSE,VOLUME,VALUE&start={start}")
        d = json.loads(fetch(url))
        data = (d.get("history") or {}).get("data") or []
        for td, b, close, vol, val in data:
            if close is None:
                continue
            amount = val if index else vol
            item = (float(close), float(amount) if amount is not None else None)
            if b == board or td not in rows:     # основной режим торгов важнее остальных
                rows[td] = item
        if len(data) < 100:
            break
        start += len(data)
    return [[d, c, v] for d, (c, v) in sorted(rows.items())]


def _yahoo(code, fetch=None, days=DAYS):
    fetch = fetch or _get
    rng = "2y" if days > 370 else "1y"
    d = json.loads(fetch(f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(code)}?range={rng}&interval=1d"))
    res = ((d.get("chart") or {}).get("result") or [None])[0]
    if not res:
        raise ValueError(((d.get("chart") or {}).get("error") or {}).get("description") or "нет данных")
    q = (res.get("indicators") or {}).get("quote") or [{}]
    out = []
    for ts, c, v in zip(res.get("timestamp") or [], q[0].get("close") or [], q[0].get("volume") or []):
        if c is not None:
            out.append([datetime.fromtimestamp(ts, timezone.utc).date().isoformat(), float(c), float(v) if v is not None else None])
    return out


def _stooq(code, fetch=None):
    fetch = fetch or _get
    sym = code.lower() if "." in code else code.lower() + ".us"
    text = fetch(f"https://stooq.com/q/d/l/?s={quote(sym)}&i=d").decode("utf-8", "replace")
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        try:
            out.append([r["Date"], float(r["Close"]), float(r["Volume"]) if r.get("Volume") else None])
        except (KeyError, ValueError, TypeError):
            continue
    return out


def fetch_series(symbol, fetch=None, days=DAYS):
    """[[дата, закрытие, объём], …] за последние ~days торговых дней. Для Yahoo — запасной Stooq."""
    src, code = parse_symbol(symbol)
    if src == "moex":
        s = _moex(code, fetch=fetch, days=days)
    elif src == "moex-index":
        s = _moex(code, index=True, fetch=fetch, days=days)
    elif src == "stooq":
        s = _stooq(code, fetch=fetch)
    else:
        try:
            s = _yahoo(code, fetch=fetch, days=days)
        except Exception:  # noqa: BLE001 — Yahoo закрыт или сменил формат: бумаги США берём со Stooq
            if not re.fullmatch(r"[A-Za-z.\-]{1,8}", code):
                raise
            s, src = _stooq(code, fetch=fetch), "stooq"
    s = [x for x in s if x[1] and x[1] > 0][-days:]
    if len(s) < 20:
        raise ValueError(f"По «{symbol}» слишком мало торговых дней ({len(s)})")
    return s


# ---------- расчёт: без ИИ ----------

def stats(series, z_min=3.0, move_min=0.05, vol_x=3.0, window=60, top=8):
    """Доходности, волатильность, просадка и странности ряда. Всё считается здесь, на сервере."""
    d = [x[0] for x in series]
    c = [x[1] for x in series]
    v = [x[2] for x in series]
    r = [math.log(c[i] / c[i - 1]) for i in range(1, len(c))]

    def chg(n):
        return round(c[-1] / c[-1 - n] - 1, 4) if len(c) > n else None

    events = []
    for i in range(1, len(c)):
        past = r[max(0, i - 1 - window):i - 1]
        sd = statistics.pstdev(past) if len(past) >= 20 else None
        ret = r[i - 1]
        z = ret / sd if sd else None
        vols = [x for x in v[max(0, i - window):i] if x]
        vx = (v[i] / statistics.median(vols)) if v[i] and len(vols) >= 20 and statistics.median(vols) > 0 else None
        move = math.exp(ret) - 1
        hit_move = abs(move) >= move_min and (z is None or abs(z) >= z_min * 0.75)
        hit_z = z is not None and abs(z) >= z_min
        hit_vol = vx is not None and vx >= vol_x
        if hit_move or hit_z or hit_vol:
            kind = "рост" if move > 0 else "падение"
            if hit_vol and not (hit_move or hit_z):
                kind = "всплеск объёма"
            events.append({"date": d[i], "kind": kind, "move": round(move, 4), "z": round(z, 1) if z is not None else None,
                           "vol_x": round(vx, 1) if vx else None, "close": c[i], "prev": c[i - 1]})
    events.sort(key=lambda e: -(abs(e["z"] or 0) + abs(e["move"]) * 20 + (e["vol_x"] or 0) / 2))
    peak, dd, dd_from, dd_to, pk_d = c[0], 0.0, d[0], d[0], d[0]
    for di, ci in zip(d, c):
        if ci > peak:
            peak, pk_d = ci, di
        if ci / peak - 1 < dd:
            dd, dd_from, dd_to = ci / peak - 1, pk_d, di
    vol_y = statistics.pstdev(r[-250:]) * math.sqrt(252) if len(r) >= 30 else None
    return {"first": d[0], "last": d[-1], "close": c[-1], "n": len(c), "chg_1m": chg(21), "chg_3m": chg(63), "chg_1y": chg(250),
            "vol_year": round(vol_y, 3) if vol_y else None, "max_drawdown": round(dd, 4), "dd_from": dd_from, "dd_to": dd_to,
            "high": max(c), "low": min(c), "events": events[:top]}


def pct(x):
    return "—" if x is None else f"{x * 100:+.1f}%".replace(".", ",")


def load(case_id, symbols, fetch=None):
    """Скачать ряды и посчитать статистику. symbols — [{"symbol", "name", "why"}]. Возвращает (записанные, ошибки)."""
    ok, bad = [], []
    for s in symbols[:MAX_SYMBOLS]:
        sym = str(s.get("symbol") or "").strip()
        try:
            ser = fetch_series(sym, fetch=fetch)
            st = stats(ser)
        except Exception as e:  # noqa: BLE001 — нет такой бумаги или источник недоступен: пишем и идём дальше
            bad.append({"symbol": sym, "error": str(e)[:200]})
            continue
        qid = db.run("INSERT INTO aj_quotes(case_id,symbol,name,why,source,series,stats,fetched_at) VALUES(?,?,?,?,?,?,?,?)",
                     (case_id, sym, str(s.get("name") or sym)[:120], str(s.get("why") or "")[:300], sym.split(":")[0],
                      json.dumps(ser), json.dumps(st, ensure_ascii=False), time.time()))
        ok.append({"id": qid, "symbol": sym, "name": s.get("name") or sym, "stats": st})
    return ok, bad


def rows(case_id):
    out = []
    for q in db.q("SELECT * FROM aj_quotes WHERE case_id=? ORDER BY id", (case_id,)):
        q["stats"] = json.loads(q["stats"])
        out.append(q)
    return out


def event_ref(qid, k):
    return f"A{qid}.{k + 1}"


def text(case_id, limit=6000):
    """Рынок для заданий агентам: показатели и странности с метками [A…] — их можно цитировать."""
    out = []
    for q in rows(case_id):
        s = q["stats"]
        out.append(f"[Q{q['id']}] {q['name']} ({q['symbol']}): {s['first']}–{s['last']}, закрытие {s['close']:g}; за месяц {pct(s['chg_1m'])}, "
                   f"за 3 месяца {pct(s['chg_3m'])}, за год {pct(s['chg_1y'])}; годовая волатильность {pct(s['vol_year']).lstrip('+')}; "
                   f"макс. просадка {pct(s['max_drawdown'])} ({s['dd_from']} → {s['dd_to']}).")
        for k, e in enumerate(s["events"]):
            out.append(f"  [{event_ref(q['id'], k)}] {e['date']}: {e['kind']} {pct(e['move'])}"
                       + (f", {e['z']:+g}σ" if e["z"] is not None else "") + (f", объём ×{e['vol_x']:g}" if e["vol_x"] else ""))
    return "\n".join(out)[:limit] or "(котировок нет)"


def model_data(case_id, tail=260):
    """Ряды для кода модели: только закрытия и объёмы, последние tail дней — вычислитель работает без сети."""
    return {q["symbol"]: {"name": q["name"], "series": json.loads(q["series"])[-tail:]} for q in
            db.q("SELECT symbol,name,series FROM aj_quotes WHERE case_id=? ORDER BY id", (case_id,))}


def top_events(case_id, n=3):
    ev = []
    for q in rows(case_id):
        for k, e in enumerate(q["stats"]["events"]):
            ev.append({**e, "ref": event_ref(q["id"], k), "name": q["name"], "symbol": q["symbol"]})
    ev.sort(key=lambda e: -(abs(e["z"] or 0) + abs(e["move"]) * 20))
    return ev[:n]


STRENGTH = ("слабо", "заметно", "сильно")


def publishable(b, det_models, econ_models):
    """«Кто мог заработать» идёт в текст, только если на это сильно указывают и модель Детектива, и модель Экономиста,
    и есть улика или рыночная странность. Иначе версия остаётся во внутреннем журнале дела — сплетен не распускаем."""
    by = {str(x).strip().upper() for x in (b.get("by") or [])}
    has = lambda ids: any(f"M{i}" in by for i in ids)  # noqa: E731
    return (str(b.get("strength") or "").lower() == "сильно" and has(det_models) and has(econ_models)
            and any(x.startswith(("E", "A")) for x in by))
