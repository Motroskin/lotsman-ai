"""Надёжность утверждений «А ты знал?»: каждое утверждение сверяется с первоисточником.

Ссылка из поиска ещё не доказательство. Сервер сам скачивает страницу источника и проверяет кодом:
открывается ли она, назван ли на ней участник, о котором утверждение, есть ли там числа и цитата.
Затем Ева коротко отвечает, следует ли утверждение из найденных на странице абзацев и говорит ли страница
именно об этом участнике, а не о соседнем проекте той же группы. Из этого складывается оценка надёжности 0–1.

Ниже порога утверждение не подаётся как факт: в материалах дела оно уходит в раздел «не подтвердилось»,
а в выпуске пометка [факт] меняется на [версия].

Страницы скачиваются только по http(s) на публичные адреса (без внутренних сетей), с ограничением размера
и времени, и кэшируются на неделю. Ничего, кроме адреса открытой страницы, наружу не уходит.
"""
import html
import io
import ipaddress
import json
import re
import socket
import time
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import db

UA = "Mozilla/5.0 (compatible; LotsmanAI/1.0; +https://lotsmanai.com) fact-check"
CACHE_S = 7 * 86400
MAX_BYTES = 6_000_000
PASS, WEAK = 0.75, 0.45          # ≥ PASS — подтверждено; ≥ WEAK — частично; ниже — не идёт в текст как факт
VERDICTS = {"ok": "подтверждено", "part": "частично", "fail": "не подтверждено", "other": "о другом участнике",
            "contra": "опровергнуто", "closed": "нет доступа к источнику", "nosrc": "без источника"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS aj_pages (
  url TEXT PRIMARY KEY, ok INTEGER NOT NULL DEFAULT 0, status INTEGER, title TEXT, text TEXT, err TEXT, fetched_at REAL NOT NULL
);
"""
EV_COLS = ("trust REAL", "trust_verdict TEXT", "trust_note TEXT", "trust_quote TEXT", "trust_at REAL")


def init():
    db.conn().executescript(SCHEMA)
    for col in EV_COLS:
        try:
            db.conn().execute(f"ALTER TABLE aj_evidence ADD COLUMN {col}")
        except Exception:  # noqa: BLE001 — столбец уже есть
            pass
    for col in ("trust REAL", "trust_report TEXT"):
        try:
            db.conn().execute(f"ALTER TABLE aj_issues ADD COLUMN {col}")
        except Exception:  # noqa: BLE001
            pass


# ---------- скачивание страницы ----------

def _public_host(host):
    """Только публичные адреса: никаких localhost, внутренних сетей и служебных диапазонов."""
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for inf in infos:
        ip = ipaddress.ip_address(inf[4][0].split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return False
    return bool(infos)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _get(url, timeout=10):
    """(статус, content-type, байты). Переадресации проверяем сами — каждая цель тоже должна быть публичной."""
    opener = build_opener(_NoRedirect)
    for _ in range(5):
        s = urlsplit(url)
        if s.scheme not in ("http", "https") or not s.hostname or not _public_host(s.hostname):
            raise ValueError("адрес не публичный")
        req = Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/pdf,text/plain;q=0.9,*/*;q=0.5",
                                    "Accept-Language": "ru,en;q=0.8"})
        try:
            r = opener.open(req, timeout=timeout)  # noqa: S310 — схема и адрес проверены выше
        except Exception as e:  # noqa: BLE001
            code = getattr(e, "code", None)
            loc = getattr(e, "headers", None) and e.headers.get("Location")
            if code in (301, 302, 303, 307, 308) and loc:
                url = urljoin(url, loc)
                continue
            if code:
                return code, "", b""
            raise
        with r:
            data = r.read(MAX_BYTES + 1)
            return r.status, r.headers.get("Content-Type", ""), data[:MAX_BYTES]
    raise ValueError("слишком много переадресаций")


def html_text(raw):
    raw = re.sub(r"(?is)<(script|style|noscript|svg|template|iframe)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?is)<!--.*?-->", " ", raw)
    title = re.search(r"(?is)<title[^>]*>(.*?)</title>", raw)
    raw = re.sub(r"(?i)<(br|/p|/div|/li|/h\d|/tr|/td|/th)[^>]*>", "\n", raw)
    txt = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    txt = re.sub(r"[ \t   ]+", " ", txt)
    txt = re.sub(r"\n\s*\n+", "\n", txt)
    return (html.unescape(title.group(1)).strip()[:200] if title else ""), txt.strip()


def pdf_text(data):
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""
    try:
        rd = PdfReader(io.BytesIO(data))
        return "\n".join((p.extract_text() or "") for p in rd.pages[:80])
    except Exception:  # noqa: BLE001
        return ""


def page(url, fresh=False):
    """Текст страницы из кэша или с сайта: {"ok", "status", "title", "text", "err"}."""
    row = db.one("SELECT * FROM aj_pages WHERE url=?", (url,))
    if row and not fresh and time.time() - row["fetched_at"] < CACHE_S:
        return row
    out = {"url": url, "ok": 0, "status": None, "title": "", "text": "", "err": ""}
    try:
        st, ctype, data = _get(url)
        out["status"] = st
        if st and st >= 400:
            out["err"] = f"сайт ответил {st}"
        elif "pdf" in ctype.lower() or data[:5] == b"%PDF-":
            out["text"] = pdf_text(data)
        else:
            enc = (re.search(r"charset=([\w-]+)", ctype or "") or re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", data[:4000]) or [None, "utf-8"])[1]
            enc = enc.decode() if isinstance(enc, bytes) else enc
            try:
                raw = data.decode(enc or "utf-8", "replace")
            except LookupError:
                raw = data.decode("utf-8", "replace")
            out["title"], out["text"] = html_text(raw)
        if not out["err"]:
            out["ok"] = 1 if len(out["text"]) >= 200 else 0
            if not out["ok"]:
                out["err"] = "на странице нет текста (скрипт, капча или пустой документ)"
    except Exception as e:  # noqa: BLE001
        out["err"] = str(e)[:200] or e.__class__.__name__
    out["text"] = out["text"][:400_000]
    db.run("INSERT OR REPLACE INTO aj_pages(url,ok,status,title,text,err,fetched_at) VALUES(?,?,?,?,?,?,?)",
           (url, out["ok"], out["status"], out["title"], out["text"], out["err"], time.time()))
    return out


def _page_safe(url):
    try:
        return page(url)
    except Exception as e:  # noqa: BLE001
        return {"ok": 0, "err": str(e)[:200]}


# ---------- проверки кодом ----------

def norm(s):
    s = (s or "").lower().replace("ё", "е")
    s = re.sub(r"[«»\"'“”„`’‘]", "", s)
    return re.sub(r"\s+", " ", s)


NUM = re.compile(r"(?<![\w.,])(\d{1,3}(?:[    ]\d{3})+|\d+)(?:[.,](\d+))?(?![\w])")


def numbers(text):
    """Числа текста как float: «1 043», «19,6», «19.6», «20». Годы и порядковые тоже — они значимы для сверки."""
    out = []
    for m in NUM.finditer(text or ""):
        whole = re.sub(r"[    ]", "", m.group(1))
        frac = m.group(2)
        # «1,043» в английском тексте — тысячи, а не дробь
        if frac and len(frac) == 3 and "," in m.group(0) and len(whole) <= 3 and not re.search(r"\d,\d{3}[.,]\d", m.group(0)):
            v = float(whole + frac)
            out.append(v)
            out.append(float(f"{whole}.{frac}"))
            continue
        try:
            out.append(float(f"{whole}.{frac}" if frac else whole))
        except ValueError:
            pass
    return out


def _num_hit(v, have):
    for h in have:
        if h == v:
            return True
        if v and abs(h - v) / abs(v) <= 0.006:      # округление: 19.6 ≈ 19.63
            return True
        # «20 млн т» на странице может быть «20 000 000» или «20,0»
        for k in (1e3, 1e6, 1e9):
            if abs(h - v * k) <= 0.006 * abs(v * k):
                return True
    return False


def key_numbers(claim):
    """Числа утверждения, которые стоит искать: без номеров улик и пунктов списка, без 0 и 1."""
    claim = re.sub(r"\[[EMNH]\d+\]", "", claim or "")
    return [v for v in dict.fromkeys(numbers(claim)) if v not in (0, 1)][:8]


def _stem_rx(name):
    words = [w for w in re.findall(r"[\wё-]+", norm(name)) if w]
    if not words:
        return None
    parts = [re.escape(w if len(w) <= 4 else w[:max(4, len(w) - 2)]) + r"[\w-]*" for w in words]
    return re.compile(r"(?<![\w])" + r"[\W_]{1,3}".join(parts), re.I)


LEGAL = re.compile(r"\b(пао|оао|ооо|зао|ао|нао|ано|фгуп|гк|pjsc|ojsc|cjsc|jsc|llc|ltd|limited|inc|plc|gmbh|ag|sa|группа|группы|компания|компании|проект|проекта)\b\.?", re.I)
TR = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя", ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u", "f", "kh", "ts",
                                                     "ch", "sh", "shch", "", "y", "", "e", "yu", "ya"]))
WORDS = {"спг": "lng", "арктик": "arctic", "арктическая": "arctic", "перевалка": "transshipment", "газ": "gas", "нефть": "oil", "флот": "fleet",
         "морской": "marine", "порт": "port", "терминал": "terminal", "балтийский": "baltic", "усть-луга": "ust-luga"}


def variants(name):
    """Другие написания имени: без организационно-правовой формы, латиницей, с переводом отраслевых слов (СПГ → LNG)."""
    base = re.sub(r"\s+", " ", LEGAL.sub(" ", norm(name))).strip(" -")
    out = [base] if base else []
    if re.search(r"[а-я]", base):
        en = " ".join(WORDS.get(w, "".join(TR.get(ch, ch) for ch in w)) for w in base.split())
        out.append(en)
    return [x for x in out if len(x) >= 3]


def subject_names(subject):
    """Имя участника и его другие имена из картотеки (англ. название, юрлицо)."""
    names = [subject] if subject else []
    try:
        from . import ajgraph
        n = ajgraph.find(subject) if subject else None
        if n:
            names.append(n["name"])
            names += [a["norm"] for a in db.q("SELECT norm FROM aj_aliases WHERE node_id=?", (n["id"],))]
    except Exception:  # noqa: BLE001 — картотека не обязательна для проверки
        pass
    names += [v for x in list(names) for v in variants(x)]
    seen, out = set(), []
    for x in names:
        k = norm(x).strip()
        if k and len(k) >= 2 and k not in seen:
            seen.add(k)
            out.append(x)
    return out[:14]


def find_subject(text_n, names):
    for nm in names:
        rx = _stem_rx(nm)
        if rx:
            m = rx.search(text_n)
            if m:
                return nm, m.start()
    return None, -1


def quote_ratio(quote, text_n):
    """Доля слов цитаты, найденных подряд-окном на странице: 1.0 — дословно."""
    q = norm(re.sub(r"[^\w\s]", " ", quote or ""))
    words = [w[:5] for w in q.split() if len(w) > 2]
    if len(words) < 3:
        return 0.0, -1
    if q.strip() and q.strip() in norm(re.sub(r"[^\w\s]", " ", text_n)):
        return 1.0, text_n.find(q.split()[0])
    tokens = [(m.start(), m.group(0)[:5]) for m in re.finditer(r"\w{3,}", text_n)]
    need = set(words)
    rare = min(need, key=lambda w: sum(1 for _, t in tokens if t == w) or 10**6)
    best, pos, span = 0.0, -1, int(len(words) * 1.6) + 2
    for i, (p, t) in enumerate(tokens):
        if t != rare:
            continue
        win = {x for _, x in tokens[max(0, i - span):i + span]}
        r = len(need & win) / len(need)
        if r > best:
            best, pos = r, p
    return best, pos


def passages(text, anchors, width=650, limit=3600):
    """Куски страницы вокруг найденных имён, чисел и цитаты — то, что увидит Ева."""
    spans = sorted((max(0, a - width), min(len(text), a + width)) for a in anchors if a >= 0)
    merged = []
    for s, e in spans:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(e, merged[-1][1]))
        else:
            merged.append((s, e))
    out = " … ".join(text[s:e] for s, e in merged)
    if not out:
        out = text[:width * 2]
    return re.sub(r"\s+", " ", out)[:limit]


def code_check(claim, subject, quote, pg):
    """Что можно проверить без ИИ. Возвращает словарь признаков и куски текста для Евы."""
    text = pg.get("text") or ""
    tn = norm(text)
    names = subject_names(subject)
    hit_name, at_name = find_subject(tn, names) if names else (None, -1)
    nums = key_numbers(claim)
    have = numbers(text) if nums else []
    found_nums = [v for v in nums if _num_hit(v, have)]
    anchors = [at_name]
    for v in found_nums[:4]:
        s = (f"{v:g}").replace(".", "[.,]")
        m = re.search(r"(?<!\d)" + s + r"(?!\d)", tn)
        if m:
            anchors.append(m.start())
    qr, at_q = quote_ratio(quote, tn) if quote else (0.0, -1)
    anchors.append(at_q)
    # ключевые слова утверждения — если ни имени, ни чисел не нашли
    if all(a < 0 for a in anchors):
        for w in sorted({w for w in re.findall(r"\w{6,}", norm(claim))}, key=len, reverse=True)[:6]:
            m = re.search(re.escape(w[:6]), tn)
            if m:
                anchors.append(m.start())
    ps = passages(text, anchors)
    if names and not hit_name:           # имени не нашли — покажем Еве заголовок и начало: там обычно сказано, о ком текст
        ps = (f"[Заголовок: {pg.get('title') or ''}] " + re.sub(r"\s+", " ", text[:500]) + " … " + ps)[:4200]
    return {"names": names, "subject_found": bool(hit_name) if names else None, "nums": nums, "nums_found": found_nums,
            "quote_ratio": round(qr, 2) if quote else None, "passages": ps}


# ---------- оценка ----------

def score(cc, ent):
    """Оценка 0–1 и вердикт из проверок кодом и ответа Евы (ent может быть None — тогда только код)."""
    notes = []
    if cc.get("subject_found") is False:
        notes.append("участник на странице не назван")
    if cc["nums"]:
        notes.append(f"числа найдены: {len(cc['nums_found'])} из {len(cc['nums'])}")
    if cc.get("quote_ratio") is not None:
        notes.append("цитата найдена" if cc["quote_ratio"] >= 0.8 else "цитаты на странице нет" if cc["quote_ratio"] < 0.5 else "цитата найдена частично")
    if ent is None:
        s = 0.35 + (0.15 if cc.get("subject_found") else 0) + (0.1 if cc["nums"] and len(cc["nums_found"]) == len(cc["nums"]) else 0) \
            + (0.1 if (cc.get("quote_ratio") or 0) >= 0.8 else 0)
        return round(min(s, 0.6), 2), ("part" if s >= WEAK else "fail"), notes
    v = ent.get("verdict")
    if v == "contra":
        return 0.05, "contra", notes
    if ent.get("about") is False:          # «о другом участнике» — только если это прямо видно из текста
        return 0.25, "other", notes
    s = {"ok": 0.85, "part": 0.55, "fail": 0.2}.get(v, 0.2)
    if cc.get("subject_found") is False:       # имя могло быть написано иначе — штраф, а не приговор
        s -= 0.1
    if v == "ok":
        if cc["nums"]:
            share = len(cc["nums_found"]) / len(cc["nums"])
            s += 0.1 if share == 1 else (-0.25 if share < 0.5 else -0.05)
            if share < 0.5:
                notes.append("ключевых чисел утверждения на странице нет")
        if ent.get("quote_ok"):
            s += 0.05
    s = round(max(0.0, min(1.0, s)), 2)
    return s, ("ok" if s >= PASS else "part" if s >= WEAK else "fail"), notes


ENT_TASK = """Ты проверяешь утверждения по тексту источника. Не используй свои знания и поиск — только приведённые куски страницы.
Для каждого утверждения ответь:
- verdict: ok — утверждение прямо следует из текста; part — следует частично (нет части чисел, другой период, другая единица); fail — в тексте этого нет; contra — текст говорит обратное;
- about: true, если текст говорит именно об указанном участнике (юрлице, проекте) — под любым его названием, на любом языке (НОВАТЭК = Novatek, Ямал СПГ = Yamal LNG); false — только если текст прямо о другом участнике, хотя бы и той же группы (соседний проект, материнская компания, оператор), а об указанном не говорит. Если участник не указан или по куску не понять — true;
- quote: дословная короткая цитата из куска (до 200 знаков), на которой держится ответ, или пусто;
- why: одна фраза.
Утверждения:
{items}
Ответ — только JSON: {{"checks": [{{"n": 1, "verdict": "ok|part|fail|contra", "about": true, "quote": "…", "why": "…"}}]}}"""


def entail(case_id, items, llm):
    """Один короткий вызов Евы на пачку утверждений. items: [{claim, subject, passages}] → список ответов."""
    if not items:
        return []
    block = "\n\n".join(f"{i + 1}. Утверждение: {x['claim'][:600]}\n   Участник: {x.get('subject') or '—'}\n   Текст источника: «{x['passages']}»"
                        for i, x in enumerate(items))
    out, _ = llm(case_id, "eva", ENT_TASK.format(items=block), web=False, effort="low", max_out=4000 + 400 * len(items))
    res = [None] * len(items)
    for x in out.get("checks") or []:
        if not isinstance(x, dict):
            continue
        try:
            k = int(x.get("n")) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= k < len(items):
            v = str(x.get("verdict") or "").strip().lower()
            v = v if v in ("ok", "part", "fail", "contra") else "fail"
            q = str(x.get("quote") or "").strip()[:240]
            qn = norm(re.sub(r"[^\w\s]", " ", q))
            src = norm(re.sub(r"[^\w\s]", " ", items[k]["passages"]))
            quote_ok = bool(qn) and len(qn) > 15 and re.sub(r"\s+", " ", qn).strip() in re.sub(r"\s+", " ", src)
            res[k] = {"verdict": v, "about": x.get("about") is not False, "quote": q if quote_ok else "", "quote_ok": quote_ok,
                      "why": str(x.get("why") or "")[:240]}
    return res


def check_items(case_id, items, llm, batch=8):
    """items: [{claim, url, subject?, quote?}] → то же с trust, verdict, note, page_quote.
    Страницы скачиваются по одному разу; Ева видит только куски вокруг найденного."""
    # страницы скачиваем параллельно: многие сайты отвечают долго или не отвечают вовсе
    from concurrent.futures import ThreadPoolExecutor
    uniq = list(dict.fromkeys(x["url"] for x in items))
    with ThreadPoolExecutor(max_workers=min(8, len(uniq) or 1)) as pool:
        got = dict(zip(uniq, pool.map(_page_safe, uniq)))
    ready = []
    for x in items:
        pg = got.get(x["url"]) or {"ok": 0, "err": "не скачалась"}
        x = dict(x)
        if pg.get("ok"):
            x["_cc"] = code_check(x["claim"], x.get("subject"), x.get("quote"), pg)
        else:
            x.update(trust=None, verdict="closed", note=f"источник не открылся: {pg.get('err') or 'нет текста'}", page_quote="")
        ready.append(x)
    todo = [x for x in ready if "_cc" in x]
    for i in range(0, len(todo), batch):
        part = todo[i:i + batch]
        try:
            ents = entail(case_id, [{"claim": x["claim"], "subject": x.get("subject"), "passages": x["_cc"]["passages"]} for x in part], llm)
        except Exception as e:  # noqa: BLE001 — Stop (бюджет, пауза) пробрасываем, остальное — оценка только кодом
            if e.__class__.__name__ == "Stop":
                raise
            ents = [None] * len(part)
        for x, ent in zip(part, ents):
            s, v, notes = score(x["_cc"], ent)
            if ent and ent.get("why"):
                notes.insert(0, ent["why"])
            if ent is None:
                notes.append("оценка только кодом")
            x.update(trust=s, verdict=v, note="; ".join(notes)[:400], page_quote=(ent or {}).get("quote") or "")
    for x in ready:
        x.pop("_cc", None)
    return ready


# ---------- улики дела ----------

def verify_evidence(case_id, llm, ids=None, limit=24):
    """Проверить улики дела, которые ещё не проверялись (или перечисленные). Возвращает число проверенных."""
    if ids:
        rows = db.q(f"SELECT * FROM aj_evidence WHERE id IN ({','.join('?' * len(ids))}) AND trust_at IS NULL", tuple(ids))
    else:
        rows = db.q("SELECT * FROM aj_evidence WHERE case_id=? AND trust_at IS NULL ORDER BY id LIMIT ?", (case_id, limit))
    if not rows:
        return 0
    items = [{"id": e["id"], "claim": re.sub(r"^Проверка реальности: ", "", e["claim"]), "url": e["source_url"],
              "subject": e.get("subject") or "", "quote": e.get("quote") or ""} for e in rows]
    for x in check_items(case_id, items, llm):
        db.run("UPDATE aj_evidence SET trust=?, trust_verdict=?, trust_note=?, trust_quote=?, trust_at=? WHERE id=?",
               (x["trust"], x["verdict"], x["note"], x["page_quote"], time.time(), x["id"]))
    return len(rows)


def pending(case_id):
    return db.one("SELECT COUNT(*) n FROM aj_evidence WHERE case_id=? AND trust_at IS NULL", (case_id,))["n"]


def badge(e):
    """Короткая пометка надёжности улики для текстов агентам."""
    if e.get("trust_at") is None:
        return "не проверена"
    if e.get("trust_verdict") == "closed":
        return "источник не открылся — проверить нельзя"
    return f"надёжность {e['trust']:.2f}, {VERDICTS.get(e['trust_verdict'], e['trust_verdict'])}"


def usable(e):
    """Можно ли опираться на улику как на факт."""
    return e.get("trust_at") is None or e.get("trust_verdict") in ("ok", "part", "closed")


def case_stats(case_id):
    rows = db.q("SELECT trust, trust_verdict FROM aj_evidence WHERE case_id=? AND trust_at IS NOT NULL", (case_id,))
    by = {}
    for r in rows:
        by[r["trust_verdict"]] = by.get(r["trust_verdict"], 0) + 1
    vals = [r["trust"] for r in rows if r["trust"] is not None]
    return {"checked": len(rows), "by": by, "mean": round(sum(vals) / len(vals), 2) if vals else None}


def stats_line(st):
    if not st["checked"]:
        return "Улики ещё не сверялись с источниками."
    by = st["by"]
    parts = [f"{VERDICTS[k]}: {by[k]}" for k in ("ok", "part", "fail", "other", "contra", "closed") if by.get(k)]
    return f"Сверено с источниками {st['checked']} улик" + (f", средняя надёжность {st['mean']:.2f}" if st["mean"] is not None else "") + ". " + "; ".join(parts) + "."


# ---------- выпуск ----------

LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
LABEL = re.compile(r"\[(факт|расчёт|расчет|прогноз|версия)\]", re.I)


SENT = re.compile(r".+?(?:[.!?…]+(?=\s+[«\"(\[A-ZА-ЯЁ0-9—-]|\s*$)|$)")


def fact_claims(body, limit=40, label="факт", unlinked=False):
    """Утверждения с пометкой [факт] и ссылкой: исходный кусок текста (для замены пометки), текст без разметки, ссылки."""
    out = []
    for line in (body or "").split("\n"):
        if line.lstrip().startswith(("```", "|---", "#")):
            continue
        links = []
        prot = LINK.sub(lambda m: links.append(m.group(0)) or f"\x00{len(links) - 1}\x00", line)   # точки в адресах не рвут предложения
        for s in SENT.finditer(prot):
            sent = re.sub(r"\x00(\d+)\x00", lambda m: links[int(m.group(1))], s.group(0))
            if not re.search(r"\[" + label + r"\]", sent, re.I):
                continue
            urls = [u for _, u in LINK.findall(sent)]
            if not urls and not unlinked:
                continue
            clean = LINK.sub(r"\1", LABEL.sub("", sent))
            clean = re.sub(r"[*_`>|]", " ", clean)
            clean = re.sub(r"\(\s*[^()]{0,40}\s*\)", lambda m: "" if len(m.group(0).strip("() ")) < 40 and not re.search(r"\d", m.group(0)) else m.group(0), clean)
            clean = re.sub(r"\s+", " ", clean).strip(" ;,.")
            if len(clean) < 15:
                continue
            out.append({"orig": sent.strip(), "claim": clean[:600], "urls": list(dict.fromkeys(urls))[:3]})
            if len(out) >= limit:
                return out
    return out


def check_article(case_id, body, llm, subject_of=None, limit=40, resolve=None):
    """Сверить [факт]-утверждения выпуска с их ссылками. Факт без ссылки ищет источник через resolve(текст) — улики [E…]
    и нормы дела, на которые он ссылается; не нашёл — «без источника». Возвращает отчёт: список фактов с оценкой и итог."""
    facts = fact_claims(body, limit, unlinked=True)
    items = []
    for i, f in enumerate(facts):
        if not f["urls"] and resolve:
            f["urls"] = [u for u in (resolve(f["orig"]) or []) if u][:2]
        for u in f["urls"][:2]:
            items.append({"k": i, "claim": f["claim"], "url": u, "subject": (subject_of or (lambda _c: ""))(f["claim"])})
    checked = check_items(case_id, items, llm) if items else []
    rows = []
    for i, f in enumerate(facts):
        mine = [x for x in checked if x["k"] == i]
        known = [x for x in mine if x["verdict"] != "closed"]
        best = max(known, key=lambda x: x["trust"] or 0) if known else (mine[0] if mine else None)
        if not best:
            rows.append({"claim": f["claim"], "url": "", "trust": None, "verdict": "nosrc", "note": "у факта нет ссылки на источник", "quote": "", "orig": f["orig"]})
            continue
        rows.append({"claim": f["claim"], "url": best["url"], "trust": best["trust"], "verdict": best["verdict"], "note": best["note"],
                     "quote": best.get("page_quote") or "", "orig": f["orig"]})
    return {"facts": rows, **article_summary(rows)}


def article_summary(rows):
    by = {}
    for r in rows:
        by[r["verdict"]] = by.get(r["verdict"], 0) + 1
    vals = [r["trust"] for r in rows if r["trust"] is not None]
    return {"by": by, "total": len(rows), "score": round(sum(vals) / len(vals), 2) if vals else None}


def unsourced(report):
    return [r for r in report.get("facts", []) if r["verdict"] == "nosrc"]


def failed(report):
    return [r for r in report.get("facts", []) if r["verdict"] in ("fail", "other", "contra")]


def downgrade(body, report):
    """Неподтверждённые факты в тексте: пометка [факт] → [версия] в самом предложении."""
    for r in failed(report):
        seg = r.get("orig") or ""
        new = re.sub(r"\[факт\]", "[версия]", seg, flags=re.I)
        if seg and new != seg and seg in body:
            body = body.replace(seg, new, 1)
            r["downgraded"] = True
    return body


def reaudit_body(body, old_rep):
    """Перед повторной сверкой: вернуть [факт] предложениям, которые прошлая сверка перевела в версии."""
    down = {f["claim"] for f in (old_rep or {}).get("facts", []) if f.get("downgraded")}
    n = 0
    for f in fact_claims(body, limit=200, label="версия", unlinked=True):
        if f["claim"] in down and f["orig"] in body:
            body = body.replace(f["orig"], re.sub(r"\[версия\]", "[факт]", f["orig"], count=1, flags=re.I), 1)
            n += 1
    return body, n


def summary_line(rep):
    if not rep or not rep.get("total"):
        return ""
    by = rep["by"]
    parts = [f"{VERDICTS[k]} {by[k]}" for k in ("ok", "part", "fail", "other", "contra", "closed", "nosrc") if by.get(k)]
    return (f"Надёжность {rep['score']:.2f}. " if rep.get("score") is not None else "") + f"Сверено с источниками фактов: {rep['total']} — " + ", ".join(parts) + "."


def save_issue(iid, rep):
    slim = {**{k: v for k, v in rep.items() if k != "facts"},
            "facts": [{k: r[k] for k in ("claim", "url", "trust", "verdict", "note", "quote")} | ({"downgraded": True} if r.get("downgraded") else {})
                      for r in rep.get("facts", [])]}
    db.run("UPDATE aj_issues SET trust=?, trust_report=? WHERE id=?", (rep.get("score"), json.dumps(slim, ensure_ascii=False), iid))
