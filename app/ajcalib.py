"""Учёт попаданий и калибровка прогнозов «А ты знал?».

Когда срок прогноза прошёл, Журналист ищет, что произошло на самом деле, со ссылкой и цитатой; сервер сверяет
ответ с источником (как любую улику). Подтвердилось — прогноз отмечается «сбылся» или «не сбылся» с источником;
нет — ждёт следующей проверки (раз в неделю) или ручной отметки.

Из отмеченных прогнозов считается точность редакции:
- оценка Брайера для прогнозов-событий (0 — идеально, 0,25 — как подбрасывать монету);
- калибровка: из прогнозов с вероятностью 60–80% должно сбыться около 70% — показываем, сколько сбылось на деле;
- покрытие диапазонов: в диапазон P10–P90 должно попадать около 80% фактов.
Эти числа идут в задание Журналисту при новых прогнозах: если редакция была самоуверенна — пусть поправит.
"""
import datetime as dt
import json
import re
import time

from . import db

RECHECK = 7 * 86400
MONTHS = {"январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма": 5, "июн": 6, "июл": 7, "август": 8, "сентябр": 9, "октябр": 10, "ноябр": 11, "декабр": 12}
BINS = [(0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01)]


def init():
    for col in ("checked_at REAL", "actual TEXT", "resolved_by TEXT", "source_url TEXT"):
        try:
            db.conn().execute(f"ALTER TABLE aj_forecasts ADD COLUMN {col}")
        except Exception:  # noqa: BLE001
            pass


def _end_of_month(y, m):
    return (dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1))


def due_date(horizon):
    """Срок прогноза из текста: «до 31.12.2026», «II кв. 2027», «к лету 2027», «2027», «декабрь 2026». None — не понять."""
    h = (horizon or "").lower().replace("ё", "е")
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(20\d{2})", h)
    if m:
        try:
            return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    y = re.findall(r"20\d{2}", h)
    if not y:
        return None
    y = int(y[-1])
    q = re.search(r"\b(i{1,3}|iv|[1-4])\s*(?:-?й\s*)?(?:кв|квартал|q)|q([1-4])", h)
    if q:
        k = {"i": 1, "ii": 2, "iii": 3, "iv": 4}.get(q.group(1) or "", None) or int(q.group(1) if (q.group(1) or "").isdigit() else q.group(2))
        return _end_of_month(y, k * 3)
    if "половин" in h or "полугод" in h:
        return _end_of_month(y, 6 if re.search(r"\b(1|i|перв)", h) else 12)
    for w, mm in (("зим", 2), ("весн", 5), ("лет", 8), ("осен", 11)):
        if re.search(r"\b" + w, h):
            return _end_of_month(y + (w == "зим" and "конц" in h), mm)
    for w, mm in MONTHS.items():
        if re.search(r"\b" + w + r"\w*", h) and (w != "ма" or re.search(r"\bма[йяе]\b", h)):
            return _end_of_month(y, mm)
    return dt.date(y, 12, 31)


def due():
    """Открытые прогнозы с прошедшим сроком, которые давно не проверялись."""
    out = []
    for f in db.q("SELECT * FROM aj_forecasts WHERE status='open' AND (checked_at IS NULL OR checked_at < ?) ORDER BY id", (time.time() - RECHECK,)):
        d = due_date(f["horizon"])
        if d and d < dt.date.today():
            out.append(f)
    return out


TASK = """Срок прогноза редакции прошёл. Выясни, что произошло на самом деле.
Прогноз (сделан {made}): {q}
Ответ редакции: {a}{rng}{p}
Срок: {h}
Найди факт: что произошло или какое значение получилось, с источником и датой публикации. Ищи и подтверждение, и опровержение.
outcome: hit — прогноз сбылся (событие случилось; значение в диапазоне), miss — не сбылся, unclear — данных ещё нет или они спорны.
JSON: {{"outcome": "hit|miss|unclear", "actual": "что произошло, с числом, если есть", "value": число или null,
 "quote": "короткая цитата из источника", "source_url": "https://...", "source_name": "кто", "date": "дата публикации"}}"""


def check(f, llm, verify, clean):
    """Проверить один прогноз. llm — Журналист с поиском; verify(case_id, claim, url, quote) → вердикт сверки с источником; clean — нормализация ссылки."""
    made = dt.datetime.fromtimestamp(f["created_at"]).strftime("%d.%m.%Y")
    rng = f"; диапазон {f['low']:g}–{f['high']:g} {f['unit'] or ''}" if f["low"] is not None and f["high"] is not None else ""
    p = f"; вероятность {round(f['probability'] * 100)}%" if f["probability"] is not None else ""
    out, urls = llm(f["case_id"], "journalist", TASK.format(made=made, q=f["question"], a=f["answer"], rng=rng, p=p, h=f["horizon"]), web=True, effort="medium", max_out=6000)
    oc = str(out.get("outcome") or "unclear").strip().lower()
    url = str(out.get("source_url") or "").strip()
    actual = str(out.get("actual") or "")[:500]
    val = out.get("value")
    try:
        val = float(val) if val is not None else None
    except (TypeError, ValueError):
        val = None
    # диапазонный прогноз решает арифметика, а не слово агента
    if val is not None and f["low"] is not None and f["high"] is not None and oc in ("hit", "miss"):
        oc = "hit" if f["low"] <= val <= f["high"] else "miss"
    status, note = "open", ""
    found = bool(url) and clean(url) in urls               # ссылка — только из настоящего поиска
    if oc in ("hit", "miss") and found:
        v = verify(f["case_id"], actual, url, str(out.get("quote") or ""))
        if v in ("ok", "part"):
            status = oc
            note = f"Проверено редакцией: {actual}"
        else:
            note = f"Ответ «{oc}» не подтвердился источником ({v}): {actual}"
    else:
        note = f"Пока не ясно: {actual}" if actual else "Пока не ясно: свежих данных не нашлось"
    db.run("UPDATE aj_forecasts SET status=?, note=?, actual=?, source_url=?, checked_at=?, resolved_at=?, resolved_by=? WHERE id=?",
           (status, note[:600], actual, url[:400], time.time(), time.time() if status != "open" else None, "редакция" if status != "open" else None, f["id"]))
    return status, note


def stats():
    """Точность редакции по отмеченным прогнозам."""
    rows = db.q("SELECT probability, status, low, high, grade FROM aj_forecasts WHERE status IN ('hit','miss')")
    ev = [r for r in rows if r["probability"] is not None]
    brier = round(sum((r["probability"] - (r["status"] == "hit")) ** 2 for r in ev) / len(ev), 3) if ev else None
    bins = []
    for lo, hi in BINS:
        b = [r for r in ev if lo <= r["probability"] < hi]
        if b:
            bins.append({"from": lo, "to": min(hi, 1.0), "n": len(b), "said": round(sum(r["probability"] for r in b) / len(b), 2),
                         "came": round(sum(r["status"] == "hit" for r in b) / len(b), 2)})
    rg = [r for r in rows if r["low"] is not None and r["high"] is not None and r["probability"] is None]
    by_grade = {}
    for r in rows:
        g = by_grade.setdefault(r["grade"] or "forecast", {"n": 0, "hit": 0})
        g["n"] += 1
        g["hit"] += r["status"] == "hit"
    return {"resolved": len(rows), "hit": sum(r["status"] == "hit" for r in rows), "brier": brier, "bins": bins,
            "ranges": {"n": len(rg), "in": sum(r["status"] == "hit" for r in rg)}, "by_grade": by_grade}


def text():
    """Для задания Журналисту: насколько редакция откалибрована."""
    st = stats()
    if st["resolved"] < 5:
        return ""
    parts = [f"Отмечено прогнозов: {st['resolved']}, сбылось {st['hit']}."]
    if st["brier"] is not None:
        parts.append(f"Оценка Брайера {st['brier']} (0 — идеально, 0,25 — монетка).")
    for b in st["bins"]:
        if b["n"] >= 3 and abs(b["said"] - b["came"]) >= 0.15:
            parts.append(f"Когда редакция говорила ~{round(b['said'] * 100)}%, сбывалось {round(b['came'] * 100)}% ({b['n']} прогнозов) — "
                         + ("была самоуверенна, снижай такие вероятности." if b["came"] < b["said"] else "была слишком осторожна."))
    if st["ranges"]["n"] >= 3:
        cov = st["ranges"]["in"] / st["ranges"]["n"]
        parts.append(f"В диапазоны P10–P90 попало {round(cov * 100)}% фактов (должно ~80%)" + (" — диапазоны слишком узкие, расширяй." if cov < 0.65 else "."))
    vg = st["by_grade"].get("version")
    if vg and vg["n"] >= 3:
        parts.append(f"Прогнозы-версии (без опоры на улики и модели) сбывались в {round(vg['hit'] / vg['n'] * 100)}% случаев.")
    return "ТОЧНОСТЬ РЕДАКЦИИ ПО ПРОШЛЫМ ПРОГНОЗАМ: " + " ".join(parts)
