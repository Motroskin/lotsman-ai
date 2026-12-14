"""«А ты знал?» — выпуск для чтения и скачивания: одна самодостаточная HTML-страница на белом фоне.

Всё внутри файла: стили, графики (SVG, нарисованные здесь же по данным дела), графики моделей (PNG в base64).
Поэтому скачанный файл открывается без сети и печатается в PDF средствами браузера.
Markdown выпуска переводится в HTML здесь же: сначала всё экранируется, ссылки допускаются только http(s).
"""
import base64
import html
import json
import math
import re
import time
from pathlib import Path

from . import ajgraph, db

try:
    from latex2mathml.converter import convert as _tex2mml
except ImportError:  # pragma: no cover — без пакета формулы покажутся текстом
    _tex2mml = None

E = html.escape
LBL = {"факт": "fact", "расчёт": "calc", "прогноз": "fc", "версия": "ver"}
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]


def ru_date(ts):
    t = time.gmtime(ts + 3 * 3600)
    return f"{t.tm_mday} {MONTHS[t.tm_mon - 1]} {t.tm_year}"


# ---------- Markdown → HTML ----------

MATH = re.compile(r"\\\((.+?)\\\)|\\\[(.+?)\\\]|\$\$(.+?)\$\$", re.S)
MML_TAGS = re.compile(r"<(?!/?(?:math|mrow|mi|mn|mo|ms|mtext|mspace|msub|msup|msubsup|mfrac|msqrt|mroot|mover|munder|munderover|"
                      r"mtable|mtr|mtd|mstyle|mpadded|mphantom|menclose|semantics|annotation|merror)[\s/>])")
CODE1 = r"[MAQLCEN]\d+(?:\.\d+)?"
CODES = re.compile(r"\[\s*" + CODE1 + r"(?:\s*(?:[,;]|\bи\b)\s*" + CODE1 + r")*\s*\](?!\()")
LINK_MD = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
LABEL_RE = r"\[(?:факт|расчёт|расчет|прогноз|версия)(?:#\d+)?\]"


def math_html(tex, block=False):
    """Формула LaTeX → MathML: браузер рисует её сам, без скриптов и шрифтов, и в скачанном файле тоже."""
    tex = tex.strip()
    if _tex2mml:
        try:
            out = _tex2mml(tex.replace("<", r" \lt ").replace(">", r" \gt ").replace("&", " "), display="block" if block else "inline")
            if not MML_TAGS.search(out):
                return out
        except Exception:  # noqa: BLE001 — нераспознанная формула показывается текстом
            pass
    return f'<span class="tex">{E(tex)}</span>'


def strip_marks(s):
    """Заголовок, лид, обложка: без пометок и внутренних номеров — это витрина, а не протокол."""
    s = re.sub(LABEL_RE, "", s or "", flags=re.I)
    s = CODES.sub("", s)
    s = re.sub(r"\s+([,.:;!?…])", r"\1", s)
    return re.sub(r"\s{2,}", " ", s).strip(" ,;")


def humanize(body, case_id=None):
    """Текст для читателя: пометка уходит в конец утверждения, как сноска; внутренние номера улик, моделей и аномалий
    [E12] [M3] [A5.1] убираются (улика с адресом становится ссылкой ↗)."""
    urls = {}
    if case_id:
        for r in db.q("SELECT id, source_url FROM aj_evidence WHERE case_id=?", (case_id,)):
            if re.match(r"https?://", r["source_url"] or ""):
                urls[r["id"]] = r["source_url"]

    def codes(m):
        refs = [u for u in (urls.get(int(e)) for e in re.findall(r"E(\d+)", m.group(0))) if u]
        return "".join(f" [↗]({u})" for u in dict.fromkeys(refs))[:600]

    out = []
    fence = False
    for line in body.split("\n"):
        st = line.strip()
        if st.startswith("```"):
            fence = not fence
        if fence or st.startswith("```"):
            out.append(line)
            continue
        line = CODES.sub(codes, line)
        line = LINK_MD.sub(_clean_link, line)
        line = re.sub(r"\(\s*(?:см\.?|по)?\s*\)", "", line)
        line = re.sub(r"\(\s*(?:и\s*)?[:,;]\s*", "(", line)
        if not st.startswith(("|", "#")):
            line = _move_labels(line)
        line = re.sub(r"[ \t]+([,.:;!?…])", r"\1", line)
        out.append(re.sub(r"(?<=\S) {2,}", " ", line))
    return "\n".join(out)


def _clean_link(m):
    """«[Item 8.01 — N1, E13](url)» → «[Item 8.01](url)»; ссылка из одних номеров → «↗»."""
    txt = re.sub(r"\s*[—–-]?\s*\b" + CODE1 + r"(?:\s*(?:[,;]|\bи\b)\s*" + CODE1 + r")*\b\s*$", "", m.group(1))
    txt = re.sub(r"[;,]\s*" + CODE1 + r"\b", "", txt)
    txt = re.sub(r"^\s*" + CODE1 + r"\b\s*[,;]?", "", txt).strip(" ,;—–-")
    return f"[{txt or '↗'}]({m.group(2)})"


def _move_labels(line):
    """«[расчёт] Порог достижим.» → «Порог достижим [расчёт].» Ссылки и формулы не режутся."""
    keep = []
    prot = re.sub(r"\[[^\]]+\]\([^)\s]+\)|\\\(.+?\\\)|\\\[.+?\\\]", lambda m: keep.append(m.group(0)) or f"\x00{len(keep) - 1}\x00", line)
    sents = re.findall(r".+?(?:[.!?…]+(?=\s|$)|$)", prot)
    res = []
    for snt in sents:
        m = re.match(r"^(\s*(?:[-*+>]\s+|\d+[.)]\s+)?)(?:\*\*)?(" + LABEL_RE + r")(?:\*\*)?\s*", snt, re.I)
        if m and len(snt) > m.end() + 3:
            rest = snt[m.end():]
            mm = re.search(r"([.!?…]+)\s*$", rest)
            snt = m.group(1) + (rest[:mm.start()] + " " + m.group(2) + mm.group(1) if mm else rest.rstrip() + " " + m.group(2))
        res.append(snt)
    return re.sub(r"\x00(\d+)\x00", lambda m: keep[int(m.group(1))], "".join(res))


def inline(s):
    maths = []
    s = MATH.sub(lambda m: maths.append(math_html(m.group(1) or m.group(2) or m.group(3), block=m.group(1) is None)) or f"\x02{len(maths) - 1}\x02", s)
    s = E(s, quote=False)
    codes = []
    s = re.sub(r"`([^`]+)`", lambda m: codes.append(m.group(1)) or f"\x00{len(codes) - 1}\x00", s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
               lambda m: f'<a href="{m.group(2).replace(chr(34), "%22")}">{m.group(1)}</a>', s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\*\w])\*(?![\s*])([^*\n]+?)(?<!\s)\*(?![\*\w])", r"<em>\1</em>", s)
    s = re.sub(r"\[(факт|расчёт|прогноз|версия)(?:#(\d+))?\](?!\()",
               lambda m: f'<span class="lbl l-{LBL[m.group(1).lower()]}"{f" data-k={chr(34)}{m.group(2)}{chr(34)}" if m.group(2) else ""}>{m.group(1)}</span>', s, flags=re.I)
    s = re.sub(r"(?<=\d) (?=\d{3}\b)", "\u202f", s)     # 1 545 851 не разрывается по строкам
    s = re.sub(r"\x00(\d+)\x00", lambda m: f"<code>{codes[int(m.group(1))]}</code>", s)
    return re.sub(r"\x02(\d+)\x02", lambda m: maths[int(m.group(1))], s)


def md(text):
    lines = (text or "").replace("\r", "").split("\n")
    out, i, para = [], 0, []

    def flush():
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>")
            para.clear()

    while i < len(lines):
        ln = lines[i].rstrip()
        st = ln.strip()
        if st.startswith("```"):
            flush()
            lang = st[3:].strip().lower()
            j = i + 1
            buf = []
            while j < len(lines) and not lines[j].strip().startswith("```"):
                buf.append(lines[j])
                j += 1
            if lang in ("chart", "scheme"):
                out.append(data_figure(lang, "\n".join(buf)))      # неразобранный график молча пропускаем
            else:
                out.append("<pre>" + E("\n".join(buf)) + "</pre>")
            i = j + 1
            continue
        if st.startswith("|") and i + 1 < len(lines) and re.match(r"^\|?\s*:?-{2,}", lines[i + 1].strip()):
            flush()
            cells = lambda r: [c.strip() for c in r.strip().strip("|").split("|")]  # noqa: E731
            head, al = cells(st), cells(lines[i + 1])
            align = ["r" if a.endswith(":") and not a.startswith(":") else "c" if a.startswith(":") and a.endswith(":") else "" for a in al]
            i += 2
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(cells(lines[i]))
                i += 1
            th = "".join(f'<th class="{align[k] if k < len(align) else ""}">{inline(c)}</th>' for k, c in enumerate(head))
            body = "".join("<tr>" + "".join(f'<td class="{align[k] if k < len(align) else ""}">{inline(c)}</td>' for k, c in enumerate(r)) + "</tr>" for r in rows)
            out.append(f'<div class="tbl"><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>')
            continue
        m = re.match(r"^(#{1,4})\s+(.+)$", st)
        if m:
            flush()
            lv = min(4, max(2, len(m.group(1))))   # «#» в тексте выпуска — раздел: заголовок страницы уже есть
            out.append(f"<h{lv}>{inline(m.group(2))}</h{lv}>")
            i += 1
            continue
        if re.match(r"^(-{3,}|\*{3,})$", st):
            flush()
            out.append("<hr>")
            i += 1
            continue
        if st.startswith(">"):
            flush()
            buf = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                buf.append(lines[i].strip().lstrip(">").strip())
                i += 1
            out.append("<blockquote>" + inline(" ".join(buf)) + "</blockquote>")
            continue
        if re.match(r"^([-*+]|\d+[.)])\s+", st):
            flush()
            ordered = bool(re.match(r"^\d", st))
            items = []
            while i < len(lines):
                s2 = lines[i].strip()
                mm = re.match(r"^([-*+]|\d+[.)])\s+(.*)$", s2)
                if mm:
                    items.append(mm.group(2))
                elif s2 and items and lines[i].startswith((" ", "\t")):
                    items[-1] += " " + s2
                else:
                    break
                i += 1
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{inline(x)}</li>" for x in items) + f"</{tag}>")
            continue
        if not st:
            flush()
        else:
            para.append(st)
        i += 1
    flush()
    return "\n".join(out)


def split_sections(body_html):
    """Делит HTML выпуска по заголовкам второго уровня: [(заголовок, html)]."""
    parts = re.split(r"(?=<h2>)", body_html)
    out = []
    for p in parts:
        m = re.match(r"<h2>(.*?)</h2>", p)
        out.append((re.sub(r"<[^>]+>", "", m.group(1)) if m else "", p))
    return out


# ---------- рисунки ----------

COL = {"company": "#2F5FB3", "asset": "#8A5A2B", "facility": "#C27A12", "vessel": "#16877F", "route": "#5E8A1E", "region": "#6B7B8A",
       "commodity": "#C2412F", "market": "#7B4FBF", "technology": "#1F86B8", "concept": "#8C7A3A", "regulation": "#A8325A", "person": "#C25A8F",
       "event": "#C25A1F", "metric": "#2E8B57"}


def _wrap(text, n):
    words, lines, cur = str(text).split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > n and cur:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return lines


def _fmt(v):
    if v is None:
        return "—"
    a = abs(v)
    s = f"{v:,.0f}" if a >= 100 else f"{v:,.1f}" if a >= 10 else f"{v:,.2f}"
    return s.replace(",", " ").replace(".", ",")


def fig_probabilities(fcs):
    rows = [f for f in fcs if f.get("probability") is not None and (f.get("low") is None or f.get("high") is None)]
    if not rows:
        return ""
    W, lh = 720, 50
    H = 30 + lh * len(rows)
    x0, x1 = 300, 640
    g = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Вероятности событий по оценке редакции">']
    for t in (0, 25, 50, 75, 100):
        x = x0 + (x1 - x0) * t / 100
        g.append(f'<line x1="{x:.1f}" y1="18" x2="{x:.1f}" y2="{H - 6}" class="grid"/><text x="{x:.1f}" y="12" class="ax" text-anchor="middle">{t}%</text>')
    for k, f in enumerate(rows):
        y = 26 + k * lh
        p = max(0.0, min(1.0, f["probability"]))
        for j, ln in enumerate(_wrap(f["question"], 42)[:2]):
            g.append(f'<text x="0" y="{y + 15 + j * 16}" class="q">{E(ln)}</text>')
        g.append(f'<rect x="{x0}" y="{y + 6}" width="{x1 - x0}" height="18" rx="3" class="track"/>')
        g.append(f'<rect x="{x0}" y="{y + 6}" width="{(x1 - x0) * p:.1f}" height="18" rx="3" class="bar"/>')
        g.append(f'<text x="{x0 + (x1 - x0) * p + 6:.1f}" y="{y + 20}" class="val">{round(p * 100)}%</text>' if p < 0.9 else
                 f'<text x="{x0 + (x1 - x0) * p - 6:.1f}" y="{y + 20}" class="val in" text-anchor="end">{round(p * 100)}%</text>')
    g.append("</svg>")
    return "".join(g)


def fig_ranges(fcs):
    rows = [f for f in fcs if f.get("low") is not None and f.get("high") is not None and f["high"] > f["low"]]
    if not rows:
        return ""
    W, lh = 720, 54
    H = 10 + lh * len(rows)
    x0, x1 = 300, 690
    g = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Диапазоны количественных прогнозов">']
    for k, f in enumerate(rows):
        y = 8 + k * lh
        lo, hi, v = f["low"], f["high"], f.get("value")
        pad = (hi - lo) * 0.25
        a, b = lo - pad, hi + pad
        X = lambda z: x0 + (x1 - x0) * (z - a) / (b - a)  # noqa: E731
        for j, ln in enumerate(_wrap(f["question"], 42)[:2]):
            g.append(f'<text x="0" y="{y + 15 + j * 16}" class="q">{E(ln)}</text>')
        g.append(f'<line x1="{x0}" y1="{y + 22}" x2="{x1}" y2="{y + 22}" class="axis"/>')
        g.append(f'<rect x="{X(lo):.1f}" y="{y + 16}" width="{X(hi) - X(lo):.1f}" height="12" rx="6" class="rng"/>')
        g.append(f'<text x="{X(lo):.1f}" y="{y + 44}" class="ax" text-anchor="middle">{_fmt(lo)}</text>'
                 f'<text x="{X(hi):.1f}" y="{y + 44}" class="ax" text-anchor="middle">{_fmt(hi)}</text>')
        if v is not None and lo <= v <= hi:
            g.append(f'<circle cx="{X(v):.1f}" cy="{y + 22}" r="6" class="dot"/><text x="{X(v):.1f}" y="{y + 10}" class="val" text-anchor="middle">{_fmt(v)} {E(f.get("unit") or "")}</text>')
        else:
            g.append(f'<text x="{(X(lo) + X(hi)) / 2:.1f}" y="{y + 10}" class="val" text-anchor="middle">{E(f.get("unit") or "")}</text>')
    g.append("</svg>")
    return "".join(g)


def fig_labels(body):
    cnt = {k: len(re.findall(r"\[" + k + r"\]", body, re.I)) for k in LBL}
    tot = sum(cnt.values())
    if not tot:
        return ""
    W, x = 720, 0.0
    g = [f'<svg viewBox="0 0 {W} 54" role="img" aria-label="Из чего сделан выпуск: доли пометок">']
    for k, n in cnt.items():
        if not n:
            continue
        w = W * n / tot
        g.append(f'<rect x="{x:.1f}" y="0" width="{w:.1f}" height="22" class="l-{LBL[k]}"/>')
        if w > 70:
            g.append(f'<text x="{x + 8:.1f}" y="40" class="ax">{k} · {n}</text>')
        x += w
    g.append("</svg>")
    return "".join(g)


def _center(case_id, plan):
    t = ajgraph.target_id(plan)
    if t:
        return t
    r = db.one("SELECT n.id FROM aj_nodes n JOIN aj_node_cases nc ON nc.node_id=n.id WHERE nc.case_id=? AND n.layer='k' AND n.type IN ('company','asset') "
               "ORDER BY (SELECT COUNT(*) FROM aj_edges e WHERE e.src=n.id OR e.dst=n.id) DESC LIMIT 1", (case_id,))
    return r["id"] if r else None


def fig_graph(case_id, plan):
    """Объект и его ближайшие связи из картотеки: радиальная схема, классы — цветом."""
    c = _center(case_id, plan)
    if not c:
        return "", None
    center = db.one("SELECT id,name,type FROM aj_nodes WHERE id=?", (c,))
    rows = db.q("SELECT e.src,e.dst,e.rel,e.n,a.name an,a.type at,b.name bn,b.type bt FROM aj_edges e JOIN aj_nodes a ON a.id=e.src JOIN aj_nodes b ON b.id=e.dst "
                "WHERE (e.src=? OR e.dst=?) AND a.layer='k' AND b.layer='k' AND a.type!='metric' AND b.type!='metric' ORDER BY e.n DESC LIMIT 18", (c, c))
    if len(rows) < 2:
        return "", center
    nb = []
    for r in rows:
        out = r["src"] == c
        nb.append({"id": r["dst"] if out else r["src"], "name": r["bn"] if out else r["an"], "type": r["bt"] if out else r["at"],
                   "rel": ajgraph.RELATIONS.get(r["rel"], {}).get("label", r["rel"]), "out": out})
    nb.sort(key=lambda x: (x["type"], x["name"]))
    W, H, cx, cy, R = 720, 470, 360, 235, 175
    g = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Связи объекта в картотеке редакции">']
    pos = []
    for k, n in enumerate(nb):
        a = -math.pi / 2 + 2 * math.pi * k / len(nb)
        pos.append((cx + R * math.cos(a), cy + R * math.sin(a), a))
    for (x, y, a), n in zip(pos, nb):
        g.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}" class="edge"/>')
        mx, my = cx + (x - cx) * 0.55, cy + (y - cy) * 0.55
        g.append(f'<text x="{mx:.1f}" y="{my:.1f}" class="rel" text-anchor="middle">{E(n["rel"] if n["out"] else "← " + n["rel"])}</text>')
    for (x, y, a), n in zip(pos, nb):
        col = COL.get(n["type"], "#777")
        g.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="8" fill="{col}"/>')
        right = math.cos(a) >= -0.05
        tx = x + (13 if right else -13)
        for j, ln in enumerate(_wrap(n["name"], 24)[:2]):
            g.append(f'<text x="{tx:.1f}" y="{y + 4 + j * 14 - (7 if len(_wrap(n["name"], 24)) > 1 else 0):.1f}" class="nm" text-anchor="{"start" if right else "end"}">{E(ln)}</text>')
    g.append(f'<circle cx="{cx}" cy="{cy}" r="15" fill="{COL.get(center["type"], "#333")}" class="ctr"/>')
    for j, ln in enumerate(_wrap(center["name"], 22)[:2]):
        g.append(f'<text x="{cx}" y="{cy + 34 + j * 15}" class="nm b" text-anchor="middle">{E(ln)}</text>')
    g.append("</svg>")
    types = sorted({n["type"] for n in nb} | {center["type"]})
    legend = " ".join(f'<span class="lg"><i style="background:{COL.get(t, "#777")}"></i>{E(ajgraph.CLASSES[t]["label"])}</span>' for t in types if t in ajgraph.CLASSES)
    return "".join(g) + f'<div class="legend">{legend}</div>', center


def tool_images(case_id, with_id=False):
    out = []
    for t in db.q("SELECT id,name,files FROM aj_tools WHERE case_id=? AND ok=1 ORDER BY id", (case_id,)):
        for f in json.loads(t["files"] or "[]")[:2]:
            p = Path(db.DATA_DIR) / "files" / f
            if re.fullmatch(r"u0_[0-9a-f]{12}_[\w.\- ()]+\.png", f) and p.exists() and p.stat().st_size < 3_000_000:
                src = "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()
                out.append((t["id"], t["name"], src) if with_id else (t["name"], src))
    return out


MON = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]
SRC_NAME = {"moex": "Мосбиржа", "moex-index": "Мосбиржа", "yahoo": "Yahoo Finance", "stooq": "Stooq"}


def fig_market(case_id, days=250):
    """Цена за год по главной бумаге дела и самые резкие движения на ней — то, что Экономист сверял с новостями."""
    try:
        q = db.one("SELECT * FROM aj_quotes WHERE case_id=? ORDER BY id LIMIT 1", (case_id,))
    except Exception:  # noqa: BLE001 — старые базы без котировок
        return "", ""
    if not q:
        return "", ""
    ser = [x for x in json.loads(q["series"] or "[]") if x and x[1]][-days:]
    if len(ser) < 20:
        return "", ""
    st = json.loads(q["stats"] or "{}")
    W, H, x0, x1, y0, y1 = 720, 280, 46, 700, 20, 244
    lo, hi = min(x[1] for x in ser), max(x[1] for x in ser)
    pad = (hi - lo) * .08 or 1
    lo, hi = lo - pad, hi + pad
    X = lambda i: x0 + (x1 - x0) * i / (len(ser) - 1)  # noqa: E731
    Y = lambda v: y1 - (y1 - y0) * (v - lo) / (hi - lo)  # noqa: E731
    g = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{E(q["name"])}: цена закрытия">']
    for k in range(5):
        v = lo + (hi - lo) * k / 4
        g.append(f'<line x1="{x0}" y1="{Y(v):.1f}" x2="{x1}" y2="{Y(v):.1f}" class="grid"/><text x="{x0 - 6}" y="{Y(v) + 4:.1f}" class="ax" text-anchor="end">{_fmt(v)}</text>')
    last_m = None
    for i, x in enumerate(ser):
        m = str(x[0])[:7]
        if m != last_m and i > 3 and int(m[5:7]) % 2 == 1:
            g.append(f'<text x="{X(i):.1f}" y="{H - 14}" class="ax" text-anchor="middle">{MON[int(m[5:7]) - 1]} {m[2:4]}</text>')
        last_m = m
    pts = " ".join(f"{X(i):.1f},{Y(x[1]):.1f}" for i, x in enumerate(ser))
    g.append(f'<polyline points="{pts}" fill="none" stroke="#1D1D1F" stroke-width="2" stroke-linejoin="round"/>')
    idx = {str(x[0]): i for i, x in enumerate(ser)}
    evs = [e for e in (st.get("events") or []) if str(e.get("date")) in idx and e.get("kind") != "всплеск объёма"][:3]
    for e in evs:
        i = idx[str(e["date"])]
        cx, cy = X(i), Y(ser[i][1])
        col = "#2E7D5B" if e["move"] > 0 else "#B4432F"
        d = str(e["date"])
        lab = f'{"+" if e["move"] > 0 else "−"}{abs(e["move"]) * 100:.1f}% · {int(d[8:10])} {MON[int(d[5:7]) - 1]}'.replace(".", ",")
        ty = cy - 12 if cy > y0 + 30 else cy + 22
        anchor = "end" if cx > x1 - 90 else "start" if cx < x0 + 90 else "middle"
        g.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="5" fill="{col}" stroke="#fff" stroke-width="2"/>'
                 f'<text x="{cx:.1f}" y="{ty:.1f}" class="val" text-anchor="{anchor}" style="fill:{col}" paint-order="stroke" stroke="#fff" stroke-width="4">{lab}</text>')
    g.append("</svg>")
    unit = "₽" if q["source"].startswith("moex") and q["source"] != "moex-index" else ("пункты" if q["source"] == "moex-index" else "")
    head = f'<div class="fig-h"><b>{E(q["name"])}: цена за год</b>{f"<span>{unit}</span>" if unit else ""}</div>'
    cap = ("Точки — самые резкие движения за год: их Экономист сверял с новостями по времени. " if evs else "") + \
          f"Источник: {SRC_NAME.get(q['source'], q['source'])}, цены закрытия."
    return head + "".join(g), cap


# ---------- страница ----------

CSS = """
:root{--ink:#16191d;--ink2:#4a525c;--ink3:#7a838d;--line:#e3e1dc;--paper:#ffffff;--tint:#f6f4ef;--acc:#a3322a;
  --fact:#2f5fb3;--calc:#2e7d5b;--fc:#7b4fbf;--ver:#b4432f}
*{box-sizing:border-box}
html{background:#fff;color:var(--ink);-webkit-text-size-adjust:100%}
body{margin:0;font:18px/1.62 "Iowan Old Style","Charter","Georgia","Times New Roman",serif;font-kerning:normal}
.tools{position:sticky;top:0;z-index:5;background:rgba(255,255,255,.94);backdrop-filter:blur(6px);border-bottom:1px solid var(--line);
  font:14px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif}
.tools .in{max-width:1040px;margin:0 auto;padding:10px 24px;display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.tools b{font:italic 700 18px Georgia,serif;margin-right:auto}
.tools a,.tools button{font:inherit;color:var(--ink);text-decoration:none;border:1px solid var(--line);background:#fff;border-radius:8px;padding:6px 12px;cursor:pointer}
.tools a:hover,.tools button:hover{border-color:var(--ink3)}
.tools a:focus-visible,.tools button:focus-visible,a:focus-visible{outline:2px solid #d08a1e;outline-offset:2px}
main{max-width:1040px;margin:0 auto;padding:40px 24px 80px}
.mast{display:flex;align-items:baseline;justify-content:space-between;border-bottom:3px double var(--ink);padding-bottom:8px;margin-bottom:36px;
  font:13px/1.3 system-ui,sans-serif;color:var(--ink2)}
.mast span:first-child{font:italic 700 26px Georgia,serif;color:var(--ink)}
header.cover{max-width:760px;margin:0 auto 34px}
h1{font-size:44px;line-height:1.1;margin:0 0 20px;letter-spacing:-.012em;font-weight:700}
.lead{font-size:21px;line-height:1.55;color:var(--ink2);margin:0}
.meta{font:13px/1.4 system-ui,sans-serif;color:var(--ink3);margin-top:18px}
.legendline{font:13px/1.6 system-ui,sans-serif;color:var(--ink2);margin:18px 0 0}
.trust{font:13.5px/1.55 system-ui,sans-serif;color:var(--ink2);margin:14px 0 0;padding:10px 14px;border-radius:12px;background:#F4F2EC}
.trust b{font-size:19px;color:#1D1D1F;margin-right:4px;font-variant-numeric:tabular-nums}
.trust.hi{background:#EAF3EE}.trust.mid{background:#F7F0E1}.trust.lo{background:#F8E9E5}
.trust-list{font:14px/1.55 system-ui,sans-serif;margin:10px 0 24px}.trust-list summary{cursor:pointer;color:var(--ink2)}
.trust-list ol{padding-left:22px}.trust-list li{margin:8px 0}.trust-list small{display:block;color:var(--ink2)}
.trust-list q{color:#4a4a4f;font-style:italic}.trust-list .tv{display:inline-block;font-size:11.5px;font-weight:600;padding:0 7px;margin-right:6px;border-radius:999px;background:#EEECE6}
.trust-list .v-ok .tv{background:#EAF3EE;color:#2E7D5B}.trust-list .v-part .tv{background:#F7F0E1;color:#9A6A12}
.trust-list .v-fail .tv,.trust-list .v-other .tv,.trust-list .v-contra .tv{background:#F8E9E5;color:#B4432F}
@media print{.trust-list ol{display:block}}
article{max-width:700px;margin:0 auto}
article h2{font-size:28px;line-height:1.2;margin:52px 0 14px;padding-top:14px;border-top:1px solid var(--line)}
article h3{font-size:21px;margin:32px 0 10px}
article h4{font-size:18px;margin:24px 0 8px}
article p{margin:0 0 16px;hyphens:auto}
article a,.cover a{color:var(--ink);text-decoration-color:#b8b2a6;text-underline-offset:3px}
article a:hover,.cover a:hover{text-decoration-color:var(--ink)}
article ul,article ol{padding-left:22px;margin:0 0 16px}
article li{margin:0 0 8px}
blockquote{margin:22px 0;padding:4px 0 4px 18px;border-left:3px solid var(--acc);font-size:20px;color:var(--ink2)}
code{font:15px ui-monospace,Menlo,Consolas,monospace;background:var(--tint);padding:1px 4px;border-radius:3px}
pre{font:14px/1.5 ui-monospace,Menlo,Consolas,monospace;background:var(--tint);padding:14px;overflow:auto;border-radius:6px}
hr{border:0;border-top:1px solid var(--line);margin:32px 0}
.tbl{margin:22px -100px 26px;overflow-x:auto}
table{border-collapse:collapse;width:100%;font:14.5px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}
th{text-align:left;font-weight:600;color:var(--ink2);border-bottom:2px solid var(--ink);padding:8px 10px;vertical-align:bottom}
td{border-bottom:1px solid var(--line);padding:9px 10px;vertical-align:top}
th.r,td.r{text-align:right;font-variant-numeric:tabular-nums}
th.c,td.c{text-align:center}
.lbl{display:inline-block;font:600 9.5px/1 system-ui,sans-serif;letter-spacing:.02em;padding:2px 4px;border-radius:3px;vertical-align:.5em;margin:0 1px 0 3px;opacity:.9}
.colophon .lbl{vertical-align:1px}
math{font-size:1.04em}math[display=block]{display:block;margin:16px 0;overflow-x:auto;overflow-y:hidden}
.tex{font:15px ui-monospace,Menlo,Consolas,monospace;background:var(--tint);padding:1px 4px;border-radius:3px}
.lbl.ev{cursor:pointer;position:relative}.lbl.ev::after{content:"";display:inline-block;width:5px;height:5px;border-radius:50%;margin-left:4px;vertical-align:middle;background:#4E9A76}
.lbl.ev.v-part::after{background:#C9A257}.lbl.ev.v-closed::after{background:#B9B3A8}.lbl.ev.v-fail::after,.lbl.ev.v-other::after,.lbl.ev.v-contra::after{background:#B4432F}
.lbl.ev:focus-visible{outline:2px solid #A87C3F;outline-offset:2px}
.evpop{position:absolute;z-index:30;max-width:min(420px,92vw);background:#fff;border:1px solid #E4E1DA;border-radius:14px;box-shadow:0 12px 40px rgba(29,29,31,.14);
padding:14px 16px;font:14px/1.5 system-ui,sans-serif;color:#1D1D1F}
.evpop .tv{display:inline-block;font-size:11.5px;font-weight:600;padding:0 8px;border-radius:999px;background:#EEECE6;margin-bottom:6px}
.evpop .v-ok{background:#EAF3EE;color:#2E7D5B}.evpop .v-part{background:#F7F0E1;color:#9A6A12}.evpop .v-fail,.evpop .v-other,.evpop .v-contra{background:#F8E9E5;color:#B4432F}
.evpop blockquote{margin:8px 0;padding:0 0 0 10px;font:italic 14px/1.5 system-ui,sans-serif;border-left:3px solid #A87C3F;font-style:italic;color:#3a3a3e}
.evpop small{display:block;color:#6E6E73;margin-top:4px}.evpop a{color:#1D1D1F}
@media print{.lbl.ev::after{display:none}.evpop{display:none}}
.l-fact{background:#e7eef9;color:var(--fact)}.l-calc{background:#e4f2ea;color:var(--calc)}.l-fc{background:#efe8f8;color:var(--fc)}
.l-ver{background:#fff;color:var(--ver);box-shadow:inset 0 0 0 1px var(--ver)}
figure{margin:34px -100px 38px;padding:20px 24px 16px;background:var(--tint);border-radius:10px;break-inside:avoid}
figure svg{display:block;width:100%;height:auto}
figure img{display:block;max-width:100%;margin:0 auto;border-radius:4px;background:#fff}
figcaption{font:14px/1.5 system-ui,sans-serif;color:var(--ink2);margin-top:12px}
figcaption b{color:var(--ink)}
svg text{font-family:system-ui,-apple-system,"Segoe UI",sans-serif}
svg .q{font-size:13px;fill:var(--ink)}svg .ax{font-size:11.5px;fill:var(--ink3)}svg .val{font-size:13px;font-weight:600;fill:var(--ink)}
svg .val.in{fill:#fff}svg .grid{stroke:#dcd8cf;stroke-dasharray:2 3}svg .track{fill:#e9e5dc}svg .bar{fill:var(--fc)}
svg .axis{stroke:#cfcac0}svg .rng{fill:#d8cdee}svg .dot{fill:var(--fc);stroke:#fff;stroke-width:2}
svg .edge{stroke:#bdb6a8;stroke-width:1.2}svg .rel{font-size:10.5px;fill:var(--ink3)}svg .nm{font-size:12.5px;fill:var(--ink)}
svg .nm.b{font-weight:700;font-size:14px}svg .ctr{stroke:#fff;stroke-width:3}
svg rect.l-fact{fill:var(--fact)}svg rect.l-calc{fill:var(--calc)}svg rect.l-fc{fill:var(--fc)}svg rect.l-ver{fill:var(--ver)}
.legend{font:12.5px system-ui,sans-serif;color:var(--ink2);display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:8px}
.lg i{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:5px}
.facts{font:14.5px/1.5 system-ui,sans-serif}
.src{font:14px/1.55 system-ui,sans-serif;color:var(--ink2);word-break:break-word}
.src li{margin-bottom:4px}
.colophon{max-width:700px;margin:50px auto 0;padding-top:16px;border-top:3px double var(--ink);font:13px/1.6 system-ui,sans-serif;color:var(--ink3)}
figure.photo{background:none;padding:0;margin:40px -100px}
figure.photo img{width:100%;border-radius:10px;display:block}
figure.photo figcaption{padding:10px 2px 0}
figure.photo.hero{max-width:1040px;margin:0 auto 40px}
.credit{display:block;color:var(--ink3);font-size:12.5px;margin-top:3px}
.credit a{color:var(--ink3)}
.fig-h{display:flex;justify-content:space-between;align-items:baseline;gap:12px;margin:0 0 12px;font:14px system-ui,sans-serif}
.fig-h b{font-size:15.5px;color:var(--ink)}
.fig-h span{color:var(--ink3);font-size:13px}
figure.data{background:#fff;box-shadow:0 0 0 1px var(--line)}
.tbl table{background:#fff}
.tbl tbody tr:nth-child(even){background:#FAF9F6}
.tbl thead th{position:sticky;top:0;background:#fff}
@media (max-width:980px){.tbl,figure,figure.photo{margin-left:0;margin-right:0}}
@media (max-width:640px){body{font-size:17px}main{padding:24px 16px 60px}h1{font-size:32px}.lead{font-size:18.5px}
  article h2{font-size:24px}figure{padding:14px 12px;margin:26px -8px}.tools{position:static}.tools .in{padding:8px 16px;gap:6px}.tools b{display:none}
  .tools a,.tools button{padding:5px 9px;font-size:13px}.mast span:first-child{font-size:21px}.mast{flex-wrap:wrap;gap:4px}}
@media print{.tools{display:none}main{padding:0;max-width:none}body{font-size:11pt}h1{font-size:28pt}
  figure,table,blockquote{break-inside:avoid}article h2{break-after:avoid}a{color:inherit}
  .tbl,figure{margin-left:0;margin-right:0}@page{margin:18mm 16mm}}
"""


TV = {"ok": "подтверждено", "part": "частично", "fail": "не подтверждено", "other": "о другом участнике", "contra": "опровергнуто", "closed": "нет доступа",
      "nosrc": "без источника"}


def evidence_marks(i):
    """Карта доказательств: метка [факт] в предложении, которое сверяли с источником, получает номер записи сверки."""
    from . import ajtrust
    body = i["body"]
    try:
        rep = json.loads(i.get("trust_report") or "null") or {}
    except (TypeError, ValueError):
        rep = {}
    by_claim = {f["claim"]: f for f in rep.get("facts", [])}
    facts = []
    for f in ajtrust.fact_claims(body, limit=60):
        x = by_claim.get(f["claim"])
        if not x or f["orig"] not in body:
            continue
        k = len(facts)
        body = body.replace(f["orig"], re.sub(r"\[факт\]", f"[факт#{k}]", f["orig"], count=1, flags=re.I), 1)
        facts.append({k2: x.get(k2) for k2 in ("claim", "url", "trust", "verdict", "note", "quote")})
    return body, facts


def evidence_html(html_, facts):
    """Метки с номером — кнопки: по нажатию видно цитату со страницы источника, вердикт сверки и ссылку."""
    def repl(m):
        k = int(m.group(1))
        if k >= len(facts):
            return m.group(0)
        f = facts[k]
        t = f"{TV.get(f['verdict'], '')}" + (f", надёжность {f['trust']:.2f}" if f.get("trust") is not None else "") + (f": «{f['quote']}»" if f.get("quote") else "")
        return f'class="lbl l-fact ev v-{E(f["verdict"] or "")}" data-k="{k}" tabindex="0" role="button" aria-label="Доказательство: {E(t)}" title="{E(t)}"'
    html_ = re.sub(r'class="lbl l-fact" data-k="(\d+)"', repl, html_)
    return html_ + (f'<script type="application/json" id="evmap">{json.dumps(facts, ensure_ascii=False).replace("</", "<\\/")}</script>' if facts else "")


def trust_parts(i):
    """Полоса надёжности под лидом и раздел «Как мы проверяли факты» в конце выпуска."""
    try:
        rep = json.loads(i.get("trust_report") or "null")
    except (TypeError, ValueError):
        rep = None
    if not rep or not rep.get("total"):
        return "", ""
    by = rep.get("by") or {}
    down = sum(1 for f in rep.get("facts", []) if f.get("downgraded"))
    sc = rep.get("score")
    cls = "hi" if (sc or 0) >= 0.75 else "mid" if (sc or 0) >= 0.45 else "lo"
    counts = ", ".join(f"{TV[k]} {by[k]}" for k in ("ok", "part", "closed", "fail", "other", "contra", "nosrc") if by.get(k))
    strip = (f'<p class="trust {cls}"><b>{"" if sc is None else f"{sc:.2f}".replace(".", ",")}</b> надёжность фактов. '
             f'Каждый [факт] сервер сверил с его источником: открыл страницу, нашёл участника и числа, проверил, следует ли утверждение из текста. '
             f'Фактов: {rep["total"]} — {counts}.' + (f" {down} не подтвердились и переведены в версии." if down else "") + '</p>')
    rows = []
    for f in rep.get("facts", []):
        q = f'<q>{E(f["quote"])}</q>' if f.get("quote") else ""
        link = f'<a href="{E(f["url"])}">источник</a>' if re.match(r"https?://", f.get("url") or "") else ""
        tr = "" if f.get("trust") is None else " · " + f"{f['trust']:.2f}".replace(".", ",")
        rows.append(f'<li class="v-{E(f["verdict"])}"><span class="tv">{TV.get(f["verdict"], "")}{tr}</span>'
                    f'{E(f["claim"])} {q} <small>{E(f.get("note") or "")}{" · в тексте — версия" if f.get("downgraded") else ""} {link}</small></li>')
    sec = (f'<h2>Как мы проверяли факты</h2><p>Ссылка из поиска — ещё не доказательство. Ниже каждый факт выпуска и что нашлось на странице его источника.'
           f' «Нет доступа» — сайт не открылся серверу (защита от роботов, платный доступ): такой факт не опровергнут, но и не сверен.</p>'
           f'<details class="trust-list"><summary>Все {rep["total"]} фактов</summary><ol>{"".join(rows)}</ol></details>')
    return strip, sec


def render(iid, offline=False, public=False):
    i = db.one("SELECT * FROM aj_issues WHERE id=?", (iid,))
    if not i:
        return None
    c = db.one("SELECT * FROM aj_cases WHERE id=?", (i["case_id"],)) or {}
    plan = json.loads(c.get("plan") or "{}")
    fcs = db.q("SELECT * FROM aj_forecasts WHERE case_id=? ORDER BY id", (i["case_id"],))
    sources = json.loads(i["sources"] or "[]")
    evbody, evfacts = evidence_marks(i)
    body_html = evidence_html(md(humanize(evbody, i["case_id"])), evfacts)
    # порядок нумерации — порядок появления в тексте. Граф картотеки читателю не показываем: это рабочий инструмент редакции.
    plan_fig = []          # (место, ключ для [[график: …]], svg, подпись)
    mk_svg, mk_cap = fig_market(i["case_id"])
    if mk_svg:
        plan_fig.append(("market", "рынок", mk_svg, mk_cap, "data"))
    for tid, name, src in tool_images(i["case_id"], with_id=True):
        plan_fig.append(("physics", f"m{tid}", f'<img src="{src}" alt="График расчёта «{E(name)}»">', f"Расчёт редакции: {E(name)}.", ""))
    pr = fig_probabilities(fcs)
    if pr:
        plan_fig.append(("forecast", "прогнозы", pr, "Наши прогнозы-события: вероятность по оценке редакции. Проверим, когда наступит срок.", ""))
    rg = fig_ranges(fcs)
    if rg:
        plan_fig.append(("forecast", "прогнозы", rg, "Количественные прогнозы: полоса — где окажется значение с вероятностью 80%, точка — наша центральная оценка.", ""))

    def figure(svg, cap, cls=""):
        return f'<figure{f" class={chr(34)}{cls}{chr(34)}" if cls else ""}>{svg}<figcaption><b>Рис. @@FIG@@.</b> {cap}</figcaption></figure>'

    placed = set()

    def marker(m):          # [[график: рынок]] / [[график: прогнозы]] / [[график: M12]] — Журналист ставит рисунок туда, где о нём речь
        key = m.group(1).strip().lower()
        hits = [k for k, f in enumerate(plan_fig) if k not in placed and (f[1] == key or f[1].startswith(key[:5]))]
        for k in hits:
            placed.add(k)
        return "".join(figure(plan_fig[k][2], plan_fig[k][3], plan_fig[k][4]) for k in hits)
    body_html = re.sub(r"<p>\[\[\s*(?:график|рис(?:унок)?)\s*:?\s*([^\]]{1,40})\]\]</p>", marker, body_html, flags=re.I)
    secs = split_sections(body_html)

    def slot(title):
        t = title.lower()
        if "прогноз" in t:
            return "forecast"
        if re.search(r"рын|бирж|акци|котиров|деньг|инвест", t):
            return "market"
        if re.search(r"физик|арифмет|модел|цифр|счита|расч", t) and "как мы" not in t:
            return "physics"
        return None

    parts = []
    tail_at = len(secs)
    for n, (title, h) in enumerate(secs):
        if re.search(r"как мы (считали|проверяли)|как проверить|источник", title.lower()) and tail_at == len(secs):
            tail_at = n
    for n, (title, h) in enumerate(secs):
        if n == tail_at:      # всё, что не нашло своего места, — до технических разделов, а не в самом конце
            parts += [figure(f[2], f[3], f[4]) for k, f in enumerate(plan_fig) if k not in placed]
            placed.update(range(len(plan_fig)))
        parts.append(h)
        s_ = slot(title)
        if s_:
            for k, f in enumerate(plan_fig):
                if f[0] == s_ and k not in placed:
                    parts.append(figure(f[2], f[3], f[4]))
                    placed.add(k)
    rest = [figure(f[2], f[3], f[4]) for k, f in enumerate(plan_fig) if k not in placed]
    article = "".join(parts) + "".join(rest)
    # фотографии со свободной лицензией: первая — на обложку, остальные — в свои разделы
    from . import ajmedia
    media = []
    for m in ajmedia.issue_media(iid):
        p = ajmedia.path(m)
        if p:
            media.append((m, "data:image/jpeg;base64," + base64.b64encode(p.read_bytes()).decode()))
    def photo(m, src, hero=False):
        lic = f'<a href="{E(m["license_url"])}">{E(m["license"])}</a>' if re.match(r"https?://", m["license_url"] or "") else E(m["license"])
        page = f'<a href="{E(m["page_url"])}">Wikimedia Commons</a>' if re.match(r"https?://", m["page_url"] or "") else "Wikimedia Commons"
        return (f'<figure class="photo{" hero" if hero else ""}"><img src="{src}" alt="{E(m["caption"] or m["title"])}" loading="lazy">'
                f'<figcaption>{E(m["caption"] or m["title"])} <span class="credit">Фото: {E(m["author"])}, {lic}, {page}</span></figcaption></figure>')
    hero = photo(*media[0], hero=True) if media else ""
    for m, src in media[1:]:
        key = re.escape(E(m["section"] or ""))
        mm = re.search(r"<h2>[^<]*" + key + r"[^<]*</h2>", article) if m["section"] else None
        if mm:
            article = article[:mm.end()] + photo(m, src) + article[mm.end():]
        else:
            parts2 = article.split("<h2>")
            mid = max(1, len(parts2) // 2)
            article = "<h2>".join(parts2[:mid]) + photo(m, src) + ("<h2>" + "<h2>".join(parts2[mid:]) if len(parts2) > mid else "")
    k = 0
    def num(_m):
        nonlocal k
        k += 1
        return str(k)
    article = re.sub(r"@@FIG@@", num, article)
    src_html = ("<h2>Все источники дела</h2><ol class=\"src\">" + "".join(f'<li><a href="{E(u)}">{E(u)}</a></li>' for u in sources if re.match(r"https?://", u)) + "</ol>") if sources else ""
    title = E(strip_marks(i["title"]))
    trust_strip, trust_sec = trust_parts(i)
    if public:       # открытый сайт редакции: без ссылок в рабочую часть
        links = '<a href="/">← Все выпуски</a><button type="button" id="print" hidden>Печать или PDF</button>'
    else:
        links = "" if offline else (f'<a href="/#/journal">← Журнал</a><a href="/api/aj/issues/{iid}/read?download=1">Скачать HTML</a>'
                                    f'<a href="/api/aj/issues/{iid}/docx">Скачать Word</a>'
                                    f'<button type="button" id="print" hidden>Печать или PDF</button>')
    script = "" if offline else '<script src="/static/ajprint.js?v=2"></script>'
    return f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} — А ты знал?</title>{'' if offline else '<link rel="icon" type="image/png" href="/static/brand/mark-64.png">'}<style>{CSS}</style></head>
<body>
{'' if offline else f'<nav class="tools" aria-label="Действия с выпуском"><div class="in"><b><img src="/static/brand/mark-64.png" alt="" width="22" height="22" style="vertical-align:-5px;margin-right:6px">А ты знал?</b>{links}</div></nav>'}
<main>
<div class="mast"><span>А ты знал?</span><span>Журнал расследований · {ru_date(i['published_at'])}</span></div>
<header class="cover">
<h1>{title}</h1>
{f'<p class="lead">{inline(strip_marks(i["lead"]))}</p>' if i['lead'] else ''}
{trust_strip}
</header>
{hero}
<article>
{article}
{trust_sec}
{src_html}
</article>
<footer class="colophon"><p class="legendline">Маленькие пометки после утверждений: <span class="lbl l-fact">факт</span> — есть ссылка на источник,
<span class="lbl l-calc">расчёт</span> — посчитала редакция, <span class="lbl l-fc">прогноз</span> — наша оценка с вероятностью и сроком,
<span class="lbl l-ver">версия</span> — гипотеза, которую мы не можем доказать.</p>
Выпуск подготовила редакция «А ты знал?»: Ева, Детектив, Журналист, Экономист и Поисковик — ИИ-агенты. Только открытые источники. Сохранено {ru_date(time.time())}.</footer>
</main>
{script}
</body></html>"""


def to_markdown(iid):
    """Для Word: текст выпуска с лидом и источниками, пометки — словами в скобках."""
    i = db.one("SELECT * FROM aj_issues WHERE id=?", (iid,))
    if not i:
        return None, None
    fcs = db.q("SELECT * FROM aj_forecasts WHERE case_id=? ORDER BY id", (i["case_id"],))
    s = (f"> {i['lead']}\n\n" if i["lead"] else "") + i["body"]
    if fcs and "| Вопрос" not in i["body"]:
        s += "\n\n## Прогнозы редакции\n\n| Вопрос | Прогноз | Диапазон | Вероятность | Срок |\n|---|---|---|---:|---|\n" + "\n".join(
            f"| {f['question']} | {f['answer']} | {_fmt(f['low']) + '–' + _fmt(f['high']) + ' ' + (f['unit'] or '') if f['low'] is not None and f['high'] is not None else '—'} | "
            f"{str(round(f['probability'] * 100)) + '%' if f['probability'] is not None else '—'} | {f['horizon'] or '—'} |" for f in fcs)
    from . import ajtrust
    try:
        rep = json.loads(i.get("trust_report") or "null")
    except (TypeError, ValueError):
        rep = None
    if rep and rep.get("total"):
        s += "\n\n## Как мы проверяли факты\n\n" + ajtrust.summary_line(rep) + "\n\n" + "\n".join(
            f"- {TV.get(f['verdict'], '')}: {f['claim']} — {f.get('note') or ''} {f.get('url') or ''}" for f in rep.get("facts", []) if f["verdict"] != "ok")
    src = json.loads(i["sources"] or "[]")
    if src:
        s += "\n\n## Все источники дела\n\n" + "\n".join(f"- {u}" for u in src)
    return i["title"], s


# ---------- графики и схемы из текста выпуска: ```chart {…}``` и ```scheme {…}``` ----------

PAL = ["#1D1D1F", "#A87C3F", "#6E7F57", "#9A5B4B", "#6F6A8E"]


def _n(v):
    try:
        return float(str(v).replace(",", ".").replace(" ", "").replace(" ", "").replace(" ", ""))
    except (TypeError, ValueError):
        return None


def _nice_max(v):
    if v <= 0:
        return 1
    e = 10 ** math.floor(math.log10(v))
    for m in (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        if v <= m * e:
            return m * e
    return 10 * e


def chart_svg(spec):
    """Аккуратный график по данным выпуска: bar (горизонтальные полосы), column (столбцы), line (линии)."""
    kind = spec.get("type") if spec.get("type") in ("bar", "column", "line") else "column"
    labels = [str(x)[:40] for x in (spec.get("labels") or [])][:24]
    series = [{"name": str(s.get("name") or "")[:40], "values": [_n(v) for v in (s.get("values") or [])][:len(labels)]}
              for s in (spec.get("series") or []) if isinstance(s, dict)][:5]
    series = [s for s in series if any(v is not None for v in s["values"])]
    if not labels or not series:
        return ""
    vals = [v for s in series for v in s["values"] if v is not None]
    lo = min(0.0, min(vals))
    hi = _nice_max(max(vals) if max(vals) > 0 else 1)
    unit = E(str(spec.get("unit") or "")[:30])
    legend = "" if len(series) < 2 else "".join(
        f'<span class="lg"><i style="background:{PAL[k % 5]}"></i>{E(s["name"])}</span>' for k, s in enumerate(series))
    W = 720
    g = []
    if kind == "bar":
        rowh = 26 * len(series) + 14
        H = 24 + rowh * len(labels)
        x0, x1 = 230, 660
        X = lambda v: x0 + (x1 - x0) * (v - lo) / (hi - lo)  # noqa: E731
        g.append(f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{E(str(spec.get("title") or "График"))}">')
        for t in range(5):
            v = lo + (hi - lo) * t / 4
            g.append(f'<line x1="{X(v):.1f}" y1="14" x2="{X(v):.1f}" y2="{H}" class="grid"/><text x="{X(v):.1f}" y="10" class="ax" text-anchor="middle">{_fmt(v)}</text>')
        for i, lab in enumerate(labels):
            y = 22 + i * rowh
            for j, ln in enumerate(_wrap(lab, 30)[:2]):
                g.append(f'<text x="0" y="{y + 16 + j * 15}" class="q">{E(ln)}</text>')
            for k, s in enumerate(series):
                v = s["values"][i] if i < len(s["values"]) else None
                if v is None:
                    continue
                yy = y + 4 + k * 26
                g.append(f'<rect x="{min(X(0), X(v)):.1f}" y="{yy}" width="{abs(X(v) - X(0)):.1f}" height="18" rx="3" fill="{PAL[k % 5]}"/>')
                g.append(f'<text x="{max(X(0), X(v)) + 6:.1f}" y="{yy + 13}" class="val">{_fmt(v)}</text>')
        g.append("</svg>")
    else:
        H = 300
        x0, x1, y0, y1 = 56, 700, 20, 240
        Y = lambda v: y1 - (y1 - y0) * (v - lo) / (hi - lo)  # noqa: E731
        g.append(f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{E(str(spec.get("title") or "График"))}">')
        for t in range(5):
            v = lo + (hi - lo) * t / 4
            g.append(f'<line x1="{x0}" y1="{Y(v):.1f}" x2="{x1}" y2="{Y(v):.1f}" class="grid"/><text x="{x0 - 8}" y="{Y(v) + 4:.1f}" class="ax" text-anchor="end">{_fmt(v)}</text>')
        step = (x1 - x0) / len(labels)
        every = max(1, math.ceil(len(labels) / 12))
        for i, lab in enumerate(labels):
            if i % every == 0:
                cx = x0 + step * (i + .5)
                for j, ln in enumerate(_wrap(lab, 14)[:2]):
                    g.append(f'<text x="{cx:.1f}" y="{y1 + 18 + j * 14}" class="ax" text-anchor="middle">{E(ln)}</text>')
        if kind == "column":
            bw = min(46, step * .72 / len(series))
            for i in range(len(labels)):
                for k, s in enumerate(series):
                    v = s["values"][i] if i < len(s["values"]) else None
                    if v is None:
                        continue
                    x = x0 + step * (i + .5) - bw * len(series) / 2 + k * bw
                    g.append(f'<rect x="{x:.1f}" y="{min(Y(v), Y(0)):.1f}" width="{bw - 2:.1f}" height="{abs(Y(0) - Y(v)):.1f}" rx="3" fill="{PAL[k % 5]}"/>')
                    if len(labels) * len(series) <= 16:
                        g.append(f'<text x="{x + (bw - 2) / 2:.1f}" y="{min(Y(v), Y(0)) - 5:.1f}" class="val" text-anchor="middle">{_fmt(v)}</text>')
        else:
            for k, s in enumerate(series):
                pts = [(x0 + step * (i + .5), Y(v)) for i, v in enumerate(s["values"]) if v is not None]
                if len(pts) > 1:
                    g.append(f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in pts)}" fill="none" stroke="{PAL[k % 5]}" stroke-width="2.5" stroke-linejoin="round"/>')
                for x, y in pts:
                    g.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="{PAL[k % 5]}"/>')
                if pts:
                    last = [v for v in s["values"] if v is not None][-1]
                    g.append(f'<text x="{pts[-1][0] + 6:.1f}" y="{pts[-1][1] - 6:.1f}" class="val">{_fmt(last)}</text>')
        g.append(f'<line x1="{x0}" y1="{Y(0):.1f}" x2="{x1}" y2="{Y(0):.1f}" class="axis"/>')
        g.append("</svg>")
    head = f'<div class="fig-h"><b>{E(str(spec.get("title") or ""))}</b>{f"<span>{unit}</span>" if unit else ""}</div>'
    return head + "".join(g) + (f'<div class="legend">{legend}</div>' if legend else "")


def scheme_svg(spec):
    """Схема цепочки: узлы слоями слева направо; закрытые для участника варианты — пунктиром и красным."""
    nodes = [n for n in (spec.get("nodes") or []) if isinstance(n, dict) and n.get("id")][:16]
    ids = {str(n["id"]) for n in nodes}
    edges = [e for e in (spec.get("edges") or []) if isinstance(e, dict) and str(e.get("from")) in ids and str(e.get("to")) in ids][:30]
    if len(nodes) < 2:
        return ""
    layer = {str(n["id"]): 0 for n in nodes}
    for _ in range(len(nodes)):
        for e in edges:
            a, b = str(e["from"]), str(e["to"])
            if layer[b] < layer[a] + 1 <= len(nodes):
                layer[b] = layer[a] + 1
    cols = {}
    for n in nodes:
        cols.setdefault(layer[str(n["id"])], []).append(n)
    ncol = max(cols) + 1
    bw, bh, gx, gy = 168, 58, (720 - 168) / max(1, ncol - 1) if ncol > 1 else 0, 84
    rows = max(len(v) for v in cols.values())
    H = 30 + rows * gy
    pos = {}
    for L, ns in cols.items():
        top = (H - len(ns) * gy) / 2 + (gy - bh) / 2
        for i, n in enumerate(ns):
            x = L * gx if ncol > 1 else (720 - bw) / 2
            pos[str(n["id"])] = (x, top + i * gy)
    g = [f'<svg viewBox="0 0 720 {H:.0f}" role="img" aria-label="{E(str(spec.get("title") or "Схема"))}">',
         '<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="#8A8A8E"/></marker>'
         '<marker id="arx" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="#C2412F"/></marker></defs>']
    kinds = {str(n["id"]): str(n.get("kind") or "") for n in nodes}
    for e in edges:
        (ax, ay), (bx, by) = pos[str(e["from"])], pos[str(e["to"])]
        x1, y1, x2, y2 = ax + bw, ay + bh / 2, bx, by + bh / 2
        if bx <= ax:
            x1, x2 = ax + bw / 2, bx + bw / 2
            y1, y2 = ay + bh, by
        closed = str(e.get("kind") or "") == "closed" or kinds[str(e["to"])] == "closed"
        mx = (x1 + x2) / 2
        g.append(f'<path d="M{x1:.1f} {y1:.1f} C{mx:.1f} {y1:.1f} {mx:.1f} {y2:.1f} {x2 - 2:.1f} {y2:.1f}" fill="none" stroke="{"#C2412F" if closed else "#8A8A8E"}" '
                 f'stroke-width="1.6" {"stroke-dasharray=\"5 4\"" if closed else ""} marker-end="url(#{"arx" if closed else "ar"})"/>')
        if e.get("label"):
            lx, ly = mx, (y1 + y2) / 2 - 5
            g.append(f'<text x="{lx:.1f}" y="{ly:.1f}" class="rel" text-anchor="middle" paint-order="stroke" stroke="#FFFFFF" stroke-width="5">{E(str(e["label"])[:34])}</text>')
    for n in nodes:
        x, y = pos[str(n["id"])]
        k = kinds[str(n["id"])]
        fill, stroke, dash = ("#1D1D1F", "#1D1D1F", "") if k == "main" else ("#FFFFFF", "#C2412F", ' stroke-dasharray="5 4"') if k == "closed" else ("#FFFFFF", "#CFCAC0", "")
        tc = "#FFFFFF" if k == "main" else "#1D1D1F"
        g.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw}" height="{bh}" rx="12" fill="{fill}" stroke="{stroke}" stroke-width="1.4"{dash}/>')
        lab = _wrap(str(n.get("label") or n["id"]), 22)[:2]
        note = str(n.get("note") or "")[:34]
        base = y + (bh / 2 - (len(lab) - 1) * 7 - (6 if note else 0))
        for j, ln in enumerate(lab):
            g.append(f'<text x="{x + bw / 2:.1f}" y="{base + j * 15 + 4:.1f}" text-anchor="middle" style="font-size:12.5px;font-weight:600;fill:{tc}">{E(ln)}</text>')
        if note:
            g.append(f'<text x="{x + bw / 2:.1f}" y="{base + len(lab) * 15 + 6:.1f}" text-anchor="middle" style="font-size:11px;fill:{"#D9D5CD" if k == "main" else "#8A8A8E"}">{E(note)}</text>')
    g.append("</svg>")
    head = f'<div class="fig-h"><b>{E(str(spec.get("title") or ""))}</b></div>'
    leg = ('<div class="legend"><span class="lg"><i style="background:#1D1D1F"></i>объект расследования</span>'
           '<span class="lg"><i style="background:#fff;box-shadow:inset 0 0 0 1.5px #C2412F"></i>закрыто для участника</span></div>') if any(k == "closed" for k in kinds.values()) else ""
    return head + "".join(g) + leg


def data_figure(lang, body):
    try:
        spec = json.loads(body)
    except ValueError:
        return ""
    if not isinstance(spec, dict):
        return ""
    for k in ("title", "caption", "note"):
        if spec.get(k):
            spec[k] = strip_marks(str(spec[k]))
    for n in spec.get("nodes") or []:
        if isinstance(n, dict):
            for k in ("label", "note"):
                if n.get(k):
                    n[k] = strip_marks(re.sub(r"\[[^\]]*$", "", str(n[k])))
    for e in spec.get("edges") or []:
        if isinstance(e, dict) and e.get("label"):
            e["label"] = strip_marks(str(e["label"]))
    if spec.get("source"):
        spec["source"] = humanize(strip_marks(str(spec["source"]))).strip(" ,;")
    svg = chart_svg(spec) if lang == "chart" else scheme_svg(spec)
    if not svg:
        return ""
    cap = E(str(spec.get("caption") or spec.get("note") or ""))
    src = str(spec.get("source") or "")
    src_html = inline(src) if src else ""
    return f'<figure class="data">{svg}<figcaption><b>Рис. @@FIG@@.</b> {cap}{(" Источник: " + src_html) if src_html else ""}</figcaption></figure>'
